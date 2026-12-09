"""
Property Management vertical: tenant intake & triage, predictive maintenance,
technician scheduling, invoice auditing, and management reporting - five
agents collaborating over the same bus/memory/gate as the rest of the hub.

Copied from your doc with two real bugs fixed (see PROJECT_STATUS.md):
  1. SchedulerAgent.dispatch used the same quote character nested inside
     an f-string (f"...{t["status"]}..."), which only parses on
     Python 3.12+. Fixed to mixed quoting so it runs everywhere.
  2. MaintenanceMonitorAgent.triage compared the LLM's raw answer
     against the valid set BEFORE stripping whitespace/casing, so a
     real answer like "Normal\\n" would silently fall through to the
     default. Now normalizes first.
"""
from __future__ import annotations

import statistics
import time
from datetime import datetime, timedelta
from pathlib import Path

from core.agent import BaseAgent

# ------------------------------------------------------------------ triage
EMERGENCY_WORDS = ["flood", "gas smell", "spark", "fire", "smoke", "no heat",
                   "no power", "burst", "sewage", "break-in", "leaking water"]
HIGH_WORDS = ["leak", "water", "no hot water", "ac ", "a/c", "air condition",
              "cooling", "heating", "furnace", "boiler", "toilet", "clogged", "broken"]
LOW_WORDS = ["noise", "squeak", "cosmetic", "paint", "slow drain", "flicker"]

SKILL_RULES = {
    "hvac": ["heat", "ac ", "a/c", "air condition", "cooling", "furnace", "thermostat"],
    "plumbing": ["leak", "toilet", "drain", "pipe", "sink", "sewage", "water heater"],
    "electrical": ["power", "outlet", "light", "breaker", "electric", "spark", "flicker"],
    "elevator": ["elevator"],
    "appliance": ["oven", "fridge", "refrigerator", "dishwasher", "washer", "dryer", "disposal"],
}


def classify_issue(text: str) -> str:
    t = text.lower()
    if any(w in t for w in EMERGENCY_WORDS):
        return "emergency"
    if any(w in t for w in HIGH_WORDS):
        return "high"
    if any(w in t for w in LOW_WORDS):
        return "low"
    return "normal"


def required_skill(text: str) -> str:
    t = text.lower()
    for skill, kws in SKILL_RULES.items():
        if any(k in t for k in kws):
            return skill
    return "general"


