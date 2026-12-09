"""Part 7.1 - foundation: helpers, data files, database, folder structure and docs."""
from __future__ import annotations

import json
import re
from pathlib import Path

from harness import ROOT, Checks, make_ctx

from phones import FOLDERS
from phones import common as c

T = Checks("part 7.1 foundation")
PH = ROOT / "phones"


def helpers():
    T.ok(c.norm_contact("0772 123 456") == "+256772123456", "local 07xx number normalises")
    T.ok(c.norm_contact("772123456") == c.norm_contact("+256 772-123-456") == "+256772123456", "three spellings, one number")
    T.ok(c.norm_contact("12345") is None and c.norm_contact("") is None and c.norm_contact(None) is None, "junk is not a number")
    T.ok(c.norm_contact("+254 712 345 678") == "+254712345678", "other countries keep their code")
    T.ok(c.find_contacts("call 0772 000 111 or +256 701 000 222") == ["+256772000111", "+256701000222"], "finds several numbers in text")
    T.ok(c.find_contacts("IMEI 490154203237518 price 1,200,000") == [], "an IMEI or a price is never mistaken for a phone number")
    T.ok(c.imei_valid("490154203237518") and not c.imei_valid("490154203237519"), "IMEI check digit: right passes, one digit off fails")
    T.ok(not c.imei_valid("12345") and not c.imei_valid("49015420323751a"), "short / non-numeric IMEI fails")
    T.ok(c.find_imei("imei: 49 0154 2032 3751 8 ok") == "490154203237518", "finds a spaced, labelled IMEI")
    T.ok(c.find_imei("no number here") == "", "no IMEI -> empty")
    p = c.parse_prices("1.2m or 850k, $300, 1,250,000/= and 350000")
    T.ok(p == [1200000.0, 850000.0, 1110000.0, 1250000.0, 350000.0], "prices: m, k, $, commas, plain", str(p))
    T.ok(c.parse_prices("128gb 2023 model") == [], "storage and years are not prices")
    T.ok(c.parse_prices("call 0772123456") == [], "a phone number is not a price")
    T.ok(c.parse_storage("4gb ram 128gb rom") == 128 and c.parse_storage("1tb") == 1024 and c.parse_storage("8gb") == 0, "storage: picks the real one, ignores RAM")
    ix0 = c.ModelIndex(make_ctx()[0].cfg)
    T.ok(ix0.storage("iphone 12 128") == 128 and ix0.storage("iphone 11 64 650k") == 64 and ix0.storage("iphone 12 128gb") == 128, "storage with or without 'gb'")
    T.ok(ix0.storage("iphone 12 pro max") == 0 and ix0.storage("iphone 12 2,512,000") == 0 and ix0.storage("iphone 11 1.64m") == 0, "model numbers and prices are never read as storage")
    T.ok(ix0.storage("iphone 11 battery 64%") == 0, "a percentage is not storage")
    T.ok(c.parse_battery("battery health 87%") == 87 and c.parse_battery("92% battery") == 92 and c.parse_battery("new") == 0, "battery health")
    T.ok(c.round_to(1197000, 5000) == 1195000.0 and c.fmt_ugx(1350000) == "UGX 1,350,000", "rounding + UGX format")
    T.ok(c.wa_link("+256772000111", "Hi there").startswith("https://wa.me/256772000111?text=Hi%20there"), "wa.me link built")
    ctx, _, _ = make_ctx()
    ix = c.ModelIndex(ctx.cfg)
    T.ok(ix.find("selling iPhone 12 Pro Max 256gb") == "iphone-12-pro-max", "longest alias wins (12 Pro Max, not 12)")
    T.ok(ix.find("ex-uk iphone12 128g") == "iphone-12" and ix.find("Samsung A54 new") == "galaxy-a54", "messy spellings match")
    T.ok(ix.find("nokia 3310") == "" and ix.brand("", "nokia 3310") == "nokia", "unknown model still gets a brand")
    T.ok(ix.find("490154203237518 a540000") == "", "digits inside other numbers do not match a model")


def data_files():
    for f in PH.rglob("*.json"):
        json.loads(f.read_text(encoding="utf-8"))
    T.ok(True, "every JSON data file parses")
    ctx, _, _ = make_ctx()
    s = c.settings(ctx.cfg)
    T.ok(s["currency"] == "UGX" and s["min_margin_pct"] == 8 and s["round_to_ugx"] == 5000, "settings load with defaults")
    rows = c.load_csv(c.path(ctx.cfg, "shared", "price_book.csv"))
    ix = c.ModelIndex(ctx.cfg)
    T.ok(len(rows) >= 10 and all(r["model_id"] in ix.models for r in rows), "price book: every row names a known model")
    T.ok(all(r["source"] == "sample" for r in rows), "price book ships labelled as SAMPLE")
    T.ok(all(int(r["good_buy"]) < int(r["good_sell"]) for r in rows), "every sample row has sell > buy")
    T.ok(c.load_lines(PH / "outbox/data/banned_phrases.txt")[:2] == ["guaranteed", "100% safe"], "text lists skip comments")
    T.ok(c.load_json(PH / "nope.json", {"x": 1}) == {"x": 1}, "missing data file falls back (and is logged)")
    tmpl = {f.name for f in (PH / "writer/templates").glob("*.txt")}
    T.ok({"seller_first_touch.txt", "seller_first_touch_imei.txt", "seller_counter.txt", "seller_followup.txt",
          "seller_meet.txt", "seller_close.txt", "buyer_offer.txt", "buyer_followup.txt", "buyer_meet.txt"} <= tmpl, "all 9 writer templates exist")
    tags = set(json.loads((PH / "writer/data/merge_tags.json").read_text())["tags"])
    used = set()
    for f in (PH / "writer/templates").glob("*.txt"):
        used |= set(re.findall(r"\{(\w+)\}", f.read_text()))
    T.ok(used <= tags, "templates only use declared merge tags", str(used - tags))


