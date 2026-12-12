"""Long-term pullback strategy as pure functions, shared by the live bot and the backtest.

Long rules (shorts mirror them):
- W1 and D1 point up (W1 neutral halves the size; W1 against D1 or D1 neutral means no trade).
- A D1 pullback reaches the EMA20-EMA50 band, or a nearby D1 support zone, on quiet tick volume.
- An H4 close above the latest H4 swing high formed during the pullback triggers the entry.
- SL sits beyond the pullback extreme, kept within [1, 3] x ATR D1. Opposing support/resistance
  zones do not block the entry; R:R comes from TP1 at `tp1_r` (>= `min_rr`, enforced by config).
- Half the position closes at 2R and the stop moves to entry (unless already better); a chandelier
  stop then trails the rest. Stops only ever move in the position's favour.

Every function sees only the closed bars it is given.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

import pandas as pd

from src import indicators as ind
from src.config import AppSettings, IndicatorConfig, StrategyConfig

Side = Literal["long", "short"]

# Reasons that mean the trend itself no longer supports an earlier setup.
TREND_REASONS = frozenset({"d1_neutral", "w1_against_d1"})


def sign(side: Side) -> int:
    return 1 if side == "long" else -1


@dataclass(frozen=True)
class Setup:
    side: Side
    size: float  # multiplier of risk_per_trade_pct
    found_at: pd.Timestamp  # open time of the D1 bar that completed the setup
    swing_time: pd.Timestamp  # open time of the D1 swing bar where the pullback started
    pullback_start: pd.Timestamp  # open time of the first D1 bar after the swing bar
    pullback_extreme: float  # lowest low (long) or highest high (short) since that swing


@dataclass(frozen=True)
class EntryPlan:
    side: Side
    size: float
    entry: float
    sl: float
    tp1: float
    risk_distance: float  # |entry - sl| in price


@dataclass(frozen=True)
class Fill:
    time: pd.Timestamp
    price: float
    fraction: float  # share of the original position closed
    reason: Literal["tp1", "stop", "end"]


@dataclass(frozen=True)
class Position:
    side: Side
    size: float
    entry: float
    sl: float
    tp1: float
    risk_distance: float
    opened_at: pd.Timestamp
    extreme: float  # best price reached since entry (high for long, low for short)
    remaining: float = 1.0
    tp1_done: bool = False
    fills: tuple[Fill, ...] = ()

    @property
    def closed(self) -> bool:
        return self.remaining <= 1e-9

    @property
    def r_multiple(self) -> float:
        """Realised R of the closed parts, in units of the initial risk."""
        s = sign(self.side)
        return sum(f.fraction * s * (f.price - self.entry) / self.risk_distance for f in self.fills)


def open_position(plan: EntryPlan, opened_at: pd.Timestamp) -> Position:
    return Position(
        side=plan.side,
        size=plan.size,
        entry=plan.entry,
        sl=plan.sl,
        tp1=plan.tp1,
        risk_distance=plan.risk_distance,
        opened_at=opened_at,
        extreme=plan.entry,
    )


def close_position(pos: Position, time: pd.Timestamp, price: float, reason: str) -> Position:
    """Close whatever is left of the position at `price`."""
    return replace(pos, remaining=0.0, fills=pos.fills + (Fill(time, price, pos.remaining, reason),))


def timeframe_direction(frame: pd.DataFrame, cfg: IndicatorConfig) -> ind.Direction:
    """Trend direction of one timeframe: close vs the slope EMA, its slope and the swing structure."""
    close = frame["close"]
    slow = ind.ema(close, cfg.ema_slope_period)
    structure = ind.classify_structure(ind.find_swings(frame, cfg.fractal_left, cfg.fractal_right))
    slope = ind.slope_pct(slow, cfg.ema_slope_lookback)
    return ind.trend_direction(float(close.iloc[-1]), float(slow.iloc[-1]), slope, structure, cfg.direction_min_slope_pct)


def key_zones(frame: pd.DataFrame, cfg: IndicatorConfig) -> list[ind.Zone]:
    """Support/resistance zones from the timeframe's swings, clustered within `zone_tolerance_atr`."""
    atr_value = float(ind.atr(frame, cfg.atr_period).iloc[-1])
    swings = ind.find_swings(frame, cfg.fractal_left, cfg.fractal_right)
    return ind.cluster_zones([s.price for s in swings], cfg.zone_tolerance_atr * atr_value)


