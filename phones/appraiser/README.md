# Appraiser: prices it and spots warning signs

**Role.** For each `found` phone: grade the condition, look up your price book, work out the fair buy price,
a walk-away number, an opening offer, the expected resale and margin, and list warning signs (iCloud lock,
"urgent", price too good to be true, low battery…). Deterministic. No model.

**Reads:** `shared/price_book.csv`, `shared/settings.json`, `data/condition_grades.json`, `data/risk_signals.json`, `data/margin_rules.json`
**Writes:** `ph_stock` fields: `cond, fair_buy, walk_away, est_resale, est_margin, signals, risk, verdict, price_ref`; stage -> `appraised`
**Hands to:** verifier

## Verdicts
| Verdict | Meaning |
|---|---|
| `buy` | Asking price is at or under your walk-away number, so it makes at least your minimum margin. |
| `negotiate` | Too high now, but within 25% of walk-away (or no price given): counter at the opening offer. |
| `pass` | Far above what it can resell for. |
| `research` | The price book has no row for this model. Add one with `ph-price`. |

## Commands
| Command | What it does |
|---|---|
| `ph-appraise [stock_id]` | Appraise one phone, or everything still at stage `found`. |
| `ph-price <model_id> <storage> <good_buy> <good_sell>` | Add or update a price-book row (marked `source=market`). |

## Rules
- **Sample prices are labelled.** While a row's `source` is `sample`, the appraisal says *low confidence* so a made-up price is never trusted.
- No exact storage row? It uses the nearest one and says so.
- Walk-away = expected resale less your minimum margin and overhead (`shared/settings.json`). A counter should never go above it.