# ==================================================== 1. Maintenance Monitor
class MaintenanceMonitorAgent(BaseAgent):
    name, description = "maint", "Tenant intake, triage, ticket lifecycle; opens preventive tickets from alerts."

    def topics(self):
        return ["pm.risk.alert"]

    async def on_message(self, msg):
        if msg.type != "asset_risk":
            return
        p = msg.payload
        tid = self.ctx.db.add_ticket(
            p.get("unit", "-"), "(preventive)",
            f"Preventive service: {p['name']} (health {p['score']}/100)", p["tier"])
        await self.say(f"preventive ticket #{tid} opened for {p['name']} - dispatch with: pm-dispatch {tid}")

    async def triage(self, issue: str) -> str:
        base = classify_issue(issue)
        if base != "normal":
            return base
        guess = await self._ask(
            "Classify a maintenance issue as exactly one word: low, normal, high, or emergency.",
            issue, temp=0.0)
        normalized = (guess or "").strip().lower()
        return normalized if normalized in ("low", "normal", "high", "emergency") else "normal"

    async def submit(self, unit: str, issue: str, emergency=False):
        u = next((x for x in self.ctx.db.units() if x["label"].lower() == unit.lower()), None)
        tenant = u["tenant"] if u else "?"
        priority = "emergency" if emergency else await self.triage(issue)
        tid = self.ctx.db.add_ticket(unit, tenant, issue, priority)
        await self.say(f"ticket #{tid} [{unit}] ({priority}): {issue}")
        self.remember("ticket_opened", f"#{tid} [{unit}|{priority}] {issue}")
        await self.publish("pm.ticket.new", "new",
                            {"id": tid, "unit": unit, "issue": issue, "priority": priority})
        return tid

    async def demo(self):
        db = self.ctx.db
        if not db.units():
            db.add_unit("3B", "Jordan Lee", 1650,
                        lease_end=(datetime.now() + timedelta(days=38)).date().isoformat())
            db.add_unit("5A", "Sam Ortiz", 1800,
                        lease_end=(datetime.now() + timedelta(days=210)).date().isoformat())
            db.add_unit("LOBBY", "", 0, status="vacant")
            db.add_asset("Lobby Boiler", "LOBBY", "boiler", 2008)
            db.add_asset("Unit 3B HVAC", "3B", "hvac", 2013)
            db.add_asset("Main Elevator", "-", "elevator", 2015)
            db.add_tech("Sam Rivera", "hvac,plumbing", 65)
            db.add_tech("Dana Cho", "electrical,elevator", 80)
            db.add_tech("Alex Kim", "general,appliance,plumbing", 55)
            await self.say("seeded 3 units, 3 assets, 3 technicians.")
        await self.say("--- DEMO DAY START ---")
        t_normal = await self.submit("3B", "AC not cooling since yesterday")
        await self.submit("LOBBY", "Boiler leaking water, no heat in stairwell", emergency=True)
        boiler = next((a for a in db.assets() if "boiler" in a["kind"]), None)
        if boiler:
            db.add_reading(boiler["id"], 92, 7.5, 11200)  # overheating + heavy vibration
            await self.ctx.agents["predictor"].scan()
        await self.ctx.agents["scheduler"].dispatch(t_normal)
        await self.ctx.agents["invoices"].log("Rivera Mechanical", 420.00, ticket_id=t_normal)
        await self.ctx.agents["reports"].generate()
        await self.say("--- DEMO DAY END - check `pending` for anything left to approve ---")


# ==================================================== 2. Failure Predictor
class PredictorAgent(BaseAgent):
    name, description = "predictor", "Scores equipment health from age/service/telemetry; warns before failures."

    def __init__(self, ctx):
        super().__init__(ctx)
        self.interval = ctx.cfg.pm_predict_interval_min * 60

    def _score(self, a):
        age = max(0, datetime.now().year - a["installed_year"])
        svc_days = (time.time() - a["last_service"]) / 86400 if a["last_service"] else 365
        s = 100 - age * 1.6 - min(svc_days / 30, 12)
        rs = self.ctx.db.recent_readings(a["id"], 2)
        if rs:
            r = rs[0]
            s -= max(0, r["temperature"] - 75) * 0.6
            s -= max(0, r["vibration"] - 4) * 5
            s -= max(0, r["runtime_hours"] - 9000) / 500
            if len(rs) > 1:
                s -= max(0, r["vibration"] - rs[1]["vibration"]) * 3
                s -= max(0, r["temperature"] - rs[1]["temperature"]) * 1.5
        return max(0, min(100, s))

    async def tick(self):
        await self.scan()

    async def scan(self):
        results = []
        for a in self.ctx.db.assets():
            score = round(self._score(a))
            self.ctx.db.set_asset_health(a["id"], score)
            tier = "ok" if score >= 65 else "watch" if score >= 40 else "critical"
            results.append((a, score, tier))
            if tier != "ok":
                await self.publish("pm.risk.alert", "asset_risk",
                                    {"asset_id": a["id"], "name": a["name"], "unit": a["unit_label"],
                                     "score": score, "tier": tier})
        lines = [f"  [{t:<8}] {a['name']:<16} health {sc:>3}" for a, sc, t in results]
        await self.say("EQUIPMENT SCAN\n" + "\n".join(lines))
        self.remember("predict_scan", "\n".join(lines))


