"""
SQLite persistence layer. Synchronous by design — every call here is fast
local disk I/O and the hub is a single-user tool, so there's no need to
push this through asyncio.

Your pasted docs only gave the property-management tables (units, assets,
readings, pm_tickets, invoices, technicians, jobs) as an ADDITION to an
existing schema. The `memory` table (per-agent recall) and `txns` table
(the ledger InvoiceAnalystAgent writes into) weren't included anywhere,
so they're added here — every other table below is copied from your docs
as-is.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent TEXT, kind TEXT, text TEXT, meta TEXT DEFAULT '{}', created_at REAL);

CREATE TABLE IF NOT EXISTS txns(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  description TEXT, amount REAL, category TEXT DEFAULT 'general', created_at REAL);

CREATE TABLE IF NOT EXISTS units(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label TEXT, tenant TEXT DEFAULT '', rent REAL DEFAULT 0,
  status TEXT DEFAULT 'occupied', lease_end TEXT DEFAULT '', created_at REAL);
CREATE TABLE IF NOT EXISTS assets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, unit_label TEXT DEFAULT '-', kind TEXT DEFAULT 'general',
  installed_year INTEGER DEFAULT 2010, last_service REAL DEFAULT 0,
  health INTEGER DEFAULT 90, created_at REAL);
CREATE TABLE IF NOT EXISTS readings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  asset_id INTEGER, temperature REAL DEFAULT 0, vibration REAL DEFAULT 0,
  runtime_hours REAL DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS pm_tickets(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  unit_label TEXT, tenant TEXT DEFAULT '', issue TEXT,
  priority TEXT DEFAULT 'normal', status TEXT DEFAULT 'open',
  asset_id INTEGER, created_at REAL, closed_at REAL);
CREATE TABLE IF NOT EXISTS invoices(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  vendor TEXT, amount REAL, ticket_id INTEGER,
  due_date TEXT DEFAULT '', flagged TEXT DEFAULT '', created_at REAL);
CREATE TABLE IF NOT EXISTS technicians(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, skills TEXT DEFAULT '', hourly_rate REAL DEFAULT 60);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id INTEGER, tech_id INTEGER, slot TEXT,
  cost_estimate REAL DEFAULT 0, status TEXT DEFAULT 'scheduled', created_at REAL);

CREATE TABLE IF NOT EXISTS leads(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, contact TEXT DEFAULT '', property_ref TEXT DEFAULT '',
  stage TEXT DEFAULT 'new', notes TEXT DEFAULT '', created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS listings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  item TEXT, price REAL DEFAULT 0, platform TEXT DEFAULT '',
  status TEXT DEFAULT 'active', created_at REAL);
CREATE TABLE IF NOT EXISTS deadlines(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT, due_date TEXT, notes TEXT DEFAULT '', done INTEGER DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS recurring_tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, interval_minutes INTEGER, message TEXT, last_run REAL DEFAULT 0, created_at REAL);

CREATE TABLE IF NOT EXISTS emails(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  gmail_id TEXT UNIQUE,
  sender TEXT, subject TEXT, body TEXT,
  category TEXT DEFAULT 'other',
  summary TEXT,
  processed_at REAL);

CREATE TABLE IF NOT EXISTS action_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email_id INTEGER,
  item TEXT,
  pushed_to_github INTEGER DEFAULT 0,
  linkedin_draft TEXT DEFAULT '',
  created_at REAL);

CREATE TABLE IF NOT EXISTS github_alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  external_id TEXT UNIQUE,
  repo TEXT, alert_type TEXT, severity TEXT, title TEXT, url TEXT,
  state TEXT DEFAULT 'open', detected_at TEXT,
  base44_synced INTEGER DEFAULT 0, created_at REAL);

CREATE TABLE IF NOT EXISTS ph_prospects(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  role TEXT DEFAULT 'seller', name TEXT DEFAULT '', contact TEXT DEFAULT '',
  location TEXT DEFAULT '', source TEXT DEFAULT '', trust INTEGER DEFAULT 50,
  optout INTEGER DEFAULT 0, notes TEXT DEFAULT '', created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS ph_stock(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  prospect_id INTEGER, raw_text TEXT DEFAULT '', model_id TEXT DEFAULT '', brand TEXT DEFAULT '',
  model_name TEXT DEFAULT '', storage_gb INTEGER DEFAULT 0, cond TEXT DEFAULT '',
  asking REAL DEFAULT 0, imei TEXT DEFAULT '', location TEXT DEFAULT '', battery_pct INTEGER DEFAULT 0,
  stage TEXT DEFAULT 'found', verdict TEXT DEFAULT '', chk TEXT DEFAULT '',
  signals TEXT DEFAULT '[]', risk INTEGER DEFAULT 0, fair_buy REAL DEFAULT 0, walk_away REAL DEFAULT 0,
  est_resale REAL DEFAULT 0, est_margin REAL DEFAULT 0, price_ref TEXT DEFAULT '', notes TEXT DEFAULT '',
  created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS ph_requests(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  prospect_id INTEGER, model_id TEXT DEFAULT '', wanted_text TEXT DEFAULT '', storage_gb INTEGER DEFAULT 0,
  max_budget REAL DEFAULT 0, status TEXT DEFAULT 'open', notes TEXT DEFAULT '', created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS ph_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  prospect_id INTEGER, stock_id INTEGER, request_id INTEGER,
  direction TEXT DEFAULT 'out', kind TEXT DEFAULT '', body TEXT DEFAULT '',
  status TEXT DEFAULT 'draft', flags TEXT DEFAULT '', link TEXT DEFAULT '', intent TEXT DEFAULT '',
  created_at REAL, updated_at REAL, sent_at REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS ph_deals(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  stock_id INTEGER, request_id INTEGER, seller_id INTEGER, buyer_id INTEGER,
  buy_price REAL DEFAULT 0, sell_price REAL DEFAULT 0, costs REAL DEFAULT 0, profit REAL DEFAULT 0,
  stage TEXT DEFAULT 'negotiating', notes TEXT DEFAULT '', created_at REAL, updated_at REAL);
"""


