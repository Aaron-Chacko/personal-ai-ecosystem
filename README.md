# Personal AI Ecosystem

Local-first personal agents. The **Financial Research Agent** is built; the
Mythology and Space & Philosophy content agents will plug into the same core.

Everything is stored on this machine in `data/` (SQLite, logs, cached fund
history). The only things that leave it are requests to the Claude API, when a
key is configured, and downloads of public mutual fund data.

## Run it

```powershell
cd E:\PROJECTS\personal-ai-ecosystem
.\scripts\run.ps1
```

Then open http://127.0.0.1:8501. The API's own docs are at http://127.0.0.1:8020/docs.

To start the two parts by hand:

```powershell
uv run uvicorn ecosystem.api.main:app --host 127.0.0.1 --port 8020
uv run streamlit run src/ecosystem/dashboard/app.py --server.port 8501
```

## How the model is called

Decision reports and lessons are the only features that use a model. The
`backend` setting in `config/models.toml` chooses how:

- **`claude_code` (current setting).** The app runs the Claude Code CLI
  (`claude -p`) with no tools, on whatever account Claude Code is signed in to
  on this machine. Nothing is billed per call; usage counts against that
  plan's limits. No API key needed. Check which account that is with
  `claude auth status`, and change it with `claude auth login`.
- **`api`.** The app calls the Anthropic API directly. Create a key at
  console.anthropic.com, copy `.env.example` to `.env`, set
  `ANTHROPIC_API_KEY`. Billed per token and capped at $5 a month by default;
  when a task would cross the cap it is not sent, and a top-up request waits
  under Pending approvals.

Restart the API after changing the setting. Everything else in the app works
with neither.

## What the finance agent does

| Page | What it does | Uses the model |
|---|---|---|
| Profile and budget | Income range, expenses, loans, goals; all editable | No |
| Financial health | Surplus, savings rate, emergency fund target and plan, monthly snapshots | No |
| Risk profile | Scores financial capacity and psychological tolerance separately | No |
| Instruments | 14 Indian instrument types rated for your situation today, with dated tax notes | No |
| Mutual funds | Official AMFI scheme list, NAV history, returns, drawdowns, SIP simulation, comparison | No |
| Stocks | Ratios, red flags, DCF with sensitivity and implied growth, peer comparison | No |
| Investment decisions | Buy / Consider / Hold / Avoid / Insufficient information reports with rationale and exit conditions | Yes (Fable 5.2) |
| Learn | Lessons that build on what you have covered, using your own numbers | Yes (Sonnet 5.5) |

The model never produces numbers. Code builds an evidence pack from your data
and named sources; the model interprets it. "Preview evidence" on the decisions
page shows exactly what it would be given, for free.

## Layout

```
config/models.toml      which model handles which task, and prices
config/tax_rules.toml   dated Indian tax notes; re-verify after each Budget
src/ecosystem/core/     shared: config, database, model client (API and Claude Code), cost cap, approvals, tasks
src/ecosystem/finance/  health, risk, instruments, mutual funds, valuation, reports
src/ecosystem/api/      FastAPI endpoints
src/ecosystem/dashboard Streamlit pages (talk to the API over HTTP)
tests/                  uv run pytest
docs/                   CHECKLIST.md (status), DECISIONS.md (why things are the way they are)
```

## Limits to know about

- This is research and education for your own decisions. It is not a
  SEBI-registered investment adviser and never places transactions.
- Tax notes were checked against secondary sources on the date in
  `config/tax_rules.toml`, not against the Finance Act.
- Stock financials are typed in or imported by you; nothing verifies them.
- Fund expense ratios, holdings and tracking error are not in AMFI's NAV file.
- The API has no login. It listens on 127.0.0.1 only; do not expose it.
