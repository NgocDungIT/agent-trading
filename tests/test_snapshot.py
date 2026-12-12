import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from src.main import main
from src.mt5_client import MockMT5Client
from src.snapshot import active_sessions, build_snapshot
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
