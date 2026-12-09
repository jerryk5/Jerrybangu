"""
Appraiser: prices each found phone against your price book and flags warning signs.
Deterministic - no model. See README.md next to this file.
"""
from __future__ import annotations

import re
import time

from core.agent import BaseAgent
from phones import common as c

_NEG_BEFORE = re.compile(r"(?:\bno|\bnot|\bwithout|\bnon|\bnever|\bzero)[\s\-]*$")
_NEG_AFTER = re.compile(r"\s*(?:free|removed|cleared|off|disabled)\b")


def has_kw(text: str, kw: str) -> bool:
    """Keyword present and not negated ('no icloud lock', 'icloud lock free' do not count)."""
    t, k, start = text.lower(), kw.lower(), 0
    while True:
        i = t.find(k, start)
        if i < 0:
            return False
        if not (_NEG_BEFORE.search(t[max(0, i - 9):i]) or _NEG_AFTER.match(t[i + len(k):i + len(k) + 9])):
            return True
        start = i + 1


def grade(text: str, grades: dict) -> str:
    for g in grades.get("order", []):
        if any(has_kw(text, k) for k in grades.get("keywords", {}).get(g, [])):
            return g
    return "used_fair"


def offers(rec: dict, cfg) -> dict:
    """Numbers the writer and replies agents negotiate with, derived from an appraised record."""
    rules = c.load_json(c.path(cfg, "appraiser", "data", "margin_rules.json"), {}) or {}
    step = int(c.settings(cfg).get("round_to_ugx", 5000))
    fair, walk = float(rec.get("fair_buy") or 0), float(rec.get("walk_away") or 0)
    opening = c.round_to(fair * float(rules.get("open_offer_pct_of_fair", 0.92)), step)
    if walk:
        opening = min(opening, walk)
    return {"fair": fair, "walk_away": walk, "open": opening}


