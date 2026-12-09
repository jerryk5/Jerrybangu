#!/usr/bin/env python3
"""
business-hub — End-to-end demo
Exercises every agent in the system and produces a consolidated
business intelligence report saved to reports/demo_report.txt.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# Resolve project root
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from config import Config
from core.bus import Bus
from core.db import DB
from core.gate import Gate
from core.orchestrator import Orchestrator

import agents

# ---------------------------------------------------------------------------
# Tiny test context mirroring main.py's Context
# ---------------------------------------------------------------------------

class Context:
    def __init__(self, cfg, db, bus, gate, display):
        self.cfg = cfg
        self.db = db
        self.bus = bus
        self.gate = gate
        self.display = display
        self.agents: dict = {}


async def drain(display, log):
    while True:
        log.append(await display.get())


async def auto_approve(gate):
    while True:
        for gid in list(gate.pending.keys()):
            await gate.resolve(gid, True)
        await asyncio.sleep(0.02)


async def run_cmd(orchestrator, cmd):
    await orchestrator.route(cmd)
    await asyncio.sleep(0.15)


async def main():
    tmp = Path(__import__('tempfile').mkdtemp())
    cfg = Config()
    cfg.db_path = str(tmp / "hub.db")
    cfg.workspace = str(tmp / "workspace")
    cfg.reports_path = str(HERE / "reports")
    os.makedirs(cfg.reports_path, exist_ok=True)

    db = DB(cfg.db_path)
    bus = Bus()
    display: asyncio.Queue = asyncio.Queue()
    gate = Gate(display)
    ctx = Context(cfg, db, bus, gate, display)

    for cls in agents.ALL:
        try:
            inst = cls(ctx)
            ctx.agents[inst.name] = inst
            for topic in inst.topics():
                bus.subscribe(topic, inst)
        except Exception as exc:
            print(f"[warn] failed to load {cls.__name__}: {exc}")

    orch = Orchestrator(ctx)

    drain_task = asyncio.create_task(drain(display, []))
    approve_task = asyncio.create_task(auto_approve(gate))

    report_lines: list[str] = []
    report_lines.append("=" * 70)
    report_lines.append("  BUSINESS HUB — END-TO-END DEMO REPORT")
    report_lines.append(f"  Run: {__import__('datetime').datetime.now().isoformat()}")
    report_lines.append("=" * 70)
    report_lines.append("")

    def capture(cmd, label):
        log: list[str] = []
        d = asyncio.create_task(drain(display, log))
        asyncio.create_task(run_cmd(orch, cmd))
        asyncio.create_task(approve_task)
        import asyncio as _a
        _a.run(asyncio.sleep(0.3))
        d.cancel()
        _a.run(asyncio.sleep(0.05))
        out = "\n".join(log)
        report_lines.append(f"\n--- {label} ---")
        report_lines.append(f"  cmd: {cmd}")
        report_lines.append(out.strip())
        return out

    # We'll do everything with proper async
    async def cap(cmd, label):
        log: list[str] = []
        d = asyncio.create_task(drain(display, log))
        await run_cmd(orch, cmd)
        await asyncio.sleep(0.2)
        d.cancel()
        await asyncio.sleep(0.05)
        out = "\n".join(log)
        report_lines.append(f"\n--- {label} ---")
        report_lines.append(f"  cmd: {cmd}")
        report_lines.append(out.strip())
        return out

    # ---- 1. Agent inventory ----
    await cap("agents", "REGISTERED AGENTS")

    # ---- 2. Security scan ----
    await cap("security-scan", "SECURITY SCAN (system resources + .env hygiene)")

    # ---- 3. Finance: seed transactions ----
    for cmd in [
        'finance-add "Client retainer — Amina K" 5000 consulting',
        'finance-add "Office rent — Kololo" -800 rent',
        'finance-add "Internet & utilities" -150 utilities',
        'finance-add "Software subscriptions (monthly)" -240 software',
        'finance-add "Project payout — property audit" 3200 consulting',
    ]:
        await run_cmd(orch, cmd)
        await asyncio.sleep(0.05)
    await cap("finance", "FINANCE LEDGER")

    # ---- 4. Real estate leads ----
    for cmd in [
        'lead-add "Amina K | +256772123456 | Kololo 3BR"',
        'lead-add "Robert S | +256700987654 | Nakasero 2BR"',
        'lead-add "Sarah M | +256750112233 | Bugolobi 4BR"',
    ]:
        await run_cmd(orch, cmd)
        await asyncio.sleep(0.05)
    await cap("leads", "REAL ESTATE LEADS")
    await run_cmd(orch, "lead-stage 1 contacted")
    await asyncio.sleep(0.05)
    await cap("leads", "LEADS AFTER STAGE UPDATE")

    # ---- 5. Sales listings ----
    for cmd in [
        'listing-add "Vintage sofa | 450 | Jiji"',
        'listing-add "Office desk set | 800 | Facebook"',
        'listing-add "Laptop Dell XPS | 2200 | LinkedIn"',
    ]:
        await run_cmd(orch, cmd)
        await asyncio.sleep(0.05)
    await cap("listings", "SALES LISTINGS")

    # ---- 6. Legal deadlines ----
    for cmd in [
        'deadline-add "Renew fire safety certificate | 2026-10-15"',
        'deadline-add "Tax return filing | 2026-09-30"',
        'deadline-add "Annual audit submission | 2026-12-01"',
    ]:
        await run_cmd(orch, cmd)
        await asyncio.sleep(0.05)
    await cap("deadlines", "LEGAL DEADLINES")

    # ---- 7. Recurring tasks ----
    for cmd in [
        'recurring-add "Morning standup | 1440 | Check tasks and priorities"',
        'recurring-add "Weekly finance review | 10080 | Reconcile accounts"',
    ]:
        await run_cmd(orch, cmd)
        await asyncio.sleep(0.05)
    await cap("recurring", "RECURRING TASKS")

    # ---- 8. Advisory brief ----
    await cap("brief", "ADVISORY BRIEFING (cross-agent digest)")

    # ---- 9. Dev team build ----
    report_lines.append("\n--- AI DEV TEAM BUILD ---")
    report_lines.append("  cmd: build \"a tiny quotes CLI\"")
    build_log: list[str] = []
    d = asyncio.create_task(drain(display, build_log))
    await orch.route('build "a tiny quotes CLI that prints a random quote"')
    await asyncio.sleep(5)
    d.cancel()
    await asyncio.sleep(0.2)
    report_lines.append("\n".join(build_log).strip())

    # ---- 10. Property management demo ----
    report_lines.append("\n--- PROPERTY MANAGEMENT DEMO ---")
    pm_log: list[str] = []
    d = asyncio.create_task(drain(display, pm_log))
    await orch.route("pm-demo")
    await asyncio.sleep(3)
    d.cancel()
    await asyncio.sleep(0.2)
    report_lines.append("\n".join(pm_log).strip())

    # ---- 11. Marketing draft ----
    await cap("draft twitter", "MARKETING DRAFT (Twitter)")

    # ---- 12. Research / trends stubs ----
    await cap("news", "RESEARCH — NEWS DIGEST")
    await cap("trends", "MARKET INTEL — TRENDS")

    # ---- Save report ----
    report = "\n".join(report_lines)
    report_path = Path(cfg.reports_path) / "demo_report.txt"
    report_path.write_text(report, encoding="utf-8")
    print(f"\n[report] saved → {report_path}")
    print(f"[report] {len(report)} chars, {report.count(chr(10))} lines")

    # Cleanup
    drain_task.cancel()
    approve_task.cancel()
    await asyncio.gather(drain_task, approve_task, return_exceptions=True)
    try:
        db.conn.close()
    except Exception:
        pass

    print(f"\n[summary] agents loaded: {len(ctx.agents)}")
    print("[done]")


if __name__ == "__main__":
    asyncio.run(main())
