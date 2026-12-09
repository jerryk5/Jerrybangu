"""
agents/advisory.py
------------------
AdvisoryAgent — subscribes to news, trends, security, and property-management
events and rolls them up into a structured briefing on demand.

Exposes
-------
    async brief()          — print the latest briefing to the bus
    async on_message(msg)  — called by the bus for every subscribed topic
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from core.agent import BaseAgent

logger = logging.getLogger(__name__)

__all__ = ["AdvisoryAgent"]

# Maximum characters stored per payload (keeps memory lean)
_PAYLOAD_TRIM = 400
# How many entries to surface in a single briefing
_BRIEF_LIMIT = 12

# Topics this agent subscribes to, with their display labels and priority
_TOPICS: dict[str, tuple[str, str]] = {
    "news.digest":        ("NEWS",     "info"),
    "trends.updated":     ("TREND",    "info"),
    "security.alert":     ("SECURITY", "high"),
    "pm.report.ready":    ("PM",       "info"),
    "pm.job.scheduled":   ("PM",       "info"),
}


class AdvisoryAgent(BaseAgent):
    name: str        = "advisory"
    description: str = "Aggregates news, trends, security, and PM events into an on-demand briefing."

    # ------------------------------------------------------------------ #
    # Bus subscription                                                     #
    # ------------------------------------------------------------------ #

    def topics(self) -> list[str]:
        return list(_TOPICS.keys())

    # ------------------------------------------------------------------ #
    # Incoming events                                                      #
    # ------------------------------------------------------------------ #

    async def on_message(self, msg) -> None:
        """Store each incoming event under a timestamped, unique key."""
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        key = f"inbox:{msg.type}:{ts}"
        payload = str(msg.payload)[:_PAYLOAD_TRIM]
        self.remember(key, payload)
        logger.debug("advisory stored [%s] len=%d", msg.type, len(payload))

    # ------------------------------------------------------------------ #
    # Briefing                                                             #
    # ------------------------------------------------------------------ #

    async def brief(self) -> None:
        """Retrieve stored events and emit a structured briefing."""
        rows = self.ctx.db.recall("advisory", n=_BRIEF_LIMIT)

        if not rows:
            await self.say(
                "Nothing on the wire yet. "
                "Run `news`, `trends`, `security`, or `pm-demo` first."
            )
            return

        # Separate high-priority alerts from regular entries
        alerts = [r for r in rows if _priority(r["kind"]) == "high"]
        regular = [r for r in rows if _priority(r["kind"]) != "high"]

        sections: list[str] = []

        if alerts:
            alert_lines = _format_rows(reversed(alerts))
            sections.append("⚠ ALERTS\n" + alert_lines)

        if regular:
            info_lines = _format_rows(reversed(regular))
            sections.append("BRIEFING\n" + info_lines)

        ts_label = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        header = f"=== Advisory Brief — {ts_label} ==="
        await self.say(header + "\n\n" + "\n\n".join(sections))


# ------------------------------------------------------------------ #
# Helpers                                                              #
# ------------------------------------------------------------------ #

def _priority(kind: str) -> str:
    """Return priority string for a topic kind label."""
    for topic, (label, prio) in _TOPICS.items():
        if label == kind:
            return prio
    return "info"


def _format_rows(rows) -> str:
    lines = []
    for r in rows:
        label = r.get("kind", "?")
        text = r.get("text", "")[:120]
        lines.append(f"  [{label}] {text}")
    return "\n".join(lines)
