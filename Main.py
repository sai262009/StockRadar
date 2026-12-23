"""Read-only live stock scanner."""
import asyncio, datetime, json, logging, os, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from zoneinfo import ZoneInfo
import config, warmup as rest, Livefeed as live
from signals import SignalEngine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("stock-radar")
IST = ZoneInfo("Asia/Kolkata")
DATA_DIR = os.getenv("DATA_DIR", os.path.join(os.path.dirname(__file__), "data"))
os.makedirs(DATA_DIR, exist_ok=True)
STATE_PATH = os.path.join(DATA_DIR, "scanner_state.json")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
TIMEFRAME = config.DEFAULT_TIMEFRAME
DEFAULT_SETTINGS = {"key_value": 2.0, "atr_period": 10, "timeframe": TIMEFRAME}
try:
    SETTINGS = {**DEFAULT_SETTINGS, **json.load(open(SETTINGS_PATH))}
except Exception:
    SETTINGS = DEFAULT_SETTINGS.copy()
ENGINE = SignalEngine(key_value=float(SETTINGS["key_value"]), atr_period=int(SETTINGS["atr_period"]))
LOCK = threading.RLock()
STOCKS = {}
HISTORY = {}
STATUS = {"phase": "starting", "message": "Waiting for scanner", "scanned": 0, "total": 0, "connected": False}


def _save():
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f: json.dump({"stocks": STOCKS, "settings": SETTINGS}, f)
    os.replace(tmp, STATE_PATH)


def _emit(key, signal, ltp, volume):
    with LOCK:
        if key in STOCKS:
            STOCKS[key]["ut_signal"] = signal
            STOCKS[key]["signal_time"] = datetime.datetime.now(IST).isoformat()


def _scan_universe():
    global STOCKS, HISTORY, ENGINE
    if not config.get_token():
        STATUS.update(phase="error", message="Set UPSTOX_ANALYTICS_TOKEN in environment")
        return []
    mis_path = os.path.join(DATA_DIR, "NSE_EQ.json")
    rest.pull_mis_json(mis_path)
    with open(mis_path) as f: instruments = json.load(f)
    # Upstox V3 Full feed allows up to 2,000 individual keys. Keep a safety margin.
    instruments = [r for r in instruments if r.get("instrument_key", "").startswith("NSE_EQ|")][:1800]
    STATUS.update(phase="scanning", message="Loading historical candles and warming UT Bot", total=len(instruments), scanned=0)
    symbol_map = rest.load_symbol_map(mis_path)
    names = {r.get("instrument_key"): r.get("name", "") for r in instruments}
    with LOCK:  # filled one by one, so the week view appears while scanning
        STOCKS, HISTORY = {}, {}
        ENGINE = SignalEngine(key_value=float(SETTINGS["key_value"]), atr_period=int(SETTINGS["atr_period"]))
    pool = ThreadPoolExecutor(max_workers=10)
    jobs = {pool.submit(rest.get_historical_candles, r["instrument_key"], 10, "minutes", TIMEFRAME): r
            for r in instruments if r.get("instrument_key")}
    for i, job in enumerate(as_completed(jobs), 1):
        row = jobs[job]
        key = row["instrument_key"]
        try:
            data = job.result()
            candles = list(reversed(data.get("data", {}).get("candles", [])))
            if len(candles) < max(20, int(10*60/TIMEFRAME)):
                continue
            # normalize Upstox candle array [timestamp, O, H, L, C, volume, OI]
            rows = [[c[0], float(c[1]), float(c[2]), float(c[3]), float(c[4]), float(c[5] or 0), 0] for c in candles]
            day = rows[-1][0][:10]
            prev_close = next((r[4] for r in reversed(rows) if r[0][:10] < day), rows[0][1])
            with LOCK:
                HISTORY[key] = rows
                ENGINE.warm_up(key, rows)
                STOCKS[key] = {"instrument_key": key, "symbol": symbol_map.get(key, key),
                    "name": names.get(key, ""), "ltp": rows[-1][4], "previous_close": prev_close,
                    "change_pct": 0.0, "volume": 0, "atp": 0, "ut_signal": ENGINE.current_signal(key),
                    "signal_time": None, "updated_at": None}
        except Exception as exc:
            log.warning("Historical scan skipped %s: %s", key, exc)
        STATUS["scanned"] = i
        if i % 25 == 0: STATUS["message"] = f"Scanned {i}/{len(instruments)} instruments"
    pool.shutdown()
    with LOCK: _save()
    STATUS.update(phase="connecting", message=f"Ready: {len(STOCKS)} stocks. Connecting live feed.")
    return list(STOCKS.keys())


def _record_bar(key, start, b):
    """Keep the week's candles growing with live ticks (regular session only)."""
    if not datetime.time(9, 15) <= start.time() < datetime.time(15, 30): return
    rows = HISTORY.get(key)
    if rows is None: return
    ts = start.isoformat()
    bar = [ts, b["open"], b["high"], b["low"], b["close"], b["volume"], 1]  # 1 = built from ticks
    if not rows or ts > rows[-1][0]: rows.append(bar)
    elif ts == rows[-1][0] and rows[-1][6]: rows[-1] = bar
    del rows[:-900]


def _on_bucket(tf, key, bucket_start, bucket):
    with LOCK:
        if key not in STOCKS: return
        _record_bar(key, bucket_start, bucket)
        ENGINE.on_bucket_tick(key, bucket_start, bucket, emit=_emit)
        quote = live.latest_quotes.get(key)
        if quote:
            STOCKS[key].update(quote)
            STOCKS[key]["updated_at"] = datetime.datetime.now(IST).isoformat()
        # Expose the current candle's live OHLC to the stock detail panel.
        STOCKS[key]["candle"] = {k: bucket[k] for k in ("open", "high", "low", "close", "volume")}


async def scanner_loop():
    while True:
        try:
            keys = await asyncio.to_thread(_scan_universe)
            if not keys:
                await asyncio.sleep(60); continue
            STATUS.update(phase="live", message=f"Live feed subscribed to {len(keys)} NSE equities", connected=True)
            await live.run_feed(keys, on_bucket_update=_on_bucket, timeframes=(TIMEFRAME,))
        except Exception as exc:
            log.exception("Scanner cycle failed")
            STATUS.update(phase="error", message=str(exc), connected=False)
            await asyncio.sleep(30)


async def main_loop():
    await scanner_loop()
