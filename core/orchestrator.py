"""
Command router: parses lines typed at the hub prompt and dispatches to the
right agent or handler. main.py runs each dispatched command as its own
asyncio task, so a command that's blocked waiting on act() approval never
stops you from typing `approve <id>` on the next line.

The pm-* patterns and handlers below are copied from your doc as-is
(bugs fixed — see PROJECT_STATUS.md). Everything else (base commands,
`build`, and the routing engine itself) is new — none of it was included.
"""
from __future__ import annotations

import re
import shlex

BASE_ROUTES_DOC = """\
  help                                     show this list
  agents                                   list every registered agent
  approve <id> | deny <id>                 resolve a pending approval
  pending                                  list approval ids waiting on you
  finance                                  show the personal/business ledger
  brief                                    advisory digest across all agents
  news                                     pull a research digest (stub)
  trends                                   pull a market-intel digest (stub)
  draft <platform>                         draft social copy (stub)
  quit | exit                              stop the hub
"""

DEV_ROUTES_DOC = """\
  build <app idea> [--no-run]              AI dev team: spec -> code -> test -> docs -> deploy
"""

def _unwrap(s: str) -> str:
    """Strip one layer of wrapping quotes, e.g. '"a | b"' -> 'a | b'.

    Every pipe-delimited command in this hub (`pm-tech "Name | skills | rate"`
    and friends) is documented and typed with the whole argument wrapped in
    quotes, but nothing downstream ever removed them before splitting on
    `|` - so the first field kept a leading quote and the last field kept a
    trailing one. This was a real, pre-existing bug in pm-tech (present in
    the original pasted code, just never exercised by a test until now).
    """
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1]
    return s


PM_ROUTES_DOC = """\
  pm-units | pm-unit 4C "Tenant Name" 1900 | pm-unit 4D --vacant
  pm-ticket <unit> "<issue>" [--emergency] | pm-done <id>
  pm-assets | pm-reading <asset_id> <temp> <vib> <hours> | pm-risk
  pm-tech "Name | skills,comma | 65" | pm-techs
  pm-invoice "Vendor" 420 [--ticket 3] [--due 2025-09-01] | pm-invoices
  pm-dispatch <ticket#> | pm-jobs | pm-report | pm-demo
"""

PH_ROUTES_DOC = """\
  ph-found "<listing text>" | ph-ingest    scout: add pasted ads / read phones/scout/inbox/
  ph-appraise [id] | ph-price <model_id> <gb> <good_buy> <good_sell>
  ph-verify [id] | ph-block imei <15 digits> | ph-block contact <number>
  ph-draft [id] | ph-outbox | ph-review | ph-send | ph-sent <id> | ph-pause | ph-resume
  ph-reply <prospect_id> "<their message>"
  ph-want "Name | contact | model storage | budget" | ph-match
  ph-deal <stock_id> [request_id] | ph-deal-stage <id> <stage> | ph-deal-close <id> <buy> <sell> [costs] | ph-deals
  ph-stock [stage] | ph-numbers | ph-run [--all] | ph-demo
"""

EXTRA_ROUTES_DOC = """\
  security-scan                            resource + .env hygiene check
  lead-add "Name | contact | property"     | leads | lead-stage <id> <stage>
  listing-add "Item | price | Platform"    | listings | listing-status <id> <status>
  deadline-add "Title | 2026-10-01"        | deadlines | deadline-done <id>
  recurring-add "Name | 30 | Message"      | recurring
  finance-add "Description" -50 [category] (amount is signed: - expense, + income)
  gh-scan | gh-alerts                      GitHub security alerts
"""


