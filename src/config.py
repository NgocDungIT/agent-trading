"""Load settings from `.env` (secrets, run mode) and `config/settings.yaml` (everything else)."""

from __future__ import annotations

import os
from enum import Enum
from pathlib import Path
from typing import Literal

import yaml
from dotenv import dotenv_values
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_SETTINGS_FILE = PROJECT_ROOT / "config" / "settings.yaml"
H4_BARS_PER_DAY = 6


class ConfigError(Exception):
    """Raised when settings are missing or invalid; the bot must not start."""


class Mode(str, Enum):
    SIGNAL_ONLY = "SIGNAL_ONLY"
    SEMI_AUTO = "SEMI_AUTO"
    AUTO = "AUTO"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EnvSettings(_Strict):
    """Values from `.env` / process environment. Secrets are `SecretStr` so they never print."""

    mode: Mode = Mode.SIGNAL_ONLY
    live_trading: bool = False
    mt5_backend: Literal["real", "mock"] = "mock"
    mock_data_dir: Path = PROJECT_ROOT / "data" / "sample"
    mt5_login: int | None = None
    mt5_password: SecretStr | None = None
    mt5_server: str | None = None
    mt5_path: str | None = None
    claude_code_oauth_token: SecretStr | None = None
    claude_model: str = "claude-opus-5-5"
    claude_cli_path: str = "claude"
    telegram_token: SecretStr | None = None
    chat_id: str | None = None
    journal_path: Path = PROJECT_ROOT / "data" / "journal.db"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("mock_data_dir", "journal_path")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        return value if value.is_absolute() else PROJECT_ROOT / value


class SymbolConfig(_Strict):
    broker_symbol: str | None = None
    max_spread_price: float = Field(gt=0)
    # Fold the short Sunday D1 bar into Monday (markets that reopen late on Sunday, e.g. gold).
    merge_sunday_d1: bool = False


class DataConfig(_Strict):
    bars: int = Field(default=600, ge=50)
    min_bars: int = Field(default=250, ge=50)
    server_utc_offset_hours: int = Field(default=0, ge=-12, le=14)

    @model_validator(mode="after")
    def _min_not_above_bars(self) -> DataConfig:
        if self.min_bars > self.bars:
            raise ValueError(f"min_bars ({self.min_bars}) must not exceed bars ({self.bars})")
        return self


class IndicatorConfig(_Strict):
    ema_periods: tuple[int, ...] = (20, 50, 200)
    ema_slope_period: int = 50
    ema_slope_lookback: int = Field(default=10, ge=1)
    rsi_period: int = Field(default=14, ge=2)
    atr_period: int = Field(default=14, ge=2)
    fractal_left: int = Field(default=2, ge=1)
    fractal_right: int = Field(default=2, ge=1)
    zone_tolerance_atr: float = Field(default=0.5, gt=0)
    # Trend direction compares the close with the slope EMA and needs its slope beyond this.
    direction_min_slope_pct: float = Field(default=0.0, ge=0)

    @model_validator(mode="after")
    def _slope_period_is_an_ema(self) -> IndicatorConfig:
        if any(p < 2 for p in self.ema_periods):
            raise ValueError("ema_periods must all be >= 2")
        if self.ema_slope_period not in self.ema_periods:
            raise ValueError("ema_slope_period must be one of ema_periods")
        return self


class VolumeConfig(_Strict):
    """Tick-volume features. Thresholds are starting values to calibrate with the backtest."""

    rel_volume_period: int = Field(default=20, ge=2)
    narrow_range_atr: float = Field(default=0.7, gt=0)
    high_volume: float = Field(default=1.5, gt=0)
    climax_volume: float = Field(default=2.0, gt=0)
    extreme_lookback: int = Field(default=10, ge=1)
    upthrust_max_close_location: float = Field(default=0.33, ge=0, le=1)
    stopping_min_close_location: float = Field(default=0.5, ge=0, le=1)
    vsa_recent_bars: int = Field(default=5, ge=1)


