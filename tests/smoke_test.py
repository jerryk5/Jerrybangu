"""
Quick sanity check: run this after any change to confirm the hub still
works end to end, entirely offline (no API key needed).

    python3 tests/smoke_test.py
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agents
from config import Config
from core.bus import Bus
from core.db import DB
from core.gate import Gate
from core.orchestrator import Orchestrator


class Context:
    def __init__(self, cfg, db, bus, gate, display):
        self.cfg, self.db, self.bus, self.gate, self.display = cfg, db, bus, gate, display
        self.agents: dict = {}


async def auto_approve(gate, log):
    seen = set()
    while True:
        for gid in list(gate.pending.keys()):
            if gid not in seen:
                seen.add(gid)
                log.append(f"(auto-approving #{gid})")
                await gate.resolve(gid, True)
        await asyncio.sleep(0.02)


async def drain(display, log):
    while True:
        log.append(await display.get())


async def run(cmd, ctx, orch):
    log: list = []
    d = asyncio.create_task(drain(ctx.display, log))
    a = asyncio.create_task(auto_approve(ctx.gate, log))
    await orch.route(cmd)
    await asyncio.sleep(0.2)
    d.cancel()
    a.cancel()
    return "\n".join(log)


async def main():
    tmp = tempfile.mkdtemp()
    cfg = Config()
    cfg.db_path = f"{tmp}/hub.db"
    cfg.workspace = f"{tmp}/workspace"
    cfg.reports_path = f"{tmp}/reports"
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

    out1 = await run('build "a tiny todo list cli"', ctx, orch)
    assert "SHIPPED" in out1 or "PACKAGED" in out1, out1
    print("[ok] dev team: spec -> code -> test -> docs -> deploy")

    out2 = await run("pm-demo", ctx, orch)
    assert "report saved" in out2, out2
    print("[ok] property management: tickets -> dispatch -> invoice -> report")

    out3 = await run('pm-tech "Dana Cho | electrical,elevator | 80"', ctx, orch)
    assert '"' not in out3, out3  # regression: quoted pipe-args used to leak a stray quote
    print("[ok] quoted pipe-delimited commands (pm-tech etc.) parse cleanly")

    print("\nsmoke test passed.")


if __name__ == "__main__":
    asyncio.run(main())
