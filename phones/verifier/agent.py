"""
Verifier: can we safely deal with this person and this phone? Sets each appraised phone to
verified / guess / risky / invalid. Deterministic - no model. See README.md next to this file.
"""
from __future__ import annotations

import json
import re

from core.agent import BaseAgent
from phones import common as c

EARLY_STAGES = ("found", "appraised", "checked")


class VerifierAgent(BaseAgent):
    name, description = "verifier", "Checks whether a phone and its seller are safe to deal with (verified / guess / risky / invalid)."

    # ---------------------------------------------------------------- lists
    def _blocked_contacts(self) -> set[str]:
        out = set()
        for ln in c.load_lines(c.path(self.ctx.cfg, "verifier", "data", "blocklist_contacts.txt")):
            n = c.norm_contact(ln)
            if n:
                out.add(n)
        return out

    def _blocked_imeis(self) -> set[str]:
        return {re.sub(r"\D", "", ln) for ln in c.load_lines(c.path(self.ctx.cfg, "verifier", "data", "blocklist_imei.txt"))}

    def _rules(self) -> dict:
        return c.load_json(c.path(self.ctx.cfg, "verifier", "data", "trust_rules.json"), {}) or {}

    # ---------------------------------------------------------------- commands
    async def verify(self, stock_id: int | None = None) -> list[int]:
        db = self.ctx.db
        if stock_id is not None:
            rec = db.ph_stock(stock_id)
            if not rec:
                await self.say(f"no phone #{stock_id}.")
                return []
            rows = [rec]
        else:
            rows = sorted(db.ph_stock_list(stage="appraised"), key=lambda r: r["id"])
            if not rows:
                await self.say("nothing to verify (no phones at stage 'appraised').")
                return []
        counts: dict[str, int] = {}
        for rec in rows:
            status, reasons = self.check_record(rec)
            fields = {"chk": status, "notes": "; ".join(reasons)}
            if rec["stage"] in EARLY_STAGES:
                fields["stage"] = "checked"
            db.ph_update_stock(rec["id"], **fields)
            counts[status] = counts.get(status, 0) + 1
            await self.say(f"#{rec['id']} {rec['model_name'] or 'phone'} {rec['storage_gb'] or '?'}GB -> {status.upper()}"
                           + (f": {'; '.join(reasons)}" if reasons else ""))
        await self.say("  " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
                       + ("\n  next: ph-draft" if counts.get("verified") or counts.get("guess") else ""))
        self.remember("verified", ", ".join(f"{n} {k}" for k, n in sorted(counts.items())))
        await self.publish("phones.stock.checked", "checked", {"ids": [r["id"] for r in rows], "counts": counts})
        return [r["id"] for r in rows]

    async def block(self, kind: str, value: str) -> bool:
        cfg = self.ctx.cfg
        kind = kind.strip().lower()
        if kind == "imei":
            d = re.sub(r"\D", "", value)
            if len(d) != 15:
                await self.say("an IMEI has 15 digits. Usage: ph-block imei 490154203237518")
                return False
            p, entry = c.path(cfg, "verifier", "data", "blocklist_imei.txt"), d
        elif kind == "contact":
            entry = c.norm_contact(value)
            if not entry:
                await self.say("that is not a phone number. Usage: ph-block contact 0772000111")
                return False
            p = c.path(cfg, "verifier", "data", "blocklist_contacts.txt")
        else:
            await self.say("Usage: ph-block imei <15 digits>  |  ph-block contact <number>")
            return False
        existing = {ln for ln in c.load_lines(p)}
        if entry not in existing:
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(entry + "\n")
        db = self.ctx.db
        if kind == "imei":
            affected = db.ph_stock_by_imei(entry)
        else:
            pr = db.ph_prospect_by_contact(entry)
            affected = db.ph_stock_for_prospect(pr["id"]) if pr else []
        await self.say(f"blocked {kind} {entry}. Re-checking {len(affected)} phone(s).")
        for rec in affected:
            await self.verify(rec["id"])
        return True

    # ---------------------------------------------------------------- the check
    def check_record(self, rec: dict) -> tuple[str, list[str]]:
        cfg, db = self.ctx.cfg, self.ctx.db
        rules = self._rules()
        sigdefs = (c.load_json(c.path(cfg, "appraiser", "data", "risk_signals.json"), {}) or {}).get("signals", [])
        hard_ids = {d["id"] for d in sigdefs if d.get("hard")}
        risky_at = int(rules.get("risky_at_risk_points", 40))
        floor = int(rules.get("trust_floor_for_verified", 25))
        prospect = db.ph_prospect(rec["prospect_id"]) if rec.get("prospect_id") else None
        contact = (prospect or {}).get("contact", "")
        invalid, risky, guess = [], [], []

        if not contact:
            invalid.append("no contact number")
        elif contact in self._blocked_contacts():
            invalid.append("number is on your blocklist")

        imei = rec.get("imei", "")
        if imei:
            if not c.imei_valid(imei):
                invalid.append("IMEI fails the check-digit test (typo or fake)")
            elif imei in self._blocked_imeis():
                invalid.append("IMEI is on your blocklist")
            else:
                others = [s for s in db.ph_stock_by_imei(imei)
                          if s["id"] != rec["id"] and s["prospect_id"] != rec["prospect_id"]]
                if others:
                    risky.append(f"IMEI also offered by prospect #{others[0]['prospect_id']}")
        else:
            guess.append("no IMEI to check yet")

        sigs = json.loads(rec.get("signals") or "[]")
        hard = [s for s in sigs if s in hard_ids]
        if hard:
            invalid.append("hard warning: " + ", ".join(hard))
        elif int(rec.get("risk") or 0) >= risky_at:
            risky.append(f"warning signs add up to {rec['risk']}: {', '.join(sigs)}")
        if prospect and int(prospect.get("trust", 50)) < floor:
            risky.append(f"seller trust {prospect['trust']} is below {floor}")

        if invalid:
            return "invalid", invalid + risky
        if risky:
            return "risky", risky
        if guess:
            return "guess", guess
        return "verified", []
