# Broker: use cases

1. **Start of day.** `ph-run`. It sees 2 unread replies and handles them first, then tells you 5 drafts wait for your approval.
2. **Nothing to do.** It says so: `Decision: idle (nothing waiting)`.
3. **Drop and go.** Put a WhatsApp export in `scout/inbox/`, `ph-run`: it ingests, appraises, verifies, and drafts, then stops at your approval.
4. **Hands-off checking.** `PHONES_HEARTBEAT_MIN=15`: new listings are appraised and verified while you are out; sending still waits for you.
5. **Try it safely.** `ph-demo` runs the full pipeline on invented data.
