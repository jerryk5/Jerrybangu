# Phone brokering: find, check, write, approve, send, handle replies, close

A phone-brokering vertical for the hub. The pipeline's shape follows the outreach flow of the open-source
Sellbird project (find -> enrich -> verify -> write -> approve -> send -> handle replies). Its code is **not**
copied (Sellbird is AGPL-3.0); this is a fresh implementation built for buying and selling phones in Uganda.

```
 scout -> appraiser -> verifier -> writer -> outbox -> (you tap send) -> replies -> dealdesk -> ledger
   find      price+risk    safe?     draft     approve                    read      deals+profit
                          broker = the heartbeat that runs all of it
```

Each agent has its own folder: `README.md` (role, commands, rules), `use_cases.md` (real scenarios) and `data/` (files you edit).

| Folder | Agent | One line |
|---|---|---|
| `scout/` | `scout` | Turns pasted ads, WhatsApp exports and price lists into records |
| `appraiser/` | `appraiser` | Prices it against your price book, spots warning signs |
| `verifier/` | `verifier` | verified / guess / risky / invalid: who is safe to deal with |
| `writer/` | `writer` | Drafts short messages from your templates |
| `outbox/` | `outbox` | Pre-send check, your approval, daily cap, send window, kill switch |
| `replies/` | `replies` | Reads replies, honours STOP, counters within your limit |
| `dealdesk/` | `dealdesk` | Buyers, matches, deals, profit into the finance ledger, funnel numbers |
| `broker/` | `broker` | The heartbeat: decides what to do next, deterministically |
| `shared/` | n/a | `settings.json`, `models.json`, `price_book.csv` used by all |

## First steps
1. Edit `shared/settings.json` (your name, your numbers, margin) and **replace the sample rows in `shared/price_book.csv`** with real market prices.
2. In the hub: `ph-demo` to watch the whole thing on invented data, then `ph-found "<a real listing>"`, `ph-run`.
3. Read `ph-review` drafts. Approve what you like. `ph-send`, tap the links, `ph-sent <id>`.
4. Want it to keep going on its own? `ph-run --all` once, or set `PHONES_HEARTBEAT_MIN=15` in `.env` for a cycle every 15 minutes (approvals still wait for you).

Build and verify: `python3 phones_loop.py` runs every part's tests in order and stops at the first failure.

## Ground rules built in
- Nothing is sent without your approval (autopilot is opt-in and still holds risky messages).
- Nobody is asked to pay first. The meet-up checklist is in `dealdesk/data/meeting_checklist.md`.
- Opt-outs are honoured immediately. Contact people who listed a phone for sale or who contacted you; this is not legal advice, so check Uganda's data-protection rules for your use.
- A valid IMEI is not proof a phone is clean: check with your operator or a blacklist lookup before paying.
- Sample prices are labelled sample until you replace them.
