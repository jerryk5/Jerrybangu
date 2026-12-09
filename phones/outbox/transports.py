"""
How an approved message leaves the hub.

  manual (default) : builds a WhatsApp click-to-chat link and a text file in outbox/ready/. You tap send yourself,
                     then tell the hub with `ph-sent <id>`. The hub cannot know a WhatsApp message went out on its own.
  dryrun           : pretends it was sent at once (tests, demos).

An SMS gateway or WhatsApp Business API would be a third function here; none is wired yet.
"""
from __future__ import annotations

from phones import common as c


def deliver(cfg, msg: dict, prospect: dict) -> dict:
    mode = (getattr(cfg, "phones_transport", "manual") or "manual").lower()
    if mode == "dryrun":
        return {"status": "sent", "link": ""}
    link = c.wa_link(prospect["contact"], msg["body"])
    ready = c.path(cfg, "outbox", "ready")
    ready.mkdir(parents=True, exist_ok=True)
    (ready / f"{msg['id']}.txt").write_text(
        f"To: {prospect.get('name') or 'unnamed'} ({prospect['contact']})\n"
        f"Open this on your phone, then tap send:\n{link}\n\n--- message ---\n{msg['body']}\n"
        f"\nWhen sent, tell the hub:  ph-sent {msg['id']}\n", encoding="utf-8")
    return {"status": "ready", "link": link}
