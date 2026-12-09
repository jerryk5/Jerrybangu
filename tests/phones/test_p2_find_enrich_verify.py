"""Part 7.2 - scout -> appraiser -> verifier, offline, with hand-worked numbers."""
from __future__ import annotations

import asyncio
import json
import shutil

from harness import ROOT, Checks, drain, make_ctx

from phones import common as c
from phones.appraiser.agent import has_kw, offers

T = Checks("part 7.2 find -> enrich -> verify")
SAMPLES = ROOT / "phones" / "scout" / "data"
GOOD_IMEI = "490154203237518"


async def scout_tests():
    ctx, _, tmp = make_ctx()
    s = ctx.agents["scout"]

    r = await s.found("Selling iPhone 12 128gb ex-UK, battery health 88%, clean, IMEI 490154203237518. 1.35m. Call Moses 0772 000 111. Ntinda.")
    T.ok(len(r["added"]) == 1, "one pasted ad -> one phone")
    rec = ctx.db.ph_stock(r["added"][0])
    pr = ctx.db.ph_prospect(rec["prospect_id"])
    T.ok((rec["model_id"], rec["storage_gb"], rec["asking"], rec["imei"], rec["battery_pct"], rec["location"]) ==
         ("iphone-12", 128, 1350000.0, GOOD_IMEI, 88, "Ntinda"), "model, storage, price, IMEI, battery, area all read",
         str(dict(rec)))
    T.ok((pr["name"], pr["contact"], pr["trust"], pr["role"]) == ("Moses", "+256772000111", 50, "seller"), "seller: name, normalised number, manual trust 50")
    T.ok("found 1 phone(s)" in drain(ctx), "scout reports what it did")

    again = await s.found("Selling iPhone 12 128gb ex-UK, battery health 88%, clean, IMEI 490154203237518. 1.35m. Call Moses 0772 000 111. Ntinda.")
    T.ok(again["added"] == [] and again["dup"] == 1 and ctx.db.ph_count("ph_stock") == 1, "same ad again is a duplicate, not a second record")
    drain(ctx)

    r = await s.found((SAMPLES / "sample_listings.txt").read_text())
    T.ok(len(r["added"]) == 2 and r["dup"] == 1, "sample file: 3 ads, first already known, comment line ignored", str(r))
    recs = {ctx.db.ph_stock(i)["model_id"]: ctx.db.ph_stock(i) for i in r["added"]}
    T.ok(recs["iphone-11"]["asking"] == 650000 and recs["iphone-11"]["imei"] == "", "ad with 650k and no IMEI parsed")
    T.ok(recs["galaxy-a54"]["asking"] == 1280000 and ctx.db.ph_prospect(recs["galaxy-a54"]["prospect_id"])["contact"] == "+256752000333", "A54: 1.28m, number with spaces")
    drain(ctx)

    r = await s.found("good morning everyone, who has a charger?")
    T.ok(r["added"] == [] and r["unread"] == 1, "chatter with no phone is counted as unread, not dropped silently")
    T.ok("unread" in drain(ctx), "and the unread line is reported")

    r = await s.found("iPhone 13 $450 0703 000 999 Kampala")
    T.ok(ctx.db.ph_stock(r["added"][0])["asking"] == 1665000, "dollar price converted at the settings rate")

    r = await s.found("iPhone 11 64 650k 0701 999 888")
    T.ok(ctx.db.ph_stock(r["added"][0])["storage_gb"] == 64 and ctx.db.ph_stock(r["added"][0])["asking"] == 650000, "'iPhone 11 64 650k' -> 64GB at 650,000 (no 'gb' needed)")
    r = await s.found("tecno spark 10 128 used 250k")
    rec = ctx.db.ph_stock(r["added"][0])
    T.ok(ctx.db.ph_prospect(rec["prospect_id"])["contact"] == "" and rec["asking"] == 250000, "walk-in with no number is kept, number-less")
    r2 = await s.found("tecno spark 10 128 used 250k")
    T.ok(r2["dup"] == 1, "number-less ad pasted twice is still caught as a duplicate")
    drain(ctx)

    # inbox: WhatsApp export, supplier CSV, junk file
    shutil.copy(SAMPLES / "sample_whatsapp_export.txt", tmp / "phones/scout/inbox/group.txt")
    shutil.copy(SAMPLES / "sample_supplier.csv", tmp / "phones/scout/inbox/shop.csv")
    (tmp / "phones/scout/inbox/junk.txt").write_text("hello\nnothing here about phones\n")
    t = await s.ingest_inbox()
    out = drain(ctx)
    T.ok(t["files"] == 3 and t["failed"] == 1 and len(t["added"]) == 6, "inbox: 3 files, 1 failed, 6 phones (4 chat + 2 shop)", str(t))
    byname = {}
    for i in t["added"]:
        r_ = ctx.db.ph_stock(i)
        byname.setdefault(ctx.db.ph_prospect(r_["prospect_id"])["name"], []).append(r_)
    brian = byname["Brian Phones"]
    T.ok(sorted(x["model_id"] for x in brian) == ["infinix-hot-30", "tecno-camon-20", "tecno-spark-10"], "chat: a dealer's list lines become separate phones")
    T.ok({ctx.db.ph_prospect(x["prospect_id"])["contact"] for x in brian} == {"+256782000444"}, "chat: later lines inherit the seller's number from their earlier message")
    T.ok(ctx.db.ph_prospect(byname["Peter K"][0]["prospect_id"])["contact"] == "+256703000555", "chat: another sender, own number")
    T.ok(ctx.db.ph_prospect(brian[0]["prospect_id"])["trust"] == 50 and ctx.db.ph_prospect(byname["City Mobile Hub"][0]["prospect_id"])["trust"] == 55, "trust prior comes from the source (chat 50, supplier list 55)")
    shop = {x["model_id"]: x for x in byname["City Mobile Hub"]}
    T.ok(shop["galaxy-s21"]["asking"] == 1050000 and shop["iphone-xr"]["storage_gb"] == 64 and shop["iphone-xr"]["asking"] == 620000, "CSV rows parsed (1.05m, 64GB, 620k)")
    inbox = list((tmp / "phones/scout/inbox").glob("*"))
    T.ok(inbox == [], "inbox is emptied")
    T.ok(len(list((tmp / "phones/scout/processed").glob("*"))) == 2, "good files archived in processed/")
    T.ok((tmp / "phones/scout/failed/junk.txt").exists() and "no phone models" in (tmp / "phones/scout/failed/junk.txt.reason.txt").read_text(), "junk file kept in failed/ with a reason")
    T.ok("junk.txt: moved to failed/" in out, "and the failure is announced")
    e = await s.ingest_inbox()
    T.ok(e["files"] == 0, "empty inbox is a no-op")


