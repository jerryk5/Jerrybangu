# Replies: use cases

1. **Seller sends the IMEI.** `ph-reply 3 "IMEI 490154203237518, battery 88"` -> saved, re-verified, "let's meet at Kampala CBD" drafted.
2. **Seller counters high.** `ph-reply 3 "last price 1.5m"` against a walk-away of 1.32m -> a polite close is drafted, not an offer above your limit.
3. **Seller meets you in the middle.** `ph-reply 3 "ok 1.25m"` (<= walk-away) -> deal-ready: a meet-up draft goes to your approval.
4. **"STOP".** Opt-out recorded, queue cleared, nothing sent back.
5. **WhatsApp Business away message.** Set aside, no draft.
6. **"Does it have a warranty?"** Marked needs-you with the question text.
7. **Buyer says yes.** Meet-up draft to the buyer, ready to become a deal with `ph-deal`.
8. **Add your own words.** Put Luganda or street phrases into `data/intents.json` and they take effect immediately.
