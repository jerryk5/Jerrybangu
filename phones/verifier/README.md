# Verifier: can we safely deal with this person and phone?

**Role.** The brokering version of "check the address before you send". Decides, for each appraised phone, one of
`verified`, `guess`, `risky`, `invalid` (see `data/trust_rules.json`). Only `verified` and `guess` are ever contacted.

**Checks (in order):** contact is a real number and not blocked -> IMEI is 15 digits and passes the check-digit test -> IMEI not on your blocklist
-> same IMEI not offered by a different seller -> hard warning signs -> warning-sign points vs the risky threshold -> seller trust score.

**Reads:** `data/blocklist_imei.txt`, `data/blocklist_contacts.txt`, `data/trust_rules.json`, the appraiser's signals
**Writes:** `ph_stock.chk` (+ a reason in `notes`), stage -> `checked`
**Hands to:** writer (for `verified` / `guess` with verdict `buy`/`negotiate`)

## Commands
| Command | What it does |
|---|---|
| `ph-verify [stock_id]` | Check one phone, or everything at stage `appraised`. |
| `ph-block imei <15 digits>` / `ph-block contact <number>` | Add to your blocklists. |

## Important limit
A well-formed IMEI is **not proof** the phone is clean. The check only catches typos and fakes. Before paying, look the IMEI up
with your network operator or a blacklist checker, and follow `dealdesk/data/meeting_checklist.md`.
