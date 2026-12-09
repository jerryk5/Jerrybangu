#!/usr/bin/env python3
"""
hub-cmd — Run a Business Hub command from the command line (or from Hermes Agent).

Usage:
    .venv/Scripts/python.exe hub-cmd.py "help"
    .venv/Scripts/python.exe hub-cmd.py "brief"
    .venv/Scripts/python.exe hub-cmd.py "pm-demo"
    .venv/Scripts/python.exe hub-cmd.py "security-scan"
    .venv/Scripts/python.exe hub-cmd.py "build \"a pomodoro timer cli\""

Each command is routed through the hub's full orchestrator with all 20 agents
wired up. Output goes to stdout.
"""
from __future__ import annotations
import asyncio
import sys
import os
from pathlib import Path

# Ensure we're running from the business-hub directory
BASE = Path(__file__).resolve().parent
os.chdir(BASE)
sys.path.insert(0, str(BASE))

from config import Config
from core.bus import Bus
from core.db import DB
from core.gate import Gate
from core.orchestrator import Orchestrator
import agents


class Context:
    def __init__(self, cfg, db, bus, gate, display):
        self.cfg = cfg
        self.db = db
        self.bus = bus
        self.gate = gate
        self.display = display
        self.agents = {}


async def run_command(command: str) -> list[str]:
    """Route a single command through the hub and collect all display output."""
    cfg = Config()
    db = DB(cfg.db_path)
    bus = Bus()
    display: asyncio.Queue = asyncio.Queue()
    gate = Gate(display)
    ctx = Context(cfg, db, bus, gate, display)

    # Load all agents
    failed = []
    for cls in agents.ALL:
        try:
            inst = cls(ctx)
            ctx.agents[inst.name] = inst
            for topic in inst.topics():
                bus.subscribe(topic, inst)
        except Exception as exc:
            failed.append(f"{cls.__name__}: {exc}")

    if failed:
        print(f"[hub] WARNING: {len(failed)} agent(s) failed to load:", file=sys.stderr)
        for f in failed:
            print(f"  - {f}", file=sys.stderr)

    orch = Orchestrator(ctx)

    # Drain display queue in background
    results: list[str] = []

    async def drain():
        while True:
            try:
                msg = await display.get()
                results.append(str(msg))
                display.task_done()
            except asyncio.CancelledError:
                break
            except Exception:
                break

    drain_task = asyncio.create_task(drain())
    try:
        await orch.route(command)
        # Give a moment for async agents to finish printing
        await asyncio.sleep(0.3)
    finally:
        drain_task.cancel()
        try:
            await drain_task
        except asyncio.CancelledError:
            pass
        db.close()

    return results


def main():
    if len(sys.argv) < 2:
        print("Usage: hub-cmd.py <command>")
        print('Example: hub-cmd.py "help"')
        print('         hub-cmd.py "brief"')
        print('         hub-cmd.py "pm-demo"')
        sys.exit(1)

    command = " ".join(sys.argv[1:])
    results = asyncio.run(run_command(command))

    if results:
        for line in results:
            print(line)
    else:
        print("(no output)")


if __name__ == "__main__":
    main()
