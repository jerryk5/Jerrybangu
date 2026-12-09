"""Starter template for a Business Hub agent.

Copy this module to a domain-specific filename and register the class in
agents/__init__.py. This template is intentionally not part of the registry.
"""
from __future__ import annotations

from core.agent import BaseAgent


class ExampleAgent(BaseAgent):
    name = "example"
    description = "One sentence describing this agent's responsibility."
    # Set to a number of seconds to enable periodic tick() calls.
    interval = None

    def topics(self) -> list[str]:
        """Return bus topics this agent wants to receive, if any."""
        return []

    async def on_message(self, msg) -> None:
        """Handle a subscribed bus message, if this agent needs one."""
        return None

    async def tick(self) -> None:
        """Run scheduled work when interval is set."""
        return None

    async def run(self, request: str) -> str:
        """Example command-facing method; add domain behavior here."""
        request = request.strip()
        if not request:
            return "Please provide a request."

        # Use self.ctx.db for domain persistence, self.remember() for agent
        # memory, self.publish() for events, and self.act() for approval gates.
        self.remember("request", request)
        await self.say(f"Received: {request}")
        return "Request recorded."
