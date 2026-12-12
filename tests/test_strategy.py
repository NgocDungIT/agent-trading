import math
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from src import indicators as ind
from src import strategy as st

T0 = pd.Timestamp("2026-01-05 08:00", tz="UTC")


@pytest.fixture
def app(settings):
    return settings.app


# --- Synthetic D1/W1 frames -------------------------------------------------------------------------


def trend_frame(n=296, slope=0.5, wave=4.0, freq="1D", volume=1000.0, sign=1, start="2025-03-01"):
    """Close = 100 + slope*i + wave*sin(2*pi*i/20) (mirrored around 1000 when sign = -1).

    With n = 296 the last bar sits at a wave trough (a pullback for an uptrend); the latest
    fractal swing high is the wave peak ten bars earlier.
    """
    i = np.arange(n)
    close = 100 + slope * i + wave * np.sin(2 * np.pi * i / 20)
    if sign < 0:
        close = 1000 - close
    index = pd.date_range(start, periods=n, freq=freq, tz="UTC")
    return pd.DataFrame(
        {
            "open": np.r_[close[0], close[:-1]],
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "tick_volume": np.full(n, volume),
        },
        index=index,
    )


def quiet_pullback(frame, factor=0.6):
    """Lower the volume of the bars after the latest swing high (positions 286+)."""
    out = frame.copy()
    out.iloc[286:, out.columns.get_loc("tick_volume")] *= factor
    return out


def weekly(n=300, slope=0.5, sign=1):
    return trend_frame(n, slope=slope, wave=2.0, freq="7D", start="2020-01-05", sign=sign)


def flat_weekly():
    """A W1 frame with no trend at all: its direction reads neutral."""
    flat = weekly(slope=0.0)
    flat["close"] = flat["open"] = 100.0
    flat["high"], flat["low"] = 101.0, 99.0
    return flat


def test_setup_found_in_an_uptrend_pullback_on_quiet_volume(app):
    d1 = quiet_pullback(trend_frame())
    setup, reason = st.find_pullback_setup(weekly(), d1, app)
    assert reason == "setup"
    assert (setup.side, setup.size) == ("long", 1.0)
    assert setup.found_at == d1.index[-1]
    peak = d1["high"].iloc[276:].idxmax()  # latest wave top
    assert setup.swing_time == peak
    assert setup.pullback_start == d1.index[d1.index.get_loc(peak) + 1]
    assert setup.pullback_extreme == pytest.approx(d1.loc[d1.index > peak, "low"].min())


def test_short_setup_mirrors_the_long(app):
    d1 = quiet_pullback(trend_frame(sign=-1))
    setup, reason = st.find_pullback_setup(weekly(sign=-1), d1, app)
    assert reason == "setup"
    assert setup.side == "short"
    trough = d1["low"].iloc[276:].idxmin()
    assert setup.pullback_extreme == pytest.approx(d1.loc[d1.index > trough, "high"].max())


def test_w1_neutral_halves_the_size_and_w1_against_blocks(app):
    d1 = quiet_pullback(trend_frame())
    setup, _ = st.find_pullback_setup(flat_weekly(), d1, app)
    assert setup.size == app.rules.partial_size_multiplier
    assert st.find_pullback_setup(weekly(sign=-1), d1, app) == (None, "w1_against_d1")


def test_d1_neutral_blocks(app):
    d1 = trend_frame(slope=0.0, wave=0.0)  # flat
    assert st.find_pullback_setup(weekly(), d1, app) == (None, "d1_neutral")


def test_volume_filter_blocks_a_busy_pullback_unless_disabled(app):
    busy = quiet_pullback(trend_frame(), factor=1.5)
    assert st.find_pullback_setup(weekly(), busy, app) == (None, "pullback_volume_high")
    off = app.model_copy(update={"strategy": app.strategy.model_copy(update={"volume_filter": False})})
    assert st.find_pullback_setup(weekly(), busy, off)[1] == "setup"


def test_climax_bar_against_the_trend_blocks(app):
    d1 = quiet_pullback(trend_frame(), factor=0.3)
    # One wide down bar on climax volume inside the pullback; the mean stays quiet.
    k = d1.index[290]
    d1.loc[k, "low"] -= 6
    d1.loc[k, "tick_volume"] = 3000.0
    assert st.find_pullback_setup(weekly(), d1, app) == (None, "pullback_climax_bar")


