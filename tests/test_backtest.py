import pandas as pd
import pytest

from scripts import backtest as bt
from src import strategy as st
from src.data import closed_bars
from src.metrics import TradeResult
from src.mt5_client import Timeframe
from tests.conftest import write_dataset


@pytest.fixture
def history(tmp_path, settings):
    data = write_dataset(tmp_path / "history", count=400)
    return bt.load_history(data, "XAUUSD", settings.app, tuple(Timeframe))


def loose(app):
    """Settings that let the synthetic data trade, so the replay exercises entries and exits."""
    return app.model_copy(
        update={
            "risk": app.risk.model_copy(update={"sl_max_atr_d1": 50.0}),
        }
    )


def truncated(history, cut_server: int):
    """The same history as if exported at `cut_server`: no bar opening at or after it."""
    raw = {tf: frame[frame["time"] < cut_server].reset_index(drop=True) for tf, frame in history.raw.items()}
    return bt.History(history.symbol, history.spec, raw)


LADDERS = pytest.mark.parametrize("ladder", list(bt.LADDERS.values()), ids=list(bt.LADDERS))


@LADDERS
def test_replay_does_not_look_ahead(history, settings, ladder):
    app = loose(settings.app)
    trigger_times = history.raw[ladder.trigger]["time"]
    cut = int(trigger_times.iloc[-60])
    end = pd.Timestamp(cut, unit="s", tz="UTC")  # server offset is 0 in settings.yaml
    full = bt.run_backtest(history, app, end=end, ladder=ladder)
    short = bt.run_backtest(truncated(history, cut), app, end=end, ladder=ladder)
    assert full.trades == short.trades
    assert full.reasons == short.reasons
    assert sum(full.reasons.values()) > 0


@LADDERS
def test_replay_trades_and_books_compounded_pnl(history, settings, ladder):
    result = bt.run_backtest(history, loose(settings.app), ladder=ladder)
    assert result.trades, "the loosened rules should trade on the synthetic waves"
    equity = bt.START_EQUITY
    for t in result.trades:
        assert t.pnl == pytest.approx(t.r_multiple * equity * 0.01 * t.size)
        assert t.closed_at >= t.opened_at
        equity += t.pnl


def test_report_mentions_every_group(history, settings):
    result = bt.run_backtest(history, loose(settings.app))
    text = bt.report(result, pd.Timestamp("2025-12-01", tz="UTC"), 1.0)
    assert "all" in text and "before 2025-12-01" in text and "from 2025-12-01" in text
    assert "decisions:" in text


def test_cli_rejects_unknown_symbol(capsys):
    assert bt.main(["--symbol", "EURUSD"]) == 2


@LADDERS
def test_load_history_reads_only_the_ladder_timeframes(tmp_path, settings, ladder):
    data = write_dataset(tmp_path / "ladder", count=300)
    for tf in set(Timeframe) - set(ladder.timeframes):
        (data / f"XAUUSDm_{tf.value}.csv").unlink()
    history = bt.load_history(data, "XAUUSD", settings.app, ladder.timeframes)
    assert set(history.raw) == set(ladder.timeframes)


def test_h1_ladder_manages_every_h1_bar_of_a_trade(history, settings, monkeypatch):
    """An open position on the H1 ladder sees each consecutive H1 bar, not one bar per H4."""
    h1_opens = pd.to_datetime(history.raw[Timeframe.H1]["time"], unit="s", utc=True)
    managed = []
    real_manage = st.manage_position

    def manage_spy(pos, time, *rest):
        managed.append((pos.opened_at, time))
        return real_manage(pos, time, *rest)

    monkeypatch.setattr(st, "manage_position", manage_spy)
    result = bt.run_backtest(history, loose(settings.app), ladder=bt.LADDERS["h1"])
    assert result.trades
    for trade in result.trades:
        seen = [t for opened, t in managed if opened == trade.opened_at]
        expected = list(h1_opens[(h1_opens >= trade.opened_at) & (h1_opens <= trade.closed_at)])
        assert seen == expected


