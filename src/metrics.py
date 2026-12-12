"""Trade statistics shared by the backtest and the live journal report."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class TradeResult:
    symbol: str
    side: str
    size: float  # multiplier of the per-trade risk
    opened_at: pd.Timestamp
    closed_at: pd.Timestamp
    r_multiple: float  # realised R in units of the initial risk
    pnl: float  # account currency
    exit_reason: str


@dataclass(frozen=True)
class Metrics:
    trades: int
    win_rate: float | None  # share of trades with R > 0
    avg_r: float | None
    profit_factor: float | None  # gross profit / gross loss; None when nothing was lost
    max_drawdown_pct: float  # largest peak-to-trough fall of the closed-trade equity curve
    avg_holding_days: float | None
    total_return_pct: float


def max_drawdown_pct(equity: Sequence[float]) -> float:
    """Largest fall from a running peak, as a percentage of that peak."""
    peak, worst = float("-inf"), 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak * 100)
    return worst


def compute_metrics(trades: Sequence[TradeResult], start_equity: float) -> Metrics:
    """Statistics over `trades`, replaying their PnL in closing order from `start_equity`."""
    if not trades:
        return Metrics(0, None, None, None, 0.0, None, 0.0)
    ordered = sorted(trades, key=lambda t: t.closed_at)
    count = len(ordered)
    equity = [start_equity]
    for trade in ordered:
        equity.append(equity[-1] + trade.pnl)
    gross_profit = sum(t.pnl for t in ordered if t.pnl > 0)
    gross_loss = -sum(t.pnl for t in ordered if t.pnl < 0)
    return Metrics(
        trades=count,
        win_rate=sum(t.r_multiple > 0 for t in ordered) / count,
        avg_r=sum(t.r_multiple for t in ordered) / count,
        profit_factor=gross_profit / gross_loss if gross_loss > 0 else None,
        max_drawdown_pct=max_drawdown_pct(equity),
        avg_holding_days=sum((t.closed_at - t.opened_at).total_seconds() for t in ordered) / count / 86_400,
        total_return_pct=(equity[-1] / start_equity - 1) * 100,
    )