def find_pullback_setup(w1: pd.DataFrame, d1: pd.DataFrame, app: AppSettings) -> tuple[Setup | None, str]:
    """A setup when the last closed D1 bar completes a pullback in the W1/D1 trend, else the reason why not."""
    w1_dir = timeframe_direction(w1, app.indicators)
    d1_dir = timeframe_direction(d1, app.indicators)
    if d1_dir == "neutral":
        return None, "d1_neutral"
    if w1_dir == "neutral":
        size = app.rules.partial_size_multiplier
    elif w1_dir == d1_dir:
        size = app.rules.full_size_multiplier
    else:
        return None, "w1_against_d1"
    side: Side = "long" if d1_dir == "up" else "short"
    s = sign(side)
    cfg = app.strategy

    close = d1["close"]
    atr_series = ind.atr(d1, app.indicators.atr_period)
    atr_value = float(atr_series.iloc[-1])
    fast = float(ind.ema(close, cfg.pullback_ema_fast).iloc[-1])
    slow = float(ind.ema(close, cfg.pullback_ema_slow).iloc[-1])

    recent_extreme = _pullback_side_extreme(d1.iloc[-cfg.pullback_lookback_d1 :], side)
    buffer = cfg.pullback_buffer_atr * atr_value
    band_edge = max(fast, slow) + buffer if side == "long" else min(fast, slow) - buffer
    if s * (recent_extreme - band_edge) > 0 and not _touched_trend_zone(d1, side, recent_extreme, atr_value, app):
        return None, "no_pullback"

    kind = "high" if side == "long" else "low"
    swings = ind.find_swings(d1, app.indicators.fractal_left, app.indicators.fractal_right)
    swing = next((x for x in reversed(swings) if x.kind == kind), None)
    if swing is None:
        return None, "no_swing"
    after_swing = swing.position + 1
    pullback_extreme = _pullback_side_extreme(d1.iloc[after_swing:], side)

    if cfg.volume_filter:
        rel = ind.relative_volume(d1["tick_volume"], app.volume.rel_volume_period).iloc[after_swing:]
        mean_rel = rel.mean()
        if pd.isna(mean_rel) or mean_rel >= cfg.pullback_max_rel_volume:
            return None, "pullback_volume_high"
        range_atr = ind.bar_features(d1, atr_series)["range_atr"].iloc[after_swing:]
        against = s * close.diff().iloc[after_swing:] < 0
        if (against & (rel >= app.volume.climax_volume) & (range_atr >= cfg.pullback_wide_range_atr)).any():
            return None, "pullback_climax_bar"

    return Setup(side, size, d1.index[-1], swing.time, d1.index[after_swing], pullback_extreme), "setup"


def _pullback_side_extreme(bars: pd.DataFrame, side: Side) -> float:
    """The extreme on the pullback side: lowest low for a long, highest high for a short."""
    return float(bars["low"].min() if side == "long" else bars["high"].max())


def _touched_trend_zone(d1: pd.DataFrame, side: Side, recent_extreme: float, atr_value: float, app: AppSettings) -> bool:
    """Did the pullback reach the nearest D1 zone wholly on the trend side of the last close
    (support below it for a long) that sits within `support_zone_max_distance_atr` of it?"""
    last_close = float(d1["close"].iloc[-1])
    zones = key_zones(d1, app.indicators)
    if side == "long":
        candidates = [z for z in zones if z.high <= last_close]  # support wholly below the close
    else:
        candidates = [z for z in zones if z.low >= last_close]
    if not candidates:
        return False
    zone = min(candidates, key=lambda z: ind.zone_distance(z, last_close))
    if ind.zone_distance(zone, last_close) > app.strategy.support_zone_max_distance_atr * atr_value:
        return False
    return recent_extreme <= zone.high if side == "long" else recent_extreme >= zone.low


def update_setup(active: Setup | None, w1: pd.DataFrame, d1: pd.DataFrame, app: AppSettings) -> tuple[Setup | None, str]:
    """Run at each D1 close: a fresh setup replaces the active one; a W1/D1 trend that no longer
    supports its side cancels it; an active setup otherwise lives for `setup_expiry_d1_bars` D1 bars."""
    found, reason = find_pullback_setup(w1, d1, app)
    if found is not None:
        return found, reason
    if active is None or reason in TREND_REASONS:
        return None, reason
    if timeframe_direction(d1, app.indicators) != ("up" if active.side == "long" else "down"):
        return None, "trend_changed"
    if int((d1.index > active.found_at).sum()) >= app.strategy.setup_expiry_d1_bars:
        return None, "setup_expired"
    return active, reason