@pytest.mark.parametrize("tf", list(Timeframe))
def test_window_sees_only_bars_closed_by_now(history, settings, tf):
    """The replay window equals what an export taken at `now` would give the live bot."""
    raw = history.raw[tf]
    app = settings.app
    for k in (60, 25, 3):
        now = int(raw["time"].iloc[-k]) + tf.seconds // 2  # mid-bar: that bar is still forming
        expected = closed_bars(raw[raw["time"] <= now], tf, now, app.data.bars, app.data.min_bars, 0)
        pd.testing.assert_frame_equal(bt._window(raw, tf, now, app, False), expected)
        assert expected.index[-1] + pd.Timedelta(seconds=tf.seconds) <= pd.Timestamp(now, unit="s", tz="UTC")


@LADDERS
def test_entries_fill_on_the_bar_after_the_trigger(history, settings, monkeypatch, ladder):
    """Each trade opens on the trigger bar right after the bar whose close triggered it, so the
    trigger could not have seen that bar."""
    triggers = []
    real_trigger = st.h4_trigger

    def spy(h4, setup, cfg):
        fired = real_trigger(h4, setup, cfg)
        if fired:
            triggers.append(h4.index[-1])
        return fired

    monkeypatch.setattr(st, "h4_trigger", spy)
    result = bt.run_backtest(history, loose(settings.app), ladder=ladder)
    assert result.trades
    bar_opens = pd.to_datetime(history.raw[ladder.trigger]["time"], unit="s", utc=True)
    for trade in result.trades:
        previous = bar_opens[bar_opens < trade.opened_at].iloc[-1]
        assert previous in triggers


def mirrored(history):
    """Prices reflected upside down, so the synthetic waves trade the other side."""
    raw = {}
    for tf, frame in history.raw.items():
        k = 2 * frame["high"].max()
        raw[tf] = frame.assign(
            open=k - frame["open"], close=k - frame["close"], high=k - frame["low"], low=k - frame["high"]
        )
    return bt.History(history.symbol, history.spec, raw)


@pytest.mark.parametrize("flip", [False, True], ids=["as_is", "mirrored"])
def test_spread_is_paid_on_the_ask_side(history, settings, monkeypatch, flip):
    """Longs enter at open + spread; shorts are managed on ask prices (bid + spread)."""
    history = mirrored(history) if flip else history
    h4 = history.raw[Timeframe.H4]
    h4["spread"] = 500  # points
    spread = 500 * history.spec.point
    by_time = h4.assign(t=pd.to_datetime(h4["time"], unit="s", utc=True)).set_index("t")
    entries, managed = [], []
    real_open, real_manage = st.open_position, st.manage_position

    def open_spy(plan, opened_at):
        entries.append((plan.side, plan.entry, by_time.at[opened_at, "open"]))
        return real_open(plan, opened_at)

    def manage_spy(pos, time, open_, high, low, *rest):
        managed.append((pos.side, open_, by_time.at[time, "open"]))
        return real_manage(pos, time, open_, high, low, *rest)

    monkeypatch.setattr(st, "open_position", open_spy)
    monkeypatch.setattr(st, "manage_position", manage_spy)
    bt.run_backtest(history, loose(settings.app))
    assert entries and managed
    for side, entry, bar_open in entries:
        assert entry == pytest.approx(bar_open + (spread if side == "long" else 0.0))
    for side, open_, bar_open in managed:
        assert open_ == pytest.approx(bar_open + (spread if side == "short" else 0.0))


def st_trade(r, size, pnl, t):
    return TradeResult("XAUUSD", "long", size, t, t + pd.Timedelta(days=1), r, pnl, "stop")


def test_fixed_risk_groups_do_not_inherit_compounding():
    t = pd.Timestamp("2026-01-01", tz="UTC")
    trades = [st_trade(2.0, 1.0, 999.0, t), st_trade(-1.0, 0.5, -77.0, t)]
    fixed = bt.fixed_risk(trades, 1.0)
    assert [x.pnl for x in fixed] == pytest.approx([200.0, -50.0])


def test_mirrored_history_trades_long(history, settings):
    sides = {t.side for t in bt.run_backtest(mirrored(history), loose(settings.app)).trades}
    assert sides == {"long"}
