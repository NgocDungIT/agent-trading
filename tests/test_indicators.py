import math

import numpy as np
import pandas as pd
import pytest

from src import indicators as ind


def frame(highs, lows, closes=None):
    closes = closes if closes is not None else [(h + l) / 2 for h, l in zip(highs, lows)]
    index = pd.date_range("2026-01-01", periods=len(highs), freq="4h", tz="UTC")
    return pd.DataFrame({"high": highs, "low": lows, "close": closes}, index=index, dtype=float)


def test_ema_seeds_with_sma_then_recurses():
    out = ind.ema(pd.Series([1.0, 2, 3, 4, 5]), 3)  # alpha = 0.5
    assert out.iloc[:2].isna().all()
    assert out.iloc[2:].tolist() == [2.0, 3.0, 4.0]


def test_rsi_wilder_hand_computed():
    out = ind.rsi(pd.Series([10.0, 11, 10, 12, 11]), 2)
    assert out.iloc[:2].isna().all()
    assert out.iloc[2] == pytest.approx(50.0)
    assert out.iloc[3] == pytest.approx(100 - 100 / 6)  # avg gain 1.25, avg loss 0.25
    assert out.iloc[4] == pytest.approx(50.0)


def test_rsi_extremes():
    assert ind.rsi(pd.Series(np.arange(1.0, 30)), 14).iloc[-1] == 100.0
    assert ind.rsi(pd.Series(np.arange(30.0, 1, -1)), 14).iloc[-1] == 0.0
    assert ind.rsi(pd.Series([5.0] * 20), 14).iloc[-1] == 50.0


def test_atr_wilder_hand_computed():
    f = frame([10, 11, 12, 11], [8, 9, 10, 9], [9, 10, 11.5, 9.5])
    out = ind.atr(f, 2)  # true ranges 2, 2, 2, 2.5
    assert math.isnan(out.iloc[0])
    assert out.iloc[1:].tolist() == pytest.approx([2.0, 2.0, 2.25])


def test_slope_pct():
    assert ind.slope_pct(pd.Series([100.0, 101, 102, 110]), 3) == pytest.approx(10.0)


HIGHS = [1, 2, 5, 2, 1, 3, 6, 3, 1, 2]
LOWS = [0.5, 1, 4, 1.5, 0.2, 2, 5, 2.5, 0.1, 1]


def test_find_swings_fractal_two_by_two():
    swings = ind.find_swings(frame(HIGHS, LOWS), 2, 2)
    assert [(s.position, s.kind, s.price) for s in swings] == [
        (2, "high", 5.0),
        (4, "low", 0.2),
        (6, "high", 6.0),
    ]


def test_swing_needs_right_bars_and_never_repaints():
    f = frame(HIGHS, LOWS)
    # Bar 8 is the lowest low but has only one bar to its right, so it is not a swing yet.
    assert all(s.position != 8 for s in ind.find_swings(f, 2, 2))
    early = ind.find_swings(f.iloc[:8], 2, 2)
    late = ind.find_swings(f, 2, 2)
    assert late[: len(early)] == early


def test_plateau_marks_only_its_first_bar():
    swings = ind.find_swings(frame([1, 2, 3, 3, 2, 1, 0], [5, 4, 2, 2, 4, 5, 6]), 2, 2)
    assert [(s.position, s.kind) for s in swings] == [(2, "high"), (2, "low")]


def test_flat_series_has_no_swings():
    assert ind.find_swings(frame([1.0] * 8, [0.0] * 8), 2, 2) == []


def swing(pos, price, kind):
    return ind.Swing(pos, pd.Timestamp("2026-01-01", tz="UTC"), price, kind)


@pytest.mark.parametrize(
    ("prices", "expected"),
    [
        ([("high", 10), ("low", 5), ("high", 12), ("low", 7)], "HH_HL"),
        ([("high", 12), ("low", 7), ("high", 10), ("low", 5)], "LH_LL"),
        ([("high", 10), ("low", 7), ("high", 12), ("low", 5)], "range"),
        ([("high", 10), ("low", 7)], "range"),
    ],
)
def test_classify_structure(prices, expected):
    swings = [swing(i, p, k) for i, (k, p) in enumerate(prices)]
    assert ind.classify_structure(swings) == expected


def test_latest_swings_keeps_two_of_each_in_time_order():
    swings = [swing(i, float(i), "high" if i % 2 else "low") for i in range(8)]
    assert [s.position for s in ind.latest_swings(swings)] == [4, 5, 6, 7]


def test_cluster_zones_width_limited_by_tolerance():
    zones = ind.cluster_zones([105, 100, 101, 100.3], tolerance=0.5)
    assert zones == [ind.Zone(100, 100.3, 2), ind.Zone(101, 101, 1), ind.Zone(105, 105, 1)]


def test_nearest_zones_and_distance():
    zones = [ind.Zone(90, 91, 2), ind.Zone(99, 101, 3), ind.Zone(110, 111, 1)]
    resistance, support = ind.nearest_zones(zones, 100)
    assert resistance == support == ind.Zone(99, 101, 3)  # price inside the zone
    resistance, support = ind.nearest_zones(zones, 105)
    assert (resistance, support) == (ind.Zone(110, 111, 1), ind.Zone(99, 101, 3))
    assert ind.zone_distance(resistance, 105) == 5
    assert ind.zone_distance(support, 105) == 4
    assert ind.nearest_zones(zones, 200) == (None, ind.Zone(110, 111, 1))
