"""Finance agent endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..core import db, llm, tasks
from ..finance import advisor, instruments, mf_data, mf_metrics, risk, stocks, store, valuation

router = APIRouter()


# ---- profile and budget -----------------------------------------------------

@router.get("/profile")
def get_profile() -> store.FinancialProfile:
    return store.get_profile()


@router.put("/profile")
def put_profile(profile: store.FinancialProfile) -> store.FinancialProfile:
    return store.save_profile(profile)


@router.get("/budget")
def get_budget() -> dict:
    return {"expenses": store.list_expenses(), "liabilities": store.list_liabilities(), "goals": store.list_goals()}


@router.post("/expenses")
def add_expense(item: store.Expense) -> dict:
    return {"id": store.add_expense(item)}


@router.post("/liabilities")
def add_liability(item: store.Liability) -> dict:
    return {"id": store.add_liability(item)}


@router.post("/goals")
def add_goal(item: store.Goal) -> dict:
    return {"id": store.add_goal(item)}


@router.delete("/budget/{kind}/{item_id}")
def delete_item(kind: Literal["expense", "liability", "goal"], item_id: int) -> dict:
    store.delete_item(kind, item_id)
    return {"deleted": True}


@router.post("/reset-request")
def reset_request() -> dict:
    """Deleting the whole profile is irreversible, so it only queues an approval."""
    return {"approval_id": store.request_reset()}


# ---- health, risk, instruments ----------------------------------------------

@router.get("/health")
def get_health() -> dict:
    return advisor.current_health()


@router.get("/snapshots")
def list_snapshots() -> list[dict]:
    return store.list_snapshots()


@router.post("/snapshots")
def save_snapshot() -> dict:
    return advisor.monthly_snapshot()


@router.get("/risk/questions")
def risk_questions() -> list[dict]:
    return risk.QUESTIONS


@router.get("/risk")
def risk_latest() -> dict:
    return {"assessment": risk.latest()}


class RiskAnswers(BaseModel):
    answers: dict[str, int]


@router.post("/risk")
def risk_submit(body: RiskAnswers) -> dict:
    result = risk.score(body.answers, advisor.current_health())
    risk.save_assessment(body.answers, result)
    return result


@router.get("/instruments")
def get_instruments() -> dict:
    return instruments.catalogue_with_suitability(advisor.current_health(), risk.latest())


# ---- mutual funds -----------------------------------------------------------

@router.get("/mf/status")
def mf_status() -> dict:
    return {"schemes": db.get_setting("mf_schemes_refresh"), "watchlist": len(mf_data.watchlist())}


@router.post("/mf/refresh")
def mf_refresh() -> dict:
    return mf_data.refresh_schemes()


@router.get("/mf/search")
def mf_search(q: str, all_plans: bool = False) -> list[dict]:
    return mf_data.search(q, direct_growth_only=not all_plans)


@router.get("/mf/watchlist")
def mf_watchlist() -> list[dict]:
    return mf_data.watchlist()


@router.post("/mf/watchlist/{code}")
def mf_watch(code: int) -> dict:
    return mf_data.add_to_watchlist(code)


@router.delete("/mf/watchlist/{code}")
def mf_unwatch(code: int) -> dict:
    mf_data.remove_from_watchlist(code)
    return {"deleted": True}


class ExpenseRatio(BaseModel):
    ratio_pct: float = Field(ge=0, le=5)
    source: str = Field(min_length=1)
    as_of: str = Field(min_length=1)


@router.put("/mf/watchlist/{code}/expense-ratio")
def mf_expense_ratio(code: int, body: ExpenseRatio) -> dict:
    mf_data.set_expense_ratio(code, body.ratio_pct, body.source, body.as_of)
    return {"saved": True}


@router.get("/mf/{code}/metrics")
def mf_fund_metrics(code: int, sip_amount: float | None = None) -> dict:
    return advisor.fund_evidence(code, sip_amount)


@router.get("/mf/{code}/nav")
def mf_nav(code: int) -> list[dict]:
    return db.rows("SELECT date, nav FROM mf_nav WHERE code = ? ORDER BY date", (code,))


class Codes(BaseModel):
    codes: list[int] = Field(min_length=2, max_length=5)


@router.post("/mf/compare")
def mf_compare(body: Codes) -> dict:
    names = {}
    for code in body.codes:
        scheme = mf_data.get_scheme(code)
        names[code] = f"{scheme['name']} ({scheme['plan']})"
    return mf_metrics.compare({names[c]: mf_data.nav_series(c) for c in body.codes})


# ---- stocks -----------------------------------------------------------------

@router.get("/stocks")
def list_stocks() -> list[dict]:
    return stocks.list_stocks()


@router.post("/stocks")
def save_stock(stock: stocks.Stock) -> dict:
    return {"id": stocks.save_stock(stock)}


@router.get("/stocks/template", response_class=PlainTextResponse)
def stock_template() -> str:
    return stocks.CSV_TEMPLATE


@router.get("/stocks/{stock_id}")
def get_stock(stock_id: int) -> dict:
    return {"stock": stocks.get_stock(stock_id), "financials": stocks.financials(stock_id)}


@router.delete("/stocks/{stock_id}")
def delete_stock(stock_id: int) -> dict:
    stocks.delete_stock(stock_id)
    return {"deleted": True}


class Financials(BaseModel):
    csv: str | None = None
    years: list[dict] | None = None


@router.put("/stocks/{stock_id}/financials")
def put_financials(stock_id: int, body: Financials) -> dict:
    years = stocks.parse_csv(body.csv) if body.csv else body.years
    if not years:
        raise ValueError("Provide either csv text or a list of years.")
    return {"saved_years": stocks.save_financials(stock_id, years)}


class DcfAssumptions(BaseModel):
    growth_pct: float = Field(ge=-50, le=100)
    years: int = Field(ge=1, le=20)
    terminal_growth_pct: float = Field(ge=0, le=10)
    discount_rate_pct: float = Field(gt=0, le=50)
    base_fcf_cr: float | None = None


class Peer(BaseModel):
    name: str
    pe: float | None = None
    pb: float | None = None
    ev_ebitda: float | None = None


class ValuationRequest(BaseModel):
    dcf: DcfAssumptions | None = None
    peers: list[Peer] = []


@router.post("/stocks/{stock_id}/valuation")
def stock_valuation(stock_id: int, body: ValuationRequest) -> dict:
    return advisor.stock_evidence(
        stock_id,
        body.dcf.model_dump() if body.dcf else None,
        [p.model_dump() for p in body.peers],
    )


# ---- decisions and lessons (model-backed, run as background tasks) -----------

class DecisionRequest(BaseModel):
    question: str = Field(min_length=5)
    fund_codes: list[int] = Field(default=[], max_length=5)
    stock_id: int | None = None
    monthly_amount: float | None = Field(None, gt=0)
    dcf: DcfAssumptions | None = None
    peers: list[Peer] = []


def _require_model(task: str) -> None:
    """Fail the request now, with a clear reason, rather than queueing a task that cannot run."""
    problem = llm.unavailable_reason()
    if problem:
        raise llm.LLMUnavailable(problem)
    llm.check_budget(task)


@router.post("/decisions/preview")
def decision_preview(body: DecisionRequest) -> dict:
    """The evidence the model would see. Costs nothing and works without an API key."""
    return advisor.evidence(body.model_dump())


@router.post("/decisions")
def decision_create(body: DecisionRequest) -> dict:
    _require_model("decision_report")
    payload = body.model_dump()
    advisor.evidence(payload)  # surface data problems before spending anything
    task_id = tasks.submit("finance", "decision_report", body.question[:120], payload, advisor.run_decision)
    return {"task_id": task_id}


class LessonRequest(BaseModel):
    question: str = Field(min_length=3)


@router.post("/learn")
def learn_create(body: LessonRequest) -> dict:
    _require_model("education")
    task_id = tasks.submit("finance", "lesson", body.question[:120], body.model_dump(), advisor.run_lesson)
    return {"task_id": task_id}


@router.get("/learn/log")
def learn_log() -> list[dict]:
    return advisor.learning_log()
