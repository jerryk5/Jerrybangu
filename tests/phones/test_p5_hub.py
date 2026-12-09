"""Part 7.5 - hub wiring: commands, docs vs routes, conductor, demo, advisory. Everything goes through the real router."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harness import ROOT, Approver, Checks, drain, make_ctx

from core.orchestrator import PH_ROUTES_DOC

T = Checks("part 7.5 hub wiring")
MOSES = "Selling iPhone 12 128gb ex-UK, battery health 88%, clean, IMEI 490154203237518. 1.35m. Call Moses 0772 000 111. Ntinda."
TOKEN = re.compile(r"\bph-[a-z]+(?:-[a-z]+)*")


def pattern_strings(orch):
    return [p for p, _ in orch.patterns]


async def docs_vs_routes():
    ctx, orch, _ = make_ctx()
    corpus = "\n".join(f.read_text(encoding="utf-8") for f in (ROOT / "phones").rglob("*.md"))
    doc_tokens = set(TOKEN.findall(corpus))
    pats = pattern_strings(orch)
    missing = [t for t in sorted(doc_tokens)
               if not any(re.match(r"\^" + re.escape(t) + r"(?:\$|\\s|\(\?)", p) for p in pats)]
    T.ok(not missing, f"all {len(doc_tokens)} ph- commands the docs mention are really routed", str(missing))
    help_tokens = set(TOKEN.findall(PH_ROUTES_DOC))
    T.ok(help_tokens == {re.sub(r"[^\w-]", "", t) for t in help_tokens} and help_tokens <= doc_tokens,
         "every command in `help` is explained in a README / use_cases", str(help_tokens - doc_tokens))
    routed = {m.group(1) for p in pats for m in [re.match(r"\^(ph-[a-z]+(?:-[a-z]+)*)", p)] if m}
    T.ok(routed <= help_tokens, "every routed ph- command is listed in `help`", str(routed - help_tokens))
    await orch.route("help")
    T.ok("ph-found" in drain(ctx) and "ph-demo" in PH_ROUTES_DOC, "`help` shows the phone commands")
    await orch.route("agents")
    out = drain(ctx)
    T.ok(all(n in out for n in ("scout", "appraiser", "verifier", "writer", "outbox", "replies", "dealdesk", "broker")), "`agents` lists all 8 phone agents")


async def session_through_router():
    ctx, orch, tmp = make_ctx()
    db, R = ctx.db, orch.route

    await R('ph-found "' + MOSES + '"')
    rec = db.ph_stock(1)
    T.ok(rec and not rec["raw_text"].startswith('"') and rec["model_id"] == "iphone-12", "ph-found: wrapping quotes are removed, phone stored")
    await R("ph-appraise")
    await R("ph-verify")
    out = drain(ctx)
    T.ok("NEGOTIATE" in out and "VERIFIED" in out, "ph-appraise then ph-verify print their results")
    await R("ph-stock")
    T.ok("PHONES (1)" in drain(ctx), "ph-stock lists it")
    await R("ph-draft")
    T.ok("drafted 1" in drain(ctx), "ph-draft")
    async with Approver(ctx) as ap:
        await R("ph-review")
    T.ok(len(ap.seen) == 1 and "1 approved" in drain(ctx), "ph-review asks once and approves")
    await R("ph-send")
    drain(ctx)
    T.ok(db.ph_msgs(status="sent", direction="out") and db.ph_stock(1)["stage"] == "contacted", "ph-send (dry run) -> sent, phone 'contacted'")
    await R("ph-outbox")
    T.ok("sent today 1/30" in drain(ctx), "ph-outbox")

    await R('ph-reply 1 "last price 1.5m"')
    T.ok("OBJECTION" in drain(ctx) and len([m for m in db.ph_msgs(status="draft", direction="out") if m["kind"] == "seller_counter"]) == 1, "ph-reply: quoted text handled, counter drafted")
    async with Approver(ctx):
        await R("ph-review")
    await R("ph-send")
    drain(ctx)

    await R('ph-want "Amina | 0752 000 777 | iphone 12 128 | 1.5m"')
    T.ok(db.ph_request(1)["max_budget"] == 1500000 and db.ph_request(1)["storage_gb"] == 128, "ph-want: parsed 'iphone 12 128' + 1.5m")
    await R("ph-match")
    T.ok("offer draft" in drain(ctx), "ph-match queues an offer")
    async with Approver(ctx):
        await R("ph-review")
    await R("ph-send")
    await R('ph-reply 2 "yes"')
    drain(ctx)
    await R("ph-deal 1 1")
    await R("ph-deal-stage 1 agreed")
    await R("ph-deal-stage 1 paid")
    await R("ph-deal-close 1 1.2m 1.42m 20k")
    out = drain(ctx)
    T.ok("deal #1 opened" in out and "CLOSED" in out and db.ph_deal(1)["profit"] == 200000, "deal opened, staged, closed via '1.2m 1.42m 20k': profit 200,000")
    await R("ph-numbers")
    await R("ph-deals")
    await R("finance")
    out = drain(ctx)
    T.ok("NUMBERS" in out and "UGX 200,000" in out and "[Phones] deal #1" in out, "ph-numbers, ph-deals and `finance` all show the result")

    # extras: block / pause / resume / sent
    await R("ph-block contact 0702 000 999")
    await R("ph-block imei 490154203237518")
    await R("ph-pause")
    T.ok(ctx.agents["outbox"].is_paused(), "ph-pause works through the router")
    T.ok("+256702000999" in (Path(ctx.cfg.phones_home) / "verifier/data/blocklist_contacts.txt").read_text()
         and "490154203237518" in (Path(ctx.cfg.phones_home) / "verifier/data/blocklist_imei.txt").read_text(), "ph-block contact / imei write the blocklists")
    await R("ph-resume")
    T.ok(not ctx.agents["outbox"].is_paused(), "ph-resume")
    drain(ctx)

    # usage messages instead of crashes
    for cmd, want in (("ph-price galaxy-s22 128 abc def", "Usage"), ('ph-want "just a name"', "Usage"),
                      ("ph-deal-close 1 abc def", "Usage"), ("ph-sent 999", "no outgoing message"),
                      ("ph-reply 999 hello", "no prospect"), ("ph-deal 999", "no phone"), ("ph-banana", "unknown command")):
        await R(cmd)
        T.ok(want in drain(ctx), f"`{cmd}` -> a clear message ({want!r}), no crash")
    await R("ph-price galaxy-s22 128 1.1m 1.25m")
    T.ok("added" in drain(ctx), "ph-price accepts 1.1m / 1.25m")


async def conductor_tests():
    # idle, and silent housekeeping
    ctx, orch, tmp = make_ctx()
    b = ctx.agents["broker"]
    r = await b.cycle()
    out = drain(ctx)
    T.ok(r["decision"] == "idle" and "cycle: idle (nothing waiting)" in out and "inbox is empty" not in out, "empty hub: idle, and the heartbeat does not nag about an empty inbox")

    # housekeeping + write in a single cycle, then the full chain
    (tmp / "phones/scout/inbox/ads.txt").write_text(MOSES + "\n")
    async with Approver(ctx):
        steps = await b.run_until_idle()
    names = [s["decision"] for s in steps]
    T.ok(names == ["write_drafts", "review_drafts", "send_approved", "idle"], "inbox file -> ingest+price+check+draft in ONE cycle, then review, send, idle", str(names))
    T.ok(ctx.db.ph_stock(1)["stage"] == "contacted" and not list((tmp / "phones/scout/inbox").glob("*.txt")), "and it really was ingested, priced, checked, drafted, approved and sent")
    drain(ctx)

    # priority order: replies > send > review > write
    ctx, orch, tmp = make_ctx()
    b, db = ctx.agents["broker"], ctx.db
    pid = db.ph_upsert_prospect("seller", "Moses", "+256772000111")
    sid = db.ph_add_stock(prospect_id=pid, model_id="iphone-12", model_name="iPhone 12", storage_gb=128, asking=1300000,
                          stage="contacted", chk="verified", verdict="negotiate", fair_buy=1300000, walk_away=1315000, est_resale=1450000)
    db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="in", kind="reply", body="yes still available", status="received")
    db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_meet", body="Great Moses, let's meet. - Jerry", status="approved")
    db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_followup", body="Hello again - Jerry", status="draft")
    order = []
    async with Approver(ctx):
        for _ in range(4):
            order.append((await b.cycle())["decision"])
    drain(ctx)
    T.ok(order[:3] == ["handle_replies", "send_approved", "review_drafts"], "priority: replies first, then send approved, then review drafts", str(order))

    # a stuck send does not starve the rest; paused is reported
    ctx, orch, tmp = make_ctx(phones_send_start=8, phones_send_end=20)
    b, db, ob = ctx.agents["broker"], ctx.db, ctx.agents["outbox"]
    tz = timezone(timedelta(hours=3))
    ob._now = lambda: datetime.now(tz).replace(hour=22, minute=0)
    pid = db.ph_upsert_prospect("seller", "Moses", "+256772000111")
    sid = db.ph_add_stock(prospect_id=pid, model_id="iphone-12", model_name="iPhone 12", storage_gb=128, stage="contacted", chk="verified")
    held = db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_first_touch", body="Hello Moses - Jerry", status="approved")
    db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_followup", body="Hello again - Jerry", status="draft")
    async with Approver(ctx):
        r = await b.cycle()
    T.ok(r["decision"] == "review_drafts" and db.ph_msg(held)["status"] == "approved", "approved message stuck outside the window does NOT block reviewing drafts")
    drain(ctx)
    await ob.pause()
    r = await b.cycle()
    T.ok("PAUSED" in drain(ctx), "when sending is paused the cycle says so")

    # busy guard + interval + needs-you line
    ctx, orch, tmp = make_ctx()
    b = ctx.agents["broker"]
    b._busy = True
    T.ok((await b.cycle())["decision"] == "busy" and "already running" in drain(ctx), "a second cycle while one is waiting on you is refused, not doubled")
    b._busy = False
    T.ok(b.interval is None, "default: no automatic cycles")
    ctx15, _, _ = make_ctx(phones_heartbeat_min=15)
    T.ok(ctx15.agents["broker"].interval == 900, "PHONES_HEARTBEAT_MIN=15 -> a cycle every 900 seconds")
    pid = ctx.db.ph_upsert_prospect("seller", "Moses", "+256772000111")
    ctx.db.ph_add_msg(prospect_id=pid, direction="in", kind="reply", body="does it have warranty?", status="needs_you")
    await b.cycle()
    T.ok("1 reply needs you" in drain(ctx), "the cycle line says '1 reply needs you' when one is waiting")
    ctx.db.ph_add_msg(prospect_id=pid, direction="in", kind="reply", body="and the box?", status="needs_you")
    await b.cycle()
    out = drain(ctx)
    T.ok("2 replies need you" in out, "the cycle line tells you how many replies are waiting on you", out)

    # reordering priorities.json changes the choice
    ctx, orch, tmp = make_ctx()
    b, db = ctx.agents["broker"], ctx.db
    pid = db.ph_upsert_prospect("seller", "Moses", "+256772000111")
    db.ph_add_msg(prospect_id=pid, direction="out", kind="seller_followup", body="Hello again - Jerry", status="draft")
    (tmp / "phones/scout/inbox/ads.txt").write_text(MOSES + "\n")
    pf = Path(ctx.cfg.phones_home) / "broker/data/priorities.json"
    async with Approver(ctx):
        first = (await b.cycle())["decision"]
    T.ok(first == "review_drafts", "default order: an existing draft is reviewed before new ones are written")
    ctx2, _, tmp2 = make_ctx()
    pid2 = ctx2.db.ph_upsert_prospect("seller", "Moses", "+256772000111")
    ctx2.db.ph_add_msg(prospect_id=pid2, direction="out", kind="seller_followup", body="Hello again - Jerry", status="draft")
    (tmp2 / "phones/scout/inbox/ads.txt").write_text(MOSES + "\n")
    (Path(ctx2.cfg.phones_home) / "broker/data/priorities.json").write_text(json.dumps({"order": ["write_drafts", "review_drafts"]}))
    async with Approver(ctx2):
        second = (await ctx2.agents["broker"].cycle())["decision"]
    T.ok(second == "write_drafts", "editing priorities.json (write before review) changes what the cycle does")
    drain(ctx); drain(ctx2)

    # advisory: a non-idle cycle shows up in the hub's `brief`
    ctx, orch, tmp = make_ctx()
    (tmp / "phones/scout/inbox/ads.txt").write_text(MOSES + "\n")
    await ctx.agents["broker"].cycle()
    drain(ctx)
    await orch.route("brief")
    T.ok("write_drafts" in drain(ctx), "`brief` includes the phone cycle")


async def demo_tests():
    ctx, orch, tmp = make_ctx()
    before = sorted(str(p.relative_to(tmp)) for p in tmp.rglob("*"))
    await orch.route("ph-demo")
    out1 = drain(ctx)
    after = sorted(str(p.relative_to(tmp)) for p in tmp.rglob("*"))
    T.ok(before == after, "demo leaves your real folder exactly as it was (no files in inbox, outbox, deals...)")
    T.ok(all(ctx.db.ph_count(t) == 0 for t in ("ph_prospects", "ph_stock", "ph_messages", "ph_deals", "ph_requests")) and ctx.db.txns() == [], "demo leaves your real database untouched: no invented sellers, no fake profit")
    for needle, label in (("throwaway", "says it is a throwaway"), ("counter at UGX 1,255,000", "Moses's counter is 1,255,000"),
                          ("UGX 1,280,000 it is", "meet-up confirms 1.28m"), ("CLOSED", "deal closes"),
                          ("profit UGX 150,000", "profit = 1.45m - 1.28m - 20k = 150,000"), ("[Phones] deal #1", "profit lands in the ledger"),
                          ("NUMBERS", "numbers shown"), ("NEEDS YOU", "a reply that needs a human is shown"),
                          ("risky", "a risky phone is shown and not contacted")):
        T.ok(needle in out1, f"demo: {label}", out1[-600:])
    # same result however your real files are set up
    p = Path(ctx.cfg.phones_home) / "shared/price_book.csv"
    p.write_text(p.read_text().replace("1300000", "9999000").replace("1450000", "19999000"))
    s = Path(ctx.cfg.phones_home) / "shared/settings.json"
    d = json.loads(s.read_text()); d["my_name"] = "Zed"; d["min_margin_pct"] = 40; s.write_text(json.dumps(d))
    await orch.route("ph-demo")
    out2 = drain(ctx)
    T.ok(out1 == out2, "demo output is identical even after you change your real price book and settings (it uses its own pristine data)")


async def main():
    await docs_vs_routes()
    await session_through_router()
    await conductor_tests()
    await demo_tests()
    T.done()


if __name__ == "__main__":
    asyncio.run(main())
