"""
Real listing tracker - a generic marketplace pipeline (eBay/Facebook
Marketplace/etc., per your setup guide's Tier 3 table). No API keys
required for the tracker itself; wire a real marketplace API into
publish() later without changing add_listing / list_listings.
"""
from __future__ import annotations

from core.agent import BaseAgent


class SalesAgent(BaseAgent):
    name, description = "sales", "Tracks marketplace listings and their status."

    async def add_listing(self, item: str, price: float, platform: str):
        lid = self.ctx.db.add_listing(item, price, platform)
        self.remember("listing_added", f"#{lid} {item} - ${price:,.2f} on {platform}")
        await self.say(f"listing #{lid} added: {item} - ${price:,.2f} on {platform} [active]")
        return lid

    async def set_status(self, listing_id: int, status: str):
        self.ctx.db.set_listing_status(listing_id, status.strip().lower())
        await self.say(f"listing #{listing_id} -> {status}")

    async def list_listings(self):
        rows = self.ctx.db.listings()
        if not rows:
            await self.say("no listings yet. Add one: listing-add \"Item | 250 | Platform\"")
            return
        active = [r for r in rows if r["status"] == "active"]
        out = "\n".join(f"  #{r['id']} {r['item']:<20} ${r['price']:,.2f}  ({r['platform']})" for r in active)
        await self.say(f"ACTIVE LISTINGS ({len(active)})\n{out or '  (none active)'}")
