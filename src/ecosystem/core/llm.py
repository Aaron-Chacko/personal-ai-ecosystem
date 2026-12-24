"""The one place that talks to Claude.

Every call is routed by task name (config/models.toml) and logged with its
token usage. Two backends:

  claude_code  runs the prompt through the Claude Code CLI on the account it
               is signed in to; not billed per call.
  api          calls the Anthropic API with ANTHROPIC_API_KEY; billed per
               token and checked against the monthly budget before sending.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from typing import Any

import anthropic
from pydantic import BaseModel

from . import claude_code, usage
from .config import TaskRoute, get_settings, has_api_credentials

log = logging.getLogger(__name__)

# If the model's safety classifiers decline a request, the API re-runs it on a
# fallback model server-side instead of returning a refusal.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(Exception):
    """A model call failed. The message is safe to show to the user."""


class LLMUnavailable(LLMError):
    pass


class BudgetExceeded(LLMError):
    pass


@dataclass
class LLMResult:
    text: str
    data: dict | None
    model: str
    cost_usd: float
    input_tokens: int
    output_tokens: int
    backend: str = "api"


def schema_for(model: type[BaseModel]) -> dict:
    """JSON schema in the shape structured outputs require: every object closed
    (additionalProperties false) with all of its properties required."""

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(n) for n in node]
        if not isinstance(node, dict):
            return node
        out = {k: clean(v) for k, v in node.items() if k not in ("title", "default")}
        if out.get("type") == "object" and "properties" in out:
            out["additionalProperties"] = False
            out["required"] = list(out["properties"])
        return out

    return clean(model.model_json_schema())


def unavailable_reason() -> str | None:
    """Why the model cannot be called right now, or None if it can."""
    if get_settings().backend == "claude_code":
        return claude_code.status()["problem"]
    if not has_api_credentials():
        return (
            "No Anthropic API key is configured. Add ANTHROPIC_API_KEY to the .env file in the project "
            'folder and restart the API, or set backend = "claude_code" in config/models.toml to use your '
            "Claude Code login instead."
        )
    return None


def check_budget(task: str) -> None:
    """The monthly cap applies to the API backend only; the Claude Code backend is not billed per call."""
    if get_settings().backend != "api":
        return
    status = usage.budget_status()
    expected = usage.expected_cost(task)
    if status["spent_usd"] + expected > status["cap_usd"]:
        # Spending more is the user's decision: file a request instead of proceeding.
        top_up = float(max(1, math.ceil(expected)))
        usage.request_budget_increase(top_up)
        raise BudgetExceeded(
            f"Monthly API budget reached: ${status['spent_usd']:.2f} spent of ${status['cap_usd']:.2f} "
            f"for {status['month']}, and this task is expected to cost about ${expected:.2f}. "
            f"A request to add ${top_up:.2f} for this month is waiting under Pending Approvals."
        )


def run(
    task: str,
    system: str,
    user: str,
    schema: type[BaseModel] | None = None,
    client: Any | None = None,
) -> LLMResult:
    route = get_settings().routes[task]
    if client is None and get_settings().backend == "claude_code":
        return _run_claude_code(task, route, system, user, schema)
    if client is None:
        problem = unavailable_reason()
        if problem:
            raise LLMUnavailable(problem)
        client = anthropic.Anthropic(max_retries=3, timeout=900.0)
    check_budget(task)

    output_config: dict[str, Any] = {"effort": route.effort}
    if schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": schema_for(schema)}

    started = time.monotonic()
    try:
        # Streamed so long responses do not hit HTTP timeouts.
        with client.beta.messages.stream(
            model=route.model,
            max_tokens=route.max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config=output_config,
            betas=[FALLBACK_BETA],
            fallbacks="default",
        ) as stream:
            message = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise _failed(task, route.model, started, e, "The API key was rejected. Check ANTHROPIC_API_KEY in .env.")
    except anthropic.PermissionDeniedError as e:
        raise _failed(task, route.model, started, e, f"This API key is not allowed to use {route.model}.")
    except anthropic.BadRequestError as e:
        raise _failed(task, route.model, started, e, f"The API rejected the request: {e.message}")
    except anthropic.RateLimitError as e:
        raise _failed(task, route.model, started, e, "Rate limited by the API after retries. Try again in a minute.")
    except anthropic.APIStatusError as e:
        raise _failed(task, route.model, started, e, f"API error {e.status_code} after retries. Try again later.")
    except anthropic.APIConnectionError as e:
        raise _failed(task, route.model, started, e, "Could not reach the API. Check the internet connection.")

    u = message.usage
    tokens = {
        "input_tokens": u.input_tokens or 0,
        "output_tokens": u.output_tokens or 0,
        "cache_read_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
        "cache_write_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
    }
    cost = usage.record_call(
        task, route.model, message.model, tokens, message.stop_reason,
        getattr(message, "_request_id", None), round(time.monotonic() - started, 1),
    )

    if message.stop_reason == "refusal":
        raise LLMError("The model declined this request, and so did the fallback model.")
    if message.stop_reason == "max_tokens":
        raise LLMError("The response was cut off at the token limit. Raise max_tokens for this task in config/models.toml.")

    text = "".join(block.text for block in message.content if block.type == "text")
    data = _validated(task, schema, text=text) if schema is not None else None
    return LLMResult(text, data, message.model, cost, tokens["input_tokens"], tokens["output_tokens"])


def _run_claude_code(task: str, route: TaskRoute, system: str, user: str, schema: type[BaseModel] | None) -> LLMResult:
    started = time.monotonic()
    try:
        out = claude_code.run(route.model, route.effort, system, user, schema_for(schema) if schema else None)
    except claude_code.ClaudeCodeError as e:
        raise _failed(task, route.model, started, e, str(e), backend="claude_code")
    tokens = out["usage"]
    usage.record_call(
        task, route.model, out["model"], tokens, out["stop_reason"], out["session_id"],
        round(time.monotonic() - started, 1), backend="claude_code",
    )
    data = _validated(task, schema, data=out["data"]) if schema is not None else None
    return LLMResult(out["text"], data, out["model"], 0.0, tokens["input_tokens"], tokens["output_tokens"], "claude_code")


def _validated(task: str, schema: type[BaseModel], text: str | None = None, data: Any = None) -> dict:
    try:
        parsed = schema.model_validate_json(text) if text is not None else schema.model_validate(data)
    except ValueError as e:
        log.error("Structured output failed validation for task %s: %s", task, e)
        raise LLMError("The model's response did not match the expected report structure.") from e
    return parsed.model_dump()


def _failed(task: str, model: str, started: float, error: Exception, message: str, backend: str = "api") -> LLMError:
    log.error("LLM call failed (task=%s model=%s backend=%s): %r", task, model, backend, error)
    usage.record_call(task, model, duration_s=round(time.monotonic() - started, 1), error=repr(error)[:500],
                      backend=backend)
    return LLMError(message)
