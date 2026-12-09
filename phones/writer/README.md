# Writer: drafts the messages

**Role.** Writes short WhatsApp/SMS drafts from the templates in `templates/`, filled from the record (seller name,
model, storage, offer, area). If a model is connected it may lightly personalise the text; every draft, templated or
model-written, must pass the pre-send check, otherwise the plain template is used and the reason is recorded.

**Reads:** `templates/*.txt`, `data/voice.md`, `data/merge_tags.json`, `shared/settings.json`
**Writes:** `ph_messages` rows with status `draft` (`kind` = the template name, e.g. `seller_first_touch`, `seller_counter`, `buyer_offer`)
**Hands to:** outbox (approval)

## Commands
| Command | What it does |
|---|---|
| `ph-draft [stock_id]` | Draft first messages for every `checked` phone that is `verified`/`guess` and `buy`/`negotiate`, and offers to buyers for matched phones. Also drafts follow-ups (after 24h of silence, at most 2). Skips anyone who opted out or already has a message. |

## Templates
`seller_first_touch` (IMEI known), `seller_first_touch_imei` (asks for IMEI + photos), `seller_counter`, `seller_followup`,
`seller_meet`, `seller_need_imei`, `seller_close`, `buyer_offer`, `buyer_followup`, `buyer_meet`. Edit the wording freely; keep the `{tags}` listed in `data/merge_tags.json`.

## Rules
- The opening offer comes from the appraiser. The writer never invents a number.
- Nobody is ever asked to pay first. Banned phrases are listed in `outbox/data/banned_phrases.txt`.
