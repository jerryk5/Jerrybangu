# Writer: use cases

1. **First message to a verified seller.** "Hello Moses, I saw your iPhone 12 128GB. Is it still available? I can pay UGX 1,195,000 cash on pickup after checking it. - Jerry"
2. **No IMEI yet.** Uses `seller_first_touch_imei`, which asks for the IMEI (`*#06#`) and two photos.
3. **Offer a matched phone to a buyer.** Uses `buyer_offer` with the price and the condition.
4. **Counter-offer after a price objection.** The replies agent asks the writer for `seller_counter` at the new number (never above walk-away).
5. **Change your tone.** Edit `templates/*.txt` and `data/voice.md`. No code change.
6. **A model writes something unusable** (a link, an unfilled tag, a request for money). The pre-send check rejects it, the template is used instead, and the rejection is logged.
