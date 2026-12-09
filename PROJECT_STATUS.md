# Project Status — Business Hub

Last updated: 2026-09-23

> Keep this file — it is the single source of truth for "where are we."
> Update it every time a part is completed, changed, or deferred.

---

## TL;DR — Current state

All five core parts are built and tested. The hub runs end-to-end in
offline mode with zero API keys. Add `OPENROUTER_API_KEY` to unlock real
LLM responses. VLC media control, GitHub integration, and OmniCore API
linking are implemented and ready to activate via `.env`.

---

## Status by part

| Part | What | Status |
|---|---|---|
| 1 | Core framework (bus, memory, gate, config, orchestrator, REPL) | ✅ Done, tested |
| 2 | AI dev team — PM → Coder → Tester → Scribe → Deployer loop | ✅ Done, tested |
| 2b | Docker-sandboxed test execution | ✅ Code complete — verify with `docker pull python:3.12-slim` on your machine |
| 3 | Property management vertical | ✅ Done, tested — full demo: tickets → triage → dispatch → invoice → report |
| 4 | 10 core business agents (advisory, security, research, etc.) | ✅ Done, tested |
| 5 | VLC media control | ✅ Done — python-vlc binding + subprocess fallback |
| 6 | GitHub agent | ✅ Done — alerts, PR management, repo ops |
| 7 | OmniCore / MCP API link | 🔧 Implemented — needs `fastapi` + `uvicorn` uncommented in requirements.txt |
| 8 | Telegram live approvals | ⏳ Not wired — needs `python-telegram-bot` + real bot token |
| 9 | Live search connectors (Tavily, Serper) | ⏳ Not built — RSS + Reddit fallbacks work now |

---

## What each agent actually does

### Core agents

| Agent | What it does | Env needed |
|---|---|---|
| `advisory` | Aggregates all agent events; `brief` rolls them into a structured, timestamped briefing with alert separation | nothing |
| `security` | psutil CPU/mem/disk scan + `.env` permission hygiene check; auto-runs every 60 min | `psutil` |
| `research` | News digest — RSS feed → LLM synthesis → offline notice | optional: `RESEARCH_FEED_URL`, `NEWS_API_KEY` |
| `marketintel` | Trend digest — Reddit top posts → LLM → offline | optional: `TRENDS_SUBREDDIT`, `ALPHA_VANTAGE_KEY` |
| `marketing` | Platform-specific social copy drafts (Twitter, LinkedIn, Instagram, etc.) | LLM recommended |
| `realestate` | Lead/prospect pipeline: new → contacted → viewing → offer → closed/lost | nothing |
| `sales` | Marketplace listing tracker (item, price, platform, status) | nothing |
| `finance` | Ledger — property invoices auto-feed + manual `finance-add` entries | nothing |
| `legal` | Compliance deadline tracker; flags anything due within 14 days | nothing |
| `automation` | Recurring reminders on independent intervals + full VLC media control | optional: `python-vlc` |

### AI dev team

```
build "request"
  └─ PMAgent        → spec + task list
     └─ CoderAgent  → implementation
        └─ TesterAgent  → run tests
           ├─ pass  → ScribeAgent → package → DeployerAgent (gated)
           └─ fail  → back to CoderAgent (up to 2 rounds, then PM gives up cleanly)
```

Tested scenarios (each run 5× to catch intermittent failures):
1. Happy path — coder ships correct code on first try
2. Recovers — coder ships a bug → tester fails it → coder fixes → ships
3. Gives up — coder fails both rounds → PM reports cleanly, no infinite loop

### Property management vertical

```
pm-demo
  └─ MaintenanceMonitorAgent  → ticket intake → LLM triage → dispatch
     └─ InvoiceAnalystAgent   → audit invoices
        └─ PredictorAgent     → forecast upcoming maintenance
           └─ SchedulerAgent  → generate work orders
              └─ ReporterAgent → produce PDF/DOCX report
```

---

## Improvements made this session (2026-09-23)

### agents/__init__.py
- Safe import loading — one broken agent module no longer crashes the entire hub
- `REGISTRY` dict + `CATEGORIES` dict replace flat `ALL` list
- `get("AgentName")`, `by_category("PROPERTY")` helpers
- Named groups: `CORE`, `DEV_TEAM`, `PROPERTY`, `INTEGRATIONS`
- `__all__` declared

### agents/advisory.py
- Timestamped memory keys — repeated events no longer overwrite each other
- `security.alert` events separated into `⚠ ALERTS` section above regular entries
- Configurable limits via `ADVISORY_BRIEF_LIMIT`, `ADVISORY_PAYLOAD_TRIM`
- Briefing header includes UTC timestamp
- `_TOPICS` dict is single source of truth for subscriptions + display labels

### agents/automation.py
- `remove_recurring()`, `pause_recurring()`, `resume_recurring()` added
- `list_recurring()` shows next-fire time and ▶/⏸ status
- `tick()` wraps each task in try/except — one bad task never kills the loop
- Full VLC integration: `vlc_play`, `vlc_pause`, `vlc_stop`, `vlc_volume`, `vlc_next`, `vlc_prev`, `vlc_queue`, `vlc_status`
- Two-tier backend: python-vlc binding → subprocess fallback → helpful install message

