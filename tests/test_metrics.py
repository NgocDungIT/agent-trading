import pandas as pd
import pytest

from src.metrics import TradeResult, compute_metrics, max_drawdown_pct

DAY = pd.Timedelta(days=1)
T = pd.Timestamp("2026-01-01", tz="UTC")


def trade(r, pnl, opened_day, held_days):
    opened = T + opened_day * DAY
    return TradeResult("XAUUSD", "long", 1.0, opened, opened + held_days * DAY, r, pnl, "stop")


def test_max_drawdown_from_running_peak():
    assert max_drawdown_pct([100, 120, 90, 130, 117]) == pytest.approx(25.0)
    assert max_drawdown_pct([100, 110, 120]) == 0.0


def test_metrics_hand_computed():
    trades = [trade(2.0, 200, 0, 10), trade(-1.0, -102, 20, 4), trade(-1.0, -101, 30, 2), trade(3.0, 300, 40, 20)]
    m = compute_metrics(list(reversed(trades)), start_equity=10_000)  # order is restored by close time
    assert m.trades == 4
    assert m.win_rate == pytest.approx(0.5)
    assert m.avg_r == pytest.approx(0.75)
    assert m.profit_factor == pytest.approx(500 / 203)
    # Equity 10000, 10200, 10098, 9997, 10297: worst fall 10200 -> 9997.
    assert m.max_drawdown_pct == pytest.approx((10200 - 9997) / 10200 * 100)
    assert m.avg_holding_days == pytest.approx(9.0)
    assert m.total_return_pct == pytest.approx(2.97)


def test_metrics_without_losses_or_trades():
    assert compute_metrics([trade(1.0, 100, 0, 1)], 10_000).profit_factor is None
    empty = compute_metrics([], 10_000)
    assert (empty.trades, empty.win_rate, empty.total_return_pct) == (0, None, 0.0)
