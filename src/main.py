"""Command-line entry point. Phase 2 offers only `snapshot` for reviewing the market data Claude will see."""

from __future__ import annotations

import argparse
import logging
import sys
import time

from src.config import ConfigError, load_settings
from src.data import estimate_utc_offset_hours
from src.logging_setup import setup_logging
from src.mt5_client import MT5Error, create_client
from src.snapshot import build_snapshot, server_now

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.main")
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot", help="print the MarketSnapshot JSON for one symbol")
    snap.add_argument("--symbol", required=True, help="base symbol, e.g. XAUUSD")
    args = parser.parse_args(argv)

    try:
        return _snapshot(args.symbol.upper())
    except ConfigError as exc:
        logging.basicConfig()
        log.error("%s", exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
