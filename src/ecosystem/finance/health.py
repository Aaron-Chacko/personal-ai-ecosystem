"""Financial health analysis. Pure arithmetic: no model calls, no I/O.

Planning uses the LOW end of the income range, so a plan still works in a
lean month. Every rule of thumb applied is listed in the result's
`assumptions`, and everything the analysis could not know is in `data_gaps`.
"""

from __future__ import annotations

from datetime import date

from .store import FinancialProfile

HIGH_INTEREST_RATE = 15.0  # % a year; above this, prepaying debt beats most investments
NEAR_TERM_MONTHS = 36


def emergency_months(profile: FinancialProfile, emi_total: float) -> tuple[int, list[str]]:
    """Months of essential outflow to hold in reserve: 3 to 6, by circumstances."""
    months, reasons = 3, ["3 months is the starting benchmark"]
    spread = (profile.income_max - profile.income_min) / profile.income_max if profile.income_max else 0
    if profile.income_stability in ("variable", "unknown") or spread > 0.25:
        months += 1
        reasons.append("+1 because income varies or its stability is not recorded")
    if (profile.dependants or 0) > 0:
        months += 1
        reasons.append("+1 because others depend on this income")
    if emi_total > 0:
        months += 1
        reasons.append("+1 because loan EMIs must be paid even without income")
    return min(months, 6), reasons


def analyse(
    profile: FinancialProfile,
    expenses: list[dict],
    liabilities: list[dict],
    goals: list[dict],
    today: date | None = None,
) -> dict:
    today = today or date.today()
    assumptions: list[str] = []
    gaps: list[str] = []
    flags: list[str] = []

    essential = sum(e["monthly_amount"] for e in expenses if e["essential"])
    discretionary = sum(e["monthly_amount"] for e in expenses if not e["essential"])
    emi_total = sum(l["emi"] for l in liabilities)
    essential_outflow = essential + emi_total
    total_outflow = essential_outflow + discretionary

    lo, hi = profile.income_min, profile.income_max
    surplus_low, surplus_high = lo - total_outflow, hi - total_outflow
    assumptions.append(
        f"Planning uses the low end of your income range (Rs {lo:,.0f}) so the plan survives a lean month."
    )

    months, month_reasons = emergency_months(profile, emi_total)
    if profile.dependants is None:
        gaps.append("Number of dependants is not recorded; it affects the emergency fund target.")
    if profile.income_stability == "unknown":
        gaps.append("Income stability is not recorded; treated as variable for now.")

    savings = profile.emergency_savings
    if savings is None:
        gaps.append("Current liquid savings are not recorded; treated as Rs 0.")
        savings = 0.0

    if not expenses:
        stage = "no_data"
        gaps.append("No expenses entered, so savings rate, emergency target and investment budget cannot be calculated.")
    elif surplus_low <= 0:
        stage = "deficit"
        flags.append(
            f"In a low-income month, outflows exceed income by Rs {-surplus_low:,.0f}. "
            "Closing this gap comes before saving or investing."
        )
    else:
        coverage = savings / essential_outflow if essential_outflow else 0
        stage = "starter" if coverage < 1 else "building" if coverage < months else "funded"

    target = months * essential_outflow
    coverage_months = savings / essential_outflow if essential_outflow else None

    # Split the planning surplus between the emergency fund and investing.
    planning_surplus = max(surplus_low, 0.0) if stage not in ("no_data",) else 0.0
    if stage == "starter":
        to_emergency = planning_surplus
        assumptions.append("Until one month of essential outflow is saved, the whole surplus goes to the emergency fund.")
    elif stage == "building":
        to_emergency = planning_surplus * profile.emergency_split_pct / 100
        assumptions.append(
            f"While the emergency fund is being built, {profile.emergency_split_pct}% of surplus goes to it "
            "(editable in your profile)."
        )
    else:
        to_emergency = 0.0
    investable = planning_surplus - to_emergency
    if investable > profile.stated_monthly_surplus_max:
        assumptions.append(
            f"Calculated investable amount (Rs {investable:,.0f}) is above the Rs "
            f"{profile.stated_monthly_surplus_max:,.0f} you said you can invest; the lower figure is used."
        )
        investable = profile.stated_monthly_surplus_max

    gap = max(target - savings, 0.0)
    one_month_gap = max(essential_outflow - savings, 0.0)

    high_interest = [l for l in liabilities if (l["annual_rate"] or 0) >= HIGH_INTEREST_RATE]
    if high_interest:
        names = ", ".join(f"{l['name']} ({l['annual_rate']:g}%)" for l in high_interest)
        flags.append(
            f"High-interest debt: {names}. Prepaying it is a certain saving at that rate, "
            "which is more than investments can be relied on to earn."
        )
    if any(l["annual_rate"] is None for l in liabilities):
        gaps.append("Interest rate missing on one or more liabilities.")
    if lo and emi_total / lo > 0.4:
        flags.append(f"EMIs take {emi_total / lo:.0%} of low-month income; above 40% leaves little room for shocks.")

    near_goals = []
    for g in goals:
        target_date = date.fromisoformat(g["target_date"])
        months_away = (target_date.year - today.year) * 12 + target_date.month - today.month
        if months_away <= NEAR_TERM_MONTHS:
            near_goals.append({"name": g["name"], "target_amount": g["target_amount"], "months_away": months_away})
    if near_goals:
        flags.append(
            f"{len(near_goals)} goal(s) fall within {NEAR_TERM_MONTHS} months. "
            "Money for them should stay in low-risk, accessible instruments rather than equity."
        )

    def per_month(amount: float, contribution: float) -> int | None:
        if amount <= 0:
            return 0
        return None if contribution <= 0 else -int(-amount // contribution)  # ceiling

    def pct(surplus: float, income: float) -> float | None:
        return round(surplus / income * 100, 1) if income and expenses else None

    return {
        "as_of": today.isoformat(),
        "stage": stage,
        "income": {"low": lo, "high": hi, "planning": lo},
        "outflow": {
            "essential_expenses": round(essential),
            "emi": round(emi_total),
            "essential_total": round(essential_outflow),
            "discretionary": round(discretionary),
            "total": round(total_outflow),
        },
        "disposable_after_essentials": {"low": round(lo - essential_outflow), "high": round(hi - essential_outflow)},
        "surplus": {"low": round(surplus_low), "high": round(surplus_high)} if expenses else None,
        "savings_rate_pct": {"low": pct(surplus_low, lo), "high": pct(surplus_high, hi)},
        "emergency_fund": {
            "months_recommended": months,
            "months_reasoning": month_reasons,
            "target_minimum": round(3 * essential_outflow),
            "target_recommended": round(target),
            "target_maximum": round(6 * essential_outflow),
            "current": round(savings),
            "coverage_months": round(coverage_months, 1) if coverage_months is not None else None,
            "gap": round(gap),
            "months_to_one_month_buffer": per_month(one_month_gap, to_emergency),
            "months_to_target": per_month(gap, to_emergency),
        },
        "monthly_plan": {
            "to_emergency_fund": round(to_emergency),
            "available_to_invest": round(investable),
        },
        "near_term_goals": near_goals,
        "flags": flags,
        "assumptions": assumptions,
        "data_gaps": gaps,
    }
