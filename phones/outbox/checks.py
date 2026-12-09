"""
Deterministic pre-send check. No model involved. Used by the writer (so it never queues junk) and by the
outbox (the authoritative check, run again at review and again at send time).

presend() returns (problems, holds):
  problems = the message must not go out at all (it is rejected, with the reasons recorded)
  holds    = it may go out only if a human approves it, even in autopilot
"""
from __future__ import annotations

import re

from phones import common as c

TAG_RE = re.compile(r"\{\{?[A-Za-z_ ]+\}?\}|\[[A-Z][A-Z_ ]{2,}\]")
LINK_RE = re.compile(r"(?:https?://|www\.)\S+|\b[a-z0-9][a-z0-9\-]*\.(?:com|net|org|io|co|ug|me|ly|app|info|biz)\b", re.I)
HTML_RE = re.compile(r"</?[a-zA-Z][^>]*>")
MONEY_ASK = [re.compile(p, re.I) for p in (
    r"\b(?:send|transfer|wire)\b[^.?!]{0,25}\b(?:money|cash|deposit|payment|ugx|shs)\b",
    r"\bdeposit\b", r"\badvance\b",
    r"\bpay\b[^.?!]{0,12}\b(?:first|before|upfront|now)\b",
    r"\bmobile money\b|\bmomo\b|\bairtel money\b")]

SELLER_KINDS = {"seller_first_touch", "seller_first_touch_imei", "seller_counter", "seller_followup",
                "seller_meet", "seller_close", "seller_need_imei"}
BUYER_KINDS = {"buyer_offer", "buyer_followup", "buyer_meet"}
REPLY_KINDS = {"seller_counter", "seller_meet", "seller_close", "seller_need_imei", "buyer_meet"}   # answers to someone who wrote to you


def limits(cfg) -> dict:
    base = {"max_chars": 320, "max_links": 0, "max_followups_per_prospect": 2, "min_hours_between_followups": 24,
            "weekdays_only": False, "hold_unknown_phone_numbers": True, "hold_money_requests": True}
    base.update(c.load_json(c.path(cfg, "outbox", "data", "limits.json"), {}) or {})
    return base


def blocked_contacts(cfg) -> set[str]:
    out = set()
    for ln in c.load_lines(c.path(cfg, "verifier", "data", "blocklist_contacts.txt")):
        n = c.norm_contact(ln)
        if n:
            out.add(n)
    return out


def presend(cfg, db, msg: dict, body: str | None = None) -> tuple[list[str], list[str]]:
    body = msg.get("body", "") if body is None else body
    lim = limits(cfg)
    problems: list[str] = []
    holds: list[str] = []

    if not body.strip():
        problems.append("message is empty")
    if TAG_RE.search(body):
        problems.append(f"unfilled merge tag: {TAG_RE.search(body).group(0)}")
    low = body.lower()
    for ph in c.load_lines(c.path(cfg, "outbox", "data", "banned_phrases.txt")):
        if ph.lower() in low:
            problems.append(f"banned phrase: '{ph}'")
    if len(body) > int(lim["max_chars"]):
        problems.append(f"too long ({len(body)} > {lim['max_chars']} characters)")
    links = LINK_RE.findall(body)
    if len(links) > int(lim["max_links"]):
        problems.append(f"contains {len(links)} link(s)")
    if HTML_RE.search(body):
        problems.append("contains HTML")

    p = db.ph_prospect(msg["prospect_id"]) if msg.get("prospect_id") else None
    if not p:
        problems.append("no such recipient in the database")
    else:
        if not p["contact"] or c.norm_contact(p["contact"]) != p["contact"]:
            problems.append("recipient has no valid phone number")
        elif p["contact"] in blocked_contacts(cfg):
            problems.append("recipient is on your blocklist")
        if p["optout"]:
            problems.append("recipient opted out")

    kind = msg.get("kind", "")
    if msg.get("stock_id"):
        s = db.ph_stock(msg["stock_id"])
        if s is None:
            problems.append("phone record is missing")
        elif s["chk"] == "invalid":
            problems.append("phone is marked invalid")
        elif kind in SELLER_KINDS and s["chk"] not in ("verified", "guess"):
            problems.append(f"phone is '{s['chk'] or 'unchecked'}', needs your decision first")
        elif kind in BUYER_KINDS and s["chk"] != "verified":
            problems.append("only verified phones are offered to buyers")

    if lim.get("hold_unknown_phone_numbers", True):
        mine = {c.norm_contact(n) for n in c.settings(cfg).get("my_numbers", [])}
        stray = [n for n in c.find_contacts(body) if n not in mine]
        if stray:
            holds.append(f"quotes a phone number that is not yours ({stray[0]})")
    if lim.get("hold_money_requests", True) and any(rx.search(body) for rx in MONEY_ASK):
        holds.append("mentions deposits, advances or mobile-money payment")
    return problems, holds
