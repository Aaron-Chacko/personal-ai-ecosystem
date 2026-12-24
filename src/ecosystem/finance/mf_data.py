"""Mutual fund data: scheme list and latest NAV from AMFI (official), NAV
history from mfapi.in (an unofficial mirror of AMFI's history).

Everything fetched is stored with its source and retrieval time, and the
mirror's latest NAV is cross-checked against AMFI's official figure.
"""

from __future__ import annotations

import logging
from datetime import datetime

import httpx
import pandas as pd

from ..core import db

log = logging.getLogger(__name__)

AMFI_URL = "https://www.amfiindia.com/spages/NAVAll.txt"
AMFI_SOURCE = "AMFI NAVAll.txt (official)"
MFAPI_URL = "https://api.mfapi.in/mf/{code}"
MFAPI_SOURCE = "mfapi.in (unofficial mirror of AMFI NAV history)"
_HEADERS = {"User-Agent": "Mozilla/5.0 (personal research tool)"}


class DataError(Exception):
    """A data source failed or returned something unusable. Message is safe to show."""


def parse_navall(text: str) -> list[dict]:
    """Parse AMFI's NAVAll.txt. Scheme rows have 8 semicolon-separated fields:
    code; ISIN; ISIN reinvestment; name; plan; option; NAV; date.
    Lines without semicolons are section headers: scheme category, then fund house."""
    schemes: list[dict] = []
    category = amc = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(";")]
        if len(parts) == 8 and parts[0].isdigit():
            try:
                nav = float(parts[6])
            except ValueError:
                nav = None  # AMFI writes "N.A." when no NAV was declared
            try:
                nav_date = datetime.strptime(parts[7], "%d-%b-%Y").date().isoformat()
            except ValueError:
                nav_date = None
            schemes.append({
                "code": int(parts[0]), "isin": parts[1] if parts[1] != "-" else None,
                "name": parts[3], "plan": parts[4], "option": parts[5],
                "nav": nav, "nav_date": nav_date, "category": category, "amc": amc,
            })
        elif len(parts) > 1:
            continue  # column header
        elif "(" in line and line.endswith(")") and "Schemes" in line.split("(")[0]:
            category = line[line.index("(") + 1:-1].strip()
        else:
            amc = line
    return schemes


def refresh_schemes() -> dict:
    try:
        response = httpx.get(AMFI_URL, headers=_HEADERS, timeout=60, follow_redirects=True)
        response.raise_for_status()
    except httpx.HTTPError as e:
        raise DataError(f"Could not download the AMFI scheme list: {e}") from e
    schemes = parse_navall(response.content.decode("utf-8", errors="replace"))
    if len(schemes) < 1000:
        raise DataError(
            f"AMFI's file parsed to only {len(schemes)} schemes; its format may have changed. Existing data kept."
        )
    fetched_at = db.now_iso()
    with db.connect() as conn:
        conn.execute("DELETE FROM mf_schemes")
        conn.executemany(
            "INSERT OR REPLACE INTO mf_schemes (code, name, amc, category, plan, option, isin, nav, nav_date, fetched_at) "
            "VALUES (:code, :name, :amc, :category, :plan, :option, :isin, :nav, :nav_date, :fetched_at)",
            [{**s, "fetched_at": fetched_at} for s in schemes],
        )
    info = {"count": len(schemes), "fetched_at": fetched_at, "source": AMFI_SOURCE}
    db.set_setting("mf_schemes_refresh", info)
    return info


def search(query: str, direct_growth_only: bool = True, limit: int = 50) -> list[dict]:
    words = [w for w in query.split() if w]
    if not words:
        return []
    where = ["(name LIKE ? OR amc LIKE ?)"] * len(words)
    params: list = [p for w in words for p in (f"%{w}%", f"%{w}%")]
    if direct_growth_only:
        # Direct plan, Growth option is the lowest-cost variant. ETFs have no plan variants in AMFI's file.
        where.append("((plan LIKE 'Direct%' AND option LIKE 'Growth%') OR (category LIKE '%ETF%' AND plan = ''))")
    return db.rows(
        f"SELECT code, name, amc, category, plan, option, nav, nav_date FROM mf_schemes "
        f"WHERE {' AND '.join(where)} ORDER BY name LIMIT ?",
        (*params, limit),
    )


