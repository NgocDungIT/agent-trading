import json
import subprocess

import pytest

from src import analyzer as an
from src.claude_runner import ClaudeCliRunner, ClaudeError, parse_cli_output
from src.mt5_client import MockMT5Client
from src.snapshot import build_snapshot
from tests.fakes import FakeRunner, verdict

SETUP = {"side": "long", "entry": 2650.0, "sl": 2600.0, "tp1": 2750.0}
SID = "XAUUSD-long-20260105T0400"


@pytest.fixture
def snapshot(settings):
    client = MockMT5Client(settings.env.mock_data_dir)
    client.connect()
    return build_snapshot(client, settings, "XAUUSD")


def test_valid_answer_is_accepted_on_the_first_try(snapshot):
    runner = FakeRunner(verdict("XAUUSD", SID))
    out = an.filter_setup(runner, snapshot, SETUP, SID, max_retries=2)
    assert (out.verdict.verdict, out.failed, out.attempts.count) == ("APPROVE", False, 1)
    prompt, system, schema = runner.calls[0]
    sent = json.loads(prompt)
    assert sent["setup_id"] == SID and sent["setup"] == SETUP and sent["market"]["symbol"] == "XAUUSD"
    assert system == an.FILTER_PROMPT and system.exists()
    assert "$ref" not in json.dumps(schema) and schema["properties"]["wyckoff"]["type"] == "object"


def test_invalid_answer_is_retried(snapshot):
    runner = FakeRunner(verdict("XAUUSD", SID, confidence=1.5), verdict("XAUUSD", SID, "REJECT"))
    out = an.filter_setup(runner, snapshot, SETUP, SID, max_retries=2)
    assert (out.verdict.verdict, out.failed, out.attempts.count) == ("REJECT", False, 2)
    assert "invalid answer" in out.attempts.errors[0]


@pytest.mark.parametrize(
    "bad",
    [
        verdict("XAUUSD", SID, verdict="MAYBE"),
        {"symbol": "XAUUSD"},
        verdict("XAUUSD", "XAUUSD-long-other"),  # wrong setup
        verdict("BTCUSD", SID),  # wrong symbol
        ClaudeError("claude -p timed out after 180s"),
    ],
    ids=["bad_enum", "missing_fields", "setup_id_mismatch", "symbol_mismatch", "timeout"],
)
def test_failures_after_the_retries_reject(snapshot, bad):
    runner = FakeRunner(bad, bad, bad)
    out = an.filter_setup(runner, snapshot, SETUP, SID, max_retries=2)
    assert out.failed and out.verdict.verdict == "REJECT" and out.verdict.confidence == 0.0
    assert out.attempts.count == 3 and len(runner.calls) == 3
    assert "Không có câu trả lời hợp lệ" in out.verdict.reason


def test_review_position(snapshot):
    pid = "XAUUSD-long-20260101T0000"
    runner = FakeRunner({"symbol": "XAUUSD", "position_id": pid, "action": "HOLD", "reason": "Xu hướng còn."})
    out = an.review_position(runner, snapshot, {"side": "long"}, pid, max_retries=0)
    assert out.review.action == "HOLD"
    assert runner.calls[0][1] == an.REVIEW_PROMPT
    failed = an.review_position(FakeRunner(ClaudeError("boom")), snapshot, {"side": "long"}, pid, max_retries=0)
    assert failed.review is None and failed.attempts.errors == ["boom"]


# --- CLI runner --------------------------------------------------------------------------------------


def cli_json(**fields):
    return json.dumps({"type": "result", "is_error": False, "result": "", **fields})


def test_parse_cli_output():
    assert parse_cli_output(0, cli_json(structured_output={"a": 1}), "") == {"a": 1}
    with pytest.raises(ClaudeError, match="exited 1"):
        parse_cli_output(1, "", "rate limited")
    with pytest.raises(ClaudeError, match="non-JSON"):
        parse_cli_output(0, "hello", "")
    with pytest.raises(ClaudeError, match="no structured_output"):
        parse_cli_output(0, cli_json(), "")
    with pytest.raises(ClaudeError, match="reported an error"):
        parse_cli_output(0, cli_json(is_error=True, result="usage limit"), "")
    with pytest.raises(ClaudeError, match="not an object"):
        parse_cli_output(0, "[1, 2]", "")


def test_cli_command_is_isolated(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "2.1.339 (Claude Code)", "")
        seen.update(cmd=cmd, **kw)
        return subprocess.CompletedProcess(cmd, 0, cli_json(structured_output={"ok": True}), "")

    monkeypatch.setattr("src.claude_runner.BOT_CLAUDE_CONFIG_DIR", tmp_path / "claude-config")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    monkeypatch.setattr(subprocess, "run", fake_run)
    runner = ClaudeCliRunner("claude", "claude-haiku-5-5", 60, "oauth-token")
    result = runner.run("PROMPT", tmp_path / "system.md", {"type": "object"})
    assert result.structured == {"ok": True} and result.cli_version == "2.1.339 (Claude Code)"
    cmd = seen["cmd"]
    for flag, value in [("--tools", ""), ("--setting-sources", ""), ("--model", "claude-haiku-5-5"), ("--output-format", "json")]:
        assert cmd[cmd.index(flag) + 1] == value
    assert "--strict-mcp-config" in cmd and "--no-session-persistence" in cmd and "-p" in cmd
    assert "PROMPT" not in cmd and seen["input"] == "PROMPT"  # the prompt goes through stdin
    assert "ANTHROPIC_API_KEY" not in seen["env"]
    assert seen["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth-token"
    assert seen["env"]["CLAUDE_CONFIG_DIR"].endswith("claude-config")
    assert "claude-bot-" in seen["cwd"] and seen["timeout"] == 60  # a fresh temporary directory
    assert cmd[cmd.index("--system-prompt-file") + 1] == str((tmp_path / "system.md").resolve())
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == {"type": "object"}


def test_cli_env_without_token_uses_the_machine_login(monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/somewhere/else")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://proxy.invalid")
    monkeypatch.setenv("CLAUDECODE", "1")
    env = ClaudeCliRunner("claude", "m", 60, None)._env()
    assert not any(k.upper().startswith(("ANTHROPIC_", "CLAUDE")) for k in env)
    assert "PATH" in env or "Path" in env


def test_runner_exception_of_any_kind_is_a_failed_attempt(snapshot):
    out = an.filter_setup(FakeRunner(ValueError("odd"), verdict("XAUUSD", SID)), snapshot, SETUP, SID, max_retries=1)
    assert out.verdict.verdict == "APPROVE" and out.attempts.errors == ["ValueError: odd"]


def test_cli_timeout_becomes_claude_error(tmp_path, monkeypatch):
    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 60)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(ClaudeError, match="timed out"):
        ClaudeCliRunner("claude", "m", 60, None).run("p", tmp_path / "s.md", {})


@pytest.mark.claude
def test_real_cli_filters_a_setup(snapshot, settings):
    """Calls the real `claude -p` once (uses the subscription). Run with `pytest -m claude`."""
    runner = ClaudeCliRunner.from_settings(settings)
    out = an.filter_setup(runner, snapshot, SETUP, SID, max_retries=1)
    assert not out.failed, out.attempts.errors
    assert out.verdict.setup_id == SID and out.verdict.verdict in {"APPROVE", "REJECT"}