def h4_trigger(h4: pd.DataFrame, setup: Setup, cfg: IndicatorConfig) -> bool:
    """True when the last closed H4 bar closes beyond the newest H4 swing (high for a long) that
    formed during the pullback (from the first D1 bar after the swing bar), having closed at or
    inside it on the bar before."""
    s = sign(setup.side)
    kind = "high" if setup.side == "long" else "low"
    swings = [
        x
        for x in ind.find_swings(h4, cfg.fractal_left, cfg.fractal_right)
        if x.kind == kind and x.time >= setup.pullback_start
    ]
    if not swings or len(h4) < 2:
        return False
    level = swings[-1].price
    last, prev = float(h4["close"].iloc[-1]), float(h4["close"].iloc[-2])
    return s * (last - level) > 0 and s * (prev - level) <= 0


def plan_entry(setup: Setup, entry: float, atr_d1: float, app: AppSettings) -> tuple[EntryPlan | None, str]:
    """SL and TP1 for a fill at `entry`, or the reason the stop cannot be placed."""
    s = sign(setup.side)
    cfg, risk = app.strategy, app.risk
    raw_sl = setup.pullback_extreme - s * cfg.sl_buffer_atr * atr_d1
    distance = s * (entry - raw_sl)
    if distance <= 0:
        return None, "entry_beyond_stop"
    if distance > risk.sl_max_atr_d1 * atr_d1:
        return None, "sl_too_wide"
    distance = max(distance, risk.sl_min_atr_d1 * atr_d1)
    return (
        EntryPlan(
            side=setup.side,
            size=setup.size,
            entry=entry,
            sl=entry - s * distance,
            tp1=entry + s * cfg.tp1_r * distance,
            risk_distance=distance,
        ),
        "entry",
    )


def manage_position(
    pos: Position,
    time: pd.Timestamp,
    open_: float,
    high: float,
    low: float,
    atr_d1: float,
    tp1_fraction: float,
    trail_atr_d1: float,
) -> Position:
    """Apply one closed H4 bar to an open position, then tighten the stop for the next bar.

    Prices are the ones the position exits at (bid for a long, ask for a short). When one bar
    reaches both the stop and TP1, the stop is assumed to fill first; when TP1 fills, a return to
    the entry inside the same bar is assumed to stop out the rest at break-even. A bar opening
    beyond a level fills at the open (gap).
    """
    s = sign(pos.side)
    best, worst = (high, low) if pos.side == "long" else (low, high)

    def stop_hit(price: float, sl: float) -> bool:
        return s * (price - sl) <= 0

    def tp1_hit(price: float) -> bool:
        return not pos.tp1_done and s * (price - pos.tp1) >= 0

    def take_tp1(p: Position, price: float) -> Position:
        part = min(tp1_fraction, p.remaining)
        fill = Fill(time, price, part, "tp1")
        breakeven = max(p.sl, p.entry) if p.side == "long" else min(p.sl, p.entry)
        return replace(p, remaining=p.remaining - part, tp1_done=True, sl=breakeven, fills=p.fills + (fill,))

    if stop_hit(open_, pos.sl):
        return close_position(pos, time, open_, "stop")
    if tp1_hit(open_):
        pos = take_tp1(pos, open_)
    elif stop_hit(worst, pos.sl):
        return close_position(pos, time, pos.sl, "stop")
    elif tp1_hit(best):
        pos = take_tp1(pos, pos.tp1)
    if pos.tp1_done and stop_hit(worst, pos.sl) and pos.fills[-1].time == time:
        return close_position(pos, time, pos.sl, "stop")

    extreme = max(pos.extreme, best) if pos.side == "long" else min(pos.extreme, best)
    sl = pos.sl
    if pos.tp1_done:  # the chandelier trails only the remainder left after TP1
        trail = extreme - s * trail_atr_d1 * atr_d1
        sl = trail if s * (trail - pos.sl) > 0 else pos.sl
    return replace(pos, extreme=extreme, sl=sl)


def manage_position_on_bar(
    pos: Position,
    time: pd.Timestamp,
    open_: float,
    high: float,
    low: float,
    spread: float,
    atr_d1: float,
    cfg: StrategyConfig,
) -> Position:
    """`manage_position` on a broker bar (bid prices): a short exits at ask, so its prices shift by
    the bar's spread."""
    shift = spread if pos.side == "short" else 0.0
    return manage_position(
        pos, time, open_ + shift, high + shift, low + shift, atr_d1, cfg.tp1_close_fraction, cfg.trail_atr_d1
    )
