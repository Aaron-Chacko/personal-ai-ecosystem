"""Mutual fund performance and risk metrics from a NAV series.

Pure calculations on a pandas Series indexed by date (ascending). Returns are
historical facts about the past; none of them predicts future returns.
"""

from __future__ import annotations

import math

import pandas as pd


def _pct(x: float) -> float:
    return round(x * 100, 2)


def trailing_returns(s: pd.Series, years: tuple[int, ...] = (1, 3, 5, 10)) -> dict[str, float | None]:
    """Annualised return (CAGR) over the last N years, in percent. None if history is too short."""
    end = s.index[-1]
    out: dict[str, float | None] = {}
    for y in years:
        start = end - pd.DateOffset(years=y)
        if start < s.index[0]:
            out[f"{y}y"] = None
        else:
            out[f"{y}y"] = _pct((s.iloc[-1] / s.asof(start)) ** (1 / y) - 1)
    return out


def rolling_returns(s: pd.Series, years: int) -> dict | None:
    """Annualised return for every possible N-year holding period in the history.

    Shows the range of outcomes an investor could have had depending on when
    they started, which a single trailing figure hides.
    """
    daily = s.resample("D").ffill()
    r = ((daily / daily.shift(round(365.25 * years))) ** (1 / years) - 1).dropna()
    if r.empty:
        return None
    return {
        "periods": int(len(r)),
        "worst": _pct(r.min()),
        "median": _pct(r.median()),
        "best": _pct(r.max()),
        "share_negative_pct": round(float((r < 0).mean()) * 100, 1),
    }


def volatility(s: pd.Series) -> float:
    """Annualised standard deviation of daily returns, in percent."""
    return _pct(s.pct_change().dropna().std() * math.sqrt(252))


def max_drawdown(s: pd.Series) -> dict:
    """Largest peak-to-trough fall, and how long recovery took (None if not yet recovered)."""
    drawdown = s / s.cummax() - 1
    trough = drawdown.idxmin()
    peak = s.loc[:trough].idxmax()
    after = s.loc[trough:]
    recovered = after[after >= s.loc[peak]]
    recovery = recovered.index[0] if len(recovered) else None
    return {
        "depth_pct": _pct(drawdown.min()),
        "peak_date": peak.date().isoformat(),
        "trough_date": trough.date().isoformat(),
        "recovery_date": recovery.date().isoformat() if recovery is not None else None,
        "days_to_recover": (recovery - peak).days if recovery is not None else None,
    }


def calendar_year_returns(s: pd.Series) -> dict[str, float]:
    """Return for each complete calendar year, in percent."""
    year_end = s.resample("YE").last()
    last_complete = s.index[-1].year - (0 if (s.index[-1].month, s.index[-1].day) == (12, 31) else 1)
    returns = year_end.pct_change().dropna()
    return {str(d.year): _pct(v) for d, v in returns.items() if d.year <= last_complete}


def xirr(cashflows: list[tuple[pd.Timestamp, float]]) -> float | None:
    """Annualised internal rate of return for dated cashflows (negative = money in). Bisection."""
    t0 = cashflows[0][0]

    def npv(rate: float) -> float:
        return sum(cf / (1 + rate) ** ((d - t0).days / 365) for d, cf in cashflows)

    lo, hi = -0.99, 10.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def sip_simulation(s: pd.Series, monthly_amount: float, years: int) -> dict | None:
    """What a monthly SIP over the last N years would be worth today.

    Invests on the first NAV date of each month. Ignores exit loads, stamp duty and tax.
    """
    end = s.index[-1]
    window = s[s.index > end - pd.DateOffset(years=years)]
    if s.index[0] > end - pd.DateOffset(years=years) or window.empty:
        return None
    # One instalment per month, exactly 12 a year: drop the partial month at the start of the window.
    dates = window.index.to_series().groupby(window.index.to_period("M")).first().iloc[-12 * years:]
    units = sum(monthly_amount / s.loc[d] for d in dates)
    invested = monthly_amount * len(dates)
    value = units * s.iloc[-1]
    rate = xirr([(d, -monthly_amount) for d in dates] + [(end, value)])
    return {
        "years": years,
        "instalments": int(len(dates)),
        "invested": round(invested),
        "value": round(value),
        "gain": round(value - invested),
        "xirr_pct": _pct(rate) if rate is not None else None,
    }


def metrics(s: pd.Series) -> dict:
    notes = []
    years_of_history = (s.index[-1] - s.index[0]).days / 365.25
    if years_of_history < 5:
        notes.append(f"Only {years_of_history:.1f} years of history: too short to see a full market cycle.")
    return {
        "history_start": s.index[0].date().isoformat(),
        "history_end": s.index[-1].date().isoformat(),
        "observations": int(len(s)),
        "latest_nav": round(float(s.iloc[-1]), 4),
        "trailing_cagr_pct": trailing_returns(s),
        "rolling_returns": {f"{y}y": rolling_returns(s, y) for y in (1, 3, 5)},
        "volatility_pct": volatility(s),
        "max_drawdown": max_drawdown(s),
        "calendar_years_pct": calendar_year_returns(s),
        "notes": notes,
    }


def compare(series: dict[str, pd.Series]) -> dict:
    """Compare funds over the period they all have in common, so no fund gets
    credit for years the others did not exist."""
    start = max(s.index[0] for s in series.values())
    end = min(s.index[-1] for s in series.values())
    years = (end - start).days / 365.25
    rows = {}
    for name, s in series.items():
        cut = s.loc[start:end]
        rows[name] = {
            "cagr_pct": _pct((cut.iloc[-1] / cut.iloc[0]) ** (1 / years) - 1) if years >= 1 else None,
            "volatility_pct": volatility(cut),
            "max_drawdown_pct": max_drawdown(cut)["depth_pct"],
        }
    daily = pd.DataFrame({n: s.loc[start:end] for n, s in series.items()}).dropna().pct_change().dropna()
    correlation = daily.corr().round(2)
    return {
        "common_start": start.date().isoformat(),
        "common_end": end.date().isoformat(),
        "years": round(years, 1),
        "funds": rows,
        "correlation": {a: {b: float(correlation.loc[a, b]) for b in correlation.columns} for a in correlation.index},
        "notes": ["CAGR omitted: common period is under one year."] if years < 1 else [],
    }
