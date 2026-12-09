"""
Real lead/prospect pipeline. Your career-positioning notes mention using
prospecting tools (Vibe Prospecting, HubSpot) against Rwenzori House
tenant-concentration risk - this is the same idea in miniature and local:
a lightweight pipeline you can run without any of those accounts, and
swap for the real integration later without changing the interface
(add_lead / set_stage / list_leads).
"""
from __future__ import annotations

from core.agent import BaseAgent

STAGES = ("new", "contacted", "viewing", "offer", "closed", "lost")


class RealEstateAgent(BaseAgent):
    name, description = "realestate", "Tracks property leads/prospects through a simple pipeline."

    async def add_lead(self, name: str, contact: str, property_ref: str, notes: str = ""):
        """Add a new lead to the real estate pipeline."""
        name = name.strip()
        property_ref = property_ref.strip()

        if not name or not property_ref:
            await self.say("Error: Both lead 'name' and 'property_ref' are required.")
            return None

        try:
            lid = self.ctx.db.add_lead(name, contact.strip(), property_ref, "new", notes.strip())
            self.remember("lead_added", f"#{lid} {name} - {property_ref}")
            await self.say(f"Lead #{lid} added: {name} ({contact.strip() or 'no contact'}) - {property_ref} [new]")
            return lid
        except Exception as e:
            await self.say(f"Failed to add lead: {str(e)}")
            return None

    async def set_stage(self, lead_id: int, stage: str):
        """Update the pipeline stage for a specific lead."""
        stage = stage.strip().lower()
        if stage not in STAGES:
            await self.say(f"Unknown stage '{stage}'. Choose from: {', '.join(STAGES)}")
            return

        try:
            self.ctx.db.set_lead_stage(lead_id, stage)
            self.remember("lead_stage", f"#{lead_id} -> {stage}")
            await self.say(f"Lead #{lead_id} updated -> {stage}")
        except Exception as e:
            await self.say(f"Failed to update stage for lead #{lead_id}: {str(e)}")

    async def list_leads(self, stage_filter: str | None = None, include_closed: bool = False):
        """List active leads, or filter by specific stage / include closed ones."""
        try:
            rows = self.ctx.db.leads()
        except Exception as e:
            await self.say(f"Failed to retrieve leads from database: {str(e)}")
            return

        if not rows:
            await self.say("No leads yet. Add one using: lead-add \"Name | contact | property ref\"")
            return

        # Apply filtering
        stage_filter = stage_filter.strip().lower() if stage_filter else None
        if stage_filter:
            if stage_filter not in STAGES:
                await self.say(f"Unknown stage filter '{stage_filter}'. Choose from: {', '.join(STAGES)}")
                return
            filtered_rows = [r for r in rows if r["stage"] == stage_filter]
            title = f"LEAD PIPELINE (Stage: {stage_filter.upper()}, Total: {len(filtered_rows)})"
        elif include_closed:
            filtered_rows = rows
            title = f"LEAD PIPELINE (All Leads, Total: {len(filtered_rows)})"
        else:
            filtered_rows = [r for r in rows if r["stage"] not in ("closed", "lost")]
            title = f"LEAD PIPELINE ({len(filtered_rows)} active)"

        if not filtered_rows:
            await self.say(f"{title}\n  (none found)")
            return

        out = "\n".join(
            f"  #{r['id']} {r['name']:<18} {r['property_ref']:<20} [{r['stage']}]" for r in filtered_rows
        )
        await self.say(f"{title}\n{out}")
