from datetime import date

import pandas as pd
import pytest

from ecosystem.core import approvals
from ecosystem.finance import health, instruments, mf_data, mf_metrics, risk, stocks, store, valuation
from ecosystem.finance.store import FinancialProfile

TODAY = date(2026, 11, 14)
EXPENSES = [
    {"name": "Rent", "essential": True, "monthly_amount": 9000},
    {"name": "Food", "essential": True, "monthly_amount": 5000},
    {"name": "Transport", "essential": True, "monthly_amount": 1500},
    {"name": "Eating out", "essential": False, "monthly_amount": 2000},
]


def analyse(profile=None, expenses=EXPENSES, liabilities=(), goals=()):
    return health.analyse(profile or FinancialProfile(), list(expenses), list(liabilities), list(goals), TODAY)


# ---- health -----------------------------------------------------------------

def test_default_profile_starts_with_emergency_fund_only():
    h = analyse()
    assert h["stage"] == "starter"
    assert h["outflow"] == {"essential_expenses": 15500, "emi": 0, "essential_total": 15500,
                            "discretionary": 2000, "total": 17500}
    assert h["surplus"] == {"low": 32500, "high": 62500}
    assert h["savings_rate_pct"]["low"] == 65.0
    ef = h["emergency_fund"]
    assert ef["months_recommended"] == 4  # 3 + 1 for unrecorded income stability
    assert ef["target_recommended"] == 62000 and ef["gap"] == 62000
    assert ef["months_to_one_month_buffer"] == 1 and ef["months_to_target"] == 2
    assert h["monthly_plan"] == {"to_emergency_fund": 32500, "available_to_invest": 0}
    assert any("liquid savings" in g for g in h["data_gaps"])


def test_building_stage_splits_surplus():
    h = analyse(FinancialProfile(emergency_savings=20000))
    assert h["stage"] == "building"
    assert h["monthly_plan"] == {"to_emergency_fund": 22750, "available_to_invest": 9750}
    assert h["emergency_fund"]["months_to_target"] == 2  # 42000 gap / 22750


def test_funded_stage_caps_investing_at_stated_surplus():
    profile = FinancialProfile(income_min=60000, income_max=60000, income_stability="stable",
                               dependants=0, emergency_savings=100000)
    h = analyse(profile)
    assert h["stage"] == "funded" and h["emergency_fund"]["months_recommended"] == 3
    assert h["monthly_plan"] == {"to_emergency_fund": 0, "available_to_invest": 10000}
    assert h["data_gaps"] == []


def test_deficit_and_no_data():
    deficit = analyse(expenses=[{"name": "Rent", "essential": True, "monthly_amount": 60000}])
    assert deficit["stage"] == "deficit" and deficit["monthly_plan"]["available_to_invest"] == 0
    assert any("exceed income" in f for f in deficit["flags"])

    empty = analyse(expenses=[])
    assert empty["stage"] == "no_data" and empty["surplus"] is None
    assert empty["savings_rate_pct"] == {"low": None, "high": None}


def test_debt_and_near_term_goals_are_flagged():
    h = analyse(
        liabilities=[{"name": "Credit card", "outstanding": 30000, "emi": 3000, "annual_rate": 36.0}],
        goals=[{"name": "Laptop", "target_amount": 60000, "target_date": "2027-06-01"},
               {"name": "House", "target_amount": 2000000, "target_date": "2036-01-01"}],
    )
    assert h["outflow"]["essential_total"] == 18500
    assert h["emergency_fund"]["months_recommended"] == 5  # +1 income, +1 EMIs
    assert any("High-interest debt" in f for f in h["flags"])
    assert [g["name"] for g in h["near_term_goals"]] == ["Laptop"]
    assert h["near_term_goals"][0]["months_away"] == 7


# ---- risk -------------------------------------------------------------------

def answers(capacity: int, tolerance: int) -> dict:
    return {q["id"]: capacity if q["dimension"] == "capacity" else tolerance for q in risk.QUESTIONS}


def test_risk_takes_the_lower_dimension():
    assert risk.score(answers(3, 3), today=TODAY)["overall"] == "high"
    cautious = risk.score(answers(3, 0), today=TODAY)
    assert cautious["capacity"]["band"] == "high" and cautious["overall"] == "low"
    assert any("comfort sets the limit" in n for n in cautious["notes"])
    assert risk.score(answers(1, 3), today=TODAY)["overall"] == "low"       # 33.3
    assert risk.score(answers(2, 2), today=TODAY)["overall"] == "moderate"  # 66.7