def test_no_pullback_when_price_stays_far_above_the_band(app):
    d1 = quiet_pullback(trend_frame(n=291))  # ends right after a wave peak
    assert st.find_pullback_setup(weekly(), d1, app)[1] == "no_pullback"


def test_close_below_the_slow_ema_ends_the_uptrend(app):
    """Direction needs the close above EMA50, so a pullback that closes below it is no longer a
    long setup: the D1 trend reads neutral."""
    d1 = quiet_pullback(trend_frame())
    k = d1.index[-1]
    d1.loc[k, ["close", "low"]] = [d1.loc[k, "close"] - 40, d1.loc[k, "close"] - 41]
    assert st.find_pullback_setup(weekly(), d1, app)[1] == "d1_neutral"


# --- Setup lifetime ---------------------------------------------------------------------------------


def make_setup(side="long", found_at=pd.Timestamp("2026-01-05", tz="UTC"), extreme=95.0):
    swing = found_at - pd.Timedelta(days=5)
    return st.Setup(side, 1.0, found_at, swing, swing + pd.Timedelta(days=1), extreme)


def days(n, start="2026-01-01"):
    return pd.DataFrame(index=pd.date_range(start, periods=n, freq="1D", tz="UTC"))


def test_update_setup_lifetime(app, monkeypatch):
    active = make_setup(found_at=pd.Timestamp("2026-01-05", tz="UTC"))
    fresh = make_setup(found_at=pd.Timestamp("2026-01-08", tz="UTC"))

    monkeypatch.setattr(st, "find_pullback_setup", lambda w1, d1, a: (fresh, "setup"))
    assert st.update_setup(active, None, days(8), app) == (fresh, "setup")

    monkeypatch.setattr(st, "find_pullback_setup", lambda w1, d1, a: (None, "no_pullback"))
    monkeypatch.setattr(st, "timeframe_direction", lambda frame, cfg: "up")  # D1 trend still up
    assert st.update_setup(active, None, days(9), app) == (active, "no_pullback")  # 4 bars after
    assert st.update_setup(active, None, days(10), app) == (None, "setup_expired")  # 5 bars after
    assert st.update_setup(None, None, days(9), app) == (None, "no_pullback")

    monkeypatch.setattr(st, "find_pullback_setup", lambda w1, d1, a: (None, "w1_against_d1"))
    assert st.update_setup(active, None, days(6), app) == (None, "w1_against_d1")


def test_update_setup_cancels_when_d1_turns_against_the_setup(app):
    """W1 neutral and D1 now down: the short side finds no pullback, and the old long setup goes."""
    flat = flat_weekly()
    d1 = trend_frame(n=291, sign=-1)
    assert st.find_pullback_setup(flat, d1, app)[1] == "no_pullback"
    active = make_setup(found_at=d1.index[-2])
    assert st.update_setup(active, flat, d1, app) == (None, "trend_changed")


def zone_case(monkeypatch, zone_for):
    """No band touch (n=291 ends near a wave top); the only possible pullback is the patched zone."""
    d1 = quiet_pullback(trend_frame(n=291))
    close, recent_low = d1["close"].iloc[-1], d1["low"].iloc[-3:].min()
    monkeypatch.setattr(st, "key_zones", lambda frame, cfg: [zone_for(close, recent_low)])
    return d1


def test_support_zone_below_the_close_counts_as_the_pullback(app, monkeypatch):
    d1 = zone_case(monkeypatch, lambda close, low: ind.Zone(low - 1, close - 0.1, 2))
    assert st.find_pullback_setup(weekly(), d1, app)[1] != "no_pullback"


@pytest.mark.parametrize(
    "zone_for",
    [
        lambda close, low: ind.Zone(low - 1, close + 1, 2),  # contains the close: not a support below it
        lambda close, low: ind.Zone(low - 20, low - 10, 2),  # too far below
    ],
    ids=["contains_close", "too_far"],
)
def test_other_zones_do_not_count(app, monkeypatch, zone_for):
    d1 = zone_case(monkeypatch, zone_for)
    assert st.find_pullback_setup(weekly(), d1, app)[1] == "no_pullback"