# ==================================================== 3. Technician Scheduler
class SchedulerAgent(BaseAgent):
    name, description = "scheduler", "Matches tickets to qualified techs; dispatch is human-gated (costs money)."

    def topics(self):
        return ["pm.ticket.new"]

    async def on_message(self, msg):
        if msg.type == "new" and msg.payload.get("priority") == "emergency":
            await self.say(f"fast lane: auto-dispatching emergency ticket #{msg.payload['id']}")
            try:
                await self.dispatch(msg.payload["id"])
            except Exception as e:
                await self.say(f"auto-dispatch failed: {e!r}")

    async def dispatch(self, ticket_id: int):
        t = self.ctx.db.get_ticket(ticket_id)
        if not t:
            await self.say(f"no ticket #{ticket_id}.")
            return
        if t["status"] in ("scheduled", "in_progress", "done"):
            await self.say(f"ticket #{ticket_id} already {t['status']}.")
            return
        skill = required_skill(t["issue"])
        pool = [x for x in self.ctx.db.techs()
                if skill in [s.strip() for s in x["skills"].split(",")] or "general" in x["skills"]]
        if not pool:
            await self.say(f"no tech with '{skill}' skills. Add one:  pm-tech \"Name | {skill} | 70\"")
            return
        tech = min(pool, key=lambda x: x["hourly_rate"])
        if t["priority"] == "emergency":
            slot = (datetime.now() + timedelta(hours=2)).strftime("%a %b %d %H:%M")
            hours = 3.0
        else:
            d = datetime.now() + timedelta(days=1)
            if d.weekday() >= 5:
                d += timedelta(days=7 - d.weekday())  # push to Monday
            slot = d.strftime("%a %b %d 09:00")
            hours = {"high": 2.5, "normal": 2.0, "low": 1.5}[t["priority"]]
        cost = tech["hourly_rate"] * hours
        ok = await self.act(
            f"Dispatch {tech['name']} ({skill}) for ticket #{t['id']}",
            f"Unit {t['unit_label']}: {t['issue']}\nWhen: {slot}\nEst. cost: ${cost:,.0f} "
            f"({hours}h x ${tech['hourly_rate']}/h)\nVendor gets paid on completion.",
            risk="high")
        if not ok:
            await self.say(f"dispatch for ticket #{t['id']} cancelled (not approved).")
            return
        self.ctx.db.add_job(t["id"], tech["id"], slot, cost)
        self.ctx.db.set_ticket_status(t["id"], "scheduled")
        self.remember("job_scheduled", f"#{t['id']} -> {tech['name']} @ {slot} (${cost:.0f})")
        await self.publish("pm.job.scheduled", "scheduled",
                            {"ticket": t["id"], "tech": tech["name"], "slot": slot, "cost": cost})
        await self.say(f"job booked: {tech['name']} -> unit {t['unit_label']} on {slot} (est ${cost:,.0f})")


# ==================================================== 4. Invoice Analyzer
class InvoiceAnalystAgent(BaseAgent):
    name, description = "invoices", "Checks vendor invoices for duplicates/anomalies; syncs approved ones to finance."

    async def log(self, vendor: str, amount: float, ticket_id=None, due=None):
        flags = []
        cutoff = time.time() - 30 * 86400
        for inv in self.ctx.db.invoices():
            if (inv["created_at"] >= cutoff and inv["vendor"].lower() == vendor.lower()
                    and abs(inv["amount"] - amount) < 0.01):
                flags.append("possible duplicate of a recent invoice")
                break
        if ticket_id:
            if not self.ctx.db.get_ticket(ticket_id):
                flags.append(f"references missing ticket #{ticket_id}")
        else:
            flags.append("not linked to any ticket")
        if amount > 1500:
            flags.append("large amount - verify scope of work")
        iid = self.ctx.db.add_invoice(vendor, amount, ticket_id, due, flags)
        note = f"invoice #{iid}: {vendor} - ${amount:,.2f}" + (f" (ticket #{ticket_id})" if ticket_id else "")
        note += ("\nflags: " + "; ".join(flags)) if flags else "\nclean"
        await self.say(note)
        self.remember("invoice_logged", note, {"amount": amount})
        if await self.act("Record expense in finance ledger", note, risk="medium"):
            self.ctx.db.add_txn(f"[PM] {vendor}", -amount, "housing")  # visible to: finance
            await self.publish("pm.invoice.recorded", "recorded", {"invoice": iid, "amount": amount})
            await self.say("synced to finance ledger (category: housing). Run `finance` to see it.")

    async def list(self):
        rows = self.ctx.db.invoices()
        out = "\n".join(
            f"#{r['id']} {r['vendor']} ${r['amount']:,.2f}" + (f"  [{r['flagged']}]" if r["flagged"] else "")
            for r in rows)
        await self.say("recent invoices:\n" + (out or "(none)"))


