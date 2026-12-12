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
