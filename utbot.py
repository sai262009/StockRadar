"""
UT Bot Alerts indicator - Python translation of the Pine v4 script.
=====================================================================
Faithful line-by-line port of:

    src        = open
    keyvalue   = 1.5          (ATR multiplier / sensitivity)
    atrperiod  = 1            (Pine default - NOT the usual 14!)
    xATR       = atr(atrperiod)
    nLoss      = keyvalue * xATR
    xATRTrailingStop := recursive trailing-stop formula
    pos        := +1 / -1 / carry-forward, from crossing xATRTrailingStop
    buy        = crossover(src, xATRTrailingStop)
    sell       = crossunder(src, xATRTrailingStop)

Notes on the translation:
- `atrperiod` defaults to 1 in the original script. Pine's atr() uses
  Wilder's RMA smoothing; RMA with length 1 has no smoothing at all, so
  atr(1) == that bar's plain True Range. ATRCalc below implements full
  Wilder RMA so you can raise the period later without changing anything
  else, but with the default period=1 it behaves exactly like the script.
- Pine's `nz(x, 0)` turns an `na` (undefined, e.g. on bar 1) into 0. The
  state machine reproduces that by seeding trailing_stop=0.0 and treating
  a nonexistent previous bar as "no crossover possible" (src[1] is truly
  na in Pine, not 0, so bar-1 conditions involving src[1] are always
  false - handled explicitly below).
- This is a stateful, streaming, one-bar-at-a-time port (not a vectorized
  batch calc) so it can be fed both historical bars (silently, to warm up)
  and live bars (one at a time, emitting signals) with identical code.
"""

from dataclasses import dataclass, field
from typing import Optional


# --------------------------------------------------------------------------
# Wilder ATR (RMA-smoothed True Range)
# --------------------------------------------------------------------------
class ATRCalc:
    """Streaming Wilder ATR. With period=1 this is just the True Range."""

    def __init__(self, period: int = 1):
        if period < 1:
            raise ValueError("period must be >= 1")
        self.period = period
        self._buffer = []
        self._rma: Optional[float] = None

    def update(self, tr: float) -> float:
        if self._rma is not None:
            self._rma = (self._rma * (self.period - 1) + tr) / self.period
            return self._rma

        # still warming up the initial SMA seed
        self._buffer.append(tr)
        if len(self._buffer) < self.period:
            # not enough bars yet - best-effort running average
            return sum(self._buffer) / len(self._buffer)

        self._rma = sum(self._buffer) / self.period
        return self._rma


def true_range(high: float, low: float, prev_close: Optional[float]) -> float:
    if prev_close is None:
        return high - low
    return max(high - low, abs(high - prev_close), abs(low - prev_close))


# --------------------------------------------------------------------------
# UT Bot state machine (one instance per instrument)
# --------------------------------------------------------------------------
@dataclass
class UTBotState:
    key_value: float = 1.5
    atr_period: int = 1

    # internal / recursive state (mirrors Pine's [1]-indexed series)
    _atr_calc: ATRCalc = field(init=False, repr=False)
    trailing_stop: float = field(default=0.0, init=False)   # xATRTrailingStop[1], nz'd
    prev_src: Optional[float] = field(default=None, init=False)  # src[1] (None == na)
    prev_close: Optional[float] = field(default=None, init=False)
    pos: int = field(default=0, init=False)                 # -1 / 0 / +1
    bars_seen: int = field(default=0, init=False)

    def __post_init__(self):
        self._atr_calc = ATRCalc(self.atr_period)

    def update(self, o: float, h: float, l: float, c: float) -> Optional[str]:
        """
        Feed one completed OHLC bar. Returns "BUY", "SELL", or None
        (None = no crossover on this bar; pos may still be carried forward).
        """
        tr = true_range(h, l, self.prev_close)
        atr_value = self._atr_calc.update(tr)
        n_loss = self.key_value * atr_value
        src = o  # src = open, exactly as in the Pine script

        prev_stop = self.trailing_stop  # already nz(...,0) by construction
        have_prev_bar = self.prev_src is not None

        if have_prev_bar:
            cond_uptrend = src > prev_stop and self.prev_src > prev_stop
            cond_downtrend = src < prev_stop and self.prev_src < prev_stop
        else:
            # Pine: src[1] is na on bar 1 -> both conditions are na -> false
            cond_uptrend = False
            cond_downtrend = False

        if cond_uptrend:
            new_stop = max(prev_stop, src - n_loss)
        elif cond_downtrend:
            new_stop = min(prev_stop, src + n_loss)
        else:
            new_stop = (src - n_loss) if src > prev_stop else (src + n_loss)

        # crossover(src, stop) / crossunder(src, stop), using the *new* stop
        # (Pine evaluates buy/sell after xATRTrailingStop has been reassigned)
        if have_prev_bar:
            buy = self.prev_src <= prev_stop and src > new_stop
            sell = self.prev_src >= prev_stop and src < new_stop
        else:
            buy = False
            sell = False

        if buy:
            self.pos = 1
        elif sell:
            self.pos = -1
        # else: pos carries forward unchanged (nz(pos[1], 0) == self.pos)

        # advance state for the next bar
        self.trailing_stop = new_stop
        self.prev_src = src
        self.prev_close = c
        self.bars_seen += 1

        if buy:
            return "BUY"
        if sell:
            return "SELL"
        return None

    def current_signal(self) -> Optional[str]:
        """Whatever side the indicator currently holds (may be stale, no fresh cross)."""
        if self.pos == 1:
            return "BUY"
        if self.pos == -1:
            return "SELL"
        return None


