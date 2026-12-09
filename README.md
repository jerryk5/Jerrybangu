# Business Hub

A multi-agent Python system: personal/business agents, an AI dev team
(spec → code → test → deploy), a property-management vertical, and a VLC
media controller — all sharing one message bus, one SQLite store, and one
human-approval gate.

---

## Quickstart

```bash
git clone https://github.com/jerryk5/Jerrybangu.git
cd business-hub

# 1. Virtual environment
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 2. Dependencies
pip install -r requirements.txt

# 3. Configuration (optional — hub runs offline without it)
cp .env.example .env
# Edit .env and add OPENROUTER_API_KEY to enable the LLM brain

# 4. Run
python3 main.py
```

No API key needed to start — the hub runs in **offline/template mode** by
default. Add `OPENROUTER_API_KEY` to unlock real LLM responses.

---

## Try it

```
hub> help                                      # list all commands
hub> brief                                     # advisory briefing
hub> build "a pomodoro timer cli"              # AI dev team builds a project
hub> pm-demo                                   # property management demo run
hub> security-scan                             # cpu / mem / disk + .env hygiene
hub> lead-add "Amina K | +256700000000 | 3BR Kololo"
hub> leads
hub> deadline-add "Renew fire safety cert | 2026-09-10"
hub> deadlines
hub> finance
hub> trends
hub> news
hub> vlc-play /path/to/music.mp3               # play media via VLC
hub> vlc-status
hub> recurring-add "Morning standup | 480 | Check your tasks"
hub> quit
```

---

## Agent map

### Core agents
| Agent | Command(s) | What it does |
|---|---|---|
| `advisory` | `brief` | Rolls up all agent activity into a structured briefing |
| `security` | `security-scan` | CPU/mem/disk check + `.env` permission hygiene |
| `research` | `news` | News digest — RSS feed → LLM → offline |
| `marketintel` | `trends` | Trend digest — Reddit → LLM → offline |
| `marketing` | `draft <platform>` | Drafts platform-specific social copy |
| `realestate` | `lead-add`, `leads` | Lead/prospect pipeline |
| `sales` | `listing-add`, `listings` | Marketplace listing tracker |
| `finance` | `finance`, `finance-add` | Ledger: income/expense tracking |
| `legal` | `deadline-add`, `deadlines` | Compliance deadline tracker |
| `automation` | `recurring-add`, `recurring`, `vlc-*` | Task scheduler + VLC media control |

### AI dev team
| Agent | Role |
|---|---|
| `pm` | Takes a build request, writes spec + task list |
| `coder` | Implements the spec |
| `tester` | Runs tests; sends failures back to coder (up to 2 rounds) |
| `scribe` | Packages the final project |
| `deployer` | Deploys (gated — requires human approval) |

Command: `build "describe what to build"`

### Property management vertical
| Agent | Role |
|---|---|
| `maintenance` | Ticket intake → triage → technician dispatch |
| `invoiceanalyst` | Audits and flags property invoices |
| `predictor` | Forecasts upcoming maintenance needs |
| `scheduler` | Schedules jobs and generates work orders |
| `reporter` | Produces weekly/quarterly property reports |

Command: `pm-demo` — runs a full end-to-end demo.

### Phone brokerage vertical

The `phones/` package adds a phone sourcing and brokerage workflow. Its eight
registered agents are `scout`, `appraiser`, `verifier`, `writer`, `outbox`,
`replies`, `dealdesk`, and `broker`. They are grouped under
`PHONE_BROKERAGE` in the agent registry.

Useful commands include `ph-found`, `ph-appraise`, `ph-verify`, `ph-draft`,
`ph-outbox`, `ph-want`, `ph-match`, `ph-deals`, and `ph-run`. Run `help` inside
the hub for the full command list. Outgoing messages use the review/approval
flow; sending behavior is controlled by the phone transport and safety
settings in `Config`.

---

## Configuration

Copy `.env.example` to `.env` and fill in what you need.

