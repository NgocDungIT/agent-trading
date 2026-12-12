"""Export real MT5 data for MockMT5Client. Run on Windows with a logged-in MT5 *demo* terminal:

    python -m scripts.export_sample_data [--out data/sample] [--extra-bars 100]
    python -m scripts.export_sample_data --out data/history --bars 20000   # long history for the backtest
    python -m scripts.export_sample_data --out data/history --bars 99999 --timeframes D1 H4 H1  # H1 ladder

MT5 refuses a count above the terminal's "Max bars in chart" (100000 by default).

Writes <BROKER_SYMBOL>_<TF>.csv (raw rates, forming bar included) and symbols.json
(symbol specs, the current tick and a demo account stub without the login number).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from src.config import PROJECT_ROOT, load_settings
from src.logging_setup import setup_logging
from src.mt5_client import AccountTradeMode, RealMT5Client, Timeframe
from src.snapshot import TIMEFRAMES

log = logging.getLogger("export_sample_data")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "data" / "sample")
    parser.add_argument("--extra-bars", type=int, default=100, help="bars beyond settings.data.bars")
    parser.add_argument("--bars", type=int, help="exact bars per timeframe; overrides --extra-bars")
    parser.add_argument(
        "--timeframes", nargs="+", type=Timeframe, default=list(TIMEFRAMES), help="default: the snapshot timeframes"
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    setup_logging(settings.env.log_level)
    client = RealMT5Client.from_settings(settings)
    client.connect()
    try:
        account = client.account_info()
        if account.trade_mode != AccountTradeMode.DEMO:
            log.error("refusing to export: the terminal is logged in to a %s account", account.trade_mode.name)
            return 1
        args.out.mkdir(parents=True, exist_ok=True)
        entries = []
        for base, sym_cfg in settings.app.symbols.items():
            spec = client.resolve_symbol(base, sym_cfg.broker_symbol)
            # Tick first, so no bar can close between the two reads and look closed in the mock.
            tick = client.tick(spec.name)
            for tf in args.timeframes:
                count = args.bars or settings.app.data.bars + args.extra_bars
                rates = client.get_rates(spec.name, tf, count)
                rates.to_csv(args.out / f"{spec.name}_{tf.value}.csv", index=False)
                log.info("%s %s: %d bars", spec.name, tf.value, len(rates))
            entries.append({"spec": spec.model_dump(), "tick": tick.model_dump()})
        manifest = {
            "account": {**account.model_dump(mode="json"), "login": 0},
            "symbols": entries,
        }
        (args.out / "symbols.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        log.info("sample data written to %s", args.out)
        return 0
    finally:
        client.shutdown()


if __name__ == "__main__":
    sys.exit(main())
