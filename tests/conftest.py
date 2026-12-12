"""Shared fixtures: a deterministic synthetic dataset in the MockMT5Client layout.

The prices are generated test fixtures (trend plus sine waves), not market data. They exist so the
pipeline can be tested end to end without a broker.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import pytest

from src.config import EnvSettings, Settings, load_settings
from src.mt5_client import RATE_COLUMNS, Timeframe

# Monday 2026-01-05 10:30 on the broker server clock (offset 0).
NOW_SERVER = int(pd.Timestamp("2026-01-05 10:30").timestamp())
# Open time of the bar that is still forming at NOW_SERVER, per timeframe.
FORMING_OPEN = {
    Timeframe.H1: pd.Timestamp("2026-01-05 10:00"),
    Timeframe.H4: pd.Timestamp("2026-01-05 08:00"),
    Timeframe.D1: pd.Timestamp("2026-01-05 00:00"),
    Timeframe.W1: pd.Timestamp("2026-01-04 00:00"),  # MT5 weekly bars open on Sunday
}
SYMBOLS = {
    "XAUUSDm": {"price": 2650.0, "digits": 3, "point": 0.001},
    "BTCUSDm": {"price": 95000.0, "digits": 2, "point": 0.01},
}


def synthetic_rates(timeframe: Timeframe, count: int, base: float, forming_open: pd.Timestamp) -> pd.DataFrame:
    """`count` bars ending with the forming bar at `forming_open`, uptrend with two sine cycles."""
    rows = []
    prev_close = base
    for i in range(count):
        open_time = forming_open - pd.Timedelta(seconds=timeframe.seconds * (count - 1 - i))
        close = base * (1 + 0.0004 * i + 0.03 * math.sin(i / 7) + 0.01 * math.sin(i / 2.3))
        wick = base * 0.002
        rows.append(
            {
                "time": int(open_time.timestamp()),
                "open": prev_close,
                "high": max(prev_close, close) + wick,
                "low": min(prev_close, close) - wick,
                "close": close,
                "tick_volume": 1000 + i,
                "spread": 20,
                "real_volume": 0,
            }
        )
        prev_close = close
    return pd.DataFrame(rows, columns=RATE_COLUMNS)


def write_dataset(
    directory: Path,
    count: int = 320,
    extra_specs: list[dict] | None = None,
    tick_times: dict[str, int] | None = None,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, meta in SYMBOLS.items():
        for tf in Timeframe:
            synthetic_rates(tf, count, meta["price"], FORMING_OPEN[tf]).to_csv(
                directory / f"{name}_{tf.value}.csv", index=False
            )
        tick_time = (tick_times or {}).get(name, NOW_SERVER)
        entries.append(
            {
                "spec": spec_dict(name, digits=meta["digits"], point=meta["point"]),
                "tick": {"time_server": tick_time, "bid": meta["price"], "ask": meta["price"] + 20 * meta["point"]},
            }
        )
    for spec in extra_specs or []:
        entries.append({"spec": spec, "tick": {"time_server": NOW_SERVER, "bid": 1.0, "ask": 1.1}})
    account = {"login": 0, "trade_mode": 0, "currency": "USD", "balance": 10000.0, "equity": 10000.0, "server": "Demo"}
    (directory / "symbols.json").write_text(json.dumps({"account": account, "symbols": entries}), encoding="utf-8")
    return directory


def spec_dict(name: str, digits: int = 3, point: float = 0.001, trade_allowed: bool = True) -> dict:
    return {
        "name": name,
        "digits": digits,
        "point": point,
        "tick_size": point,
        "tick_value": 0.1,
        "volume_min": 0.01,
        "volume_max": 100.0,
        "volume_step": 0.01,
        "trade_allowed": trade_allowed,
    }


@pytest.fixture
def dataset_dir(tmp_path: Path) -> Path:
    return write_dataset(tmp_path / "sample")


@pytest.fixture
def settings(dataset_dir: Path, tmp_path: Path) -> Settings:
    """Repository settings.yaml with a mock backend pointed at the synthetic dataset."""
    app = load_settings(env_file=tmp_path / "missing.env").app
    return Settings(env=EnvSettings(mt5_backend="mock", mock_data_dir=dataset_dir), app=app)
