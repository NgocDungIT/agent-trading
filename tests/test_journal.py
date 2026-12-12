import json

import pandas as pd
import pytest

from src import strategy as st
from src.journal import Journal, StrategyState, position_from_json, position_to_json, setup_from_json, setup_to_json

T = pd.Timestamp("2026-01-05 08:00", tz="UTC")


@pytest.fixture
def journal(tmp_path):
    j = Journal(tmp_path / "sub" / "journal.db")
    yield j
    j.close()


def setup():
    return st.Setup("long", 0.5, T, T - pd.Timedelta(days=4), T - pd.Timedelta(days=3), 2601.5)


def test_setup_and_position_round_trip():
    assert setup_from_json(setup_to_json(setup())) == setup()
    pos = st.open_position(st.EntryPlan("short", 1.0, 100.0, 110.0, 80.0, 10.0), T)
    pos = st.manage_position(pos, T + pd.Timedelta(hours=4), 100, 101, 79, 5.0, 0.5, 3.0)
    assert pos.fills  # TP1 filled
    assert position_from_json(position_to_json(pos)) == pos


def test_strategy_state(journal):
    assert journal.load_state("XAUUSD") == StrategyState()
    state = StrategyState(setup(), T.normalize(), T)
    journal.save_state("XAUUSD", state)
    assert journal.load_state("XAUUSD") == state
    journal.save_state("XAUUSD", StrategyState(None, T.normalize(), T))  # upsert
    assert journal.load_state("XAUUSD").setup is None
    assert len(journal.rows("strategy_state")) == 1


def test_paper_position_lifecycle(journal):
    pos = st.open_position(st.EntryPlan("long", 1.0, 100.0, 90.0, 120.0, 10.0), T)
    journal.open_paper("XAUUSD-long-x", "XAUUSD", pos, T)
    [(pid, symbol, loaded, last_bar)] = journal.open_papers("XAUUSD")
    assert (pid, symbol, loaded, last_bar) == ("XAUUSD-long-x", "XAUUSD", pos, T)
    assert journal.open_papers("BTCUSD") == []
    closed = st.close_position(pos, T + pd.Timedelta(hours=4), 95.0, "stop")
    journal.update_paper(pid, closed, T + pd.Timedelta(hours=4))
    assert journal.open_papers() == []
    [row] = journal.rows("paper_positions")
    assert row["status"] == "closed" and row["r_multiple"] == pytest.approx(-0.5)


def test_records(journal):
    journal.add_analysis("XAUUSD", "filter", "sid", "{}", ["raw1", ""], {"verdict": "REJECT"}, ["timeout"], 1.5, "2.1")
    journal.add_decision("XAUUSD", T, "claude", "REJECT", "Không rõ xu hướng.", "sid")
    journal.add_review("XAUUSD", "pid", None, "Claude lỗi")
    [a] = journal.rows("analyses")
    assert a["attempts"] == 2 and json.loads(a["errors"]) == ["timeout"] and json.loads(a["parsed"])["verdict"] == "REJECT"
    [d] = journal.rows("decisions")
    assert (d["stage"], d["outcome"], d["reason"], d["bar_utc"]) == ("claude", "REJECT", "Không rõ xu hướng.", T.isoformat())
    assert journal.rows("position_reviews")[0]["action"] is None
    with pytest.raises(ValueError):
        journal.rows("sqlite_master")
