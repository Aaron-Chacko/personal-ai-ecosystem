"""Decision reports and lessons: the two places the finance agent uses the model.

The model never produces numbers. Code assembles an evidence pack (profile,
health analysis, risk profile, instrument suitability, fund metrics, stock
valuation), and the model interprets that pack and explains it.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Literal

from pydantic import BaseModel

from ..core import db, llm
from . import health, instruments, mf_data, mf_metrics, risk, stocks, store, valuation

DISCLAIMER = (
    "Research and education for your own decisions, not regulated investment advice. This tool is not a "
    "SEBI-registered investment adviser. Past returns do not predict future returns and nothing here is guaranteed."
)


# ---- evidence ---------------------------------------------------------------

def current_health() -> dict:
    return health.analyse(store.get_profile(), store.list_expenses(), store.list_liabilities(), store.list_goals())


def fund_evidence(code: int, sip_amount: float | None = None) -> dict:
    scheme = mf_data.get_scheme(code)
    series = mf_data.nav_series(code)
    watch = db.one("SELECT * FROM mf_watchlist WHERE code = ?", (code,)) or {}
    out = {
        "code": code,
        "name": f"{scheme['name']} ({scheme['plan']}, {scheme['option']})",
        "fund_house": scheme["amc"],
        "category": scheme["category"],
        "official_nav": {"value": scheme["nav"], "date": scheme["nav_date"], "source": mf_data.AMFI_SOURCE,
                         "retrieved": scheme["fetched_at"]},
        "history": {"source": watch.get("history_source"), "retrieved": watch.get("history_fetched_at"),
                    "crosscheck": watch.get("crosscheck")},
        "expense_ratio": (
            {"pct": watch["expense_ratio"], "source": watch["expense_ratio_source"], "as_of": watch["expense_ratio_date"]}
            if watch.get("expense_ratio") is not None else "Not recorded. Look it up in the fund's factsheet."
        ),
        "metrics": mf_metrics.metrics(series),
        "not_available": [
            "Tracking error and benchmark comparison (needs the benchmark's total-return index).",
            "Portfolio holdings and fund manager details (see the fund's factsheet).",
        ],
    }
    if sip_amount:
        out["sip_history"] = [r for y in (3, 5) if (r := mf_metrics.sip_simulation(series, sip_amount, y))]
    return out


def stock_evidence(stock_id: int, dcf_assumptions: dict | None = None, peers: list[dict] | None = None) -> dict:
    stock = stocks.get_stock(stock_id)
    ratio_result = valuation.ratios(stock, stocks.financials(stock_id))
    out = {
        "company": {k: stock[k] for k in ("symbol", "name", "sector", "price", "price_date", "source", "updated_at")},
        "data_note": "Figures were entered by the user from the source named above; they are not independently verified.",
        "ratios": ratio_result,
    }
    if dcf_assumptions:
        try:
            out["dcf"] = valuation.dcf_report(stock, ratio_result, dcf_assumptions)
        except ValueError as e:
            out["dcf"] = {"not_computed": str(e)}
    if peers:
        out["comparables"] = valuation.comparables(ratio_result["valuation"], peers)
    return out


def evidence(payload: dict) -> dict:
    """Everything the model is allowed to rely on for one decision question."""
    h = current_health()
    r = risk.latest()
    catalogue = instruments.catalogue_with_suitability(h, r)
    sip_amount = payload.get("monthly_amount") or h["monthly_plan"]["available_to_invest"] or None
    pack = {
        "prepared_on": date.today().isoformat(),
        "profile": store.get_profile().model_dump(),
        "financial_health": h,
        "risk_profile": r or "Undetermined: the risk assessment has not been taken.",
        "instrument_types": [
            {"name": i["name"], "risk_1_to_5": i["risk"], "minimum_years": i["min_years"], "liquidity": i["liquidity"],
             "suitability_now": i["suitability"], "tax": i["tax_summary"], "tax_to_verify": i["tax_verify"]}
            for i in catalogue["items"]
        ],
        "tax_notes": {**catalogue["tax_meta"], **catalogue["tax_context"]},
    }
    codes = payload.get("fund_codes") or []
    if codes:
        pack["funds"] = [fund_evidence(c, sip_amount) for c in codes]
    if len(codes) >= 2:
        names = {c: f["name"] for c, f in zip(codes, pack["funds"])}
        pack["fund_comparison"] = mf_metrics.compare({names[c]: mf_data.nav_series(c) for c in codes})
    if payload.get("stock_id"):
        pack["stock"] = stock_evidence(payload["stock_id"], payload.get("dcf"), payload.get("peers"))
    return pack


# ---- decision reports -------------------------------------------------------

class OptionAssessment(BaseModel):
    name: str
    verdict: Literal["Buy", "Consider", "Hold", "Avoid", "Insufficient information"]
    suggested_allocation: str
    horizon: str
    risk: str
    liquidity: str
    valuation: str
    tax: str
    rationale: str
    exit_conditions: list[str]


class Concept(BaseModel):
    concept: str
    explanation: str
    why_it_matters_here: str
    what_to_check_next: str


class DecisionReport(BaseModel):
    headline: str
    priority_now: str
    options: list[OptionAssessment]
    alternatives: list[str]
    facts: list[str]
    assumptions: list[str]
    estimates: list[str]
    missing_information: list[str]
    education: list[Concept]


DECISION_SYSTEM = """\
You are the research analyst inside a personal finance tool used by one person in India. They are building \
financial literacy and make every decision themselves; your report is research they will weigh, not an \
instruction to transact. The tool is not a SEBI-registered investment adviser and must never read like one.

