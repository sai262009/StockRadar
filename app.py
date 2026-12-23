"""Live stock radar dashboard API."""
import datetime
import os, json, threading
from flask import Flask, jsonify, render_template, request
import Main, history
app = Flask(__name__)

@app.get("/")
def index(): return render_template("index.html")

@app.get("/api/stocks")
def stocks():
    today = datetime.datetime.now(Main.IST).date().isoformat()
    with Main.LOCK:
        rows = []
        for key, v in Main.STOCKS.items():
            row = dict(v)
            hist = sorted(Main.HISTORY.get(key, []), key=lambda candle: candle[0])

            # Before the first live quote arrives, derive the session change
            # from the latest cached close and the previous session close.
            # Once live quotes are flowing, trust the provider's change_pct.
            try:
                change_pct = float(row.get("change_pct", 0) or 0)
            except (TypeError, ValueError):
                change_pct = 0.0
            if not row.get("updated_at"):
                try:
                    ltp = float(row.get("ltp") or 0)
                    previous_close = float(row.get("previous_close") or 0)
                    if ltp > 0 and previous_close > 0:
                        change_pct = (ltp - previous_close) / previous_close * 100
                except (TypeError, ValueError):
                    pass
            row["change_pct"] = change_pct

            # Keep both advancers and decliners. Only omit untouched symbols
            # that have neither a live quote nor a meaningful cached move.
            if not row.get("updated_at") and abs(change_pct) < 1e-8:
                continue

            # Always populate dashboard OHLC. During live hours use today's
            # cached candles; outside the session use the most recent trading day.
            session_date = today if any(r[0][:10] == today for r in hist) else (hist[-1][0][:10] if hist else None)
            session_bars = [r for r in hist if session_date and r[0][:10] == session_date]
            live_candle = row.get("candle") or {}
            if session_bars:
                row["day_open"] = float(session_bars[0][1])
                row["day_high"] = float(max(r[2] for r in session_bars))
                row["day_low"] = float(min(r[3] for r in session_bars))
            if session_date == today and live_candle:
                row["day_open"] = float(live_candle.get("open", row.get("day_open", 0)) or row.get("day_open", 0))
                row["day_high"] = max(float(row.get("day_high", 0) or 0), float(live_candle.get("high", 0) or 0))
                row["day_low"] = min(float(row.get("day_low", live_candle.get("low", 0)) or live_candle.get("low", 0)), float(live_candle.get("low", 0) or 0))

            # Price Action must remain a real chart outside market hours too.
            # Use the latest available chronological OHLCV candles across
            # sessions instead of collapsing to a two-point prev-close/LTP line.
            recent_bars = [r for r in hist if len(r) >= 6][-24:]
            row["mini_candles"] = [
                {"open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
                 "close": float(r[4]), "volume": float(r[5] or 0)}
                for r in recent_bars
            ]

            # Sparkline fallback is also derived only from actual candle closes.
            closes = [float(r[4]) for r in recent_bars]
            row["spark"] = closes if len(closes) >= 2 else None

            rows.append(row)
    rows.sort(key=lambda x: float(x.get("change_pct", 0) or 0), reverse=True)
    return jsonify({"stocks": rows, "status": Main.STATUS, "settings": Main.SETTINGS,
        "timeframe": Main.TIMEFRAME})

@app.get("/api/week")
def week():
    return jsonify(history.week(request.args.get("min_volume", 0, type=float),
                                request.args.get("min_price", 0, type=float)))

@app.get("/api/chart")
def chart():
    key = request.args.get("key", "")
    data = history.chart(key)
    if not data:
        return jsonify({"error": "No candles for this stock yet"}), 404
    candles = data.get("candles", [])
    with Main.LOCK:
        try:
            data["ut"] = Main.ENGINE.series_for_chart(candles)
        except Exception as exc:
            Main.log.warning("UT series failed for %s: %s", key, exc)
            data["ut"] = {"trailing_stop": [], "signals": []}
    return jsonify(data)

@app.get("/api/settings")
def get_settings(): return jsonify(Main.SETTINGS)

@app.post("/api/settings")
def update_settings():
    data = request.get_json(silent=True) or {}
    try:
        key_value = float(data.get("key_value", Main.SETTINGS["key_value"]))
        atr_period = int(data.get("atr_period", Main.SETTINGS["atr_period"]))
        if not 0.1 <= key_value <= 20: raise ValueError("Key value must be between 0.1 and 20")
        if not 1 <= atr_period <= 100: raise ValueError("ATR period must be between 1 and 100")
    except (TypeError, ValueError) as e:
        return jsonify({"error": str(e)}), 400
    with Main.LOCK:
        Main.SETTINGS.update(key_value=key_value, atr_period=atr_period)
        Main.ENGINE = __import__("signals").SignalEngine(key_value=key_value, atr_period=atr_period)
        for key, rows in Main.HISTORY.items():
            Main.ENGINE.warm_up(key, rows[:-1] if rows and rows[-1][6] else rows)
        for key, stock in Main.STOCKS.items(): stock["ut_signal"] = Main.ENGINE.current_signal(key)
        with open(Main.SETTINGS_PATH, "w") as f: json.dump(Main.SETTINGS, f)
    return jsonify({"ok": True, "settings": Main.SETTINGS, "message": "UT Bot recalculated from cached history"})

@app.get("/health")
def health(): return jsonify({"ok": True, "phase": Main.STATUS.get("phase")})

if __name__ == "__main__": app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)))