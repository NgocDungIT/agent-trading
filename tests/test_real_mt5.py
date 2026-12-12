"""Smoke test against a logged-in MT5 demo terminal. Skipped by default; run with `pytest -m mt5` on Windows."""

import pytest

from src.config import load_settings
from src.mt5_client import AccountTradeMode, RealMT5Client
from src.snapshot import build_snapshot

pytestmark = pytest.mark.mt5


@pytest.fixture
def real_client():
    pytest.importorskip("MetaTrader5")
    client = RealMT5Client.from_settings(load_settings())
    client.connect()
    yield client
    client.shutdown()


def test_demo_account_and_snapshots(real_client):
    assert real_client.account_info().trade_mode is AccountTradeMode.DEMO
    settings = load_settings()
    for base in settings.app.symbols:
        snap = build_snapshot(real_client, settings, base)
        assert set(snap.timeframes) == {"W1", "D1", "H4"}
