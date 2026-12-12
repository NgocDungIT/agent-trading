import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from src import indicators as ind
from src.data import get_closed_bars
from src.main import main
from src.mt5_client import MockMT5Client, Timeframe
from src.snapshot import active_sessions, anchored_vwap_snapshot, build_snapshot
from tests.conftest import NOW_SERVER, write_dataset


@pytest.fixture
def client(settings):
    c = MockMT5Client(settings.env.mock_data_dir)
    c.connect()
    yield c
    c.shutdown()


@pytest.mark.parametrize("base", ["XAUUSD", "BTCUSD"])
def test_snapshot_end_to_end(client, settings, base):
    snap = build_snapshot(client, settings, base)
    assert snap.symbol == base and snap.broker_symbol == base + "m"
    assert set(snap.timeframes) == {"W1", "D1", "H4"}
    for tf in snap.timeframes.values():
        assert set(tf.ema) == {20, 50, 200}
        assert 0 <= tf.rsi <= 100 and tf.atr > 0
        assert len(tf.swings) == 4
        assert tf.structure in {"HH_HL", "LH_LL", "range"}
        assert tf.nearest_resistance is not None or tf.nearest_support is not None
        assert tf.direction in {"up", "down", "neutral"}
        assert tf.rel_volume is not None and tf.rel_volume > 0
        assert 0 <= tf.bar.close_location <= 1 and tf.bar.range_atr >= 0
    assert len(snap.vsa_d1) == 5
    assert [b.time_utc for b in snap.vsa_d1] == sorted(b.time_utc for b in snap.vsa_d1)
    assert snap.vsa_d1[-1].time_utc == snap.timeframes["D1"].last_closed_bar_utc
    assert set(snap.anchored_vwap) == {"from_w1_swing_high", "from_w1_swing_low"}
    # The H4 bar opening 08:00 is still forming at 10:30, so the last closed bar opened at 04:00.
    assert snap.timeframes["H4"].last_closed_bar_utc == datetime(2026, 1, 5, 4, tzinfo=timezone.utc)
    assert snap.market.weekday_utc == "Monday"
    assert snap.market.sessions == ["europe"]


def test_closed_market_uses_newest_tick_of_any_symbol(settings, tmp_path):
    """Gold's quote stops at 07:30 (inside the 04:00 H4 bar) while BTC still trades at 10:30."""
    data = write_dataset(tmp_path / "closed", tick_times={"XAUUSDm": NOW_SERVER - 3 * 3600})
    client = MockMT5Client(data)
    client.connect()
    snap = build_snapshot(client, settings, "XAUUSD")
    assert snap.timeframes["H4"].last_closed_bar_utc == datetime(2026, 1, 5, 4, tzinfo=timezone.utc)
    assert snap.market.tick_age_minutes == 180.0
    assert snap.market.utc_time == datetime(2026, 1, 5, 10, 30, tzinfo=timezone.utc)


def test_prices_are_rounded_to_symbol_digits(client, settings):
    snap = build_snapshot(client, settings, "XAUUSD")
    h4 = snap.timeframes["H4"]
    for value in [h4.close, h4.atr, *(e.value for e in h4.ema.values())]:
        assert round(value, 3) == value


def test_prompt_json_is_compact_and_parseable(client, settings):
    text = build_snapshot(client, settings, "XAUUSD").to_prompt_json()
    assert "\n" not in text
    data = json.loads(text)
    assert data["timeframes"]["D1"]["ema"]["200"]["value"] > 0
    assert "macro_context" not in data  # empty in settings.yaml -> omitted


@pytest.mark.parametrize(("hour", "expected"), [(3, ["asia"]), (8, ["asia", "europe"]), (13, ["europe", "us"]), (22, [])])
def test_active_sessions(hour, expected):
    sessions = {"asia": (0, 9), "europe": (7, 16), "us": (12, 21)}
    assert active_sessions(pd.Timestamp(2026, 1, 5, hour, tz="UTC"), sessions) == expected


def test_cli_prints_snapshot(settings, monkeypatch, capsys):
    monkeypatch.setattr("src.main.load_settings", lambda: settings)
    monkeypatch.setattr("src.main.setup_logging", lambda level: None)
    assert main(["snapshot", "--symbol", "xauusd"]) == 0
    assert json.loads(capsys.readouterr().out)["broker_symbol"] == "XAUUSDm"


