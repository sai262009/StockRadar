"""
Signal engine
==============
Wires ut_bot.UTBotState to the rest of the pipeline, per instrument:

  1. warm_up(instrument_key, candle_rows)
       Silently replays historical (+ any already-elapsed intraday) candles
       through a fresh UTBotState so its trailing-stop/pos land on the correct
       value BEFORE the live session starts. No signals are emitted during
       warm-up - only the final state matters.

  2. on_bucket_tick(instrument_key, bucket_start, bucket, emit)
       Call this from the live feed's on_bucket_update callback, on every
       tick. It buffers the currently-open bucket and only feeds a bar to
       the indicator once that bucket is FINALIZED (a later bucket_start
       shows up for that instrument) - live O/H/L/C is provisional until
       then. Emits a signal only on an actual crossover (trend change).

  3. series_for_chart(candle_rows)
       Pure read-only replay that returns the trailing-stop line and every
       crossover marker, aligned 1:1 with candle_rows - used by the
       dashboard chart overlay. Does not touch live state.

Each emitted trend change is
    (instrument_key, "BUY"/"SELL", ltp, volume)
via the `emit` callback.
"""

import datetime
from typing import Callable, Optional

from utbot import UTBotState

Emit = Callable[[str, str, float, float], None]


class SignalEngine:
    def __init__(self, key_value: float = 1.5, atr_period: int = 1):
        self.key_value = key_value
        self.atr_period = atr_period

        self._states: dict[str, UTBotState] = {}
        # last bucket_start actually fed into the indicator, per instrument
        self._last_finalized: dict[str, datetime.datetime] = {}
        # currently-open (not yet finalized) bucket per instrument
        self._pending: dict[str, tuple[datetime.datetime, dict]] = {}

    # ------------------------------------------------------------------
    # Warm-up (historical candles -> indicator state, no signals emitted)
    # ------------------------------------------------------------------
    def warm_up(self, instrument_key: str, candle_rows: list) -> None:
        """
        candle_rows: oldest-first rows of [timestamp, open, high, low, close,
        volume, ...].
        Creates a fresh state for the instrument (safe to call once per day).
        """
        state = UTBotState(key_value=self.key_value, atr_period=self.atr_period)
        last_ts = None
        for row in candle_rows:
            ts, o, h, l, c = row[0], row[1], row[2], row[3], row[4]
            state.update(o, h, l, c)
            last_ts = ts
        self._states[instrument_key] = state
        if last_ts is not None:
            self._last_finalized[instrument_key] = _parse_ts(last_ts)
        # reset any stale pending/open bucket from a previous day
        self._pending.pop(instrument_key, None)

    # ------------------------------------------------------------------
    # Live tick -> bucket-close detection -> indicator update
    # ------------------------------------------------------------------
    def on_bucket_tick(self, instrument_key: str, bucket_start: datetime.datetime,
                        bucket: dict, emit: Emit) -> None:
        pending = self._pending.get(instrument_key)

        if pending is None:
            self._pending[instrument_key] = (bucket_start, bucket)
            return

        prev_start, prev_bucket = pending

        if bucket_start == prev_start:
            # still the same, currently-open bucket - just refresh it and wait
            self._pending[instrument_key] = (bucket_start, bucket)
            return

        if bucket_start > prev_start:
            # the previous bucket just closed (a newer one has opened) - finalize it
            self._finalize_bucket(instrument_key, prev_start, prev_bucket, emit)
            self._pending[instrument_key] = (bucket_start, bucket)
        # else: a late tick landed in an already-closed, older bucket - the
        # indicator already consumed that bar; nothing further to do here.

    def _finalize_bucket(self, instrument_key: str, bucket_start: datetime.datetime,
                          bucket: dict, emit: Emit) -> None:
        already_done = self._last_finalized.get(instrument_key)
        if already_done is not None and bucket_start <= already_done:
            return  # safety: don't double-feed a bar (e.g. after a backfill merge)

        state = self._states.setdefault(
            instrument_key, UTBotState(key_value=self.key_value, atr_period=self.atr_period)
        )
        signal = state.update(bucket["open"], bucket["high"], bucket["low"], bucket["close"])
        self._last_finalized[instrument_key] = bucket_start

        if signal:
            emit(instrument_key, signal, bucket["close"], bucket["volume"])

    def current_signal(self, instrument_key: str) -> Optional[str]:
        state = self._states.get(instrument_key)
        return state.current_signal() if state else None

    # ------------------------------------------------------------------
    # Chart series (pure replay, no live side effects)
    # ------------------------------------------------------------------
    def series_for_chart(self, candle_rows: list) -> dict:
        """
        Replays candle_rows through a fresh UTBotState and returns:
          - trailing_stop: list of floats, aligned 1:1 with candle_rows
          - signals: list of {index, type, price, time} at each crossover

        candle_rows: oldest-first list of [timestamp, open, high, low, close, ...]
        """
        state = UTBotState(key_value=self.key_value, atr_period=self.atr_period)
        trailing: list[float] = []
        signals: list[dict] = []
        for i, row in enumerate(candle_rows):
            try:
                o, h, l, c = float(row[1]), float(row[2]), float(row[3]), float(row[4])
            except (TypeError, ValueError, IndexError):
                trailing.append(0.0)
                continue
            sig = state.update(o, h, l, c)
            trailing.append(float(state.trailing_stop))
            if sig:
                signals.append({"index": i, "type": sig, "price": c, "time": row[0]})
        return {"trailing_stop": trailing, "signals": signals}


def _parse_ts(ts) -> datetime.datetime:
    if isinstance(ts, datetime.datetime):
        return ts
    return datetime.datetime.fromisoformat(ts)