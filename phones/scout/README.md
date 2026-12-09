# Scout: finds phones for sale

**Role.** Turns messy listing text (a pasted ad, a WhatsApp dealer-group export, a supplier price list) into
clean records: who is selling, which phone, storage, condition, asking price, IMEI, area. Costs nothing and
never contacts anyone.

**Reads:** `shared/models.json`, `data/locations.json`, `data/sources.json`, files in `inbox/`
**Writes:** `ph_prospects` (the seller), `ph_stock` (the phone, stage `found`), moves read files to `processed/` (or `failed/` with a `.reason.txt`)
**Hands to:** appraiser (prices it), then verifier (checks it)

## Commands
| Command | What it does |
|---|---|
| `ph-found "<listing text>"` | Add listing(s) from pasted text. One message can hold several phones. |
| `ph-ingest` | Read every `.txt` / `.csv` in `inbox/` (WhatsApp exports, supplier lists). |

## Data you can edit
- `data/sources.json`: channels and the starting trust score of a new seller from each.
- `data/locations.json`: areas it recognises in text.
- `data/sample_*.txt|csv`: demo inputs (invented people and numbers).

## Rules
- A listing with no recognisable phone model is **not dropped silently**: it is counted and reported as "unread".
- The same seller + model + storage + price within 14 days is skipped as a duplicate (and counted).
- Phone numbers are normalised to `+256…` so one seller is one prospect however they write the number.
- Prices in `$`/USD are converted with `usd_to_ugx` in `shared/settings.json`.