### main.py
- Typed `Context` dataclass
- Rich console integration — coloured prompt and output if `rich` is installed
- Graceful shutdown: signal handlers (SIGINT/SIGTERM), task cancellation, DB close
- Startup banner: agent count, LLM status, VLC status, DB path
- Error recovery: failed agent loads logged and skipped, REPL errors caught per-command
- Rotating file logging via `LOG_TARGET=file`
- `_safe_tick()` and `_safe_route()` wrappers so one bad agent never kills the loop

### .env.example
- Rebuilt from scratch covering all 21 agents and integrations
- 54 keys across 13 sections (was 26 lines, 7 sections)
- Every key has a description, valid value options, and registration links
- New sections: Logging, GitHub, VLC, OmniCore/MCP, Security, Advisory, Automation

### requirements.txt
- Added: `httpx`, `python-dotenv`, `rich`, `aiofiles`
- Commented-out tiers: Telegram, VLC, GitHub, PDF, OmniCore API, live data sources, dev
- Each dependency has a comment explaining which agent/feature needs it

---

## Bugs fixed (cumulative)

| # | Bug | Where | Fix |
|---|---|---|---|
| 1 | `elif` hanging off `for` loop in `PMAgent.build_project` — `SyntaxError` | `agents/devteam.py` | Rewritten as `for` with `if attempt == 2` inside |
| 2 | f-string reusing same quote char: `f"...{t["status"]}..."` — Python <3.12 syntax error | `agents/property.py` | Changed to `f"...{t['status']}..."` |
| 3 | `MaintenanceMonitorAgent.triage` compared raw LLM output before stripping whitespace/casing — `"Normal\n"` silently fell through | `agents/property.py` | Normalize first |
| 4 | `Teammate` base class never declared `topics()` — bus never delivered PM messages | `agents/devteam.py` | Added `topics()` returning `[f"inbox.{self.name}"]` |
| 5 | Commands like `pm-tech` never stripped surrounding quotes — corrupted data | `core/orchestrator.py` | Shared `_unwrap()` helper applied everywhere |
| 6 | Stale `__pycache__` bytecode caused intermittent tester failures between coder rounds | `agents/devteam.py` | Clear `__pycache__` before each local test run; disable bytecode in subprocess |
| 7 | `advisory` memory key `inbox:{msg.type}` overwrote on repeat events | `agents/advisory.py` | Key now includes microsecond timestamp |
| 8 | `automation` tick loop crashed entirely if one task raised an exception | `agents/automation.py` | Each task wrapped in try/except |
| 9 | Agent import failure in `__init__.py` crashed entire hub startup | `agents/__init__.py` | Safe loading with `importlib` + try/except per agent |

---

## How to run

```bash
cd business-hub
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # optional
python3 main.py
```

Quick test commands:
```
hub> build "a pomodoro timer cli"
hub> pm-demo
hub> security-scan
hub> lead-add "Amina K | +256700000000 | 3BR Kololo"
hub> brief
hub> help
```

Run after any change to core files:
```bash
python3 tests/smoke_test.py
python3 tests/dev_loop_test.py
```

---

## Adding the brain

In `.env`:
```
OPENROUTER_API_KEY=sk-or-v1-...
MODEL=openai/gpt-4o-mini
```

Once set: `coder` writes real implementations, `research`/`marketintel`
synthesize real digests, `advisory` briefings contain real intelligence.

---

## Next parts (say the word)

| # | What |
|---|---|
| A | Wire Telegram approvals — `approve <id>` from your phone |
| B | Live Docker verification once installed on your machine |
| C | FastAPI server for OmniCore → hub API calls |
| D | Tavily/Serper connector for `research` + `marketintel` beyond RSS/Reddit |
| E | `feedparser` + `praw` live data paths tested end-to-end |
| F | Swap property vertical seed data for real Rwenzori portfolio shapes |

---

## File map

```
business-hub/
  main.py              entry point — wiring, REPL, shutdown
  config.py            .env → Config object
  requirements.txt     tiered dependencies
  .env.example         full configuration reference (54 keys)
  .gitignore           comprehensive Python + project ignore rules
  core/
    agent.py           BaseAgent
    bus.py             pub/sub message bus
    db.py              SQLite store
    gate.py            human-approval queue
    llm.py             OpenRouter client
    orchestrator.py    command parser + router
    sandbox.py         Docker code runner
  agents/
    __init__.py        registry — REGISTRY, ALL, get(), by_category()
    advisory.py        cross-agent briefing (improved)
    automation.py      scheduler + VLC (improved)
    devteam.py         PM / Coder / Tester / Scribe / Deployer
    finance.py         ledger
    github.py          GitHub alerts + PR management
    legal.py           deadline tracker
    marketintel.py     trend digest
    marketing.py       social copy drafts
    property.py        maintenance / invoices / predictor / scheduler / reporter
    realestate.py      lead pipeline
    research.py        news digest
    sales.py           listing tracker
    security.py        resource scan + .env hygiene
  tests/
    smoke_test.py
    dev_loop_test.py
  data/                hub.db + memory/
  workspace/           dev team project output
  reports/             property management reports
  logs/                hub log files
```