async def appraiser_tests():
    ctx, _, tmp = make_ctx()
    s, a = ctx.agents["scout"], ctx.agents["appraiser"]

    async def one(text):
        r = await s.found(text)
        drain(ctx)
        sid = (r["added"] or [None])[0]
        await a.appraise(sid)
        return ctx.db.ph_stock(sid), drain(ctx)

    rec, out = await one("Selling iPhone 12 128gb ex-UK, battery health 88%, clean, IMEI 490154203237518. 1.35m. Call Moses 0772 000 111. Ntinda.")
    T.ok(rec["cond"] == "used_good" and rec["fair_buy"] == 1300000 and rec["est_resale"] == 1450000, "iPhone 12 128 ex-UK: good-used row (fair 1.30m, resale 1.45m)", str(dict(rec)))
    T.ok(rec["walk_away"] == 1315000, "walk-away = 1.45m x 0.92 - 15k overhead, floored to 5k = 1,315,000")
    T.ok(rec["est_margin"] == 85000 and rec["verdict"] == "negotiate", "asking 1.35m is over walk-away -> NEGOTIATE, margin 85,000")
    T.ok(offers(dict(rec), ctx.cfg)["open"] == 1195000.0, "opening offer = 92% of fair, to nearest 5k = 1,195,000")
    T.ok("low confidence: sample prices" in out and "NEGOTIATE" in out, "the printed appraisal carries the sample-prices warning", out)
    T.ok("low confidence: sample prices" in rec["price_ref"], "sample prices are flagged low confidence")
    T.ok(rec["stage"] == "appraised" and json.loads(rec["signals"]) == [] and rec["risk"] == 0, "stage appraised, no signals, risk 0")

    rec, _ = await one("iphone 12 128gb clean imei 490154203237518 1.2m 0772000111")
    T.ok(rec["verdict"] == "buy", "asking under walk-away -> BUY")

    rec, _ = await one("iphone 11 64gb ex uk 0701000222 300k")
    T.ok("too_cheap" in json.loads(rec["signals"]) and rec["risk"] >= 35, "300k for a ~850k phone -> too_cheap signal")
    T.ok("no_imei" in json.loads(rec["signals"]), "no IMEI -> no_imei signal")

    rec, _ = await one("iphone 11 64gb icloud locked 400k 0701000333")
    T.ok(rec["risk"] >= 100 and "icloud_locked" in json.loads(rec["signals"]), "iCloud lock is a hard signal (risk 100+)")
    rec, _ = await one("iphone 11 64gb no icloud lock 850k 0701000334")
    T.ok("icloud_locked" not in json.loads(rec["signals"]), "'no icloud lock' is not flagged")
    rec, _ = await one("iphone 11 64gb icloud lock free 850k 0701000335")
    T.ok("icloud_locked" not in json.loads(rec["signals"]), "'icloud lock free' is not flagged")
    T.ok(has_kw("it is icloud locked", "icloud lock") and not has_kw("not stolen", "stolen"), "negation helper")

    hi, _ = await one("iphone 12 128gb ex uk battery 88% 1.2m 0772000444")
    lo, _ = await one("iphone 12 128gb ex uk battery 72% 1.2m 0772000445")
    T.ok(lo["fair_buy"] < hi["fair_buy"] and "low_battery" in json.loads(lo["signals"]), "72% battery lowers the fair price and flags it")
    T.ok(lo["fair_buy"] == c.round_to(1300000 * 0.92, 5000), "low_battery -8% applied: 1.30m x 0.92 = 1,195,000", str(lo["fair_buy"]))

    bad, _ = await one("iphone 12 128gb cracked screen 700k 0772000446")
    T.ok(bad["cond"] == "faulty" and bad["fair_buy"] == c.round_to(1300000 * 0.88 * 0.5, 5000), "cracked -> faulty: good x 0.88 x 0.5 = 570,000", str(bad["fair_buy"]))
    nw, _ = await one("samsung a54 128gb brand new sealed 1.28m 0752000333")
    T.ok(nw["cond"] == "new" and nw["fair_buy"] == 1250000, "brand new uses the new-price columns")
    nc, _ = await one("iphone 13 256gb clean 2m 0703000999")
    T.ok("nearest storage" in nc["price_ref"] and nc["fair_buy"] == 1800000, "no 256GB row -> nearest (128GB) used, and it says so")
    rs, out = await one("galaxy s22 128gb clean 900k 0703000111")
    T.ok(rs["verdict"] == "research" and "ph-price galaxy-s22 128" in out, "model with no price row -> RESEARCH with the exact command to fix it")
    ps, _ = await one("iphone 12 128gb clean 5m 0772000447")
    T.ok(ps["verdict"] == "pass", "far above resale -> PASS")
    np_, out = await one("iphone 12 128gb clean imei 490154203237518 0772000448")
    T.ok(np_["verdict"] == "negotiate" and "n/a" in out, "no asking price -> NEGOTIATE (ask them for a price)")

    # price book editing
    ok = await a.set_price("galaxy-s22", 128, 1100000, 1250000)
    rows = c.load_csv(c.path(ctx.cfg, "shared", "price_book.csv"))
    T.ok(ok and any(r["model_id"] == "galaxy-s22" and r["source"] == "market" for r in rows), "ph-price adds a market row")
    await a.appraise(rs["id"])
    rs2 = ctx.db.ph_stock(rs["id"])
    T.ok(rs2["verdict"] != "research" and "sample" not in rs2["price_ref"], "re-appraisal now has a reference, no sample warning")
    await a.set_price("iphone-12", 128, 1250000, 1400000)
    rows = [r for r in c.load_csv(c.path(ctx.cfg, "shared", "price_book.csv")) if r["model_id"] == "iphone-12" and r["storage_gb"] == "128"]
    T.ok(len(rows) == 1 and rows[0]["good_buy"] == "1250000" and rows[0]["new_buy"] == "2300000", "updating a row replaces it (no duplicate) and keeps the new-price columns")
    raw = c.path(ctx.cfg, "shared", "price_book.csv").read_text()
    T.ok(raw.startswith("# SAMPLE PRICES") and "model_id,storage_gb" in raw, "comments and header survive an edit")
    drain(ctx)
    T.ok(not await a.set_price("nope-1", 64, 100000, 200000) and not await a.set_price("iphone-12", 128, 500000, 400000), "unknown model or sell<=buy refused")
    drain(ctx)
    T.ok(await a.appraise() == [] and "nothing to appraise" in drain(ctx), "appraise with nothing pending says so")


