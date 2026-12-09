"""
BaseAgent: everything a hub agent gets for free — bus messaging, memory,
human approval, and (optional) LLM access. Concrete agents only implement
domain logic. This is the single most important missing piece from your
docs: every agent you pasted calls self.say(...), self.remember(...),
self.act(...), self._ask(...), self.publish(...), and reads self.ctx,
but none of that was ever defined. This file defines it, matching those
call signatures exactly.
"""
from __future__ import annotations

from core import llm


class BaseAgent:
    name: str = "agent"
    description: str = ""
    interval = None  # seconds; set to get a periodic tick() call from main.py

    def __init__(self, ctx):
        self.ctx = ctx

    # -- override in subclasses as needed --
    def topics(self) -> list[str]:
        return []

    async def on_message(self, msg) -> None:
        return None

    async def tick(self) -> None:
        return None

    # -- shared capabilities --
    async def publish(self, topic: str, type_: str, payload: dict) -> None:
        from core.bus import Msg
        await self.ctx.bus.publish(topic, Msg(type=type_, payload=payload, source=self.name))

    async def say(self, text: str) -> None:
        await self.ctx.display.put(f"[{self.name}] {text}")

    def remember(self, kind: str, text: str, meta: dict | None = None) -> int:
        return self.ctx.db.remember(self.name, kind, text, meta)

    def recall(self, kind: str | None = None, n: int = 10):
        return self.ctx.db.recall(self.name, kind, n)

    async def act(self, title: str, details: str, risk: str = "low") -> bool:
        return await self.ctx.gate.request(self.name, title, details, risk)

    async def _ask(self, system: str, user: str, temp: float = 0.7):
        return await llm.ask(self.ctx.cfg, system, user, temp)
