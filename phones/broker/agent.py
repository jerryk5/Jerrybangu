"""
Broker: the heartbeat of the phone-brokering vertical. One cycle = tidy up (read the inbox, price, check),
then do the single most useful next thing, chosen from plain counts - never by asking a model.
See README.md next to this file.
"""
from __future__ import annotations

from core.agent import BaseAgent
from phones import common as c

DEFAULT_ORDER = ["handle_replies", "send_approved", "review_drafts", "write_drafts", "match_demand"]


class BrokerAgent(BaseAgent):
    name, description = "broker", "Phone-brokering heartbeat: decides what most needs doing next, from plain counts, and does it."

    def __init__(self, ctx):
        super().__init__(ctx)
        mins = int(getattr(ctx.cfg, "phones_heartbeat_min", 0) or 0)
        self.interval = mins * 60 if mins > 0 else None     # 0 = manual only (ph-run)
        self._busy = False

    async def tick(self) -> None:
        await self.cycle()

    # ---------------------------------------------------------------- one cycle
    def _order(self) -> list[str]:
        data = c.load_json(c.path(self.ctx.cfg, "broker", "data", "priorities.json"), {}) or {}
        order = [x for x in data.get("order", DEFAULT_ORDER) if x in DEFAULT_ORDER]
        return order or DEFAULT_ORDER

    async def cycle(self) -> dict:
        if self._busy:                                       # the hub's ticker never waits for the last tick
            await self.say("a cycle is already running (waiting on you, probably: see `pending`).")
            return {"decision": "busy", "detail": ""}
        self._busy = True
        try:
            return await self._cycle()
        finally:
            self._busy = False

    async def _cycle(self) -> dict:
        db, A = self.ctx.db, self.ctx.agents

        # housekeeping rides along on every cycle: it is free and never contacts anyone
        await A["scout"].ingest_inbox(quiet_if_empty=True)
        if db.ph_stock_list(stage="found"):
            await A["appraiser"].appraise()
        if db.ph_stock_list(stage="appraised"):
            await A["verifier"].verify()

        actions = {
            "handle_replies": self._do_replies, "send_approved": self._do_send, "review_drafts": self._do_review,
            "write_drafts": self._do_write, "match_demand": self._do_match,
        }
        decision, detail = "idle", "nothing waiting"
        for name in self._order():
            progressed, info = await actions[name]()
            if progressed:
                decision, detail = name, info
                break

        f = db.ph_funnel()
        attention = []
        if f["needs_you"]:
            attention.append("1 reply needs you" if f["needs_you"] == 1 else f"{f['needs_you']} replies need you")
        if f["risky"]:
            attention.append(f"{f['risky']} risky phone(s) need your decision")
        if A["outbox"].is_paused():
            attention.append("sending is PAUSED")
        await self.say(f"cycle: {decision} ({detail})" + (f"\n  needs you: {'; '.join(attention)}" if attention else ""))
        self.remember("cycle", f"{decision}: {detail}")
        if decision != "idle":
            await self.publish("phones.cycle", decision, {"decision": decision, "detail": detail})
        return {"decision": decision, "detail": detail}

    async def run_until_idle(self, max_cycles: int = 12) -> list[dict]:
        done = []
        for _ in range(max_cycles):
            r = await self.cycle()
            done.append(r)
            if r["decision"] in ("idle", "busy"):
                break
        return done

    # ---------------------------------------------------------------- the actions (each returns progressed?, detail)
    async def _do_replies(self):
        n = await self.ctx.agents["replies"].process_pending()
        return n > 0, f"{n} repl{'y' if n == 1 else 'ies'} handled"

    async def _do_send(self):
        ob, db = self.ctx.agents["outbox"], self.ctx.db
        if not db.ph_msgs(status="approved", direction="out") or ob.is_paused():
            return False, ""
        r = await ob.send()
        n = r["sent"] + r["ready"] + r["rejected"]
        return n > 0, f"{r['sent']} sent, {r['ready']} ready to tap, {r['rejected']} rejected at send time"

    async def _do_review(self):
        if not self.ctx.db.ph_msgs(status="draft", direction="out"):
            return False, ""
        r = await self.ctx.agents["outbox"].review()
        n = r["approved"] + r["rejected"]
        return n > 0, f"{r['approved']} approved, {r['rejected']} rejected"

    async def _do_write(self):
        r = await self.ctx.agents["writer"].draft(quiet=True)
        n = r["drafted"] + r["followups"]
        return n > 0, f"{r['drafted']} first message(s), {r['followups']} follow-up(s) drafted"

    async def _do_match(self):
        if not self.ctx.db.ph_requests("open"):
            return False, ""
        m = await self.ctx.agents["dealdesk"].match(quiet=True)
        return len(m) > 0, f"{len(m)} buyer match(es)"

    # ---------------------------------------------------------------- demo
    async def demo(self):
        from phones.broker.demo import run_demo
        await run_demo(self.ctx)