def test_cli_rejects_unconfigured_symbol(settings, monkeypatch):
    monkeypatch.setattr("src.main.load_settings", lambda: settings)
    monkeypatch.setattr("src.main.setup_logging", lambda level: None)
    assert main(["snapshot", "--symbol", "EURUSD"]) == 2


def test_anchored_vwap_anchors_inside_the_w1_swing_week(client, settings):
    snap = build_snapshot(client, settings, "XAUUSD")
    w1 = get_closed_bars(client, "XAUUSDm", Timeframe.W1, NOW_SERVER, settings.app.data.bars, settings.app.data.min_bars, 0)
    swings = ind.find_swings(w1, 2, 2)
    for kind in ("high", "low"):
        week = next(s for s in reversed(swings) if s.kind == kind).time
        anchor = snap.anchored_vwap[f"from_w1_swing_{kind}"]
        assert week <= pd.Timestamp(anchor.anchor_time_utc) < week + pd.Timedelta(days=7)


def test_trading_range_reported_when_d1_moves_sideways(settings, tmp_path):
    """Flattened D1 bars form a range as long as the configured maximum.

    BTCUSD keeps its Sunday D1 bars, so bar positions match the CSV one to one.
    """
    flat = write_dataset(tmp_path / "flat")
    for path in flat.glob("*_D1.csv"):
        rates = pd.read_csv(path)
        mid = rates["close"].iloc[-1]
        rates["open"] = rates["close"] = mid
        rates["high"], rates["low"] = mid * 1.002, mid * 0.998
        rates.to_csv(path, index=False)
    c = MockMT5Client(flat)
    c.connect()
    snap = build_snapshot(c, settings, "BTCUSD")
    r = snap.trading_range_d1
    assert r is not None
    assert r.bars == settings.app.wyckoff.range_max_bars
    assert r.low < r.high and r.width_atr_d1 <= settings.app.wyckoff.range_max_width_atr
    d1_times = pd.read_csv(flat / "BTCUSDm_D1.csv")["time"]
    # The forming bar is dropped, then the newest `recent_bars` closed bars stay outside the range.
    expected_end = pd.Timestamp(d1_times.iloc[-2 - settings.app.wyckoff.recent_bars], unit="s", tz="UTC")
    assert pd.Timestamp(r.end_utc) == expected_end
    assert r.spring_candidate is None and r.utad_candidate is None


def consistent_w1_d1(days: int = 140) -> tuple[pd.DataFrame, pd.DataFrame]:
    """D1 bars and W1 bars aggregated from them (weeks open on Sunday, as in MT5)."""
    index = pd.date_range("2025-06-01", periods=days, freq="1D", tz="UTC")  # 2025-06-01 is a Sunday
    close = 100 + 10 * np.sin(np.arange(days) / 9)
    d1 = pd.DataFrame(
        {"open": close, "high": close + 1, "low": close - 1, "close": close, "tick_volume": 100 + np.arange(days) % 7},
        index=index,
    )
    w1 = d1.resample("W-SUN", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "tick_volume": "sum"}
    )
    assert (w1.index.day_of_week == 6).all() and w1.index[0] == index[0]
    return w1, d1


def test_anchored_vwap_snapshot_matches_hand_computation(settings):
    w1, d1 = consistent_w1_d1()
    out = anchored_vwap_snapshot(w1, d1, settings.app.indicators, digits=3, price=100.0, atr_d1=2.0)
    swings = ind.find_swings(w1, 2, 2)
    for kind in ("high", "low"):
        swing = next(s for s in reversed(swings) if s.kind == kind)
        anchor = out[f"from_w1_swing_{kind}"]
        assert anchor.anchor_price == pytest.approx(swing.price, abs=1e-3)  # the D1 bar holding the week's extreme
        tail = d1.loc[pd.Timestamp(anchor.anchor_time_utc) :]
        typical = (tail["high"] + tail["low"] + tail["close"]) / 3
        expected = (typical * tail["tick_volume"]).sum() / tail["tick_volume"].sum()
        assert anchor.value == pytest.approx(expected, abs=1e-3)
        assert anchor.price_above == (100.0 > anchor.value)
        assert anchor.distance_atr_d1 == pytest.approx(abs(100.0 - anchor.value) / 2.0, abs=0.01)


def test_anchored_vwap_skips_a_swing_week_older_than_d1_history(settings):
    w1, d1 = consistent_w1_d1()
    assert anchored_vwap_snapshot(w1, d1.iloc[-10:], settings.app.indicators, 3, 100.0, 2.0) == {}
