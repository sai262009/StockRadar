"""
Upstox live market data feed (V3, full mode) + 15-min candle aggregator
=========================================================================
Tick-by-tick full-mode websocket feed, plus an in-memory candle aggregator
that always routes each tick into the bucket its own timestamp belongs to
(never just the "currently open" bucket) so late/out-of-order ticks still
land correctly.

Exposes run_feed() with reconnect + failure-callback hooks so an orchestrator
can backfill missed candles via the REST intraday endpoint after a drop.

PREREQUISITE - protobuf decoder:
Upstox streams ticks as protobuf, not JSON. You must generate the python
module from Upstox's official .proto file once:

    1. Download MarketDataFeedV3.proto from the Upstox docs / GitHub
       (upstox/upstox-python examples/websocket/market_data/v3).
    2. protoc --python_out=. MarketDataFeedV3.proto
    3. Place the generated MarketDataFeedV3_pb2.py next to this script.

Install deps: pip install websockets requests protobuf
"""

import asyncio
import datetime
import json
import ssl
import uuid
from collections import defaultdict

from zoneinfo import ZoneInfo

import requests
import websockets

from config import get_token

# Must match Main.py's IST - all bucket timestamps are timezone-aware IST
# datetimes so they compare cleanly against REST-backfilled candles, which
# arrive as timezone-aware ISO strings (e.g. "...+05:30") from Upstox.
IST = ZoneInfo("Asia/Kolkata")

try:
    import marketdatafeed_pb2 as pb  # generated per instructions above
except ImportError:
    pb = None
    print("[WARN] MarketDataFeedV3_pb2.py not found - generate it from the "
          "official .proto file (see module docstring) before running live.")

# --------------------------------------------------------------------------
# CONFIG
# --------------------------------------------------------------------------
AUTHORIZE_URL = "https://api.upstox.com/v3/feed/market-data-feed/authorize"
# Every one of these runs off the SAME tick stream in parallel (see
# update_bucket_all below) - there's no "primary" timeframe here, each
# gets its own independent set of candles, its own UT Bot indicator (see
# signals.py/Main.py). 3 and 5 don't evenly
# divide into 15, so these are bucketed independently from raw ticks
# rather than derived from each other (a 5-min bar built out of 3-min
# bars wouldn't line up on Upstox's actual :00/:05/:10... bucket edges).
DEFAULT_TIMEFRAMES = (3, 5, 15)
RECONNECT_DELAY_SECONDS = 5
MAX_RECONNECT_DELAY_SECONDS = 60

# --------------------------------------------------------------------------
# In-memory candle store
# --------------------------------------------------------------------------
# candles[bucket_minutes][instrument_key][bucket_start_datetime] =
#     {open, high, low, close, volume, prev_vtt}
candles: dict[int, dict] = defaultdict(lambda: defaultdict(dict))
latest_quotes: dict[str, dict] = {}


