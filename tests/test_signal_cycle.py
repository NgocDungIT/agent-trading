import pandas as pd
import pytest

from src import signal_cycle as sc
from src import strategy as st
from src.claude_runner import ClaudeError
from src.config import EnvSettings, Mode, Settings
from src.data import get_closed_bars
from src.journal import Journal, position_from_json
from src.main import main
from src.mt5_client import MockMT5Client, Timeframe
from tests.conftest import NOW_SERVER, write_dataset
from tests.fakes import FakeRunner, RecordingNotifier, verdict

LAST_H4 = pd.Timestamp("2026-01-05 04:00", tz="UTC")  # newest closed H4 bar at NOW_SERVER
SID = f"XAUUSD-long-{LAST_H4:%Y%m%dT%H%M}"


@pytest.fixture
def settings(settings):
    """The mock quote sits 2.5 h after the newest H4 close; allow that unless a test says otherwise."""
    claude = settings.app.claude.model_copy(update={"max_trigger_delay_minutes": 10_000})
    return Settings(env=settings.env, app=settings.app.model_copy(update={"claude": claude}))


@pytest.fixture
def journal(tmp_path):
    j = Journal(tmp_path / "journal.db")
    yield j
    j.close()


def services(data_dir, settings, journal, *answers):
    client = MockMT5Client(data_dir)
    client.connect()
    return sc.Services(client, settings, FakeRunner(*answers), journal, RecordingNotifier())


@pytest.fixture
def forced_trigger(monkeypatch):
    """A long setup is found on every new D1 bar and the H4 trigger fires."""
    calls = {"trigger": 0}

    def fake_update(active, w1, d1, app):
        # The synthetic XAUUSD quote is 2650.00 / 2650.02: a pullback low just under it is a valid stop.
        return st.Setup("long", 1.0, d1.index[-1], d1.index[-6], d1.index[-5], 2649.0), "setup"

    def fake_trigger(h4, setup, cfg):
        calls["trigger"] += 1
        return True

    monkeypatch.setattr(st, "update_setup", fake_update)
    monkeypatch.setattr(st, "h4_trigger", fake_trigger)
    return calls


def stages(journal):
    return [(d["stage"], d["outcome"]) for d in journal.rows("decisions")]


def test_approved_signal_opens_a_paper_position(dataset_dir, settings, journal, forced_trigger):
    svc = services(dataset_dir, settings, journal, verdict("XAUUSD", SID))
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "APPROVE"}
    assert stages(journal) == [("setup", "setup"), ("entry", "entry"), ("claude", "APPROVE"), ("paper", "opened")]
    [(pid, symbol, pos, last_bar)] = journal.open_papers()
    assert (pid, symbol, last_bar) == (SID, "XAUUSD", LAST_H4)
    assert pos.entry == pytest.approx(2650.02)  # long fills at the ask
    [analysis] = journal.rows("analyses")
    assert analysis["kind"] == "filter" and analysis["subject_id"] == SID and analysis["parsed"]
    assert "XAUUSD MUA - Claude APPROVE" in svc.notifier.messages[0]
    state = journal.load_state("XAUUSD")
    assert state.setup is None and state.last_h4 == LAST_H4

    # The same bars again: nothing new is asked or opened.
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "holding paper position"}
    assert len(svc.runner.calls) == 1 and len(journal.open_papers()) == 1


def test_rejected_signal_consumes_the_setup(dataset_dir, settings, journal, forced_trigger):
    svc = services(dataset_dir, settings, journal, verdict("XAUUSD", SID, "REJECT"))
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "REJECT"}
    assert journal.open_papers() == [] and journal.load_state("XAUUSD").setup is None
    assert "Claude REJECT" in svc.notifier.messages[0]


def test_claude_failure_rejects_and_says_so(dataset_dir, settings, journal, forced_trigger):
    svc = services(dataset_dir, settings, journal, *[ClaudeError("timeout")] * 3)
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "REJECT"}
    assert "Claude lỗi, tự động từ chối" in svc.notifier.messages[0]
    [analysis] = journal.rows("analyses")
    assert analysis["parsed"] is None and analysis["attempts"] == 3


def test_each_h4_bar_is_checked_once(dataset_dir, settings, journal, forced_trigger, monkeypatch):
    monkeypatch.setattr(st, "h4_trigger", lambda h4, setup, cfg: False)
    svc = services(dataset_dir, settings, journal)
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "no trigger"}
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "H4 bar already checked"}
    assert journal.load_state("XAUUSD").setup is not None  # the setup lives on
    assert stages(journal) == [("setup", "setup")]  # the D1 bar is evaluated once too


def test_rejected_entry_plan_keeps_the_setup(dataset_dir, settings, journal, forced_trigger, monkeypatch):
    monkeypatch.setattr(st, "plan_entry", lambda setup, entry, atr, app: (None, "sl_too_wide"))
    svc = services(dataset_dir, settings, journal)
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "sl_too_wide"}
    assert svc.runner.calls == [] and journal.load_state("XAUUSD").setup is not None


