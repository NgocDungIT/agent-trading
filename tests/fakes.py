"""Test doubles for the Claude CLI and Telegram."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.claude_runner import ClaudeError, ClaudeResult


class FakeRunner:
    """Returns the queued answers in order: a dict is a structured answer, an exception is raised."""

    def __init__(self, *answers: dict[str, Any] | Exception) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, Path, dict[str, Any]]] = []

    def run(self, prompt: str, system_prompt_file: Path, schema: dict[str, Any]) -> ClaudeResult:
        self.calls.append((prompt, system_prompt_file, schema))
        if not self.answers:
            raise ClaudeError("no more fake answers")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return ClaudeResult(answer, json.dumps({"structured_output": answer}), 0.5, "fake 1.0")


class RecordingNotifier:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def send(self, text: str) -> bool:
        self.messages.append(text)
        return True


def verdict(symbol: str, setup_id: str, decision: str = "APPROVE", **overrides: Any) -> dict[str, Any]:
    answer = {
        "symbol": symbol,
        "setup_id": setup_id,
        "verdict": decision,
        "wyckoff": {"context": "markup", "note": "Đang trong pha tăng."},
        "risks": [],
        "confidence": 0.7,
        "reason": "Bối cảnh ủng hộ.",
    }
    answer.update(overrides)
    return answer
