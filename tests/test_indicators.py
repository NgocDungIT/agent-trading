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


# --- Direction, volume, VSA, anchored VWAP, trading range -------------------------------------------


def ohlcv(highs, lows, closes, volumes, freq="1D", start="2026-01-01"):
    index = pd.date_range(start, periods=len(highs), freq=freq, tz="UTC")
    return pd.DataFrame(
        {"high": highs, "low": lows, "close": closes, "tick_volume": volumes}, index=index, dtype=float
    )


@pytest.mark.parametrize(
    ("close", "ema_value", "slope", "structure", "expected"),
    [
        (110, 100, 0.5, "HH_HL", "up"),
        (110, 100, 0.5, "range", "up"),
        (110, 100, 0.5, "LH_LL", "neutral"),  # falling structure vetoes up
        (110, 100, 0.05, "HH_HL", "neutral"),  # slope not beyond the 0.1 threshold
        (90, 100, -0.5, "LH_LL", "down"),
        (90, 100, -0.5, "HH_HL", "neutral"),
        (90, 100, 0.5, "LH_LL", "neutral"),  # below the EMA but the EMA still rises
    ],
)
def test_trend_direction(close, ema_value, slope, structure, expected):
    assert ind.trend_direction(close, ema_value, slope, structure, min_slope_pct=0.1) == expected


def test_relative_volume_excludes_the_bar_itself():
    out = ind.relative_volume(pd.Series([10.0, 20, 30, 40]), 2)
    assert out.iloc[:2].isna().all()
    assert out.iloc[2:].tolist() == pytest.approx([2.0, 1.6])  # 30/15, 40/25


def test_relative_volume_is_nan_when_prior_volume_is_zero():
    assert ind.relative_volume(pd.Series([0.0, 0, 5]), 2).isna().all()


def test_relative_volume_by_slot_compares_same_time_of_day():
    # Three days of two H4 slots: the 00:00 bar is always thin, the 04:00 bar busy.
    index = pd.DatetimeIndex(
        [f"2026-01-0{d} {h}:00" for d in (1, 2, 3) for h in ("00", "04")], tz="UTC"
    )
    volume = pd.Series([10.0, 100, 10, 100, 20, 100], index=index)
    out = ind.relative_volume_by_slot(volume, 2)
    assert out.iloc[:4].isna().all()
    assert out.iloc[4:].tolist() == pytest.approx([2.0, 1.0])
    # Plain relative volume would call the busy 04:00 bar 100 / mean(100, 20) = 1.67.
    assert ind.relative_volume(volume, 2).iloc[-1] == pytest.approx(100 / 60)


def test_bar_features():
    f = ohlcv([12, 10], [8, 10], [11, 10], [1, 1])
    out = ind.bar_features(f, pd.Series([2.0, 2.0], index=f.index))
    assert out["range_atr"].tolist() == pytest.approx([2.0, 0.0])
    assert out["close_location"].tolist() == pytest.approx([0.75, 0.5])  # no range -> 0.5


VSA_KW = dict(
    narrow_range_atr=0.7,
    high_volume=1.5,
    climax_volume=2.0,
    extreme_lookback=3,
    upthrust_max_close_location=0.33,
    stopping_min_close_location=0.5,
)


def vsa(f, rel_volume):
    features = ind.bar_features(f, pd.Series(10.0, index=f.index))  # ATR 10
    return ind.vsa_flags(f, features, pd.Series(rel_volume, index=f.index, dtype=float), **VSA_KW)


def test_vsa_no_demand_and_no_supply():
    # Bars 3 and 4 are narrow (range 5 <= 0.7 x 10) on volume below both previous bars.
    f = ohlcv(
        [110, 112, 114, 116, 115],
        [100, 102, 104, 111, 110],
        [105, 107, 109, 115, 111],
        [100, 100, 100, 50, 40],
    )
    out = vsa(f, [1.0] * 5)
    assert out["no_demand"].tolist() == [False, False, False, True, False]  # up close
    assert out["no_supply"].tolist() == [False, False, False, False, True]  # down close


def test_vsa_upthrust_needs_new_high_weak_close_and_volume():
    f = ohlcv(
        [110, 111, 112, 120, 120],
        [100, 100, 100, 100, 100],
        [105, 105, 105, 103, 103],  # bar 3 closes in its lower 15%
        [100] * 5,
    )
    assert vsa(f, [1, 1, 1, 1.6, 1.6])["upthrust"].tolist() == [False, False, False, True, False]  # bar 4: no new high
    assert not vsa(f, [1, 1, 1, 1.4, 1.4])["upthrust"].any()  # volume too low


def test_vsa_stopping_volume_needs_new_low_strong_close_and_climax_volume():
    f = ohlcv(
        [110, 110, 110, 110],
        [100, 99, 98, 90],
        [105, 105, 105, 106],  # bar 3 closes in its upper 80%
        [100] * 4,
    )
    assert vsa(f, [1, 1, 1, 2.5])["stopping_volume"].tolist() == [False, False, False, True]
    assert not vsa(f, [1, 1, 1, 1.9])["stopping_volume"].any()


def test_vsa_flags_never_repaint():
    f = ohlcv(
        [110, 112, 114, 116, 115, 125],
        [100, 102, 104, 111, 110, 90],
        [105, 107, 109, 115, 111, 92],
        [100, 100, 100, 50, 40, 300],
    )
    rel = [1, 1, 1, 1, 1, 3]
    assert vsa(f.iloc[:5], rel[:5]).equals(vsa(f, rel).iloc[:5])


