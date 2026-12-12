"""Collect per-timeframe numbers into a `MarketSnapshot`, the only market input Claude receives."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

import pandas as pd
from pydantic import BaseModel, ConfigDict

from src import indicators as ind
from src.config import IndicatorConfig, Settings, VolumeConfig, WyckoffConfig
from src.data import get_closed_bars, server_to_utc
from src.mt5_client import MT5Client, SymbolSpec, Tick, Timeframe

log = logging.getLogger(__name__)

TIMEFRAMES = (Timeframe.W1, Timeframe.D1, Timeframe.H4)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class EmaLevel(_Frozen):
    value: float
    price_above: bool


class SwingPoint(_Frozen):
    kind: str
    time_utc: datetime
    price: float


class KeyZone(_Frozen):
    low: float
    high: float
    touches: int
    distance_atr_d1: float  # from the current mid price; 0 when the price is inside the zone


class BarShape(_Frozen):
    range_atr: float  # (high - low) / ATR of the timeframe
    close_location: float  # 0 = closed at the low, 1 = at the high


class TimeframeSnapshot(_Frozen):
    last_closed_bar_utc: datetime
    close: float
    ema: dict[int, EmaLevel]
    ema_slope_pct: float  # % change of the slope EMA over `ema_slope_lookback` bars
    rsi: float
    atr: float
    atr_pct: float
    swings: list[SwingPoint]  # newest two highs and two lows
    structure: ind.Structure
    direction: ind.Direction
    rel_volume: float | None  # last bar's tick volume / mean of the previous 20 (H4: same time of day)
    bar: BarShape  # last closed bar
    nearest_resistance: KeyZone | None
    nearest_support: KeyZone | None


class VsaBar(_Frozen):
    time_utc: datetime
    rel_volume: float | None
    range_atr: float
    close_location: float
    flags: list[str]


class AnchoredVwap(_Frozen):
    anchor_time_utc: datetime  # D1 bar holding the W1 swing extreme
    anchor_price: float
    value: float
    price_above: bool
    distance_atr_d1: float


class RangeBreak(_Frozen):
    time_utc: datetime
    extreme: float  # the low of a spring candidate or the high of a UTAD candidate
    close: float
    rel_volume: float | None


class TradingRangeSnapshot(_Frozen):
    low: float
    high: float
    bars: int
    start_utc: datetime
    end_utc: datetime
    width_atr_d1: float
    volume_trend: float | None  # relative volume in the second half / first half of the range
    spring_candidate: RangeBreak | None
    utad_candidate: RangeBreak | None


class MarketInfo(_Frozen):
    bid: float
    ask: float
    mid: float
    spread_price: float
    spread_points: int
    tick_age_minutes: float  # how old this symbol's last quote is; large when its market is closed
    server_time: datetime  # broker server clock, shown as-is
    utc_time: datetime
    weekday_utc: str
    sessions: list[str]


class MarketSnapshot(_Frozen):
    symbol: str
    broker_symbol: str
    timeframes: dict[str, TimeframeSnapshot]
    vsa_d1: list[VsaBar]  # newest D1 bars, oldest first
    anchored_vwap: dict[str, AnchoredVwap]  # keys: from_w1_swing_high, from_w1_swing_low
    trading_range_d1: TradingRangeSnapshot | None
    market: MarketInfo
    macro_context: str | None = None

    def to_prompt_json(self) -> str:
        """Compact JSON for the Claude prompt."""
        return self.model_dump_json(exclude_none=True)


def active_sessions(utc_time: pd.Timestamp, sessions_utc: dict[str, tuple[int, int]]) -> list[str]:
    hour = utc_time.hour
    return [name for name, (start, end) in sessions_utc.items() if start <= hour < end]


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None or pd.isna(value) else round(float(value), digits)


def relative_volume_for(frame: pd.DataFrame, timeframe: Timeframe, period: int) -> pd.Series:
    """Intraday bars are compared with the same time of day, daily and weekly bars with the bars before."""
    if timeframe == Timeframe.H4:
        return ind.relative_volume_by_slot(frame["tick_volume"], period)
    return ind.relative_volume(frame["tick_volume"], period)


def timeframe_snapshot(
    frame: pd.DataFrame,
    timeframe: Timeframe,
    cfg: IndicatorConfig,
    volume_cfg: VolumeConfig,
    digits: int,
    price: float,
    atr_d1: float,
) -> TimeframeSnapshot:
    """Indicators for one timeframe of closed bars. Zone distances use the current price and D1 ATR."""
    close = frame["close"]
    last_close = float(close.iloc[-1])
    ema_series = {p: ind.ema(close, p) for p in cfg.ema_periods}
    atr_series = ind.atr(frame, cfg.atr_period)
    last_atr = float(atr_series.iloc[-1])

    slope_ema = ema_series[cfg.ema_slope_period]
    slope = ind.slope_pct(slope_ema, cfg.ema_slope_lookback)
    features = ind.bar_features(frame, atr_series).iloc[-1]
    rel_volume = relative_volume_for(frame, timeframe, volume_cfg.rel_volume_period).iloc[-1]

    swings = ind.find_swings(frame, cfg.fractal_left, cfg.fractal_right)
    structure = ind.classify_structure(swings)
    zones = ind.cluster_zones([s.price for s in swings], cfg.zone_tolerance_atr * last_atr)
    resistance, support = ind.nearest_zones(zones, price)

    def key_zone(zone: ind.Zone | None) -> KeyZone | None:
        if zone is None:
            return None
        return KeyZone(
            low=round(zone.low, digits),
            high=round(zone.high, digits),
            touches=zone.touches,
            distance_atr_d1=round(ind.zone_distance(zone, price) / atr_d1, 2),
        )

    return TimeframeSnapshot(
        last_closed_bar_utc=frame.index[-1].to_pydatetime(),
        close=round(last_close, digits),
        ema={
            p: EmaLevel(value=round(float(s.iloc[-1]), digits), price_above=last_close > float(s.iloc[-1]))
            for p, s in ema_series.items()
        },
        ema_slope_pct=round(slope, 3),
        rsi=round(float(ind.rsi(close, cfg.rsi_period).iloc[-1]), 2),
        atr=round(last_atr, digits),
        atr_pct=round(last_atr / last_close * 100, 3),
        swings=[
            SwingPoint(kind=s.kind, time_utc=s.time.to_pydatetime(), price=round(s.price, digits))
            for s in ind.latest_swings(swings)
        ],
        structure=structure,
        direction=ind.trend_direction(
            last_close, float(slope_ema.iloc[-1]), slope, structure, cfg.direction_min_slope_pct
        ),
        rel_volume=_round(rel_volume),
        bar=BarShape(
            range_atr=round(float(features["range_atr"]), 2),
            close_location=round(float(features["close_location"]), 2),
        ),
        nearest_resistance=key_zone(resistance),
        nearest_support=key_zone(support),
    )


def vsa_snapshot(d1: pd.DataFrame, atr_period: int, cfg: VolumeConfig) -> list[VsaBar]:
    """Bar shape, relative volume and VSA flags of the newest `vsa_recent_bars` D1 bars."""
    features = ind.bar_features(d1, ind.atr(d1, atr_period))
    rel_volume = ind.relative_volume(d1["tick_volume"], cfg.rel_volume_period)
    flags = ind.vsa_flags(
        d1,
        features,
        rel_volume,
        narrow_range_atr=cfg.narrow_range_atr,
        high_volume=cfg.high_volume,
        climax_volume=cfg.climax_volume,
        extreme_lookback=cfg.extreme_lookback,
        upthrust_max_close_location=cfg.upthrust_max_close_location,
        stopping_min_close_location=cfg.stopping_min_close_location,
    )
    return [
        VsaBar(
            time_utc=time.to_pydatetime(),
            rel_volume=_round(rel_volume.loc[time]),
            range_atr=round(float(features.at[time, "range_atr"]), 2),
            close_location=round(float(features.at[time, "close_location"]), 2),
            flags=[name for name in ind.VSA_FLAGS if bool(flags.at[time, name])],
        )
        for time in d1.index[-cfg.vsa_recent_bars :]
    ]


def anchored_vwap_snapshot(
    w1: pd.DataFrame, d1: pd.DataFrame, cfg: IndicatorConfig, digits: int, price: float, atr_d1: float
) -> dict[str, AnchoredVwap]:
    """VWAP on D1 bars anchored at the newest confirmed W1 swing high and swing low.

    The anchor is the D1 bar inside that week holding the week's extreme.
    """
    swings = ind.find_swings(w1, cfg.fractal_left, cfg.fractal_right)
    out: dict[str, AnchoredVwap] = {}
    for kind in ("high", "low"):
        latest = next((s for s in reversed(swings) if s.kind == kind), None)
        if latest is None:
            continue
        if latest.time < d1.index[0]:
            # Part of the swing week is missing from D1, so its extreme bar may be too.
            log.info("anchored VWAP from W1 swing %s skipped: week %s predates D1 history", kind, latest.time.date())
            continue
        position = ind.extreme_position(d1, latest.time, latest.time + pd.Timedelta(days=7), kind)
        value = None if position is None else ind.anchored_vwap(d1, position)
        if value is None:
            log.info("anchored VWAP from W1 swing %s skipped: no D1 bars or no volume", kind)
            continue
        anchor_price = float(d1[kind].iloc[position])
        if abs(anchor_price - latest.price) > 10 ** -digits:
            log.warning(
                "W1 swing %s %s differs from its D1 extreme %s; check server_utc_offset_hours",
                kind,
                latest.price,
                anchor_price,
            )
        out[f"from_w1_swing_{kind}"] = AnchoredVwap(
            anchor_time_utc=d1.index[position].to_pydatetime(),
            anchor_price=round(anchor_price, digits),
            value=round(value, digits),
            price_above=price > value,
            distance_atr_d1=round(abs(price - value) / atr_d1, 2),
        )
    return out


def trading_range_snapshot(
    d1: pd.DataFrame, atr_d1: float, volume_cfg: VolumeConfig, cfg: WyckoffConfig, digits: int
) -> TradingRangeSnapshot | None:
    """The D1 sideways range and any fresh spring or UTAD candidate, or None when price is trending."""
    rel_volume = ind.relative_volume(d1["tick_volume"], volume_cfg.rel_volume_period)
    found = ind.find_trading_range(
        d1,
        atr_d1,
        rel_volume,
        min_bars=cfg.range_min_bars,
        max_bars=cfg.range_max_bars,
        max_width_atr=cfg.range_max_width_atr,
        recent_bars=cfg.recent_bars,
    )
    if found is None:
        return None

    def range_break(position: int | None, column: str) -> RangeBreak | None:
        if position is None:
            return None
        return RangeBreak(
            time_utc=d1.index[position].to_pydatetime(),
            extreme=round(float(d1[column].iloc[position]), digits),
            close=round(float(d1["close"].iloc[position]), digits),
            rel_volume=_round(rel_volume.iloc[position]),
        )

    return TradingRangeSnapshot(
        low=round(found.low, digits),
        high=round(found.high, digits),
        bars=found.bars,
        start_utc=d1.index[found.start].to_pydatetime(),
        end_utc=d1.index[found.end].to_pydatetime(),
        width_atr_d1=round((found.high - found.low) / atr_d1, 2),
        volume_trend=_round(found.volume_trend),
        spring_candidate=range_break(found.spring_position, "low"),
        utad_candidate=range_break(found.utad_position, "high"),
    )


def server_now(client: MT5Client, settings: Settings) -> int:
    """Newest tick time across all configured symbols, as the broker server clock.

    BTCUSD trades at weekends, so with it configured this keeps moving while gold is closed and
    gold's Friday bars are then correctly treated as closed.
    """
    return max(
        client.tick(client.resolve_symbol(base, cfg.broker_symbol).name).time_server
        for base, cfg in settings.app.symbols.items()
    )


@dataclass(frozen=True)
class MarketFrames:
    """Everything fetched from the broker for one symbol at one moment."""

    spec: SymbolSpec
    tick: Tick
    now_server: int
    frames: dict[Timeframe, pd.DataFrame]  # closed bars, UTC-indexed

    @property
    def w1(self) -> pd.DataFrame:
        return self.frames[Timeframe.W1]

    @property
    def d1(self) -> pd.DataFrame:
        return self.frames[Timeframe.D1]

    @property
    def h4(self) -> pd.DataFrame:
        return self.frames[Timeframe.H4]


def fetch_frames(client: MT5Client, settings: Settings, base_symbol: str, now_server: int | None = None) -> MarketFrames:
    """Resolve the broker symbol, read its tick and the closed W1/D1/H4 bars as of `now_server`."""
    app = settings.app
    sym_cfg = app.symbols[base_symbol]
    spec = client.resolve_symbol(base_symbol, sym_cfg.broker_symbol)
    tick = client.tick(spec.name)
    now = max(now_server if now_server is not None else server_now(client, settings), tick.time_server)
    frames = {
        tf: get_closed_bars(
            client,
            spec.name,
            tf,
            now,
            app.data.bars,
            app.data.min_bars,
            app.data.server_utc_offset_hours,
            sym_cfg.merge_sunday_d1,
        )
        for tf in TIMEFRAMES
    }
    return MarketFrames(spec, tick, now, frames)


def build_snapshot(
    client: MT5Client, settings: Settings, base_symbol: str, now_server: int | None = None
) -> MarketSnapshot:
    """Fetch closed W1/D1/H4 bars for one symbol and compute every number Claude will see."""
    return snapshot_from_frames(fetch_frames(client, settings, base_symbol, now_server), settings, base_symbol)


def snapshot_from_frames(market: MarketFrames, settings: Settings, base_symbol: str) -> MarketSnapshot:
    """Every number Claude will see, computed from already fetched bars and tick."""
    app = settings.app
    offset = app.data.server_utc_offset_hours
    spec, tick, now, frames = market.spec, market.tick, market.now_server, market.frames

    mid = (tick.bid + tick.ask) / 2
    d1 = frames[Timeframe.D1]
    atr_d1 = float(ind.atr(d1, app.indicators.atr_period).iloc[-1])
    utc_now = server_to_utc(now, offset)
    log.info("snapshot %s (%s) at %s UTC", base_symbol, spec.name, utc_now.isoformat())

    return MarketSnapshot(
        symbol=base_symbol,
        broker_symbol=spec.name,
        timeframes={
            tf.value: timeframe_snapshot(frames[tf], tf, app.indicators, app.volume, spec.digits, mid, atr_d1)
            for tf in TIMEFRAMES
        },
        vsa_d1=vsa_snapshot(d1, app.indicators.atr_period, app.volume),
        anchored_vwap=anchored_vwap_snapshot(frames[Timeframe.W1], d1, app.indicators, spec.digits, mid, atr_d1),
        trading_range_d1=trading_range_snapshot(d1, atr_d1, app.volume, app.wyckoff, spec.digits),
        market=MarketInfo(
            bid=tick.bid,
            ask=tick.ask,
            mid=round(mid, spec.digits),
            spread_price=round(tick.ask - tick.bid, spec.digits),
            spread_points=round((tick.ask - tick.bid) / spec.point),
            tick_age_minutes=round((now - tick.time_server) / 60, 1),
            server_time=pd.Timestamp(now, unit="s").to_pydatetime(),
            utc_time=utc_now.to_pydatetime(),
            weekday_utc=WEEKDAYS[utc_now.weekday()],
            sessions=active_sessions(utc_now, app.sessions_utc),
        ),
        macro_context=app.macro_context or None,
    )