def get_scheme(code: int) -> dict:
    scheme = db.one("SELECT * FROM mf_schemes WHERE code = ?", (code,))
    if scheme is None:
        raise DataError(f"Scheme {code} is not in the AMFI list. Refresh the scheme list and search again.")
    return scheme


def fetch_history(code: int) -> dict:
    """Download full NAV history for a scheme and cross-check it against AMFI's latest NAV."""
    scheme = get_scheme(code)
    try:
        response = httpx.get(MFAPI_URL.format(code=code), headers=_HEADERS, timeout=60)
        response.raise_for_status()
        points = response.json().get("data") or []
    except (httpx.HTTPError, ValueError) as e:
        raise DataError(f"Could not download NAV history for scheme {code}: {e}") from e
    history = []
    for p in points:
        try:
            nav = float(p["nav"])
            day = datetime.strptime(p["date"], "%d-%m-%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        if nav > 0:  # a zero NAV is a data error and would break return calculations
            history.append((code, day, nav))
    if not history:
        raise DataError(f"No NAV history returned for scheme {code}.")

    by_date = {d: nav for _, d, nav in history}
    official, official_date = scheme["nav"], scheme["nav_date"]
    last_mirror_date = max(by_date)
    if official is not None and official_date and official_date > last_mirror_date:
        # The mirror lags AMFI: bring the history up to date with the official figure.
        history.append((code, official_date, official))
        crosscheck = f"Mirror history ends {last_mirror_date}; AMFI's official NAV for {official_date} was appended."
    elif official is None or official_date not in by_date:
        crosscheck = f"Not comparable: no mirror NAV for AMFI's latest date ({official_date})."
    elif abs(by_date[official_date] - official) <= 0.0001 * official:
        crosscheck = f"Matches AMFI's official NAV for {official_date}."
    else:
        crosscheck = (
            f"MISMATCH on {official_date}: mirror {by_date[official_date]} vs AMFI {official}. "
            "Treat this fund's history with caution."
        )
        log.warning("NAV cross-check failed for %s: %s", code, crosscheck)

    fetched_at = db.now_iso()
    with db.connect() as conn:
        conn.execute("DELETE FROM mf_nav WHERE code = ?", (code,))
        conn.executemany("INSERT INTO mf_nav (code, date, nav) VALUES (?, ?, ?)", history)
        conn.execute(
            "UPDATE mf_watchlist SET history_fetched_at = ?, history_source = ?, crosscheck = ? WHERE code = ?",
            (fetched_at, MFAPI_SOURCE, crosscheck, code),
        )
    return {"code": code, "points": len(history), "fetched_at": fetched_at, "crosscheck": crosscheck}


def add_to_watchlist(code: int) -> dict:
    get_scheme(code)
    db.execute("INSERT OR IGNORE INTO mf_watchlist (code, added_at) VALUES (?, ?)", (code, db.now_iso()))
    return fetch_history(code)


def remove_from_watchlist(code: int) -> None:
    """Cached history is re-downloadable, so removal needs no approval."""
    with db.connect() as conn:
        conn.execute("DELETE FROM mf_watchlist WHERE code = ?", (code,))
        conn.execute("DELETE FROM mf_nav WHERE code = ?", (code,))


def set_expense_ratio(code: int, ratio_pct: float, source: str, as_of: str) -> None:
    """Expense ratios are not in AMFI's NAV file, so they are entered by hand with their source."""
    db.execute(
        "UPDATE mf_watchlist SET expense_ratio = ?, expense_ratio_source = ?, expense_ratio_date = ? WHERE code = ?",
        (ratio_pct, source, as_of, code),
    )


def watchlist() -> list[dict]:
    return db.rows(
        "SELECT w.*, s.name, s.amc, s.category, s.nav, s.nav_date FROM mf_watchlist w "
        "JOIN mf_schemes s ON s.code = w.code ORDER BY s.name"
    )


def nav_series(code: int) -> pd.Series:
    points = db.rows("SELECT date, nav FROM mf_nav WHERE code = ? ORDER BY date", (code,))
    if not points:
        raise DataError(f"No NAV history stored for scheme {code}. Add it to the watchlist first.")
    return pd.Series([p["nav"] for p in points], index=pd.to_datetime([p["date"] for p in points]), dtype=float)