def test_extreme_position_within_week():
    f = ohlcv([5, 9, 7, 9, 3], [4, 1, 6, 1, 2], [4.5] * 5, [1] * 5)
    start = pd.Timestamp("2026-01-02", tz="UTC")
    assert ind.extreme_position(f, start, start + pd.Timedelta(days=3), "high") == 1  # first of the tie
    assert ind.extreme_position(f, start, start + pd.Timedelta(days=3), "low") == 1
    assert ind.extreme_position(f, pd.Timestamp("2027-01-01", tz="UTC"), pd.Timestamp("2027-01-08", tz="UTC"), "low") is None


def test_anchored_vwap_hand_computed():
    # Typical prices 10, 20, 30 with volumes 1, 1, 2.
    f = ohlcv([11, 21, 31], [9, 19, 29], [10, 20, 30], [1, 1, 2])
    assert ind.anchored_vwap(f, 0) == pytest.approx((10 + 20 + 60) / 4)
    assert ind.anchored_vwap(f, 1) == pytest.approx((20 + 60) / 3)
    assert ind.anchored_vwap(ohlcv([11], [9], [10], [0]), 0) is None


RANGE_KW = dict(min_bars=4, max_bars=10, max_width_atr=2.0, recent_bars=2)


def range_frame(lows, highs, closes):
    return ohlcv(highs, lows, closes, [1] * len(lows))


def test_trading_range_found_and_bounded_by_width():
    # A trend bar first, then six bars between 100 and 110, then two recent bars inside.
    f = range_frame(
        [80, 100, 101, 102, 101, 100, 102, 103, 104],
        [90, 110, 109, 108, 110, 109, 108, 107, 106],
        [85, 105, 105, 105, 105, 105, 105, 105, 105],
    )
    rel = pd.Series([1, 1, 1, 1, 2, 2, 2, 1, 1], index=f.index, dtype=float)
    r = ind.find_trading_range(f, 5.0, rel, **RANGE_KW)  # width limit 10
    assert (r.low, r.high, r.bars, r.start, r.end) == (100, 110, 6, 1, 6)
    assert r.volume_trend == pytest.approx(2.0)  # halves: (1, 1, 1) and (2, 2, 2)
    assert r.spring_position is None and r.utad_position is None


def test_no_trading_range_in_a_trend():
    lows = [100 + 10 * i for i in range(10)]
    f = range_frame(lows, [x + 5 for x in lows], [x + 2 for x in lows])
    assert ind.find_trading_range(f, 5.0, pd.Series(1.0, index=f.index), **RANGE_KW) is None


def test_spring_and_utad_candidates():
    base_lows, base_highs, base_closes = [100] * 6, [110] * 6, [105] * 6
    spring = range_frame(base_lows + [97, 101], base_highs + [106, 108], base_closes + [102, 106])
    r = ind.find_trading_range(spring, 5.0, pd.Series(1.0, index=spring.index), **RANGE_KW)
    assert (r.spring_position, r.utad_position) == (6, None)

    utad = range_frame(base_lows + [104, 102], base_highs + [109, 114], base_closes + [107, 108])
    r = ind.find_trading_range(utad, 5.0, pd.Series(1.0, index=utad.index), **RANGE_KW)
    assert (r.spring_position, r.utad_position) == (None, 7)

    # Closing below the range is a breakdown, not a spring.
    breakdown = range_frame(base_lows + [95, 96], base_highs + [106, 99], base_closes + [96, 97])
    r = ind.find_trading_range(breakdown, 5.0, pd.Series(1.0, index=breakdown.index), **RANGE_KW)
    assert r.spring_position is None


def test_trading_range_needs_enough_bars():
    f = range_frame([100] * 5, [110] * 5, [105] * 5)
    assert ind.find_trading_range(f, 5.0, pd.Series(1.0, index=f.index), **RANGE_KW) is None


def test_volume_features_never_repaint():
    index = pd.date_range("2026-01-01", periods=160, freq="4h", tz="UTC")
    rng = np.random.default_rng(7)
    close = 100 + rng.normal(0, 1, 160).cumsum()
    f = pd.DataFrame(
        {"high": close + 1, "low": close - 1, "close": close, "tick_volume": rng.integers(0, 500, 160)},
        index=index,
        dtype=float,
    )
    early, full = f.iloc[:120], f
    for fn in (ind.relative_volume, ind.relative_volume_by_slot):
        pd.testing.assert_series_equal(fn(early["tick_volume"], 5), fn(full["tick_volume"], 5).iloc[:120])
    pd.testing.assert_frame_equal(
        ind.bar_features(early, ind.atr(early, 14)), ind.bar_features(full, ind.atr(full, 14)).iloc[:120]
    )


def test_trend_direction_ties_are_neutral():
    assert ind.trend_direction(100, 100, 0.5, "HH_HL", 0.1) == "neutral"  # close equals the EMA
    assert ind.trend_direction(110, 100, 0.1, "HH_HL", 0.1) == "neutral"  # slope equals the threshold


def test_vsa_boundaries():
    # Bar 3 range is exactly 0.7 x ATR (narrow) and volume equals bar 2 (not below it).
    f = ohlcv([110, 112, 114, 118], [100, 102, 104, 111], [105, 107, 109, 115], [100, 100, 50, 50])
    assert not vsa(f, [1.0] * 4)["no_demand"].any()
    f.loc[f.index[3], "tick_volume"] = 49
    assert vsa(f, [1.0] * 4)["no_demand"].tolist() == [False, False, False, True]


def test_vsa_upthrust_needs_a_weak_close():
    f = ohlcv([110, 111, 112, 120], [100, 100, 100, 100], [105, 105, 105, 110], [100] * 4)  # closes mid-bar
    assert not vsa(f, [1, 1, 1, 1.6])["upthrust"].any()
