"""Technical indicators in pandas/numpy. All functions are pure and use only the bars they are given.

EMA and Wilder smoothing (RMA) are seeded with the simple average of the first `period` values,
so the first `period - 1` outputs are NaN.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd

SwingKind = Literal["high", "low"]
Structure = Literal["HH_HL", "LH_LL", "range"]


@dataclass(frozen=True)
class Swing:
    position: int  # row position in the frame the swing was found in
    time: pd.Timestamp
    price: float
    kind: SwingKind


@dataclass(frozen=True)
class Zone:
    low: float
    high: float
    touches: int


def _seeded_recursive(values: pd.Series, period: int, alpha: float) -> pd.Series:
    """y[period-1] = mean(x[:period]); y[t] = alpha * x[t] + (1 - alpha) * y[t-1]."""
    x = values.to_numpy(dtype=float)
    out = np.full(len(x), np.nan)
    if len(x) >= period:
        out[period - 1] = x[:period].mean()
        for i in range(period, len(x)):
            out[i] = alpha * x[i] + (1 - alpha) * out[i - 1]
    return pd.Series(out, index=values.index)


def ema(close: pd.Series, period: int) -> pd.Series:
    """Exponential moving average, alpha = 2 / (period + 1)."""
    return _seeded_recursive(close, period, 2 / (period + 1))


def rma(values: pd.Series, period: int) -> pd.Series:
    """Wilder's moving average, alpha = 1 / period."""
    return _seeded_recursive(values, period, 1 / period)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder RSI. The first value has no price change and is excluded from the averages."""
    delta = close.diff()
    gains = rma(delta.clip(lower=0).iloc[1:], period)
    losses = rma((-delta).clip(lower=0).iloc[1:], period)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 100 - 100 / (1 + gains / losses)
    out[(losses == 0) & (gains > 0)] = 100.0
    out[(losses == 0) & (gains == 0)] = 50.0
    return out.reindex(close.index)


def true_range(frame: pd.DataFrame) -> pd.Series:
    prev_close = frame["close"].shift(1)
    ranges = pd.concat(
        [frame["high"] - frame["low"], (frame["high"] - prev_close).abs(), (frame["low"] - prev_close).abs()],
        axis=1,
    )
    return ranges.max(axis=1, skipna=True)


def atr(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    """Wilder ATR. The first bar's true range is high - low."""
    return rma(true_range(frame), period)


def slope_pct(series: pd.Series, lookback: int) -> float:
    """Percent change of the last value versus `lookback` bars earlier."""
    now, then = series.iloc[-1], series.iloc[-1 - lookback]
    return float((now / then - 1) * 100)


def find_swings(frame: pd.DataFrame, left: int = 2, right: int = 2) -> list[Swing]:
    """Fractal swings: a high strictly above the `left` bars before it and at least as high as the
    `right` bars after it (mirror rule for lows). On a flat top the first bar of the plateau wins.

    A swing at position i needs bars up to i + right, so later bars never change earlier swings.
    """
    highs = frame["high"].to_numpy(dtype=float)
    lows = frame["low"].to_numpy(dtype=float)
    swings: list[Swing] = []
    for i in range(left, len(frame) - right):
        before, after = slice(i - left, i), slice(i + 1, i + right + 1)
        if highs[i] > highs[before].max() and highs[i] >= highs[after].max():
            swings.append(Swing(i, frame.index[i], float(highs[i]), "high"))
        if lows[i] < lows[before].min() and lows[i] <= lows[after].min():
            swings.append(Swing(i, frame.index[i], float(lows[i]), "low"))
    return swings


def latest_swings(swings: list[Swing], per_kind: int = 2) -> list[Swing]:
    """The newest `per_kind` highs and `per_kind` lows, ordered by time."""
    highs = [s for s in swings if s.kind == "high"][-per_kind:]
    lows = [s for s in swings if s.kind == "low"][-per_kind:]
    return sorted(highs + lows, key=lambda s: (s.position, s.kind))


def classify_structure(swings: list[Swing]) -> Structure:
    """HH_HL when the last two highs and lows both rise, LH_LL when both fall, otherwise range."""
    highs = [s.price for s in swings if s.kind == "high"][-2:]
    lows = [s.price for s in swings if s.kind == "low"][-2:]
    if len(highs) < 2 or len(lows) < 2:
        return "range"
    if highs[1] > highs[0] and lows[1] > lows[0]:
        return "HH_HL"
    if highs[1] < highs[0] and lows[1] < lows[0]:
        return "LH_LL"
    return "range"


def cluster_zones(prices: list[float], tolerance: float) -> list[Zone]:
    """Group sorted prices so that each zone spans at most `tolerance` from its lowest price."""
    zones: list[Zone] = []
    group: list[float] = []
    for price in sorted(prices):
        if group and price - group[0] > tolerance:
            zones.append(Zone(group[0], group[-1], len(group)))
            group = []
        group.append(price)
    if group:
        zones.append(Zone(group[0], group[-1], len(group)))
    return zones


def nearest_zones(zones: list[Zone], price: float) -> tuple[Zone | None, Zone | None]:
    """Return (nearest resistance, nearest support). A zone containing the price counts as both."""
    above = [z for z in zones if z.high >= price]
    below = [z for z in zones if z.low <= price]
    resistance = min(above, key=lambda z: max(0.0, z.low - price), default=None)
    support = min(below, key=lambda z: max(0.0, price - z.high), default=None)
    return resistance, support


def zone_distance(zone: Zone, price: float) -> float:
    """Price distance from `price` to the zone edge; 0 when the price is inside the zone."""
    if zone.low <= price <= zone.high:
        return 0.0
    return zone.low - price if zone.low > price else price - zone.high
