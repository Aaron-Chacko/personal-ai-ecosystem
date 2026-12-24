"""Catalogue of Indian investment instrument types and a suitability check.

The catalogue is qualitative on purpose: it describes how each instrument
behaves, not what it will return. Current rates, expense ratios and minimums
vary by provider and date, so they are marked "verify" rather than hardcoded.

Suitability answers "is this appropriate for my situation right now?", which
is a different question from "is this a good instrument?" or "is it cheap today?".
"""

from __future__ import annotations

from ..core.config import load_toml

# risk: 1 capital stable .. 5 large and frequent swings in value
CATALOGUE: list[dict] = [
    {"key": "savings", "name": "Savings account / sweep-in FD", "group": "Cash", "risk": 1, "min_years": 0,
     "role": "emergency", "lock_in": False, "tax": "interest",
     "returns": "Low, fixed by the bank. Often below inflation.",
     "capital_risk": "Negligible within deposit-insurance limits.",
     "liquidity": "Immediate.",
     "fees": "None.",
     "minimum": "None beyond the account's minimum balance."},
    {"key": "fd", "name": "Bank fixed / recurring deposit", "group": "Fixed income", "risk": 1, "min_years": 0.5,
     "role": "emergency", "lock_in": False, "tax": "interest",
     "returns": "Fixed for the chosen term; known in advance.",
     "capital_risk": "Negligible within deposit-insurance limits.",
     "liquidity": "Breakable early, usually with an interest penalty.",
     "fees": "None; a penalty applies on early withdrawal.",
     "minimum": "Typically small; varies by bank (verify)."},
    {"key": "liquid_fund", "name": "Liquid / overnight debt fund", "group": "Mutual funds", "risk": 1, "min_years": 0,
     "role": "emergency", "lock_in": False, "tax": "debt_fund",
     "returns": "Close to short-term money-market rates; not guaranteed.",
     "capital_risk": "Very low, but not zero: rare credit events have caused small losses.",
     "liquidity": "Usually one working day; small exit load in the first week.",
     "fees": "Low expense ratio (verify per fund).",
     "minimum": "Varies by fund house (verify)."},
    {"key": "short_debt", "name": "Short-duration debt fund", "group": "Mutual funds", "risk": 2, "min_years": 1,
     "role": "growth", "lock_in": False, "tax": "debt_fund",
     "returns": "Somewhat above liquid funds over time; value moves with interest rates.",
     "capital_risk": "Low to moderate: interest-rate and credit risk.",
     "liquidity": "One to three working days.",
     "fees": "Expense ratio (verify per fund).",
     "minimum": "Varies by fund house (verify)."},
    {"key": "gsec", "name": "Government securities / Treasury Bills", "group": "Fixed income", "risk": 2, "min_years": 0.25,
     "role": "growth", "lock_in": False, "tax": "gsec",
     "returns": "T-Bills: known at purchase if held to maturity. Dated securities: coupon, with price moving against interest rates.",
     "capital_risk": "No default risk from the government; price risk if sold before maturity.",
     "liquidity": "Best held to maturity; selling early can be slow for small amounts.",
     "fees": "None on RBI Retail Direct.",
     "minimum": "Set by RBI auction rules (verify)."},
    {"key": "ppf", "name": "Public Provident Fund", "group": "Fixed income", "risk": 1, "min_years": 15,
     "role": "growth", "lock_in": True, "tax": "ppf",
     "returns": "Government-set rate, reviewed quarterly.",
     "capital_risk": "Government-backed.",
     "liquidity": "Locked for 15 years, with limited partial withdrawals later on.",
     "fees": "None.",
     "minimum": "Small yearly minimum (verify)."},
    {"key": "hybrid", "name": "Hybrid / multi-asset fund", "group": "Mutual funds", "risk": 3, "min_years": 3,
     "role": "growth", "lock_in": False, "tax": "equity",
     "returns": "Between debt and equity; depends on the fund's mix.",
     "capital_risk": "Moderate: falls with equity markets, but less.",
     "liquidity": "Two to three working days; exit load often applies in the first year.",
     "fees": "Expense ratio (verify per fund).",
     "minimum": "Varies by fund house (verify).",
     "note": "Tax treatment depends on the equity share of the specific fund."},
    {"key": "gold", "name": "Gold ETF / gold fund", "group": "Gold", "risk": 3, "min_years": 5,
     "role": "growth", "lock_in": False, "tax": "gold",
     "returns": "Follows the gold price in rupees; no income. Long flat periods have occurred.",
     "capital_risk": "Moderate to high: gold prices can fall for years.",
     "liquidity": "ETFs trade on the exchange; funds redeem in a few working days.",
     "fees": "Expense ratio; ETFs also need a demat account and incur brokerage.",
     "minimum": "One ETF unit, or the fund's SIP minimum (verify)."},
    {"key": "index_fund", "name": "Broad-market index fund (Nifty 50 and similar)", "group": "Equity funds", "risk": 4, "min_years": 5,
     "role": "growth", "lock_in": False, "tax": "equity",
     "returns": "The market's return minus a small cost. Can be negative over periods of several years.",
     "capital_risk": "High: falls of 30% or more have happened.",
     "liquidity": "Two to three working days.",
     "fees": "Lowest among equity funds (verify per fund; compare tracking difference).",
     "minimum": "Varies by fund house (verify)."},
    {"key": "flexi_cap", "name": "Flexi-cap / active diversified equity fund", "group": "Equity funds", "risk": 4, "min_years": 5,
     "role": "growth", "lock_in": False, "tax": "equity",
     "returns": "Aims to beat the index; many funds do not, after costs.",
     "capital_risk": "High, plus the risk of the manager underperforming.",
     "liquidity": "Two to three working days; exit load often applies in the first year.",
     "fees": "Higher expense ratio than index funds (verify per fund).",
     "minimum": "Varies by fund house (verify)."},
    {"key": "international", "name": "International equity fund", "group": "Equity funds", "risk": 4, "min_years": 5,
     "role": "growth", "lock_in": False, "tax": "international",
     "returns": "Foreign market returns plus or minus rupee currency movement.",
     "capital_risk": "High, with currency risk added.",
     "liquidity": "Three or more working days.",
     "fees": "Expense ratio, sometimes layered for fund-of-funds (verify).",
     "minimum": "Varies by fund house (verify).",
     "note": "Fund houses have at times stopped accepting new money because of overseas investment limits. Check the fund is open."},
    {"key": "mid_small", "name": "Mid-cap / small-cap equity fund", "group": "Equity funds", "risk": 5, "min_years": 7,
     "role": "growth", "lock_in": False, "tax": "equity",
     "returns": "Potentially higher than large caps over long periods, with deeper and longer falls.",
     "capital_risk": "Very high: falls of 50% or more have happened.",
     "liquidity": "Two to three working days; the fund's own holdings can be hard to sell in a crisis.",
     "fees": "Expense ratio (verify per fund).",
     "minimum": "Varies by fund house (verify)."},
    {"key": "sectoral", "name": "Sectoral / thematic fund", "group": "Equity funds", "risk": 5, "min_years": 7,
     "role": "growth", "lock_in": False, "tax": "equity",
     "returns": "Depends on one sector; long stretches of underperformance are common.",
     "capital_risk": "Very high: concentrated in one part of the economy.",
     "liquidity": "Two to three working days.",
     "fees": "Expense ratio (verify per fund).",
     "minimum": "Varies by fund house (verify)."},
    {"key": "stocks", "name": "Individual stocks (NSE / BSE)", "group": "Direct equity", "risk": 5, "min_years": 7,
     "role": "growth", "lock_in": False, "tax": "equity",
     "returns": "Depends entirely on the companies chosen and the price paid.",
     "capital_risk": "Very high: a single company can lose most of its value permanently.",
     "liquidity": "Large caps sell instantly; small caps can be illiquid.",
     "fees": "Brokerage, demat charges, transaction taxes.",
     "minimum": "The price of one share.",
     "note": "With small monthly amounts, a few stocks cannot be diversified; one mistake dominates the result."},
]

