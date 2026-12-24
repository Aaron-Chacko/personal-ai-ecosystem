"""Financial profile, budget, liabilities and goals: models and storage."""

from __future__ import annotations

import json
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from ..core import approvals, db


class FinancialProfile(BaseModel):
    """Editable profile. Defaults are made-up sample values; enter your own in the app."""

    location: str = "India"
    income_min: float = Field(50000, ge=0, description="Lowest typical monthly take-home, Rs")
    income_max: float = Field(80000, ge=0, description="Highest typical monthly take-home, Rs")
    income_stability: Literal["stable", "mostly_stable", "variable", "unknown"] = "unknown"
    dependants: int | None = Field(None, ge=0)
    emergency_savings: float | None = Field(None, ge=0, description="Liquid savings available today, Rs")
    investable_capital: float = Field(0, ge=0)
    stated_monthly_surplus_max: float = Field(10000, ge=0)
    investment_horizon: str = "Not recorded"
    experience: str = "Not recorded"
    emergency_split_pct: int = Field(
        70, ge=0, le=100,
        description="Share of monthly surplus sent to the emergency fund while it is being built",
    )


class Expense(BaseModel):
    name: str = Field(min_length=1)
    essential: bool
    kind: Literal["fixed", "variable"] = "fixed"
    monthly_amount: float = Field(gt=0)


class Liability(BaseModel):
    name: str = Field(min_length=1)
    outstanding: float = Field(ge=0)
    emi: float = Field(ge=0)
    annual_rate: float | None = Field(None, ge=0, le=100)


class Goal(BaseModel):
    name: str = Field(min_length=1)
    target_amount: float = Field(gt=0)
    target_date: date


def get_profile() -> FinancialProfile:
    r = db.one("SELECT data_json FROM fin_profile WHERE id = 1")
    return FinancialProfile.model_validate_json(r["data_json"]) if r else FinancialProfile()


def save_profile(profile: FinancialProfile) -> FinancialProfile:
    if profile.income_max < profile.income_min:
        raise ValueError("income_max must be at least income_min")
    db.execute(
        "INSERT INTO fin_profile (id, data_json, updated_at) VALUES (1, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET data_json = excluded.data_json, updated_at = excluded.updated_at",
        (profile.model_dump_json(), db.now_iso()),
    )
    return profile


def list_expenses() -> list[dict]:
    found = db.rows("SELECT id, name, essential, kind, monthly_amount FROM fin_expenses ORDER BY essential DESC, id")
    for e in found:
        e["essential"] = bool(e["essential"])
    return found


def add_expense(e: Expense) -> int:
    return db.execute(
        "INSERT INTO fin_expenses (name, essential, kind, monthly_amount, created_at) VALUES (?, ?, ?, ?, ?)",
        (e.name, int(e.essential), e.kind, e.monthly_amount, db.now_iso()),
    )


def list_liabilities() -> list[dict]:
    return db.rows("SELECT id, name, outstanding, emi, annual_rate FROM fin_liabilities ORDER BY id")


def add_liability(item: Liability) -> int:
    return db.execute(
        "INSERT INTO fin_liabilities (name, outstanding, emi, annual_rate, created_at) VALUES (?, ?, ?, ?, ?)",
        (item.name, item.outstanding, item.emi, item.annual_rate, db.now_iso()),
    )


def list_goals() -> list[dict]:
    return db.rows("SELECT id, name, target_amount, target_date FROM fin_goals ORDER BY target_date")


def add_goal(g: Goal) -> int:
    return db.execute(
        "INSERT INTO fin_goals (name, target_amount, target_date, created_at) VALUES (?, ?, ?, ?)",
        (g.name, g.target_amount, g.target_date.isoformat(), db.now_iso()),
    )


_TABLES = {"expense": "fin_expenses", "liability": "fin_liabilities", "goal": "fin_goals"}


def delete_item(kind: str, item_id: int) -> None:
    """Remove a single budget line. Single lines are easy to re-enter, so no approval is needed."""
    db.execute(f"DELETE FROM {_TABLES[kind]} WHERE id = ?", (item_id,))


def save_snapshot(month: str, data: dict) -> None:
    db.execute(
        "INSERT INTO fin_snapshots (month, data_json, created_at) VALUES (?, ?, ?) "
        "ON CONFLICT(month) DO UPDATE SET data_json = excluded.data_json, created_at = excluded.created_at",
        (month, json.dumps(data), db.now_iso()),
    )


def list_snapshots() -> list[dict]:
    return [
        {"month": r["month"], **json.loads(r["data_json"])}
        for r in db.rows("SELECT month, data_json FROM fin_snapshots ORDER BY month")
    ]


def request_reset() -> int:
    return approvals.request(
        "delete_finance_data",
        "Delete all financial profile data",
        {"tables": ["fin_profile", "fin_expenses", "fin_liabilities", "fin_goals",
                    "fin_risk_assessments", "fin_snapshots"]},
    )


def _reset(details: dict) -> dict:
    with db.connect() as conn:
        for table in details["tables"]:
            conn.execute(f"DELETE FROM {table}")
    return {"deleted": details["tables"]}


approvals.register("delete_finance_data", _reset)
