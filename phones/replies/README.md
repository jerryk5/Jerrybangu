# Replies: reads what people send back

**Role.** You paste a reply (`ph-reply`) and the agent works out what it means with plain keyword rules
(no model needed), then acts: honours opt-outs at once, sets auto-replies aside, records an IMEI and re-verifies,
drafts a counter within the walk-away limit, or hands the rest to you.

**Intents (first match wins):** `opt_out`, `auto_reply`, `not_interested`, `imei_given`, `objection`, `price_quote`, `question` (any message with a `?`), `interested`, `unclear`

A question mark is checked *before* words like "yes" or "ok", so anything asked as a question reaches you instead of triggering an automatic reply.

**Reads:** `data/intents.json`, `playbooks/negotiation.md`, the stock record (walk-away, opening offer)
**Writes:** inbound `ph_messages` (direction `in`), new drafts (back to outbox), prospect opt-out, stock stage/IMEI, buyer request status

## Commands
| Command | What it does |
|---|---|
| `ph-reply <prospect_id> "<their message>"` | Record and handle a reply from that seller/buyer. |

## What happens per intent
| Intent | Action |
|---|---|
| `opt_out` | Prospect opted out, queued drafts cancelled, no reply. |
| `auto_reply` | Set aside, nothing drafted. |
| `not_interested` | Stock dropped (seller) or request closed (buyer). |
| `imei_given` | IMEI saved, phone re-verified, a meet-up draft follows if it passes. |
| `objection` / `price_quote` | Counter at the new number only if it is at or below walk-away, otherwise a polite close. Needs your approval like any draft. |
| `interested` | Meet-up draft. |
| `question` / `unclear` | Marked **needs you**. Nothing is guessed. |

## Safety
Replies are untrusted text. They never run anything, and any draft built from them passes the same pre-send check.