class DB:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def _x(self, sql, params=()):
        cur = self.conn.execute(sql, params)
        self.conn.commit()
        return cur.lastrowid

    def _q(self, sql, params=()):
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def close(self):
        """Close the database connection."""
        try:
            self.conn.close()
        except Exception:
            pass

    # ---------- memory (added — referenced by BaseAgent.remember/recall) ----------
    def remember(self, agent, kind, text, meta=None):
        return self._x(
            "INSERT INTO memory(agent,kind,text,meta,created_at) VALUES(?,?,?,?,?)",
            (agent, kind, text, json.dumps(meta or {}), time.time()))

    def recall(self, agent, kind=None, n=10):
        if kind:
            return self._q(
                "SELECT * FROM memory WHERE agent=? AND kind=? ORDER BY id DESC LIMIT ?",
                (agent, kind, n))
        return self._q("SELECT * FROM memory WHERE agent=? ORDER BY id DESC LIMIT ?", (agent, n))

    # ---------- ledger (added — referenced by InvoiceAnalystAgent.log) ----------
    def add_txn(self, description, amount, category="general"):
        return self._x(
            "INSERT INTO txns(description,amount,category,created_at) VALUES(?,?,?,?)",
            (description, amount, category, time.time()))

    def txns(self, limit=200):
        return self._q("SELECT * FROM txns ORDER BY id DESC LIMIT ?", (limit,))

    # ---------- property management (from your doc, unchanged) ----------
    def add_unit(self, label, tenant="", rent=0, status="occupied", lease_end=""):
        return self._x(
            "INSERT INTO units(label,tenant,rent,status,lease_end,created_at) VALUES(?,?,?,?,?,?)",
            (label, tenant, rent, status, lease_end, time.time()))

    def units(self):
        return self._q("SELECT * FROM units ORDER BY id")

    def add_asset(self, name, unit, kind, year):
        return self._x(
            "INSERT INTO assets(name,unit_label,kind,installed_year,last_service,health,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (name, unit, kind, year, time.time() - 180 * 86400, 90, time.time()))

    def assets(self):
        return self._q("SELECT * FROM assets ORDER BY id")

    def set_asset_health(self, aid, h):
        self._x("UPDATE assets SET health=? WHERE id=?", (max(0, min(100, int(h))), aid))

    def add_reading(self, aid, temp, vib, hours):
        return self._x(
            "INSERT INTO readings(asset_id,temperature,vibration,runtime_hours,created_at) VALUES(?,?,?,?,?)",
            (aid, temp, vib, hours, time.time()))

    def recent_readings(self, aid, n=2):
        return self._q("SELECT * FROM readings WHERE asset_id=? ORDER BY id DESC LIMIT ?", (aid, n))

    def add_ticket(self, unit, tenant, issue, priority, asset_id=None):
        return self._x(
            "INSERT INTO pm_tickets(unit_label,tenant,issue,priority,asset_id,created_at) VALUES(?,?,?,?,?,?)",
            (unit, tenant, issue[:500], priority, asset_id, time.time()))

    def get_ticket(self, i):
        r = self._q("SELECT * FROM pm_tickets WHERE id=?", (i,))
        return r[0] if r else None

    def tickets(self, limit=200):
        return self._q("SELECT * FROM pm_tickets ORDER BY id DESC LIMIT ?", (limit,))

    def set_ticket_status(self, i, status):
        self._x(
            "UPDATE pm_tickets SET status=?, closed_at=? WHERE id=?",
            (status, time.time() if status == "done" else None, i))

    def add_invoice(self, vendor, amount, ticket_id, due, flags):
        return self._x(
            "INSERT INTO invoices(vendor,amount,ticket_id,due_date,flagged,created_at) VALUES(?,?,?,?,?,?)",
            (vendor, amount, ticket_id, due or "", "; ".join(flags), time.time()))

    def invoices(self, limit=100):
        return self._q("SELECT * FROM invoices ORDER BY id DESC LIMIT ?", (limit,))

    def add_tech(self, name, skills, rate):
        return self._x("INSERT INTO technicians(name,skills,hourly_rate) VALUES(?,?,?)", (name, skills, rate))

    def techs(self):
        return self._q("SELECT * FROM technicians ORDER BY id")

    def add_job(self, ticket_id, tech_id, slot, cost_est):
        return self._x(
            "INSERT INTO jobs(ticket_id,tech_id,slot,cost_estimate,created_at) VALUES(?,?,?,?,?)",
            (ticket_id, tech_id, slot, cost_est, time.time()))

    def jobs(self, limit=20):
        return self._q(
            "SELECT j.*, t.name AS tech_name FROM jobs j LEFT JOIN technicians t ON t.id = j.tech_id "
            "ORDER BY j.id DESC LIMIT ?", (limit,))

    # ---------- real estate leads (new — backs RealEstateAgent) ----------
    def add_lead(self, name, contact, property_ref, stage="new", notes=""):
        now = time.time()
        return self._x(
            "INSERT INTO leads(name,contact,property_ref,stage,notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (name, contact, property_ref, stage, notes, now, now))

    def set_lead_stage(self, lid, stage):
        self._x("UPDATE leads SET stage=?, updated_at=? WHERE id=?", (stage, time.time(), lid))

    def leads(self, limit=200):
        return self._q("SELECT * FROM leads ORDER BY id DESC LIMIT ?", (limit,))

    # ---------- sales listings (new — backs SalesAgent) ----------
    def add_listing(self, item, price, platform, status="active"):
        return self._x(
            "INSERT INTO listings(item,price,platform,status,created_at) VALUES(?,?,?,?,?)",
            (item, price, platform, status, time.time()))

    def set_listing_status(self, lid, status):
        self._x("UPDATE listings SET status=? WHERE id=?", (status, lid))

    def listings(self, limit=200):
        return self._q("SELECT * FROM listings ORDER BY id DESC LIMIT ?", (limit,))

    # ---------- deadlines (new — backs LegalAgent) ----------
    def add_deadline(self, title, due_date, notes=""):
        return self._x(
            "INSERT INTO deadlines(title,due_date,notes,created_at) VALUES(?,?,?,?)",
            (title, due_date, notes, time.time()))

    def mark_deadline_done(self, did):
        self._x("UPDATE deadlines SET done=1 WHERE id=?", (did,))

    def deadlines(self, include_done=False):
        if include_done:
            return self._q("SELECT * FROM deadlines ORDER BY due_date")
        return self._q("SELECT * FROM deadlines WHERE done=0 ORDER BY due_date")

    # ---------- recurring tasks (new — backs AutomationAgent) ----------
    def add_recurring(self, name, interval_minutes, message):
        return self._x(
            "INSERT INTO recurring_tasks(name,interval_minutes,message,last_run,created_at) VALUES(?,?,?,?,?)",
            (name, interval_minutes, message, 0, time.time()))

    def recurring_tasks(self):
        return self._q("SELECT * FROM recurring_tasks ORDER BY id")

    def mark_recurring_run(self, tid, when):
        self._x("UPDATE recurring_tasks SET last_run=? WHERE id=?", (when, tid))

    # ---------- gmail intelligence (new — backs GmailAgent) ----------
    def upsert_email(self, gmail_id, sender, subject, body, category="other", summary=""):
        now = time.time()
        self._x(
            "INSERT INTO emails(gmail_id,sender,subject,body,category,summary,processed_at) "
            "VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(gmail_id) DO UPDATE SET "
            "sender=excluded.sender, subject=excluded.subject, body=excluded.body, "
            "category=excluded.category, summary=excluded.summary, processed_at=excluded.processed_at",
            (gmail_id, sender, subject, body, category, summary, now))
        # return the row id (SQLite doesn't expose it after ON CONFLICT in older versions,
        # so we re-query)
        row = self._q("SELECT id FROM emails WHERE gmail_id=?", (gmail_id,))
        return row[0]["id"] if row else None

    def emails(self, limit=200, category=None, processed=True):
        sql = "SELECT * FROM emails WHERE 1=1"
        params = []
        if category:
            sql += " AND category=?"
            params.append(category)
        if processed:
            sql += " AND processed_at IS NOT NULL"
        sql += " ORDER BY processed_at DESC LIMIT ?"
        params.append(limit)
        return self._q(sql, params)

    def unprocessed_emails(self):
        return self._q("SELECT * FROM emails WHERE processed_at IS NULL ORDER BY id")

    def add_action_item(self, email_id, item, linkedin_draft=""):
        return self._x(
            "INSERT INTO action_items(email_id,item,linkedin_draft,created_at) VALUES(?,?,?,?)",
            (email_id, item, linkedin_draft, time.time()))

    def action_items(self, pending_github_only=False, limit=200):
        sql = "SELECT ai.*, e.subject AS email_subject, e.sender AS email_sender "
        sql += "FROM action_items ai LEFT JOIN emails e ON e.id = ai.email_id"
        if pending_github_only:
            sql += " WHERE ai.pushed_to_github = 0"
        sql += " ORDER BY ai.created_at DESC LIMIT ?"
        return self._q(sql, (limit,))

    def mark_action_pushed(self, item_id):
        self._x("UPDATE action_items SET pushed_to_github=1 WHERE id=?", (item_id,))

    def update_action_linkedin(self, item_id, draft):
        self._x("UPDATE action_items SET linkedin_draft=? WHERE id=?", (draft, item_id))

    def upsert_github_alert(self, external_id, repo, alert_type, severity, title, url, state, detected_at):
        """Store a new alert or refresh the state/details of one already seen."""
        existing = self._q("SELECT id FROM github_alerts WHERE external_id=?", (external_id,))
        if existing:
            self._x(
                "UPDATE github_alerts SET state=?, severity=?, title=?, url=? WHERE external_id=?",
                (state, severity, title, url, external_id),
            )
            return False
        self._x(
            "INSERT INTO github_alerts(external_id,repo,alert_type,severity,title,url,state,detected_at,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (external_id, repo, alert_type, severity, title, url, state, detected_at, time.time()),
        )
        return True

    def mark_github_alert_synced(self, external_id):
        self._x("UPDATE github_alerts SET base44_synced=1 WHERE external_id=?", (external_id,))

    def github_alerts(self, state=None, limit=200):
        if state:
            return self._q(
                "SELECT * FROM github_alerts WHERE state=? ORDER BY id DESC LIMIT ?",
                (state, limit),
            )
        return self._q("SELECT * FROM github_alerts ORDER BY id DESC LIMIT ?", (limit,))

    _PH_COLS = {
            "ph_prospects": {"role", "name", "contact", "location", "source", "trust", "optout", "notes"},
            "ph_stock": {"prospect_id", "raw_text", "model_id", "brand", "model_name", "storage_gb", "cond", "asking",
                         "imei", "location", "battery_pct", "stage", "verdict", "chk", "signals", "risk", "fair_buy",
                         "walk_away", "est_resale", "est_margin", "price_ref", "notes"},
            "ph_requests": {"prospect_id", "model_id", "wanted_text", "storage_gb", "max_budget", "status", "notes"},
            "ph_messages": {"prospect_id", "stock_id", "request_id", "direction", "kind", "body", "status", "flags",
                            "link", "intent", "sent_at"},
            "ph_deals": {"stock_id", "request_id", "seller_id", "buyer_id", "buy_price", "sell_price", "costs",
                         "profit", "stage", "notes"},
        }

    def _ph_insert(self, table, **fields):
            bad = set(fields) - self._PH_COLS[table]
            if bad:
                raise ValueError(f"{table}: unknown column(s) {sorted(bad)}")
            now = time.time()
            fields["created_at"] = now
            fields["updated_at"] = now
            cols = ",".join(fields)
            marks = ",".join("?" * len(fields))
            return self._x(f"INSERT INTO {table}({cols}) VALUES({marks})", tuple(fields.values()))

    def _ph_update(self, table, rid, **fields):
            bad = set(fields) - self._PH_COLS[table]
            if bad:
                raise ValueError(f"{table}: unknown column(s) {sorted(bad)}")
            if not fields:
                return
            fields["updated_at"] = time.time()
            sets = ",".join(f"{k}=?" for k in fields)
            self._x(f"UPDATE {table} SET {sets} WHERE id=?", tuple(fields.values()) + (rid,))

    def _ph_one(self, table, rid):
            r = self._q(f"SELECT * FROM {table} WHERE id=?", (rid,))
            return r[0] if r else None

    def ph_count(self, table, where="", params=()):
            if table not in self._PH_COLS:
                raise ValueError(f"unknown table {table}")
            sql = f"SELECT COUNT(*) AS n FROM {table}" + (f" WHERE {where}" if where else "")
            return self._q(sql, params)[0]["n"]

    def ph_upsert_prospect(self, role, name, contact, location="", source=""):
            """Same contact -> same prospect (role/name only fill gaps). No contact -> always a new row."""
            if contact:
                old = self._q("SELECT * FROM ph_prospects WHERE contact=?", (contact,))
                if old:
                    o = old[0]
                    fill = {}
                    if name and not o["name"]:
                        fill["name"] = name
                    if location and not o["location"]:
                        fill["location"] = location
                    if fill:
                        self._ph_update("ph_prospects", o["id"], **fill)
                    return o["id"]
            return self._ph_insert("ph_prospects", role=role, name=name, contact=contact,
                                   location=location, source=source)

    def ph_prospect(self, pid):
            return self._ph_one("ph_prospects", pid)

    def ph_prospects(self, role=None, limit=500):
            if role:
                return self._q("SELECT * FROM ph_prospects WHERE role=? ORDER BY id DESC LIMIT ?", (role, limit))
            return self._q("SELECT * FROM ph_prospects ORDER BY id DESC LIMIT ?", (limit,))

    def ph_update_prospect(self, pid, **f):
            self._ph_update("ph_prospects", pid, **f)

    def ph_add_stock(self, **f):
            if isinstance(f.get("signals"), (list, tuple)):
                f["signals"] = json.dumps(list(f["signals"]))
            return self._ph_insert("ph_stock", **f)

    def ph_update_stock(self, sid, **f):
            if isinstance(f.get("signals"), (list, tuple)):
                f["signals"] = json.dumps(list(f["signals"]))
            self._ph_update("ph_stock", sid, **f)

    def ph_stock(self, sid):
            return self._ph_one("ph_stock", sid)

    def ph_stock_list(self, stage=None, chk=None, limit=500):
            sql, params = "SELECT * FROM ph_stock WHERE 1=1", []
            if stage:
                sql += " AND stage=?"
                params.append(stage)
            if chk:
                sql += " AND chk=?"
                params.append(chk)
            return self._q(sql + " ORDER BY id DESC LIMIT ?", tuple(params) + (limit,))

    def ph_find_dup_stock(self, prospect_id, model_id, storage_gb, asking, since_ts):
            return self._q(
                "SELECT id FROM ph_stock WHERE prospect_id=? AND model_id=? AND storage_gb=? AND asking=? "
                "AND created_at>=? LIMIT 1", (prospect_id, model_id, storage_gb, asking, since_ts))

    def ph_stock_by_imei(self, imei):
            return self._q("SELECT * FROM ph_stock WHERE imei=? AND imei<>''", (imei,))

    def ph_prospect_by_contact(self, contact):
            r = self._q("SELECT * FROM ph_prospects WHERE contact=? AND contact<>''", (contact,))
            return r[0] if r else None

    def ph_find_dup_raw(self, raw_text, since_ts):
            return self._q("SELECT id FROM ph_stock WHERE raw_text=? AND created_at>=? LIMIT 1", (raw_text, since_ts))

    def ph_stock_for_prospect(self, pid):
            return self._q("SELECT * FROM ph_stock WHERE prospect_id=? ORDER BY id", (pid,))

    def ph_add_request(self, **f):
            return self._ph_insert("ph_requests", **f)

    def ph_update_request(self, rid, **f):
            self._ph_update("ph_requests", rid, **f)

    def ph_request(self, rid):
            return self._ph_one("ph_requests", rid)

    def ph_requests(self, status=None, limit=200):
            if status:
                return self._q("SELECT * FROM ph_requests WHERE status=? ORDER BY id DESC LIMIT ?", (status, limit))
            return self._q("SELECT * FROM ph_requests ORDER BY id DESC LIMIT ?", (limit,))

    def ph_add_msg(self, **f):
            return self._ph_insert("ph_messages", **f)

    def ph_update_msg(self, mid, **f):
            self._ph_update("ph_messages", mid, **f)

    def ph_msg(self, mid):
            return self._ph_one("ph_messages", mid)

    def ph_msgs(self, status=None, direction=None, prospect_id=None, limit=500):
            sql, params = "SELECT * FROM ph_messages WHERE 1=1", []
            for col, val in (("status", status), ("direction", direction), ("prospect_id", prospect_id)):
                if val is not None:
                    sql += f" AND {col}=?"
                    params.append(val)
            return self._q(sql + " ORDER BY id LIMIT ?", tuple(params) + (limit,))

    def ph_sent_since(self, ts):
            return self._q(
                "SELECT COUNT(*) AS n FROM ph_messages WHERE direction='out' AND sent_at>=? AND status IN ('sent','ready')",
                (ts,))[0]["n"]

    def ph_add_deal(self, **f):
            return self._ph_insert("ph_deals", **f)

    def ph_update_deal(self, did, **f):
            self._ph_update("ph_deals", did, **f)

    def ph_deal(self, did):
            return self._ph_one("ph_deals", did)

    def ph_deals(self, stage=None, limit=200):
            if stage:
                return self._q("SELECT * FROM ph_deals WHERE stage=? ORDER BY id DESC LIMIT ?", (stage, limit))
            return self._q("SELECT * FROM ph_deals ORDER BY id DESC LIMIT ?", (limit,))

    def ph_funnel(self):
            """Counts for the ph-numbers funnel (one place, so the numbers cannot drift between commands)."""
            q = lambda sql, p=(): self._q(sql, p)[0]["n"]
            return {
                "found": q("SELECT COUNT(*) n FROM ph_stock"),
                "appraised": q("SELECT COUNT(*) n FROM ph_stock WHERE stage<>'found'"),
                "checked": q("SELECT COUNT(*) n FROM ph_stock WHERE chk<>''"),
                "clean": q("SELECT COUNT(*) n FROM ph_stock WHERE chk IN ('verified','guess')"),
                "contacted": q("SELECT COUNT(DISTINCT prospect_id) n FROM ph_messages WHERE direction='out' AND status IN ('sent','ready')"),
                "replied": q("SELECT COUNT(DISTINCT prospect_id) n FROM ph_messages WHERE direction='in'"),
                "deals": q("SELECT COUNT(*) n FROM ph_deals"),
                "closed": q("SELECT COUNT(*) n FROM ph_deals WHERE stage='closed'"),
                "profit": q("SELECT COALESCE(SUM(profit),0) n FROM ph_deals WHERE stage='closed'"),
                "rejected": q("SELECT COUNT(*) n FROM ph_messages WHERE direction='out' AND status='rejected'"),
                "optouts": q("SELECT COUNT(*) n FROM ph_prospects WHERE optout=1"),
                "needs_you": q("SELECT COUNT(*) n FROM ph_messages WHERE direction='in' AND status='needs_you'"),
                "risky": q("SELECT COUNT(*) n FROM ph_stock WHERE chk='risky'"),
            }
