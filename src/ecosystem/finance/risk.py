"""Risk profiling questionnaire and scoring.

Two things are measured separately:
  capacity  - can your finances absorb a loss without affecting your life?
  tolerance - can you live with volatility without acting against yourself?

The usable risk level is the LOWER of the two. The bands are planning
heuristics, not a validated psychometric instrument, and nothing is inferred
from age or from having bought equity before.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

from ..core import db

REVIEW_AFTER_DAYS = 180

# Each option scores 0 (least able or willing to take risk) to 3 (most).
QUESTIONS: list[dict] = [
    {"id": "c_income", "dimension": "capacity", "text": "How stable is your income over the next two years?",
     "options": ["Uncertain; it could stop", "Variable or freelance", "Mostly stable", "Very stable"]},
    {"id": "c_dependants", "dimension": "capacity", "text": "How many people rely on your income?",
     "options": ["Three or more", "Two", "One", "None"]},
    {"id": "c_buffer", "dimension": "capacity", "text": "How many months of essential expenses could your savings cover today?",
     "options": ["Less than 1", "1 to 3", "3 to 6", "More than 6"]},
    {"id": "c_debt", "dimension": "capacity", "text": "What share of your income goes to loan repayments?",
     "options": ["More than 40%", "20% to 40%", "Under 20%", "None"]},
    {"id": "c_horizon", "dimension": "capacity", "text": "When will you need most of the money you plan to invest?",
     "options": ["Within 1 year", "1 to 3 years", "3 to 7 years", "After 7 years"]},
    {"id": "c_liquidity", "dimension": "capacity", "text": "How likely is a large unplanned withdrawal in the next two years?",
     "options": ["Very likely", "Possible", "Unlikely", "Very unlikely"]},
    {"id": "c_loss", "dimension": "capacity", "text": "If your investments lost 30% of their value, what would happen?",
     "options": ["I could not pay for essentials", "An important goal would be delayed",
                 "Uncomfortable, but no real effect on my life", "No effect at all"]},
    {"id": "t_fall", "dimension": "tolerance", "text": "Your investments fall 20% in three months. What do you do?",
     "options": ["Sell everything", "Sell some", "Hold and wait", "Invest more"]},
    {"id": "t_range", "dimension": "tolerance", "text": "Which one-year range of outcomes would you choose?",
     "options": ["A steady +6%", "Between -5% and +12%", "Between -15% and +25%", "Between -30% and +40%"]},
    {"id": "t_past", "dimension": "tolerance", "text": "What happened the last time your investments fell sharply?",
     "options": ["I sold at a loss", "I have not invested through a fall yet", "I held, but anxiously", "I held calmly or added"]},
    {"id": "t_regret", "dimension": "tolerance", "text": "\"I would rather miss out on gains than risk losses.\"",
     "options": ["Strongly agree", "Agree", "Disagree", "Strongly disagree"]},
    {"id": "t_sleep", "dimension": "tolerance", "text": "How would a year of seeing your portfolio in the red affect you?",
     "options": ["I would lose sleep", "I would check constantly and worry", "Mild discomfort", "It would not bother me"]},
    {"id": "t_knowledge", "dimension": "tolerance", "text": "How well do you understand what drives equity and debt fund returns?",
     "options": ["Not at all", "The basics", "Reasonably well", "Well enough to explain to someone else"]},
]
_BY_ID = {q["id"]: q for q in QUESTIONS}
_ORDER = ["low", "moderate", "high"]


def band(score: float) -> str:
    return "low" if score < 40 else "moderate" if score < 70 else "high"


def score(answers: dict[str, int], health: dict | None = None, today: date | None = None) -> dict:
    """answers maps question id to the chosen option index (0-3). All questions are required."""
    missing = [q["id"] for q in QUESTIONS if q["id"] not in answers]
    if missing:
        raise ValueError(f"Unanswered questions: {', '.join(missing)}")
    for qid, choice in answers.items():
        if qid not in _BY_ID or choice not in (0, 1, 2, 3):
            raise ValueError(f"Invalid answer for '{qid}': {choice}")
    today = today or date.today()

    def dimension_score(name: str) -> float:
        picks = [answers[q["id"]] for q in QUESTIONS if q["dimension"] == name]
        return round(sum(picks) / (3 * len(picks)) * 100, 1)

    capacity, tolerance = dimension_score("capacity"), dimension_score("tolerance")
    capacity_band, tolerance_band = band(capacity), band(tolerance)
    notes: list[str] = []

    # Facts override self-assessment: without a buffer, losses cannot be absorbed.
    if health and health["stage"] in ("no_data", "deficit", "starter") and capacity_band != "low":
        capacity_band = "low"
        notes.append(
            "Capacity is capped at low because your recorded finances show less than one month of "
            "essential expenses saved (or not enough data to tell)."
        )

    overall = min(capacity_band, tolerance_band, key=_ORDER.index)
    if capacity_band != tolerance_band:
        if _ORDER.index(tolerance_band) > _ORDER.index(capacity_band):
            notes.append("You are more willing to take risk than your finances can currently support; capacity sets the limit.")
        else:
            notes.append("Your finances could carry more risk than you are comfortable with; comfort sets the limit.")
    if answers["t_past"] == 1:
        notes.append("You have not yet invested through a sharp fall, so your stated tolerance is untested.")

    return {
        "taken_on": today.isoformat(),
        "review_due": (today + timedelta(days=REVIEW_AFTER_DAYS)).isoformat(),
        "capacity": {"score": capacity, "band": capacity_band},
        "tolerance": {"score": tolerance, "band": tolerance_band},
        "overall": overall,
        "notes": notes,
    }


def save_assessment(answers: dict[str, int], result: dict) -> int:
    return db.execute(
        "INSERT INTO fin_risk_assessments (taken_at, answers_json, result_json) VALUES (?, ?, ?)",
        (db.now_iso(), json.dumps(answers), json.dumps(result)),
    )


def latest(today: date | None = None) -> dict | None:
    """Most recent assessment, with `review_overdue` set when it is older than the review period."""
    r = db.one("SELECT result_json FROM fin_risk_assessments ORDER BY id DESC LIMIT 1")
    if r is None:
        return None
    result = json.loads(r["result_json"])
    result["review_overdue"] = (today or date.today()).isoformat() > result["review_due"]
    return result