class WyckoffConfig(_Strict):
    """D1 sideways-range detection. Thresholds are starting values to calibrate with the backtest."""

    range_min_bars: int = Field(default=20, ge=5)
    range_max_bars: int = Field(default=120, ge=5)
    range_max_width_atr: float = Field(default=6.0, gt=0)
    recent_bars: int = Field(default=5, ge=1)

    @model_validator(mode="after")
    def _min_not_above_max(self) -> WyckoffConfig:
        if self.range_min_bars > self.range_max_bars:
            raise ValueError("range_min_bars must not exceed range_max_bars")
        return self


class RulesConfig(_Strict):
    full_size_multiplier: float = Field(default=1.0, gt=0, le=1)
    partial_size_multiplier: float = Field(default=0.5, gt=0, le=1)


class StrategyConfig(_Strict):
    """Long-term pullback strategy. See config/settings.yaml for what each value means."""

    pullback_ema_fast: int = Field(default=20, ge=2)
    pullback_ema_slow: int = Field(default=50, ge=2)
    pullback_buffer_atr: float = Field(default=0.25, ge=0)
    pullback_lookback_d1: int = Field(default=3, ge=1)
    support_zone_max_distance_atr: float = Field(default=0.5, ge=0)
    volume_filter: bool = False
    pullback_max_rel_volume: float = Field(default=1.0, gt=0)
    pullback_wide_range_atr: float = Field(default=1.2, gt=0)
    setup_expiry_d1_bars: int = Field(default=5, ge=1)
    sl_buffer_atr: float = Field(default=0.25, ge=0)
    tp1_r: float = Field(default=2.0, gt=0)
    tp1_close_fraction: float = Field(default=0.5, gt=0, lt=1)
    trail_atr_d1: float = Field(default=3.0, gt=0)

    @model_validator(mode="after")
    def _fast_below_slow(self) -> StrategyConfig:
        if self.pullback_ema_fast >= self.pullback_ema_slow:
            raise ValueError("pullback_ema_fast must be below pullback_ema_slow")
        return self


class RiskConfig(_Strict):
    risk_per_trade_pct: float = Field(default=1.0, gt=0, le=5)
    sl_min_atr_d1: float = Field(default=1.0, gt=0)
    sl_max_atr_d1: float = Field(default=3.0, gt=0)
    min_rr: float = Field(default=1.5, gt=0)
    max_positions_per_symbol: int = Field(default=1, ge=1)
    max_lot: float = Field(gt=0)
    daily_loss_limit_pct: float = Field(default=3.0, gt=0)
    weekly_loss_limit_pct: float = Field(default=6.0, gt=0)
    news_blackout_minutes: int = Field(default=60, ge=0)
    news_blackout_symbols: tuple[str, ...] = ("XAUUSD",)
    news_events_utc: tuple[AwareDatetime, ...] = ()
    block_btc_weekend: bool = True
    semi_auto_approval_minutes: int = Field(default=30, gt=0)
    semi_auto_max_drift_atr_h4: float = Field(default=0.3, gt=0)

    @model_validator(mode="after")
    def _sl_range(self) -> RiskConfig:
        if self.sl_min_atr_d1 >= self.sl_max_atr_d1:
            raise ValueError("sl_min_atr_d1 must be below sl_max_atr_d1")
        return self


class ClaudeConfig(_Strict):
    timeout_seconds: int = Field(default=180, ge=10)
    max_retries: int = Field(default=2, ge=0, le=5)  # extra attempts after an invalid answer
    retry_pause_seconds: float = Field(default=10.0, ge=0)
    # A trigger older than this (bar close to run time) is skipped: the quote no longer matches it.
    max_trigger_delay_minutes: int = Field(default=60, ge=1)