MAX_RISK_BY_BAND = {"low": 2, "moderate": 4, "high": 5}


def suitability(item: dict, health: dict, risk: dict | None) -> dict:
    """Rate one instrument type for the user's situation: now / limited / later / needs_info."""
    stage = health["stage"]
    near_goals = bool(health["near_term_goals"])

    if item["role"] == "emergency":
        return {"rating": "now", "reasons": ["Suitable place to hold an emergency fund: stable and accessible."]}
    if stage == "no_data":
        return {"rating": "needs_info", "reasons": ["Enter your expenses first; without them nothing can be judged."]}
    if stage == "deficit":
        return {"rating": "later", "reasons": ["Outflows exceed low-month income. Fix that before investing."]}
    if stage == "starter":
        return {"rating": "later", "reasons": ["Build at least one month of essential expenses in savings first."]}
    if item["lock_in"] and stage != "funded":
        return {"rating": "later", "reasons": ["Money here is locked away; wait until the emergency fund is complete."]}
    if risk is None:
        return {"rating": "needs_info", "reasons": ["Take the risk assessment first; your risk level is undetermined."]}

    reasons: list[str] = []
    allowed = MAX_RISK_BY_BAND[risk["overall"]]
    if item["risk"] > allowed:
        return {"rating": "later", "reasons": [
            f"Risk level {item['risk']}/5 is above what your current risk profile ({risk['overall']}) supports."
        ]}
    rating = "now"
    if stage == "building":
        rating = "limited"
        reasons.append("Emergency fund still being built: keep any allocation small.")
    if item["risk"] >= 5:
        rating = "limited"
        reasons.append("Concentrated or volatile: at most a small satellite portion, after a diversified core.")
    if near_goals and item["min_years"] >= 3:
        reasons.append(f"Needs about {item['min_years']:g}+ years. Do not use it for money needed for your near-term goals.")
    if not reasons:
        reasons.append("Fits your current financial stage and risk profile.")
    return {"rating": rating, "reasons": reasons}


def catalogue_with_suitability(health: dict, risk: dict | None) -> dict:
    tax = load_toml("tax_rules.toml")
    items = []
    for item in CATALOGUE:
        rule = tax["rules"][item["tax"]]
        items.append({
            **item,
            "tax_summary": rule["summary"],
            "tax_verify": rule["verify"],
            "suitability": suitability(item, health, risk),
        })
    return {"items": items, "tax_meta": tax["meta"], "tax_context": tax["context"]}