def test_risk_capacity_is_capped_without_a_buffer():
    result = risk.score(answers(3, 3), health=analyse(), today=TODAY)
    assert result["capacity"] == {"score": 100.0, "band": "low"}
    assert result["overall"] == "low" and result["review_due"] == "2027-05-13"


def test_risk_requires_every_answer_and_tracks_review():
    with pytest.raises(ValueError, match="Unanswered"):
        risk.score({"c_income": 1})
    assert risk.latest() is None
    result = risk.score(answers(2, 2), today=TODAY)
    risk.save_assessment(answers(2, 2), result)
    assert risk.latest(today=TODAY)["review_overdue"] is False
    assert risk.latest(today=date(2027, 6, 1))["review_overdue"] is True


# ---- instruments ------------------------------------------------------------

def ratings(h, r):
    items = instruments.catalogue_with_suitability(h, r)["items"]
    return {i["key"]: i["suitability"]["rating"] for i in items}


def test_suitability_follows_stage_and_risk():
    starter = ratings(analyse(), None)
    assert starter["savings"] == "now" and starter["index_fund"] == "later" and starter["stocks"] == "later"

    funded = analyse(FinancialProfile(income_min=60000, income_max=60000, income_stability="stable",
                                      dependants=0, emergency_savings=100000))
    assert ratings(funded, None)["index_fund"] == "needs_info"
    assert ratings(funded, {"overall": "low"})["index_fund"] == "later"
    moderate = ratings(funded, {"overall": "moderate"})
    assert moderate["index_fund"] == "now" and moderate["mid_small"] == "later" and moderate["ppf"] == "now"
    assert ratings(funded, {"overall": "high"})["stocks"] == "limited"

    building = ratings(analyse(FinancialProfile(emergency_savings=20000)), {"overall": "moderate"})
    assert building["index_fund"] == "limited" and building["ppf"] == "later"


def test_catalogue_carries_dated_tax_notes():
    out = instruments.catalogue_with_suitability(analyse(), None)
    assert out["tax_meta"]["verified_on"] and all(i["tax_summary"] for i in out["items"])


# ---- mutual fund metrics ----------------------------------------------------

def steady(start="2016-01-01", end="2026-01-01", rate=0.10):
    idx = pd.date_range(start, end, freq="D")
    days = (idx - idx[0]).days
    return pd.Series(100 * (1 + rate) ** (days / 365.25), index=idx)


def test_metrics_on_a_steady_ten_percent_fund():
    m = mf_metrics.metrics(steady())
    assert m["trailing_cagr_pct"]["1y"] == pytest.approx(10, abs=0.05)
    assert m["trailing_cagr_pct"]["10y"] == pytest.approx(10, abs=0.05)
    assert m["rolling_returns"]["3y"]["median"] == pytest.approx(10, abs=0.05)
    assert m["rolling_returns"]["3y"]["share_negative_pct"] == 0
    assert m["volatility_pct"] < 0.01 and m["max_drawdown"]["depth_pct"] == 0
    assert list(m["calendar_years_pct"]) == [str(y) for y in range(2017, 2026)]
    assert all(v == pytest.approx(10, abs=0.1) for v in m["calendar_years_pct"].values())


def test_short_history_returns_none_and_a_note():
    m = mf_metrics.metrics(steady(start="2024-01-01"))
    assert m["trailing_cagr_pct"] == {"1y": pytest.approx(10, abs=0.05), "3y": None, "5y": None, "10y": None}
    assert m["rolling_returns"]["3y"] is None and "too short" in m["notes"][0]


def test_max_drawdown_and_recovery():
    s = pd.Series([100, 120, 90, 80, 110, 130], index=pd.date_range("2025-01-01", periods=6, freq="D"), dtype=float)
    dd = mf_metrics.max_drawdown(s)
    assert dd == {"depth_pct": -33.33, "peak_date": "2025-01-02", "trough_date": "2025-01-04",
                  "recovery_date": "2025-01-06", "days_to_recover": 4}
    assert mf_metrics.max_drawdown(s.iloc[:5])["recovery_date"] is None