| Variable | Default | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | — | LLM brain (required for real AI responses) |
| `MODEL` | `openai/gpt-4o-mini` | Model passed to OpenRouter |
| `DB_PATH` | `data/hub.db` | SQLite database path |
| `TELEGRAM_BOT_TOKEN` | — | Phone-based approval gate |
| `GITHUB_TOKEN` | — | GitHubAgent access |
| `GITHUB_DEFAULT_REPO` | `jerryk5/Jerrybangu` | Default repository scanned for security alerts |
| `GITHUB_REPOS` | default repository | Optional comma-separated repositories to scan |
| `VLC_ENABLED` | `true` | Enable VLC media control |
| `SANDBOX` | `auto` | Code execution: `auto`/`docker`/`subprocess`/`none` |
| `REPORTS_PATH` | `reports` | Property report output directory |

See `.env.example` for the full list with descriptions.

---

## VLC setup

The `automation` agent includes full VLC media control.

**Full control** (recommended):
```bash
pip install python-vlc      # uncomment in requirements.txt first
# Also install VLC Desktop: https://www.videolan.org/vlc/
```

**Play-only fallback**: if `python-vlc` is not installed but `vlc` is on
your PATH, the agent uses a subprocess — play works, pause/volume do not.

Commands:
```
hub> vlc-play /music/track.mp3
hub> vlc-play https://stream.example.com/live
hub> vlc-pause
hub> vlc-volume 80
hub> vlc-queue /music/next.mp3
hub> vlc-status
hub> vlc-stop
```

---

## OmniCore / MCP link

The hub exposes a REST API (set `HUB_API_PORT` in `.env`) that OmniCore
can call to delegate tasks. The `GitHubAgent` scans Dependabot, code scanning,
and secret scanning alerts. Use `gh-scan` to scan now and `gh-alerts` to list
saved open alerts. Its default target is `jerryk5/Jerrybangu`; add
`GITHUB_TOKEN` in your local `.env` to enable authenticated scans. Base44
forwarding is optional.

Uncomment `fastapi` and `uvicorn` in `requirements.txt` to enable the API
server.

---

## Tests

```bash
python3 tests/smoke_test.py       # fast offline sanity check, ~1s
python3 tests/dev_loop_test.py    # coder/tester retry-loop regression, ~1s
```

Run these after any change to core files.

---

## Sandbox / Docker

`SANDBOX=auto` uses Docker if available, otherwise runs tests locally.

```bash
# Verify Docker path
docker pull python:3.12-slim
python3 main.py
hub> build "a tiny app"
# Should print: sandbox: python:3.12-slim (no network, read-only host)
```

---

## File map

```
business-hub/
  main.py              entry point — wiring + REPL
  config.py            settings from .env
  requirements.txt     dependencies
  .env.example         configuration reference
  core/
    agent.py           BaseAgent — say / remember / act / _ask
    bus.py             pub/sub message bus
    db.py              SQLite store
    gate.py            human-approval queue
    llm.py             OpenRouter LLM client
    orchestrator.py    command parser + router
    sandbox.py         Docker-isolated code runner
  agents/
    __init__.py        registry — ALL, REGISTRY, get(), by_category()
    advisory.py        cross-agent briefing
    automation.py      recurring scheduler + VLC control
    devteam.py         PM / Coder / Tester / Scribe / Deployer
    finance.py         ledger
    github.py          GitHub security alert scanner
    legal.py           deadline tracker
    marketintel.py     trend digest
    marketing.py       social copy drafts
    property.py        maintenance / invoices / predictor / scheduler / reporter
    realestate.py      lead pipeline
    research.py        news digest
    sales.py           listing tracker
    security.py        resource scan + .env hygiene
  phones/              phone-brokerage agents, data, templates and outbox
  tests/
    smoke_test.py       offline sanity check
    dev_loop_test.py    coder/tester retry-loop regression
  data/                 hub.db + agent memory snapshots
  workspace/            AI dev team project output
  reports/              property management reports
  logs/                 hub log files (when LOG_TARGET=file)
```

---

## Merging into your existing repo

**Safe to drop straight in** (new files, no conflicts):
- `core/` — entire directory
- `agents/devteam.py`, `agents/property.py`, `agents/github.py`
- `tests/` — both files

**Check before overwriting** (rebuilt versions of shared files):
- `main.py`, `config.py`, `agents/__init__.py`, `core/orchestrator.py`
- `.env.example` — merge new variable blocks, don't replace wholesale

**Compare against your originals** (rebuilt with new architecture):
- All agent files in `agents/` — keep yours if they have real workflow
  logic; just ensure they expose the interfaces orchestrator calls into

See `PROJECT_STATUS.md` for the full interface contract.
