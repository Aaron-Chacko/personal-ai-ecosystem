# Decisions

Why things are the way they are. Newest first within each section.

## Project choices (2026-11-14)

- **Finance agent first**, ahead of the mythology agent the brief originally put first.
- **FastAPI kept from the start.** The dashboard talks to it over HTTP, so there are two processes to run.
- **Tiered models.** Fable 5.2 for decision reports, Sonnet 5.5 for lessons. Set per task in `config/models.toml`.
- **$5 monthly API cap**, enforced before each call.
- **Model calls go through Claude Code, not the API.** The default
  `backend = "claude_code"` runs `claude -p` on the signed-in account. The API
  backend stays in place and is selected with one setting.

## Design

- **Code computes, the model interprets.** Every figure in a report comes from an evidence pack built by
  Python. The model is told not to state numbers from memory, because a recalled figure may be stale and
  the reader cannot tell. This is also why most of the agent works with no model at all.
- **Plan on the low end of the income range.** Income is recorded as a range, not a single figure. A plan
  built on the average fails in a lean month.
- **Emergency fund rule.** 3 months of essential outflow, plus one month each for variable income,
  dependants and loan EMIs, capped at 6. Below one month saved, the whole surplus goes to the fund. Between
  one month and the target, 70% does (editable). These are planning heuristics and are shown as assumptions.
- **Risk level is the lower of capacity and tolerance**, and capacity is capped at low until one month of
  expenses is saved, whatever the questionnaire says. Nothing is inferred from age or past equity purchases.
- **Suitability is rule-based, not model-judged.** The model treats the stage and suitability ratings as
  constraints, so it cannot talk itself into recommending equity to someone without a buffer.
- **Tax rules live in a dated config file.** They change with each Budget. Checked against secondary sources
  only; each rule lists what to verify.
- **Fund data: AMFI for the scheme list and latest NAV (official), mfapi.in for history (unofficial mirror).**
  AMFI's own history download is limited to short date ranges. The mirror's latest NAV is cross-checked
  against AMFI's on every fetch, and AMFI's figure is appended when the mirror lags.
- **Stock financials are entered by hand or CSV.** NSE blocks scrapers, yfinance is unofficial and
  occasionally wrong on fundamentals, and Screener has no API. Entering figures from the annual report keeps
  the source known.
- **Claude Code backend runs bare.** `--tools ""` (no file, shell or web access), `--safe-mode` (no
  CLAUDE.md, memory, skills, plugins, hooks or MCP servers), `--no-session-persistence`, and a replaced
  system prompt, so a report sees only the evidence pack. `--bare` was not usable: it refuses subscription
  logins. API credentials are removed from the CLI's environment, because an `ANTHROPIC_API_KEY` there
  would override the login and bill the API. These calls are logged with tokens and a cost of $0, and the
  monthly cap does not apply to them.
- **Terms for the Claude Code backend are not explicit.** Anthropic's legal page says subscription logins
  are for ordinary use of Claude Code, that developers building products should use API keys, and that an
  end user may sign in to the unmodified Claude Code binary with their own subscription. It does not
  address one person scripting the official CLI on their own machine. This app does only that; it does not
  read or forward the login token. If it is ever shared with other users, switch to the API backend.
- **Budget check uses expected cost.** A call is blocked when month-to-date spend plus the task's average
  cost would cross the cap. One call can still overshoot slightly if it costs more than average.
- **Approvals are for agent-initiated or irreversible actions.** Raising this month's budget and deleting all
  financial data go through the queue. Removing one expense line or a cached fund does not.
- **Loopback only, no login.** Single user on one machine. Do not bind the API to another address.
- **No ChromaDB yet.** Nothing needs semantic search so far.
- **Refusal fallback is on** (`fallbacks="default"`). If the model's safety classifiers decline a request,
  the API retries it on a fallback model and bills that model's rate.

## Known gaps

- The API backend has not been run against the live API.
- The Claude Code backend's failure paths (signed out, usage limit reached) are covered by tests with a
  fake CLI only; the real CLI's output in those cases has not been observed.
- Timestamps and the budget month are in UTC.
- No portfolio tracking yet, so "Hold" verdicts rest on what you tell the model in the question.
