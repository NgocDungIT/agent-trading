import pytest

from src.mt5_client import AccountTradeMode, MockMT5Client, MT5Error, SymbolResolutionError, Timeframe
from tests.conftest import spec_dict, write_dataset


def client_with(tmp_path, extra_specs=None):
    client = MockMT5Client(write_dataset(tmp_path / "d", count=60, extra_specs=extra_specs))
    client.connect()
    return client


def test_resolves_exness_suffix(tmp_path):
    assert client_with(tmp_path).resolve_symbol("XAUUSD").name == "XAUUSDm"


def test_exact_name_wins_over_suffixed(tmp_path):
    client = client_with(tmp_path, [spec_dict("XAUUSD")])
    assert client.resolve_symbol("XAUUSD").name == "XAUUSD"


def test_ambiguous_suffixes_raise_with_candidates(tmp_path):
    client = client_with(tmp_path, [spec_dict("XAUUSDc")])
    with pytest.raises(SymbolResolutionError, match=r"\['XAUUSDc', 'XAUUSDm'\]"):
        client.resolve_symbol("XAUUSD")


def test_override_resolves_ambiguity(tmp_path):
    client = client_with(tmp_path, [spec_dict("XAUUSDc")])
    assert client.resolve_symbol("XAUUSD", override="XAUUSDc").name == "XAUUSDc"


def test_untradable_and_long_suffix_symbols_are_ignored(tmp_path):
    client = client_with(tmp_path, [spec_dict("EURUSD", trade_allowed=False), spec_dict("EURUSDsomething")])
    with pytest.raises(SymbolResolutionError, match="no tradable symbol"):
        client.resolve_symbol("EURUSD")


def test_unknown_override_raises(tmp_path):
    with pytest.raises(SymbolResolutionError, match="broker_symbol"):
        client_with(tmp_path).resolve_symbol("XAUUSD", override="GOLD")


def test_mock_rates_tail_and_account(tmp_path):
    client = client_with(tmp_path)
    rates = client.get_rates("XAUUSDm", Timeframe.H4, 10)
    assert len(rates) == 10
    assert rates["time"].is_monotonic_increasing
    assert client.account_info().trade_mode is AccountTradeMode.DEMO


def test_mock_without_data_explains_how_to_export(tmp_path):
    with pytest.raises(MT5Error, match="export_sample_data"):
        MockMT5Client(tmp_path / "empty").connect()
