"""Part 7.3 - writer + outbox: drafts, the pre-send check, approval, caps, window, pause, transports."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harness import Approver, Checks, drain, make_ctx

from phones import common as c
from phones.outbox.checks import presend

T = Checks("part 7.3 write -> approve -> send")
MOSES = "Selling iPhone 12 128gb ex-UK, battery health 88%, clean, IMEI 490154203237518. 1.35m. Call Moses 0772 000 111. Ntinda."


async def pipeline(ctx, text):
    r = await ctx.agents["scout"].found(text)
    sid = r["added"][0]
    await ctx.agents["appraiser"].appraise(sid)
    await ctx.agents["verifier"].verify(sid)
    drain(ctx)
    return sid


def msgs(ctx, **kw):
    return ctx.db.ph_msgs(direction="out", **kw)


async def writer_tests():
    ctx, _, tmp = make_ctx()
    w = ctx.agents["writer"]
    sid = await pipeline(ctx, MOSES)

    r = await w.draft(sid)
    m = msgs(ctx)[0]
    T.ok(r["drafted"] == 1 and m["status"] == "draft" and m["kind"] == "seller_first_touch", "verified phone -> a first-touch draft")
    T.ok(m["body"] == "Hello Moses, I saw your iPhone 12 128GB. Is it still available? I can pay UGX 1,195,000 cash on pickup after checking it. - Jerry",
         "the draft reads exactly right (name, model, opening offer 1,195,000, sign-off)", m["body"])
    T.ok(m["stock_id"] == sid and m["prospect_id"] == ctx.db.ph_stock(sid)["prospect_id"], "draft is linked to the phone and the seller")
    drain(ctx)

    await w.draft()
    T.ok(len(msgs(ctx)) == 1, "drafting again does not create a duplicate")
    drain(ctx)

    g = await pipeline(ctx, "iphone 11 128gb ex uk 1m 0772000222")
    await w.draft(g)
    gm = [x for x in msgs(ctx) if x["stock_id"] == g][0]
    T.ok(gm["kind"] == "seller_first_touch_imei" and "*#06#" in gm["body"], "no IMEI yet -> the draft asks for the IMEI and photos")

    risky = await pipeline(ctx, "iphone 11 64gb ex uk urgent need cash no box 800k 0752000666")
    bad = await pipeline(ctx, "iphone 11 64gb icloud locked 400k 0772000444")
    res = await pipeline(ctx, "galaxy s22 128gb clean 900k 0703000111")
    out = await w.draft()
    drain(ctx)
    T.ok(out["needs_you"] == 1, "a risky phone is counted as 'needs you', not contacted")
    T.ok(not [x for x in msgs(ctx) if x["stock_id"] in (risky, bad, res)], "risky / invalid / no-price phones get no draft")

    cheap = await pipeline(ctx, "iphone 12 128gb clean imei 356938035643809 1m 0752000888")
    await w.draft(cheap)
    T.ok("UGX 1,000,000" in [x for x in msgs(ctx) if x["stock_id"] == cheap][0]["body"], "the offer never exceeds the asking price")

    shop = await pipeline(ctx, "City Mobile Hub: iphone 12 128gb clean imei 358240051111110 1.2m 0772000999")
    p = ctx.db.ph_stock(shop)["prospect_id"]
    ctx.db.ph_update_prospect(p, name="City Mobile Hub")
    await w.draft(shop)
    T.ok([x for x in msgs(ctx) if x["stock_id"] == shop][0]["body"].startswith("Hello City Mobile Hub,"), "a 3-word shop name is used whole")
    nn = await pipeline(ctx, "iphone 12 128gb clean imei 352099001761481 1.2m 0772000555")
    await w.draft(nn)
    T.ok([x for x in msgs(ctx) if x["stock_id"] == nn][0]["body"].startswith("Hello there,"), "no name -> 'Hello there'")

    opt = await pipeline(ctx, "iphone 12 128gb clean imei 359405082231117 1.2m 0772000556")
    ctx.db.ph_update_prospect(ctx.db.ph_stock(opt)["prospect_id"], optout=1)
    await w.draft(opt)
    T.ok(not [x for x in msgs(ctx) if x["stock_id"] == opt], "someone who opted out is never drafted for")
    drain(ctx)

    # a broken template is reported, not queued
    tpl = Path(ctx.cfg.phones_home) / "writer/templates/seller_first_touch.txt"
    good = tpl.read_text()
    tpl.write_text("Hello {seller_name} {nonsense_tag} for {model}")
    z = await pipeline(ctx, "iphone 12 128gb clean imei 353261100000000 1.2m 0772000557")
    await w.draft(z)
    T.ok(not [x for x in msgs(ctx) if x["stock_id"] == z] and "unfilled merge tag" in drain(ctx), "template with an unknown tag -> nothing queued, reason shown")
    tpl.write_text(good)

    # model polish: accepted only if it keeps the offer and breaks no rule
    ctx.cfg.openrouter_api_key = "fake"
    async def good_llm(system, user, temp=0.7):
        return "Hello Moses, I saw your iPhone 12 128GB, is it still available? I can pay UGX 1,195,000 cash on pickup after checking it. Thanks - Jerry"
    async def link_llm(system, user, temp=0.7):
        return "Hello Moses, iPhone 12 128GB UGX 1,195,000 see www.deals.com - Jerry"
    async def nooffer_llm(system, user, temp=0.7):
        return "Hello Moses, I saw your iPhone 12 128GB. Is it available? I will pay a fair price. - Jerry"
    async def none_llm(system, user, temp=0.7):
        return None
    tmpl_body = msgs(ctx)[0]["body"]
    for fake, expect_polished, label in ((good_llm, True, "a good model rewrite is used"),
                                          (link_llm, False, "a model draft with a link is rejected, template used"),
                                          (nooffer_llm, False, "a model draft that drops the offer is rejected, template used"),
                                          (none_llm, False, "model unavailable -> template used")):
        w._ask = fake
        for m_ in msgs(ctx):
            if m_["stock_id"] == sid:
                ctx.db.ph_update_msg(m_["id"], status="rejected")
        await w.draft(sid)
        body = [x for x in msgs(ctx) if x["stock_id"] == sid and x["status"] == "draft"][0]["body"]
        T.ok((body != tmpl_body) == expect_polished and (expect_polished or body == tmpl_body), label, body)
    T.ok(any(r["kind"] == "polish_rejected" for r in ctx.db.recall("writer", n=20)), "rejected model drafts are logged, not silent")
    ctx.cfg.openrouter_api_key = ""
    w._ask = type(w)._ask.__get__(w)

    # follow-ups
    ctx2, _, _ = make_ctx()
    w2 = ctx2.agents["writer"]
    s2 = await pipeline(ctx2, MOSES)
    await w2.draft(s2)
    first = msgs(ctx2)[0]
    p2 = first["prospect_id"]
    ctx2.db.ph_update_msg(first["id"], status="sent", sent_at=time.time() - 25 * 3600)
    ctx2.db.ph_update_stock(s2, stage="contacted")
    drain(ctx2)
    T.ok(await w2.draft_followups() == 1 and msgs(ctx2)[-1]["kind"] == "seller_followup", "25h of silence -> a follow-up draft")
    T.ok(await w2.draft_followups() == 0, "...and not a second one while that draft is waiting")
    fu = msgs(ctx2)[-1]
    ctx2.db.ph_update_msg(fu["id"], status="sent", sent_at=time.time() - 25 * 3600)
    T.ok(await w2.draft_followups() == 1, "a second follow-up after another quiet day")
    fu2 = msgs(ctx2)[-1]
    ctx2.db.ph_update_msg(fu2["id"], status="sent", sent_at=time.time() - 25 * 3600)
    T.ok(await w2.draft_followups() == 0, "never more than 2 follow-ups")
    ctx3, _, _ = make_ctx()
    w3 = ctx3.agents["writer"]
    s3 = await pipeline(ctx3, MOSES)
    await w3.draft(s3)
    f3 = msgs(ctx3)[0]
    ctx3.db.ph_update_stock(s3, stage="contacted")
    ctx3.db.ph_update_msg(f3["id"], status="sent", sent_at=time.time() - 5 * 3600)
    T.ok(await w3.draft_followups() == 0, "only 5h since the message -> no follow-up yet")
    ctx3.db.ph_update_msg(f3["id"], sent_at=time.time() - 30 * 3600)
    ctx3.db.ph_add_msg(prospect_id=f3["prospect_id"], stock_id=s3, direction="in", kind="reply", body="yes available", status="received")
    T.ok(await w3.draft_followups() == 0, "they replied -> no follow-up")
    drain(ctx2); drain(ctx3)


async def checks_tests():
    ctx, _, tmp = make_ctx()
    db, cfg = ctx.db, ctx.cfg
    sid = await pipeline(ctx, MOSES)
    st = db.ph_stock(sid)
    pid = st["prospect_id"]

    def p(body, kind="seller_counter", stock=sid, prospect=pid):
        return presend(cfg, db, {"prospect_id": prospect, "stock_id": stock, "kind": kind, "body": body})

    pr, ho = p("Hello Moses, can we do UGX 1,200,000? - Jerry")
    T.ok(pr == [] and ho == [], "a clean message passes with no holds")
    T.ok("unfilled merge tag" in "".join(p("Hello {seller_name}, offer {offer}")[0]), "unfilled {tag} blocked")
    T.ok("unfilled merge tag" in "".join(p("Hello [NAME], hi")[0]), "unfilled [TAG] blocked")
    T.ok("banned phrase" in "".join(p("Please send deposit first")[0]), "banned phrase blocked")
    T.ok("too long" in "".join(p("x" * 400)[0]), "over 320 characters blocked")
    T.ok("link" in "".join(p("see www.example.com for photos")[0]) and "link" in "".join(p("visit shop.co.ug now")[0]), "links blocked (www and bare domains)")
    T.ok("HTML" in "".join(p("<b>hello</b>")[0]), "HTML blocked")
    T.ok("empty" in "".join(p("   ")[0]), "empty blocked")
    T.ok("no such recipient" in "".join(p("hi", prospect=9999)[0]), "unknown recipient blocked")
    nc = db.ph_upsert_prospect("seller", "Walk-in", "")
    T.ok("valid phone number" in "".join(p("hi", prospect=nc)[0]), "recipient with no number blocked")
    db.ph_update_prospect(pid, optout=1)
    T.ok("opted out" in "".join(p("hi")[0]), "opted-out recipient blocked")
    db.ph_update_prospect(pid, optout=0)
    (Path(cfg.phones_home) / "verifier/data/blocklist_contacts.txt").write_text("+256772000111\n")
    T.ok("blocklist" in "".join(p("hi")[0]), "blocklisted recipient blocked")
    (Path(cfg.phones_home) / "verifier/data/blocklist_contacts.txt").write_text("")
    db.ph_update_stock(sid, chk="invalid")
    T.ok("invalid" in "".join(p("hi")[0]), "message about an invalid phone blocked")
    db.ph_update_stock(sid, chk="risky")
    T.ok("needs your decision" in "".join(p("hi")[0]), "seller message about a risky phone blocked")
    db.ph_update_stock(sid, chk="guess")
    T.ok(p("hi")[0] == [] and "verified" in "".join(p("hi", kind="buyer_offer")[0]), "unverified phone: fine to ask a seller, never offered to a buyer")
    db.ph_update_stock(sid, chk="verified")
    T.ok(p("hi", kind="buyer_offer")[0] == [], "verified phone can be offered to a buyer")

    _, h = p("Call my brother on 0701 555 666 about it")
    T.ok("not yours" in "".join(h), "quoting a stranger's phone number -> HOLD")
    s = Path(cfg.phones_home) / "shared/settings.json"
    d = json.loads(s.read_text()); d["my_numbers"] = ["0701 555 666"]; s.write_text(json.dumps(d))
    T.ok(p("Call me on 0701 555 666")[1] == [], "your own number is fine")
    for txt in ("Pay me a deposit please", "Send via mobile money", "I need an advance"):
        pr_, h_ = p(txt)
        T.ok(bool(pr_ or h_), f"money wording is blocked or held: {txt!r}")
    T.ok(p("I can pay UGX 1,195,000 cash on pickup after checking it.")[1] == [], "'pay cash on pickup' is not a money request")


async def outbox_tests():
    ctx, _, tmp = make_ctx()
    db, ob, w = ctx.db, ctx.agents["outbox"], ctx.agents["writer"]
    sid = await pipeline(ctx, MOSES)
    await w.draft(sid)
    drain(ctx)
    mid = msgs(ctx)[0]["id"]

    # denied
    async with Approver(ctx, lambda gid: False) as ap:
        r = await ob.review()
    T.ok(r["rejected"] == 1 and db.ph_msg(mid)["status"] == "rejected" and "denied" in db.ph_msg(mid)["flags"], "you deny -> rejected, reason recorded")
    drain(ctx)

    # a draft that fails the check is rejected without ever asking you
    bad = db.ph_add_msg(prospect_id=db.ph_stock(sid)["prospect_id"], stock_id=sid, direction="out", kind="seller_counter",
                        body="visit www.deals.com", status="draft")
    async with Approver(ctx) as ap:
        r = await ob.review()
    T.ok(db.ph_msg(bad)["status"] == "rejected" and ap.seen == [], "a draft with a link is rejected without bothering you")
    T.ok((tmp / f"phones/outbox/rejected/{bad}.txt").exists(), "and a note is saved in rejected/")
    drain(ctx)

    # approved -> manual transport makes a link and a file
    ctx.cfg.phones_transport = "manual"
    ok1 = db.ph_add_msg(prospect_id=db.ph_stock(sid)["prospect_id"], stock_id=sid, direction="out", kind="seller_first_touch",
                        body="Hello Moses, is the iPhone 12 128GB still available? - Jerry", status="draft")
    async with Approver(ctx) as ap:
        r = await ob.review()
    T.ok(r["approved"] == 1 and db.ph_msg(ok1)["status"] == "approved" and len(ap.seen) == 1, "you approve -> approved (the gate was asked once)")
    drain(ctx)
    s = await ob.send()
    m = db.ph_msg(ok1)
    T.ok(s["ready"] == 1 and m["status"] == "ready" and m["link"].startswith("https://wa.me/256772000111?text="), "manual transport -> 'ready' with a wa.me link")
    T.ok((tmp / f"phones/outbox/ready/{ok1}.txt").exists() and "ph-sent" in (tmp / f"phones/outbox/ready/{ok1}.txt").read_text(), "ready/ holds a copy-paste file")
    T.ok(db.ph_stock(sid)["stage"] == "checked", "not 'contacted' until you confirm you tapped send")
    T.ok(not await ob.mark_sent(9999) and not await ob.mark_sent(bad), "mark-sent refuses unknown or non-ready messages")
    T.ok(await ob.mark_sent(ok1) and db.ph_msg(ok1)["status"] == "sent" and db.ph_stock(sid)["stage"] == "contacted", "ph-sent -> sent, phone is now 'contacted'")
    T.ok(not (tmp / f"phones/outbox/ready/{ok1}.txt").exists() and (tmp / f"phones/outbox/sent/{ok1}.txt").exists(), "file moves ready/ -> sent/")
    drain(ctx)
    await ob.list_queue()
    T.ok("sent today 1/30" in drain(ctx), "queue shows today's count against the cap")


async def limits_tests():
    # daily cap, replies bypass it
    ctx, _, tmp = make_ctx(phones_daily_cap=2)
    db, ob = ctx.db, ctx.agents["outbox"]
    sids = []
    for i, imei in enumerate(("490154203237518", "356938035643809", "358240051111110")):
        sids.append(await pipeline(ctx, f"iphone 12 128gb clean imei {imei} 1.2m 07720001{i:02d}"))
        await ctx.agents["writer"].draft(sids[-1])
    drain(ctx)
    async with Approver(ctx):
        await ob.review()
    drain(ctx)
    reply = db.ph_add_msg(prospect_id=db.ph_stock(sids[0])["prospect_id"], stock_id=sids[0], direction="out",
                          kind="seller_counter", body="Best I can do is UGX 1,200,000. - Jerry", status="approved")
    r = await ob.send()
    out = drain(ctx)
    T.ok(r["sent"] == 3 and r["waiting"] == 1, "cap 2: two first-touches go, the third waits; the reply goes regardless", str(r))
    T.ok("daily cap of 2 reached" in out, "and it says why one is waiting")
    T.ok(db.ph_msg(reply)["status"] == "sent", "replies bypass the cap")

    # send window + weekdays_only
    ctx, _, tmp = make_ctx(phones_send_start=8, phones_send_end=20)
    db, ob = ctx.db, ctx.agents["outbox"]
    sid = await pipeline(ctx, MOSES)
    pid = db.ph_stock(sid)["prospect_id"]
    first = db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_first_touch", body="Hello Moses - Jerry", status="approved")
    rep = db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_meet", body="Great, let's meet - Jerry", status="approved")
    tz = timezone(timedelta(hours=3))
    ob._now = lambda: datetime.now(tz).replace(hour=22, minute=0)
    r = await ob.send()
    T.ok(db.ph_msg(first)["status"] == "approved" and db.ph_msg(rep)["status"] == "sent", "22:00 is outside 08-20: first-touch waits, the reply still goes")
    ob._now = lambda: datetime.now(tz).replace(hour=10, minute=0)
    await ob.send()
    T.ok(db.ph_msg(first)["status"] == "sent", "10:00 is inside the window: it goes")
    lim = Path(ctx.cfg.phones_home) / "outbox/data/limits.json"
    d = json.loads(lim.read_text()); d["weekdays_only"] = True; lim.write_text(json.dumps(d))
    nxt = db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_followup", body="Hello again - Jerry", status="approved")
    def saturday():
        n = datetime.now(tz).replace(hour=10, minute=0)
        return n + timedelta(days=(5 - n.weekday()) % 7)
    ob._now = saturday
    await ob.send()
    T.ok(db.ph_msg(nxt)["status"] == "approved", "weekdays_only: a Saturday holds first-touch messages")
    drain(ctx)

    # pause / resume
    ctx, _, tmp = make_ctx()
    db, ob = ctx.db, ctx.agents["outbox"]
    sid = await pipeline(ctx, MOSES)
    m = db.ph_add_msg(prospect_id=db.ph_stock(sid)["prospect_id"], stock_id=sid, direction="out", kind="seller_first_touch", body="Hello Moses - Jerry", status="approved")
    await ob.pause()
    r = await ob.send()
    T.ok(r["waiting"] == 1 and db.ph_msg(m)["status"] == "approved" and ob.is_paused(), "paused: nothing goes out")
    drain(ctx)
    await ob.list_queue()
    T.ok("PAUSED" in drain(ctx), "the queue view shows PAUSED")
    await ob.resume()
    await ob.send()
    T.ok(db.ph_msg(m)["status"] == "sent" and not ob.is_paused(), "resumed: it goes")

    # state can change between approval and sending
    m2 = db.ph_add_msg(prospect_id=db.ph_stock(sid)["prospect_id"], stock_id=sid, direction="out", kind="seller_followup", body="Hello again - Jerry", status="approved")
    db.ph_update_prospect(db.ph_stock(sid)["prospect_id"], optout=1)
    await ob.send()
    T.ok(db.ph_msg(m2)["status"] == "rejected" and "send time" in db.ph_msg(m2)["flags"], "opted out after approval -> rejected at send time")
    db.ph_update_prospect(db.ph_stock(sid)["prospect_id"], optout=0)
    live = db.ph_add_msg(prospect_id=db.ph_stock(sid)["prospect_id"], stock_id=sid, direction="out", kind="seller_followup", body="x - Jerry", status="draft")
    n = await ob.cancel_for_prospect(db.ph_stock(sid)["prospect_id"], "they said STOP")
    T.ok(n == 1 and db.ph_msg(live)["status"] == "rejected", "cancel_for_prospect clears their live messages")
    drain(ctx)


async def autopilot_tests():
    ctx, _, tmp = make_ctx(phones_autopilot=True)
    db, ob = ctx.db, ctx.agents["outbox"]
    sid = await pipeline(ctx, MOSES)
    pid = db.ph_stock(sid)["prospect_id"]
    clean = db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_first_touch", body="Hello Moses, still available? - Jerry", status="draft")
    held = db.ph_add_msg(prospect_id=pid, stock_id=sid, direction="out", kind="seller_counter", body="Call my friend on 0701 555 666 - Jerry", status="draft")
    async with Approver(ctx) as ap:
        await ob.review()
    T.ok(db.ph_msg(clean)["status"] == "approved" and db.ph_msg(clean)["flags"] == "autopilot", "autopilot: a clean message is approved without asking")
    hf = db.ph_msg(held)["flags"]
    T.ok(len(ap.seen) == 1 and db.ph_msg(held)["status"] == "approved" and "approved by you" in hf and "not yours" in hf,
         "autopilot: a held message still comes to you (asked once); the record says why it was held", hf)
    drain(ctx)


async def main():
    await writer_tests()
    await checks_tests()
    await outbox_tests()
    await limits_tests()
    await autopilot_tests()
    T.done()


if __name__ == "__main__":
    asyncio.run(main())
