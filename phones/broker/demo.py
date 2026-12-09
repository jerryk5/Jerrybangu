"""
ph-demo: runs the whole pipeline on invented data inside a THROWAWAY hub (temporary database, temporary copy of the
phones folder, pristine sample prices, dry-run sending). Nothing real is touched and nothing is sent.
"""
from __future__ import annotations

import asyncio
import copy
import shutil
import tempfile
from pathlib import Path

from phones import common as c


class _Ctx:
    def __init__(self, cfg, db, bus, gate, display):
        self.cfg, self.db, self.bus, self.gate, self.display = cfg, db, bus, gate, display
        self.agents: dict = {}


async def run_demo(real_ctx) -> None:
    import phones
    from agents.finance import FinanceAgent
    from core.bus import Bus
    from core.db import DB
    from core.gate import Gate

    tmp = Path(tempfile.mkdtemp(prefix="ph-demo-"))
    src = c.root(real_ctx.cfg)
    shutil.copytree(src, tmp / "phones", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "PAUSED"))
    for d in ("scout/inbox", "scout/processed", "scout/failed", "outbox/ready", "outbox/sent", "outbox/rejected", "dealdesk/deals"):
        shutil.rmtree(tmp / "phones" / d, ignore_errors=True)
        (tmp / "phones" / d).mkdir(parents=True, exist_ok=True)
    for f in ("verifier/data/blocklist_imei.txt", "verifier/data/blocklist_contacts.txt"):
        (tmp / "phones" / f).write_text("", encoding="utf-8")
    shutil.copy(tmp / "phones/broker/data/demo/price_book.csv", tmp / "phones/shared/price_book.csv")
    shutil.copy(tmp / "phones/broker/data/demo/settings.json", tmp / "phones/shared/settings.json")

    cfg = copy.copy(real_ctx.cfg)
    cfg.db_path = str(tmp / "demo.db")
    cfg.phones_home = str(tmp / "phones")
    cfg.phones_transport = "dryrun"
    cfg.phones_autopilot = False
    cfg.phones_daily_cap = 50
    cfg.phones_send_start, cfg.phones_send_end = 0, 24
    cfg.phones_heartbeat_min = 0
    cfg.openrouter_api_key = ""

    display: asyncio.Queue = asyncio.Queue()
    gate = Gate(display)
    ctx = _Ctx(cfg, DB(cfg.db_path), Bus(), gate, display)
    for cls in list(phones.AGENTS) + [FinanceAgent]:
        inst = cls(ctx)
        ctx.agents[inst.name] = inst

    out = real_ctx.display

    async def flush(title: str | None = None):
        if title:
            await out.put(f"[demo] --- {title} ---")
        while not display.empty():
            for ln in str(display.get_nowait()).split("\n"):
                await out.put(f"[demo] {ln}")

    async def approver():
        done = set()
        while True:
            for gid in list(gate.pending):
                if gid not in done:
                    done.add(gid)
                    await gate.resolve(gid, True)       # the demo plays you, saying yes
            await asyncio.sleep(0.01)

    task = asyncio.create_task(approver())
    try:
        await out.put("[demo] throwaway database and folder: nothing real is touched, nothing is sent. (Pretending to be you: the demo approves its own messages.)")
        S, B, R, D = (ctx.agents[n] for n in ("scout", "broker", "replies", "dealdesk"))
        data = tmp / "phones/scout/data"
        await S.found((data / "sample_listings.txt").read_text(encoding="utf-8"))
        await S.found((data / "sample_whatsapp_export.txt").read_text(encoding="utf-8"), "whatsapp_group")
        await S.found_csv((data / "sample_supplier.csv").read_text(encoding="utf-8"))
        await flush("1. find: three kinds of input")

        await B.run_until_idle()
        await flush("2. the heartbeat: price, check, draft, approve, send")

        moses = ctx.db.ph_prospect_by_contact("+256772000111")
        await R.handle(moses["id"], "last price 1.5m")
        await B.run_until_idle()
        await flush("3. Moses pushes back: a counter, never above your walk-away")

        await R.handle(moses["id"], "ok 1.28m")
        await B.run_until_idle()
        await flush("4. Moses meets you inside your limit: meet-up message")

        brian = ctx.db.ph_prospect_by_contact("+256782000444")
        await R.handle(brian["id"], "does it come with a warranty?")
        await flush("4b. a question only you can answer: handed to you, never guessed")

        await D.want("Amina", "0752 000 777", "iphone 12 128", "1.5m")
        await B.run_until_idle()
        await flush("5. a buyer asks for an iPhone 12: match and offer")

        amina = ctx.db.ph_prospect_by_contact("+256752000777")
        await R.handle(amina["id"], "yes")
        await B.run_until_idle()
        stock = next(s for s in ctx.db.ph_stock_list() if s["prospect_id"] == moses["id"])
        deal = await D.open_deal(stock["id"], ctx.db.ph_requests()[0]["id"])
        await D.set_stage(deal, "agreed")
        await D.set_stage(deal, "paid")
        await D.close(deal, 1280000, 1450000, 20000)
        await flush("6. Amina says yes: a deal, paid, closed, profit into the ledger")

        await D.numbers()
        await ctx.agents["finance"].ledger()
        await flush("7. the numbers")
        await out.put("[demo] done. Now try it for real: ph-found \"<a listing>\", then ph-run. (Replace the SAMPLE prices in phones/shared/price_book.csv first.)")
    finally:
        task.cancel()
        shutil.rmtree(tmp, ignore_errors=True)