def test_paper_position_is_managed_on_later_bars(tmp_path, settings, journal, forced_trigger, monkeypatch):
    earlier = write_dataset(tmp_path / "earlier", tick_times={"XAUUSDm": NOW_SERVER - 8 * 3600, "BTCUSDm": NOW_SERVER - 8 * 3600})
    trigger_bar = pd.Timestamp("2026-01-04 20:00", tz="UTC")
    sid = f"XAUUSD-long-{trigger_bar:%Y%m%dT%H%M}"
    # A stop just under a far-away entry: the next bar opens below it and stops the paper out.
    monkeypatch.setattr(
        st, "plan_entry", lambda setup, entry, atr, app: (st.EntryPlan("long", 1.0, 9_999.0, 9_998.0, 10_001.0, 1.0), "entry")
    )
    first = services(earlier, settings, journal, verdict("XAUUSD", sid))
    assert sc.run_cycle(first, ["XAUUSD"]) == {"XAUUSD": "APPROVE"}

    later = services(write_dataset(tmp_path / "later"), settings, journal)
    sc.run_cycle(later, ["XAUUSD"])
    assert journal.open_papers() == []
    [row] = journal.rows("paper_positions")
    assert row["status"] == "closed" and row["last_bar_utc"] == pd.Timestamp("2026-01-05 00:00", tz="UTC").isoformat()
    assert ("paper", "closed") in stages(journal)
    assert "Đóng lệnh giấy XAUUSD MUA" in later.notifier.messages[0]


def test_one_failing_symbol_does_not_stop_the_others(dataset_dir, settings, journal, monkeypatch):
    real_fetch = sc.fetch_frames

    def flaky(client, settings_, base, now=None):
        if base == "BTCUSD":
            raise RuntimeError("feed down")
        return real_fetch(client, settings_, base, now)

    monkeypatch.setattr(sc, "fetch_frames", flaky)
    results = sc.run_cycle(services(dataset_dir, settings, journal))
    assert results["BTCUSD"] == "error: feed down"
    assert not results["XAUUSD"].startswith("error")


def test_btc_weekend_blocks_new_signals(tmp_path, settings, journal, forced_trigger):
    saturday = int(pd.Timestamp("2026-01-03 10:30").timestamp())
    data = write_dataset(tmp_path / "weekend", tick_times={"XAUUSDm": saturday, "BTCUSDm": saturday})
    svc = services(data, settings, journal)
    assert sc.run_cycle(svc, ["BTCUSD"]) == {"BTCUSD": "btc weekend"}
    assert svc.runner.calls == [] and journal.load_state("BTCUSD").setup is not None


def test_review_of_open_paper_positions(dataset_dir, settings, journal):
    pos = st.open_position(st.EntryPlan("long", 1.0, 2600.0, 2550.0, 2700.0, 50.0), LAST_H4)
    journal.open_paper(SID, "XAUUSD", pos, LAST_H4)
    answer = {"symbol": "XAUUSD", "position_id": SID, "action": "CONSIDER_CLOSE", "reason": "Có dấu hiệu phân phối."}
    svc = services(dataset_dir, settings, journal, answer)
    assert sc.review_open_positions(svc) == {SID: "CONSIDER_CLOSE"}
    [review] = journal.rows("position_reviews")
    assert (review["action"], review["reason"]) == ("CONSIDER_CLOSE", "Có dấu hiệu phân phối.")
    message = svc.notifier.messages[0]
    assert "R hiện tại +1.00" in message and "bot không tự đóng lệnh" in message  # mid 2650 vs entry 2600
    assert journal.open_papers()  # advisory only: still open


def test_run_once_refuses_other_modes(settings, monkeypatch):
    semi = Settings(env=settings.env.model_copy(update={"mode": Mode.SEMI_AUTO}), app=settings.app)
    monkeypatch.setattr("src.main.load_settings", lambda: semi)
    monkeypatch.setattr("src.main.setup_logging", lambda level: None)
    assert main(["run-once"]) == 2


class BrokenNotifier(RecordingNotifier):
    def send(self, text):
        raise ConnectionResetError("telegram dropped the connection")


def test_a_failing_message_after_approve_cannot_cause_a_second_claude_call(dataset_dir, settings, journal, forced_trigger):
    svc = services(dataset_dir, settings, journal, verdict("XAUUSD", SID))
    svc = sc.Services(svc.client, svc.settings, svc.runner, svc.journal, BrokenNotifier())
    assert sc.run_cycle(svc, ["XAUUSD"])["XAUUSD"].startswith("error")
    assert [pid for pid, *_ in journal.open_papers()] == [SID]  # committed before the message
    assert journal.load_state("XAUUSD").last_h4 == LAST_H4
    sc.run_cycle(svc, ["XAUUSD"])
    assert len(svc.runner.calls) == 1


