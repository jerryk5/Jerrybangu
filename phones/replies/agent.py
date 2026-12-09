"""
Replies: reads what sellers and buyers send back (you paste it with ph-reply), works out what it means with plain
keyword rules - no model - and acts inside your limits. Anything it cannot answer from the record goes to you.
See README.md next to this file.
"""
from __future__ import annotations

import re

from core.agent import BaseAgent
from phones import common as c
from phones.appraiser.agent import offers
from phones.writer.agent import buyer_price

LIVE_STAGES = ("found", "appraised", "checked", "contacted", "negotiating", "dropped")


def _norm(t: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", (t or "").lower()).split())


def _has(text_norm: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(_norm(phrase)) + r"(?![a-z0-9])", text_norm) is not None


class RepliesAgent(BaseAgent):
    name, description = "replies", "Reads replies (STOP, IMEI, price talk), acts within your limits and hands the rest to you."

    # ---------------------------------------------------------------- reading
    def classify(self, text: str) -> dict:
        rules = c.load_json(c.path(self.ctx.cfg, "replies", "data", "intents.json"), {}) or {}
        raw = (text or "")[:2000]
        n = _norm(raw)
        usd = float(c.settings(self.ctx.cfg).get("usd_to_ugx", 3700))
        prices = c.parse_prices(c.strip_ids(raw), usd)
        out = {"intent": "unclear", "price": prices[0] if prices else 0.0, "imei": c.find_imei(raw)}
        if n in {_norm(x) for x in rules.get("optout_exact", [])} or any(_has(n, x) for x in rules.get("optout_phrases", [])):
            out["intent"] = "opt_out"
        elif any(_has(n, x) for x in rules.get("auto_reply", [])):
            out["intent"] = "auto_reply"
        elif any(_has(n, x) for x in rules.get("not_interested", [])):
            out["intent"] = "not_interested"
        elif out["imei"]:
            out["intent"] = "imei_given"
        elif any(_has(n, x) for x in rules.get("objection", [])):
            out["intent"] = "objection"
        elif prices:
            out["intent"] = "price_quote"
        elif "?" in raw:                      # anything asked as a question goes to you before any keyword can trigger a reply
            out["intent"] = "question"
        elif any(_has(n, x) for x in rules.get("interested", [])):
            out["intent"] = "interested"
        elif n.split() and n.split()[0] in {w for w in rules.get("question", []) if w != "?"}:
            out["intent"] = "question"
        return out

    # ---------------------------------------------------------------- commands
    async def handle(self, prospect_id: int, text: str) -> dict | None:
        db = self.ctx.db
        if not db.ph_prospect(prospect_id):
            await self.say(f"no prospect #{prospect_id}.")
            return None
        _, stock, req = self._context(prospect_id)
        mid = db.ph_add_msg(prospect_id=prospect_id, stock_id=stock["id"] if stock else None,
                            request_id=req["id"] if req else None, direction="in", kind="reply",
                            body=(text or "")[:2000], status="received")
        return await self._process(mid)

    async def process_pending(self) -> int:
        n = 0
        for m in self.ctx.db.ph_msgs(status="received", direction="in"):
            await self._process(m["id"])
            n += 1
        return n

    # ---------------------------------------------------------------- context
    def _context(self, pid: int):
        db = self.ctx.db
        p = db.ph_prospect(pid)
        stock = req = None
        for m in reversed([m for m in db.ph_msgs(direction="out", prospect_id=pid) if m["status"] != "rejected"]):
            if m["stock_id"] or m["request_id"]:
                stock = db.ph_stock(m["stock_id"]) if m["stock_id"] else None
                req = db.ph_request(m["request_id"]) if m["request_id"] else None
                break
        if stock is None and req is None:
            if p["role"] == "buyer":
                mine = [r for r in db.ph_requests() if r["prospect_id"] == pid]
                req = mine[0] if mine else None
            else:
                rows = db.ph_stock_for_prospect(pid)
                stock = rows[-1] if rows else None
        return p, stock, req

    def _last_offer(self, stock: dict) -> float:
        best = 0.0
        for m in self.ctx.db.ph_msgs(direction="out"):
            if m["stock_id"] == stock["id"] and m["status"] != "rejected" and m["kind"].startswith("seller_") \
                    and m["kind"] not in ("seller_close", "seller_need_imei"):
                pr = c.parse_prices(c.strip_ids(m["body"]))
                if pr:
                    best = max(best, pr[0])
        return best or offers(stock, self.ctx.cfg)["open"]

    # ---------------------------------------------------------------- acting
    async def _process(self, mid: int) -> dict:
        db = self.ctx.db
        m = db.ph_msg(mid)
        pid = m["prospect_id"]
        p, stock, req = self._context(pid)
        cls = self.classify(m["body"])
        db.ph_update_msg(mid, intent=cls["intent"])
        who = f"{p['name'] or 'unnamed'} {p['contact']}"
        await self.say(f"reply from {who}: {m['body'][:90]!r} -> {cls['intent'].upper()}")

        status, note = "handled", ""
        intent = cls["intent"]
        if intent == "opt_out":
            note = await self._opt_out(p)
        elif intent == "auto_reply":
            note = "set aside, nothing drafted"
        elif intent == "not_interested":
            note = await self._drop(p, stock, req)
        elif p["role"] == "buyer":
            status, note = await self._buyer(p, stock, req, cls)
        else:
            status, note = await self._seller(p, stock, cls, m["body"])
        db.ph_update_msg(mid, status=status)
        if status == "handled":                          # a newer answer closes their older 'needs you' notes
            for old in db.ph_msgs(status="needs_you", direction="in", prospect_id=pid):
                db.ph_update_msg(old["id"], status="handled")
        await self.say(f"  {'NEEDS YOU: ' if status == 'needs_you' else '-> '}{note}")
        self.remember("reply", f"{intent} from #{pid}: {note}")
        await self.publish("phones.reply", intent, {"prospect_id": pid, "intent": intent, "status": status})
        return {"intent": intent, "status": status, "note": note, "message_id": mid}

    async def _opt_out(self, p: dict) -> str:
        db = self.ctx.db
        db.ph_update_prospect(p["id"], optout=1)
        n = await self.ctx.agents["outbox"].cancel_for_prospect(p["id"], "they said STOP")
        for s in db.ph_stock_for_prospect(p["id"]):
            if s["stage"] in LIVE_STAGES:
                db.ph_update_stock(s["id"], stage="dropped")
        for r in db.ph_requests():
            if r["prospect_id"] == p["id"] and r["status"] in ("open", "matched"):
                db.ph_update_request(r["id"], status="closed")
        return f"opted out, {n} queued message(s) cancelled, no reply will be sent"

    async def _drop(self, p, stock, req) -> str:
        db = self.ctx.db
        n = await self.ctx.agents["outbox"].cancel_for_prospect(p["id"], "they are not interested")
        if p["role"] == "buyer" and req:
            db.ph_update_request(req["id"], status="closed")
            return f"request #{req['id']} closed, {n} queued message(s) cancelled"
        if stock:
            db.ph_update_stock(stock["id"], stage="dropped")
            return f"phone #{stock['id']} dropped, {n} queued message(s) cancelled"
        return "noted, nothing to drop"

    async def _seller(self, p, stock, cls, text):
        db, cfg = self.ctx.db, self.ctx.cfg
        if not stock:
            return "needs_you", "no phone on record for this seller; read it and answer yourself"
        intent, writer = cls["intent"], self.ctx.agents["writer"]
        sid = stock["id"]

        if intent == "imei_given":
            fields = {"imei": cls["imei"]}
            batt = c.parse_battery(text)
            if batt:
                fields["battery_pct"] = batt
            db.ph_update_stock(sid, **fields)
            await self.ctx.agents["appraiser"].appraise(sid)
            await self.ctx.agents["verifier"].verify(sid)
            rec = db.ph_stock(sid)
            if rec["chk"] != "verified":
                return "needs_you", f"IMEI saved but the phone is now '{rec['chk']}': {rec['notes'] or 'see ph-stock'}"
            mid = await writer.compose("seller_meet", p["id"], sid, offer=self._last_offer(rec))
            return "handled", "IMEI saved, phone verified" + (f", meet-up draft #{mid} queued" if mid else ", but the draft could not be queued")

        walk = float(stock["walk_away"] or 0)
        if not walk:
            return "needs_you", "no price reference for this phone yet (ph-price), so I cannot negotiate for you"
        step = int(c.settings(cfg).get("round_to_ugx", 5000))
        last = self._last_offer(stock)

        if intent in ("price_quote", "objection"):
            quote = cls["price"]
            if quote and quote <= walk:
                if stock["chk"] != "verified":
                    mid = await writer.compose("seller_need_imei", p["id"], sid)
                    return "handled", f"{c.fmt_ugx(quote)} is within your limit ({c.fmt_ugx(walk)}); IMEI first" + (f", draft #{mid} queued" if mid else "")
                db.ph_update_stock(sid, asking=quote, stage="negotiating")
                mid = await writer.compose("seller_meet", p["id"], sid, offer=quote)
                return "handled", f"{c.fmt_ugx(quote)} is within your walk-away of {c.fmt_ugx(walk)}: meet-up draft" + (f" #{mid}" if mid else " not queued")
            if last >= walk:
                db.ph_update_stock(sid, stage="dropped")
                mid = await writer.compose("seller_close", p["id"], sid)
                return "handled", f"already at your walk-away ({c.fmt_ugx(walk)}): polite close" + (f" drafted (#{mid})" if mid else " not queued")
            nxt = c.round_to(last + (walk - last) / 2, step)
            nxt = walk if (walk - nxt < step or nxt <= last) else min(nxt, walk)
            db.ph_update_stock(sid, stage="negotiating")
            mid = await writer.compose("seller_counter", p["id"], sid, offer=nxt)
            return "handled", f"counter at {c.fmt_ugx(nxt)} (limit {c.fmt_ugx(walk)})" + (f", draft #{mid} queued" if mid else " not queued")

        if intent == "interested":
            if stock["chk"] != "verified":
                mid = await writer.compose("seller_need_imei", p["id"], sid)
                return "handled", "interested, but the phone is not verified yet: asking for the IMEI" + (f" (draft #{mid})" if mid else "")
            db.ph_update_stock(sid, stage="negotiating")
            mid = await writer.compose("seller_meet", p["id"], sid, offer=last)
            return "handled", f"meet-up draft at {c.fmt_ugx(last)}" + (f" queued (#{mid})" if mid else " not queued")

        return "needs_you", f"{intent}: read it and answer yourself"

    async def _buyer(self, p, stock, req, cls):
        db, cfg = self.ctx.db, self.ctx.cfg
        intent = cls["intent"]
        if not (stock and req):
            return "needs_you", "no matched phone on record for this buyer"
        price = buyer_price(stock, req, cfg)
        if intent == "interested":
            db.ph_update_request(req["id"], status="matched")
            mid = await self.ctx.agents["writer"].compose("buyer_meet", p["id"], stock["id"], req["id"], price=price)
            return "handled", f"meet-up draft at {c.fmt_ugx(price)}" + (f" queued (#{mid})" if mid else " not queued")
        if intent in ("price_quote", "objection") and cls["price"]:
            st = c.settings(cfg)
            cost = min(stock["asking"], stock["walk_away"]) if stock["asking"] and stock["walk_away"] else (stock["asking"] or stock["fair_buy"])
            floor = c.round_to(cost + float(st.get("overhead_ugx", 15000)) + cost * float(st.get("min_margin_pct", 8)) / 100,
                               int(st.get("round_to_ugx", 5000)))
            if cls["price"] >= floor:
                mid = await self.ctx.agents["writer"].compose("buyer_meet", p["id"], stock["id"], req["id"], price=cls["price"])
                return "handled", f"{c.fmt_ugx(cls['price'])} clears your floor of {c.fmt_ugx(floor)}: meet-up draft" + (f" (#{mid})" if mid else " not queued")
            return "needs_you", f"buyer offers {c.fmt_ugx(cls['price'])}; your floor is {c.fmt_ugx(floor)}. Your call."
        return "needs_you", f"{intent}: read it and answer yourself"
