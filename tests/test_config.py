import pytest

from src.config import ConfigError, Mode, load_settings


def write_env(tmp_path, text):
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for key in ("MODE", "LIVE_TRADING", "MT5_BACKEND", "MT5_PASSWORD", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(key, raising=False)


def test_safe_defaults_without_env_file(tmp_path):
    settings = load_settings(env_file=tmp_path / "none.env")
    assert settings.env.mode is Mode.SIGNAL_ONLY
    assert settings.env.live_trading is False
    assert settings.env.mt5_backend == "mock"


def test_repository_settings_match_brief_thresholds(tmp_path):
    app = load_settings(env_file=tmp_path / "none.env").app
    assert set(app.symbols) == {"XAUUSD", "BTCUSD"}
    assert (app.risk.risk_per_trade_pct, app.risk.min_rr) == (1.0, 1.5)
    # SL bounds moved from [0.5, 3] x ATR H4 to [1, 3] x ATR D1 by the owner on 2026-12-13.
    assert (app.risk.sl_min_atr_d1, app.risk.sl_max_atr_d1) == (1.0, 3.0)
    assert (app.risk.daily_loss_limit_pct, app.risk.weekly_loss_limit_pct) == (3.0, 6.0)
    assert app.strategy.volume_filter is False  # turned off by the owner on 2026-12-13
    assert (app.strategy.tp1_r, app.strategy.tp1_close_fraction, app.strategy.trail_atr_d1) == (2.0, 0.5, 3.0)


def test_env_values_are_parsed(tmp_path):
    env = write_env(tmp_path, "MODE=SEMI_AUTO\nLIVE_TRADING=true\nMT5_LOGIN=123\n")
    settings = load_settings(env_file=env)
    assert settings.env.mode is Mode.SEMI_AUTO
    assert settings.env.live_trading is True
    assert settings.env.mt5_login == 123


def test_process_environment_overrides_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MODE", "AUTO")
    assert load_settings(env_file=write_env(tmp_path, "MODE=SEMI_AUTO\n")).env.mode is Mode.AUTO


def test_invalid_mode_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="mode"):
        load_settings(env_file=write_env(tmp_path, "MODE=YOLO\n"))


def test_secrets_never_appear_in_repr(tmp_path):
    env = write_env(tmp_path, "MT5_PASSWORD=hunter2\nCLAUDE_CODE_OAUTH_TOKEN=tok-abc\n")
    settings = load_settings(env_file=env)
    assert "hunter2" not in repr(settings) and "tok-abc" not in repr(settings)
    assert settings.env.mt5_password.get_secret_value() == "hunter2"


def test_min_bars_above_bars_is_rejected(tmp_path):
    yaml_text = (
        "symbols: {XAUUSD: {max_spread_price: 1}}\n"
        "data: {bars: 100, min_bars: 200}\n"
        "sessions_utc: {asia: [0, 9]}\n"
        "risk: {max_lot: 1}\n"
    )
    path = tmp_path / "settings.yaml"
    path.write_text(yaml_text, encoding="utf-8")
    with pytest.raises(ConfigError, match="min_bars"):
        load_settings(env_file=tmp_path / "none.env", settings_file=path)


def load_yaml(tmp_path, text):
    path = tmp_path / "settings.yaml"
    path.write_text("symbols: {XAUUSD: {max_spread_price: 1}}\nsessions_utc: {}\n" + text, encoding="utf-8")
    return load_settings(env_file=tmp_path / "none.env", settings_file=path)


def test_unknown_yaml_key_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="risk_pct"):
        load_yaml(tmp_path, "risk: {max_lot: 1, risk_pct: 5}\n")


def test_min_bars_must_cover_ema200(tmp_path):
    with pytest.raises(ConfigError, match="indicators need"):
        load_yaml(tmp_path, "data: {bars: 300, min_bars: 150}\nrisk: {max_lot: 1}\n")


def test_news_times_must_carry_a_timezone(tmp_path):
    with pytest.raises(ConfigError, match="timezone"):
        load_yaml(tmp_path, "risk: {max_lot: 1, news_events_utc: ['2026-12-16T13:30:00']}\n")
    ok = load_yaml(tmp_path, "risk: {max_lot: 1, news_events_utc: ['2026-12-16T13:30:00Z']}\n")
    assert ok.app.risk.news_events_utc[0].tzinfo is not None


def test_wyckoff_range_bounds_must_be_ordered(tmp_path):
    with pytest.raises(ConfigError, match="range_min_bars"):
        load_yaml(tmp_path, "risk: {max_lot: 1}\nwyckoff: {range_min_bars: 50, range_max_bars: 30}\n")


def test_repository_settings_load_volume_and_wyckoff(tmp_path):
    app = load_settings(env_file=tmp_path / "none.env").app
    assert app.volume.rel_volume_period == 20 and app.volume.vsa_recent_bars == 5
    assert app.wyckoff.range_min_bars <= app.wyckoff.range_max_bars


def test_min_bars_must_cover_h4_same_time_of_day_volume(tmp_path):
    with pytest.raises(ConfigError, match="indicators need"):
        load_yaml(tmp_path, "risk: {max_lot: 1}\nvolume: {rel_volume_period: 50}\n")


def test_pullback_band_must_use_the_trend_ema(tmp_path):
    with pytest.raises(ConfigError, match="pullback_ema_slow"):
        load_yaml(tmp_path, "risk: {max_lot: 1}\nstrategy: {pullback_ema_slow: 100}\n")


def test_tp1_must_meet_min_rr(tmp_path):
    with pytest.raises(ConfigError, match="tp1_r"):
        load_yaml(tmp_path, "risk: {max_lot: 1}\nstrategy: {tp1_r: 1.2}\n")
