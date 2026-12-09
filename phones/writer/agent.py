"""
Writer: drafts short WhatsApp/SMS messages from your templates. A connected model may lightly personalise a
draft, but only if the result still passes the pre-send check and keeps the offer. See README.md next to this file.
"""
from __future__ import annotations

import re
import time

from core.agent import BaseAgent
from phones import common as c
from phones.appraiser.agent import offers
from phones.outbox.checks import SELLER_KINDS, limits, presend

FIRST_TOUCH = ("seller_first_touch", "seller_first_touch_imei")
FOLLOWABLE = FIRST_TOUCH + ("seller_followup", "buyer_offer", "buyer_followup")
_TAG = re.compile(r"\{(\w+)\}")


def render(template: str, values: dict) -> str:
    """Fill {tags}. A tag with no value is left as-is, so the pre-send check catches it instead of it being sent blank."""
    text = _TAG.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r" ([,.?!])", r"\1", text).strip()


def buyer_price(stock: dict, request: dict | None, cfg) -> float:
    """What we ask a buyer: their budget, but never more than the phone's expected resale."""
    resale = float(stock.get("est_resale") or 0)
    budget = float((request or {}).get("max_budget") or 0)
    price = min(budget, resale) if budget and resale else (budget or resale)
    return c.round_to(price, int(c.settings(cfg).get("round_to_ugx", 5000)))


