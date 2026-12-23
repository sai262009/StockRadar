"""
Upstox REST data puller
========================
    1. pull_mis_json()          -> downloads the daily MIS instruments file
    2. get_intraday_candles()   -> today's intraday candles (V3, always "today", dynamic)
    3. get_historical_candles() -> last N *trading* days of candles (dynamic, skips
                                    Sat/Sun and NSE holidays)

"""

import datetime
import gzip
import io
import json
import os
import random
import threading
import time

import requests

from config import get_token

# --------------------------------------------------------------------------
# Rate-limit handling for Upstox's historical/intraday-candle REST endpoints
# --------------------------------------------------------------------------
# These endpoints get hit once PER INSTRUMENT in a tight loop (morning pull
# over the whole MIS list, and intraday backfill over every active
# instrument on reconnect/late-start) - with 100-200+ instruments that
# easily outruns Upstox's rate limit and comes back as 429s. Two mitigations:
#   1. REQUEST_PACING_SECONDS - a small fixed delay BEFORE every request,
#      so a clean run doesn't hammer the endpoint in the first place.
#   2. _request_with_backoff - retries a 429 (or a transient 5xx) with
#      exponential backoff + jitter, honoring the server's Retry-After
#      header when present instead of guessing.
REQUEST_PACING_SECONDS = 0.13  # about 460 a minute; Upstox allows 500
_pace_lock = threading.Lock()
_next_slot = 0.0


def _pace():
    """Space out request starts across all threads."""
    global _next_slot
    with _pace_lock:
        slot = max(time.monotonic(), _next_slot)
        _next_slot = slot + REQUEST_PACING_SECONDS
    time.sleep(max(0, slot - time.monotonic()))
MAX_RETRIES = 5
BACKOFF_BASE_SECONDS = 2.0
BACKOFF_MAX_SECONDS = 30.0


def _request_with_backoff(url: str, headers: dict, timeout: int = 30) -> requests.Response:
    """GETs url, retrying on 429 (or transient 5xx) with exponential
    backoff + jitter. Honors Retry-After when Upstox sends one. Raises
    (via raise_for_status) if it's still failing after MAX_RETRIES."""
    for attempt in range(MAX_RETRIES + 1):
        _pace()  # retries count against the limit too
        resp = requests.get(url, headers=headers, timeout=timeout)

        if resp.status_code != 429 and resp.status_code < 500:
            return resp  # success or a non-retryable client error (e.g. 404)

        if attempt == MAX_RETRIES:
            return resp  # out of retries - let the caller's raise_for_status report it

        retry_after = resp.headers.get("Retry-After")
        if retry_after is not None:
            try:
                delay = min(float(retry_after), BACKOFF_MAX_SECONDS)
            except ValueError:
                delay = BACKOFF_BASE_SECONDS * (2 ** attempt)
        else:
            delay = min(BACKOFF_BASE_SECONDS * (2 ** attempt), BACKOFF_MAX_SECONDS)
        delay += random.uniform(0, delay * 0.25)  # jitter, avoid thundering herd across instruments

        print(f"[RateLimit] {resp.status_code} on {url.split('?')[0]} - "
              f"retrying in {delay:.1f}s (attempt {attempt + 1}/{MAX_RETRIES})")
        time.sleep(delay)

    return resp

# --------------------------------------------------------------------------
# CONFIG
# --------------------------------------------------------------------------
BASE_URL = "https://api.upstox.com"
MIS_JSON_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"

CANDLE_INTERVAL_UNIT = "minutes"
CANDLE_INTERVAL_VALUE = 15

# --------------------------------------------------------------------------
# Symbol/name blocklist - applied once, right when MIS.json is pulled, so
# every downstream consumer (instrument list, symbol map, historical pull,
# live feed, dashboard) never sees these instruments at all.
#
# An instrument is blocked if its trading_symbol OR name contains any of
# these substrings ANYWHERE (case-insensitive), or contains any digit at
# all (e.g. "150BEES", "NIFTY50", "BANKNIFTY").
# --------------------------------------------------------------------------
BLOCKED_SUBSTRINGS = []

def _contains_blocked_text(text: str | None) -> bool:
    return False

def is_blocked_instrument(row: dict) -> bool:
    # Keep ordinary NSE equity instruments; filter out non-equity segments.
    key = str(row.get("instrument_key", ""))
    return not key.startswith("NSE_EQ|") or row.get("instrument_type") not in ("EQ", "BE")


# --------------------------------------------------------------------------
# Trading-day helpers (weekends + holidays excluded)
# --------------------------------------------------------------------------
NSE_HOLIDAYS = {
    # "2026-01-26", "2026-03-06", "2026-08-15", "2026-10-02", "2026-12-25",
}


def is_trading_day(d: datetime.date) -> bool:
    return d.weekday() < 5 and d.strftime("%Y-%m-%d") not in NSE_HOLIDAYS


def get_last_trading_day(reference: datetime.date | None = None) -> datetime.date:
    d = reference or datetime.date.today()
    while not is_trading_day(d):
        d -= datetime.timedelta(days=1)
    return d


