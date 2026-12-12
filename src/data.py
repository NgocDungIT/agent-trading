"""Fetch closed candles and normalise them to a UTC-indexed DataFrame."""

from __future__ import annotations

import pandas as pd

from src.mt5_client import MT5Client, MT5Error, Timeframe

OHLC = ["open", "high", "low", "close"]


class InsufficientDataError(MT5Error):
    """Fewer closed bars than required."""


class BadDataError(MT5Error):
    """Rates are unsorted, duplicated or contain impossible values."""


def server_to_utc(time_server: int, utc_offset_hours: int) -> pd.Timestamp:
    """Convert broker server epoch seconds to a UTC timestamp.

    A fixed whole-hour offset cannot follow brokers that switch daylight saving time.
    """
    return pd.Timestamp(time_server - utc_offset_hours * 3_600, unit="s", tz="UTC")


def estimate_utc_offset_hours(fresh_time_server: int, utc_epoch: float) -> int:
    """Server-clock offset implied by a tick that arrived just now (only meaningful while the market trades)."""
    return round((fresh_time_server - utc_epoch) / 3_600)


def merge_sunday_into_monday(done: pd.DataFrame) -> pd.DataFrame:
    """Fold each Sunday D1 bar (server clock) into the Monday bar that follows it.

    Markets that open late on Sunday leave a stub bar of an hour or two. Left alone it reads as a
    quiet, narrow day and drags ATR, swings and relative volume. The merged bar keeps Sunday's open
    time and open price, the wider high/low, Monday's close and spread, and the summed volume. A
    Sunday bar whose Monday is not closed yet is dropped, so it joins the Monday bar once that closes.
    """
    weekday = pd.to_datetime(done["time"], unit="s").dt.day_of_week.to_numpy()
    rows = done.reset_index(drop=True)
    keep: list[pd.Series] = []
    i = 0
    while i < len(rows):
        bar = rows.iloc[i]
        if weekday[i] != 6:
            keep.append(bar)
            i += 1
            continue
        if i + 1 < len(rows) and rows.at[i + 1, "time"] - bar["time"] == Timeframe.D1.seconds:
            monday = rows.iloc[i + 1].copy()
            monday["time"] = bar["time"]
            monday["open"] = bar["open"]
            monday["high"] = max(bar["high"], monday["high"])
            monday["low"] = min(bar["low"], monday["low"])
            for column in ("tick_volume", "real_volume"):
                if column in rows:
                    monday[column] = bar[column] + monday[column]
            keep.append(monday)
            i += 2
        else:
            i += 1  # no closed Monday right after it: drop the stub
    return pd.DataFrame(keep, columns=done.columns).astype(done.dtypes.to_dict())


def closed_bars(
    raw: pd.DataFrame,
    timeframe: Timeframe,
    now_server: int,
    count: int,
    min_bars: int,
    utc_offset_hours: int,
    merge_sunday: bool = False,
) -> pd.DataFrame:
    """Keep only bars that have closed by `now_server`, return the last `count` of them.

    With `merge_sunday`, D1 Sunday stubs are folded into Monday first (see `merge_sunday_into_monday`).
    The result is indexed by bar open time in UTC and has columns open/high/low/close/tick_volume/spread.
    """
    _validate(raw)
    done = raw[raw["time"] + timeframe.seconds <= now_server]
    if merge_sunday and timeframe == Timeframe.D1:
        done = merge_sunday_into_monday(done)
    done = done.tail(count)
    if len(done) < min_bars:
        raise InsufficientDataError(f"{timeframe.value}: {len(done)} closed bars, need at least {min_bars}")
    frame = done[OHLC + ["tick_volume", "spread"]].astype(float)
    frame.index = pd.to_datetime(done["time"] - utc_offset_hours * 3_600, unit="s", utc=True)
    frame.index.name = "time_utc"
    return frame


def get_closed_bars(
    client: MT5Client,
    symbol: str,
    timeframe: Timeframe,
    now_server: int,
    count: int,
    min_bars: int,
    utc_offset_hours: int,
    merge_sunday: bool = False,
) -> pd.DataFrame:
    """Fetch `count` + 1 bars (the newest may still be forming) and return the closed ones."""
    raw = client.get_rates(symbol, timeframe, count + 1)
    return closed_bars(raw, timeframe, now_server, count, min_bars, utc_offset_hours, merge_sunday)


def _validate(raw: pd.DataFrame) -> None:
    missing = {"time", *OHLC} - set(raw.columns)
    if missing:
        raise BadDataError(f"rates missing columns {sorted(missing)}")
    if raw[["time", *OHLC]].isna().any().any():
        raise BadDataError("rates contain NaN values")
    if not raw["time"].is_monotonic_increasing or raw["time"].duplicated().any():
        raise BadDataError("rate times are not strictly increasing")
    if (raw["high"] < raw["low"]).any():
        raise BadDataError("rates contain high < low")
