"""
Deal desk: buyer requests, matching, deals, real profit into the finance ledger, and the funnel numbers.
See README.md next to this file.
"""
from __future__ import annotations

from core.agent import BaseAgent
from phones import common as c
from phones.appraiser.agent import offers
from phones.writer.agent import buyer_price

TERMINAL = ("closed", "fell_through")
ACTIVE_STOCK = ("checked", "contacted", "negotiating", "bought", "listed")


class DealDeskAgent(BaseAgent):
    name, description = "dealdesk", "Buyer requests, matching, deals, profit into the ledger, and funnel numbers."

    def _stages(self) -> list[str]:
        d = c.load_json(c.path(self.ctx.cfg, "dealdesk", "data", "deal_stages.json"), {}) or {}
        return d.get("stages") or ["negotiating", "agreed", "paid", "handed_over", "closed"]

    # ---------------------------------------------------------------- buyers
    async def want(self, name: str, contact: str, wanted: str, budget: str = "") -> int | None:
        db, cfg = self.ctx.db, self.ctx.cfg
        number = c.norm_contact(contact)
        if not number:
            await self.say(f"'{contact}' is not a phone number. Usage: ph-want \"Name | 0752000777 | iphone 12 128 | 1.5m\"")
            return None
        ix = c.ModelIndex(cfg)
        model_id = ix.find(wanted)
        prices = c.parse_prices(c.strip_ids(budget or wanted), float(c.settings(cfg).get("usd_to_ugx", 3700)))
        pid = db.ph_upsert_prospect("buyer", c.line(name), number, "", "manual")
        rid = db.ph_add_request(prospect_id=pid, model_id=model_id, wanted_text=c.line(wanted)[:200],
                                storage_gb=ix.storage(wanted), max_budget=max(prices) if prices else 0.0)
        r = db.ph_request(rid)
        self.remember("want", f"request #{rid}: {wanted} for {name}")
        await self.say(f"request #{rid}: {name or 'buyer'} wants {ix.name(model_id) or wanted}"
                       f"{' ' + str(r['storage_gb']) + 'GB' if r['storage_gb'] else ''}, budget "
                       f"{c.fmt_ugx(r['max_budget']) if r['max_budget'] else 'not stated'}"
                       + ("" if model_id else "  (model not recognised: it will not auto-match; add it to shared/models.json)")
                       + "\n  next: ph-match")
        return rid

    async def match(self, queue_drafts: bool = True, quiet: bool = False) -> list[dict]:
        db, cfg = self.ctx.db, self.ctx.cfg
        st = c.settings(cfg)
        overhead, min_pct = float(st.get("overhead_ugx", 15000)), float(st.get("min_margin_pct", 8))
        reqs = sorted(db.ph_requests("open"), key=lambda r: r["id"])
        taken = {d["stock_id"] for d in db.ph_deals() if d["stage"] not in TERMINAL}
        out = []
        if not reqs:
            if not quiet:
                await self.say("no open buyer requests. Add one: ph-want \"Name | contact | iphone 12 128 | 1.5m\"")
            return out
        for rq in reqs:
            if not rq["model_id"]:
                continue
            best = None
            for s in db.ph_stock_list(chk="verified"):
                if s["model_id"] != rq["model_id"] or s["stage"] not in ACTIVE_STOCK or s["id"] in taken:
                    continue
                if rq["storage_gb"] and s["storage_gb"] < rq["storage_gb"]:
                    continue
                o = offers(s, cfg)
                cost = min(s["asking"], o["walk_away"]) if s["asking"] and o["walk_away"] else (s["asking"] or o["open"])
                price = buyer_price(s, rq, cfg)
                if not cost or not price:
                    continue
                margin = price - cost - overhead
                if margin < price * min_pct / 100:
                    continue
                if best is None or margin > best["margin"]:
                    best = {"request": rq, "stock": s, "price": price, "cost": cost, "margin": margin}
            if not best:
                continue
            out.append(best)
            s, price = best["stock"], best["price"]
            line = (f"request #{rq['id']} <- phone #{s['id']} {s['model_name']} {s['storage_gb']}GB: sell {c.fmt_ugx(price)}, "
                    f"cost about {c.fmt_ugx(best['cost'])}, margin about {c.fmt_ugx(best['margin'])}")
            have = [m for m in db.ph_msgs(direction="out") if m["request_id"] == rq["id"] and m["stock_id"] == s["id"]
                    and m["kind"] == "buyer_offer" and m["status"] != "rejected"]
            if queue_drafts and not have:
                p = db.ph_prospect(rq["prospect_id"])
                if p and not p["optout"]:
                    mid = await self.ctx.agents["writer"].compose("buyer_offer", p["id"], s["id"], rq["id"], price=price)
                    line += f"  -> offer draft #{mid} queued" if mid else "  -> offer not queued"
            db.ph_update_request(rq["id"], status="matched")
            await self.say(line)
        if not out:
            if not quiet:
                await self.say("no matches: need a verified phone of the right model whose margin fits the buyer's budget.")
        else:
            await self.say("  next: ph-review")
        return out

    # ---------------------------------------------------------------- deals
    def _sheet(self, deal_id: int) -> str:
        db = self.ctx.db
        d = db.ph_deal(deal_id)
        s = db.ph_stock(d["stock_id"]) or {}
        seller = db.ph_prospect(d["seller_id"]) if d["seller_id"] else None
        buyer = db.ph_prospect(d["buyer_id"]) if d["buyer_id"] else None
        try:
            checklist = c.path(self.ctx.cfg, "dealdesk", "data", "meeting_checklist.md").read_text(encoding="utf-8")
        except OSError:
            checklist = ""
        return (f"# Deal #{deal_id}\n\n"
                f"- Phone: #{s.get('id')} {s.get('model_name', '')} {s.get('storage_gb', '')}GB ({s.get('cond', '')}), IMEI {s.get('imei') or 'not given'}\n"
                f"- Seller: {(seller or {}).get('name') or '-'} {(seller or {}).get('contact', '')}\n"
                f"- Buyer: {(buyer or {}).get('name') or '-'} {(buyer or {}).get('contact', '')}\n"
                f"- Stage: {d['stage']}\n"
                f"- Buy: {c.fmt_ugx(d['buy_price']) if d['buy_price'] else '-'}   Sell: {c.fmt_ugx(d['sell_price']) if d['sell_price'] else '-'}   "
                f"Costs: {c.fmt_ugx(d['costs'])}   Profit: {c.fmt_ugx(d['profit']) if d['stage'] == 'closed' else '-'}\n\n"
                f"{checklist}")

    def _write_sheet(self, deal_id: int):
        d = c.path(self.ctx.cfg, "dealdesk", "deals")
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{deal_id}.md").write_text(self._sheet(deal_id), encoding="utf-8")

    async def open_deal(self, stock_id: int, request_id: int | None = None) -> int | None:
        db = self.ctx.db
        s = db.ph_stock(stock_id)
        if not s:
            await self.say(f"no phone #{stock_id}.")
            return None
        rq = db.ph_request(request_id) if request_id else None
        if request_id and not rq:
            await self.say(f"no request #{request_id}.")
            return None
        if any(d["stock_id"] == stock_id and d["stage"] not in TERMINAL for d in db.ph_deals()):
            await self.say(f"phone #{stock_id} already has a live deal (ph-deals).")
            return None
        did = db.ph_add_deal(stock_id=stock_id, request_id=request_id, seller_id=s["prospect_id"],
                             buyer_id=rq["prospect_id"] if rq else None, stage="negotiating")
        db.ph_update_stock(stock_id, stage="negotiating")
        if rq:
            db.ph_update_request(rq["id"], status="matched")
        self._write_sheet(did)
        await self.say(f"deal #{did} opened for phone #{stock_id}" + (f" and request #{request_id}" if rq else "")
                       + f". Sheet with the meet-up checklist: phones/dealdesk/deals/{did}.md")
        return did

    def _trust(self, pid: int | None, delta: int):
        if not pid:
            return
        p = self.ctx.db.ph_prospect(pid)
        if p:
            self.ctx.db.ph_update_prospect(pid, trust=max(0, min(100, int(p["trust"]) + delta)))

    async def set_stage(self, deal_id: int, stage: str) -> bool:
        db = self.ctx.db
        stage = stage.strip().lower()
        d = db.ph_deal(deal_id)
        if not d:
            await self.say(f"no deal #{deal_id}.")
            return False
        stages = self._stages()
        if d["stage"] in TERMINAL:
            await self.say(f"deal #{deal_id} is already {d['stage']}.")
            return False
        if stage == "closed":
            await self.say("to close a deal give the money: ph-deal-close <id> <buy> <sell> [costs]")
            return False
        if stage != "fell_through" and stage not in stages:
            await self.say(f"unknown stage '{stage}'. Use: {', '.join(stages[:-1])}, fell_through (or ph-deal-close).")
            return False
        if stage != "fell_through" and stages.index(stage) <= stages.index(d["stage"]):
            await self.say(f"deal #{deal_id} is already at '{d['stage']}'; stages only move forward.")
            return False
        db.ph_update_deal(deal_id, stage=stage)
        if stage == "fell_through":
            rules = c.load_json(c.path(self.ctx.cfg, "verifier", "data", "trust_rules.json"), {}) or {}
            self._trust(d["seller_id"], int(rules.get("trust_on_fell_through", -15)))
            if d["stock_id"]:
                db.ph_update_stock(d["stock_id"], stage="checked")
            if d["request_id"]:
                db.ph_update_request(d["request_id"], status="open")
        elif stage == "paid" and d["stock_id"]:
            db.ph_update_stock(d["stock_id"], stage="bought")
        self._write_sheet(deal_id)
        await self.say(f"deal #{deal_id} -> {stage}" + ("; seller trust lowered, phone back in stock" if stage == "fell_through" else ""))
        return True

    async def close(self, deal_id: int, buy: float, sell: float, costs: float = 0.0) -> bool:
        db = self.ctx.db
        d = db.ph_deal(deal_id)
        if not d:
            await self.say(f"no deal #{deal_id}.")
            return False
        if d["stage"] in TERMINAL:
            await self.say(f"deal #{deal_id} is already {d['stage']}.")
            return False
        if buy <= 0 or sell <= 0 or costs < 0:
            await self.say("buy and sell must be above zero and costs not negative. Usage: ph-deal-close <id> <buy> <sell> [costs]")
            return False
        profit = sell - buy - costs
        db.ph_update_deal(deal_id, buy_price=buy, sell_price=sell, costs=costs, profit=profit, stage="closed")
        s = db.ph_stock(d["stock_id"]) or {}
        if d["stock_id"]:
            db.ph_update_stock(d["stock_id"], stage="sold")
        if d["request_id"]:
            db.ph_update_request(d["request_id"], status="closed")
        rules = c.load_json(c.path(self.ctx.cfg, "verifier", "data", "trust_rules.json"), {}) or {}
        self._trust(d["seller_id"], int(rules.get("trust_on_closed_deal", 10)))
        label = f"[Phones] deal #{deal_id} {s.get('model_name', 'phone')} {s.get('storage_gb', '')}GB".replace("  ", " ").strip()
        db.add_txn(label, profit, "phones")
        self._write_sheet(deal_id)
        self.remember("deal_closed", f"#{deal_id} profit {profit:,.0f}")
        await self.say(f"deal #{deal_id} CLOSED. buy {c.fmt_ugx(buy)}, sell {c.fmt_ugx(sell)}, costs {c.fmt_ugx(costs)} -> "
                       f"{'profit' if profit >= 0 else 'LOSS'} {c.fmt_ugx(abs(profit))}. Logged to the ledger (category phones); seller trust raised.")
        await self.publish("phones.deal.closed", "closed", {"deal_id": deal_id, "profit": profit})
        return True

    # ---------------------------------------------------------------- views
    async def list_deals(self):
        rows = sorted(self.ctx.db.ph_deals(), key=lambda d: d["id"])
        if not rows:
            await self.say("no deals yet. Open one: ph-deal <stock_id> [request_id]")
            return
        lines = []
        for d in rows:
            s = self.ctx.db.ph_stock(d["stock_id"]) or {}
            lines.append(f"  #{d['id']} {s.get('model_name', '?')} {s.get('storage_gb', '')}GB [{d['stage']}]"
                         + (f"  {'profit' if d['profit'] >= 0 else 'LOSS'} {c.fmt_ugx(abs(d['profit']))}" if d["stage"] == "closed" else ""))
        await self.say("DEALS\n" + "\n".join(lines))

    async def list_stock(self, stage: str | None = None):
        db = self.ctx.db
        rows = sorted(db.ph_stock_list(stage=stage.strip().lower() if stage else None), key=lambda r: r["id"])
        if not rows:
            await self.say("no phones" + (f" at stage '{stage}'" if stage else "") + ". Add one: ph-found \"<listing text>\"")
            return
        lines = []
        for r in rows[:40]:
            p = db.ph_prospect(r["prospect_id"]) or {}
            lines.append(f"  #{r['id']} {r['model_name'] or '?'} {r['storage_gb'] or '?'}GB {r['cond'] or '-'} | ask "
                         f"{c.fmt_ugx(r['asking']) if r['asking'] else 'n/a'} fair {c.fmt_ugx(r['fair_buy']) if r['fair_buy'] else 'n/a'} | "
                         f"{(r['verdict'] or '-').upper()} / {(r['chk'] or '-').upper()} | {r['stage']} | {p.get('name') or 'unnamed'}")
        await self.say(f"PHONES ({len(rows)})\n" + "\n".join(lines) + ("\n  ... and more" if len(rows) > 40 else ""))

    async def numbers(self):
        f = self.ctx.db.ph_funnel()

        def pct(a, b):
            return f"{round(100 * a / b)}%" if b else "-"
        steps = [("found", f["found"], None), ("appraised", f["appraised"], f["found"]), ("checked", f["checked"], f["appraised"]),
                 ("clean (verified/guess)", f["clean"], f["checked"]), ("sellers contacted", f["contacted"], f["clean"]),
                 ("replied", f["replied"], f["contacted"]), ("deals opened", f["deals"], f["replied"]), ("closed", f["closed"], f["deals"])]
        lines = [f"  {name:<24}{n:>5}" + (f"   ({pct(n, prev)} of previous step)" if prev is not None else "") for name, n, prev in steps]
        lines.append(f"  profit from closed deals  {c.fmt_ugx(f['profit'])}"
                     + (f"  (average {c.fmt_ugx(f['profit'] / f['closed'])})" if f["closed"] else ""))
        waiting = "1 reply needs you" if f["needs_you"] == 1 else f"{f['needs_you']} replies need you"
        lines.append(f"  watch: {f['rejected']} message(s) rejected, {f['optouts']} opt-out(s), {f['risky']} risky phone(s), {waiting}")
        await self.say("NUMBERS (found -> closed)\n" + "\n".join(lines))