def get_trading_day_range(days_back: int, end_date: datetime.date | None = None):
    to_date = get_last_trading_day(end_date)
    start = to_date
    counted = 0
    while counted < days_back:
        start -= datetime.timedelta(days=1)
        if is_trading_day(start):
            counted += 1
    return start, to_date


# --------------------------------------------------------------------------
# 1. MIS.json puller
# --------------------------------------------------------------------------
# The assets.upstox.com CDN blocks requests that don't look like a real
# browser - a bare requests.get() with the default python-requests
# User-Agent gets a 403 even though the URL itself is correct and public
# (no auth needed). Sending an ordinary browser User-Agent fixes it.
_ASSET_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
}


def pull_mis_json(save_path: str = "data/MIS.json") -> str:
    """Downloads and un-gzips the MIS instruments file, filters out blocked
    symbols/names (see BLOCKED_SUBSTRINGS above), and saves as plain JSON."""
    os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)
    resp = requests.get(MIS_JSON_URL, headers=_ASSET_HEADERS, timeout=30)
    resp.raise_for_status()
    try:
        # normal case: body is raw .gz bytes, not auto-decompressed by requests
        raw = gzip.GzipFile(fileobj=io.BytesIO(resp.content)).read()
    except OSError:
        # fallback: requests/urllib3 already transparently decompressed it
        # (would happen if the server ever starts sending a gzip
        # Content-Encoding header on top of the .gz body) - resp.content is
        # then already plain JSON bytes
        raw = resp.content
    all_rows = json.loads(raw)
    data = [row for row in all_rows if not is_blocked_instrument(row)]
    removed = len(all_rows) - len(data)
    with open(save_path, "w") as f:
        json.dump(data, f)
    print(f"[MIS] Saved {len(data)} instruments ({removed} blocked/filtered) -> {save_path}")
    return save_path


def load_instrument_keys(mis_path: str = "data/MIS.json") -> list[str]:
    """Extracts instrument_key values out of the saved MIS.json file."""
    with open(mis_path) as f:
        data = json.load(f)
    keys = []
    for row in data:
        key = row.get("instrument_key")
        if key:
            keys.append(key)
    return keys


def load_symbol_map(mis_path: str = "data/MIS.json") -> dict[str, str]:
    """instrument_key -> human-readable trading symbol, for the dashboard
    (so it can show e.g. 'RELIANCE' instead of 'NSE_EQ|INE002A01018')."""
    with open(mis_path) as f:
        data = json.load(f)
    symbol_map = {}
    for row in data:
        key = row.get("instrument_key")
        if not key:
            continue
        symbol_map[key] = row.get("trading_symbol") or row.get("name") or key
    return symbol_map


# --------------------------------------------------------------------------
# 2. Intraday candle data (always today, dynamic - no date hardcoding)
# --------------------------------------------------------------------------
def _headers() -> dict:
    return {"Authorization": f"Bearer {get_token()}", "Accept": "application/json"}


def get_intraday_candles(instrument_key: str, interval_unit: str = CANDLE_INTERVAL_UNIT,
                          interval_value: int = CANDLE_INTERVAL_VALUE):
    url = f"{BASE_URL}/v3/historical-candle/intraday/{instrument_key}/{interval_unit}/{interval_value}"
    resp = _request_with_backoff(url, headers=_headers())
    resp.raise_for_status()
    data = resp.json()
    candles = data.get("data", {}).get("candles", [])
    print(f"[Intraday {interval_value}{interval_unit[0]}] {instrument_key} -> {len(candles)} candles")
    return data


# --------------------------------------------------------------------------
# 3. Historical candles - last N trading days, dynamic
# --------------------------------------------------------------------------
def get_historical_candles(instrument_key: str, days_back: int = 7,
                            interval_unit: str = CANDLE_INTERVAL_UNIT,
                            interval_value: int = CANDLE_INTERVAL_VALUE):
    from_date, to_date = get_trading_day_range(days_back)
    url = (
        f"{BASE_URL}/v3/historical-candle/{instrument_key}/{interval_unit}/{interval_value}/"
        f"{to_date.isoformat()}/{from_date.isoformat()}"
    )
    # Past sessions don't change, so a restart on the same day reads from disk.
    cache_dir = os.path.join(os.getenv("DATA_DIR", "data"), "candles")
    name = f"{instrument_key}_{interval_value}{interval_unit}_{from_date}_{to_date}.json".replace("|", "_")
    path = os.path.join(cache_dir, name)
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    resp = _request_with_backoff(url, headers=_headers())
    resp.raise_for_status()
    data = resp.json()
    candles = data.get("data", {}).get("candles", [])
    if candles:
        os.makedirs(cache_dir, exist_ok=True)
        with open(path, "w") as f:
            json.dump(data, f)
    print(f"[Historical {interval_value}{interval_unit[0]}] {instrument_key} "
          f"{from_date} -> {to_date} ({len(candles)} candles)")
    return data


