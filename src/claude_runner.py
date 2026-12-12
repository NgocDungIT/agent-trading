"""Call Claude through the Claude Code CLI (`claude -p`) as a pure function: prompt in, JSON out.

No tools, no MCP servers, no settings files, no session history, an empty working directory, and
no `ANTHROPIC_API_KEY` in the child environment. With `CLAUDE_CODE_OAUTH_TOKEN` configured the CLI
also gets its own config directory, so the user's personal Claude Code setup never leaks in.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from src.config import PROJECT_ROOT, Settings

log = logging.getLogger(__name__)

BOT_CLAUDE_CONFIG_DIR = PROJECT_ROOT / "var" / "claude-config"
STRIPPED_ENV_PREFIXES = ("ANTHROPIC_", "CLAUDE")


class ClaudeError(Exception):
    """The CLI failed, timed out or returned no structured output."""


@dataclass(frozen=True)
class ClaudeResult:
    structured: dict[str, Any]
    raw: str  # full CLI stdout, kept for the journal
    duration_s: float
    cli_version: str


class ClaudeRunner(Protocol):
    def run(self, prompt: str, system_prompt_file: Path, schema: dict[str, Any]) -> ClaudeResult: ...


class ClaudeCliRunner:
    def __init__(self, cli_path: str, model: str, timeout_s: int, oauth_token: str | None) -> None:
        self._cli = cli_path
        self._model = model
        self._timeout = timeout_s
        self._token = oauth_token
        self._version: str | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> ClaudeCliRunner:
        env = settings.env
        token = env.claude_code_oauth_token.get_secret_value() if env.claude_code_oauth_token else None
        if token is None:
            log.warning("CLAUDE_CODE_OAUTH_TOKEN not set: using the Claude Code login of this machine")
        return cls(env.claude_cli_path, env.claude_model, settings.app.claude.timeout_seconds, token)

    def _env(self) -> dict[str, str]:
        """The parent environment without any Anthropic/Claude Code variable (API keys, alternative
        endpoints or providers, the caller's own Claude Code session), plus the bot's own token."""
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(STRIPPED_ENV_PREFIXES)}
        if self._token:
            env["CLAUDE_CODE_OAUTH_TOKEN"] = self._token
            BOT_CLAUDE_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            env["CLAUDE_CONFIG_DIR"] = str(BOT_CLAUDE_CONFIG_DIR)
        return env

    def version(self) -> str:
        if self._version is None:
            try:
                out = subprocess.run(
                    [self._cli, "--version"], capture_output=True, text=True, timeout=30, env=self._env(), check=False
                )
                self._version = out.stdout.strip() or "unknown"
            except (OSError, subprocess.TimeoutExpired):
                self._version = "unknown"
        return self._version

    def command(self, system_prompt_file: Path, schema: dict[str, Any]) -> list[str]:
        return [
            self._cli,
            "-p",
            "--system-prompt-file",
            str(system_prompt_file),
            "--json-schema",
            json.dumps(schema, separators=(",", ":")),
            "--output-format",
            "json",
            "--tools",
            "",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--model",
            self._model,
        ]

    def run(self, prompt: str, system_prompt_file: Path, schema: dict[str, Any]) -> ClaudeResult:
        """One CLI call; the prompt goes through stdin to avoid command-line length limits."""
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="claude-bot-", ignore_cleanup_errors=True) as workdir:
            try:
                proc = subprocess.run(
                    self.command(system_prompt_file.resolve(), schema),
                    input=prompt,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self._timeout,
                    cwd=workdir,
                    env=self._env(),
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise ClaudeError(f"claude -p timed out after {self._timeout}s") from exc
            except OSError as exc:
                raise ClaudeError(f"cannot run {self._cli!r}: {exc}") from exc
        duration = time.monotonic() - started
        return ClaudeResult(parse_cli_output(proc.returncode, proc.stdout, proc.stderr), proc.stdout, duration, self.version())


def parse_cli_output(returncode: int, stdout: str, stderr: str) -> dict[str, Any]:
    """The `structured_output` object of a successful `--output-format json` run."""
    if returncode != 0:
        raise ClaudeError(f"claude -p exited {returncode}: {(stderr or stdout).strip()[:500]}")
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ClaudeError(f"claude -p printed non-JSON output: {stdout[:200]!r}") from exc
    if not isinstance(payload, dict):
        raise ClaudeError("claude -p printed JSON that is not an object")
    if payload.get("is_error"):
        raise ClaudeError(f"claude -p reported an error: {str(payload.get('result'))[:500]}")
    structured = payload.get("structured_output")
    if not isinstance(structured, dict):
        raise ClaudeError("claude -p returned no structured_output")
    return structured
