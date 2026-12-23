"""Week view: daily top gainers and chart candles from the scanner's cache."""
import datetime, time
import Main, warmup as rest

_intraday = {}  # key -> (fetched_at, rows)


def _by_day(rows):
    days = {}
    for r in rows:
        days.setdefault(r[0][:10], []).append(r)
    return days


def _spark(bars, n=30):
    closes = [b[4] for b in bars]
    step = max(1, len(closes) // n)
    return closes[::step] + ([closes[-1]] if closes and (len(closes) - 1) % step else [])


def week(min_volume=0, min_price=0):
    today = datetime.datetime.now(Main.IST).date().isoformat()
    with Main.LOCK:
        snapshot = [(k, list(v), dict(Main.STOCKS.get(k, {}))) for k, v in Main.HISTORY.items()]
    table = {}
    for key, rows, s in snapshot:
        days, prev = _by_day(rows), None
        entries = {}
        for date, bars in days.items():
            close = bars[-1][4]
            if prev:
                entries[date] = (close, (close - prev) / prev * 100, sum(b[5] for b in bars))
            prev = close
        ltt = s.get("last_trade_time")
        if ltt and datetime.datetime.fromtimestamp(ltt / 1000, Main.IST).date().isoformat() == today:
            entries[today] = (s["ltp"], s["change_pct"], s["volume"])
        for date, (close, pct, vol) in entries.items():
            table.setdefault(date, []).append({"key": key, "symbol": s.get("symbol", key), "close": close,
                "change_pct": pct, "volume": vol, "bars": days.get(date, [])})
    out = []
    for date in sorted(table)[-5:]:
        rows = [r for r in table[date] if r["volume"] >= min_volume and r["close"] >= min_price]
        top = sorted((r for r in rows if r["change_pct"] > 0), key=lambda r: -r["change_pct"])[:10]
        out.append({"date": date, "is_today": date == today,
            "advancers": sum(r["change_pct"] > 0 for r in rows),
            "decliners": sum(r["change_pct"] < 0 for r in rows),
            "top": [{**{k: v for k, v in r.items() if k != "bars"}, "spark": _spark(r["bars"])} for r in top]})
    return {"days": out, "status": Main.STATUS}


def chart(key):
    with Main.LOCK:
        cached = list(Main.HISTORY.get(key, []))
        stock = dict(Main.STOCKS.get(key, {}))
    if not cached:
        return None

    # Is the live feed actively updating this stock? STOCKS[key]["updated_at"]
    # is stamped on every tick in Main._on_bucket.
    live_active = False
    updated_at = stock.get("updated_at")
    if updated_at:
        try:
            dt = datetime.datetime.fromisoformat(updated_at)
            live_active = (datetime.datetime.now(Main.IST) - dt).total_seconds() < 60
        except (ValueError, TypeError):
            pass

    # REST intraday fetch policy:
    #   * Always fetch ONCE per stock per session - that's the only way to
    #     fill the gap between the historical pull and the first live tick
    #     (e.g. app started at 10:30, historical stops at 10:25).
    #   * After that, if live ticks are still arriving, HISTORY already has
    #     today's candles - re-fetching REST would just overwrite fresher
    #     live-built candles with older REST candles.
    #   * Only re-fetch if the live feed has gone quiet AND the cached REST
    #     snapshot is stale (>60s) - catches missed ticks after a network
    #     drop without hammering the endpoint.
    entry = _intraday.get(key)
    now = time.time()
    need_fetch = (
        entry is None
        or (not live_active and now - entry[0] > 60)
    )
    if need_fetch:
        try:
            data = rest.get_intraday_candles(key, "minutes", Main.TIMEFRAME)
            intraday = data.get("data", {}).get("candles", [])
            _intraday[key] = (now, intraday)
        except Exception as exc:
            Main.log.warning("Intraday candles unavailable for %s: %s", key, exc)
            intraday = entry[1] if entry else []
    else:
        intraday = entry[1]

    # Merge: REST intraday as the base (has the pre-startup gap filled),
    # HISTORY as the override (live-built candles are fresher for any
    # timestamp they both share).
    merged = {r[0]: r[:6] for r in intraday}
    merged.update({r[0]: r[:6] for r in cached})

    days = _by_day(merged[t] for t in sorted(merged))
    return {"symbol": stock.get("symbol", key), "name": stock.get("name", ""),
            "candles": [b for d in list(days)[-5:] for b in days[d]]}