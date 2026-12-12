"""SQLite journal: every Claude call, every decision, the strategy state between runs and paper positions.

Tables:
- analyses: one row per Claude question (prompt, raw CLI output, parsed answer, attempts, errors).
- decisions: what the bot decided at each step and why (setup found/expired, trigger, entry plan,
  Claude verdict, paper position opened/closed).
- position_reviews: Claude's advisory notes on open positions.
- strategy_state: the active setup per symbol and the last D1 bar it was evaluated on.
- paper_positions: positions the bot would hold in SIGNAL_ONLY mode, managed by the strategy code.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from src import strategy as st

SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY,
    created_utc TEXT NOT NULL,
    symbol TEXT NOT NULL,
    kind TEXT NOT NULL,              -- filter | review
    subject_id TEXT NOT NULL,        -- setup_id or position_id
    prompt TEXT NOT NULL,            -- snapshot + setup/position JSON sent to Claude
    raw_responses TEXT NOT NULL,     -- JSON list of CLI stdout, one per attempt
    parsed TEXT,                     -- the accepted answer, JSON
    attempts INTEGER NOT NULL,
    errors TEXT NOT NULL,            -- JSON list
    duration_s REAL NOT NULL,
    cli_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    created_utc TEXT NOT NULL,
    symbol TEXT NOT NULL,
    bar_utc TEXT,                    -- the closed bar the decision was made on
    stage TEXT NOT NULL,             -- setup | trigger | entry | claude | paper
    outcome TEXT NOT NULL,           -- e.g. setup, no_pullback, APPROVE, REJECT, opened, closed
    reason TEXT NOT NULL,
    subject_id TEXT
);
CREATE TABLE IF NOT EXISTS position_reviews (
    id INTEGER PRIMARY KEY,
    created_utc TEXT NOT NULL,
    symbol TEXT NOT NULL,
    position_id TEXT NOT NULL,
    action TEXT,                     -- HOLD | CONSIDER_CLOSE, NULL when Claude failed
    reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strategy_state (
    symbol TEXT PRIMARY KEY,
    setup TEXT,                      -- JSON of the active setup, NULL when none
    last_d1_utc TEXT,                -- newest D1 bar the setup was evaluated on
    last_h4_utc TEXT,                -- newest H4 bar checked for a trigger
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_positions (
    id TEXT PRIMARY KEY,             -- the setup_id it came from
    symbol TEXT NOT NULL,
    status TEXT NOT NULL,            -- open | closed
    position TEXT NOT NULL,          -- JSON of the strategy Position
    last_bar_utc TEXT NOT NULL,      -- newest H4 bar already applied to it
    opened_utc TEXT NOT NULL,
    closed_utc TEXT,
    r_multiple REAL
);
"""


@dataclass(frozen=True)
class StrategyState:
    setup: st.Setup | None = None
    last_d1: pd.Timestamp | None = None  # newest D1 bar the setup was evaluated on
    last_h4: pd.Timestamp | None = None  # newest H4 bar checked for a trigger


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ts(value: pd.Timestamp) -> str:
    return pd.Timestamp(value).isoformat()


def setup_to_json(setup: st.Setup) -> str:
    data = asdict(setup)
    for key in ("found_at", "swing_time", "pullback_start"):
        data[key] = _ts(data[key])
    return json.dumps(data)


def setup_from_json(text: str) -> st.Setup:
    data = json.loads(text)
    for key in ("found_at", "swing_time", "pullback_start"):
        data[key] = pd.Timestamp(data[key])
    return st.Setup(**data)


def position_to_json(pos: st.Position) -> str:
    data = asdict(pos)
    data["opened_at"] = _ts(pos.opened_at)
    data["fills"] = [{**asdict(f), "time": _ts(f.time)} for f in pos.fills]
    return json.dumps(data)


def position_from_json(text: str) -> st.Position:
    data = json.loads(text)
    data["opened_at"] = pd.Timestamp(data["opened_at"])
    data["fills"] = tuple(st.Fill(**{**f, "time": pd.Timestamp(f["time"])}) for f in data["fills"])
    return st.Position(**data)


