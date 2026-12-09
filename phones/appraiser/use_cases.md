# Appraiser: use cases

1. **"Is 1.35m for this iPhone 12 128GB a good buy?"** `ph-appraise 1` prints fair price, walk-away, opening offer and margin at the asking price.
2. **Too good to be true.** An iPhone 11 listed at 300k against a ~850k fair price gets the `too_cheap` signal: likely bait or stolen. The verifier then marks it risky.
3. **iCloud locked.** Text such as "icloud locked" is a hard signal. It can never become `verified`.
4. **Low battery.** "Battery 72%" lowers the fair price (`low_battery` modifier) and adds a small risk.
5. **A model you have no price for.** Verdict `research`. Run `ph-price galaxy-s22 128 1100000 1250000` and `ph-appraise` again.
6. **Changing your appetite.** Edit `min_margin_pct` / `overhead_ugx` in `shared/settings.json`. Walk-away numbers change on the next appraisal.
