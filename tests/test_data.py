import pandas as pd
import pytest

from src.data import BadDataError, InsufficientDataError, closed_bars, estimate_utc_offset_hours
from src.mt5_client import Timeframe
from tests.conftest import FORMING_OPEN, NOW_SERVER, synthetic_rates


@pytest.mark.parametrize("tf", list(Timeframe))
def test_forming_bar_is_dropped(tf):
    raw = synthetic_rates(tf, 50, 100.0, FORMING_OPEN[tf])
    out = closed_bars(raw, tf, NOW_SERVER, count=40, min_bars=40, utc_offset_hours=0)
    assert len(out) == 40
    assert out.index[-1] == (FORMING_OPEN[tf] - pd.Timedelta(seconds=tf.seconds)).tz_localize("UTC")


def test_bar_closing_exactly_now_counts_as_closed():
    raw = synthetic_rates(Timeframe.H4, 10, 100.0, FORMING_OPEN[Timeframe.H4])
    now = int((FORMING_OPEN[Timeframe.H4] + pd.Timedelta(hours=4)).timestamp())
    assert len(closed_bars(raw, Timeframe.H4, now, count=10, min_bars=10, utc_offset_hours=0)) == 10


def test_server_offset_shifts_index_to_utc():
    raw = synthetic_rates(Timeframe.H4, 10, 100.0, FORMING_OPEN[Timeframe.H4])
    out = closed_bars(raw, Timeframe.H4, NOW_SERVER, count=5, min_bars=5, utc_offset_hours=2)
    expected_server = FORMING_OPEN[Timeframe.H4] - pd.Timedelta(hours=4)
    assert out.index[-1] == (expected_server - pd.Timedelta(hours=2)).tz_localize("UTC")


@pytest.mark.parametrize(("offset", "drift_seconds"), [(0, 5), (2, -40), (-5, 90)])
def test_estimate_utc_offset_from_fresh_tick(offset, drift_seconds):
    utc_epoch = 1_767_609_000.0
    assert estimate_utc_offset_hours(int(utc_epoch) + offset * 3600 + drift_seconds, utc_epoch) == offset


def test_insufficient_bars_raise():
    raw = synthetic_rates(Timeframe.D1, 20, 100.0, FORMING_OPEN[Timeframe.D1])
    with pytest.raises(InsufficientDataError, match="19 closed bars"):
        closed_bars(raw, Timeframe.D1, NOW_SERVER, count=300, min_bars=250, utc_offset_hours=0)


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda r: r.iloc[::-1].reset_index(drop=True),
        lambda r: pd.concat([r, r.tail(1)], ignore_index=True),
        lambda r: r.assign(high=r["low"] - 1),
        lambda r: r.assign(close=None),
    ],
    ids=["unsorted", "duplicate", "high_below_low", "nan"],
)
def test_bad_data_rejected(corrupt):
    raw = synthetic_rates(Timeframe.H4, 20, 100.0, FORMING_OPEN[Timeframe.H4])
    with pytest.raises(BadDataError):
        closed_bars(corrupt(raw), Timeframe.H4, NOW_SERVER, count=10, min_bars=5, utc_offset_hours=0)


def d1_rates(days: list[str], highs: list[float], lows: list[float], volumes: list[float]) -> pd.DataFrame:
    times = [int(pd.Timestamp(d).timestamp()) for d in days]
    return pd.DataFrame(
        {
            "time": times,
            "open": [(h + l) / 2 for h, l in zip(highs, lows)],
            "high": highs,
            "low": lows,
            "close": [h - 0.1 for h in highs],
            "tick_volume": volumes,
            "spread": [10, 20, 30, 40, 50][: len(days)],
            "real_volume": [0] * len(days),
        }
    )


# Friday, Sunday stub, Monday, Tuesday.
WEEK = ["2026-01-02", "2026-01-04", "2026-01-05", "2026-01-06"]


def test_sunday_stub_is_folded_into_monday():
    raw = d1_rates(WEEK, [110, 108, 112, 113], [100, 105, 103, 104], [1000, 50, 900, 800])
    now = int(pd.Timestamp("2026-01-07").timestamp())
    out = closed_bars(raw, Timeframe.D1, now, count=10, min_bars=1, utc_offset_hours=0, merge_sunday=True)
    assert [t.strftime("%a") for t in out.index] == ["Fri", "Sun", "Tue"]
    merged = out.iloc[1]
    sunday, monday = raw.iloc[1], raw.iloc[2]
    assert merged["open"] == sunday["open"] and merged["close"] == monday["close"]
    assert (merged["high"], merged["low"]) == (112, 103)
    assert merged["tick_volume"] == 950 and merged["spread"] == monday["spread"]


def test_sunday_stub_waits_while_monday_is_forming():
    raw = d1_rates(WEEK[:3], [110, 108, 112], [100, 105, 103], [1000, 50, 900])
    monday_noon = int(pd.Timestamp("2026-01-05 12:00").timestamp())
    out = closed_bars(raw, Timeframe.D1, monday_noon, count=10, min_bars=1, utc_offset_hours=0, merge_sunday=True)
    assert [t.strftime("%a") for t in out.index] == ["Fri"]


def test_sunday_bars_kept_without_the_flag_or_off_d1():
    raw = d1_rates(WEEK, [110, 108, 112, 113], [100, 105, 103, 104], [1000, 50, 900, 800])
    now = int(pd.Timestamp("2026-01-07").timestamp())
    assert len(closed_bars(raw, Timeframe.D1, now, count=10, min_bars=1, utc_offset_hours=0)) == 4
    assert len(closed_bars(raw, Timeframe.H4, now, count=10, min_bars=1, utc_offset_hours=0, merge_sunday=True)) == 4


def test_merge_happens_before_count_and_min_bars():
    raw = d1_rates(WEEK, [110, 108, 112, 113], [100, 105, 103, 104], [1000, 50, 900, 800])
    now = int(pd.Timestamp("2026-01-07").timestamp())
    with pytest.raises(InsufficientDataError, match="3 closed bars"):
        closed_bars(raw, Timeframe.D1, now, count=10, min_bars=4, utc_offset_hours=0, merge_sunday=True)
    out = closed_bars(raw, Timeframe.D1, now, count=2, min_bars=1, utc_offset_hours=0, merge_sunday=True)
    assert [t.strftime("%a") for t in out.index] == ["Sun", "Tue"]
