# Implementation checklist

Last updated 2026-11-14.

## Foundation

- [x] Python 3.12 environment with uv, on E:
- [x] Settings from `.env` and `config/*.toml`; no secrets in code
- [x] SQLite storage
- [x] Model client: per-task routing, streaming, retries, refusal fallback, structured output
- [x] Cost logging and monthly cap, with top-up requests through approvals
- [x] Approval queue (budget increases, deleting all financial data)
- [x] Background tasks with persistent history
- [x] Rotating log file in `data/logs/`
- [x] FastAPI backend, Streamlit dashboard
- [x] Claude Code backend (`claude -p` on the signed-in account); verified live on 2026-11-14 with one
      lesson (Sonnet 5.5, 13 s) and one decision report (Fable 5.2, 106 s) on sample data
- [ ] API backend verified against the live API (needs an API key; tested with a stand-in client only)

## Financial agent

- [x] Editable profile, expenses, liabilities, goals
- [x] Health analysis: surplus, savings rate, emergency fund target and plan
- [x] Monthly snapshots for progress tracking
- [x] Risk profiling: capacity and tolerance scored separately, review date
- [x] Instrument catalogue with suitability rules and dated tax notes
- [x] Mutual funds: AMFI scheme list, NAV history with cross-check, metrics, SIP simulation, comparison
- [x] Stocks: ratios, red flags, DCF with sensitivity and implied growth, peer comparison
- [x] Decision reports (evidence pack plus model interpretation)
- [x] Lessons with a learning log
- [ ] Web research with citations for stock reports (management, industry outlook)
- [ ] Importing financials from a Screener.in Excel export or annual-report PDF
- [ ] Expense ratio and tracking error from official AMFI / fund-house disclosures
- [ ] Expense import from bank statement CSV
- [ ] Watchlist monitoring and scheduled monthly report (Windows Task Scheduler)
- [ ] Portfolio holdings and allocation analysis

## Content agents (not started)

- [ ] Mythology agent: topic discovery, research and source verification, scripts, quality control
- [ ] Visual direction and editing plans
- [ ] Space & Philosophy workflow
- [ ] Performance analytics from manual uploads
