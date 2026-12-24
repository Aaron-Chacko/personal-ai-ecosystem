"""Background tasks with a persistent history.

Model calls can take minutes, so they run on a worker thread while the
dashboard polls the task row for its status and result.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from . import db
from .llm import LLMError

log = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="task")


def submit(agent: str, kind: str, title: str, payload: dict, fn: Callable[[dict], Any]) -> int:
    task_id = db.execute(
        "INSERT INTO tasks (agent, kind, title, status, input_json, created_at) VALUES (?, ?, ?, 'queued', ?, ?)",
        (agent, kind, title, json.dumps(payload), db.now_iso()),
    )
    _executor.submit(_run, task_id, fn, payload)
    return task_id


def _run(task_id: int, fn: Callable[[dict], Any], payload: dict) -> None:
    db.execute("UPDATE tasks SET status = 'running', started_at = ? WHERE id = ?", (db.now_iso(), task_id))
    try:
        result = fn({**payload, "task_id": task_id})
    except LLMError as e:
        _finish(task_id, "failed", error=str(e))
    except Exception as e:  # recorded on the task so the failure is visible in the dashboard
        log.exception("Task %s failed", task_id)
        _finish(task_id, "failed", error=f"Unexpected error: {e!r}. See data/logs/ecosystem.log.")
    else:
        _finish(task_id, "done", result=result)


def _finish(task_id: int, status: str, result: Any = None, error: str | None = None) -> None:
    db.execute(
        "UPDATE tasks SET status = ?, result_json = ?, error = ?, finished_at = ? WHERE id = ?",
        (status, json.dumps(result) if result is not None else None, error, db.now_iso(), task_id),
    )


def _decode(task: dict) -> dict:
    task["input"] = json.loads(task.pop("input_json") or "null")
    task["result"] = json.loads(task.pop("result_json") or "null")
    return task


def get(task_id: int) -> dict | None:
    task = db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
    return _decode(task) if task else None


def list_tasks(limit: int = 100, kind: str | None = None) -> list[dict]:
    if kind:
        found = db.rows("SELECT * FROM tasks WHERE kind = ? ORDER BY id DESC LIMIT ?", (kind, limit))
    else:
        found = db.rows("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,))
    return [_decode(t) for t in found]


def recover_interrupted() -> None:
    """Tasks left queued or running by a previous process can never finish."""
    db.execute(
        "UPDATE tasks SET status = 'failed', error = 'Interrupted: the API was restarted before this task finished.', "
        "finished_at = ? WHERE status IN ('queued', 'running')",
        (db.now_iso(),),
    )
