# Deal desk: use cases

1. **A buyer wants an iPhone 12.** `ph-want "Amina | 0752 000 777 | iphone 12 128 | 1.5m"`. Later `ph-match` finds your verified 12 at UGX 1.2m and queues an offer.
2. **Which stock is worth my time?** `ph-stock checked` lists what passed checks, with margins.
3. **Open a deal.** `ph-deal 4 1` links phone #4 to request #1 and writes `deals/1.md` with the meet-up checklist.
4. **Close it.** `ph-deal-close 1 1200000 1420000 20000` -> profit UGX 200,000, ledger line `[Phones] deal #1 iPhone 12 128GB`, seller trust +10.
5. **It fell through.** `ph-deal-stage 1 fell_through` -> seller trust -15; the phone goes back to stock.
6. **How is the business doing?** `ph-numbers` shows how many were found, checked, contacted, replied, dealt, and total profit, so you can see where the pipeline leaks.
