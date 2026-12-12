"""Ask Claude about setups the backtest traded, and compare the trades it approved with those it rejected.

    python -m scripts.claude_sample [--n 30] [--symbol XAUUSD] [--pause 5] [--data data/history]

For each sampled trade, Claude sees the same snapshot the live bot would have built when the trade
was triggered (bars closed by then, the entry bar's open as the quote). Calls run one at a time with
a pause, to stay within the subscription's limits. Answers are appended to
`<data>/claude_sample.jsonl`, tagged with a run id.

Read the comparison as a hint, not a result: the sample is small, and the prompt carries real dates
and prices, so for periods inside the model's training data Claude may remember what came next.
`--since` restricts the sample to recent trades to limit that.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import pandas as pd

from scripts import backtest as bt
from src import indicators as ind
from src.analyzer import filter_setup
from src.claude_runner import ClaudeCliRunner
from src.config import PROJECT_ROOT, AppSettings, Settings, load_settings
from src.logging_setup import setup_logging
from src.metrics import compute_metrics
from src.mt5_client import Tick, Timeframe
from src.signal_cycle import setup_payload
from src.snapshot import TIMEFRAMES, MarketFrames, snapshot_from_frames


def market_at(history: bt.History, app: AppSettings, entry_bar: pd.Timestamp) -> MarketFrames:
    """What the live bot would have fetched at the close of the trigger bar (= the entry bar's open)."""
    offset = app.data.server_utc_offset_hours * 3_600
    now = int(entry_bar.timestamp()) + offset
    h4 = history.raw[Timeframe.H4]
    row = h4[h4["time"] == now].iloc[0]
    bid = float(row["open"])
    tick = Tick(time_server=now, bid=bid, ask=bid + float(row["spread"]) * history.spec.point)
    merge = app.symbols[history.symbol].merge_sunday_d1
    frames = {tf: bt._window(history.raw[tf], tf, now, app, merge and tf == Timeframe.D1) for tf in TIMEFRAMES}
    return MarketFrames(history.spec, tick, now, frames)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=30, help="trades to sample in total (most recent first)")
    parser.add_argument("--symbol", action="append", help="base symbol; repeatable; default: all configured")
    parser.add_argument("--pause", type=float, default=5.0, help="seconds between Claude calls")
    parser.add_argument("--data", type=Path, default=PROJECT_ROOT / "data" / "history")
    parser.add_argument("--since", help="only trades opened on or after this UTC date")
    args = parser.parse_args(argv)

    settings: Settings = load_settings()
    setup_logging(settings.env.log_level)
    app = settings.app
    symbols = [s.upper() for s in args.symbol] if args.symbol else list(app.symbols)
    runner = ClaudeCliRunner.from_settings(settings)
    per_symbol = math.ceil(args.n / len(symbols))
    out_path = args.data / "claude_sample.jsonl"
    run_id = pd.Timestamp.now(tz="UTC").strftime("%Y%m%dT%H%M%S")
    since = pd.Timestamp(args.since, tz="UTC") if args.since else None

    groups: dict[str, list] = {"APPROVE": [], "REJECT": [], "failed": []}
    for symbol in symbols:
        history = bt.load_history(args.data, symbol, app)
        result = bt.run_backtest(history, app)
        pairs = [
            (entry, trade)
            for entry, trade in zip(result.entries, result.trades)
            if trade.exit_reason != "end" and (since is None or trade.opened_at >= since)
        ]  # a trade closed only because the data ended says nothing about the setup
        for k, ((entry_bar, setup, plan), trade) in enumerate(pairs[-per_symbol:]):
            if k:
                time.sleep(args.pause)
            market = market_at(history, app, entry_bar)
            snapshot = snapshot_from_frames(market, settings, symbol)
            atr_d1 = float(ind.atr(market.d1, app.indicators.atr_period).iloc[-1])
            trigger_bar = market.h4.index[-1]
            setup_id = f"{symbol}-{setup.side}-{trigger_bar:%Y%m%dT%H%M}"
            outcome = filter_setup(
                runner,
                snapshot,
                setup_payload(setup, plan, atr_d1, trigger_bar),
                setup_id,
                app.claude.max_retries,
                app.claude.retry_pause_seconds,
            )
            key = "failed" if outcome.failed else outcome.verdict.verdict
            groups[key].append(trade)
            line = {
                "run_id": run_id,
                "model": settings.env.claude_model,
                "setup_id": setup_id,
                "verdict": outcome.verdict.verdict,
                "failed": outcome.failed,
                "confidence": outcome.verdict.confidence,
                "reason": outcome.verdict.reason,
                "trade_r": trade.r_multiple,
            }
            with out_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
            sys.stdout.write(f"{setup_id}: {key} -> trade R {trade.r_multiple:+.2f}\n")
            sys.stdout.flush()

    risk = app.risk.risk_per_trade_pct
    sys.stdout.write("\nTrades grouped by Claude's verdict (fixed risk, no compounding):\n")
    for label, trades in groups.items():
        sys.stdout.write(bt.metrics_line(label, compute_metrics(bt.fixed_risk(trades, risk), bt.START_EQUITY)) + "\n")
    sys.stdout.write(
        f"Answers appended to {out_path} (run {run_id}). Small sample, and Claude may know the outcome of\n"
        "periods inside its training data: treat this as a hint only.\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
