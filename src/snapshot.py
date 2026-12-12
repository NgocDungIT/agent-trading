"""Collect per-timeframe numbers into a `MarketSnapshot`, the only market input Claude receives."""

from __future__ import annotations

import logging
from datetime import datetime

import pandas as pd
from pydantic import BaseModel, ConfigDict

from src import indicators as ind
from src.config import IndicatorConfig, Settings
from src.data import get_closed_bars, server_to_utc
from src.mt5_client import MT5Client, Timeframe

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
    nearest_resistance: KeyZone | None
    nearest_support: KeyZone | None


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
    market: MarketInfo
    macro_context: str | None = None

    def to_prompt_json(self) -> str:
        """Compact JSON for the Claude prompt."""
        return self.model_dump_json(exclude_none=True)


def active_sessions(utc_time: pd.Timestamp, sessions_utc: dict[str, tuple[int, int]]) -> list[str]:
    hour = utc_time.hour
    return [name for name, (start, end) in sessions_utc.items() if start <= hour < end]


def timeframe_snapshot(
    frame: pd.DataFrame,
    cfg: IndicatorConfig,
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

    swings = ind.find_swings(frame, cfg.fractal_left, cfg.fractal_right)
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
        ema_slope_pct=round(ind.slope_pct(ema_series[cfg.ema_slope_period], cfg.ema_slope_lookback), 3),
        rsi=round(float(ind.rsi(close, cfg.rsi_period).iloc[-1]), 2),
        atr=round(last_atr, digits),
        atr_pct=round(last_atr / last_close * 100, 3),
        swings=[
            SwingPoint(kind=s.kind, time_utc=s.time.to_pydatetime(), price=round(s.price, digits))
            for s in ind.latest_swings(swings)
        ],
        structure=ind.classify_structure(swings),
        nearest_resistance=key_zone(resistance),
        nearest_support=key_zone(support),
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


def build_snapshot(
    client: MT5Client, settings: Settings, base_symbol: str, now_server: int | None = None
) -> MarketSnapshot:
    """Fetch closed W1/D1/H4 bars for one symbol and compute every number Claude will see."""
    app = settings.app
    sym_cfg = app.symbols[base_symbol]
    offset = app.data.server_utc_offset_hours

    spec = client.resolve_symbol(base_symbol, sym_cfg.broker_symbol)
    tick = client.tick(spec.name)
    now = max(now_server if now_server is not None else server_now(client, settings), tick.time_server)
    frames = {
        tf: get_closed_bars(client, spec.name, tf, now, app.data.bars, app.data.min_bars, offset)
        for tf in TIMEFRAMES
    }

    mid = (tick.bid + tick.ask) / 2
    atr_d1 = float(ind.atr(frames[Timeframe.D1], app.indicators.atr_period).iloc[-1])
    utc_now = server_to_utc(now, offset)
    log.info("snapshot %s (%s) at %s UTC", base_symbol, spec.name, utc_now.isoformat())

    return MarketSnapshot(
        symbol=base_symbol,
        broker_symbol=spec.name,
        timeframes={
            tf.value: timeframe_snapshot(frames[tf], app.indicators, spec.digits, mid, atr_d1) for tf in TIMEFRAMES
        },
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