class AppraiserAgent(BaseAgent):
    name, description = "appraiser", "Prices phones against your price book and flags warning signs."

    # ---------------------------------------------------------------- commands
    async def appraise(self, stock_id: int | None = None) -> list[int]:
        db = self.ctx.db
        if stock_id is not None:
            rec = db.ph_stock(stock_id)
            if not rec:
                await self.say(f"no phone #{stock_id}.")
                return []
            rows = [rec]
        else:
            rows = sorted(db.ph_stock_list(stage="found"), key=lambda r: r["id"])
            if not rows:
                await self.say("nothing to appraise (no phones at stage 'found').")
                return []
        done = []
        for rec in rows:
            out = self.appraise_record(rec)
            if rec["stage"] not in ("found", "appraised", "checked"):
                out["fields"].pop("stage")          # already contacted / negotiating: re-pricing keeps its stage
            db.ph_update_stock(rec["id"], **out["fields"])
            done.append(rec["id"])
            await self.say(out["line"])
        self.remember("appraised", f"{len(done)} phone(s) appraised")
        await self.publish("phones.stock.appraised", "appraised", {"ids": done})
        if stock_id is None:
            await self.say("  next: ph-verify")
        return done

    async def set_price(self, model_id: str, storage: int, good_buy: float, good_sell: float) -> bool:
        cfg = self.ctx.cfg
        if model_id not in c.ModelIndex(cfg).models:
            await self.say(f"unknown model id '{model_id}'. Add it to phones/shared/models.json first.")
            return False
        if good_buy <= 0 or good_sell <= good_buy:
            await self.say("sell price must be higher than buy price (both above zero).")
            return False
        pb = c.path(cfg, "shared", "price_book.csv")
        out, replaced = [], False
        stamp = time.strftime("%Y-%m-%d")
        for raw in pb.read_text(encoding="utf-8").splitlines():
            if not raw.strip() or raw.lstrip().startswith("#") or raw.startswith("model_id,"):
                out.append(raw)
                continue
            f = raw.split(",")
            if f[0].strip() == model_id and f[1].strip() == str(storage):
                f[4], f[5], f[6], f[7] = str(int(good_buy)), str(int(good_sell)), "market", stamp
                raw, replaced = ",".join(f), True
            out.append(raw)
        if not replaced:
            out.append(f"{model_id},{storage},,,{int(good_buy)},{int(good_sell)},market,{stamp}")
        pb.write_text("\n".join(out) + "\n", encoding="utf-8")
        await self.say(f"price book: {model_id} {storage}GB good used buy {c.fmt_ugx(good_buy)} / sell "
                       f"{c.fmt_ugx(good_sell)} ({'updated' if replaced else 'added'}, source=market). "
                       f"Run ph-appraise <id> to re-price phones.")
        return True

    # ---------------------------------------------------------------- the maths
    def _lookup(self, model_id: str, storage: int):
        rows = [r for r in c.load_csv(c.path(self.ctx.cfg, "shared", "price_book.csv")) if r.get("model_id") == model_id]
        if not rows:
            return None, ""

        def st(r):
            return int(r.get("storage_gb") or 0)

        exact = [r for r in rows if st(r) == storage]
        if exact:
            return exact[0], ""
        if storage:
            best = min(rows, key=lambda r: (abs(st(r) - storage), st(r)))
            return best, f"nearest storage row ({st(best)}GB) used for {storage}GB"
        best = min(rows, key=st)
        return best, f"storage unknown, {st(best)}GB row used"

    @staticmethod
    def _n(row, key) -> float:
        try:
            return float(row.get(key) or 0)
        except ValueError:
            return 0.0

    def appraise_record(self, rec: dict) -> dict:
        cfg = self.ctx.cfg
        st = c.settings(cfg)
        grades = c.load_json(c.path(cfg, "appraiser", "data", "condition_grades.json"), {}) or {}
        sigdefs = (c.load_json(c.path(cfg, "appraiser", "data", "risk_signals.json"), {}) or {}).get("signals", [])
        rules = c.load_json(c.path(cfg, "appraiser", "data", "margin_rules.json"), {}) or {}
        step = int(st.get("round_to_ugx", 5000))
        text = rec.get("raw_text", "")
        asking = float(rec.get("asking") or 0)
        cond = grade(text, grades)
        defs = {d["id"]: d for d in sigdefs}

        sigs = [d["id"] for d in sigdefs if not d.get("computed") and any(has_kw(text, k) for k in d.get("keywords", []))]
        batt = int(rec.get("battery_pct") or 0)
        if 0 < batt < int(rules.get("low_battery_below", 80)):
            sigs.append("low_battery")
        if not rec.get("imei"):
            sigs.append("no_imei")

        row, row_note = self._lookup(rec.get("model_id", ""), int(rec.get("storage_gb") or 0))
        notes = [row_note] if row_note else []
        fair = resale = walk = margin = 0.0
        confidence = ""
        if row:
            gb, gs = self._n(row, "good_buy"), self._n(row, "good_sell")
            uff, ff = float(rules.get("used_fair_factor", 0.88)), float(rules.get("faulty_factor", 0.5))
            if cond == "new":
                b, s = self._n(row, "new_buy"), self._n(row, "new_sell")
                if not (b and s):
                    b, s = gb, gs
                    notes.append("no brand-new price in the book, used good-used prices")
            elif cond == "used_good":
                b, s = gb, gs
            elif cond == "used_fair":
                b, s = gb * uff, gs * uff
            else:
                b, s = gb * uff * ff, gs * uff * ff
            mods = rules.get("modifiers_pct", {})
            factor = max(0.3, 1 + sum(float(mods.get(x, 0)) for x in sigs) / 100)
            if b and s:
                fair, resale = c.round_to(b * factor, step), c.round_to(s * factor, step)
                walk = c.floor_to(resale * (1 - float(st.get("min_margin_pct", 8)) / 100) - float(st.get("overhead_ugx", 15000)), step)
                confidence = "low confidence: sample prices" if (row.get("source", "").lower() == "sample") else ""
        if fair and asking and asking < fair * float(rules.get("too_cheap_pct", 0.6)):
            sigs.append("too_cheap")

        risk = sum(int(defs[x]["weight"]) for x in sigs if x in defs)
        if any(defs.get(x, {}).get("hard") for x in sigs):
            risk = max(risk, 100)

        opened = offers({"fair_buy": fair, "walk_away": walk}, cfg)["open"] if fair else 0.0
        if not fair:
            verdict, margin = "research", 0.0
        else:
            basis = asking if asking else opened
            margin = resale - basis - float(st.get("overhead_ugx", 15000))
            slack = float(rules.get("negotiate_slack", 0.25))
            if asking and asking <= walk:
                verdict = "buy"
            elif not asking or asking <= walk * (1 + slack):
                verdict = "negotiate"
            else:
                verdict = "pass"

        ref = f"{rec.get('model_id') or '?'} {rec.get('storage_gb') or '?'}GB {cond}"
        if confidence:
            ref += f" ({confidence})"
        if notes:
            ref += "; " + "; ".join(notes)
        title = f"#{rec['id']} {rec.get('model_name') or rec.get('model_id') or 'unknown phone'} {rec.get('storage_gb') or '?'}GB {cond}"
        if verdict == "research":
            line = (f"{title}: no price reference yet. Add one: ph-price {rec.get('model_id') or '<model_id>'} "
                    f"{rec.get('storage_gb') or '<gb>'} <good_buy> <good_sell>"
                    + (f" [signals: {', '.join(sigs)}]" if sigs else ""))
        else:
            line = (f"{title}: asking {c.fmt_ugx(asking) if asking else 'n/a'} | fair {c.fmt_ugx(fair)} | "
                    f"walk-away {c.fmt_ugx(walk)} | open at {c.fmt_ugx(opened)} | margin {c.fmt_ugx(margin)} -> {verdict.upper()}"
                    + (f" ({confidence})" if confidence else "")
                    + (f"\n    {'; '.join(notes)}" if notes else "")
                    + (f"\n    signals: {', '.join(sigs)} (risk {risk})" if sigs else ""))
        return {"line": line, "fields": {
            "cond": cond, "fair_buy": fair, "walk_away": walk, "est_resale": resale, "est_margin": margin,
            "signals": sigs, "risk": risk, "verdict": verdict, "price_ref": ref, "stage": "appraised"}}
