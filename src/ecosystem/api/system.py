"""Endpoints shared by every agent: status, usage, approvals, task history."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..core import approvals, db, tasks, usage
from ..core import system as core_system

router = APIRouter()


@router.get("/health")
def health() -> dict:
    return {"ok": True}


@router.get("/system/status")
def status() -> dict:
    return {**core_system.status(), "budget": usage.budget_status(),
            "pending_approvals": len(approvals.list_approvals("pending"))}


@router.get("/system/usage")
def usage_summary() -> dict:
    return usage.usage_summary()


class Budget(BaseModel):
    monthly_budget_usd: float = Field(ge=0, le=1000)


@router.put("/system/budget")
def set_budget(body: Budget) -> dict:
    """The standing monthly cap, set directly by the user."""
    db.set_setting("monthly_budget_usd", body.monthly_budget_usd)
    return usage.budget_status()


@router.get("/approvals")
def list_approvals(status: str | None = None) -> list[dict]:
    return approvals.list_approvals(status)


class Decision(BaseModel):
    approve: bool
    note: str = ""


@router.post("/approvals/{approval_id}")
def decide(approval_id: int, body: Decision) -> dict:
    return approvals.decide(approval_id, body.approve, body.note)


@router.get("/tasks")
def list_tasks(limit: int = 100, kind: str | None = None) -> list[dict]:
    return tasks.list_tasks(limit, kind)


@router.get("/tasks/{task_id}")
def get_task(task_id: int) -> dict:
    task = tasks.get(task_id)
    if task is None:
        raise KeyError(f"No task with id {task_id}")
    return task
