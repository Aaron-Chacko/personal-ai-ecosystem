"""Financial Research Lab pages."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from ecosystem.dashboard import client as api
from ecosystem.dashboard.client import pct, rupees

STAGES = {
    "no_data": "Not enough data yet",
    "deficit": "Spending more than a low-income month brings in",
    "starter": "Building the first month of emergency savings",
    "building": "Building the full emergency fund",
    "funded": "Emergency fund complete",
}
RATINGS = {"now": "Suitable now", "limited": "Small allocation only", "later": "Not yet", "needs_info": "Needs information"}
# Fixed categorical order, validated for colour-blind separation on the light surface.
SERIES_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]
DISCLAIMER = (
    "Research and education for your own decisions, not regulated investment advice. This tool is not a "
    "SEBI-registered investment adviser. Past returns do not predict future returns."
)


def _ok(message: str) -> None:
    st.session_state["flash"] = message
    st.rerun()


def _flash() -> None:
    if message := st.session_state.pop("flash", None):
        st.success(message)


# ---- profile and budget -----------------------------------------------------

def profile_page() -> None:
    st.title("Profile and budget")
    _flash()
    profile = api.get("/finance/profile")
    stability = ["unknown", "stable", "mostly_stable", "variable"]

    with st.form("profile"):
        st.subheader("Profile")
        a, b, c = st.columns(3)
        income_min = a.number_input("Monthly take-home, low (₹)", 0, value=int(profile["income_min"]), step=1000)
        income_max = b.number_input("Monthly take-home, high (₹)", 0, value=int(profile["income_max"]), step=1000)
        income_stability = c.selectbox("Income stability", stability, index=stability.index(profile["income_stability"]))
        a, b, c = st.columns(3)
        savings_known = a.checkbox("I know my liquid savings", value=profile["emergency_savings"] is not None)
        savings = a.number_input("Liquid savings today (₹)", 0, value=int(profile["emergency_savings"] or 0), step=1000)
        deps_known = b.checkbox("Record dependants", value=profile["dependants"] is not None)
        dependants = b.number_input("People relying on your income", 0, value=int(profile["dependants"] or 0))
        surplus_max = c.number_input("Most you are willing to invest monthly (₹)", 0,
                                     value=int(profile["stated_monthly_surplus_max"]), step=500)
        split = c.slider("Share of surplus to emergency fund while building it (%)", 0, 100,
                         int(profile["emergency_split_pct"]), step=5)
        a, b = st.columns(2)
        location = a.text_input("Location", profile["location"])
        horizon = b.text_input("Investment horizon", profile["investment_horizon"])
        experience = st.text_input("Investment experience", profile["experience"])
        if st.form_submit_button("Save profile", type="primary"):
            api.put("/finance/profile", {
                **profile, "income_min": income_min, "income_max": income_max, "income_stability": income_stability,
                "emergency_savings": savings if savings_known else None,
                "dependants": dependants if deps_known else None,
                "stated_monthly_surplus_max": surplus_max, "emergency_split_pct": split,
                "location": location, "investment_horizon": horizon, "experience": experience,
            })
            _ok("Profile saved.")

    budget = api.get("/finance/budget")
    st.subheader("Monthly expenses")
    st.caption("Essential means you could not stop paying it if your income stopped: rent, food, utilities, insurance.")
    _item_table(budget["expenses"], "expense", {"name": "Expense", "essential": "Essential", "kind": "Type",
                                                "monthly_amount": "Monthly (₹)"})
    with st.form("expense", clear_on_submit=True):
        a, b, c, d = st.columns([3, 2, 2, 2])
        name = a.text_input("Expense")
        amount = b.number_input("Monthly amount (₹)", 0, step=500)
        kind = c.selectbox("Type", ["fixed", "variable"])
        essential = d.checkbox("Essential", value=True)
        if st.form_submit_button("Add expense") and name and amount:
            api.post("/finance/expenses", {"name": name, "monthly_amount": amount, "kind": kind, "essential": essential})
            _ok(f"Added {name}.")

    st.subheader("Loans and other liabilities")
    _item_table(budget["liabilities"], "liability", {"name": "Liability", "outstanding": "Outstanding (₹)",
                                                     "emi": "Monthly EMI (₹)", "annual_rate": "Interest (% a year)"})
    with st.form("liability", clear_on_submit=True):
        a, b, c, d = st.columns([3, 2, 2, 2])
        name = a.text_input("Liability")
        outstanding = b.number_input("Outstanding (₹)", 0, step=1000)
        emi = c.number_input("Monthly EMI (₹)", 0, step=500)
        rate = d.number_input("Interest (% a year, 0 if unknown)", 0.0, 100.0, step=0.5)
        if st.form_submit_button("Add liability") and name:
            api.post("/finance/liabilities", {"name": name, "outstanding": outstanding, "emi": emi,
                                              "annual_rate": rate or None})
            _ok(f"Added {name}.")

    st.subheader("Goals")
    st.caption("Money needed within three years should not go into equity; goals tell the analysis what to keep safe.")
    _item_table(budget["goals"], "goal", {"name": "Goal", "target_amount": "Amount (₹)", "target_date": "Needed by"})
    with st.form("goal", clear_on_submit=True):
        a, b, c = st.columns([3, 2, 2])
        name = a.text_input("Goal")
        amount = b.number_input("Amount needed (₹)", 0, step=5000)
        when = c.date_input("Needed by", min_value=date.today())
        if st.form_submit_button("Add goal") and name and amount:
            api.post("/finance/goals", {"name": name, "target_amount": amount, "target_date": when.isoformat()})
            _ok(f"Added {name}.")

    with st.expander("Delete all financial data"):
        st.write("This cannot be undone, so it is only queued here. It happens when you approve it under Pending approvals.")
        if st.button("Request deletion"):
            api.post("/finance/reset-request")
            _ok("Deletion request queued under Pending approvals. Nothing has been deleted.")


def _item_table(items: list[dict], kind: str, columns: dict[str, str]) -> None:
    if not items:
        st.write("Nothing entered yet.")
        return
    st.dataframe(pd.DataFrame(items)[list(columns)].rename(columns=columns), hide_index=True)
    a, b = st.columns([4, 1])
    choice = a.selectbox("Remove", items, format_func=lambda i: i["name"], key=f"remove_{kind}",
                         label_visibility="collapsed")
    if b.button("Remove", key=f"remove_btn_{kind}"):
        api.delete(f"/finance/budget/{kind}/{choice['id']}")
        _ok(f"Removed {choice['name']}.")


# ---- financial health -------------------------------------------------------

def health_page() -> None:
    st.title("Financial health")
    _flash()
    h = api.get("/finance/health")
    st.subheader(STAGES[h["stage"]])
    if h["stage"] == "no_data":
        for gap in h["data_gaps"]:
            st.info(gap)
        st.write("Enter your monthly expenses under Profile and budget to see the analysis.")
        return

    ef, plan = h["emergency_fund"], h["monthly_plan"]
    a, b, c, d = st.columns(4)
    a.metric("Surplus, low-income month", rupees(h["surplus"]["low"]))
    b.metric("Surplus, high-income month", rupees(h["surplus"]["high"]))
    c.metric("Savings rate (low to high)", f"{pct(h['savings_rate_pct']['low'])} to {pct(h['savings_rate_pct']['high'])}")
    d.metric("Essential outflow a month", rupees(h["outflow"]["essential_total"]))

    st.subheader("Emergency fund")
    a, b, c, d = st.columns(4)
    a.metric("Saved", rupees(ef["current"]))
    b.metric(f"Target ({ef['months_recommended']} months)", rupees(ef["target_recommended"]))
    c.metric("Covers", "n/a" if ef["coverage_months"] is None else f"{ef['coverage_months']:g} months")
    d.metric("Months to reach target", "n/a" if ef["months_to_target"] is None else ef["months_to_target"])
    if ef["target_recommended"]:
        st.progress(min(ef["current"] / ef["target_recommended"], 1.0),
                    text=f"{rupees(ef['current'])} of {rupees(ef['target_recommended'])}")
    st.caption("Why this target: " + "; ".join(ef["months_reasoning"]) +
               f". Range: {rupees(ef['target_minimum'])} (3 months) to {rupees(ef['target_maximum'])} (6 months).")

    st.subheader("This month's plan")
    a, b = st.columns(2)
    a.metric("To emergency fund", rupees(plan["to_emergency_fund"]))
    b.metric("Available to invest", rupees(plan["available_to_invest"]))
    for flag in h["flags"]:
        st.warning(flag)
    for goal in h["near_term_goals"]:
        st.write(f"Near-term goal: {goal['name']}, {rupees(goal['target_amount'])} in {goal['months_away']} months.")
    with st.expander("Assumptions used", expanded=True):
        for line in h["assumptions"]:
            st.write("- " + line)
    if h["data_gaps"]:
        with st.expander("Missing information", expanded=True):
            for line in h["data_gaps"]:
                st.write("- " + line)
    with st.expander("Where the money goes"):
        st.dataframe(pd.DataFrame([
            {"Item": "Essential expenses", "Monthly": rupees(h["outflow"]["essential_expenses"])},
            {"Item": "Loan EMIs", "Monthly": rupees(h["outflow"]["emi"])},
            {"Item": "Discretionary", "Monthly": rupees(h["outflow"]["discretionary"])},
            {"Item": "Total", "Monthly": rupees(h["outflow"]["total"])},
        ]), hide_index=True)

    st.subheader("Progress over time")
    if st.button("Save this month's snapshot"):
        saved = api.post("/finance/snapshots")
        _ok(f"Snapshot saved for {saved['month']}.")
    snapshots = api.get("/finance/snapshots")
    if snapshots:
        table = pd.DataFrame(snapshots)[["month", "emergency_current", "emergency_target", "surplus_low", "savings_rate_low_pct"]]
        st.dataframe(table.rename(columns={
            "month": "Month", "emergency_current": "Emergency fund (₹)", "emergency_target": "Target (₹)",
            "surplus_low": "Surplus, low month (₹)", "savings_rate_low_pct": "Savings rate, low month (%)"}), hide_index=True)
    else:
        st.caption("Save a snapshot each month to track savings and emergency-fund progress.")


# ---- risk profile -----------------------------------------------------------

def risk_page() -> None:
    st.title("Risk profile")
    _flash()
    latest = api.get("/finance/risk")["assessment"]
    if latest is None:
        st.info("Your risk level is undetermined. Nothing is assumed from your age or past investments; take the assessment below.")
    else:
        a, b, c = st.columns(3)
        a.metric("Usable risk level", latest["overall"].capitalize())
        b.metric("Financial capacity", f"{latest['capacity']['band'].capitalize()} ({latest['capacity']['score']:g}/100)")
        c.metric("Psychological tolerance", f"{latest['tolerance']['band'].capitalize()} ({latest['tolerance']['score']:g}/100)")
        for note in latest["notes"]:
            st.write("- " + note)
        st.caption(f"Taken {latest['taken_on']}. Review due {latest['review_due']}, or sooner if your job, "
                   "dependants or debts change.")
        if latest["review_overdue"]:
            st.warning("This assessment is due for review.")
    st.caption("Capacity is whether your finances can absorb a loss. Tolerance is whether you can live with "
               "swings without selling at the wrong time. The lower of the two sets your usable risk level. "
               "The bands are planning heuristics, not a validated psychological test.")

    with st.form("risk"):
        st.subheader("Assessment")
        answers = {}
        for q in api.get("/finance/risk/questions"):
            choice = st.radio(q["text"], q["options"], index=None, key=f"risk_{q['id']}")
            if choice is not None:
                answers[q["id"]] = q["options"].index(choice)
        if st.form_submit_button("Score my answers", type="primary"):
            result = api.post("/finance/risk", {"answers": answers})
            _ok(f"Assessment saved. Usable risk level: {result['overall']}.")


# ---- instruments ------------------------------------------------------------

def instruments_page() -> None:
    st.title("Instruments")
    data = api.get("/finance/instruments")
    meta = data["tax_meta"]
    st.caption("Whether each type of instrument fits your situation today. This is separate from whether a "
               "particular fund or stock is good, or cheap.")
    st.dataframe(pd.DataFrame([{
        "Instrument": i["name"], "Group": i["group"], "Risk (1-5)": i["risk"], "Minimum years": i["min_years"],
        "For you now": RATINGS[i["suitability"]["rating"]], "Why": " ".join(i["suitability"]["reasons"]),
    } for i in data["items"]]), hide_index=True)
    st.subheader("Details")
    for i in data["items"]:
        with st.expander(f"{i['name']}: {RATINGS[i['suitability']['rating']]}"):
            for label, key in [("Returns", "returns"), ("Capital risk", "capital_risk"), ("Liquidity", "liquidity"),
                               ("Fees", "fees"), ("Minimum investment", "minimum"), ("Tax", "tax_summary"),
                               ("Verify before acting", "tax_verify"), ("Note", "note")]:
                if i.get(key):
                    st.write(f"**{label}:** {i[key]}")
    st.caption(f"Tax notes: {meta['tax_year']}, checked {meta['verified_on']}. {meta['basis']}. {meta['note']}")
    st.caption(data["tax_context"]["low_income_note"])
    st.caption(DISCLAIMER)


# ---- mutual funds -----------------------------------------------------------

def funds_page() -> None:
    st.title("Mutual funds")
    _flash()
    status = api.get("/finance/mf/status")
    a, b = st.columns([4, 1])
    if status["schemes"]:
        s = status["schemes"]
        a.caption(f"{s['count']:,} schemes from {s['source']}, retrieved {s['fetched_at']} UTC.")
    else:
        a.info("The scheme list has not been downloaded yet.")
    if b.button("Refresh from AMFI"):
        with st.spinner("Downloading the official scheme list..."):
            info = api.post("/finance/mf/refresh")
        _ok(f"Loaded {info['count']:,} schemes.")
    if not status["schemes"]:
        return

    st.subheader("Find a fund")
    a, b = st.columns([4, 1])
    query = a.text_input("Search by name or fund house", placeholder="nifty 50 index")
    all_plans = b.checkbox("All plans", help="By default only Direct plan, Growth option (the lowest-cost variant) and ETFs are shown.")
    if query:
        found = api.get("/finance/mf/search", q=query, all_plans=all_plans)
        if not found:
            st.write("No matching schemes.")
        else:
            st.dataframe(pd.DataFrame(found)[["code", "name", "plan", "option", "category", "nav", "nav_date"]], hide_index=True)
            a, b = st.columns([4, 1])
            pick = a.selectbox("Add to watchlist", found, format_func=lambda f: f"{f['name']} ({f['plan']}, {f['option']})",
                               label_visibility="collapsed")
            if b.button("Add to watchlist"):
                with st.spinner("Downloading NAV history..."):
                    added = api.post(f"/finance/mf/watchlist/{pick['code']}")
                _ok(f"Added with {added['points']:,} NAV points. {added['crosscheck']}")

    watch = api.get("/finance/mf/watchlist")
    st.subheader("Watchlist")
    if not watch:
        st.write("No funds yet. Search above and add one.")
        return
    st.dataframe(pd.DataFrame([{
        "Fund": w["name"], "Category": w["category"], "NAV": w["nav"], "NAV date": w["nav_date"],
        "Expense ratio (%)": w["expense_ratio"], "History check": w["crosscheck"],
    } for w in watch]), hide_index=True)

    label = lambda w: f"{w['name']} ({w['code']})"  # noqa: E731
    fund = st.selectbox("Fund", watch, format_func=label)
    plan = api.get("/finance/health")["monthly_plan"]
    sip = st.number_input("Monthly SIP to simulate (₹)", 100, value=max(int(plan["available_to_invest"]), 1000), step=500)
    ev = api.get(f"/finance/mf/{fund['code']}/metrics", sip_amount=sip)
    _fund_detail(fund, ev)

    if len(watch) >= 2:
        st.subheader("Compare")
        chosen = st.multiselect("Funds to compare (2 to 5)", watch, format_func=label, max_selections=5)
        if len(chosen) >= 2:
            _fund_comparison(watch, chosen)
    st.caption(DISCLAIMER)


def _fund_detail(fund: dict, ev: dict) -> None:
    m = ev["metrics"]
    st.caption(f"History {m['history_start']} to {m['history_end']} ({m['observations']:,} NAVs) from "
               f"{ev['history']['source']}. {ev['history']['crosscheck']}")
    for note in m["notes"]:
        st.warning(note)
    cols = st.columns(5)
    for col, (period, value) in zip(cols, m["trailing_cagr_pct"].items()):
        col.metric(f"{period} return a year", pct(value))
    dd = m["max_drawdown"]
    cols[4].metric("Volatility a year", pct(m["volatility_pct"]))
    recovery = f"recovered in {dd['days_to_recover']} days" if dd["recovery_date"] else "not yet recovered"
    st.write(f"**Worst fall:** {dd['depth_pct']}% from {dd['peak_date']} to {dd['trough_date']}, {recovery}.")

    nav = pd.DataFrame(api.get(f"/finance/mf/{fund['code']}/nav"))
    nav["date"] = pd.to_datetime(nav["date"])
    st.line_chart(nav, x="date", y="nav", x_label="", y_label="NAV (₹)", color=SERIES_COLORS[0])

    a, b = st.columns(2)
    rolling = [{"Holding period": k, "Worst": pct(v["worst"]), "Median": pct(v["median"]), "Best": pct(v["best"]),
                "Periods with a loss": pct(v["share_negative_pct"])} for k, v in m["rolling_returns"].items() if v]
    a.write("**Rolling returns** (annualised, every possible start date)")
    a.dataframe(pd.DataFrame(rolling), hide_index=True)
    b.write("**Calendar years**")
    b.dataframe(pd.DataFrame([{"Year": y, "Return": pct(v)} for y, v in m["calendar_years_pct"].items()]), hide_index=True)
    if ev.get("sip_history"):
        st.write("**What a monthly SIP would have become** (ignores exit loads and tax)")
        st.dataframe(pd.DataFrame([{
            "Years": s["years"], "Invested": rupees(s["invested"]), "Value today": rupees(s["value"]),
            "Gain": rupees(s["gain"]), "Annualised (XIRR)": pct(s["xirr_pct"])} for s in ev["sip_history"]]), hide_index=True)

    with st.expander("Expense ratio (enter from the fund's factsheet)"):
        with st.form(f"ter_{fund['code']}"):
            a, b, c = st.columns(3)
            ratio = a.number_input("Expense ratio (%)", 0.0, 5.0, value=float(fund["expense_ratio"] or 0.0), step=0.01)
            source = b.text_input("Source", fund["expense_ratio_source"] or "")
            as_of = c.text_input("As of", fund["expense_ratio_date"] or "")
            if st.form_submit_button("Save") and source and as_of:
                api.put(f"/finance/mf/watchlist/{fund['code']}/expense-ratio",
                        {"ratio_pct": ratio, "source": source, "as_of": as_of})
                _ok("Expense ratio saved.")
    with st.expander("Not available in this data"):
        for line in ev["not_available"]:
            st.write("- " + line)
    if st.button("Remove from watchlist"):
        api.delete(f"/finance/mf/watchlist/{fund['code']}")
        _ok(f"Removed {fund['name']}.")


def _fund_comparison(watch: list[dict], chosen: list[dict]) -> None:
    result = api.post("/finance/mf/compare", {"codes": [c["code"] for c in chosen]})
    st.caption(f"Common period {result['common_start']} to {result['common_end']} ({result['years']} years), "
               "so no fund gets credit for years the others did not exist.")
    st.dataframe(pd.DataFrame([{
        "Fund": name, "Return a year": pct(f["cagr_pct"]), "Volatility a year": pct(f["volatility_pct"]),
        "Worst fall": pct(f["max_drawdown_pct"])} for name, f in result["funds"].items()]), hide_index=True)

    # Growth of Rs 100 from the common start: one shared axis instead of raw NAVs on different scales.
    frames = {}
    for fund in chosen:
        nav = pd.DataFrame(api.get(f"/finance/mf/{fund['code']}/nav"))
        s = pd.Series(nav["nav"].values, index=pd.to_datetime(nav["date"])).loc[result["common_start"]:]
        frames[fund["name"]] = s / s.iloc[0] * 100
    # Colour follows the fund's place in the watchlist, so changing the selection does not repaint a fund.
    position = {w["code"]: i for i, w in enumerate(watch)}
    by_watchlist = len(watch) <= len(SERIES_COLORS)
    colors = [SERIES_COLORS[position[f["code"]] if by_watchlist else i] for i, f in enumerate(chosen)]
    st.line_chart(pd.DataFrame(frames), y_label="Value of ₹100 invested at the common start", color=colors)
    st.write("**Correlation of daily returns** (1.0 means they move together, so holding both adds little diversification)")
    st.dataframe(pd.DataFrame(result["correlation"]))


# ---- stocks -----------------------------------------------------------------

def stocks_page() -> None:
    st.title("Stocks")
    _flash()
    st.caption("Figures are entered by you from annual reports or exchange filings, in ₹ crore. "
               "Nothing here is fetched or guessed.")
    found = api.get("/finance/stocks")

    with st.expander("Add or update a company", expanded=not found):
        with st.form("stock"):
            a, b, c = st.columns(3)
            symbol = a.text_input("Symbol (NSE / BSE)")
            name = b.text_input("Company name")
            sector = c.text_input("Sector")
            a, b, c = st.columns(3)
            price = a.number_input("Share price (₹)", 0.0, step=1.0)
            price_date = b.date_input("Price date", max_value=date.today())
            shares = c.number_input("Shares outstanding (crore)", 0.0, step=1.0)
            source = st.text_input("Source of figures", placeholder="FY2026 annual report; NSE closing price")
            financial = st.checkbox("Bank or other financial company")
            if st.form_submit_button("Save company", type="primary") and symbol and name:
                api.post("/finance/stocks", {
                    "symbol": symbol, "name": name, "sector": sector, "is_financial": financial,
                    "price": price or None, "price_date": price_date.isoformat(), "shares_cr": shares or None,
                    "source": source})
                _ok(f"Saved {symbol.upper()}.")
    if not found:
        return

    stock = st.selectbox("Company", found, format_func=lambda s: f"{s['symbol']}: {s['name']} ({s['years']} years of data)")
    detail = api.get(f"/finance/stocks/{stock['id']}")
    st.caption(f"Source: {stock['source'] or 'not recorded'}. Price ₹{stock['price']} on {stock['price_date']}.")

    with st.expander("Yearly financials", expanded=not detail["financials"]):
        if detail["financials"]:
            st.dataframe(pd.DataFrame(detail["financials"]), hide_index=True)
        st.download_button("Download CSV template", api.get("/finance/stocks/template"), "financials_template.csv")
        upload = st.file_uploader("Upload filled CSV (amounts in ₹ crore, oldest year first)", type="csv")
        if upload and st.button("Import CSV"):
            saved = api.put(f"/finance/stocks/{stock['id']}/financials", {"csv": upload.getvalue().decode("utf-8-sig")})
            _ok(f"Imported {saved['saved_years']} year(s).")
    if not detail["financials"]:
        return

    st.subheader("Valuation assumptions")
    st.caption("A DCF shows what a price assumes; it does not find the true price. Change these and watch the result move.")
    a, b, c, d = st.columns(4)
    growth = a.number_input("Cash flow growth (% a year)", -50.0, 100.0, 8.0, step=1.0)
    years = b.number_input("For how many years", 1, 20, 5)
    terminal = c.number_input("Growth after that (%)", 0.0, 10.0, 4.0, step=0.5)
    discount = d.number_input("Required return (%)", 1.0, 50.0, 12.0, step=0.5)
    peers = st.data_editor(pd.DataFrame(columns=["name", "pe", "pb", "ev_ebitda"]), num_rows="dynamic", key="peers",
                           column_config={"name": "Peer company", "pe": st.column_config.NumberColumn("P/E"),
                                          "pb": st.column_config.NumberColumn("P/B"),
                                          "ev_ebitda": st.column_config.NumberColumn("EV/EBITDA")})
    peer_rows = [{k: (None if pd.isna(v) else v) for k, v in row.items()} for row in peers.to_dict("records") if row.get("name")]
    out = api.post(f"/finance/stocks/{stock['id']}/valuation", {
        "dcf": {"growth_pct": growth, "years": years, "terminal_growth_pct": terminal, "discount_rate_pct": discount},
        "peers": peer_rows})
    _stock_results(out)
    if st.button("Delete this company"):
        api.delete(f"/finance/stocks/{stock['id']}")
        _ok(f"Deleted {stock['symbol']}.")
    st.caption(DISCLAIMER)


def _stock_results(out: dict) -> None:
    r, v = out["ratios"], out["ratios"]["valuation"]
    st.subheader(f"Ratios ({r['as_of_fiscal_year']})")
    a, b, c, d = st.columns(4)
    a.metric("P/E", v["pe"] if v["pe"] is not None else "n/a")
    b.metric("P/B", v["pb"] if v["pb"] is not None else "n/a")
    c.metric("EV/EBITDA", v["ev_ebitda"] if v["ev_ebitda"] is not None else "n/a")
    d.metric("Market cap (₹ crore)", f"{v['market_cap_cr']:,.0f}" if v["market_cap_cr"] else "n/a")
    for flag in r["red_flags"]:
        st.warning(flag)
    st.dataframe(pd.DataFrame(r["per_year"]).rename(columns={
        "fiscal_year": "Year", "ebitda_margin_pct": "EBITDA margin %", "net_margin_pct": "Net margin %",
        "roe_pct": "ROE %", "roce_pct": "ROCE %", "debt_to_equity": "Debt/Equity",
        "interest_coverage": "Interest cover", "cfo_to_pat": "Cash flow / profit",
        "free_cash_flow_cr": "Free cash flow", "receivable_days": "Receivable days"}), hide_index=True)
    g = r["growth"]
    st.write(f"Over {g['years']} year(s): revenue grew {pct(g['revenue_cagr_pct'])} a year, profit {pct(g['pat_cagr_pct'])} a year.")

    dcf = out.get("dcf")
    if dcf:
        st.subheader("Discounted cash flow")
        if "not_computed" in dcf:
            st.info(dcf["not_computed"])
        else:
            a, b, c = st.columns(3)
            a.metric("DCF value per share", f"₹{dcf['value_per_share']:,.0f}")
            b.metric("Versus price", pct(dcf["value_vs_price_pct"]))
            c.metric("Growth the price implies", pct(dcf["implied_growth_pct"]))
            for line in dcf["assumptions"]:
                st.write("- " + line)
            st.write("**Sensitivity:** value per share for other growth rates (columns) and required returns (rows)")
            grid = pd.DataFrame(dcf["sensitivity"]).set_index("discount_rate_pct")
            grid.index.name = "Required return %"
            grid.columns = [col.replace("growth_", "growth ") + "%" for col in grid.columns]
            st.dataframe(grid)
    comps = out.get("comparables")
    if comps and any(comps.values()):
        st.subheader("Against peers")
        st.dataframe(pd.DataFrame([{"Multiple": k.upper().replace("_", "/"), "Company": c["company"],
                                    "Peer median": c["peer_median"], "Premium": pct(c["premium_pct"]),
                                    "Peers": c["peers_used"]} for k, c in comps.items() if c]), hide_index=True)


# ---- model-backed pages -----------------------------------------------------

def _model_banner(task: str) -> bool:
    status = api.get("/system/status")
    budget = status["budget"]
    route = status["routes"][task]
    if status["model_problem"]:
        st.warning(status["model_problem"])
        return False
    if status["backend"] == "claude_code":
        st.caption(f"Uses {route['model']} through your Claude Code login ({status['claude_code_plan'] or 'unknown'} "
                   "plan). Not billed per call; it counts against that plan's usage limits.")
    else:
        st.caption(f"Uses {route['model']} through the API. Spent ${budget['spent_usd']:.2f} of "
                   f"${budget['cap_usd']:.2f} this month.")
    return True


def _cost_note(result: dict) -> str:
    if result.get("backend") == "claude_code":
        return f"Generated by {result['model']} on your Claude Code login."
    return f"Generated by {result['model']} for ${result['cost_usd']:.3f}."


def _follow_task(task_id: int, render) -> None:
    """Poll a background task until it finishes, then show its result."""
    if st.session_state.get(f"task_done_{task_id}"):
        task = api.get(f"/tasks/{task_id}")
        if task["status"] == "failed":
            st.error(task["error"])
        else:
            render(task["result"])
        return

    @st.fragment(run_every=3)
    def poll() -> None:
        task = api.get(f"/tasks/{task_id}")
        if task["status"] in ("queued", "running"):
            st.info("Working on it. Detailed reports can take a few minutes; you can leave this page and "
                    "find the result under Task history.")
        else:
            st.session_state[f"task_done_{task_id}"] = True
            st.rerun()

    poll()


def render_report(result: dict) -> None:
    report = result["report"]
    st.subheader(report["headline"])
    st.write(f"**What to do first:** {report['priority_now']}")
    for option in report["options"]:
        with st.container(border=True):
            st.write(f"### {option['name']}: {option['verdict']}")
            st.write(option["rationale"])
            st.dataframe(pd.DataFrame([{"": label, " ": option[key]} for label, key in [
                ("Suggested allocation", "suggested_allocation"), ("Horizon", "horizon"), ("Risk", "risk"),
                ("Liquidity", "liquidity"), ("Valuation", "valuation"), ("Tax", "tax")]]), hide_index=True)
            st.write("**What would change this view:**")
            for line in option["exit_conditions"]:
                st.write("- " + line)
    for title, key in [("Alternatives worth considering", "alternatives"), ("Facts relied on", "facts"),
                       ("Assumptions", "assumptions"), ("Estimates and judgements", "estimates"),
                       ("Missing information", "missing_information")]:
        if report[key]:
            with st.expander(title, expanded=key == "missing_information"):
                for line in report[key]:
                    st.write("- " + line)
    if report["education"]:
        st.subheader("Concepts behind this report")
        for concept in report["education"]:
            with st.expander(concept["concept"]):
                st.write(concept["explanation"])
                st.write(f"**Why it matters here:** {concept['why_it_matters_here']}")
                st.write(f"**Check next:** {concept['what_to_check_next']}")
    with st.expander("Evidence the model was given"):
        st.json(result["evidence"], expanded=False)
    st.caption(f"{result['disclaimer']} Verdicts are research conclusions, not instructions to transact. "
               + _cost_note(result))


def decisions_page() -> None:
    st.title("Investment decisions")
    st.caption("Ask a decision question. Code assembles the evidence (your finances, risk profile, fund metrics, "
               "valuation); the model interprets it and may tell you to build savings first.")
    ready = _model_banner("decision_report")
    watch = api.get("/finance/mf/watchlist")
    companies = api.get("/finance/stocks")

    question = st.text_area("Your question", placeholder="Should I start a ₹2,000 SIP in a Nifty 50 index fund, "
                            "or keep building my emergency fund?")
    funds = st.multiselect("Funds to include (from your watchlist)", watch, max_selections=5,
                           format_func=lambda w: w["name"])
    stock = st.selectbox("Company to include", [None, *companies],
                         format_func=lambda s: "None" if s is None else f"{s['symbol']}: {s['name']}")
    amount = st.number_input("Monthly amount in question (₹, 0 to use your calculated investable amount)", 0, step=500)
    body = {"question": question, "fund_codes": [f["code"] for f in funds],
            "stock_id": stock["id"] if stock else None, "monthly_amount": amount or None}
    if stock:
        body["dcf"] = {"growth_pct": 8, "years": 5, "terminal_growth_pct": 4, "discount_rate_pct": 12}
        st.caption("Includes a DCF with the default assumptions (8% growth for 5 years, 4% after, 12% required "
                   "return). Explore other assumptions on the Stocks page.")

    a, b = st.columns(2)
    if a.button("Preview evidence (free)", disabled=len(question) < 5):
        st.json(api.post("/finance/decisions/preview", body), expanded=1)
    if b.button("Generate report", type="primary", disabled=not ready or len(question) < 5):
        st.session_state["decision_task"] = api.post("/finance/decisions", body)["task_id"]
    if task_id := st.session_state.get("decision_task"):
        _follow_task(task_id, render_report)

    past = [t for t in api.get("/tasks", kind="decision_report") if t["status"] == "done"]
    if past:
        st.subheader("Earlier reports")
        chosen = st.selectbox("Report", past, index=None, format_func=lambda t: f"{t['created_at'][:10]}: {t['title']}")
        if chosen:
            render_report(chosen["result"])


def render_lesson(result: dict) -> None:
    lesson = result["lesson"]
    st.markdown(lesson["answer_markdown"])
    st.write(f"**Check your understanding:** {lesson['check_your_understanding']}")
    st.write("**Next topics:** " + "; ".join(lesson["suggested_next_topics"]))
    st.caption(_cost_note(result))


def learn_page() -> None:
    st.title("Learn")
    st.caption("Ask about any financial concept. Lessons build on what you have already covered and use your own numbers.")
    ready = _model_banner("education")
    question = st.text_input("Your question", placeholder="What is an expense ratio and why does 1% matter?")
    if st.button("Explain", type="primary", disabled=not ready or len(question) < 3):
        st.session_state["lesson_task"] = api.post("/finance/learn", {"question": question})["task_id"]
    if task_id := st.session_state.get("lesson_task"):
        _follow_task(task_id, render_lesson)

    log = api.get("/finance/learn/log")
    st.subheader("Learning progress")
    if not log:
        st.write("No lessons yet.")
        return
    concepts = sorted({c for entry in log for c in entry["concepts"]})
    st.write(f"{len(log)} lesson(s), {len(concepts)} concept(s) covered: " + ", ".join(concepts))
    st.dataframe(pd.DataFrame([{"Date": e["ts"][:10], "Question": e["question"], "Concepts": ", ".join(e["concepts"])}
                               for e in log]), hide_index=True)
