"""
Regression test for the coder/tester retry loop in agents/devteam.py.

The offline smoke test alone can't catch bugs in this loop, because the
offline scaffold always passes its own tests on the first try - so the
retry path never actually runs. This test fakes the LLM layer to force a
real failure and confirms three things:

  1. The tester correctly reports pass/fail with the real log, in isolation.
  2. A coder that ships a bug gets caught, told to fix it, and the retry
     is actually re-tested (not just re-written) - this is also what
     caught a real bug: local test runs could pick up a stale
     __pycache__/*.pyc compiled from the PREVIOUS, broken file if the
     rewrite landed close enough in mtime, making a genuine fix look
     like it never took effect. Runs several times because that bug was
     intermittent, not deterministic.
  3. A coder that never fixes it causes a clean give-up after 2 rounds
     instead of an infinite loop.

    python3 tests/dev_loop_test.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agents
import core.llm as llmmod
from config import Config
from core.bus import Bus
from core.db import DB
from core.gate import Gate
from core.orchestrator import Orchestrator


class Context:
    def __init__(self, cfg, db, bus, gate, display):
        self.cfg, self.db, self.bus, self.gate, self.display = cfg, db, bus, gate, display
        self.agents: dict = {}


def build_ctx():
    tmp = tempfile.mkdtemp()
    cfg = Config()
    cfg.db_path = f"{tmp}/hub.db"
    cfg.workspace = f"{tmp}/workspace"
    cfg.reports_path = f"{tmp}/reports"
    cfg.openrouter_api_key = "test-key"  # so has_llm is True and our fake gets used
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
    return ctx, Orchestrator(ctx)


async def auto_approve(gate, log):
    seen = set()
    while True:
        for gid in list(gate.pending.keys()):
            if gid not in seen:
                seen.add(gid)
                await gate.resolve(gid, True)
        await asyncio.sleep(0.02)


async def drain(display, log):
    while True:
        log.append(await display.get())


async def run_with_taps(ctx, coro) -> str:
    log: list = []
    d = asyncio.create_task(drain(ctx.display, log))
    a = asyncio.create_task(auto_approve(ctx.gate, log))
    await coro
    await asyncio.sleep(0.2)
    d.cancel()
    a.cancel()
    return "\n".join(log)


BROKEN = json.dumps({"files": [
    {"path": "main.py", "content": "def add(a, b):\n    return a - b\n"},
    {"path": "tests.py", "content": "from main import add\nassert add(2, 2) == 4\nprint('ALL TESTS PASSED')\n"},
]})
FIXED = json.dumps({"files": [
    {"path": "main.py", "content": "def add(a, b):\n    return a + b\n"},
    {"path": "tests.py", "content": "from main import add\nassert add(2, 2) == 4\nprint('ALL TESTS PASSED')\n"},
]})


class FakeLLM:
    """Stands in for a real OpenRouter key so we can force specific coder outputs."""

    def __init__(self, coder_script):
        self.coder_calls = 0
        self.coder_script = coder_script

    async def ask(self, cfg, system, user, temp=0.7):
        if "senior Python engineer" in system:
            reply = self.coder_script[min(self.coder_calls, len(self.coder_script) - 1)]
            self.coder_calls += 1
            return reply
        if "project manager" in system:
            return json.dumps({"summary": "adder module", "tasks": ["implement add(a, b) with tests"]})
        return None


async def test_tester_agent_directly():
    ctx, _ = build_ctx()
    tester = ctx.agents["tester"]

    good = Path(tempfile.mkdtemp()) / "goodproj"
    good.mkdir()
    (good / "tests.py").write_text("print('ALL TESTS PASSED')\n")
    r_ok = await tester.on_run_tests({"project_dir": str(good), "allow_run": True})
    assert r_ok["ok"] is True, r_ok

    bad = Path(tempfile.mkdtemp()) / "badproj"
    bad.mkdir()
    (bad / "tests.py").write_text("assert 1 == 2, 'deliberately broken'\n")
    r_bad = await tester.on_run_tests({"project_dir": str(bad), "allow_run": True})
    assert r_bad["ok"] is False, r_bad
    assert "deliberately broken" in r_bad["log"]
    print("[ok] tester agent reports pass AND fail correctly, captures the failure log")


async def test_dev_loop_recovers(rounds=5):
    for _ in range(rounds):  # repeated: the pycache bug this caught was intermittent
        ctx, orch = build_ctx()
        llmmod.ask = FakeLLM([BROKEN, FIXED]).ask
        out = await run_with_taps(ctx, orch.route('build "an adder module"'))
        assert "still failing after 2 rounds" not in out, out
        assert "SHIPPED" in out or "PACKAGED" in out, out
    print(f"[ok] dev loop recovers inside the 2-round limit ({rounds}/{rounds} runs)")


async def test_dev_loop_gives_up():
    ctx, orch = build_ctx()
    llmmod.ask = FakeLLM([BROKEN, BROKEN]).ask  # never fixed
    out = await run_with_taps(ctx, orch.route('build "an adder module that never gets fixed"'))
    assert "still failing after 2 rounds" in out, out
    assert "SHIPPED" not in out, out
    print("[ok] dev loop gives up cleanly after 2 rounds instead of looping forever")


async def main():
    await test_tester_agent_directly()
    await test_dev_loop_recovers()
    await test_dev_loop_gives_up()
    print("\ndev-loop regression test passed.")


if __name__ == "__main__":
    asyncio.run(main())
