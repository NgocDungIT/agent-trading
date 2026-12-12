"""Claude as the second filter: approve or reject a setup the code found, and comment on open positions.

Claude never sets prices. A failed, late or invalid answer after the retries counts as REJECT for a
setup and as an error note for a position review.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.claude_runner import ClaudeError, ClaudeRunner
from src.config import PROJECT_ROOT
from src.snapshot import MarketSnapshot

log = logging.getLogger(__name__)

FILTER_PROMPT = PROJECT_ROOT / "prompts" / "filter_system.md"
REVIEW_PROMPT = PROJECT_ROOT / "prompts" / "review_system.md"


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


AnswerT = TypeVar("AnswerT", bound=_Answer)


class WyckoffRead(_Answer):
    context: Literal["accumulation", "markup", "distribution", "markdown", "unclear"]
    note: str


class FilterVerdict(_Answer):
    symbol: str
    setup_id: str
    verdict: Literal["APPROVE", "REJECT"]
    wyckoff: WyckoffRead
    risks: list[str]
    confidence: float = Field(ge=0, le=1)
    reason: str


class PositionReview(_Answer):
    symbol: str
    position_id: str
    action: Literal["HOLD", "CONSIDER_CLOSE"]
    reason: str


def json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The model's JSON schema with `$ref`s inlined, as one self-contained object for `--json-schema`."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def inline(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {k: inline(v) for k, v in node.items()}
        if isinstance(node, list):
            return [inline(v) for v in node]
        return node

    return inline(schema)


@dataclass
class Attempts:
    """Every call made for one question, for the journal."""

    raw: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duration_s: float = 0.0
    cli_version: str = "unknown"

    @property
    def count(self) -> int:
        return len(self.raw)  # one entry per call, empty when the CLI itself failed

    @property
    def last_error(self) -> str:
        return (self.errors or ["?"])[-1]


@dataclass(frozen=True)
class FilterOutcome:
    verdict: FilterVerdict
    attempts: Attempts
    prompt: str
    failed: bool  # True when the verdict is the fail-closed REJECT


@dataclass(frozen=True)
class ReviewOutcome:
    review: PositionReview | None  # None when Claude gave no valid answer
    attempts: Attempts
    prompt: str


def _prompt(question: dict[str, Any], snapshot: MarketSnapshot) -> str:
    """The question plus the market snapshot, as compact JSON."""
    return json.dumps(
        {**question, "market": json.loads(snapshot.to_prompt_json())}, ensure_ascii=False, separators=(",", ":")
    )


def _ask(
    runner: ClaudeRunner,
    prompt: str,
    system_prompt: Path,
    model: type[AnswerT],
    max_retries: int,
    expected: dict[str, str],
    pause_s: float,
) -> tuple[AnswerT | None, Attempts]:
    """Ask up to 1 + `max_retries` times until the answer parses and echoes the `expected` fields."""
    attempts = Attempts()
    schema = json_schema(model)
    for attempt in range(1 + max_retries):
        if attempt and pause_s:
            time.sleep(pause_s)
        try:
            result = runner.run(prompt, system_prompt, schema)
        except Exception as exc:  # fail closed on anything, not only ClaudeError
            attempts.errors.append(str(exc) if isinstance(exc, ClaudeError) else f"{type(exc).__name__}: {exc}")
            attempts.raw.append("")
            log.warning("Claude attempt %d failed: %s", attempt + 1, attempts.errors[-1])
            continue
        attempts.raw.append(result.raw)
        attempts.duration_s += result.duration_s
        attempts.cli_version = result.cli_version
        try:
            answer = model.model_validate(result.structured)
        except ValidationError as exc:
            attempts.errors.append(f"invalid answer: {exc.errors()[:3]}")
            log.warning("Claude attempt %d gave an invalid answer", attempt + 1)
            continue
        mismatched = {k: v for k, v in expected.items() if getattr(answer, k) != v}
        if mismatched:
            attempts.errors.append(f"answer is about {', '.join(f'{k}={getattr(answer, k)!r}' for k in mismatched)}")
            log.warning("Claude attempt %d answered about the wrong %s", attempt + 1, ", ".join(mismatched))
            continue
        return answer, attempts
    return None, attempts


def filter_setup(
    runner: ClaudeRunner,
    snapshot: MarketSnapshot,
    setup: dict[str, Any],
    setup_id: str,
    max_retries: int,
    retry_pause_s: float = 0.0,
) -> FilterOutcome:
    """APPROVE or REJECT the code's setup. Any failure after the retries is a REJECT."""
    prompt = _prompt({"task": "filter_setup", "setup_id": setup_id, "setup": setup}, snapshot)
    expected = {"symbol": snapshot.symbol, "setup_id": setup_id}
    answer, attempts = _ask(runner, prompt, FILTER_PROMPT, FilterVerdict, max_retries, expected, retry_pause_s)
    if answer is not None:
        return FilterOutcome(answer, attempts, prompt, failed=False)
    fallback = FilterVerdict(
        symbol=snapshot.symbol,
        setup_id=setup_id,
        verdict="REJECT",
        wyckoff=WyckoffRead(context="unclear", note=""),
        risks=[],
        confidence=0.0,
        reason=f"Không có câu trả lời hợp lệ từ Claude sau {attempts.count} lần: {attempts.last_error[:200]}",
    )
    return FilterOutcome(fallback, attempts, prompt, failed=True)


def review_position(
    runner: ClaudeRunner,
    snapshot: MarketSnapshot,
    position: dict[str, Any],
    position_id: str,
    max_retries: int,
    retry_pause_s: float = 0.0,
) -> ReviewOutcome:
    """Claude's advisory HOLD / CONSIDER_CLOSE for an open position. The bot never acts on it."""
    prompt = _prompt({"task": "review_position", "position_id": position_id, "position": position}, snapshot)
    expected = {"symbol": snapshot.symbol, "position_id": position_id}
    answer, attempts = _ask(runner, prompt, REVIEW_PROMPT, PositionReview, max_retries, expected, retry_pause_s)
    return ReviewOutcome(answer, attempts, prompt)