def test_xirr_and_sip():
    t0 = pd.Timestamp("2025-01-01")
    assert mf_metrics.xirr([(t0, -1000), (t0 + pd.Timedelta(days=365), 1100)]) == pytest.approx(0.10, abs=1e-6)

    flat = mf_metrics.sip_simulation(steady(rate=0.0), 1000, 3)
    assert flat["instalments"] == 36 and flat["invested"] == flat["value"] == 36000
    assert abs(flat["xirr_pct"]) < 0.01
    growing = mf_metrics.sip_simulation(steady(), 1000, 3)
    assert growing["xirr_pct"] == pytest.approx(10, abs=0.1)
    assert mf_metrics.sip_simulation(steady(start="2025-01-01"), 1000, 3) is None


def test_compare_uses_only_the_common_period():
    out = mf_metrics.compare({"old": steady(), "new": steady(start="2022-01-01", rate=0.05)})
    assert out["common_start"] == "2022-01-01" and out["years"] == 4.0
    assert out["funds"]["old"]["cagr_pct"] == pytest.approx(10, abs=0.05)
    assert out["funds"]["new"]["cagr_pct"] == pytest.approx(5, abs=0.05)


NAVALL = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date

Open Ended Schemes(Other Scheme - Index Funds)

UTI Mutual Fund

120716;INF789F01XA0;-;UTI Nifty 50 Index Fund;Direct Plan;Growth Option;177.1620;13-Nov-2026
120717;INF789F01XB8;-;UTI Nifty 50 Index Fund;Regular Plan;Growth Option;N.A.;13-Nov-2026

Open Ended Schemes(Equity Scheme - Flexi Cap Fund)

Parag Parikh Mutual Fund