# ==================================================== 5. Report Generator
class ReporterAgent(BaseAgent):
    name, description = "reports", "Compiles occupancy, tickets, spend, equipment risk into a management report."

    def topics(self):
        return ["pm.job.scheduled", "pm.invoice.recorded"]

    async def on_message(self, msg):
        self.remember(f"inbox:{msg.type}", str(msg.payload)[:300])

    async def generate(self):
        db = self.ctx.db
        units = db.units()
        occ = [u for u in units if u["status"] == "occupied"]
        roll = sum(u["rent"] for u in occ)
        ts = db.tickets()
        open_t = [t for t in ts if t["status"] != "done"]
        closed = [t for t in ts if t["status"] == "done" and t["closed_at"]]
        avg_h = (statistics.mean([t["closed_at"] - t["created_at"] for t in closed]) / 3600) if closed else 0
        emg = [t for t in ts if t["priority"] == "emergency" and t["created_at"] >= time.time() - 30 * 86400]
        inv = [i for i in db.invoices() if i["created_at"] >= time.time() - 30 * 86400]
        spend = sum(i["amount"] for i in inv)
        risky = [a for a in db.assets() if a["health"] < 50]
        jobs = db.jobs()

        md = [f"# Property Management Report - {datetime.now():%Y-%m-%d %H:%M}",
              "\n## Portfolio",
              f"- Units: {len(units)} ({len(occ)} occupied, {len(units) - len(occ)} vacant)",
              f"- Monthly rent roll: ${roll:,.0f}"]
        for u in units:
            if u["lease_end"]:
                try:
                    days = (datetime.fromisoformat(u["lease_end"]) - datetime.now()).days
                    if 0 <= days <= 45:
                        md.append(f"- Lease renewal needed: unit {u['label']} expires in {days} days")
                except ValueError:
                    pass
        md += ["\n## Maintenance",
               f"- Open tickets: {len(open_t)} | closed: {len(closed)} | avg close {avg_h:.1f} h",
               f"- Emergencies (30d): {len(emg)}",
               "\n## Financials",
               f"- Vendor spend (30d): ${spend:,.2f} across {len(inv)} invoice(s)",
               "\n## Equipment below 50 health",
               ("\n".join(f"- {a['name']} [{a['unit_label']}] ({a['kind']}) health {a['health']}"
                          for a in risky) or "- none"),
               "\n## Scheduled jobs",
               ("\n".join(f"- ticket #{j['ticket_id']} -> {j['tech_name']} @ {j['slot']} "
                          f"(est ${j['cost_estimate']:,.0f})" for j in jobs) or "- none")]
        body = "\n".join(md)
        summary = await self._ask(
            "You are a property manager. Write a 4-bullet executive summary of this "
            "report: portfolio health, urgent risks, money, actions needed.", body[:2500])
        out = (f"## Executive Summary\n{summary}\n\n{body}") if summary else body
        rp = Path(self.ctx.cfg.reports_path)
        rp.mkdir(parents=True, exist_ok=True)
        f = rp / f"pm-report-{datetime.now():%Y%m%d-%H%M}.md"
        f.write_text(out, encoding="utf-8")
        self.remember("pm_report", out[:4000], {"file": str(f)})
        await self.publish("pm.report.ready", "ready", {"file": str(f)})
        await self.say(f"report saved -> {f}\n{out[:700]}")