def database():
    ctx, _, _ = make_ctx()
    db = ctx.db
    a = db.ph_upsert_prospect("seller", "Moses", "+256772000111", "Ntinda", "manual")
    b = db.ph_upsert_prospect("seller", "", "+256772000111")
    T.ok(a == b and db.ph_count("ph_prospects") == 1, "same contact -> same prospect")
    n1 = db.ph_upsert_prospect("seller", "Walk-in", "")
    n2 = db.ph_upsert_prospect("seller", "Walk-in", "")
    T.ok(n1 != n2, "no contact -> separate rows")
    sid = db.ph_add_stock(prospect_id=a, model_id="iphone-12", storage_gb=128, asking=1350000, signals=["urgent_sale"])
    db.ph_update_stock(sid, stage="appraised", signals=["urgent_sale", "no_imei"], fair_buy=1300000)
    r = db.ph_stock(sid)
    T.ok(r["stage"] == "appraised" and json.loads(r["signals"]) == ["urgent_sale", "no_imei"], "stock round-trips, signals stored as JSON")
    try:
        db.ph_update_stock(sid, bogus=1)
        T.ok(False, "unknown column must be refused")
    except ValueError:
        T.ok(True, "unknown column is refused (no SQL built from stray keys)")
    T.ok([x["id"] for x in db.ph_stock_list(stage="appraised")] == [sid] and db.ph_stock_list(stage="found") == [], "stock filtered by stage")
    T.ok(len(db.ph_find_dup_stock(a, "iphone-12", 128, 1350000, 0)) == 1, "duplicate lookup works")
    db.ph_update_stock(sid, imei="490154203237518")
    T.ok(len(db.ph_stock_by_imei("490154203237518")) == 1 and db.ph_stock_by_imei("") == [], "IMEI lookup (blank never matches)")
    mid = db.ph_add_msg(prospect_id=a, stock_id=sid, kind="first_touch", body="hi")
    db.ph_update_msg(mid, status="sent", sent_at=9999999999)
    T.ok(db.ph_msg(mid)["status"] == "sent" and db.ph_sent_since(0) == 1, "messages round-trip; sent counter works")
    rid = db.ph_add_request(prospect_id=a, model_id="iphone-12", max_budget=1500000)
    did = db.ph_add_deal(stock_id=sid, request_id=rid, stage="negotiating")
    db.ph_update_deal(did, stage="closed", profit=200000)
    T.ok(db.ph_deal(did)["profit"] == 200000 and db.ph_requests("open")[0]["id"] == rid, "requests and deals round-trip")
    try:
        db.ph_count("memory")
        T.ok(False, "ph_count must refuse non-phone tables")
    except ValueError:
        T.ok(True, "ph_count refuses other tables")


def structure_and_docs():
    for f in FOLDERS:
        d = PH / f
        T.ok(d.is_dir() and (d / "README.md").exists() and (d / "use_cases.md").exists(), f"{f}/ has README.md + use_cases.md")
        has_data = any(p.is_file() and p.name != ".gitkeep" for p in list(d.glob("data/*")) + list(d.glob("templates/*")))
        T.ok(has_data, f"{f}/ ships data the agent can use")
        T.ok(len((d / "use_cases.md").read_text().split("\n1.")) >= 2 and (d / "use_cases.md").read_text().count("\n") >= 6, f"{f}/use_cases.md has real scenarios")
    # every file path a README points at really exists
    bad = []
    for f in FOLDERS + ["."]:
        base = PH / f
        for ref in re.findall(r"`((?:data|templates|inbox|processed|failed|ready|sent|rejected|playbooks|deals|shared)/[^`\s<>*|]*)`", (base / "README.md").read_text()):
            if f == "." and ref in ("data/", "templates/"):
                continue   # the root README names these generically ("each agent has a data/ folder")
            target = (PH / ref) if ref.startswith("shared/") else (base / ref)
            if not target.exists():
                bad.append(f"{f}/README.md -> {ref}")
    T.ok(not bad, "every file or folder a README mentions exists", "\n".join(bad))


if __name__ == "__main__":
    helpers()
    data_files()
    database()
    structure_and_docs()
    T.done()
