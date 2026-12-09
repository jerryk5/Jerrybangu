"""
Legal / Compliance Deadline Agent - upgraded version.

Purpose
-------
Tracks contracts, filings, permits, compliance actions, and other deadlines.
This is an administrative tracking tool, NOT a legal-advice engine.

The agent does not determine whether a legal requirement applies, interpret
laws, represent a person, or make legal decisions. It records dates supplied
by the user and highlights approaching or overdue items.

Expected database API
---------------------
ctx.db.add_deadline(title, due_date, notes)
ctx.db.mark_deadline_done(deadline_id)
ctx.db.deadlines()

Date format
-----------
YYYY-MM-DD or ISO-8601 date/time strings accepted by datetime.fromisoformat().
"""

from __future__ import annotations

from datetime import datetime, date
from typing import Any

from core.agent import BaseAgent


class LegalAgent(BaseAgent):
    name = "legal"
    description = (
        "Tracks contract and compliance deadlines, identifies overdue and "
        "upcoming items, and provides administrative reminders."
    )

    SOON_DAYS = 14
    DEFAULT_LIMIT = 100
    MAX_TITLE_LENGTH = 200
    MAX_NOTES_LENGTH = 2000

    @staticmethod
    def _clean_text(value: Any, default: str = "") -> str:
        text = str(value or "").strip()
        return text or default

    @classmethod
    def _validate_date(cls, due_date: str) -> str | None:
        value = cls._clean_text(due_date)

        if not value:
            return None

        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            try:
                parsed_date = date.fromisoformat(value)
                return parsed_date.isoformat()
            except ValueError:
                return None

        # Preserve the original ISO value where possible, but normalize
        # plain datetime objects into a predictable string.
        return parsed.isoformat(sep=" ") if "T" in value else parsed.date().isoformat()

    @classmethod
    def _classify(cls, due_date: str):
        """Return status and days remaining relative to the current date."""
        try:
            due = datetime.fromisoformat(due_date).date()
        except ValueError:
            try:
                due = date.fromisoformat(due_date)
            except ValueError:
                return "INVALID DATE", None

        today = date.today()
        days = (due - today).days

        if days < 0:
            return "OVERDUE", days
        if days == 0:
            return "DUE TODAY", days
        if days <= cls.SOON_DAYS:
            return "SOON", days
        return "UPCOMING", days

    async def add_deadline(
        self,
        title: str,
        due_date: str,
        notes: str = "",
    ):
        """Add a contract/compliance deadline to the database."""
        clean_title = self._clean_text(title, "Untitled deadline")[:self.MAX_TITLE_LENGTH]
        clean_notes = self._clean_text(notes)[:self.MAX_NOTES_LENGTH]
        normalized_date = self._validate_date(due_date)

        if not normalized_date:
            await self.say(
                f"couldn't parse date '{due_date}' - use YYYY-MM-DD "
                "or an ISO date/time."
            )
            return {"ok": False, "error": "invalid date"}

        deadline_id = self.ctx.db.add_deadline(
            clean_title,
            normalized_date,
            clean_notes,
        )

        self.remember(
            "deadline_added",
            f"#{deadline_id} {clean_title} due {normalized_date}",
        )

        await self.say(
            f"deadline #{deadline_id} added: {clean_title} - "
            f"due {normalized_date}"
        )

        return {
            "ok": True,
            "id": deadline_id,
            "title": clean_title,
            "due_date": normalized_date,
            "notes": clean_notes,
        }

    async def mark_done(self, deadline_id: int):
        """Mark an existing deadline as completed."""
        try:
            deadline_id = int(deadline_id)
        except (TypeError, ValueError):
            await self.say("deadline ID must be a number.")
            return {"ok": False, "error": "invalid ID"}

        try:
            self.ctx.db.mark_deadline_done(deadline_id)
        except Exception as exc:
            await self.say(f"couldn't mark deadline #{deadline_id} done: {exc!r}")
            return {"ok": False, "error": repr(exc)}

        self.remember("deadline_completed", f"#{deadline_id}")
        await self.say(f"deadline #{deadline_id} marked done.")
        return {"ok": True, "id": deadline_id}

    async def list_upcoming(self, days_ahead: int | None = None):
        """
        List open deadlines and classify them as overdue, due today,
        soon, or upcoming.
        """
        try:
            rows = self.ctx.db.deadlines()
        except Exception as exc:
            await self.say(f"couldn't read deadlines: {exc!r}")
            return {"ok": False, "error": repr(exc)}

        if not rows:
            await self.say(
                'no open deadlines. Add one: '
                'deadline-add "Title | 2026-10-01"'
            )
            return {"ok": True, "count": 0, "rows": []}

        if days_ahead is not None:
            try:
                days_ahead = max(0, int(days_ahead))
            except (TypeError, ValueError):
                days_ahead = self.SOON_DAYS

        classified = []
        for row in rows[:self.DEFAULT_LIMIT]:
            due_date = str(row.get("due_date", ""))
            status, days = self._classify(due_date)

            if days_ahead is not None and days is not None:
                if days < 0:
                    # Always retain overdue items.
                    pass
                elif days > days_ahead:
                    continue

            classified.append(
                {
                    "id": row.get("id"),
                    "title": row.get("title", ""),
                    "due_date": due_date,
                    "notes": row.get("notes", ""),
                    "status": status,
                    "days_remaining": days,
                }
            )

        # Overdue first, then nearest deadline.
        classified.sort(
            key=lambda r: (
                r["days_remaining"] is None,
                r["days_remaining"] if r["days_remaining"] is not None else 10**9,
            )
        )

        lines = []
        for item in classified:
            days = item["days_remaining"]
            if days is None:
                timing = "DATE ERROR"
            elif days < 0:
                timing = f"OVERDUE by {-days} day(s)"
            elif days == 0:
                timing = "DUE TODAY"
            elif days <= self.SOON_DAYS:
                timing = f"SOON - {days} day(s)"
            else:
                timing = f"in {days} day(s)"

            lines.append(
                f"  #{item['id']} {str(item['title'])[:32]:<32} "
                f"due {item['due_date']} [{timing}]"
            )

        report = "OPEN DEADLINES"
        if days_ahead is not None:
            report += f" (next {days_ahead} days + overdue)"
        report += "\n" + ("\n".join(lines) if lines else "  none")

        await self.say(report)
        return {"ok": True, "count": len(classified), "rows": classified}

    async def overdue(self):
        """Show only overdue open deadlines."""
        result = await self.list_upcoming(days_ahead=0)

        if result.get("ok") and result.get("rows"):
            overdue = [
                row for row in result["rows"]
                if row.get("status") == "OVERDUE"
            ]
            if overdue:
                lines = "\n".join(
                    f"  #{r['id']} {r['title']} - overdue by "
                    f"{abs(r['days_remaining'])} day(s)"
                    for r in overdue
                )
                await self.say("OVERDUE DEADLINES\n" + lines)
            else:
                await self.say("no overdue deadlines.")
            result["rows"] = overdue
            result["count"] = len(overdue)

        return result

    async def due_soon(self, days: int = SOON_DAYS):
        """Show deadlines due within the specified number of days."""
        try:
            days = max(0, int(days))
        except (TypeError, ValueError):
            days = self.SOON_DAYS

        result = await self.list_upcoming(days_ahead=days)

        if result.get("ok"):
            result["rows"] = [
                row for row in result.get("rows", [])
                if row.get("status") in {"SOON", "DUE TODAY"}
            ]
            result["count"] = len(result["rows"])

        return result

    async def compliance_summary(self):
        """
        Provide a compact administrative summary.

        This is not a legal compliance assessment. It only summarizes
        recorded deadlines.
        """
        try:
            rows = self.ctx.db.deadlines()
        except Exception as exc:
            await self.say(f"couldn't read deadlines: {exc!r}")
            return {"ok": False, "error": repr(exc)}

        counts = {
            "overdue": 0,
            "due_today": 0,
            "soon": 0,
            "upcoming": 0,
            "invalid": 0,
        }

        for row in rows:
            status, _ = self._classify(str(row.get("due_date", "")))
            if status == "OVERDUE":
                counts["overdue"] += 1
            elif status == "DUE TODAY":
                counts["due_today"] += 1
            elif status == "SOON":
                counts["soon"] += 1
            elif status == "UPCOMING":
                counts["upcoming"] += 1
            else:
                counts["invalid"] += 1

        report = (
            "COMPLIANCE DEADLINE SUMMARY\n"
            f"Open deadlines: {len(rows)}\n"
            f"Overdue:        {counts['overdue']}\n"
            f"Due today:      {counts['due_today']}\n"
            f"Due soon:       {counts['soon']}\n"
            f"Later:          {counts['upcoming']}\n"
            f"Invalid dates:  {counts['invalid']}\n\n"
            "Note: this report tracks dates entered into the system; "
            "it is not legal advice or a determination of legal compliance."
        )

        await self.say(report)
        return {"ok": True, "total": len(rows), **counts}

    async def health_check(self):
        """Check whether the deadline database interface is readable."""
        try:
            rows = self.ctx.db.deadlines()
            await self.say(f"legal deadline database: OK ({len(rows)} open item(s))")
            return {"ok": True, "count": len(rows)}
        except Exception as exc:
            await self.say(f"legal deadline database: ERROR - {exc!r}")
            return {"ok": False, "error": repr(exc)}
