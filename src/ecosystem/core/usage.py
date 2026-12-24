"""API cost tracking and the monthly spending cap."""

from __future__ import annotations

from datetime import datetime, timezone

from . import approvals, db
from .config import get_settings


def current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def cost_usd(model_requested: str, model_served: str | None, usage: dict) -> tuple[float, bool]:
    """Cost of one call in USD and whether the figure is approximate.

    Approximate means the serving model has no entry in the pricing table (for
    example after a server-side fallback), so the requested model's rate was used.
    """
    pricing = get_settings().pricing
    approximate = False
    rates = pricing.get(model_served or model_requested)
    if rates is None:
        rates = pricing.get(model_requested)
        approximate = True
    if rates is None:
        return 0.0, True
    inp, out = rates["input"], rates["output"]
    cache_read = rates.get("cache_read", inp * 0.1)
    total = (
        usage.get("input_tokens", 0) * inp
        + usage.get("output_tokens", 0) * out
        + usage.get("cache_read_tokens", 0) * cache_read
        + usage.get("cache_write_tokens", 0) * inp * 1.25
    ) / 1_000_000
    return round(total, 6), approximate


def record_call(
    task: str,
    model_requested: str,
    model_served: str | None = None,
    usage: dict | None = None,
    stop_reason: str | None = None,
    request_id: str | None = None,
    duration_s: float | None = None,
    error: str | None = None,
    backend: str = "api",
) -> float:
    """Log one model call. Only API calls carry a cost; Claude Code calls are not billed per call."""
    usage = usage or {}
    billed = backend == "api" and not error
    cost, approximate = cost_usd(model_requested, model_served, usage) if billed else (0.0, False)
    db.execute(
        "INSERT INTO llm_calls (ts, task, model_requested, model_served, input_tokens, output_tokens, "
        "cache_read_tokens, cache_write_tokens, cost_usd, cost_approximate, stop_reason, request_id, "
        "duration_s, error, backend) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            db.now_iso(), task, model_requested, model_served,
            usage.get("input_tokens", 0), usage.get("output_tokens", 0),
            usage.get("cache_read_tokens", 0), usage.get("cache_write_tokens", 0),
            cost, int(approximate), stop_reason, request_id, duration_s, error, backend,
        ),
    )
    return cost


def month_spend(month: str | None = None) -> float:
    month = month or current_month()
    r = db.one("SELECT COALESCE(SUM(cost_usd), 0) AS total FROM llm_calls WHERE ts LIKE ?", (month + "%",))
    return round(r["total"], 6)


def budget_status() -> dict:
    month = current_month()
    base = float(db.get_setting("monthly_budget_usd", get_settings().default_monthly_budget_usd))
    extra = float(db.get_setting(f"budget_extra:{month}", 0.0))
    spent = month_spend(month)
    return {
        "month": month,
        "base_cap_usd": base,
        "extra_approved_usd": extra,
        "cap_usd": base + extra,
        "spent_usd": spent,
        "remaining_usd": round(base + extra - spent, 6),
    }


def expected_cost(task: str) -> float:
    """Average actual cost of this task's successful calls, or the configured estimate."""
    r = db.one(
        "SELECT AVG(cost_usd) AS avg, COUNT(*) AS n FROM llm_calls WHERE task = ? AND error IS NULL",
        (task,),
    )
    if r and r["n"] >= 3:
        return float(r["avg"])
    return get_settings().routes[task].est_cost_usd


def request_budget_increase(extra_usd: float) -> int:
    month = current_month()
    return approvals.request(
        "budget_increase",
        f"Raise the {month} API budget by ${extra_usd:.2f}",
        {"month": month, "extra_usd": extra_usd},
    )


def _apply_budget_increase(details: dict) -> dict:
    key = f"budget_extra:{details['month']}"
    new_total = float(db.get_setting(key, 0.0)) + float(details["extra_usd"])
    db.set_setting(key, new_total)
    return {"month": details["month"], "extra_approved_usd": new_total}


approvals.register("budget_increase", _apply_budget_increase)


def usage_summary() -> dict:
    by_task = db.rows(
        "SELECT task, model_served AS model, backend, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens, "
        "SUM(output_tokens) AS output_tokens, ROUND(SUM(cost_usd), 4) AS cost_usd "
        "FROM llm_calls WHERE ts LIKE ? AND error IS NULL GROUP BY task, model_served, backend",
        (current_month() + "%",),
    )
    recent = db.rows("SELECT * FROM llm_calls ORDER BY id DESC LIMIT 50")
    return {"budget": budget_status(), "by_task": by_task, "recent": recent}