# --- H4 trigger -------------------------------------------------------------------------------------


def h4(highs, closes, start="2026-01-03 00:00"):
    index = pd.date_range(start, periods=len(highs), freq="4h", tz="UTC")
    highs = np.asarray(highs, dtype=float)
    return pd.DataFrame({"high": highs, "low": highs - 5, "close": closes}, index=index)


SWING_DAY = pd.Timestamp("2026-01-02", tz="UTC")
PULLBACK_START = SWING_DAY + pd.Timedelta(days=1)  # the trigger swing must form from here on


def test_h4_trigger_on_close_above_the_latest_swing_high(app):
    setup = st.Setup("long", 1.0, SWING_DAY, SWING_DAY, PULLBACK_START, 90.0)
    highs = [100, 105, 110, 104, 102, 101, 103, 112]
    assert st.h4_trigger(h4(highs, [99, 104, 108, 103, 101, 100, 109, 111]), setup, app.indicators)
    # Already above on the previous close: no fresh break.
    assert not st.h4_trigger(h4(highs, [99, 104, 108, 103, 101, 100, 111, 112]), setup, app.indicators)
    # Close not beyond the swing high.
    assert not st.h4_trigger(h4(highs, [99, 104, 108, 103, 101, 100, 109, 110]), setup, app.indicators)


def test_h4_trigger_ignores_swings_before_the_pullback(app):
    setup = st.Setup("long", 1.0, SWING_DAY, SWING_DAY, PULLBACK_START, 90.0)
    frame = h4([100, 105, 110, 104, 102, 101, 103, 112], [99, 104, 108, 103, 101, 100, 109, 111], start="2026-01-02 00:00")
    assert not st.h4_trigger(frame, setup, app.indicators)  # the 110 swing sits on the D1 swing bar


def test_h4_trigger_short(app):
    setup = st.Setup("short", 1.0, SWING_DAY, SWING_DAY, PULLBACK_START, 120.0)
    lows = np.array([100, 95, 90, 96, 98, 99, 97, 88])
    frame = pd.DataFrame(
        {"high": lows + 5, "low": lows, "close": [101, 96, 92, 97, 99, 100, 91, 89]},
        index=pd.date_range("2026-01-03", periods=8, freq="4h", tz="UTC"),
    )
    assert st.h4_trigger(frame, setup, app.indicators)


# --- Entry plan -------------------------------------------------------------------------------------


def test_plan_entry_pushes_a_tight_stop_out_to_one_atr(app):
    plan, reason = st.plan_entry(make_setup(extreme=95.0), 100.0, 10.0, [], app)
    assert reason == "entry"
    assert (plan.sl, plan.tp1, plan.risk_distance) == pytest.approx((90.0, 120.0, 10.0))


def test_plan_entry_keeps_a_structural_stop_inside_the_bounds(app):
    plan, _ = st.plan_entry(make_setup(extreme=82.5), 100.0, 10.0, [], app)  # raw SL 80 = 2 ATR
    assert (plan.sl, plan.tp1) == pytest.approx((80.0, 140.0))


@pytest.mark.parametrize(
    ("extreme", "zones", "reason"),
    [
        (60.0, [], "sl_too_wide"),  # raw SL 57.5 is 4.25 ATR away
        (105.0, [], "entry_beyond_stop"),  # filled below the pullback low minus the buffer
        (95.0, [ind.Zone(105, 106, 2)], "zone_too_close"),  # 5 < 1 ATR
        (95.0, [ind.Zone(112, 113, 2)], "rr_below_min"),  # 12 / 10 = 1.2 < 1.5
        (95.0, [ind.Zone(116, 118, 2), ind.Zone(80, 82, 3)], "entry"),  # support below does not matter
    ],
)
def test_plan_entry_rejections(app, extreme, zones, reason):
    assert st.plan_entry(make_setup(extreme=extreme), 100.0, 10.0, zones, app)[1] == reason


