"""
Shared test harness for the phone-brokering parts. Builds a throwaway hub
(temp DB + a temp COPY of phones/ so tests never touch your real inbox/outbox)
and gives tiny helpers to call agents, collect what they print, and auto-approve.
"""
from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import agents  # noqa: E402
from config import Config  # noqa: E402
from core.bus import Bus  # noqa: E402
from core.db import DB  # noqa: E402
from core.gate import Gate  # noqa: E402
from core.orchestrator import Orchestrator  # noqa: E402


class Context:
    def __init__(self, cfg, db, bus, gate, display):
        self.cfg, self.db, self.bus, self.gate, self.display = cfg, db, bus, gate, display
        self.agents: dict = {}


def make_ctx(**cfg_overrides):
    tmp = Path(tempfile.mkdtemp())
    shutil.copytree(ROOT / "phones", tmp / "phones",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".gitkeep"))
    for d in ("scout/inbox", "scout/processed", "scout/failed", "outbox/ready", "outbox/sent",
              "outbox/rejected", "dealdesk/deals"):
        (tmp / "phones" / d).mkdir(parents=True, exist_ok=True)
    cfg = Config()
    cfg.db_path = str(tmp / "hub.db")
    cfg.workspace = str(tmp / "workspace")
    cfg.reports_path = str(tmp / "reports")
    cfg.openrouter_api_key = ""            # tests always run offline unless a test fakes the model
    cfg.phones_home = str(tmp / "phones")
    cfg.phones_transport = "dryrun"
    cfg.phones_autopilot = False
    cfg.phones_daily_cap = 30
    cfg.phones_send_start, cfg.phones_send_end, cfg.phones_tz_offset = 0, 24, 3   # always inside the window
    for k, v in cfg_overrides.items():
        setattr(cfg, k, v)
    db = DB(cfg.db_path)
    bus = Bus()
    display: asyncio.Queue = asyncio.Queue()
    gate = Gate(display)
    ctx = Context(cfg, db, bus, gate, display)
    for cls in agents.ALL:
        inst = cls(ctx)
        ctx.agents[inst.name] = inst
        for topic in inst.topics():
            bus.subscribe(topic, inst)
    orch = Orchestrator(ctx)
    return ctx, orch, tmp


def drain(ctx) -> str:
    """Everything the agents printed since the last drain."""
    out = []
    while not ctx.display.empty():
        out.append(ctx.display.get_nowait())
    return "\n".join(out)


class Approver:
    """Auto-answers gate requests while active. decide(gid) -> True/False."""

    def __init__(self, ctx, decide=lambda gid: True):
        self.ctx, self.decide, self.task, self.seen = ctx, decide, None, []

    async def _loop(self):
        done = set()
        while True:
            for gid in list(self.ctx.gate.pending):
                if gid not in done:
                    done.add(gid)
                    self.seen.append(gid)
                    await self.ctx.gate.resolve(gid, self.decide(gid))
            await asyncio.sleep(0.01)

    async def __aenter__(self):
        self.task = asyncio.create_task(self._loop())
        return self

    async def __aexit__(self, *exc):
        self.task.cancel()


class Checks:
    """Tiny runner: each check prints [ok] or fails loudly with context."""

    def __init__(self, title):
        self.title, self.n = title, 0

    def ok(self, cond, label, detail=""):
        if not cond:
            print(f"[FAIL] {label}\n{detail}")
            raise AssertionError(label)
        self.n += 1
        print(f"[ok] {label}")

    def done(self):
        print(f"\n{self.title}: {self.n} checks passed.")
