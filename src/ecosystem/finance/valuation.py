"""Stock ratios, red flags and valuation models. Pure arithmetic.

Money amounts are in Rs crore, shares in crore, price in Rs per share, so
market cap = price x shares is also in Rs crore.

A valuation model does not find the "true" price. It shows what a price
assumes, and every assumption used is returned alongside the result.
"""

from __future__ import annotations

from statistics import median

FIELDS = [
    "revenue", "ebitda", "ebit", "interest", "pat", "cfo", "capex",
    "total_debt", "cash", "equity", "receivables",
]


def _div(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def _r(x: float | None, digits: int = 2) -> float | None:
    return None if x is None else round(x, digits)


def pct(a: float | None, b: float | None) -> float | None:
    v = _div(a, b)
    return _r(v * 100) if v is not None else None


def _cagr(first: float | None, last: float | None, years: int) -> float | None:
    if not first or not last or first <= 0 or last <= 0 or years < 1:
        return None
    return ((last / first) ** (1 / years) - 1) * 100


def ratios(stock: dict, years: list[dict]) -> dict:
    """years: one dict per fiscal year, oldest first, each with `fiscal_year` plus FIELDS (None if unknown)."""
    if not years:
        raise ValueError("No financial data entered for this company.")
    latest = years[-1]
    price, shares = stock.get("price"), stock.get("shares_cr")
    market_cap = price * shares if price and shares else None
    net_debt = None
    if latest.get("total_debt") is not None and latest.get("cash") is not None:
        net_debt = latest["total_debt"] - latest["cash"]
    ev = market_cap + net_debt if market_cap is not None and net_debt is not None else None

    pat, equity, ebitda = latest.get("pat"), latest.get("equity"), latest.get("ebitda")
    valuation = {
        "market_cap_cr": _r(market_cap),
        "enterprise_value_cr": _r(ev),
        "pe": _r(_div(market_cap, pat)) if pat and pat > 0 else None,
        "pb": _r(_div(market_cap, equity)) if equity and equity > 0 else None,
        "ev_ebitda": _r(_div(ev, ebitda)) if ebitda and ebitda > 0 else None,
        "eps": _r(_div(pat, shares)),
        "book_value_per_share": _r(_div(equity, shares)),
    }

    per_year = []
    for i, y in enumerate(years):
        prev_equity = years[i - 1].get("equity") if i else None
        avg_equity = (y["equity"] + prev_equity) / 2 if y.get("equity") is not None and prev_equity is not None else y.get("equity")
        capital = None
        if y.get("equity") is not None and y.get("total_debt") is not None:
            capital = y["equity"] + y["total_debt"]
        fcf = y["cfo"] - y["capex"] if y.get("cfo") is not None and y.get("capex") is not None else None
        receivable_share = _div(y.get("receivables"), y.get("revenue"))

        per_year.append({
            "fiscal_year": y["fiscal_year"],
            "ebitda_margin_pct": pct(y.get("ebitda"), y.get("revenue")),
            "net_margin_pct": pct(y.get("pat"), y.get("revenue")),
            "roe_pct": pct(y.get("pat"), avg_equity),
            "roce_pct": pct(y.get("ebit"), capital),
            "debt_to_equity": _r(_div(y.get("total_debt"), y.get("equity"))),
            "interest_coverage": _r(_div(y.get("ebit"), y.get("interest"))),
            "cfo_to_pat": _r(_div(y.get("cfo"), y.get("pat"))),
            "free_cash_flow_cr": _r(fcf),
            "receivable_days": _r(receivable_share * 365, 0) if receivable_share is not None else None,
        })

    span = len(years) - 1
    growth = {
        "years": span,
        "revenue_cagr_pct": _r(_cagr(years[0].get("revenue"), latest.get("revenue"), span)),
        "pat_cagr_pct": _r(_cagr(years[0].get("pat"), latest.get("pat"), span)),
    }
    return {
        "as_of_fiscal_year": latest["fiscal_year"],
        "price": price,
        "price_date": stock.get("price_date"),
        "valuation": valuation,
        "per_year": per_year,
        "growth": growth,
        "net_debt_cr": _r(net_debt),
        "red_flags": red_flags(stock, years, per_year),
    }


def red_flags(stock: dict, years: list[dict], per_year: list[dict]) -> list[str]:
    flags: list[str] = []
    latest = per_year[-1]
    financial = bool(stock.get("is_financial"))

    if financial:
        flags.append(
            "Bank / financial company: debt is its raw material, so leverage, interest-coverage and "
            "cash-flow checks are skipped. Judge it on asset quality and capital adequacy instead."
        )
    else:
        if latest["debt_to_equity"] is not None and latest["debt_to_equity"] > 1:
            flags.append(f"High leverage: debt is {latest['debt_to_equity']}x equity.")
        if latest["interest_coverage"] is not None and latest["interest_coverage"] < 3:
            flags.append(f"Thin interest cover: operating profit is only {latest['interest_coverage']}x interest.")
        conversions = [y["cfo_to_pat"] for y in per_year[-3:] if y["cfo_to_pat"] is not None]
        if len(conversions) >= 2 and sum(conversions) / len(conversions) < 0.7:
            flags.append(
                "Weak cash conversion: over the last years, cash from operations averaged under 70% of "
                "reported profit. Profits that do not turn into cash deserve a closer look."
            )
        fcfs = [y["free_cash_flow_cr"] for y in per_year[-3:] if y["free_cash_flow_cr"] is not None]
        if len(fcfs) >= 2 and all(f < 0 for f in fcfs):
            flags.append("Free cash flow has been negative in each of the last years: the business is consuming cash.")
        first, last = years[0], years[-1]
        if all(v and v > 0 for v in (first.get("receivables"), last.get("receivables"), first.get("revenue"), last.get("revenue"))):
            if last["receivables"] / first["receivables"] > 1.3 * last["revenue"] / first["revenue"]:
                flags.append(
                    "Receivables have grown much faster than revenue: customers are taking longer to pay, "
                    "or revenue is being recognised aggressively."
                )

    margins = [y["ebitda_margin_pct"] for y in per_year if y["ebitda_margin_pct"] is not None]
    if len(margins) >= 3 and margins[-1] < margins[-2] < margins[-3]:
        flags.append("Operating margin has fallen two years running.")
    if years[-1].get("pat") is not None and years[-1]["pat"] <= 0:
        flags.append("The company made a loss in the latest year; P/E is not meaningful.")
    return flags


def dcf(
    base_fcf_cr: float,
    growth_pct: float,
    years: int,
    terminal_growth_pct: float,
    discount_rate_pct: float,
    net_debt_cr: float,
    shares_cr: float,
) -> dict:
    """Two-stage discounted cash flow.

    Free cash flow grows at `growth_pct` for `years`, then at `terminal_growth_pct`
    for ever; all of it is discounted back at `discount_rate_pct`.
    """
    if base_fcf_cr <= 0:
        raise ValueError("DCF needs positive starting free cash flow; this company's is zero or negative.")
    if discount_rate_pct <= terminal_growth_pct:
        raise ValueError("Discount rate must be higher than terminal growth, or the value is infinite.")
    if shares_cr <= 0 or years < 1:
        raise ValueError("Shares outstanding and the number of forecast years must be positive.")
    g, gt, r = growth_pct / 100, terminal_growth_pct / 100, discount_rate_pct / 100

    fcf, present_value = base_fcf_cr, 0.0
    for t in range(1, years + 1):
        fcf *= 1 + g
        present_value += fcf / (1 + r) ** t
    terminal_value = fcf * (1 + gt) / (r - gt)
    terminal_pv = terminal_value / (1 + r) ** years
    enterprise_value = present_value + terminal_pv
    equity_value = enterprise_value - net_debt_cr
    return {
        "enterprise_value_cr": round(enterprise_value, 2),
        "equity_value_cr": round(equity_value, 2),
        "value_per_share": round(equity_value / shares_cr, 2),
        "terminal_share_pct": round(terminal_pv / enterprise_value * 100, 1),
    }


def dcf_report(stock: dict, ratio_result: dict, assumptions: dict) -> dict:
    """DCF value, a sensitivity grid, and the growth rate the current price implies."""
    shares, price = stock.get("shares_cr"), stock.get("price")
    net_debt = ratio_result["net_debt_cr"]
    fcfs = [y["free_cash_flow_cr"] for y in ratio_result["per_year"] if y["free_cash_flow_cr"] is not None]
    if not fcfs or not shares or net_debt is None:
        raise ValueError("DCF needs cash flow from operations, capex, debt, cash and shares outstanding.")
    base = assumptions.get("base_fcf_cr")
    base_note = "entered by you"
    if base is None:
        recent = fcfs[-3:]
        base = sum(recent) / len(recent)
        base_note = f"average free cash flow of the last {len(recent)} year(s)"

    g, n = assumptions["growth_pct"], assumptions["years"]
    gt, r = assumptions["terminal_growth_pct"], assumptions["discount_rate_pct"]
    result = dcf(base, g, n, gt, r, net_debt, shares)

    grid = []
    for rate in (r - 2, r - 1, r, r + 1, r + 2):
        row = {"discount_rate_pct": rate}
        for growth in (g - 4, g - 2, g, g + 2, g + 4):
            try:
                row[f"growth_{growth:g}"] = dcf(base, growth, n, gt, rate, net_debt, shares)["value_per_share"]
            except ValueError:
                row[f"growth_{growth:g}"] = None
        grid.append(row)

    implied = None
    if price:
        lo, hi = -50.0, 100.0
        value_at = lambda growth: dcf(base, growth, n, gt, r, net_debt, shares)["value_per_share"]  # noqa: E731
        if value_at(lo) <= price <= value_at(hi):
            for _ in range(100):
                mid = (lo + hi) / 2
                if value_at(mid) < price:
                    lo = mid
                else:
                    hi = mid
            implied = round((lo + hi) / 2, 1)

    upside = round((result["value_per_share"] / price - 1) * 100, 1) if price else None
    return {
        **result,
        "price": price,
        "value_vs_price_pct": upside,
        "implied_growth_pct": implied,
        "sensitivity": grid,
        "assumptions": [
            f"Starting free cash flow: Rs {base:,.0f} crore ({base_note}).",
            f"It grows {g:g}% a year for {n} years, then {gt:g}% a year for ever.",
            f"Future cash is discounted at {r:g}% a year, the return you require for this risk.",
            f"{result['terminal_share_pct']}% of the value comes from years after the forecast period, "
            "which is the least certain part.",
            "Small changes in growth or discount rate move the result a lot; read the sensitivity grid, not the single number.",
        ],
    }


def comparables(own: dict, peers: list[dict]) -> dict:
    """Compare the company's multiples with the median of its peers."""
    out = {}
    for key in ("pe", "pb", "ev_ebitda"):
        values = [p[key] for p in peers if p.get(key)]
        if not values or own.get(key) is None:
            out[key] = None
            continue
        mid = median(values)
        out[key] = {
            "company": own[key],
            "peer_median": round(mid, 2),
            "premium_pct": round((own[key] / mid - 1) * 100, 1),
            "peers_used": len(values),
        }
    return out
