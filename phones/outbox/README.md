# Outbox: approve, then send

**Role.** Nothing leaves without you. Every draft goes through a deterministic pre-send check, then waits for your
approval (the same `approve <id>` / `deny <id>` gate, and Telegram if configured). Approved messages are sent
inside your daily cap and send window. Replies (answers to someone who wrote to you) are never held by the window or the cap.

**Pre-send check (no model):** unfilled `{tags}`, banned phrases, over `max_chars`, links, HTML, contact missing/invalid/not matching the record, prospect opted out or blocked.
**Held even in autopilot:** quotes a phone number that is not yours, or asks for money.

**Reads:** `data/banned_phrases.txt`, `data/limits.json`, `.env` (`PHONES_DAILY_CAP`, `PHONES_SEND_START/END`, `PHONES_AUTOPILOT`, `PHONES_TRANSPORT`)
**Writes:** `ph_messages` status (`draft` -> `approved` -> `ready`/`sent`, or `rejected`/`held`), files in `ready/`, `sent/`, `rejected/`

## Commands
| Command | What it does |
|---|---|
| `ph-outbox` | List the queue by status. |
| `ph-review` | Run the pre-send check on drafts and ask you to approve each. |
| `ph-send` | Send approved messages (cap, window, opt-out and pause all apply). |
| `ph-sent <id>` | Mark a `ready` message as sent after you tapped send in WhatsApp. |
| `ph-pause` / `ph-resume` | Kill switch. While paused nothing is sent. |

Approval requests use the hub's normal gate, so if Telegram is set up for the hub they reach your phone too.

## Transports
- `manual` (default): makes a `wa.me` link and a text file in `ready/`. You tap send; then `ph-sent <id>`. The hub cannot know a WhatsApp message went out on its own.
- `dryrun`: marks messages sent immediately (used by tests).
- SMS/WhatsApp Business API gateways plug in at `transports.py` later; none is wired yet.
