"""Replay the long-term pullback strategy on exported MT5 history. Claude is not called.

    python -m scripts.export_sample_data --out data/history --bars 30000   # once, on Windows with MT5
    python -m scripts.backtest [--symbol XAUUSD] [--from 2019-01-01] [--to 2026-12-01]
                               [--split 2025-01-01] [--compare-volume-filter] [--data data/history]
                               [--ladder h4|h1]

At every trigger-bar close the strategy sees only bars closed by then, cut by the same `closed_bars`
the live bot uses. Entries fill at the next trigger-bar open (long at ask = open + bar spread); exits
use bid for longs and ask for shorts. Swap and commission are not modelled.

The strategy functions do not depend on a timeframe, so a ladder picks which bars they get:
- h4 (the live strategy): trend W1/D1, pullback D1, trigger and management H4.
- h1 (experimental): trend D1/H4, pullback H4, trigger and management H1. The `*_d1` settings
  (setup expiry, pullback lookback, SL bounds, trailing stop) then count H4 bars and ATR H4.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import pandas as pd

from src import indicators as ind
from src import strategy as st
from src.config import PROJECT_ROOT, AppSettings, load_settings
from src.data import InsufficientDataError, closed_bars
from src.metrics import Metrics, TradeResult, compute_metrics
from src.mt5_client import MockMT5Client, SymbolSpec, Timeframe

START_EQUITY = 10_000.0
MIN_TRADES_FOR_CONCLUSION = 30
# Extra raw bars per window so folding Sunday D1 stubs still leaves `data.bars` bars.
WINDOW_SLACK = 300


@dataclass(frozen=True)
class Ladder:
    higher: Timeframe  # trend filter that sets the size (W1 in the live strategy)
    setup: Timeframe  # trend and pullback; its ATR sizes the stop (D1)
    trigger: Timeframe  # entry trigger and position management (H4)

    @property
    def timeframes(self) -> tuple[Timeframe, ...]:
        return (self.higher, self.setup, self.trigger)


LADDERS = {
    "h4": Ladder(Timeframe.W1, Timeframe.D1, Timeframe.H4),
    "h1": Ladder(Timeframe.D1, Timeframe.H4, Timeframe.H1),
}


@dataclass(frozen=True)
class History:
    symbol: str
    spec: SymbolSpec
    raw: dict[Timeframe, pd.DataFrame]


@dataclass
class BacktestResult:
    symbol: str
    trades: list[TradeResult] = field(default_factory=list)
    # (entry bar open time, setup, plan) per trade, in the same order as `trades`
    entries: list[tuple[pd.Timestamp, st.Setup, st.EntryPlan]] = field(default_factory=list)
    reasons: Counter[str] = field(default_factory=Counter)
    first_bar: pd.Timestamp | None = None
    last_bar: pd.Timestamp | None = None


@dataclass(frozen=True)
class _Context:
    setup_closed: int  # how many raw setup bars had closed when this context was built
    setup_last: pd.Timestamp  # newest bar of the (Sunday-merged) setup window
    atr_setup: float


def load_history(
    data_dir: Path, base: str, app: AppSettings, timeframes: Iterable[Timeframe] = LADDERS["h4"].timeframes
) -> History:
    client = MockMT5Client(data_dir)
    client.connect()
    spec = client.resolve_symbol(base, app.symbols[base].broker_symbol)
    raw = {tf: client.get_rates(spec.name, tf, 10**9) for tf in timeframes}
    return History(base, spec, raw)


def _window(raw: pd.DataFrame, tf: Timeframe, now: int, app: AppSettings, merge_sunday: bool) -> pd.DataFrame:
    """The closed bars the live bot would see at server time `now`."""
    end = int(np.searchsorted(raw["time"].to_numpy(), now, side="right"))
    start = max(0, end - app.data.bars - WINDOW_SLACK)
    return closed_bars(
        raw.iloc[start:end], tf, now, app.data.bars, app.data.min_bars, app.data.server_utc_offset_hours, merge_sunday
    )


def run_backtest(
    history: History,
    app: AppSettings,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
    start_equity: float = START_EQUITY,
    ladder: Ladder = LADDERS["h4"],
) -> BacktestResult:
    """Walk the trigger bars from `start` (inclusive) to `end` (exclusive), both UTC bar open times."""
    result = BacktestResult(history.symbol)
    offset = app.data.server_utc_offset_hours * 3_600
    merge_sunday = app.symbols[history.symbol].merge_sunday_d1
    cfg = app.strategy
    block_weekend = app.risk.block_btc_weekend and history.symbol == "BTCUSD"

    def window(tf: Timeframe, now: int) -> pd.DataFrame:
        return _window(history.raw[tf], tf, now, app, merge_sunday and tf == Timeframe.D1)

    bars = history.raw[ladder.trigger]
    times = bars["time"].to_numpy()
    opens, highs, lows, closes = (bars[c].to_numpy(dtype=float) for c in ("open", "high", "low", "close"))
    spreads = bars["spread"].to_numpy(dtype=float) * history.spec.point
    setup_close_times = history.raw[ladder.setup]["time"].to_numpy() + ladder.setup.seconds

    equity = start_equity
    risk_money = 0.0
    context: _Context | None = None
    setup: st.Setup | None = None
    pending: st.Setup | None = None
    position: st.Position | None = None

    def bar_time(i: int) -> pd.Timestamp:
        return pd.Timestamp(int(times[i]) - offset, unit="s", tz="UTC")

    def book(pos: st.Position) -> None:
        nonlocal equity
        pnl = pos.r_multiple * risk_money
        equity += pnl
        last = pos.fills[-1]
        result.trades.append(
            TradeResult(history.symbol, pos.side, pos.size, pos.opened_at, last.time, pos.r_multiple, pnl, last.reason)
        )

    last_index = None
    for i in range(len(bars)):
        time = bar_time(i)
        if start is not None and time < start:
            continue
        if end is not None and time >= end:
            break
        result.last_bar, last_index = time, i
        ask_shift = spreads[i]

        # 1. A trigger from the previous close fills at this bar's open.
        if pending is not None and context is not None:
            entry = opens[i] + (ask_shift if pending.side == "long" else 0.0)
            plan, reason = st.plan_entry(pending, entry, context.atr_setup, app)
            result.reasons[reason] += 1
            if plan is not None:
                position = st.open_position(plan, time)
                result.entries.append((time, pending, plan))
                risk_money = equity * app.risk.risk_per_trade_pct / 100 * plan.size
            else:
                setup = pending  # a later trigger may still fill within the setup's lifetime
        pending = None

        # 2. The open position lives through this bar (shorts exit at ask).
        if position is not None and context is not None:
            position = st.manage_position_on_bar(
                position, time, opens[i], highs[i], lows[i], ask_shift, context.atr_setup, cfg
            )
            if position.closed:
                book(position)
                position = None

        # 3. At this bar's close: refresh the context when a setup-timeframe bar has closed.
        now = int(times[i]) + ladder.trigger.seconds
        setup_closed = int(np.searchsorted(setup_close_times, now, side="right"))
        if context is None or setup_closed != context.setup_closed:
            try:
                higher = window(ladder.higher, now)
                setup_bars = window(ladder.setup, now)
            except InsufficientDataError:
                context = None
                continue
            if context is not None and setup_bars.index[-1] == context.setup_last:
                # A Sunday stub closed but its Monday has not: the merged D1 window is unchanged.
                context = replace(context, setup_closed=setup_closed)
            else:
                atr_setup = float(ind.atr(setup_bars, app.indicators.atr_period).iloc[-1])
                context = _Context(setup_closed, setup_bars.index[-1], atr_setup)
                if result.first_bar is None:
                    result.first_bar = time  # first bar with enough history on both trend timeframes
                if position is None:
                    setup, reason = st.update_setup(setup, higher, setup_bars, app)
                    result.reasons[reason] += 1

        # 4. Look for the trigger.
        if position is None and setup is not None and i + 1 < len(bars):
            try:
                trigger_bars = window(ladder.trigger, now)
            except InsufficientDataError:
                continue
            if st.h4_trigger(trigger_bars, setup, app.indicators):
                if block_weekend and bar_time(i + 1).day_of_week >= 5:
                    result.reasons["btc_weekend"] += 1
                else:
                    pending, setup = setup, None

    if position is not None and last_index is not None:
        shift = spreads[last_index] if position.side == "short" else 0.0
        book(st.close_position(position, bar_time(last_index), closes[last_index] + shift, "end"))
    return result


def _fmt(value: float | None, pattern: str) -> str:
    return "-" if value is None else format(value, pattern)


def metrics_line(label: str, m: Metrics) -> str:
    return (
        f"  {label:<22} trades {m.trades:>4}  win {_fmt(None if m.win_rate is None else m.win_rate * 100, '5.1f')}%"
        f"  avgR {_fmt(m.avg_r, '6.2f')}  PF {_fmt(m.profit_factor, '5.2f')}"
        f"  maxDD {m.max_drawdown_pct:5.1f}%  return {m.total_return_pct:7.1f}%"
        f"  hold {_fmt(m.avg_holding_days, '5.1f')}d"
    )


def fixed_risk(trades: Sequence[TradeResult], risk_pct: float) -> list[TradeResult]:
    """The same trades with PnL at a fixed risk of `risk_pct` x size of START_EQUITY, so groups
    (periods, sizes) compare on equal terms instead of inheriting earlier compounding."""
    return [replace(t, pnl=t.r_multiple * t.size * risk_pct / 100 * START_EQUITY) for t in trades]


def report(result: BacktestResult, split: pd.Timestamp | None, risk_pct: float, trigger: Timeframe = Timeframe.H4) -> str:
    compounded = compute_metrics(result.trades, START_EQUITY)
    trades = fixed_risk(result.trades, risk_pct)
    lines = [
        f"{result.symbol}: trading from {result.first_bar} to {result.last_bar} ({trigger.value} bar open, UTC)",
        f"  compounded: return {compounded.total_return_pct:.1f}%  maxDD {compounded.max_drawdown_pct:.1f}%",
        "  groups below use a fixed risk per trade (no compounding):",
    ]
    groups: list[tuple[str, Sequence[TradeResult]]] = [("all", trades)]
    if split is not None:
        groups += [
            (f"before {split.date()}", [t for t in trades if t.opened_at < split]),
            (f"from {split.date()}", [t for t in trades if t.opened_at >= split]),
        ]
    for size in sorted({t.size for t in trades}, reverse=True):
        groups.append((f"size {size:g}", [t for t in trades if t.size == size]))
    lines += [metrics_line(label, compute_metrics(group, START_EQUITY)) for label, group in groups]
    exits = Counter(t.exit_reason for t in trades)
    lines.append("  exits: " + ", ".join(f"{k} {v}" for k, v in exits.most_common()))
    lines.append("  decisions: " + ", ".join(f"{k} {v}" for k, v in result.reasons.most_common()))
    if len(trades) < MIN_TRADES_FOR_CONCLUSION:
        lines.append(f"  WARNING: only {len(trades)} trades; too few to draw conclusions.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--symbol", action="append", help="base symbol; repeatable; default: all configured")
    parser.add_argument("--data", type=Path, default=PROJECT_ROOT / "data" / "history")
    parser.add_argument("--from", dest="start", help="first H4 bar, UTC date")
    parser.add_argument("--to", dest="end", help="stop before this UTC date")
    parser.add_argument("--split", default="2025-01-01", help="in-sample / out-of-sample boundary; '' to skip")
    parser.add_argument("--compare-volume-filter", action="store_true", help="also run with the volume filter off")
    parser.add_argument("--ladder", choices=sorted(LADDERS), default="h4", help="timeframe ladder; default h4")
    args = parser.parse_args(argv)
    ladder = LADDERS[args.ladder]

    app = load_settings().app
    symbols = [s.upper() for s in args.symbol] if args.symbol else list(app.symbols)
    unknown = [s for s in symbols if s not in app.symbols]
    if unknown:
        sys.stderr.write(f"unknown symbol(s): {', '.join(unknown)}\n")
        return 2

    def utc(text: str | None) -> pd.Timestamp | None:
        return pd.Timestamp(text, tz="UTC") if text else None

    def label(variant: AppSettings) -> str:
        return "volume filter on" if variant.strategy.volume_filter else "volume filter off"

    variants = [app]
    if args.compare_volume_filter:
        flipped = app.strategy.model_copy(update={"volume_filter": not app.strategy.volume_filter})
        variants.append(app.model_copy(update={"strategy": flipped}))

    out = []
    for symbol in symbols:
        history = load_history(args.data, symbol, app, ladder.timeframes)
        for variant in variants:
            result = run_backtest(history, variant, utc(args.start), utc(args.end), ladder=ladder)
            out.append(
                f"[ladder {args.ladder}, {label(variant)}] "
                + report(result, utc(args.split), variant.risk.risk_per_trade_pct, ladder.trigger)
            )
    out.append(
        "Notes: R and PnL include the bar spread but not swap or commission. Risk per trade "
        f"{app.risk.risk_per_trade_pct}% x size, compounding from {START_EQUITY:,.0f}."
    )
    sys.stdout.write("\n\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
