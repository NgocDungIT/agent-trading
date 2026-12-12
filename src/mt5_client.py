"""Broker access behind one interface: `RealMT5Client` (MetaTrader5, Windows) and `MockMT5Client` (CSV).

Times returned here are integer epoch seconds on the broker *server* clock, exactly as MetaTrader 5
reports them. Conversion to UTC happens in `src.data` using the configured server offset.
"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from enum import Enum, IntEnum
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict

from src.config import Settings

log = logging.getLogger(__name__)

RATE_COLUMNS = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
MAX_SYMBOL_SUFFIX = 4  # Exness suffixes are short: "m", "c", ".pro"...


class MT5Error(Exception):
    """Broker call failed or returned unusable data."""


class SymbolResolutionError(MT5Error):
    """No unique tradable broker symbol matches the requested base name."""


class Timeframe(str, Enum):
    W1 = "W1"
    D1 = "D1"
    H4 = "H4"
    H1 = "H1"

    @property
    def seconds(self) -> int:
        return {"W1": 7 * 86_400, "D1": 86_400, "H4": 4 * 3_600, "H1": 3_600}[self.value]


class AccountTradeMode(IntEnum):
    """Mirrors MetaTrader5 ACCOUNT_TRADE_MODE_*."""

    DEMO = 0
    CONTEST = 1
    REAL = 2


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class SymbolSpec(_Frozen):
    name: str
    digits: int
    point: float
    tick_size: float
    tick_value: float
    volume_min: float
    volume_max: float
    volume_step: float
    trade_allowed: bool


class Tick(_Frozen):
    time_server: int
    bid: float
    ask: float


class AccountInfo(_Frozen):
    login: int
    trade_mode: AccountTradeMode
    currency: str
    balance: float
    equity: float
    server: str


class MT5Client(ABC):
    """Read-only broker interface used by data and snapshot code. Order methods arrive in phase 4."""

    @abstractmethod
    def connect(self) -> None: ...

    @abstractmethod
    def shutdown(self) -> None: ...

    @abstractmethod
    def list_symbols(self) -> list[SymbolSpec]: ...

    @abstractmethod
    def symbol_info(self, name: str) -> SymbolSpec: ...

    @abstractmethod
    def get_rates(self, name: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        """Return the latest `count` bars from position 0 (the forming bar included), oldest first."""

    @abstractmethod
    def tick(self, name: str) -> Tick: ...

    @abstractmethod
    def account_info(self) -> AccountInfo: ...

    def select_symbol(self, name: str) -> None:
        """Make a symbol available for quotes. No-op unless the backend needs it."""

    def resolve_symbol(self, base: str, override: str | None = None) -> SymbolSpec:
        """Find the broker symbol for a base name such as XAUUSD (Exness may add a suffix like 'm')."""
        tradable = [s for s in self.list_symbols() if s.trade_allowed]
        if override:
            matches = [s for s in tradable if s.name == override]
            if not matches:
                raise SymbolResolutionError(f"configured broker_symbol {override!r} is not a tradable symbol")
            return self._selected(matches[0])

        exact = [s for s in tradable if s.name.upper() == base.upper()]
        if exact:
            return self._selected(exact[0])
        candidates = [
            s
            for s in tradable
            if s.name.upper().startswith(base.upper()) and 0 < len(s.name) - len(base) <= MAX_SYMBOL_SUFFIX
        ]
        if len(candidates) == 1:
            return self._selected(candidates[0])
        if not candidates:
            raise SymbolResolutionError(f"no tradable symbol found for {base!r}")
        names = sorted(s.name for s in candidates)
        raise SymbolResolutionError(
            f"several symbols match {base!r}: {names}; set symbols.{base}.broker_symbol in settings.yaml"
        )

    def _selected(self, spec: SymbolSpec) -> SymbolSpec:
        self.select_symbol(spec.name)
        log.debug("resolved symbol %s", spec.name)
        return spec


class RealMT5Client(MT5Client):
    """MetaTrader5 terminal on the same Windows machine. The package is imported lazily."""

    def __init__(
        self,
        path: str | None = None,
        login: int | None = None,
        password: str | None = None,
        server: str | None = None,
        timeout_ms: int = 60_000,
    ) -> None:
        self._init_kwargs: dict[str, Any] = {"timeout": timeout_ms}
        for key, value in {"path": path, "login": login, "password": password, "server": server}.items():
            if value:
                self._init_kwargs[key] = value
        self._mt5: Any = None

    @classmethod
    def from_settings(cls, settings: Settings) -> RealMT5Client:
        env = settings.env
        return cls(
            path=env.mt5_path,
            login=env.mt5_login,
            password=env.mt5_password.get_secret_value() if env.mt5_password else None,
            server=env.mt5_server,
        )

    @property
    def mt5(self) -> Any:
        if self._mt5 is None:
            raise MT5Error("not connected; call connect() first")
        return self._mt5

    def connect(self) -> None:
        try:
            import MetaTrader5 as mt5  # noqa: PLC0415 - Windows-only dependency
        except ImportError as exc:
            raise MT5Error("MetaTrader5 package is not installed (it only exists for Windows)") from exc
        if not mt5.initialize(**self._init_kwargs):
            error = mt5.last_error()
            mt5.shutdown()
            raise MT5Error(f"MetaTrader5 initialize failed: {error}")
        self._mt5 = mt5

    def shutdown(self) -> None:
        if self._mt5 is not None:
            self._mt5.shutdown()
            self._mt5 = None

    def list_symbols(self) -> list[SymbolSpec]:
        symbols = self.mt5.symbols_get()
        if symbols is None:
            raise MT5Error(f"symbols_get failed: {self.mt5.last_error()}")
        return [self._spec(s) for s in symbols]

    def symbol_info(self, name: str) -> SymbolSpec:
        info = self.mt5.symbol_info(name)
        if info is None:
            raise MT5Error(f"symbol_info({name!r}) failed: {self.mt5.last_error()}")
        return self._spec(info)

    def select_symbol(self, name: str) -> None:
        if not self.mt5.symbol_select(name, True):
            raise MT5Error(f"symbol_select({name!r}) failed: {self.mt5.last_error()}")

    def get_rates(self, name: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        mt5_tf = getattr(self.mt5, f"TIMEFRAME_{timeframe.value}")
        rates = self.mt5.copy_rates_from_pos(name, mt5_tf, 0, count)
        if rates is None or len(rates) == 0:
            raise MT5Error(f"copy_rates_from_pos({name!r}, {timeframe.value}) failed: {self.mt5.last_error()}")
        return pd.DataFrame(rates)[RATE_COLUMNS]

    def tick(self, name: str) -> Tick:
        tick = self.mt5.symbol_info_tick(name)
        if tick is None:
            raise MT5Error(f"symbol_info_tick({name!r}) failed: {self.mt5.last_error()}")
        if tick.time <= 0 or tick.bid <= 0 or tick.ask <= 0:
            raise MT5Error(f"no quote yet for {name!r} (just selected or market never traded)")
        return Tick(time_server=int(tick.time), bid=tick.bid, ask=tick.ask)

    def account_info(self) -> AccountInfo:
        acc = self.mt5.account_info()
        if acc is None:
            raise MT5Error(f"account_info failed: {self.mt5.last_error()}")
        return AccountInfo(
            login=acc.login,
            trade_mode=AccountTradeMode(acc.trade_mode),
            currency=acc.currency,
            balance=acc.balance,
            equity=acc.equity,
            server=acc.server,
        )

    def _spec(self, s: Any) -> SymbolSpec:
        return SymbolSpec(
            name=s.name,
            digits=s.digits,
            point=s.point,
            tick_size=s.trade_tick_size,
            tick_value=s.trade_tick_value,
            volume_min=s.volume_min,
            volume_max=s.volume_max,
            volume_step=s.volume_step,
            trade_allowed=s.trade_mode == self.mt5.SYMBOL_TRADE_MODE_FULL,
        )


class MockMT5Client(MT5Client):
    """Replays data exported by `scripts/export_sample_data.py`.

    Layout of `data_dir`:
      symbols.json                 {"account": {...}, "symbols": [{"spec": {...}, "tick": {...}}, ...]}
      <BROKER_SYMBOL>_<TF>.csv     columns RATE_COLUMNS, raw MT5 rates including the forming bar
    """

    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir
        self._specs: dict[str, SymbolSpec] = {}
        self._ticks: dict[str, Tick] = {}
        self._account: AccountInfo | None = None

    def connect(self) -> None:
        manifest = self._dir / "symbols.json"
        if not manifest.exists():
            raise MT5Error(
                f"no sample data in {self._dir}; run scripts/export_sample_data.py on a machine with MT5"
            )
        data = json.loads(manifest.read_text(encoding="utf-8"))
        self._account = AccountInfo(**data["account"])
        for entry in data["symbols"]:
            spec = SymbolSpec(**entry["spec"])
            self._specs[spec.name] = spec
            self._ticks[spec.name] = Tick(**entry["tick"])

    def shutdown(self) -> None:
        self._specs.clear()
        self._ticks.clear()

    def list_symbols(self) -> list[SymbolSpec]:
        return list(self._specs.values())

    def symbol_info(self, name: str) -> SymbolSpec:
        return self._lookup(self._specs, name)

    def get_rates(self, name: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        path = self._dir / f"{name}_{timeframe.value}.csv"
        if not path.exists():
            raise MT5Error(f"missing sample file {path.name}")
        return pd.read_csv(path)[RATE_COLUMNS].tail(count).reset_index(drop=True)

    def tick(self, name: str) -> Tick:
        return self._lookup(self._ticks, name)

    def account_info(self) -> AccountInfo:
        if self._account is None:
            raise MT5Error("not connected; call connect() first")
        return self._account

    @staticmethod
    def _lookup(table: dict[str, Any], name: str) -> Any:
        if name not in table:
            raise MT5Error(f"unknown symbol {name!r} in sample data")
        return table[name]


def create_client(settings: Settings) -> MT5Client:
    """Build the backend selected by `MT5_BACKEND`."""
    if settings.env.mt5_backend == "mock":
        return MockMT5Client(settings.env.mock_data_dir)
    return RealMT5Client.from_settings(settings)
