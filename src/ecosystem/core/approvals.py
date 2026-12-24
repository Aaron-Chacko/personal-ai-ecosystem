"""Approval queue. Anything that spends money, deletes data or is otherwise
irreversible is recorded here and only runs when the user approves it."""

from __future__ import annotations

import json
from typing import Any, Callable

from . import db

# kind -> function that performs the action once approved
_handlers: dict[str, Callable[[dict], Any]] = {}


def register(kind: str, handler: Callable[[dict], Any]) -> None:
    _handlers[kind] = handler


def request(kind: str, title: str, details: dict) -> int:
    """Queue an action for approval. An identical pending request is reused."""
    existing = db.one(
        "SELECT id FROM approvals WHERE kind = ? AND title = ? AND status = 'pending'",
        (kind, title),
    )
    if existing:
        return existing["id"]
    return db.execute(
        "INSERT INTO approvals (created_at, kind, title, details_json) VALUES (?, ?, ?, ?)",
        (db.now_iso(), kind, title, json.dumps(details)),
    )


def list_approvals(status: str | None = None) -> list[dict]:
    if status:
        found = db.rows("SELECT * FROM approvals WHERE status = ? ORDER BY id DESC", (status,))
    else:
        found = db.rows("SELECT * FROM approvals ORDER BY id DESC LIMIT 200")
    for a in found:
        a["details"] = json.loads(a.pop("details_json"))
    return found


def decide(approval_id: int, approve: bool, note: str = "") -> dict:
    a = db.one("SELECT * FROM approvals WHERE id = ?", (approval_id,))
    if a is None:
        raise KeyError(f"No approval with id {approval_id}")
    if a["status"] != "pending":
        raise ValueError(f"Approval {approval_id} was already {a['status']}")
    outcome = None
    if approve:
        handler = _handlers.get(a["kind"])
        if handler is None:
            raise ValueError(f"No handler registered for approval kind '{a['kind']}'")
        # Run the action first: if it fails the approval stays pending.
        outcome = handler(json.loads(a["details_json"]))
    status = "approved" if approve else "rejected"
    db.execute(
        "UPDATE approvals SET status = ?, decided_at = ?, note = ? WHERE id = ?",
        (status, db.now_iso(), note, approval_id),
    )
    return {"id": approval_id, "status": status, "outcome": outcome}
