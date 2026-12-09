"""
scripts/setup_gmail_oauth.py
============================
One-time setup helper for GmailAgent OAuth 2.0 credentials.

What it does
------------
1. Checks that credentials.json is present (you download this from Google Cloud).
2. Runs the OAuth consent flow and stores the token in the OS credential vault.
3. Verifies Gmail + Drive access by listing a few things.

Prerequisites
-------------
- A Google Cloud project with the Gmail API and Google Drive API enabled.
- OAuth 2.0 Client ID credentials downloaded as credentials.json.
- The hub virtualenv active (or at least google-auth, google-auth-oauthlib,
  google-api-python-client installed).

Usage
-----
    python scripts/setup_gmail_oauth.py

On first run it opens a browser (or prints a URL) for you to sign in and
grant the requested scopes. The resulting token is stored in the OS credential
vault so GmailAgent can refresh it automatically.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

# Make the repository package importable when this script is run directly.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.gmail_token_store import save_token

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("setup_gmail_oauth")


# ------------------------------------------------------------------
# Configuration (driven by env in the same way the agent does)
# ------------------------------------------------------------------

def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


CREDENTIALS_PATH = Path(
    _env("GMAIL_CREDENTIALS_PATH", "credentials/gmail/credentials.json")
)
TOKEN_PATH = Path(
    _env("GMAIL_TOKEN_PATH", "credentials/gmail/token.json")
)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.file",
]

# Gmail API-labelled scopes (used in the consent screen explanation)
_GMAIL_SCOPE_LABEL = "Read your Gmail messages (Gmail API)"
_DRIVE_SCOPE_LABEL = "Create and manage files in Google Drive (Drive API)"


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _check_file(path: Path, label: str) -> bool:
    if path.exists():
        logger.info("%s found: %s (%d bytes)", label, path, path.stat().st_size)
        return True
    logger.error("%s NOT FOUND at %s", label, path)
    return False


# ------------------------------------------------------------------
# Flow
# ------------------------------------------------------------------


def main() -> int:
    print("=" * 60)
    print("  Gmail Agent — OAuth Setup")
    print("=" * 60)
    print()

    # 1. Check prerequisites
    print("[1/4] Checking prerequisites")
    print("-" * 40)

    ok = True

    if not _check_file(CREDENTIALS_PATH, "credentials.json"):
        _print_setup_instructions()
        return 1

    # Quick validation: credentials.json must be a valid OAuth client secrets
    # file (contains "client_id", "client_secret", "authorization_url" or
    # "installed" / "web" block).
    try:
        secrets = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, Exception) as exc:
        logger.error("credentials.json is not valid JSON: %s", exc)
        return 1

    client_info = secrets.get("installed") or secrets.get("web") or {}
    if not client_info.get("client_id"):
        logger.error(
            "credentials.json doesn't look like an OAuth client secrets file "
            "(missing 'installed' / 'web' block with client_id)."
        )
        return 1

    # Avoid writing credential identifiers to logs; report only validation status.
    logger.info("OAuth client credentials validated.")
    print()

    # 2. Run the OAuth flow
    print("[2/4] Running OAuth consent flow")
    print("-" * 40)

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        logger.error(
            "google-auth-oauthlib is not installed.  "
            "Run:  pip install google-auth-oauthlib google-api-python-client"
        )
        return 1

    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)

    # Port 0 = let the OS pick a free port (avoids collisions).
    try:
        creds = flow.run_local_server(port=0, open_browser=True)
    except Exception as exc:
        logger.warning("Browser-open flow failed (%s). Falling back to manual.", exc)
        print()
        logger.info("Copy this URL into a browser to authorize:")
        auth_url, _ = flow.authorization_url(prompt="consent")
        print(f"  {auth_url}")
        print()
        code = input("Paste the authorization code here: ").strip()
        creds = flow.fetch_token(code=code)

    token_data = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes) if creds.scopes else [],
    }
    save_token(TOKEN_PATH, token_data)
    logger.info("OAuth token saved to the operating system credential vault.")
    print()

    # 3. Verify access
    print("[3/4] Verifying Gmail + Drive access")
    print("-" * 40)

    try:
        from googleapiclient.discovery import build

        gmail = build("gmail", "v1", credentials=creds)
        user_info = gmail.users().getProfile(userId="me").execute()
        logger.info("Gmail OK — user: %s, messagesTotal: %s",
                    user_info.get("emailAddress"), user_info.get("messagesTotal"))

        drive = build("drive", "v3", credentials=creds)
        about = drive.about().get(fields="user, quotaBytesTotal, QuotaBytesStored").execute()
        logger.info("Drive OK — user: %s, storage used: %.1f MB",
                    about.get("user", {}).get("displayName", "unknown"),
                    (about.get("QuotaBytesStored", 0) or 0) / 1e6)
    except Exception as exc:
        logger.error("Verification failed: %s", exc)
        print()
        logger.info(
            "Token was saved but verification failed.  "
            "Check that the Gmail API and Drive API are enabled in your "
            "Google Cloud project, then re-run this script."
        )
        return 1

    print()
    print("[4/4] Setup complete")
    print("-" * 40)
    print()
    print(f"  credentials : {CREDENTIALS_PATH}")
    print("  token       : operating system credential vault")
    print()
    print("  Next steps:")
    print(f"    1. Confirm .env has GMAIL_USER=Jerrykbangu5@gmail.com")
    print(f"    2. Start the hub — GmailAgent will auto-sync on its timer,")
    print(f"       or run 'gmail-sync' at the hub prompt.")
    print()
    return 0


def _print_setup_instructions() -> None:
    """Print step-by-step Google Cloud setup instructions."""
    print()
    print("=" * 60)
    print("  Google Cloud Setup Instructions")
    print("=" * 60)
    print()
    print("Follow these steps to create the credentials file this script needs:")
    print()
    print("  1. Go to https://console.cloud.google.com/")
    print("  2. Create a new project (or select an existing one).")
    print("  3. Enable the Gmail API:")
    print("       APIs & Services > Library > search 'Gmail API' > Enable")
    print("  4. Enable the Google Drive API:")
    print("       APIs & Services > Library > search 'Google Drive API' > Enable")
    print("  5. Configure the OAuth consent screen:")
    print("       APIs & Services > OAuth consent screen")
    print("       - Choose 'External' (unless you're in a Workspace domain)")
    print("       - Fill in the app name, user support email, developer contact")
    print("       - Add the following scopes (step 3 of the wizard):")
    print(f"           https://www.googleapis.com/auth/gmail.readonly")
    print(f"           https://www.googleapis.com/auth/drive.file")
    print("       - Add a test user (your Gmail address) unless published.")
    print("  6. Create OAuth 2.0 Client ID credentials:")
    print("       APIs & Services > Credentials > Create Credentials")
    print("       > OAuth client ID > Application type: Desktop app")
    print("       > Name: 'Gmail Agent'")
    print("       > Download the JSON file.")
    print()
    print(f"  7. Save the downloaded file as:  {CREDENTIALS_PATH}")
    print()
    print("  8. Re-run this script:")
    print(f"       python {Path(__file__).name}")
    print()


# ------------------------------------------------------------------
# Entry
# ------------------------------------------------------------------

if __name__ == "__main__":
    sys.exit(main())
