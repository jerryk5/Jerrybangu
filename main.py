"""
main.py — Business Hub entry point
===================================
Wires up config, storage, bus, gate, and every registered agent, then
runs an interactive REPL. Each command is dispatched as its own
background task so a long-running `build` never blocks `approve <id>`.

Startup order
-------------
1. Config  — load .env / environment variables
2. DB      — open (or create) SQLite store
3. Bus     — pub/sub backbone
4. Gate    — human-approval queue
5. Agents  — instantiate all registered agents, subscribe to bus topics
6. REPL    — interactive command loop

Shutdown
--------
Ctrl-C or `quit` / `exit` → cancel all background tasks cleanly,
flush the display queue, close the DB connection.
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from config import Config
from core.bus import Bus
from core.db import DB
from core.gate import Gate
from core.orchestrator import Orchestrator

import agents

# ---------------------------------------------------------------------------
# Optional rich console (better REPL if installed)
# ---------------------------------------------------------------------------
try:
    from rich.console import Console
    from rich.text import Text
    _console = Console()

    def _print(msg: str) -> None:
        _console.print(msg)

    def _prompt() -> str:
        return _console.input("[bold cyan]hub>[/bold cyan] ")

except ImportError:
    _console = None  # type: ignore

    def _print(msg: str) -> None:  # type: ignore
        print(msg)

    def _prompt() -> str:  # type: ignore
        return input("hub> ")


logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Context — shared state passed to every agent
# ---------------------------------------------------------------------------

@dataclass
class Context:
    cfg:     Config
    db:      DB
    bus:     Bus
    gate:    Gate
    display: asyncio.Queue
    agents:  dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Background tasks
# ---------------------------------------------------------------------------

async def display_drainer(display: asyncio.Queue) -> None:
    """Continuously drain the display queue and print each message."""
    while True:
        try:
            msg = await display.get()
            _print(str(msg))
            display.task_done()
        except asyncio.CancelledError:
            # Flush remaining messages before exiting
            while not display.empty():
                try:
                    _print(str(display.get_nowait()))
                except asyncio.QueueEmpty:
                    break
            raise
        except Exception as exc:
            logger.error("display drainer error: %s", exc)


async def ticker(agents_dict: dict, poll_seconds: float = 1.0) -> None:
    """
    Calls agent.tick() on each agent that sets an `interval` (seconds).
    Tracks last-run per agent so intervals are respected independently.
    Errors in one agent's tick never crash the others.
    """
    last_run: dict[str, float] = {}
    loop = asyncio.get_running_loop()

    while True:
        try:
            now = loop.time()
            for name, agent in list(agents_dict.items()):
                interval = getattr(agent, "interval", None)
                if not interval:
                    continue
                due = last_run.get(name, 0.0) + interval
                if now >= due:
                    last_run[name] = now
                    asyncio.create_task(
                        _safe_tick(agent),
                        name=f"tick:{name}",
                    )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("ticker loop error: %s", exc)

        await asyncio.sleep(poll_seconds)


async def _safe_tick(agent) -> None:
    """Run agent.tick() and catch any exception so the ticker loop stays alive."""
    try:
        await agent.tick()
    except Exception as exc:
        logger.error("tick error in agent '%s': %s", getattr(agent, "name", "?"), exc)


# ---------------------------------------------------------------------------
# REPL
# ---------------------------------------------------------------------------

async def repl(orchestrator: Orchestrator) -> None:
    """Interactive command loop. Each command runs as a background task."""
    _print_banner(orchestrator.ctx)

    while True:
        try:
            line = await asyncio.to_thread(_prompt)
        except (EOFError, KeyboardInterrupt):
            _print("\n[hub] goodbye.")
            break

        line = line.strip()

        if not line:
            continue

        if line in ("quit", "exit", "q"):
            _print("[hub] goodbye.")
            break

        asyncio.create_task(
            _safe_route(orchestrator, line),
            name=f"cmd:{line[:40]}",
        )
        # Yield to let the task start printing before the next prompt
        await asyncio.sleep(0.05)


async def _safe_route(orchestrator: Orchestrator, line: str) -> None:
    """Route a command and catch any unhandled error."""
    try:
        await orchestrator.route(line)
    except Exception as exc:
        logger.exception("unhandled error routing '%s'", line)
        await orchestrator.ctx.display.put(f"[error] {exc}")


# ---------------------------------------------------------------------------
# Startup banner
# ---------------------------------------------------------------------------

def _print_banner(ctx: Context) -> None:
    agent_count = len(ctx.agents)
    llm_status  = f"LLM: {ctx.cfg.model}" if ctx.cfg.has_llm else "LLM: offline (no API key)"
    vlc_status  = "VLC: enabled" if os.getenv("VLC_ENABLED", "true").lower() == "true" else "VLC: disabled"

    lines = [
        "",
        "╔══════════════════════════════════════╗",
        "║         BUSINESS HUB  v2.0           ║",
        "╚══════════════════════════════════════╝",
        f"  agents : {agent_count}",
        f"  {llm_status}",
        f"  {vlc_status}",
        f"  db     : {ctx.cfg.db_path}",
        "",
        "  Type `help` for commands, `quit` to exit.",
        "",
    ]
    for line in lines:
        _print(line)


# ---------------------------------------------------------------------------
# Signal handling
# ---------------------------------------------------------------------------

def _install_signal_handlers(shutdown_event: asyncio.Event) -> None:
    """On SIGINT / SIGTERM, set the shutdown event instead of raising."""
    loop = asyncio.get_running_loop()

    def _handle(sig):
        logger.info("received signal %s — shutting down", sig)
        shutdown_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle, sig)
        except NotImplementedError:
            # Windows doesn't support add_signal_handler
            pass


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main() -> None:
    # 1. Config
    cfg = Config()
    _configure_logging(cfg)

    # 2. Storage
    db = DB(cfg.db_path)

    # 3. Bus + Gate
    bus     = Bus()
    display: asyncio.Queue = asyncio.Queue()
    gate    = Gate(display)

    # 4. Context
    ctx = Context(cfg=cfg, db=db, bus=bus, gate=gate, display=display)

    # 5. Agents
    failed: list[str] = []
    for cls in agents.ALL:
        try:
            inst = cls(ctx)
            ctx.agents[inst.name] = inst
            for topic in inst.topics():
                bus.subscribe(topic, inst)
        except Exception as exc:
            logger.error("failed to load agent %s: %s", cls.__name__, exc)
            failed.append(cls.__name__)

    if failed:
        logger.warning("agents that failed to load: %s", ", ".join(failed))

    # 6. Orchestrator
    orchestrator = Orchestrator(ctx)

    # 7. Background tasks
    shutdown_event = asyncio.Event()
    _install_signal_handlers(shutdown_event)

    drainer_task = asyncio.create_task(display_drainer(display), name="display-drainer")
    ticker_task  = asyncio.create_task(ticker(ctx.agents),       name="ticker")

    # 8. REPL (blocks until quit)
    try:
        repl_task = asyncio.create_task(repl(orchestrator), name="repl")
        # Exit on either: REPL finishes or shutdown signal
        done, _ = await asyncio.wait(
            [repl_task, asyncio.create_task(shutdown_event.wait())],
            return_when=asyncio.FIRST_COMPLETED,
        )
    finally:
        # Graceful teardown
        drainer_task.cancel()
        ticker_task.cancel()

        # Cancel any remaining command tasks
        for task in asyncio.all_tasks():
            if task.get_name().startswith("cmd:"):
                task.cancel()

        await asyncio.gather(drainer_task, ticker_task, return_exceptions=True)

        try:
            db.close()
        except Exception:
            pass

        logger.info("hub shutdown complete")


# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

def _configure_logging(cfg: Config) -> None:
    level  = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
    target = os.getenv("LOG_TARGET", "stdout")
    fmt    = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"

    handlers: list[logging.Handler] = []

    if target == "file":
        log_path = os.getenv("LOG_FILE", "logs/hub.log")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        from logging.handlers import RotatingFileHandler
        max_bytes   = int(os.getenv("LOG_MAX_BYTES", "5242880"))
        backup_count = int(os.getenv("LOG_BACKUP_COUNT", "3"))
        handlers.append(RotatingFileHandler(log_path, maxBytes=max_bytes, backupCount=backup_count))
    else:
        handlers.append(logging.StreamHandler(sys.stdout))

    logging.basicConfig(level=level, format=fmt, handlers=handlers)


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
