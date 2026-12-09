"""
gmail_agent.py — Gmail Intelligence Agent
=========================================
Watches Jerrykbangu5@gmail.com, filters for project/software/client/AI
emails, extracts action items, stores them in hub.db, pushes summaries and
project ideas to the GitHub repo, and drafts LinkedIn posts for manual
publishing.

Category: INTEGRATIONS
Run mode   : timer (self.interval) + on-demand commands via orchestrator
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Default configuration (overridden by env / .env)
# ---------------------------------------------------------------------------

DEFAULT_GMAIL_USER = "Jerrykbangu5@gmail.com"
DEFAULT_CREDENTIALS_PATH = "credentials/gmail/credentials.json"
DEFAULT_TOKEN_PATH = "credentials/gmail/token.json"
DEFAULT_DRIVE_FOLDER = "Gmail Intelligence"
DEFAULT_POLL_INTERVAL = 30 * 60          # 30 minutes
DEFAULT_KEEP_DAYS = 7

# Keywords whose presence in subject or body KEEPS the email
KEEP_KEYWORDS = [
    "project", "software", "ai ", "artificial intelligence",
    "client", "meeting", "contract", "proposal", "budget",
    "timeline", "deliverable", "sprint", "roadmap", "code",
    "develop", "deploy", "launch", "feedback", "review",
    "collaborat", "partnership", "invoice", "payment",
    "requirement", "spec", "architecture", "ml ", "model",
    "data science", "api", "integration", "automation",
]

# Keywords whose presence SKIPS the email (newsletters, promos, spam)
SKIP_KEYWORDS = [
    "unsubscribe", "newsletter", "promo", "promotion", "sale",
    "offer", "deal", "congratulations", "winner", "discount",
    "coupon", "free ", "subscribe", "marketing", "advertise",
    "sponsor", "noreply", "no-reply", "alert@", "notify@",
]

LINKEDIN_DRAFTS_DIR = "linkedin_drafts"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _bool_env(name: str, default: bool = True) -> bool:
    v = os.getenv(name, str(default)).strip().lower()
    return v not in ("0", "false", "no", "")


def _first_match(text: str, keywords: list[str]) -> str | None:
    """Return the first keyword found in text, or None."""
    low = text.lower()
    for kw in keywords:
        if kw in low:
            return kw
    return None


def _is_kept(subject: str, body_snippet: str) -> bool:
    """Decide whether an email is worth keeping."""
    hay = f"{subject} {body_snippet}"
    if _first_match(hay, SKIP_KEYWORDS):
        return False
    return bool(_first_match(hay, KEEP_KEYWORDS))


def _decode_gmail_body(payload: dict) -> str:
    """Walk a Gmail API message payload and return the plain-text body."""
    parts = payload.get("parts", [])
    body_data = payload.get("body", {}).get("data")

    # Try the top-level body first (single-part messages)
    if body_data:
        try:
            return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
        except Exception:
            pass

    # Walk parts looking for text/plain
    for part in parts:
        if part.get("mimeType") == "text/plain" and not part.get("attachmentId"):
            data = part.get("body", {}).get("data")
            if data:
                try:
                    return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
                except Exception:
                    pass

    # Fallback: any text/* part
    for part in parts:
        mt = part.get("mimeType", "")
        if mt.startswith("text/") and not part.get("attachmentId"):
            data = part.get("body", {}).get("data")
            if data:
                try:
                    return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
                except Exception:
                    pass

    return ""


def _snippet(text: str, length: int = 300) -> str:
    """First N chars of text, trimmed whitespace."""
    return re.sub(r"\s+", " ", text).strip()[:length]


def _build_drive_folder_name() -> str:
    return _env("GMAIL_DRIVE_FOLDER", DEFAULT_DRIVE_FOLDER)


# ---------------------------------------------------------------------------
# OAuth helper — lazy-loads and caches token, handles refresh
# ---------------------------------------------------------------------------

class _GmailOAuth:
    """Wraps google-auth / google-api-python-client OAuth flow.

    On first call it loads credentials.json + token.json.  If the token is
    expired it refreshes it and writes the updated token back to disk.
    Callers get back an `AuthorizedSession` or the raw Credentials object.
    """

    def __init__(self, credentials_path: str, token_path: str):
        self.credentials_path = Path(credentials_path)
        self.token_path = Path(token_path)
        self._creds = None

    @property
    def creds(self):
        if self._creds is not None:
            return self._creds
        self._creds = self._load()
        return self._creds

    def _load(self):
        from google.oauth2.credentials import Credentials as GCreds
        from google.auth.exceptions import GoogleAuthError

        tok_path = self.token_path
        cred_path = self.credentials_path

        if not cred_path.exists():
            raise FileNotFoundError(
                f"Gmail credentials not found at {cred_path}. "
                "Run `python scripts/setup_gmail_oauth.py` first."
            )

        creds = None
        if tok_path.exists():
            try:
                creds = GCreds.from_authorized_user_file(str(tok_path))
            except GoogleAuthError as exc:
                logger.warning("Token load failed (%s), re-running auth flow.", exc)
                creds = None

        if not creds or not creds.valid:
            # Refresh if possible, otherwise full flow
            if creds and creds.expired and creds.refresh_token:
                try:
                    import google.auth.transport.requests as tr
                    creds.refresh(tr.Request())
                    logger.info("Gmail token refreshed.")
                except Exception as exc:
                    logger.warning("Token refresh failed (%s), re-authorizing.", exc)
                    creds = None
            if not creds:
                from google_auth_oauthlib.flow import InstalledAppFlow
                scopes = [
                    "https://www.googleapis.com/auth/gmail.readonly",
                    "https://www.googleapis.com/auth/drive.file",
                ]
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(cred_path), scopes
                )
                # Use run_local_server with open_browser=False so it works
                # on headless / non-desktop environments too (falls back to
                # printing the auth URL).
                try:
                    creds = flow.run_local_server(port=0, open_browser=False)
                except Exception:
                    # Some environments can't open a local server; fall back.
                    logger.info(
                        "Local-server flow failed — copy this URL into a browser:\n%s",
                        flow.authorization_url()
                    )
                    auth_code = input("Paste the authorization code here: ").strip()
                    creds = flow.fetch_token(code=auth_code)

                tok_path.parent.mkdir(parents=True, exist_ok=True)
                tok_path.write_text(json.dumps({
                    "token": creds.token,
                    "refresh_token": creds.refresh_token,
                    "token_uri": creds.token_uri,
                    "client_id": creds.client_id,
                    "client_secret": creds.client_secret,
                    "scopes": list(creds.scopes) if creds.scopes else [],
                }, indent=2))
                logger.info("Token saved to %s", tok_path)

        self._creds = creds
        return self._creds


# ---------------------------------------------------------------------------
# GmailAgent
# ---------------------------------------------------------------------------

class GmailAgent:
    """Business Hub agent that processes emails from Jerrykbangu5@gmail.com.

    COMMANDS (routed via orchestrator):
        gmail-sync       fetch and process new emails now
        gmail-actions    list open action items
        gmail-push       force push pending items to GitHub
        gmail-draft      show today's LinkedIn draft

    TIMER: every self.interval seconds, runs _sync_new_emails() if OAuth
    credentials are available.
    """

    name: str = "gmail"
    description: str = "Gmail intelligence — fetch, filter, extract, push, draft"
    interval = None  # set from env in __init__; False-like = no timer

    def __init__(self, ctx):
        self.ctx = ctx
        self._oauth = None
        self._gmail_service = None
        self._drive_service = None
        # Timer interval from env (seconds); 0 / unset = no auto-sync
        raw = _env("GMAIL_POLL_INTERVAL", str(DEFAULT_POLL_INTERVAL))
        try:
            self.interval = int(raw)
        except ValueError:
            self.interval = DEFAULT_POLL_INTERVAL

    # ------------------------------------------------------------------
    # Bus / tick
    # ------------------------------------------------------------------

    def topics(self) -> list[str]:
        return []

    async def on_message(self, msg) -> None:
        return None

    async def tick(self) -> None:
        """Periodic run — fetch and process new emails if credentials exist."""
        if not self._ensure_auth():
            await self.ctx.display.put(
                "[gmail] skipped tick — no OAuth credentials configured "
                "(run `gmail-sync` on demand, or set up OAuth)"
            )
            return
        await self._sync_new_emails()

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    def _ensure_auth(self) -> bool:
        """Initialize Gmail + Drive services if credentials are present."""
        if self._gmail_service is not None:
            return True
        cred_path = _env("GMAIL_CREDENTIALS_PATH", DEFAULT_CREDENTIALS_PATH)
        token_path = _env("GMAIL_TOKEN_PATH", DEFAULT_TOKEN_PATH)
        if not Path(cred_path).exists():
            logger.debug("Gmail credentials not found at %s", cred_path)
            return False
        try:
            oauth = _GmailOAuth(cred_path, token_path)
            creds = oauth.creds
            # Gmail API service
            from googleapiclient.discovery import build
            self._gmail_service = build("gmail", "v1", credentials=creds)
            # Drive API service (shares the same creds, Drive scope is included
            # in the OAuth flow)
            self._drive_service = build("drive", "v3", credentials=creds)
            self._oauth = oauth
            logger.info("Gmail + Drive services initialized for %s",
                        _env("GMAIL_USER", DEFAULT_GMAIL_USER))
            return True
        except Exception as exc:
            logger.error("Failed to initialize Gmail/Drive services: %s", exc)
            self._gmail_service = None
            self._drive_service = None
            return False

    def _gmail(self):
        if not self._ensure_auth():
            raise RuntimeError("Gmail not configured — set up OAuth first")
        return self._gmail_service

    def _drive(self):
        if not self._ensure_auth():
            raise RuntimeError("Drive not configured — set up OAuth first")
        return self._drive_service

    # ------------------------------------------------------------------
    # Sync pipeline
    # ------------------------------------------------------------------

    async def _sync_new_emails(self) -> None:
        """Fetch unread / recent emails, filter, process, store."""
        try:
            svc = self._gmail()
            user = _env("GMAIL_USER", DEFAULT_GMAIL_USER)
            keep_days = int(_env("GMAIL_KEEP_DAYS", str(DEFAULT_KEEP_DAYS)))
            after = (datetime.utcnow() - timedelta(days=keep_days)).strftime("%Y/%m/%d")

            # Query: unread OR anything since last N days, exclude chats
            query = f'after:{after} -category:chats'
            page_token = None
            total_new = 0
            total_kept = 0

            while True:
                resp = svc.users().messages().list(
                    userId=user,
                    q=query,
                    maxResults=50,
                    pageToken=page_token,
                ).execute()
                messages = resp.get("messages", [])
                if not messages:
                    break

                for msg_meta in messages:
                    total_new += 1
                    try:
                        kept = await self._process_message(msg_meta, user, svc)
                        if kept:
                            total_kept += 1
                    except Exception as exc:
                        logger.error("Error processing message %s: %s",
                                     msg_meta.get("id"), exc)

                page_token = resp.get("nextPageToken")
                if not page_token:
                    break

            await self.ctx.display.put(
                f"[gmail] sync complete — {total_new} new emails, "
                f"{total_kept} kept, rest filtered out."
            )

        except Exception as exc:
            logger.exception("Gmail sync failed")
            await self.ctx.display.put(f"[gmail] sync error: {exc}")

    async def _process_message(self, msg_meta: dict, user: str, svc) -> bool:
        """Fetch one message, decide keep/skip, extract items, store."""
        msg_id = msg_meta["id"]
        full = svc.users().messages().get(
            userId=user, id=msg_id, format="metadata", metadataHeaders=["From", "Subject", "Date"]
        ).execute()

        payload = full.get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}

        sender = headers.get("from", "unknown")
        subject = headers.get("subject", "(no subject)")
        date_str = headers.get("date", "")

        # Fetch full body (raw format for reliable decoding)
        try:
            raw_msg = svc.users().messages().get(
                userId=user, id=msg_id, format="raw"
            ).execute()
            raw_data = raw_msg.get("raw", "")
            body = base64.urlsafe_b64decode(raw_data).decode("utf-8", errors="replace") if raw_data else ""
        except Exception:
            # Fall back to metadata-only body extraction
            body = _decode_gmail_body(payload)

        snippet = _snippet(body, 400)

        # Filter
        if not _is_kept(subject, snippet):
            return False

        # Category assignment
        category = self._categorize(subject, snippet)

        # Summary via LLM (if available)
        summary = ""
        try:
            summary = await self._summarize_email(sender, subject, snippet)
        except Exception as exc:
            logger.debug("Summary failed for %s: %s", msg_id, exc)

        # Store email
        email_id = self.ctx.db.upsert_email(
            gmail_id=msg_id,
            sender=sender,
            subject=subject,
            body=body[:50000],   # keep DB lean; cap body
            category=category,
            summary=summary,
        )

        # Extract action items
        items = await self._extract_action_items(sender, subject, snippet, summary)
        for item_text in items:
            self.ctx.db.add_action_item(
                email_id=email_id,
                item=item_text,
            )

        # Save raw email body to Google Drive
        try:
            self._save_to_drive(subject, sender, body, msg_id)
        except Exception as exc:
            logger.debug("Drive save skipped for %s: %s", msg_id, exc)

        # Generate project idea from content (if content looks idea-worthy)
        if category in ("project", "ai"):
            try:
                idea = await self._generate_idea(sender, subject, snippet)
                if idea:
                    self.ctx.db.add_action_item(
                        email_id=email_id,
                        item=f"[PROJECT IDEA] {idea}",
                    )
            except Exception as exc:
                logger.debug("Idea generation failed for %s: %s", msg_id, exc)

        return True

    # ------------------------------------------------------------------
    # Filtering helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _categorize(subject: str, snippet: str) -> str:
        """Assign a rough category to the email."""
        hay = f"{subject} {snippet}".lower()
        if _first_match(hay, ["ai ", "artificial intelligence", "machine learning",
                                "ml ", "model", "data science", "gpt", "llm"]):
            return "ai"
        if _first_match(hay, ["client", "invoice", "payment", "contract",
                                "proposal", "partnership"]):
            return "client"
        if _first_match(hay, ["project", "sprint", "deliverable", "roadmap",
                                "requirement", "spec", "architecture"]):
            return "project"
        return "other"

    # ------------------------------------------------------------------
    # LLM-powered steps
    # ------------------------------------------------------------------

    async def _summarize_email(self, sender: str, subject: str, snippet: str) -> str:
        """Ask the LLM for a one-sentence summary."""
        if not self.ctx.cfg.has_llm:
            return ""
        system = (
            "You are a secretary summarizing one email for Jerry. "
            "Return a single sentence, 12–25 words, no quotes, no markup. "
            "Focus on what the email is about and whether it needs action."
        )
        user = f"From: {sender}\nSubject: {subject}\n\nBody:\n{snippet}"
        resp = await self._ask(system, user, temp=0.3)
        return resp.strip() if resp else ""

    async def _extract_action_items(self, sender: str, subject: str,
                                     snippet: str, summary: str) -> list[str]:
        """Ask the LLM to extract action items from the email."""
        if not self.ctx.cfg.has_llm:
            # Fallback: heuristic extraction from follow-up phrases
            return self._heuristic_action_items(snippet, subject)

        system = (
            "You are extracting action items from one email addressed to Jerry. "
            "Return a bulleted list (one item per line, start each line with '- '). "
            "If there are no clear action items, return an empty string. "
            "Keep each item to one line, 10–80 chars. Don't invent items."
        )
        user = (
            f"From: {sender}\nSubject: {subject}\n"
            f"Summary: {summary}\n\nBody:\n{snippet}"
        )
        resp = await self._ask(system, user, temp=0.4)
        if not resp:
            return []
        items = []
        for line in resp.strip().splitlines():
            line = line.strip()
            if line.startswith("- "):
                items.append(line[2:].strip())
            elif line and not line.startswith("#"):
                items.append(line)
        return [i for i in items if len(i) > 3]

    def _heuristic_action_items(self, snippet: str, subject: str) -> list[str]:
        """Fallback action-item extraction when LLM is offline."""
        items = []
        lines = re.split(r"[.\n]", snippet)
        for line in lines:
            low = line.lower().strip()
            if any(low.startswith(p) for p in ["please ", "can you ", "could you ",
                                                  "kindly ", "need you to ", "action: ",
                                                  "follow up ", "follow-up "]):
                trimmed = line.strip()
                if 10 < len(trimmed) < 160:
                    items.append(trimmed)
        return items[:5]

    async def _generate_idea(self, sender: str, subject: str, snippet: str) -> str | None:
        """Ask the LLM to generate a project idea inspired by the email."""
        if not self.ctx.cfg.has_llm:
            return None
        system = (
            "You help Jerry turn email content into a small, concrete project idea. "
            "Return one short paragraph (2–4 sentences) describing a project "
            "someone could build based on the email's content. "
            "If the content doesn't lend itself to a project idea, return empty string. "
            "Keep it under 200 words, no quotes, no markdown."
        )
        user = f"From: {sender}\nSubject: {subject}\n\nBody:\n{snippet}"
        resp = await self._ask(system, user, temp=0.6)
        return resp.strip() if resp and len(resp.strip()) > 10 else None

    # ------------------------------------------------------------------
    # Google Drive storage
    # ------------------------------------------------------------------

    def _save_to_drive(self, subject: str, sender: str, body: str, msg_id: str) -> None:
        """Save the raw email body as a .txt file in the Gmail Intelligence Drive folder."""
        svc = self._drive()
        folder_name = _build_drive_folder_name()

        # Find or create the folder
        folder_id = self._find_drive_folder(svc, folder_name)
        if not folder_id:
            folder = svc.files().create(
                body={"name": folder_name, "mimeType": "application/vnd.google-apps.folder"},
                fields="id",
            ).execute()
            folder_id = folder["id"]
            logger.info("Created Drive folder '%s' (id=%s)", folder_name, folder_id)

        # Sanitise filename
        safe_subject = re.sub(r"[<>:\"/\\|?*]", "_", subject)[:80]
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        filename = f"{timestamp}_{safe_subject}.txt"
        file_path = Path(LINKEDIN_DRAFTS_DIR) / filename  # local backup too
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(f"From: {sender}\nSubject: {subject}\n\n{body}", encoding="utf-8")

        # Upload to Drive
        media = {"mimeType": "text/plain"}
        svc.files().create(
            body={
                "name": filename,
                "parents": [folder_id],
            },
            media_body={"data": body.encode("utf-8"), "mimeType": "text/plain"},
            fields="id",
        ).execute()
        logger.debug("Saved email to Drive: %s", filename)

    def _find_drive_folder(self, svc, folder_name: str) -> str | None:
        """Return the Drive folder ID for folder_name, or None."""
        q = f"name = '{folder_name}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        resp = svc.files().list(q=q, fields="files(id,name)").execute()
        files = resp.get("files", [])
        return files[0]["id"] if files else None

    # ------------------------------------------------------------------
    # GitHub push
    # ------------------------------------------------------------------

    async def push_to_github(self, force: bool = False) -> str:
        """Push pending action items and project ideas to the GitHub repo.

        Creates / updates a markdown file in the repo with today's digest.
        Returns a status message.
        """
        from github import Github

        token = _env("GITHUB_TOKEN", "")
        if not token:
            return "[gmail] GITHUB_TOKEN not set — can't push to GitHub."

        repo_str = _env("GITHUB_DEFAULT_REPO", "jerryk5/Jerrybangu")
        g = Github(token)
        try:
            repo = g.get_repo(repo_str)
        except Exception as exc:
            return f"[gmail] GitHub repo not found ({repo_str}): {exc}"

        # Fetch pending items (not yet pushed to GitHub)
        pending = self.ctx.db.action_items(pending_github_only=True)
        if not pending:
            return "[gmail] no pending action items to push."

        today = datetime.utcnow().strftime("%Y-%m-%d")
        fname = f"gmail_digest_{today}.md"
        path = f"gmail_digests/{fname}"

        # Build the markdown
        lines = [
            f"# Gmail Digest — {today}",
            f"",
            f"Generated by Business Hub GmailAgent.",
            f"",
            f"## Action Items ({len(pending)})",
            f"",
        ]
        for item in pending:
            lines.append(f"- {item['item']}")
            if item.get("linkedin_draft"):
                lines.append(f"  - LinkedIn draft: {item['linkedin_draft'][:120]}...")

        # Check if file already exists today
        try:
            existing = repo.get_contents(path)
            repo.update_file(
                path=path,
                message=f"gmail-agent: update {today} digest",
                content="\n".join(lines),
                sha=existing.sha,
            )
            status = f"[gmail] updated {path} ({len(pending)} items)"
        except Exception:
            # File doesn't exist — create it
            repo.create_file(
                path=path,
                message=f"gmail-agent: new {today} digest",
                content="\n".join(lines),
            )
            status = f"[gmail] created {path} ({len(pending)} items)"

        # Mark items as pushed
        for item in pending:
            self.ctx.db.mark_action_pushed(item["id"])

        return status

    # ------------------------------------------------------------------
    # LinkedIn draft
    # ------------------------------------------------------------------

    async def write_linkedin_draft(self) -> str:
        """Generate / update today's LinkedIn draft file.

        Returns the path to the draft file so the user can review it.
        """
        today = datetime.utcnow().strftime("%Y-%m-%d")
        pending = self.ctx.db.action_items(pending_github_only=False)
        if not pending:
            return "[gmail] no action items yet — nothing to draft for LinkedIn."

        path = Path(LINKEDIN_DRAFTS_DIR) / f"{today}.md"
        path.parent.mkdir(parents=True, exist_ok=True)

        lines = [
            f"# LinkedIn Draft — {today}",
            f"",
            f"> Review and edit before publishing manually on LinkedIn.",
            f"",
            f"## Today's Action Items",
            f"",
        ]
        for item in pending:
            lines.append(f"- {item['item']}")
            if item.get("linkedin_draft"):
                lines.append(f"  > {item['linkedin_draft']}")

        # Also generate a short LinkedIn-friendly post from the top items
        lines.append(f"")
        lines.append(f"## Suggested LinkedIn Post")
        lines.append(f"")
        top_items = [i for i in pending[:3] if i.get("item")]
        if top_items:
            try:
                post = await self._generate_linkedin_post(top_items)
                lines.append(post)
                # Store the draft against the items too
                for item in top_items:
                    if item.get("id"):
                        self.ctx.db.update_action_linkedin(item["id"], post[:200])
            except Exception as exc:
                logger.debug("LinkedIn post generation failed: %s", exc)
                lines.append("(post generation unavailable)")

        path.write_text("\n".join(lines), encoding="utf-8")
        return f"[gmail] LinkedIn draft written to {path}"

    async def _generate_linkedin_post(self, items: list[dict]) -> str:
        """Generate a short LinkedIn-friendly post from action items."""
        if not self.ctx.cfg.has_llm:
            # Fallback: simple list
            body = "\n".join(f"{i['item']}" for i in items[:5])
            return f"Today's highlights:\n\n{body}\n\n#businesstips #productivity"

        system = (
            "You write a short, human LinkedIn post (3–6 sentences) based on "
            "action items from Jerry's emails. Keep it professional, first-person, "
            "no hashtags beyond 2–3 at the end. Under 250 words."
        )
        user = "Action items:\n" + "\n".join(f"- {i['item']}" for i in items[:5])
        resp = await self._ask(system, user, temp=0.5)
        return resp.strip() if resp else ""

    # ------------------------------------------------------------------
    # On-demand commands (called by orchestrator)
    # ------------------------------------------------------------------

    async def cmd_sync(self) -> str:
        """Public entry point for `gmail-sync` command."""
        await self._sync_new_emails()
        return ""  # status already sent to display

    async def cmd_actions(self) -> str:
        """List open action items."""
        pending = self.ctx.db.action_items(pending_github_only=True)
        if not pending:
            return "[gmail] no pending action items."
        out = "[gmail] pending action items:\n"
        for item in pending[:20]:
            out += f"  [{item['id']}] {item['item']}\n"
            if item.get("email_subject"):
                out += f"         (from: {item['email_subject']})\n"
        return out.rstrip()

    async def cmd_push(self) -> str:
        """Force-push pending items to GitHub."""
        return await self.push_to_github(force=True)

    async def cmd_draft(self) -> str:
        """Show today's LinkedIn draft path."""
        return await self.write_linkedin_draft()

    # ------------------------------------------------------------------
    # Internal LLM accessor (same pattern as BaseAgent._ask)
    # ------------------------------------------------------------------

    async def _ask(self, system: str, user: str, temp: float = 0.7) -> str:
        from core import llm
        return await llm.ask(self.ctx.cfg, system, user, temp)