class AppSettings(_Strict):
    """Values from `config/settings.yaml`."""

    symbols: dict[str, SymbolConfig]
    data: DataConfig = DataConfig()
    indicators: IndicatorConfig = IndicatorConfig()
    volume: VolumeConfig = VolumeConfig()
    wyckoff: WyckoffConfig = WyckoffConfig()
    sessions_utc: dict[str, tuple[int, int]]
    macro_context: str = ""
    rules: RulesConfig = RulesConfig()
    strategy: StrategyConfig = StrategyConfig()
    claude: ClaudeConfig = ClaudeConfig()
    risk: RiskConfig

    @model_validator(mode="after")
    def _tp1_meets_min_rr(self) -> AppSettings:
        # With no opposing-zone check, the reward side of R:R is TP1 itself.
        if self.strategy.tp1_r < self.risk.min_rr:
            raise ValueError(f"strategy.tp1_r ({self.strategy.tp1_r}) must be at least risk.min_rr ({self.risk.min_rr})")
        return self

    @model_validator(mode="after")
    def _pullback_band_uses_the_trend_ema(self) -> AppSettings:
        # The trend direction already requires the close beyond this EMA, which is what keeps a
        # pullback from closing past the slow edge of the band.
        if self.strategy.pullback_ema_slow != self.indicators.ema_slope_period:
            raise ValueError("strategy.pullback_ema_slow must equal indicators.ema_slope_period")
        return self

    @model_validator(mode="after")
    def _enough_bars_for_indicators(self) -> AppSettings:
        ind = self.indicators
        needed = max(
            *ind.ema_periods,
            ind.ema_slope_period + ind.ema_slope_lookback,
            ind.rsi_period + 1,
            ind.atr_period,
            ind.fractal_left + ind.fractal_right + 1,
            self.volume.rel_volume_period + 1,
            # H4 compares each bar with the same time of day: about six bars per day.
            self.volume.rel_volume_period * H4_BARS_PER_DAY + 1,
            self.wyckoff.range_min_bars + self.wyckoff.recent_bars,
            self.strategy.pullback_ema_slow,
        )
        if self.data.min_bars < needed:
            raise ValueError(f"data.min_bars ({self.data.min_bars}) is below the {needed} bars the indicators need")
        return self

    @field_validator("symbols")
    @classmethod
    def _non_empty(cls, value: dict[str, SymbolConfig]) -> dict[str, SymbolConfig]:
        if not value:
            raise ValueError("at least one symbol is required")
        return value

    @field_validator("sessions_utc")
    @classmethod
    def _session_hours(cls, value: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
        for name, (start, end) in value.items():
            if not (0 <= start < end <= 24):
                raise ValueError(f"session {name!r} must satisfy 0 <= start < end <= 24")
        return value


class Settings(_Strict):
    env: EnvSettings
    app: AppSettings


def _read_env(env_file: Path) -> dict[str, str]:
    """Merge `.env` with the process environment; the process environment wins."""
    merged = {k: v for k, v in dotenv_values(env_file).items() if v not in (None, "")} if env_file.exists() else {}
    fields = {name.upper() for name in EnvSettings.model_fields}
    merged.update({k: v for k, v in os.environ.items() if k in fields and v != ""})
    return {k.lower(): v for k, v in merged.items() if k in fields}


def load_settings(env_file: Path = DEFAULT_ENV_FILE, settings_file: Path = DEFAULT_SETTINGS_FILE) -> Settings:
    """Load and validate all settings. Raises ConfigError with a readable message on any problem."""
    if not settings_file.exists():
        raise ConfigError(f"settings file not found: {settings_file}")
    try:
        raw_app = yaml.safe_load(settings_file.read_text(encoding="utf-8")) or {}
        return Settings(env=EnvSettings(**_read_env(env_file)), app=AppSettings(**raw_app))
    except (ValidationError, yaml.YAMLError) as exc:
        raise ConfigError(f"invalid configuration: {exc}") from exc
