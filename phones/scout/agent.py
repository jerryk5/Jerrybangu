"""
Scout: finds phones for sale. Turns pasted ads, WhatsApp chat exports and supplier price lists into
seller + phone records. Free, deterministic, never contacts anyone. See README.md next to this file.
"""
from __future__ import annotations

import csv
import io
import re
import shutil
import time

from core.agent import BaseAgent
from phones import common as c

DUP_DAYS = 14
_WA = re.compile(
    r"^\[?(\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}),?\s+(\d{1,2}:\d{2}(?::\d{2})?(?:\s?[APap][Mm])?)\]?\s*[-\u2013]?\s*"
    r"([^:]{1,40}?):\s*(.*)$")
_NAME = re.compile(r"\b(?i:call|contact|ask for|name is|i am|i'm)\s+([A-Z][a-z]{2,})\b")
_NOT_NAMES = {"now", "today", "asap", "me", "us", "the", "any", "only", "free", "fast", "here"}


def _name_from_text(txt: str) -> str:
    for m in _NAME.finditer(txt):
        if m.group(1).lower() not in _NOT_NAMES:
            return m.group(1)
    return ""


def _messages(text: str) -> list[dict]:
    """Split pasted text into messages: WhatsApp export lines start a message, other lines continue it,
    a blank line ends it. Lines starting with # are comments."""
    msgs: list[dict] = []
    cur = None
    for raw in (text or "").replace("\r", "").split("\n"):
        ln = raw.strip()
        if ln.startswith("#"):
            continue
        if not ln:
            cur = None
            continue
        m = _WA.match(ln)
        if m:
            cur = {"sender": m.group(3).strip(), "lines": [m.group(4).strip()]}
            msgs.append(cur)
        elif cur is not None:
            cur["lines"].append(ln)
        else:
            cur = {"sender": "", "lines": [ln]}
            msgs.append(cur)
    return msgs