def test_plan_entry_short(app):
    plan, reason = st.plan_entry(make_setup("short", extreme=104.0), 100.0, 10.0, [ind.Zone(80, 84, 2)], app)
    assert reason == "entry"  # support 16 away: 1.6 R
    assert (plan.sl, plan.tp1) == pytest.approx((110.0, 80.0))


# --- Position management ----------------------------------------------------------------------------


def long_position():
    return st.open_position(st.EntryPlan("long", 1.0, 100.0, 90.0, 120.0, 10.0), T0)


def manage(pos, o, h, l, atr=5.0, time=T0):
    return st.manage_position(pos, time, o, h, l, atr, 0.5, 3.0)


def test_bar_hitting_stop_and_tp1_assumes_the_stop_first():
    pos = manage(long_position(), 100, 125, 85)
    assert pos.closed and pos.r_multiple == pytest.approx(-1.0)
    assert [f.reason for f in pos.fills] == ["stop"]


def test_tp1_closes_half_and_moves_the_stop_to_entry_then_trails():
    pos = manage(long_position(), 100, 121, 101)
    assert not pos.closed and pos.tp1_done and pos.remaining == 0.5
    assert pos.sl == pytest.approx(106.0)  # chandelier 121 - 3 x 5 beats break-even
    pos = manage(pos, 115, 116, 105, time=T0 + pd.Timedelta(hours=4))
    assert pos.closed and pos.r_multiple == pytest.approx(0.5 * 2 + 0.5 * 0.6)


def test_return_to_entry_in_the_tp1_bar_stops_the_rest_at_break_even():
    pos = manage(long_position(), 100, 121, 95)
    assert pos.closed and pos.r_multiple == pytest.approx(1.0)
    assert [f.reason for f in pos.fills] == ["tp1", "stop"]


def test_gaps_fill_at_the_open():
    down = manage(long_position(), 85, 88, 80)
    assert down.r_multiple == pytest.approx(-1.5)
    up = manage(long_position(), 125, 130, 122)
    assert up.fills[0].price == 125 and up.tp1_done and not up.closed


def test_stop_never_loosens():
    pos = manage(long_position(), 100, 130, 101)  # trail 130 - 15 = 115
    assert pos.sl == pytest.approx(115.0)
    pos = manage(pos, 125, 128, 120, atr=10.0, time=T0 + pd.Timedelta(hours=4))  # trail 100 < 115
    assert pos.sl == pytest.approx(115.0) and pos.extreme == 130


def test_short_position_mirrors():
    plan = st.EntryPlan("short", 1.0, 100.0, 110.0, 80.0, 10.0)
    pos = manage(st.open_position(plan, T0), 100, 105, 79)
    assert pos.closed and pos.r_multiple == pytest.approx(1.0)  # TP1 at 2R, rest stopped at entry
    runner = manage(st.open_position(plan, T0), 100, 99, 79.5)  # TP1, then trail 79.5 + 3 x 5
    assert runner.tp1_done and runner.sl == pytest.approx(94.5) and runner.extreme == 79.5


def test_no_trailing_before_tp1():
    plan = st.EntryPlan("long", 1.0, 100.0, 75.0, 150.0, 25.0)
    pos = manage(st.open_position(plan, T0), 100, 110, 99, atr=10.0)  # chandelier would be 80
    assert pos.sl == 75.0 and pos.extreme == 110


def test_tp1_keeps_a_stop_already_above_entry():
    pos = replace(st.open_position(st.EntryPlan("long", 1.0, 100.0, 80.0, 140.0, 20.0), T0), sl=109.0)
    pos = manage(pos, 141, 145, 105, atr=10.0)  # gap through TP1, then dips below 109
    assert pos.closed
    assert [(f.reason, f.price) for f in pos.fills] == [("tp1", 141), ("stop", 109.0)]
    assert pos.r_multiple == pytest.approx(0.5 * 41 / 20 + 0.5 * 9 / 20)


def test_close_position_books_the_remainder():
    pos = st.close_position(manage(long_position(), 100, 121, 101), T0, 110.0, "end")
    assert pos.closed and pos.r_multiple == pytest.approx(0.5 * 2 + 0.5 * 1)
    assert not math.isnan(pos.r_multiple)
