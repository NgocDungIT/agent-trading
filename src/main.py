"""Command-line entry point.

    python -m src.main snapshot --symbol XAUUSD   # the MarketSnapshot JSON Claude would see
    python -m src.main run-once [--symbol XAUUSD] # one SIGNAL_ONLY cycle (run after each H4 close)
    python -m src.main review-positions           # Claude's note on open paper positions (after D1 close)
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from src.claude_runner import ClaudeCliRunner
from src.config import ConfigError, Mode, Settings, load_settings
from src.data import estimate_utc_offset_hours
from src.logging_setup import setup_logging
from src.mt5_client import MT5Error, create_client
from src.journal import Journal
from src.signal_cycle import Services, review_open_positions, run_cycle
from src.snapshot import build_snapshot, server_now
from src.telegram_bot import create_notifier

log = logging.getLogger(__name__)


def _check_server_offset(now_server: int, configured: int) -> None:
    """Warn when the newest tick disagrees with the configured server UTC offset."""
    estimated = estimate_utc_offset_hours(now_server, time.time())
    if estimated != configured:
        log.warning(
            "newest tick implies server UTC offset %+d h but settings say %+d h; "
            "check data.server_utc_offset_hours (ignore if every configured market is closed)",
            estimated,
            configured,
        )


def _snapshot(symbol: str) -> int:
    settings = load_settings()
    setup_logging(settings.env.log_level)
    if symbol not in settings.app.symbols:
        log.error("symbol %s is not configured in settings.yaml", symbol)
        return 2
    client = create_client(settings)
    try:
        client.connect()
        now = server_now(client, settings)
        if settings.env.mt5_backend == "real":
            _check_server_offset(now, settings.app.data.server_utc_offset_hours)
        snapshot = build_snapshot(client, settings, symbol, now)
    except MT5Error as exc:
        log.error("snapshot %s failed: %s", symbol, exc)
        return 1
    finally:
        client.shutdown()
    sys.stdout.write(snapshot.model_dump_json(indent=2) + "\n")
    return 0


def _signal_command(settings: Settings, command: str, symbol: str | None) -> int:
    """`run-once` or `review-positions`. Only SIGNAL_ONLY exists so far: no order is ever sent."""
    if settings.env.mode is not Mode.SIGNAL_ONLY:
        log.error("MODE=%s is not available yet; only SIGNAL_ONLY is implemented", settings.env.mode.value)
        return 2
    if symbol is not None and symbol not in settings.app.symbols:
        log.error("symbol %s is not configured in settings.yaml", symbol)
        return 2
    client = create_client(settings)
    journal = Journal(settings.env.journal_path)
    try:
        client.connect()
        services = Services(client, settings, ClaudeCliRunner.from_settings(settings), journal, create_notifier(settings))
        if command == "run-once":
            results = run_cycle(services, [symbol] if symbol else None)
        else:
            results = review_open_positions(services)
    except MT5Error as exc:
        log.error("%s failed: %s", command, exc)
        return 1
    finally:
        client.shutdown()
        journal.close()
    for key, outcome in results.items():
        log.info("%s %s: %s", command, key, outcome)
    return 1 if any(v.startswith("error") for v in results.values()) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.main")
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot", help="print the MarketSnapshot JSON for one symbol")
    snap.add_argument("--symbol", required=True, help="base symbol, e.g. XAUUSD")
    once = sub.add_parser("run-once", help="one SIGNAL_ONLY cycle: setups, triggers, Claude filter, paper positions")
    once.add_argument("--symbol", help="only this base symbol")
    sub.add_parser("review-positions", help="Claude's advisory note on every open paper position")
    args = parser.parse_args(argv)

    try:
        if args.command == "snapshot":
            return _snapshot(args.symbol.upper())
        settings = load_settings()
        setup_logging(settings.env.log_level)
        return _signal_command(settings, args.command, args.symbol.upper() if getattr(args, "symbol", None) else None)
    except ConfigError as exc:
        logging.basicConfig()
        log.error("%s", exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
