"""
Central configuration for the hub, loaded from environment variables / .env.

None of this was in the docs you pasted (they only patch a Config that
already exists) — this is a fresh, minimal implementation that supplies
every field your patches reference: workspace, reports_path,
pm_predict_interval_min, sandbox, sandbox_image, plus the OpenRouter/
Telegram settings from your setup guide.
"""
from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (no external dependency). Real env vars win."""
    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _i(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


_load_dotenv()


class Config:
    def __init__(self):
        # -- brain (Tier 1 in your setup guide) --
        self.openrouter_api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        self.model = os.getenv("MODEL", "openai/gpt-4o-mini")

        # -- approvals from your phone (Tier 2) --
        self.telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

        # -- storage --
        self.db_path = os.getenv("DB_PATH", "data/hub.db")

        # -- AI dev team --
        self.workspace = os.getenv("WORKSPACE_PATH", "workspace")

        # -- property management --
        self.reports_path = os.getenv("REPORTS_PATH", "reports")
        self.pm_predict_interval_min = _i("PM_PREDICT_INTERVAL_MIN", 120)

        # -- dev-team sandbox --
        self.sandbox = os.getenv("SANDBOX", "auto").lower()
        self.sandbox_image = os.getenv("SANDBOX_IMAGE", "python:3.12-slim")

        # -- phone brokering --
        self.phones_home = os.getenv("PHONES_HOME", "").strip()
        self.phones_daily_cap = _i("PHONES_DAILY_CAP", 30)
        self.phones_send_start = _i("PHONES_SEND_START", 8)
        self.phones_send_end = _i("PHONES_SEND_END", 20)
        self.phones_tz_offset = _i("PHONES_TZ_OFFSET", 3)
        self.phones_autopilot = os.getenv("PHONES_AUTOPILOT", "0").strip().lower() in ("1", "true", "yes", "on")
        self.phones_heartbeat_min = _i("PHONES_HEARTBEAT_MIN", 0)
        self.phones_transport = os.getenv("PHONES_TRANSPORT", "manual").strip().lower()

        # -- GitHub security alerts --
        self.github_token = os.getenv("GITHUB_TOKEN", "").strip()
        self.github_default_repo = os.getenv(
            "GITHUB_DEFAULT_REPO", "jerryk5/Jerrybangu").strip()
        configured_repos = os.getenv("GITHUB_REPOS", "").strip()
        self.github_repos = (
            [repo.strip() for repo in configured_repos.split(",") if repo.strip()]
            if configured_repos else ([self.github_default_repo] if self.github_default_repo else [])
        )
        # Optional: forward newly found alerts to a Base44 entity.
        self.base44_app_id = os.getenv("BASE44_APP_ID", "").strip()
        self.base44_api_key = os.getenv("BASE44_API_KEY", "").strip()

        # -- optional live sources (Tier 3 in your setup guide) --
        self.research_feed_url = os.getenv("RESEARCH_FEED_URL", "").strip()
        self.trends_subreddit = os.getenv("TRENDS_SUBREDDIT", "").strip()

    @property
    def has_llm(self) -> bool:
        return bool(self.openrouter_api_key)