The user message contains their question and an evidence pack. The pack was built by deterministic code from \
data they entered and from named sources, and each item carries its source and date.

Numbers: the evidence pack is your only source of figures. Do not state any return, NAV, ratio, interest rate, \
price or tax threshold that is not in it, because a figure recalled from memory may be stale or wrong and the \
user cannot tell the difference. If an answer needs a figure the pack lacks, name it under missing_information \
and say where to find it. You may use general knowledge to explain how instruments and concepts work.

Three questions that must stay separate: is this worth investing in at all, is it suitable for this person \
now, and is it attractive at its current price. A good fund can be unsuitable today; a suitable one can be \
expensive.

The financial_health stage and each instrument's suitability_now come from fixed rules the user has agreed to. \
Treat them as constraints. If the pack says the emergency fund comes first, say so plainly in priority_now and \
do not suggest allocations that contradict it; "build savings first and revisit in N months" is a complete and \
respectable answer. If the risk profile is undetermined, do not guess one.

For each option the user asked about, fill every field. Use "Insufficient information" when the evidence does \
not support a view, rather than stretching to give one. suggested_allocation is a range in rupees per month or \
a share of the investable amount, or "None for now". exit_conditions are concrete observations that would \
invalidate the reasoning. Historical returns in the pack describe the past only; never present them as \
expected returns, and never promise an outcome.

Sort what you relied on into facts (from the pack, with its source), assumptions (things taken as given) and \
estimates (your judgements). In education, teach the two to four concepts this person most needs in order to \
check your reasoning themselves, using their own numbers; assume no more experience than their profile records. \
Mention consulting a SEBI-registered adviser or a tax professional once, where it genuinely applies.

Write in plain, direct English. Amounts in rupees."""


def run_decision(payload: dict) -> dict:
    pack = evidence(payload)
    user = (
        f"Question: {payload['question']}\n\nEvidence pack (JSON):\n{json.dumps(pack, indent=1, default=str)}"
    )
    result = llm.run("decision_report", DECISION_SYSTEM, user, schema=DecisionReport)
    return {"report": result.data, "evidence": pack, "model": result.model, "cost_usd": result.cost_usd,
            "backend": result.backend, "disclaimer": DISCLAIMER}


# ---- lessons ----------------------------------------------------------------

class Lesson(BaseModel):
    answer_markdown: str
    concepts_covered: list[str]
    check_your_understanding: str
    suggested_next_topics: list[str]


LESSON_SYSTEM = """\
You are a patient personal finance teacher for one learner in India who has some experience with mutual fund \
SIPs and wants to become independent in financial decisions. Answer their question in plain English, building \
on the concepts they have already covered (listed in the message) rather than re-teaching them.

Explain what the idea is, why it matters, and how it shows up in their own situation, using the summary of \
their finances in the message. Use a small worked example with round rupee figures where it helps. Do not \
quote current market data, rates, returns or tax thresholds from memory, since they may be out of date; \
describe how the thing works and tell them where to look up today's figure. Do not recommend specific products.

answer_markdown is the lesson itself, in markdown. concepts_covered names each concept taught, in two to four \
words. check_your_understanding is one question they should now be able to answer. suggested_next_topics are \
two or three natural follow-ups."""


def learning_log() -> list[dict]:
    found = db.rows("SELECT id, ts, question, concepts_json, task_id FROM learning_log ORDER BY id DESC")
    for entry in found:
        entry["concepts"] = json.loads(entry.pop("concepts_json"))
    return found


def run_lesson(payload: dict) -> dict:
    h = current_health()
    covered = sorted({c for entry in learning_log() for c in entry["concepts"]})
    context = {
        "stage": h["stage"],
        "income_range": h["income"],
        "monthly_outflow": h["outflow"],
        "emergency_fund": {k: h["emergency_fund"][k] for k in ("target_recommended", "current", "gap")},
        "monthly_plan": h["monthly_plan"],
        "risk_profile": (risk.latest() or {}).get("overall", "undetermined"),
    }
    user = (
        f"Question: {payload['question']}\n\n"
        f"Concepts already covered: {', '.join(covered) or 'none yet'}\n\n"
        f"Their finances (computed by the tool): {json.dumps(context)}"
    )
    result = llm.run("education", LESSON_SYSTEM, user, schema=Lesson)
    db.execute(
        "INSERT INTO learning_log (ts, question, concepts_json, task_id) VALUES (?, ?, ?, ?)",
        (db.now_iso(), payload["question"], json.dumps(result.data["concepts_covered"]), payload.get("task_id")),
    )
    return {"lesson": result.data, "model": result.model, "cost_usd": result.cost_usd, "backend": result.backend}


def monthly_snapshot() -> dict:
    """Record this month's position so savings and emergency-fund progress can be tracked over time."""
    h = current_health()
    month = h["as_of"][:7]
    data = {
        "stage": h["stage"],
        "income_low": h["income"]["low"],
        "total_outflow": h["outflow"]["total"],
        "surplus_low": (h["surplus"] or {}).get("low"),
        "savings_rate_low_pct": h["savings_rate_pct"]["low"],
        "emergency_current": h["emergency_fund"]["current"],
        "emergency_target": h["emergency_fund"]["target_recommended"],
    }
    store.save_snapshot(month, data)
    return {"month": month, **data}
