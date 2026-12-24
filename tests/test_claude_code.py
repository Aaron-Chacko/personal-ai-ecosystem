import json
import subprocess
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from ecosystem.core import claude_code, config, db, llm, usage


class Verdict(BaseModel):
    label: str
    reasons: list[str]


RESULT = {
    "type": "result", "subtype": "success", "is_error": False, "stop_reason": "tool_use", "session_id": "sess-1",
    "result": '{"label": "Consider", "reasons": ["a"]}',
    "structured_output": {"label": "Consider", "reasons": ["a"]},
    "total_cost_usd": 0.42,
    "usage": {"input_tokens": 20, "output_tokens": 300, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 4000},
    "modelUsage": {"claude-haiku-5-5": {"outputTokens": 10}, "claude-fable-5-2": {"outputTokens": 300}},
}


@pytest.fixture
def cli(monkeypatch):
    """Switch to the Claude Code backend with a fake CLI. Set cli.reply to change what it prints."""
    monkeypatch.setenv("ECOSYSTEM_LLM_BACKEND", "claude_code")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-reach-the-cli")
    monkeypatch.setenv("CLAUDECODE", "1")
    config.get_settings.cache_clear()
    monkeypatch.setattr(claude_code, "_cached", None)
    monkeypatch.setattr(claude_code.shutil, "which", lambda name: "C:/fake/claude.exe")
    state = SimpleNamespace(calls=[], reply=RESULT, returncode=0, logged_in=True)

    def fake_run(cmd, **kwargs):
        state.calls.append((cmd, kwargs))
        if cmd[1:3] == ["auth", "status"]:
            out = {"loggedIn": state.logged_in, "authMethod": "claude.ai", "subscriptionType": "pro"}
            return SimpleNamespace(returncode=0 if state.logged_in else 1, stdout=json.dumps(out), stderr="")
        if isinstance(state.reply, Exception):
            raise state.reply
        stdout = state.reply if isinstance(state.reply, str) else json.dumps(state.reply)
        return SimpleNamespace(returncode=state.returncode, stdout=stdout, stderr="boom")

    monkeypatch.setattr(claude_code.subprocess, "run", fake_run)
    return state


def test_runs_the_cli_and_logs_the_call_without_cost(cli):
    db.set_setting("monthly_budget_usd", 0)  # the API cap must not block subscription calls
    result = llm.run("decision_report", "You are an analyst.", "Evidence pack...", schema=Verdict)

    assert result.data == {"label": "Consider", "reasons": ["a"]}
    assert (result.backend, result.model, result.cost_usd) == ("claude_code", "claude-fable-5-2", 0.0)

    cmd, kwargs = cli.calls[0]
    assert cmd[:4] == ["C:/fake/claude.exe", "-p", "--output-format", "json"]
    assert cmd[cmd.index("--model") + 1] == "claude-fable-5-2" and cmd[cmd.index("--effort") + 1] == "high"
    assert cmd[cmd.index("--tools") + 1] == "" and "--safe-mode" in cmd and "--no-session-persistence" in cmd
    assert cmd[cmd.index("--system-prompt") + 1] == "You are an analyst."
    sent_schema = json.loads(cmd[cmd.index("--json-schema") + 1])
    assert sent_schema["required"] == ["label", "reasons"] and sent_schema["additionalProperties"] is False
    assert kwargs["input"] == "Evidence pack..."
    # API credentials and nested-session markers are kept away from the CLI.
    assert not any(k.startswith(("ANTHROPIC_", "CLAUDE")) for k in kwargs["env"])

    call = db.one("SELECT * FROM llm_calls")
    assert (call["backend"], call["cost_usd"], call["output_tokens"], call["cache_write_tokens"]) == ("claude_code", 0, 300, 4000)
    assert usage.month_spend() == 0


def test_plain_text_answer_without_a_schema(cli):
    cli.reply = {**RESULT, "result": "Hello.", "structured_output": None}
    result = llm.run("education", "sys", "hi")
    assert result.text == "Hello." and result.data is None
    assert "--json-schema" not in cli.calls[0][0]


@pytest.mark.parametrize("reply, returncode, expected", [
    ({**RESULT, "is_error": True, "result": "You've hit your session limit"}, 1, "session limit"),
    ({**RESULT, "subtype": "error_max_turns", "result": None}, 0, "error_max_turns"),
    ({**RESULT, "structured_output": None}, 0, "no structured answer"),
    ("not json at all", 1, "exit code 1"),
    (subprocess.TimeoutExpired("claude", 900), 0, "did not answer within 15 minutes"),
    ({**RESULT, "structured_output": {"label": 5}}, 0, "expected report structure"),
])
def test_cli_failures_become_clear_errors(cli, reply, returncode, expected):
    cli.reply, cli.returncode = reply, returncode
    with pytest.raises(llm.LLMError, match=expected):
        llm.run("decision_report", "sys", "q", schema=Verdict)


def test_cli_failure_is_logged(cli):
    cli.reply = {**RESULT, "is_error": True, "result": "Not logged in"}
    with pytest.raises(llm.LLMError):
        llm.run("education", "sys", "q")
    call = db.one("SELECT * FROM llm_calls")
    assert call["error"] and call["backend"] == "claude_code"


def test_availability_reflects_install_and_login(cli, monkeypatch):
    assert llm.unavailable_reason() is None
    assert claude_code.status() == {"problem": None, "plan": "pro"}

    monkeypatch.setattr(claude_code, "_cached", None)
    cli.logged_in = False
    assert llm.unavailable_reason() == claude_code.NOT_SIGNED_IN

    monkeypatch.setattr(claude_code, "_cached", None)
    monkeypatch.setattr(claude_code.shutil, "which", lambda name: None)
    assert llm.unavailable_reason() == claude_code.NOT_INSTALLED
    with pytest.raises(llm.LLMError, match="not found on PATH"):
        llm.run("education", "sys", "q")


def test_unknown_backend_is_rejected(monkeypatch):
    monkeypatch.setenv("ECOSYSTEM_LLM_BACKEND", "openai")
    config.get_settings.cache_clear()
    with pytest.raises(ValueError, match="Unknown model backend"):
        config.get_settings()


def test_old_databases_gain_the_backend_column():
    with db.connect() as conn:
        conn.execute("ALTER TABLE llm_calls DROP COLUMN backend")
    db.init_db()
    usage.record_call("education", "claude-sonnet-5-5", backend="claude_code")
    assert db.one("SELECT backend FROM llm_calls")["backend"] == "claude_code"
