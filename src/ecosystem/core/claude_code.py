"""Model backend that runs prompts through the Claude Code CLI (`claude -p`).

Calls go out on whatever account Claude Code is signed in to on this machine,
so they count against that plan's usage limits instead of being billed per
token. The CLI runs with no tools and none of the user's Claude Code
customisations: plain text in, JSON out.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time

from .config import get_settings

log = logging.getLogger(__name__)

NOT_INSTALLED = (
    "The Claude Code CLI ('claude') was not found on PATH. Install Claude Code, or set "
    'backend = "api" in config/models.toml and add an API key.'
)
NOT_SIGNED_IN = "Claude Code is not signed in. Run 'claude' in a terminal, sign in, then try again."

_cached: tuple[float, dict] | None = None


class ClaudeCodeError(Exception):
    """The CLI could not produce an answer. The message is safe to show to the user."""


def _env() -> dict[str, str]:
    """Environment for the CLI: no API credentials (they would override the subscription login and
    bill the API instead) and no markers from an enclosing Claude Code session."""
    return {
        k: v for k, v in os.environ.items()
        if k == "CLAUDE_CONFIG_DIR" or not k.startswith(("ANTHROPIC_", "CLAUDE"))
    }


def _cwd() -> str:
    data_dir = get_settings().data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    return str(data_dir)


def status() -> dict:
    """{'problem': why the CLI cannot be used, or None; 'plan': the signed-in plan type}. Cached for a minute."""
    global _cached
    if _cached and time.monotonic() - _cached[0] < 60:
        return _cached[1]
    exe = shutil.which("claude")
    if exe is None:
        result = {"problem": NOT_INSTALLED, "plan": None}
    else:
        try:
            proc = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                                  env=_env(), cwd=_cwd(), timeout=30)
            info = json.loads(proc.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            log.warning("Could not read Claude Code login status: %r", e)
            info = {}
        if info.get("loggedIn"):
            result = {"problem": None, "plan": info.get("subscriptionType")}
        else:
            result = {"problem": NOT_SIGNED_IN, "plan": None}
    _cached = (time.monotonic(), result)
    return result


def run(model: str, effort: str, system: str, user: str, schema: dict | None = None, timeout: int = 900) -> dict:
    """Send one prompt. Returns text, data (when a schema was given), model, usage, stop_reason, session_id."""
    exe = shutil.which("claude")
    if exe is None:
        raise ClaudeCodeError(NOT_INSTALLED)
    cmd = [
        exe, "-p", "--output-format", "json", "--model", model, "--effort", effort,
        "--tools", "",                 # no file, shell or web access
        "--safe-mode",                 # ignore CLAUDE.md, memory, skills, plugins, hooks and MCP servers
        "--no-session-persistence",    # do not save the conversation to Claude Code's history
        "--system-prompt", system,
    ]
    if schema is not None:
        cmd += ["--json-schema", json.dumps(schema)]
    try:
        # The prompt goes in on stdin: it can be far longer than a command line allows.
        proc = subprocess.run(cmd, input=user, capture_output=True, text=True, encoding="utf-8",
                              env=_env(), cwd=_cwd(), timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise ClaudeCodeError(f"Claude Code did not answer within {timeout // 60} minutes.") from e
    except OSError as e:
        raise ClaudeCodeError(f"Could not start Claude Code: {e}") from e

    try:
        result = json.loads(proc.stdout)
    except ValueError as e:
        detail = (proc.stderr or proc.stdout).strip()[:300]
        raise ClaudeCodeError(f"Claude Code failed (exit code {proc.returncode}): {detail}") from e
    if proc.returncode != 0 or result.get("is_error") or result.get("subtype") != "success":
        detail = str(result.get("result") or result.get("subtype") or "unknown error")[:300]
        raise ClaudeCodeError(f"Claude Code could not complete the request: {detail}")
    data = result.get("structured_output")
    if schema is not None and data is None:
        raise ClaudeCodeError("Claude Code returned no structured answer; the model may have declined the request.")

    used = result.get("usage") or {}
    by_model = result.get("modelUsage") or {}
    served = max(by_model, key=lambda m: by_model[m].get("outputTokens", 0)) if by_model else model
    return {
        "text": result.get("result") or "",
        "data": data,
        "model": served,
        "stop_reason": result.get("stop_reason"),
        "session_id": result.get("session_id"),
        "usage": {
            "input_tokens": used.get("input_tokens", 0),
            "output_tokens": used.get("output_tokens", 0),
            "cache_read_tokens": used.get("cache_read_input_tokens", 0),
            "cache_write_tokens": used.get("cache_creation_input_tokens", 0),
        },
    }
