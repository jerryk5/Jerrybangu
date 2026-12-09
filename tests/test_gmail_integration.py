"""
Integration test: GmailAgent end-to-end (offline mode, no real OAuth).
Exercises DB layer, filter logic, action item extraction, and orchestrator routes.
"""
from __future__ import annotations

import asyncio
import base64
import sys

sys.path.insert(0, ".")

from core import db, bus, gate
from core.orchestrator import Orchestrator
from config import Config
from agents.gmail_agent import (
    GmailAgent,
    _is_kept,
    _decode_gmail_body,
    _snippet,
    _build_drive_folder_name,
)


def main() -> None:
    # ------------------------------------------------------------------
    # Build a minimal hub context (in-memory DB, no LLM)
    # ------------------------------------------------------------------
    d = db.DB(":memory:")

    class FakeCtx:
        class cfg:
            has_llm = False
            openrouter_api_key = ""

        db = d
        bus = bus.Bus()
        gate = gate.Gate(None)
        display = asyncio.Queue()
        agents = {}

    ctx = FakeCtx()
    agent = GmailAgent(ctx)
    agent.interval = 0  # disable timer

    print("GmailAgent instantiated. name=%r" % agent.name)

    # ------------------------------------------------------------------
    # 1. DB: upsert 5 emails, check categorization + keep/skip
    # ------------------------------------------------------------------
    print("\n=== DB upsert + categorize + filter ===")
    rows = [
        (
            "msg_001",
            "Alice <alice@example.com>",
            "Re: Project Alpha sprint review",
            "Please review the latest sprint report and let me know "
            "if the timeline is still on track. The project is due "
            "in 2 weeks.",
        ),
        (
            "msg_002",
            "Newsletter <news@example.com>",
            "This Week in AI: top 10 stories you missed",
            "unsubscribe here ... promo ... deal ...",
        ),
        (
            "msg_003",
            "ClientCorp <billing@clientcorp.com>",
            "Invoice #4421 payment receipt",
            "Thank you for your payment of $12,400 received on 2026-09-20.",
        ),
        (
            "msg_004",
            "Bob <bob@example.com>",
            "Quick question about the ML model deployment",
            "We need to redeploy the model to production before Friday. "
            "Can you help with the ML pipeline update?",
        ),
        (
            "msg_005",
            "Spam <spam@spam.com>",
            "YOU WON a FREE cruise!!!",
            "Congratulations winner click here for your prize discount coupon",
        ),
    ]
    for gid, sender, subject, body in rows:
        eid = d.upsert_email(gid, sender, subject, body, category="other")
        cat = agent._categorize(subject, _snippet(body, 400))
        kept = _is_kept(subject, _snippet(body, 400))
        print(
            "  id=%d  category=%-8s  %-5s  %s"
            % (eid, cat, "KEEP" if kept else "SKIP", subject[:50])
        )

    # ------------------------------------------------------------------
    # 2. Verify DB read-back
    # ------------------------------------------------------------------
    print("\n=== DB read-back (all emails) ===")
    for e in d.emails(limit=10):
        print("  [%s] %s" % (e["category"], e["subject"][:55]))

    # ------------------------------------------------------------------
    # 3. Gmail API body decoding smoke test
    # ------------------------------------------------------------------
    print("\n=== Gmail API body decoding (smoke test) ===")
    sample_payload = {
        "headers": [
            {"name": "From", "value": "test@test.com"},
            {"name": "Subject", "value": "Test msg"},
        ],
        "body": {
            "data": base64.urlsafe_b64encode(b"Hello from Gmail API!").decode()
        },
    }
    decoded = _decode_gmail_body(sample_payload)
    print("  decoded body: %r" % decoded)
    assert decoded == "Hello from Gmail API!", "decode failed"
    print("  decode OK")

    # ------------------------------------------------------------------
    # 4. Filter edge cases
    # ------------------------------------------------------------------
    print("\n=== Filter edge cases ===")
    cases = [
        ("project update", "no spam keywords here", True),
        ("newsletter", "unsubscribe at the bottom", False),
        ("weekly promo", "special offer just for you", False),
        ("project proposal", "client wants AI features", True),
        ("noreply@github.com", "your pull request was merged", False),
        ("sprint planning", "please attend the meeting", True),
    ]
    for subj, body, expected in cases:
        actual = _is_kept(subj, body)
        status = "OK" if actual == expected else "FAIL"
        print(
            "  [%s] subject=%r body=%r -> %s (expected %s)"
            % (status, subj, body, actual, expected)
        )

    # ------------------------------------------------------------------
    # 5. Heuristic action item extraction (no LLM) — call the sync fallback directly
    # ------------------------------------------------------------------
    print("\n=== Heuristic action item extraction ===")
    cases = [
        (
            "Please review the attached proposal by Friday.",
            ["Please review the attached proposal by Friday"],
        ),
        (
            "Can you deploy the fix to staging ASAP?",
            ["Can you deploy the fix to staging ASAP?"],
        ),
        (
            "Just FYI — updated the docs, no action needed.",
            [],
        ),
        (
            "Could you review the code and give feedback? "
            "We need this for the client meeting.",
            [
                "Could you review the code and give feedback? "
                "We need this for the client meeting"
            ],
        ),
    ]
    for snippet, expected in cases:
        items = agent._heuristic_action_items(snippet, "subject")
        ok = set(expected) == set(items)
        print(
            "  [%s] snippet=%r"
            % ("OK" if ok else "FAIL", snippet[:50])
        )
        for it in items:
            print("        -> %s" % it[:70])

    # ------------------------------------------------------------------
    # 6. Full pipeline: email -> action_items -> mark pushed
    # ------------------------------------------------------------------
    print("\n=== Action items pipeline ===")
    eid = d.upsert_email(
        "msg_100",
        "carl@example.com",
        "Project idea: AI agent workflow tool",
        "I think we should build an agent that automates weekly reports.",
        category="ai",
    )
    aid1 = d.add_action_item(
        eid,
        "Prototype AI agent workflow tool",
        linkedin_draft="Just shipped a prototype.",
    )
    aid2 = d.add_action_item(eid, "Review with team")
    print("  added 2 items: ids %d, %d" % (aid1, aid2))
    pending = d.action_items(pending_github_only=True)
    print("  pending (not pushed): %s" % [p["item"] for p in pending])
    d.mark_action_pushed(aid1)
    pending_after = d.action_items(pending_github_only=True)
    print("  after push: %s" % [p["item"] for p in pending_after])
    for p in d.action_items(pending_github_only=False):
        if p.get("linkedin_draft"):
            print(
                "  linkedin_draft on item %d: %s..."
                % (p["id"], p["linkedin_draft"][:60])
            )

    # ------------------------------------------------------------------
    # 7. Drive folder name
    # ------------------------------------------------------------------
    print("\n=== Drive folder name ===")
    print("  drive folder name: %r" % _build_drive_folder_name())

    # ------------------------------------------------------------------
    # 8. Orchestrator routing: all 4 commands
    # ------------------------------------------------------------------
    print("\n=== Orchestrator routing ===")
    ctx.agents["gmail"] = agent
    oc = Orchestrator(ctx)

    async def run_cmd(cmd: str) -> None:
        import re

        for pat, handler in oc.patterns:
            m = re.match(pat, cmd, re.IGNORECASE)
            if m:
                await handler(m.groups())
                return
        print("  [NO ROUTE] %s" % cmd)

    print("  gmail-actions: ", end="")
    asyncio.run(run_cmd("gmail-actions"))
    print()

    print("  gmail-push (no GITHUB_TOKEN): ", end="")
    asyncio.run(run_cmd("gmail-push"))
    print()

    print("  gmail-draft: ", end="")
    asyncio.run(run_cmd("gmail-draft"))
    print()

    print("\nAll integration tests complete.")
    d.close()


if __name__ == "__main__":
    main()