class WriterAgent(BaseAgent):
    name, description = "writer", "Drafts short WhatsApp/SMS messages from your templates (a model may lightly personalise them)."

    # ---------------------------------------------------------------- building blocks
    def template(self, kind: str) -> str | None:
        p = c.path(self.ctx.cfg, "writer", "templates", f"{kind}.txt")
        try:
            return p.read_text(encoding="utf-8").strip()
        except OSError:
            return None

    def values(self, prospect: dict, stock: dict | None = None, offer: float | None = None, price: float | None = None) -> dict:
        cfg = self.ctx.cfg
        st = c.settings(cfg)
        grades = c.load_json(c.path(cfg, "appraiser", "data", "condition_grades.json"), {}) or {}
        name = (prospect.get("name") or "").strip()
        words = name.split()
        who = name if len(words) >= 3 else (words[0] if words else "there")
        v = {"seller_name": who, "buyer_name": who, "my_name": st.get("my_name") or "",
             "area": (st.get("pickup_areas") or ["Kampala"])[0]}
        if stock:
            v["model"] = stock.get("model_name") or stock.get("model_id") or "phone"
            v["storage"] = f"{stock['storage_gb']}GB" if stock.get("storage_gb") else ""
            v["cond"] = grades.get("display", {}).get(stock.get("cond", ""), "used")
        if offer is not None:
            v["offer"] = c.fmt_ugx(offer)
        if price is not None:
            v["price"] = c.fmt_ugx(price)
        return v

    async def compose(self, kind: str, prospect_id: int, stock_id: int | None = None, request_id: int | None = None,
                      offer: float | None = None, price: float | None = None) -> int | None:
        """Render a template, check it, queue it as a draft. Returns the message id, or None if it could not be made."""
        db, cfg = self.ctx.db, self.ctx.cfg
        prospect = db.ph_prospect(prospect_id)
        stock = db.ph_stock(stock_id) if stock_id else None
        tpl = self.template(kind)
        if not prospect or tpl is None:
            await self.say(f"cannot draft {kind}: " + ("no such prospect" if not prospect else "template missing"))
            return None
        body = render(tpl, self.values(prospect, stock, offer, price))
        body = await self._polish(kind, body, offer, price, stock)
        msg = {"prospect_id": prospect_id, "stock_id": stock_id, "kind": kind, "body": body}
        problems, _ = presend(cfg, db, msg)
        if problems:
            self.remember("draft_unusable", f"{kind} for #{prospect_id}: {'; '.join(problems)}")
            await self.say(f"{kind} for #{prospect_id} not queued: {'; '.join(problems)}")
            return None
        return db.ph_add_msg(prospect_id=prospect_id, stock_id=stock_id, request_id=request_id, direction="out",
                             kind=kind, body=body, status="draft")

    async def _polish(self, kind, text, offer, price, stock) -> str:
        """Optional model pass. Rejected (and the template used) if it breaks any rule or drops a key fact."""
        if not self.ctx.cfg.has_llm:
            return text
        voice = ""
        try:
            voice = c.path(self.ctx.cfg, "writer", "data", "voice.md").read_text(encoding="utf-8")
        except OSError:
            pass
        reply = await self._ask(
            "You lightly personalise short WhatsApp messages for a phone broker in Kampala. Follow this voice guide:\n"
            + voice + "\nReturn only the message text.",
            f"Rewrite this slightly warmer but keep every number, name and fact exactly. No links.\n\n{text}", 0.4)
        if not reply:
            return text
        reply = reply.strip().strip('"')
        needs = [x for x in (c.fmt_ugx(offer) if offer is not None else "", c.fmt_ugx(price) if price is not None else "",
                             (stock or {}).get("model_name", "")) if x]
        miss = [x for x in needs if x.lower() not in reply.lower()]
        problems, _ = presend(self.ctx.cfg, self.ctx.db, {"prospect_id": None, "kind": kind, "body": reply}, reply)
        reasons = [p for p in problems if p != "no such recipient in the database"]
        if miss:
            reasons.append("dropped " + ", ".join(miss))
        if len(reply) > int(limits(self.ctx.cfg)["max_chars"]):
            reasons.append("too long")
        if reasons:
            self.remember("polish_rejected", f"{kind}: {'; '.join(reasons)}")
            return text
        return reply

    # ---------------------------------------------------------------- commands
    async def draft(self, stock_id: int | None = None, quiet: bool = False) -> dict:
        db = self.ctx.db
        res = {"drafted": 0, "needs_you": 0, "skipped": 0, "followups": 0}
        if stock_id is not None:
            rec = db.ph_stock(stock_id)
            if not rec:
                await self.say(f"no phone #{stock_id}.")
                return res
            rows = [rec]
        else:
            rows = sorted(db.ph_stock_list(stage="checked"), key=lambda r: r["id"])
        for rec in rows:
            made = await self._draft_first_touch(rec, explicit=stock_id is not None)
            res[made] += 1
        if stock_id is None:
            res["followups"] = await self.draft_followups()
        if not rows and not res["followups"]:
            if not quiet:
                await self.say("nothing to draft (no checked phones).")
            return res
        if quiet and not res["drafted"] and not res["followups"]:
            return res
        await self.say(f"drafted {res['drafted']} message(s)"
                       + (f", {res['followups']} follow-up(s)" if res["followups"] else "")
                       + (f"; {res['needs_you']} phone(s) need your decision (risky)" if res["needs_you"] else "")
                       + (f"; {res['skipped']} skipped" if res["skipped"] else "")
                       + ("\n  next: ph-review" if res["drafted"] or res["followups"] else ""))
        return res

    async def _draft_first_touch(self, rec: dict, explicit: bool) -> str:
        db = self.ctx.db
        if rec["chk"] == "risky":
            return "needs_you"
        if rec["chk"] not in ("verified", "guess") or rec["verdict"] not in ("buy", "negotiate"):
            return "skipped"
        p = db.ph_prospect(rec["prospect_id"]) if rec["prospect_id"] else None
        if not p or not p["contact"] or p["optout"]:
            return "skipped"
        mine = [m for m in db.ph_msgs(direction="out") if m["stock_id"] == rec["id"] and m["kind"] in FIRST_TOUCH]
        if mine and (not explicit or any(m["status"] != "rejected" for m in mine)):
            return "skipped"
        o = offers(rec, self.ctx.cfg)
        offer = min(o["open"], rec["asking"]) if rec["asking"] else o["open"]
        kind = "seller_first_touch" if rec["chk"] == "verified" else "seller_first_touch_imei"
        mid = await self.compose(kind, p["id"], rec["id"], offer=offer)
        return "drafted" if mid else "skipped"

    async def draft_followups(self) -> int:
        db, cfg = self.ctx.db, self.ctx.cfg
        lim = limits(cfg)
        now = time.time()
        made = 0
        allm = db.ph_msgs(limit=100000)
        by_prospect: dict[int, list] = {}
        for m in allm:
            by_prospect.setdefault(m["prospect_id"], []).append(m)
        for pid, ms in by_prospect.items():
            p = db.ph_prospect(pid)
            if not p or p["optout"]:
                continue
            threads: dict = {}
            for m in ms:
                if m["direction"] == "out":
                    threads.setdefault((m["stock_id"], m["request_id"]), []).append(m)
            for (sid, rid), outs in threads.items():
                last = outs[-1]
                if last["status"] != "sent" or last["kind"] not in FOLLOWABLE:
                    continue
                if any(m["direction"] == "in" and m["created_at"] > last["sent_at"] for m in ms):
                    continue
                if now - last["sent_at"] < float(lim["min_hours_between_followups"]) * 3600:
                    continue
                if sum(1 for m in outs if m["kind"].endswith("_followup")) >= int(lim["max_followups_per_prospect"]):
                    continue
                stock = db.ph_stock(sid) if sid else None
                if last["kind"] in SELLER_KINDS or last["kind"] in FIRST_TOUCH:
                    if not stock or stock["stage"] != "contacted":
                        continue
                    o = offers(stock, cfg)
                    offer = min(o["open"], stock["asking"]) if stock["asking"] else o["open"]
                    mid = await self.compose("seller_followup", pid, sid, offer=offer)
                else:
                    req = db.ph_request(rid) if rid else None
                    if not stock or not req or req["status"] not in ("open", "matched"):
                        continue
                    mid = await self.compose("buyer_followup", pid, sid, rid, price=buyer_price(stock, req, cfg))
                made += 1 if mid else 0
        return made