class Journal:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Autocommit mode: transactions are opened explicitly by `atomic`.
        self._db = sqlite3.connect(path, isolation_level=None, timeout=30)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._depth = 0

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def atomic(self) -> Iterator[sqlite3.Connection]:
        """Group writes: all of them commit together or none does. Nested calls join the outer one."""
        if self._depth:
            self._depth += 1
            try:
                yield self._db
            finally:
                self._depth -= 1
            return
        self._depth = 1
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield self._db
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        else:
            self._db.execute("COMMIT")
        finally:
            self._depth = 0

    def rows(self, table: str) -> list[dict[str, Any]]:
        """All rows of a journal table, oldest first (for reports and tests)."""
        if table not in {"analyses", "decisions", "position_reviews", "strategy_state", "paper_positions"}:
            raise ValueError(f"unknown table {table!r}")
        return [dict(r) for r in self._db.execute(f"SELECT * FROM {table} ORDER BY rowid")]

    # --- Records ---------------------------------------------------------------------------------

    def add_analysis(
        self,
        symbol: str,
        kind: str,
        subject_id: str,
        prompt: str,
        raw_responses: list[str],
        parsed: dict[str, Any] | None,
        errors: list[str],
        duration_s: float,
        cli_version: str,
    ) -> None:
        with self.atomic() as db:
            db.execute(
                "INSERT INTO analyses (created_utc, symbol, kind, subject_id, prompt, raw_responses, parsed,"
                " attempts, errors, duration_s, cli_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    utc_now(),
                    symbol,
                    kind,
                    subject_id,
                    prompt,
                    json.dumps(raw_responses, ensure_ascii=False),
                    None if parsed is None else json.dumps(parsed, ensure_ascii=False),
                    len(raw_responses),
                    json.dumps(errors, ensure_ascii=False),
                    duration_s,
                    cli_version,
                ),
            )

    def add_decision(
        self, symbol: str, bar_utc: pd.Timestamp | None, stage: str, outcome: str, reason: str = "",
        subject_id: str | None = None,
    ) -> None:  # fmt: skip
        with self.atomic() as db:
            db.execute(
                "INSERT INTO decisions (created_utc, symbol, bar_utc, stage, outcome, reason, subject_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (utc_now(), symbol, None if bar_utc is None else _ts(bar_utc), stage, outcome, reason, subject_id),
            )

    def add_review(self, symbol: str, position_id: str, action: str | None, reason: str) -> None:
        with self.atomic() as db:
            db.execute(
                "INSERT INTO position_reviews (created_utc, symbol, position_id, action, reason) VALUES (?, ?, ?, ?, ?)",
                (utc_now(), symbol, position_id, action, reason),
            )

    # --- Strategy state --------------------------------------------------------------------------

    def load_state(self, symbol: str) -> StrategyState:
        row = self._db.execute("SELECT * FROM strategy_state WHERE symbol = ?", (symbol,)).fetchone()
        if row is None:
            return StrategyState()
        return StrategyState(
            setup=setup_from_json(row["setup"]) if row["setup"] else None,
            last_d1=pd.Timestamp(row["last_d1_utc"]) if row["last_d1_utc"] else None,
            last_h4=pd.Timestamp(row["last_h4_utc"]) if row["last_h4_utc"] else None,
        )

    def save_state(self, symbol: str, state: StrategyState) -> None:
        with self.atomic() as db:
            db.execute(
                "INSERT INTO strategy_state (symbol, setup, last_d1_utc, last_h4_utc, updated_utc)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT(symbol) DO UPDATE SET setup = excluded.setup,"
                " last_d1_utc = excluded.last_d1_utc, last_h4_utc = excluded.last_h4_utc,"
                " updated_utc = excluded.updated_utc",
                (
                    symbol,
                    None if state.setup is None else setup_to_json(state.setup),
                    None if state.last_d1 is None else _ts(state.last_d1),
                    None if state.last_h4 is None else _ts(state.last_h4),
                    utc_now(),
                ),
            )

    # --- Paper positions -------------------------------------------------------------------------

    def open_paper(self, position_id: str, symbol: str, pos: st.Position, last_bar: pd.Timestamp) -> None:
        with self.atomic() as db:
            db.execute(
                "INSERT INTO paper_positions (id, symbol, status, position, last_bar_utc, opened_utc)"
                " VALUES (?, ?, 'open', ?, ?, ?)",
                (position_id, symbol, position_to_json(pos), _ts(last_bar), _ts(pos.opened_at)),
            )

    def open_papers(self, symbol: str | None = None) -> list[tuple[str, str, st.Position, pd.Timestamp]]:
        """(position_id, symbol, position, last applied H4 bar) of every open paper position."""
        query = "SELECT id, symbol, position, last_bar_utc FROM paper_positions WHERE status = 'open'"
        args: tuple[str, ...] = ()
        if symbol is not None:
            query, args = query + " AND symbol = ?", (symbol,)
        return [
            (r["id"], r["symbol"], position_from_json(r["position"]), pd.Timestamp(r["last_bar_utc"]))
            for r in self._db.execute(query + " ORDER BY opened_utc", args)
        ]

    def update_paper(self, position_id: str, pos: st.Position, last_bar: pd.Timestamp) -> None:
        closed = pos.closed
        with self.atomic() as db:
            db.execute(
                "UPDATE paper_positions SET position = ?, last_bar_utc = ?, status = ?, closed_utc = ?, r_multiple = ?"
                " WHERE id = ?",
                (
                    position_to_json(pos),
                    _ts(last_bar),
                    "closed" if closed else "open",
                    _ts(pos.fills[-1].time) if closed else None,
                    pos.r_multiple if closed else None,
                    position_id,
                ),
            )