def test_any_runner_exception_rejects(dataset_dir, settings, journal, forced_trigger):
    svc = services(dataset_dir, settings, journal, *[UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")] * 3)
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "REJECT"}
    assert journal.open_papers() == []


def test_stale_trigger_is_skipped(dataset_dir, settings, journal, forced_trigger):
    tight = settings.app.claude.model_copy(update={"max_trigger_delay_minutes": 60})
    strict = Settings(env=settings.env, app=settings.app.model_copy(update={"claude": tight}))
    svc = services(dataset_dir, strict, journal)  # the quote is 2.5 h after the trigger bar closed
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "stale trigger"}
    assert svc.runner.calls == [] and journal.load_state("XAUUSD").setup is not None
    assert ("trigger", "stale") in stages(journal)


def test_d1_bars_closing_while_holding_are_not_searched_later(tmp_path, settings, journal, forced_trigger):
    pos = st.open_position(st.EntryPlan("long", 1.0, 2600.0, 1000.0, 9000.0, 1600.0), LAST_H4)
    old_bar = pd.Timestamp("2026-01-03 00:00", tz="UTC")
    journal.open_paper("p1", "XAUUSD", pos, old_bar)
    svc = services(write_dataset(tmp_path / "d"), settings, journal)
    assert sc.run_cycle(svc, ["XAUUSD"]) == {"XAUUSD": "holding paper position"}
    state = journal.load_state("XAUUSD")
    # Gold's Sunday 01-04 stub waits for Monday to close, so Saturday 01-03 is the newest D1 bar.
    assert state.last_d1 == pd.Timestamp("2026-01-03", tz="UTC") and state.setup is None
    assert ("setup", "setup") not in stages(journal)


def test_short_paper_exits_at_the_ask(dataset_dir, settings, journal):
    """A short stopped on the bar after it opened: the fill is the bar's high plus its spread."""
    client = MockMT5Client(dataset_dir)
    client.connect()
    h4 = get_closed_bars(client, "XAUUSDm", Timeframe.H4, NOW_SERVER, 600, 250, 0)
    bar = h4.iloc[-1]
    spread = bar["spread"] * 0.001
    sl = float(bar["high"]) + spread - 0.0005  # just under the bar's ask high
    pos = st.open_position(st.EntryPlan("short", 1.0, float(bar["open"]) - 50, sl, float(bar["open"]) - 200, 50.0), LAST_H4)
    journal.open_paper("s1", "XAUUSD", pos, h4.index[-2])
    sc.run_cycle(services(dataset_dir, settings, journal), ["XAUUSD"])
    [row] = journal.rows("paper_positions")
    assert row["status"] == "closed"
    fill = position_from_json(row["position"]).fills[-1]
    assert fill.reason == "stop" and fill.price == pytest.approx(sl)


def test_atr_d1_at_uses_bars_closed_by_then():
    d1 = pd.DataFrame(index=pd.DatetimeIndex(["2026-01-01", "2026-01-02", "2026-01-04"], tz="UTC"))
    atr = pd.Series([1.0, 2.0, 3.0], index=d1.index)
    at = lambda t, merged=False: sc.atr_d1_at(d1, atr, pd.Timestamp(t, tz="UTC"), merged)  # noqa: E731
    assert at("2026-01-02 00:00") == 1.0  # 01-01 closed a day after it opened
    assert at("2026-01-03 00:00") == 2.0  # Friday's bar is known on Saturday, before the gap
    assert at("2026-01-05 00:00") == 3.0
    assert at("2026-01-05 00:00", merged=True) == 2.0  # a folded Sunday bar closes on Tuesday
    assert at("2026-01-06 00:00", merged=True) == 3.0


def test_review_updates_papers_before_asking(tmp_path, settings, journal):
    """A paper stopped out by bars since its last update is closed, not reviewed."""
    pos = st.open_position(st.EntryPlan("long", 1.0, 9_999.0, 9_998.0, 10_001.0, 1.0), LAST_H4)
    journal.open_paper("p2", "XAUUSD", pos, pd.Timestamp("2026-01-04 20:00", tz="UTC"))
    svc = services(write_dataset(tmp_path / "r"), settings, journal)
    assert sc.review_open_positions(svc) == {}
    assert svc.runner.calls == [] and journal.open_papers() == []


def test_run_once_cli_with_mock(settings, tmp_path, monkeypatch):
    env = EnvSettings(mt5_backend="mock", mock_data_dir=settings.env.mock_data_dir, journal_path=tmp_path / "j.db")
    monkeypatch.setattr("src.main.load_settings", lambda: Settings(env=env, app=settings.app))
    monkeypatch.setattr("src.main.setup_logging", lambda level: None)
    monkeypatch.setattr("src.main.ClaudeCliRunner.from_settings", lambda s: FakeRunner())
    assert main(["run-once", "--symbol", "xauusd"]) == 0
    j = Journal(tmp_path / "j.db")
    [decision] = j.rows("decisions")  # the real strategy on the synthetic data: one D1 evaluation
    assert decision["stage"] == "setup" and decision["bar_utc"] == "2026-01-03T00:00:00+00:00"
    assert j.load_state("XAUUSD").last_d1 == pd.Timestamp("2026-01-03", tz="UTC")
    j.close()
