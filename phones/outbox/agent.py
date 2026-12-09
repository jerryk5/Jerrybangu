"""
Outbox: approve, then send. Nothing leaves without you (unless you turn autopilot on, and even then risky
messages are held). See README.md next to this file.
"""
from __future__ import annotations

import shutil
import time
from datetime import datetime, timedelta, timezone

from core.agent import BaseAgent
from phones import common as c
from phones.outbox import transports
from phones.outbox.checks import REPLY_KINDS, limits, presend

LIVE = ("draft", "approved", "held", "ready")


class OutboxAgent(BaseAgent):
    name, description = "outbox", "Pre-send check, your approval, daily cap, send window and kill switch for outgoing messages."

    # ---------------------------------------------------------------- time / switches
    def _now(self) -> datetime:
        return datetime.now(timezone(timedelta(hours=int(getattr(self.ctx.cfg, "phones_tz_offset", 3)))))

    def _day_start_ts(self) -> float:
        n = self._now()
        return n.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def _pause_file(self):
        return c.path(self.ctx.cfg, "outbox", "PAUSED")

    def is_paused(self) -> bool:
        return self._pause_file().exists()

    async def pause(self):
        self._pause_file().write_text("paused\n", encoding="utf-8")
        await self.say("PAUSED. Nothing will be sent until you run ph-resume.")

    async def resume(self):
        self._pause_file().unlink(missing_ok=True)
        await self.say("resumed. Approved messages will go out on the next ph-send.")

    # ---------------------------------------------------------------- queue
    async def list_queue(self):
        db = self.ctx.db
        msgs = [m for m in db.ph_msgs(direction="out")]
        by: dict[str, list] = {}
        for m in msgs:
            by.setdefault(m["status"], []).append(m)
        sent_today = db.ph_sent_since(self._day_start_ts())
        head = (f"OUTBOX{' (PAUSED)' if self.is_paused() else ''}  sent today {sent_today}/{self.ctx.cfg.phones_daily_cap}"
                f"  autopilot {'ON' if self.ctx.cfg.phones_autopilot else 'off'}")
        lines = [head]
        for st in ("draft", "held", "approved", "ready", "rejected"):
            rows = by.get(st, [])
            if not rows:
                continue
            lines.append(f"  {st.upper()} ({len(rows)})")
            for m in (rows[-5:] if st == "rejected" else rows):
                p = db.ph_prospect(m["prospect_id"]) or {}
                lines.append(f"    #{m['id']} {m['kind']} -> {p.get('name') or 'unnamed'} {p.get('contact', '')}"
                             + (f"  [{m['flags']}]" if m["flags"] and st in ("rejected", "held") else ""))
        if len(lines) == 1:
            lines.append("  (empty)")
        await self.say("\n".join(lines))

    async def cancel_for_prospect(self, pid: int, reason: str) -> int:
        n = 0
        for m in self.ctx.db.ph_msgs(direction="out", prospect_id=pid):
            if m["status"] in LIVE:
                self.ctx.db.ph_update_msg(m["id"], status="rejected", flags=reason)
                n += 1
        return n

    # ---------------------------------------------------------------- review (approval)
    async def review(self) -> dict:
        db, cfg = self.ctx.db, self.ctx.cfg
        drafts = [m for m in db.ph_msgs(status="draft", direction="out")]
        res = {"approved": 0, "rejected": 0, "held": 0}
        if not drafts:
            await self.say("no drafts waiting.")
            return res
        for m in drafts:
            fresh = db.ph_msg(m["id"])
            if fresh["status"] != "draft":      # cancelled while we were waiting on a human
                continue
            problems, holds = presend(cfg, db, fresh)
            p = db.ph_prospect(fresh["prospect_id"]) or {}
            if problems:
                self._reject(fresh, "; ".join(problems))
                res["rejected"] += 1
                await self.say(f"#{fresh['id']} rejected before approval: {'; '.join(problems)}")
                continue
            if cfg.phones_autopilot and not holds:
                db.ph_update_msg(fresh["id"], status="approved", flags="autopilot")
                res["approved"] += 1
                continue
            if holds:
                db.ph_update_msg(fresh["id"], flags="HOLD: " + "; ".join(holds))
            details = (f"{fresh['kind']} to {p.get('name') or 'unnamed'} ({p.get('contact', '')}):\n"
                       f"  \"{fresh['body']}\"" + (f"\n  HOLD: {'; '.join(holds)}" if holds else ""))
            ok = await self.act(f"send message #{fresh['id']}", details, risk="medium")
            if db.ph_msg(fresh["id"])["status"] != "draft":
                continue
            if ok:
                db.ph_update_msg(fresh["id"], status="approved", flags=("held, approved by you: " + "; ".join(holds)) if holds else "")
                res["approved"] += 1
            else:
                self._reject(fresh, "denied by you")
                res["rejected"] += 1
        await self.say(f"review done: {res['approved']} approved, {res['rejected']} rejected."
                       + ("\n  next: ph-send" if res["approved"] else ""))
        return res

    def _reject(self, m: dict, why: str):
        self.ctx.db.ph_update_msg(m["id"], status="rejected", flags=why)
        d = c.path(self.ctx.cfg, "outbox", "rejected")
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{m['id']}.txt").write_text(f"Rejected: {why}\n\n{m['body']}\n", encoding="utf-8")

    # ---------------------------------------------------------------- send
    async def send(self) -> dict:
        db, cfg = self.ctx.db, self.ctx.cfg
        res = {"sent": 0, "ready": 0, "rejected": 0, "waiting": 0}
        approved = [m for m in db.ph_msgs(status="approved", direction="out")]
        if not approved:
            await self.say("nothing approved to send.")
            return res
        if self.is_paused():
            await self.say(f"PAUSED: {len(approved)} approved message(s) are waiting. ph-resume to continue.")
            res["waiting"] = len(approved)
            return res
        lim = limits(cfg)
        now = self._now()
        in_window = int(cfg.phones_send_start) <= now.hour < int(cfg.phones_send_end)
        if lim.get("weekdays_only") and now.weekday() >= 5:
            in_window = False
        sent_today = db.ph_sent_since(self._day_start_ts())
        cap = int(cfg.phones_daily_cap)
        notes = []
        for m in approved:
            is_reply = m["kind"] in REPLY_KINDS
            problems, _ = presend(cfg, db, m)
            if problems:                      # something changed since approval (opt-out, blocklist...)
                self._reject(m, "failed the check at send time: " + "; ".join(problems))
                res["rejected"] += 1
                notes.append(f"#{m['id']} rejected at send time: {'; '.join(problems)}")
                continue
            if not is_reply and not in_window:
                res["waiting"] += 1
                continue
            if not is_reply and sent_today >= cap:
                res["waiting"] += 1
                continue
            p = db.ph_prospect(m["prospect_id"])
            out = transports.deliver(cfg, m, p)
            db.ph_update_msg(m["id"], status=out["status"], link=out["link"], sent_at=time.time())
            if not is_reply:
                sent_today += 1
            res[out["status"]] += 1
            if out["status"] == "sent":
                await self._after_sent(db.ph_msg(m["id"]))
        if res["waiting"]:
            why = "outside the send window" if not in_window else f"daily cap of {cap} reached"
            notes.append(f"{res['waiting']} message(s) waiting ({why}).")
        done = [f"{res['sent']} sent" if res["sent"] else "", f"{res['ready']} ready for you to tap" if res["ready"] else ""]
        await self.say("send: " + (", ".join(x for x in done if x) or "none went out")
                       + ("".join("\n  " + n for n in notes))
                       + ("\n  open phones/outbox/ready/ and tap each link, then ph-sent <id>" if res["ready"] else ""))
        if res["sent"] or res["ready"]:
            await self.publish("phones.msg.sent", "sent", {"sent": res["sent"], "ready": res["ready"]})
        return res

    async def mark_sent(self, mid: int) -> bool:
        db = self.ctx.db
        m = db.ph_msg(mid)
        if not m or m["direction"] != "out":
            await self.say(f"no outgoing message #{mid}.")
            return False
        if m["status"] != "ready":
            await self.say(f"message #{mid} is '{m['status']}', not 'ready'.")
            return False
        db.ph_update_msg(mid, status="sent", sent_at=m["sent_at"] or time.time())
        ready = c.path(self.ctx.cfg, "outbox", "ready", f"{mid}.txt")
        if ready.exists():
            sent_dir = c.path(self.ctx.cfg, "outbox", "sent")
            sent_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(ready), str(sent_dir / ready.name))
        await self._after_sent(db.ph_msg(mid))
        await self.say(f"message #{mid} marked sent.")
        return True

    async def _after_sent(self, m: dict):
        db = self.ctx.db
        if m.get("stock_id") and m["kind"] in ("seller_first_touch", "seller_first_touch_imei"):
            s = db.ph_stock(m["stock_id"])
            if s and s["stage"] in ("found", "appraised", "checked"):
                db.ph_update_stock(s["id"], stage="contacted")
        self.remember("sent", f"#{m['id']} {m['kind']}")