async def verifier_tests():
    ctx, _, tmp = make_ctx()
    s, a, v = ctx.agents["scout"], ctx.agents["appraiser"], ctx.agents["verifier"]

    async def check(text):
        r = await s.found(text)
        sid = r["added"][0]
        await a.appraise(sid)
        await v.verify(sid)
        drain(ctx)
        return ctx.db.ph_stock(sid)

    r = await check("iphone 12 128gb clean imei 490154203237518 1.2m 0772000111")
    T.ok(r["chk"] == "verified" and r["stage"] == "checked", "valid IMEI, no signs -> VERIFIED")
    g = await check("iphone 11 128gb ex uk 1m 0772000222")
    T.ok(g["chk"] == "guess" and "no IMEI" in g["notes"], "no IMEI -> GUESS")
    t = await check("iphone 11 128gb ex uk imei 490154203237519 1m 0772000333")
    T.ok(t["chk"] == "invalid" and "check-digit" in t["notes"], "one wrong IMEI digit -> INVALID")
    ic = await check("iphone 11 64gb icloud locked 400k 0772000444")
    T.ok(ic["chk"] == "invalid" and "icloud_locked" in ic["notes"], "iCloud lock -> INVALID (hard warning)")
    nc = await check("tecno spark 10 128 clean 300k")
    T.ok(nc["chk"] == "invalid" and "no contact" in nc["notes"], "no phone number -> INVALID")
    dup = await check("iphone 13 128gb clean imei 490154203237518 1.9m 0752000555")
    T.ok(dup["chk"] == "risky" and "also offered" in dup["notes"], "same IMEI from a different seller -> RISKY")
    sam = await check("iphone 11 64gb ex uk urgent need cash no box 800k 0752000666")
    T.ok(sam["chk"] == "risky" and "add up" in sam["notes"], "urgent + no IMEI + no box adds up -> RISKY")

    # trust floor
    p = ctx.db.ph_prospect_by_contact("+256772000111")
    ctx.db.ph_update_prospect(p["id"], trust=10)
    await v.verify(r["id"])
    drain(ctx)
    T.ok(ctx.db.ph_stock(r["id"])["chk"] == "risky" and "trust" in ctx.db.ph_stock(r["id"])["notes"], "clean listing from a low-trust seller -> RISKY")
    ctx.db.ph_update_prospect(p["id"], trust=50)

    # blocklists re-check live stock
    await v.block("contact", "0772 000 111")
    out = drain(ctx)
    T.ok(ctx.db.ph_stock(r["id"])["chk"] == "invalid" and "blocklist" in ctx.db.ph_stock(r["id"])["notes"], "ph-block contact turns that seller's phones INVALID at once")
    T.ok("+256772000111" in (tmp / "phones/verifier/data/blocklist_contacts.txt").read_text(), "and the number is saved in the blocklist file")
    await v.block("contact", "+256 772 000 111")
    T.ok((tmp / "phones/verifier/data/blocklist_contacts.txt").read_text().count("+256772000111") == 1, "blocking twice does not duplicate the line")
    await v.block("imei", "490154203237518")
    drain(ctx)
    T.ok(ctx.db.ph_stock(dup["id"])["chk"] == "invalid" and "IMEI is on your blocklist" in ctx.db.ph_stock(dup["id"])["notes"], "ph-block imei re-checks phones carrying it")
    T.ok(not await v.block("imei", "123") and not await v.block("contact", "abc") and not await v.block("what", "x"), "bad block arguments refused")
    drain(ctx)

    # a contacted phone is never pulled back to 'checked'
    ctx.db.ph_update_stock(g["id"], stage="contacted")
    await v.verify(g["id"])
    T.ok(ctx.db.ph_stock(g["id"])["stage"] == "contacted", "re-verifying a phone you already contacted keeps its stage")
    drain(ctx)
    T.ok(await v.verify() == [] and "nothing to verify" in drain(ctx), "verify with nothing pending says so")


async def main():
    await scout_tests()
    await appraiser_tests()
    await verifier_tests()
    T.done()


if __name__ == "__main__":
    asyncio.run(main())
