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


# --- Trend direction, volume and Wyckoff range facts ------------------------------------------------

Direction = Literal["up", "down", "neutral"]


@dataclass(frozen=True)
class TradingRange:
    low: float
    high: float
    bars: int
    start: int  # row position of the first bar in the range
    end: int  # row position of the last bar in the range
    volume_trend: float | None  # mean relative volume of the second half / first half
    spring_position: int | None  # newest recent bar that dipped below `low` and closed back inside
    utad_position: int | None  # newest recent bar that poked above `high` and closed back inside


def trend_direction(close: float, ema_value: float, slope: float, structure: Structure, min_slope_pct: float) -> Direction:
    """`up` when price is above the EMA, the EMA rises faster than `min_slope_pct` and the swing
    structure is not falling; `down` is the mirror; anything else is `neutral`."""
    if close > ema_value and slope > min_slope_pct and structure != "LH_LL":
        return "up"
    if close < ema_value and slope < -min_slope_pct and structure != "HH_HL":
        return "down"
    return "neutral"


def relative_volume(volume: pd.Series, period: int = 20) -> pd.Series:
    """Volume divided by the mean of the `period` bars before it (the bar itself is excluded).

    NaN until `period` earlier bars exist or when their mean is zero.
    """
    prior_mean = volume.rolling(period).mean().shift(1)
    return volume / prior_mean.where(prior_mean > 0)


def relative_volume_by_slot(volume: pd.Series, period: int = 20) -> pd.Series:
    """Like `relative_volume`, but each bar is compared only with bars that opened at the same time
    of day, so intraday sessions with naturally thin volume do not read as quiet. Needs a
    DatetimeIndex."""
    index = pd.DatetimeIndex(volume.index)
    slot = index.hour * 60 + index.minute
    prior_mean = volume.groupby(slot).transform(lambda s: s.rolling(period).mean().shift(1))
    return volume / prior_mean.where(prior_mean > 0)


def bar_features(frame: pd.DataFrame, atr_series: pd.Series) -> pd.DataFrame:
    """`range_atr` = (high - low) / ATR; `close_location` = (close - low) / (high - low), 0.5 for a
    bar with no range."""
    span = frame["high"] - frame["low"]
    location = ((frame["close"] - frame["low"]) / span.where(span > 0)).fillna(0.5)
    return pd.DataFrame({"range_atr": span / atr_series, "close_location": location}, index=frame.index)


VSA_FLAGS = ("no_demand", "no_supply", "upthrust", "stopping_volume")


def vsa_flags(
    frame: pd.DataFrame,
    features: pd.DataFrame,
    rel_volume: pd.Series,
    *,
    narrow_range_atr: float,
    high_volume: float,
    climax_volume: float,
    extreme_lookback: int,
    upthrust_max_close_location: float,
    stopping_min_close_location: float,
) -> pd.DataFrame:
    """Boolean Volume Spread Analysis flags per bar. Every flag uses only the bar and those before it.

    - no_demand: up close, narrow range, volume below each of the two previous bars.
    - no_supply: the same for a down close.
    - upthrust: new high above the previous `extreme_lookback` bars, weak close, high volume.
    - stopping_volume: new low below the previous `extreme_lookback` bars, close off the low, climax volume.
    """
    close, volume = frame["close"], frame["tick_volume"]
    narrow = features["range_atr"] <= narrow_range_atr
    quiet = (volume < volume.shift(1)) & (volume < volume.shift(2))
    prior_high = frame["high"].rolling(extreme_lookback).max().shift(1)
    prior_low = frame["low"].rolling(extreme_lookback).min().shift(1)
    location = features["close_location"]
    return pd.DataFrame(
        {
            "no_demand": (close > close.shift(1)) & narrow & quiet,
            "no_supply": (close < close.shift(1)) & narrow & quiet,
            "upthrust": (frame["high"] > prior_high)
            & (location <= upthrust_max_close_location)
            & (rel_volume >= high_volume),
            "stopping_volume": (frame["low"] < prior_low)
            & (location >= stopping_min_close_location)
            & (rel_volume >= climax_volume),
        },
        index=frame.index,
    )


def extreme_position(frame: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, kind: SwingKind) -> int | None:
    """Row position of the highest high (`kind="high"`) or lowest low among bars opening in
    [start, end); the first such bar on a tie. None when no bar falls in the window."""
    mask = (frame.index >= start) & (frame.index < end)
    if not mask.any():
        return None
    window = frame.loc[mask, kind]
    label = window.idxmax() if kind == "high" else window.idxmin()
    return int(frame.index.get_loc(label))


def anchored_vwap(frame: pd.DataFrame, start: int) -> float | None:
    """Volume-weighted typical price (high + low + close) / 3 from row `start` to the last bar.
    None when that span has no volume."""
    span = frame.iloc[start:]
    volume = span["tick_volume"]
    total = float(volume.sum())
    if total <= 0:
        return None
    typical = (span["high"] + span["low"] + span["close"]) / 3
    return float((typical * volume).sum() / total)


def find_trading_range(
    frame: pd.DataFrame,
    atr_value: float,
    rel_volume: pd.Series,
    *,
    min_bars: int,
    max_bars: int,
    max_width_atr: float,
    recent_bars: int,
) -> TradingRange | None:
    """The longest sideways window that ends `recent_bars` before the last bar.

    The window holds between `min_bars` and `max_bars` bars and its high-low span is at most
    `max_width_atr` x `atr_value`. The newest `recent_bars` bars stay outside the window so that a
    fresh break of its edge (spring or UTAD candidate) can be measured against it.
    """
    end = len(frame) - recent_bars - 1
    if end + 1 < min_bars:
        return None
    highs, lows = frame["high"].to_numpy(dtype=float), frame["low"].to_numpy(dtype=float)
    limit = max_width_atr * atr_value
    best = None
    for length in range(min_bars, min(max_bars, end + 1) + 1):
        start = end - length + 1
        top, bottom = highs[start : end + 1].max(), lows[start : end + 1].min()
        if top - bottom > limit:
            break  # a longer window only widens
        best = (start, top, bottom)
    if best is None:
        return None
    start, top, bottom = best

    half = (end - start + 1) // 2
    window_volume = rel_volume.iloc[start : end + 1]
    first, second = window_volume.iloc[:half].mean(), window_volume.iloc[half:].mean()
    volume_trend = float(second / first) if pd.notna(first) and pd.notna(second) and first > 0 else None

    closes = frame["close"].to_numpy(dtype=float)
    recent = range(end + 1, len(frame))
    springs = [i for i in recent if lows[i] < bottom and bottom <= closes[i] <= top]
    utads = [i for i in recent if highs[i] > top and bottom <= closes[i] <= top]
    return TradingRange(
        low=float(bottom),
        high=float(top),
        bars=end - start + 1,
        start=start,
        end=end,
        volume_trend=volume_trend,
        spring_position=springs[-1] if springs else None,
        utad_position=utads[-1] if utads else None,
    )
