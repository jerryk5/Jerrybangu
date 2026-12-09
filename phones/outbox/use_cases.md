# Outbox: use cases

1. **Morning batch.** `ph-run` drafts 8 messages; `ph-review` shows each one for approval; you approve 6 and deny 2. `ph-send` creates links for the 6; you tap through them and mark each with `ph-sent`.
2. **A draft with a link.** Rejected before you see it, with the reason ("contains a link"), and a note in `rejected/`.
3. **Daily cap.** With `PHONES_DAILY_CAP=30`, message 31 waits until tomorrow.
4. **Outside hours.** Approved at 22:00 -> waits for the send window (default 08:00 to 20:00 Kampala time).
5. **Someone says STOP.** Their queued drafts are cancelled at once and they are never messaged again.
6. **Pause.** `ph-pause` stops everything mid-day; `ph-resume` lets it continue.
7. **Autopilot (later).** After you have read a few batches and trust the wording, set `PHONES_AUTOPILOT=1`. Cap, window, opt-outs and the pause switch still apply; held messages still come to you.
