# Scout: use cases

1. **A seller messages you an ad.** Paste it: `ph-found "Selling iPhone 12 128gb ex-UK, battery 88%, 1.35m, call 0772 000 111 Ntinda"`.
   Result: seller +256772000111 and an iPhone 12 128GB, UGX 1,350,000, battery 88, area Ntinda.
2. **A dealer WhatsApp group.** Export the chat, drop the `.txt` into `inbox/`, run `ph-ingest`. Lines like
   `Brian Phones: Infinix Hot 30 128gb 340k` become stock under seller "Brian Phones"; chatter ("morning everyone") is ignored and counted as unread.
3. **A shop's price list.** Drop the CSV (columns: seller, contact, item, storage, price, condition, imei, location). Each row is one phone for that shop.
4. **A walk-in.** `ph-found "tecno spark 10 128 used 250k"` with no number: the phone is kept but cannot be contacted until you add a number (the verifier marks it `invalid: no contact`).
5. **Dollar prices.** "iPhone 13 $450" is converted at the rate in `shared/settings.json`.
6. **Same ad twice.** Pasting it again reports a duplicate instead of creating a second record.