def get_bucket_start(dt: datetime.datetime, bucket_minutes: int) -> datetime.datetime:
    """Floors a datetime to its bucket start for the given bucket size
    (e.g. 09:15, 09:18, 09:21... for 3-min; 09:15, 09:30... for 15-min)."""
    minute = (dt.minute // bucket_minutes) * bucket_minutes
    return dt.replace(minute=minute, second=0, microsecond=0)


def _ltt_to_ist(ltt_ms: int) -> datetime.datetime:
    """Upstox's ltt is a UTC epoch-millis timestamp - convert it to a
    timezone-aware IST datetime (not the naive, host-local datetime that
    datetime.fromtimestamp() without a tz would give, which would silently
    be wrong on a UTC host like Railway and also incomparable against the
    timezone-aware timestamps used elsewhere, e.g. REST backfill candles)."""
    return datetime.datetime.fromtimestamp(ltt_ms / 1000, tz=datetime.timezone.utc).astimezone(IST)


def update_bucket(instrument_key: str, ltp: float, ltt_ms: int, vtt: int | None = None,
                   bucket_minutes: int = 15):
    """
    Routes a tick into the bucket (of the given size) that matches its OWN
    timestamp (ltt), so a tick never falsely fills the currently-open
    bucket if it actually belongs to an earlier (already closed) one, and
    vice versa.
    """
    tick_dt = _ltt_to_ist(ltt_ms)
    bucket_start = get_bucket_start(tick_dt, bucket_minutes)

    inst_candles = candles[bucket_minutes][instrument_key]
    bucket = inst_candles.get(bucket_start)

    if bucket is None:
        bucket = {
            "open": ltp, "high": ltp, "low": ltp, "close": ltp,
            "volume": 0, "prev_vtt": vtt if vtt is not None else 0,
        }
        inst_candles[bucket_start] = bucket
    else:
        bucket["high"] = max(bucket["high"], ltp)
        bucket["low"] = min(bucket["low"], ltp)

    bucket["close"] = ltp
    if vtt is not None:
        delta = max(0, vtt - bucket["prev_vtt"])
        bucket["volume"] += delta
        bucket["prev_vtt"] = vtt

    return bucket_start, bucket


def update_bucket_all(instrument_key: str, ltp: float, ltt_ms: int, vtt: int | None,
                       timeframes) -> list[tuple[int, datetime.datetime, dict]]:
    """One tick -> one update_bucket() call per configured timeframe.
    Returns a list of (bucket_minutes, bucket_start, bucket) triples, one
    per timeframe, so the caller can dispatch each to its own
    signal engine."""
    out = []
    for tf in timeframes:
        bucket_start, bucket = update_bucket(instrument_key, ltp, ltt_ms, vtt, bucket_minutes=tf)
        out.append((tf, bucket_start, bucket))
    return out


def merge_candle(instrument_key: str, bucket_start: datetime.datetime, o, h, l, c, v,
                  bucket_minutes: int = 15):
    """
    Merges an externally-sourced candle (e.g. a REST backfill candle pulled
    after a reconnect) into the in-memory store, overwriting any partial
    data for that same bucket since the REST value is authoritative.
    """
    candles[bucket_minutes][instrument_key][bucket_start] = {
        "open": o, "high": h, "low": l, "close": c,
        "volume": v, "prev_vtt": 0,
    }


# --------------------------------------------------------------------------
# Auth + connect
# --------------------------------------------------------------------------
def get_authorized_ws_uri() -> str:
    headers = {"Authorization": f"Bearer {get_token()}", "Accept": "application/json"}
    resp = requests.get(AUTHORIZE_URL, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json()["data"]["authorizedRedirectUri"]


def build_subscribe_request(instrument_keys):
    return json.dumps({
        "guid": str(uuid.uuid4()),
        "method": "sub",
        "data": {"mode": "full", "instrumentKeys": instrument_keys},
    }).encode("utf-8")


def decode_tick(raw_bytes: bytes) -> dict:
    """Decodes a protobuf FeedResponse into a plain dict."""
    feed_response = pb.FeedResponse()
    feed_response.ParseFromString(raw_bytes)
    from google.protobuf.json_format import MessageToDict
    return MessageToDict(feed_response, preserving_proto_field_name=True)


async def _consume_one_connection(ws, instrument_keys, on_bucket_update=None, timeframes=DEFAULT_TIMEFRAMES):
    """Runs until the connection drops or an error occurs; raises on drop."""
    await ws.send(build_subscribe_request(instrument_keys))
    print(f"[WS] Subscribed (full mode) to {len(instrument_keys)} instruments")

    async for message in ws:
        if pb is None:
            print("[WS] Raw bytes received, but no decoder loaded:", len(message))
            continue

        tick = decode_tick(message)

        if tick.get("type") == "market_info":
            continue  # first sync message, not a real tick

        for instrument_key, feed in tick.get("feeds", {}).items():
            full_feed = feed.get("fullFeed", {}).get("marketFF", {})
            ltpc = full_feed.get("ltpc")
            if not ltpc:
                continue

            ltp = float(ltpc["ltp"])
            ltt = int(ltpc["ltt"])
            cp = float(ltpc.get("cp") or 0)
            latest_quotes[instrument_key] = {
                "ltp": ltp, "close": cp, "change_pct": ((ltp-cp)/cp*100) if cp else 0.0,
                "last_trade_time": ltt, "volume": int(full_feed.get("vtt", 0) or 0),
                "atp": float(full_feed.get("atp", 0) or 0),
            }
            vtt = int(full_feed.get("vtt", 0)) if full_feed.get("vtt") else None

            # one tick -> one bucket update per configured timeframe (3/5/15
            # min all run off this same stream in parallel, see DEFAULT_TIMEFRAMES)
            for tf, bucket_start, bucket in update_bucket_all(instrument_key, ltp, ltt, vtt, timeframes):
                if on_bucket_update:
                    on_bucket_update(tf, instrument_key, bucket_start, bucket)


async def run_feed(instrument_keys, on_bucket_update=None, on_reconnect=None,
                    stop_event: asyncio.Event | None = None, timeframes=DEFAULT_TIMEFRAMES):
    """
    Runs the live feed with automatic reconnect on failure.

    - on_bucket_update(bucket_minutes, instrument_key, bucket_start, bucket):
      called every time a tick updates a candle bucket, once per configured
      timeframe, so the caller can persist/route it per-timeframe.
    - on_reconnect(instrument_keys): called AFTER a fresh connection is
      established following a drop, so the caller can backfill whatever
      candles were missed while disconnected (via REST intraday candles)
      before/while live ticks resume.
    - stop_event: set this externally (e.g. at session end) to stop cleanly.
    - timeframes: bucket sizes (in minutes) to maintain in parallel.
    """
    delay = RECONNECT_DELAY_SECONDS
    first_connection = True

    while stop_event is None or not stop_event.is_set():
        try:
            ws_uri = get_authorized_ws_uri()
            # ssl.SSLContext(PROTOCOL_TLS_CLIENT) on its own loads ZERO CA
            # certificates - there'd be nothing to verify Upstox's cert
            # chain against, which is exactly what caused
            # "unable to get local issuer certificate". create_default_context()
            # is the correct way to build a verifying client context - it
            # loads the OS trust store automatically.
            ssl_ctx = ssl.create_default_context()

            async with websockets.connect(ws_uri, ssl=ssl_ctx) as ws:
                if not first_connection and on_reconnect:
                    print("[WS] Reconnected - running backfill callback")
                    on_reconnect(instrument_keys)

                first_connection = False
                delay = RECONNECT_DELAY_SECONDS  # reset backoff after a clean connect
                await _consume_one_connection(ws, instrument_keys, on_bucket_update, timeframes)

        except (websockets.exceptions.ConnectionClosed, OSError, asyncio.TimeoutError) as e:
            print(f"[WS] Connection dropped ({e!r}); reconnecting in {delay}s")
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_RECONNECT_DELAY_SECONDS)
        except Exception as e:
            print(f"[WS] Unexpected error ({e!r}); reconnecting in {delay}s")
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_RECONNECT_DELAY_SECONDS)