class ScoutAgent(BaseAgent):
    name, description = "scout", "Finds phones for sale: turns pasted ads, WhatsApp exports and price lists into records."

    # ---------------------------------------------------------------- public
    async def found(self, text: str, source: str = "manual", label: str = "") -> dict:
        """Parse pasted text (one ad, many ads, or a chat export) and store what it finds."""
        msgs = _messages(text)
        env = self._env()
        sender_contacts: dict[str, str] = {}
        items: list[dict] = []
        unread: list[str] = []
        for m in msgs:
            whole = " ".join(m["lines"])
            found_contacts = c.find_contacts(whole)
            if found_contacts and m["sender"]:
                sender_contacts[m["sender"]] = found_contacts[0]
            contact = found_contacts[0] if found_contacts else sender_contacts.get(m["sender"], "")
            model_lines = [ln for ln in m["lines"] if env["ix"].find(ln)]
            if len(model_lines) >= 2:      # a dealer's list: one phone per line, shared seller
                items += [{"text": ln, "sender": m["sender"], "contact": contact} for ln in model_lines]
            elif model_lines or env["ix"].find(whole):
                items.append({"text": whole, "sender": m["sender"], "contact": contact})
            else:
                unread.append(whole[:80])
        return await self._store_all(items, unread, source, label, env)

    async def found_csv(self, raw_csv: str, source: str = "supplier_list", label: str = "") -> dict:
        rows = list(csv.DictReader(io.StringIO(raw_csv)))
        env = self._env()
        items, unread = [], []
        for r in rows:
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            item_name = r.get("item") or r.get("model") or r.get("phone") or ""
            storage = r.get("storage") or r.get("storage_gb") or ""
            parts = [item_name, f"{storage}gb" if storage.isdigit() else storage, r.get("condition", ""),
                     r.get("price") or r.get("asking") or "", f"IMEI {r['imei']}" if r.get("imei") else "",
                     r.get("location", "")]
            txt = " ".join(p for p in parts if p)
            if not env["ix"].find(txt):
                unread.append(txt[:80] or "(empty row)")
                continue
            items.append({"text": txt, "sender": r.get("seller") or r.get("name") or "",
                          "contact": c.norm_contact(r.get("contact") or r.get("phone_number") or "") or "",
                          "location": r.get("location", "")})
        return await self._store_all(items, unread, source, label, env)

    async def ingest_inbox(self, quiet_if_empty: bool = False) -> dict:
        """Read every .txt/.csv in scout/inbox/. Files go to processed/, or to failed/ with a reason."""
        cfg = self.ctx.cfg
        inbox, done, failed = (c.path(cfg, "scout", d) for d in ("inbox", "processed", "failed"))
        files = sorted(p for p in inbox.glob("*") if p.is_file() and p.suffix.lower() in (".txt", ".csv"))
        total = {"files": 0, "added": [], "dup": 0, "unread": 0, "failed": 0}
        if not files:
            if not quiet_if_empty:
                await self.say("inbox is empty (drop .txt / .csv files in phones/scout/inbox/).")
            return total
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for f in files:
            total["files"] += 1
            try:
                body = f.read_text(encoding="utf-8-sig")
                if f.suffix.lower() == ".csv":
                    res = await self.found_csv(body, "supplier_list", label=f.name)
                else:
                    src = "whatsapp_group" if any(_WA.match(ln.strip()) for ln in body.splitlines()) else "manual"
                    res = await self.found(body, src, label=f.name)
                reason = "" if (res["added"] or res["dup"]) else f"no phone models recognised ({res['unread']} unread lines)"
            except Exception as e:                                    # a bad file is a finding, not silence
                res, reason = {"added": [], "dup": 0, "unread": 0}, f"could not read: {e!r}"
            if reason:
                total["failed"] += 1
                shutil.move(str(f), str(failed / f.name))
                (failed / f"{f.name}.reason.txt").write_text(reason + "\n", encoding="utf-8")
                await self.say(f"{f.name}: moved to failed/ - {reason}")
            else:
                shutil.move(str(f), str(done / f"{stamp}_{f.name}"))
            total["added"] += res["added"]
            total["dup"] += res["dup"]
            total["unread"] += res["unread"]
        return total

    # ---------------------------------------------------------------- internals
    def _env(self) -> dict:
        cfg = self.ctx.cfg
        return {
            "ix": c.ModelIndex(cfg),
            "areas": (c.load_json(c.path(cfg, "scout", "data", "locations.json"), {}) or {}).get("areas", []),
            "sources": (c.load_json(c.path(cfg, "scout", "data", "sources.json"), {}) or {}).get("sources", {}),
            "usd": float(c.settings(cfg).get("usd_to_ugx", 3700)),
        }

    @staticmethod
    def _area(txt: str, areas: list[str]) -> str:
        low = txt.lower()
        for a in areas:
            if re.search(r"(?<![a-z])" + re.escape(a.lower()) + r"(?![a-z])", low):
                return a
        return ""

    async def _store_all(self, items, unread, source, label, env) -> dict:
        res = {"added": [], "dup": 0, "unread": len(unread)}
        sellers = set()
        lines = []
        now = time.time()
        for it in items:
            sid = self._store_one(it, source, env, now)
            if sid is None:
                res["dup"] += 1
                continue
            res["added"].append(sid)
            rec = self.ctx.db.ph_stock(sid)
            p = self.ctx.db.ph_prospect(rec["prospect_id"])
            sellers.add(p["id"])
            price = c.fmt_ugx(rec["asking"]) if rec["asking"] else "no price"
            lines.append(f"  #{sid} {rec['model_name']} {rec['storage_gb'] or '?'}GB - {price} - "
                         f"{p['name'] or 'unnamed'} {p['contact'] or '(no number)'}"
                         + (f" ({rec['location']})" if rec["location"] else ""))
        head = f"{label + ': ' if label else ''}found {len(res['added'])} phone(s) from {len(sellers)} seller(s)"
        extra = [f"{res['dup']} duplicate(s) skipped"] if res["dup"] else []
        if unread:
            extra.append(f"{len(unread)} line(s) unread, no phone model recognised, e.g. {unread[0]!r}")
        await self.say(head + (" (" + "; ".join(extra) + ")" if extra else "")
                       + ("\n" + "\n".join(lines[:12]) if lines else "")
                       + ("\n  ... and more" if len(lines) > 12 else "")
                       + ("\n  next: ph-appraise" if res["added"] else ""))
        if res["added"]:
            self.remember("found", f"{len(res['added'])} phone(s) from {len(sellers)} seller(s)")
            await self.publish("phones.stock.found", "found", {"ids": res["added"]})
        return res

    def _store_one(self, it: dict, source: str, env: dict, now: float):
        db, txt = self.ctx.db, c.line(it["text"])
        ix = env["ix"]
        model_id = ix.find(txt)
        if db.ph_find_dup_raw(txt, now - DUP_DAYS * 86400):
            return None
        contact = it.get("contact") or ""
        name = c.line(it.get("sender")) or _name_from_text(txt)
        area = it.get("location") or self._area(txt, env["areas"])
        existing = db.ph_prospect_by_contact(contact) if contact else None
        pid = db.ph_upsert_prospect("seller", name, contact, area, source)
        if existing is None:
            prior = env["sources"].get(source, {}).get("trust_prior")
            if prior is not None:
                db.ph_update_prospect(pid, trust=int(prior))
        clean = c.strip_ids(txt)
        prices = c.parse_prices(clean, env["usd"])
        asking = min(prices) if prices else 0.0
        storage = ix.storage(clean)
        if db.ph_find_dup_stock(pid, model_id, storage, asking, now - DUP_DAYS * 86400):
            return None
        return db.ph_add_stock(
            prospect_id=pid, raw_text=txt, model_id=model_id, brand=ix.brand(model_id, txt),
            model_name=ix.name(model_id), storage_gb=storage, asking=asking, imei=c.find_imei(txt),
            location=area, battery_pct=c.parse_battery(clean), stage="found")