122639;INF879O01027;-;Parag Parikh Flexi Cap Fund;Direct Plan;Growth Option;95.5000;13-Nov-2026
"""


def test_parse_navall():
    schemes = mf_data.parse_navall(NAVALL)
    assert [s["code"] for s in schemes] == [120716, 120717, 122639]
    assert schemes[0] == {"code": 120716, "isin": "INF789F01XA0", "name": "UTI Nifty 50 Index Fund",
                          "plan": "Direct Plan", "option": "Growth Option", "nav": 177.162,
                          "nav_date": "2026-11-13", "category": "Other Scheme - Index Funds", "amc": "UTI Mutual Fund"}
    assert schemes[1]["nav"] is None
    assert schemes[2]["category"] == "Equity Scheme - Flexi Cap Fund" and schemes[2]["amc"] == "Parag Parikh Mutual Fund"


# ---- valuation --------------------------------------------------------------

STOCK = {"price": 100.0, "shares_cr": 10.0, "is_financial": 0, "price_date": "2026-11-13"}
YEARS = [
    {"fiscal_year": "FY2024", "revenue": 500, "ebitda": 100, "ebit": 80, "interest": 10, "pat": 50, "cfo": 60,
     "capex": 20, "total_debt": 100, "cash": 50, "equity": 400, "receivables": 50},
    {"fiscal_year": "FY2025", "revenue": 600, "ebitda": 132, "ebit": 110, "interest": 10, "pat": 75, "cfo": 70,
     "capex": 30, "total_debt": 100, "cash": 60, "equity": 460, "receivables": 60},
]


def test_ratios():
    r = valuation.ratios(STOCK, YEARS)
    assert r["valuation"] == {"market_cap_cr": 1000.0, "enterprise_value_cr": 1040.0, "pe": 13.33, "pb": 2.17,
                              "ev_ebitda": 7.88, "eps": 7.5, "book_value_per_share": 46.0}
    latest = r["per_year"][-1]
    assert latest["ebitda_margin_pct"] == 22.0 and latest["net_margin_pct"] == 12.5
    assert latest["roe_pct"] == 17.44 and latest["roce_pct"] == 19.64
    assert latest["debt_to_equity"] == 0.22 and latest["interest_coverage"] == 11.0
    assert latest["cfo_to_pat"] == 0.93 and latest["free_cash_flow_cr"] == 40
    assert r["growth"] == {"years": 1, "revenue_cagr_pct": 20.0, "pat_cagr_pct": 50.0}
    assert r["net_debt_cr"] == 40 and r["red_flags"] == []


def test_ratios_tolerate_missing_figures_and_losses():
    sparse = [{"fiscal_year": "FY2025", "revenue": 100, "pat": -5}]
    r = valuation.ratios({"price": 50, "shares_cr": 2}, sparse)
    assert r["valuation"]["pe"] is None and r["valuation"]["enterprise_value_cr"] is None
    assert any("made a loss" in f for f in r["red_flags"])


def test_red_flags():
    weak = [
        {**YEARS[0], "ebitda": 150},
        {**YEARS[0], "fiscal_year": "FY2025", "ebitda": 120},
        {**YEARS[1], "fiscal_year": "FY2026", "total_debt": 920, "ebit": 20, "cfo": 20, "capex": 90, "receivables": 120},
    ]
    flags = " ".join(valuation.ratios(STOCK, weak)["red_flags"])
    for expected in ("High leverage", "Thin interest cover", "Receivables have grown", "margin has fallen"):
        assert expected in flags
    bank = valuation.ratios({**STOCK, "is_financial": 1}, weak)["red_flags"]
    assert "High leverage" not in " ".join(bank) and bank[0].startswith("Bank")


def test_dcf_by_hand():
    # One year of Rs 100cr, then flat for ever, at 10%: 100/1.1 + (100/0.1)/1.1 = 1000
    assert valuation.dcf(100, 0, 1, 0, 10, net_debt_cr=0, shares_cr=10) == {
        "enterprise_value_cr": 1000.0, "equity_value_cr": 1000.0, "value_per_share": 100.0, "terminal_share_pct": 90.9}
    assert valuation.dcf(100, 0, 1, 0, 10, net_debt_cr=200, shares_cr=10)["value_per_share"] == 80.0
    with pytest.raises(ValueError, match="higher than terminal growth"):
        valuation.dcf(100, 5, 5, 6, 6, 0, 10)
    with pytest.raises(ValueError, match="positive starting free cash flow"):
        valuation.dcf(-10, 5, 5, 3, 10, 0, 10)


def test_dcf_report_and_implied_growth():
    r = valuation.ratios(STOCK, YEARS)
    report = valuation.dcf_report(STOCK, r, {"growth_pct": 8, "years": 5, "terminal_growth_pct": 4, "discount_rate_pct": 12})
    assert "Rs 40 crore" in report["assumptions"][0]  # average of FCF 40 and 40
    assert len(report["sensitivity"]) == 5 and report["sensitivity"][2]["growth_8"] == report["value_per_share"]
    # Pricing the stock at its own DCF value must imply the growth rate that was assumed.
    priced = {**STOCK, "price": report["value_per_share"]}
    assert valuation.dcf_report(priced, r, {"growth_pct": 8, "years": 5, "terminal_growth_pct": 4,
                                           "discount_rate_pct": 12})["implied_growth_pct"] == pytest.approx(8, abs=0.1)


def test_comparables():
    out = valuation.comparables({"pe": 30, "pb": 2, "ev_ebitda": None},
                                [{"pe": 10, "pb": 4}, {"pe": 20, "pb": 4}, {"pe": 30, "pb": None}])
    assert out["pe"] == {"company": 30, "peer_median": 20, "premium_pct": 50.0, "peers_used": 3}
    assert out["pb"]["premium_pct"] == -50.0 and out["ev_ebitda"] is None


# ---- storage ----------------------------------------------------------------

def test_profile_defaults_edit_and_reset_needs_approval():
    assert store.get_profile().income_max == 80000
    store.save_profile(FinancialProfile(income_min=25000, income_max=30000, dependants=1))
    store.add_expense(store.Expense(name="Rent", essential=True, monthly_amount=9000))
    assert store.get_profile().dependants == 1 and len(store.list_expenses()) == 1
    with pytest.raises(ValueError):
        store.save_profile(FinancialProfile(income_min=30000, income_max=20000))

    approval_id = store.request_reset()
    assert len(store.list_expenses()) == 1  # nothing deleted until approved
    approvals.decide(approval_id, approve=True)
    assert store.list_expenses() == [] and store.get_profile().income_min == 50000


def test_stock_csv_roundtrip():
    stock_id = stocks.save_stock(stocks.Stock(symbol="demo", name="Demo Ltd", price=100, shares_cr=10))
    rows = stocks.parse_csv("fiscal_year,revenue,pat\nFY2024,\"1,500\",50\nFY2025,600,\n")
    assert rows == [{"fiscal_year": "FY2024", "revenue": 1500.0, "pat": 50.0},
                    {"fiscal_year": "FY2025", "revenue": 600.0, "pat": None}]
    stocks.save_financials(stock_id, rows)
    saved = stocks.financials(stock_id)
    assert saved[0]["revenue"] == 1500 and saved[0]["ebitda"] is None and saved[1]["pat"] is None
    assert stocks.list_stocks()[0]["symbol"] == "DEMO" and stocks.list_stocks()[0]["years"] == 2
    with pytest.raises(ValueError, match="Unknown column"):
        stocks.parse_csv("fiscal_year,sales\nFY2024,5\n")
