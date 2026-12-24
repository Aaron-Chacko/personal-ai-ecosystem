"""SQLite storage. One short-lived connection per operation; WAL so the API
and background tasks can read and write concurrently."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from .config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, task TEXT NOT NULL,
    model_requested TEXT NOT NULL, model_served TEXT,
    input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0,
    cache_read_tokens INTEGER DEFAULT 0, cache_write_tokens INTEGER DEFAULT 0,
    cost_usd REAL DEFAULT 0, cost_approximate INTEGER DEFAULT 0,
    stop_reason TEXT, request_id TEXT, duration_s REAL, error TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, kind TEXT NOT NULL,
    title TEXT NOT NULL, details_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', decided_at TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY, agent TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
    status TEXT NOT NULL, input_json TEXT, result_json TEXT, error TEXT,
    created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT
);

CREATE TABLE IF NOT EXISTS fin_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1), data_json TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_expenses (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, essential INTEGER NOT NULL,
    kind TEXT NOT NULL, monthly_amount REAL NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_liabilities (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, outstanding REAL NOT NULL,
    emi REAL NOT NULL, annual_rate REAL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_goals (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, target_amount REAL NOT NULL,
    target_date TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_risk_assessments (
    id INTEGER PRIMARY KEY, taken_at TEXT NOT NULL,
    answers_json TEXT NOT NULL, result_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_snapshots (
    month TEXT PRIMARY KEY, data_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_log (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, question TEXT NOT NULL,
    concepts_json TEXT NOT NULL, task_id INTEGER
);

CREATE TABLE IF NOT EXISTS mf_schemes (
    code INTEGER PRIMARY KEY, name TEXT NOT NULL, amc TEXT, category TEXT,
    plan TEXT, option TEXT, isin TEXT, nav REAL, nav_date TEXT, fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mf_schemes_name ON mf_schemes(name);
CREATE TABLE IF NOT EXISTS mf_nav (
    code INTEGER NOT NULL, date TEXT NOT NULL, nav REAL NOT NULL, PRIMARY KEY (code, date)
);
CREATE TABLE IF NOT EXISTS mf_watchlist (
    code INTEGER PRIMARY KEY, added_at TEXT NOT NULL,
    expense_ratio REAL, expense_ratio_source TEXT, expense_ratio_date TEXT,
    history_fetched_at TEXT, history_source TEXT, crosscheck TEXT
);

CREATE TABLE IF NOT EXISTS stocks (
    id INTEGER PRIMARY KEY, symbol TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    sector TEXT, is_financial INTEGER NOT NULL DEFAULT 0,
    price REAL, price_date TEXT, shares_cr REAL, source TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_financials (
    stock_id INTEGER NOT NULL REFERENCES stocks(id) ON DELETE CASCADE,
    fiscal_year TEXT NOT NULL, data_json TEXT NOT NULL,
    PRIMARY KEY (stock_id, fiscal_year)
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # Added after the first release: which backend made each call.
        if "backend" not in {c["name"] for c in conn.execute("PRAGMA table_info(llm_calls)")}:
            conn.execute("ALTER TABLE llm_calls ADD COLUMN backend TEXT NOT NULL DEFAULT 'api'")


def rows(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def one(sql: str, params: tuple = ()) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(sql, params).fetchone()
        return dict(r) if r else None


def execute(sql: str, params: tuple = ()) -> int:
    """Run a write statement; returns lastrowid."""
    with connect() as conn:
        return conn.execute(sql, params).lastrowid


def get_setting(key: str, default: Any = None) -> Any:
    r = one("SELECT value FROM settings WHERE key = ?", (key,))
    return json.loads(r["value"]) if r else default


def set_setting(key: str, value: Any) -> None:
    execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(value), now_iso()),
    )