class Orchestrator:
    def __init__(self, ctx):
        self.ctx = ctx
        self.a = ctx.agents  # name -> agent instance (same dict ctx.agents points to)
        self.patterns = [
            (r"^help$", lambda g: self.cmd_help()),
            (r"^agents$", lambda g: self.cmd_agents()),
            (r"^approve\s+(\d+)$", lambda g: self.ctx.gate.resolve(int(g[0]), True)),
            (r"^deny\s+(\d+)$", lambda g: self.ctx.gate.resolve(int(g[0]), False)),
            (r"^pending$", lambda g: self.cmd_pending()),
            (r"^finance$", lambda g: self.a["finance"].ledger()),
            (r"^brief$", lambda g: self.a["advisory"].brief()),
            (r"^news$", lambda g: self.a["research"].news()),
            (r"^trends$", lambda g: self.a["marketintel"].trends()),
            (r"^draft\s+(.+)$", lambda g: self.a["marketing"].draft(g[0].strip())),

            (r"^build\s+(.+)$", lambda g: self.cmd_build(g[0])),

            (r"^pm-units$", lambda g: self.cmd_pm_units()),
            (r"^pm-unit\s+(.+)$", lambda g: self.cmd_pm_unit(g[0])),
            (r"^pm-ticket\s+(.+)$", lambda g: self.cmd_pm_ticket(g[0])),
            (r"^pm-done\s+(\d+)$", lambda g: self.cmd_pm_done(int(g[0]))),
            (r"^pm-assets$", lambda g: self.cmd_pm_assets()),
            (r"^pm-reading\s+(.+)$", lambda g: self.cmd_pm_reading(g[0])),
            (r"^pm-risk$", lambda g: self.a["predictor"].scan()),
            (r"^pm-tech\s+(.+)$", lambda g: self.cmd_pm_tech(g[0])),
            (r"^pm-techs$", lambda g: self.cmd_pm_techs()),
            (r"^pm-invoice\s+(.+)$", lambda g: self.cmd_pm_invoice(g[0])),
            (r"^pm-invoices$", lambda g: self.a["invoices"].list()),
            (r"^pm-dispatch\s+(\d+)$", lambda g: self.a["scheduler"].dispatch(int(g[0]))),
            (r"^pm-jobs$", lambda g: self.cmd_pm_jobs()),
            (r"^pm-report$", lambda g: self.a["reports"].generate()),
            (r"^pm-demo$", lambda g: self.a["maint"].demo()),

            (r"^security-scan$", lambda g: self.a["security"].scan()),

            (r"^lead-add\s+(.+)$", lambda g: self.cmd_lead_add(g[0])),
            (r"^leads$", lambda g: self.a["realestate"].list_leads()),
            (r"^lead-stage\s+(\d+)\s+(\S+)$", lambda g: self.a["realestate"].set_stage(int(g[0]), g[1])),

            (r"^listing-add\s+(.+)$", lambda g: self.cmd_listing_add(g[0])),
            (r"^listings$", lambda g: self.a["sales"].list_listings()),
            (r"^listing-status\s+(\d+)\s+(\S+)$", lambda g: self.a["sales"].set_status(int(g[0]), g[1])),

            (r"^deadline-add\s+(.+)$", lambda g: self.cmd_deadline_add(g[0])),
            (r"^deadlines$", lambda g: self.a["legal"].list_upcoming()),
            (r"^deadline-done\s+(\d+)$", lambda g: self.a["legal"].mark_done(int(g[0]))),

            (r"^recurring-add\s+(.+)$", lambda g: self.cmd_recurring_add(g[0])),
            (r"^recurring$", lambda g: self.a["automation"].list_recurring()),

            (r"^finance-add\s+(.+)$", lambda g: self.cmd_finance_add(g[0])),

            # phone brokerage
            (r"^ph-found\s+(.+)$", lambda g: self.a["scout"].found(_unwrap(g[0]))),
            (r"^ph-ingest$", lambda g: self.a["scout"].ingest_inbox()),
            (r"^ph-appraise(?:\s+(\d+))?$", lambda g: self.a["appraiser"].appraise(int(g[0]) if g[0] else None)),
            (r"^ph-price\s+(\S+)\s+(\d+)\s+(\S+)\s+(\S+)$", lambda g: self.cmd_ph_price(g)),
            (r"^ph-verify(?:\s+(\d+))?$", lambda g: self.a["verifier"].verify(int(g[0]) if g[0] else None)),
            (r"^ph-block\s+(\w+)\s+(.+)$", lambda g: self.a["verifier"].block(g[0], _unwrap(g[1]))),
            (r"^ph-draft(?:\s+(\d+))?$", lambda g: self.a["writer"].draft(int(g[0]) if g[0] else None)),
            (r"^ph-outbox$", lambda g: self.a["outbox"].list_queue()),
            (r"^ph-review$", lambda g: self.a["outbox"].review()),
            (r"^ph-send$", lambda g: self.a["outbox"].send()),
            (r"^ph-sent\s+(\d+)$", lambda g: self.a["outbox"].mark_sent(int(g[0]))),
            (r"^ph-pause$", lambda g: self.a["outbox"].pause()),
            (r"^ph-resume$", lambda g: self.a["outbox"].resume()),
            (r"^ph-reply\s+(\d+)\s+(.+)$", lambda g: self.a["replies"].handle(int(g[0]), _unwrap(g[1]))),
            (r"^ph-want\s+(.+)$", lambda g: self.cmd_ph_want(g[0])),
            (r"^ph-match$", lambda g: self.a["dealdesk"].match()),
            (r"^ph-deal\s+(\d+)(?:\s+(\d+))?$", lambda g: self.a["dealdesk"].open_deal(int(g[0]), int(g[1]) if g[1] else None)),
            (r"^ph-deal-stage\s+(\d+)\s+(\S+)$", lambda g: self.a["dealdesk"].set_stage(int(g[0]), g[1])),
            (r"^ph-deal-close\s+(\d+)\s+(\S+)\s+(\S+)(?:\s+(\S+))?$", lambda g: self.cmd_ph_close(g)),
            (r"^ph-deals$", lambda g: self.a["dealdesk"].list_deals()),
            (r"^ph-stock(?:\s+(\S+))?$", lambda g: self.a["dealdesk"].list_stock(g[0])),
            (r"^ph-numbers$", lambda g: self.a["dealdesk"].numbers()),
            (r"^ph-run(?:\s+(--all))?$", lambda g: self.cmd_ph_run(bool(g[0]))),
            (r"^ph-demo$", lambda g: self.a["broker"].demo()),

            (r"^gmail-sync$", lambda g: self.a["gmail"].cmd_sync()),
            (r"^gmail-actions$", lambda g: self.cmd_gmail_actions()),
            (r"^gmail-push$", lambda g: self.cmd_gmail_push()),
            (r"^gmail-draft$", lambda g: self.cmd_gmail_draft()),
            (r"^gh-scan$", lambda g: self.a["github"].scan()),
            (r"^gh-alerts$", lambda g: self.a["github"].list_open()),
        ]

    async def route(self, text: str):
        text = text.strip()
        if not text:
            return
        for pattern, handler in self.patterns:
            m = re.match(pattern, text, re.IGNORECASE)
            if m:
                try:
                    await handler(m.groups())
                except KeyError as e:
                    await self.ctx.display.put(f"[hub] that agent isn't registered yet: {e}")
                except Exception as e:
                    await self.ctx.display.put(f"[hub] error: {e!r}")
                return
        await self.ctx.display.put(f"[hub] unknown command: {text!r} (try `help`)")

    # ---------- base commands ----------
    async def cmd_help(self):
        await self.ctx.display.put(
            "[hub] commands:\n" + BASE_ROUTES_DOC + DEV_ROUTES_DOC + PM_ROUTES_DOC + EXTRA_ROUTES_DOC + PH_ROUTES_DOC)

    async def cmd_agents(self):
        lines = [f"  {a.name:<10} {a.description}" for a in self.a.values()]
        await self.ctx.display.put("[hub] registered agents:\n" + "\n".join(lines))

    async def cmd_pending(self):
        ids = self.ctx.gate.list_pending()
        await self.ctx.display.put(f"[hub] pending approvals: {ids or '(none)'}")

    # ---------- dev team ----------
    async def cmd_build(self, rest: str):
        allow_run = "--no-run" not in rest
        idea = rest.replace("--no-run", "").strip().strip('"')
        await self.a["pm"].build_project(idea, allow_run=allow_run)

    # ---------- property management (display prefixed [office], distinct from
    #            the dev-team's own [pm] agent, to avoid confusing the two) ----------
    async def cmd_pm_units(self):
        rows = self.ctx.db.units()
        out = "\n".join(
            f"  {u['label']:<7} {u['status']:<9} {u['tenant'] or '-':<14} ${u['rent']:,.0f}/mo"
            + (f"  lease ends {u['lease_end']}" if u["lease_end"] else "")
            for u in rows)
        await self.ctx.display.put("[office] units:\n" + (out or "  (none - try pm-demo)"))

    async def cmd_pm_unit(self, rest):
        p = shlex.split(rest)
        if not p:
            return
        if "--vacant" in p:
            self.ctx.db.add_unit(p[0], "", 0, status="vacant")
            await self.ctx.display.put(f"[office] unit {p[0]} added (vacant).")
            return
        if len(p) < 3:
            await self.ctx.display.put('Usage: pm-unit 4C "Tenant Name" 1900')
            return
        rent = float(p[2].lstrip("$"))
        self.ctx.db.add_unit(p[0], p[1], rent)
        await self.ctx.display.put(f"[office] unit {p[0]} added ({p[1]}, ${rent:,.0f}/mo).")

    async def cmd_pm_ticket(self, rest):
        emergency = "--emergency" in rest
        parts = shlex.split(rest.replace("--emergency", ""))
        if len(parts) < 2:
            await self.ctx.display.put('Usage: pm-ticket 3B "AC not cooling"')
            return
        await self.a["maint"].submit(parts[0], " ".join(parts[1:]), emergency=emergency)

    async def cmd_pm_done(self, tid):
        self.ctx.db.set_ticket_status(tid, "done")
        await self.ctx.display.put(f"[office] ticket #{tid} marked done.")

    async def cmd_pm_assets(self):
        rows = self.ctx.db.assets()
        out = "\n".join(
            f"  #{a['id']} {a['name']:<18} [{a['unit_label']}] {a['kind']:<10} "
            f"({a['installed_year']}) health {a['health']}" for a in rows)
        await self.ctx.display.put("[office] assets:\n" + (out or "  (none - try pm-demo)"))

    async def cmd_pm_reading(self, rest):
        try:
            aid, temp, vib, hrs = [float(x) for x in rest.split()]
        except ValueError:
            await self.ctx.display.put("Usage: pm-reading <asset_id> <temp> <vibration> <runtime_hours>")
            return
        self.ctx.db.add_reading(int(aid), temp, vib, hrs)
        await self.ctx.display.put(f"[office] reading stored for asset {int(aid)}. Run `pm-risk` to rescan.")

    async def cmd_pm_tech(self, rest):
        try:
            name, skills, rate = [x.strip() for x in _unwrap(rest).split("|")]
            self.ctx.db.add_tech(name, skills, float(rate.lstrip("$")))
            await self.ctx.display.put(f"[office] technician {name} added ({skills}, ${rate}).")
        except Exception:
            await self.ctx.display.put('Usage: pm-tech "Dana Cho | electrical,elevator | 80"')

    async def cmd_pm_techs(self):
        rows = self.ctx.db.techs()
        out = "\n".join(f"  {t['name']:<14} {t['skills']:<28} ${t['hourly_rate']}/h" for t in rows)
        await self.ctx.display.put("[office] technicians:\n" + (out or "  (none)"))

    async def cmd_pm_invoice(self, rest):
        ticket = due = None
        m = re.search(r"--ticket\s+(\d+)", rest)
        if m:
            ticket = int(m.group(1))
            rest = rest.replace(m.group(0), "")
        m = re.search(r"--due\s+(\S+)", rest)
        if m:
            due = m.group(1)
            rest = rest.replace(m.group(0), "")
        m = re.search(r"\$?([\d,]+(?:\.\d+)?)", rest)
        if not m:
            await self.ctx.display.put('Usage: pm-invoice "Vendor" 420 --ticket 3')
            return
        amount = float(m.group(1).replace(",", ""))
        vendor = rest[:m.start()].strip().strip('"') or "Unknown Vendor"
        await self.a["invoices"].log(vendor, amount, ticket_id=ticket, due=due)

    async def cmd_pm_jobs(self):
        rows = self.ctx.db.jobs()
        out = "\n".join(
            f"  ticket #{j['ticket_id']} -> {j['tech_name']} @ {j['slot']} "
            f"(est ${j['cost_estimate']:,.0f}) [{j['status']}]" for j in rows)
        await self.ctx.display.put("[office] jobs:\n" + (out or "  (none)"))

    # ---------- real estate / sales / legal / automation / finance ----------
    async def cmd_lead_add(self, rest):
        parts = [x.strip() for x in _unwrap(rest).split("|")]
        if not parts or not parts[0]:
            await self.ctx.display.put('Usage: lead-add "Name | contact | property ref"')
            return
        name = parts[0]
        contact = parts[1] if len(parts) > 1 else ""
        property_ref = parts[2] if len(parts) > 2 else ""
        await self.a["realestate"].add_lead(name, contact, property_ref)

    async def cmd_listing_add(self, rest):
        try:
            item, price, platform = [x.strip() for x in _unwrap(rest).split("|")]
            await self.a["sales"].add_listing(item, float(price.lstrip("$")), platform)
        except ValueError:
            await self.ctx.display.put('Usage: listing-add "Item | 250 | Platform"')

    async def cmd_deadline_add(self, rest):
        parts = [x.strip() for x in _unwrap(rest).split("|")]
        if len(parts) < 2:
            await self.ctx.display.put('Usage: deadline-add "Title | 2026-10-01"')
            return
        notes = parts[2] if len(parts) > 2 else ""
        await self.a["legal"].add_deadline(parts[0], parts[1], notes)

    async def cmd_recurring_add(self, rest):
        try:
            name, minutes, message = [x.strip() for x in _unwrap(rest).split("|", 2)]
            await self.a["automation"].add_recurring(name, int(minutes), message)
        except ValueError:
            await self.ctx.display.put('Usage: recurring-add "Name | 30 | Message"')

    async def cmd_finance_add(self, rest):
        parts = shlex.split(rest)
        if len(parts) < 2:
            await self.ctx.display.put('Usage: finance-add "Description" -50 [category]')
            return
        try:
            amount = float(parts[1])
        except ValueError:
            await self.ctx.display.put('Usage: finance-add "Description" -50 [category]')
            return
        category = parts[2] if len(parts) > 2 else "general"
        await self.a["finance"].add(parts[0], amount, category)

    # ---------- gmail intelligence ----------
    async def cmd_gmail_actions(self):
        await self.ctx.display.put(await self.a["gmail"].cmd_actions())

    async def cmd_gmail_push(self):
        await self.ctx.display.put(await self.a["gmail"].cmd_push())

    async def cmd_gmail_draft(self):
        await self.ctx.display.put(await self.a["gmail"].cmd_draft())

    # ---------- phone brokering ----------
    @staticmethod
    def _money(text: str) -> float:
        """'1.3m', '850k', '10k', '1,300,000' or '1300000' -> a number of UGX (0.0 if it is not an amount)."""
        m = re.fullmatch(r"(?:ugx|shs|ush)?\s*(\d+(?:\.\d+)?)\s*(m|k)?", (text or "").replace(",", "").strip().lower())
        if not m:
            return 0.0
        return float(m.group(1)) * {"m": 1_000_000, "k": 1_000}.get(m.group(2) or "", 1)

    async def cmd_ph_price(self, g):
        model_id, storage, buy, sell = g
        b, s_ = self._money(buy), self._money(sell)
        if not b or not s_:
            await self.ctx.display.put("[hub] Usage: ph-price <model_id> <storage_gb> <good_buy> <good_sell>   e.g. ph-price galaxy-s22 128 1.1m 1.25m")
            return
        await self.a["appraiser"].set_price(model_id, int(storage), b, s_)

    async def cmd_ph_want(self, rest):
        parts = [x.strip() for x in _unwrap(rest).split("|")]
        if len(parts) < 3 or not parts[2]:
            await self.ctx.display.put('[hub] Usage: ph-want "Name | contact | model storage | budget"   e.g. ph-want "Amina | 0752000777 | iphone 12 128 | 1.5m"')
            return
        await self.a["dealdesk"].want(parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else "")

    async def cmd_ph_close(self, g):
        deal_id, buy, sell, costs = g
        b, s_ = self._money(buy), self._money(sell)
        cost = self._money(costs) if costs else 0.0
        if not b or not s_:
            await self.ctx.display.put("[hub] Usage: ph-deal-close <deal_id> <buy> <sell> [costs]   e.g. ph-deal-close 1 1.2m 1.42m 20k")
            return
        await self.a["dealdesk"].close(int(deal_id), b, s_, cost)

    async def cmd_ph_run(self, run_all: bool):
        if run_all:
            await self.a["broker"].run_until_idle()
        else:
            await self.a["broker"].cycle()
