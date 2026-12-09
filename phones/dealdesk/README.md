# Deal desk: buyers, matches, deals, profit

**Role.** The broker's side of the business. Records what buyers want, matches it to stock you have checked,
tracks a deal from negotiation to cash, and records your real profit in the hub's finance ledger.

**Reads:** `data/deal_stages.json`, `data/meeting_checklist.md`, checked stock, open buyer requests
**Writes:** `ph_requests`, `ph_deals`, a deal sheet in `deals/<id>.md`, finance ledger (category `phones`), seller trust scores
**Also:** the `ph-numbers` funnel (found -> appraised -> checked -> contacted -> replied -> deals -> closed) with total profit.

## Commands
| Command | What it does |
|---|---|
| `ph-want "Name \| contact \| model storage \| budget"` | Add a buyer's request. |
| `ph-match` | Match open requests to verified stock; shows margin; queues a buyer offer draft. |
| `ph-deal <stock_id> [request_id]` | Open a deal (writes the deal sheet). |
| `ph-deal-stage <id> <stage>` | Move to `agreed`, `paid`, `handed_over`, `closed`, or `fell_through`. |
| `ph-deal-close <id> <buy> <sell> [costs]` | Close it; profit = sell - buy - costs; written to the ledger. |
| `ph-deals` | List deals. |
| `ph-stock [stage]` | List phones, optionally by stage. |
| `ph-numbers` | The funnel and totals. |

## Rules
- Only `verified` stock is offered to buyers (the offer says the IMEI is checked).
- A match needs the buyer's budget to cover your cost plus your minimum margin.
- Closing a deal raises the seller's trust; `fell_through` lowers it.
- The ledger gets one line per closed deal: the profit, under category `phones`.
