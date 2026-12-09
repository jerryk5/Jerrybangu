"""
Polls GitHub's Dependabot / code scanning / secret scanning alert APIs for
a configured list of repos, stores results locally, and (optionally)
pushes new alerts into a connected Base44 app's GitHubAlert entity via its
REST API (personal API key — https://docs.base44.com/api-reference).

NOT LIVE-TESTED FROM THIS BUILD SANDBOX: its outbound IP shares GitHub's
60/req-hour unauthenticated limit with other Claude sessions and was
already exhausted when checked, and I don't have your token (which would
get a 5000/hour limit instead — that part should work fine on your
machine). What IS verified here: the normalization logic against sample
payloads matching GitHub's documented response shape, local dedup/upsert,
and the Base44 push path via a fake transport — see tests/github_test.py.

One real API quirk: the Dependabot alerts endpoint uses cursor pagination
(before/after), not page/per_page like the other two — sending page to it
returns a 400. This agent only pulls the first page from each endpoint
(no deep pagination) to keep this simple.
"""
from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request

from core.agent import BaseAgent

GITHUB_API = "https://api.github.com"
BASE44_API = "https://app.base44.com/api"


# ---------------------------------------------------------------- normalize
def _severity_from_dependabot(alert: dict) -> str:
    return (alert.get("security_vulnerability") or {}).get("severity", "medium")


def _severity_from_code_scanning(alert: dict) -> str:
    rule = alert.get("rule") or {}
    return rule.get("security_severity_level") or {
        "error": "high", "warning": "medium", "note": "low"}.get(rule.get("severity"), "medium")


def normalize_dependabot(repo: str, alert: dict) -> dict:
    return {
        "external_id": f"dependabot:{repo}:{alert.get('number')}",
        "repo": repo,
        "alert_type": "dependabot",
        "severity": _severity_from_dependabot(alert),
        "title": (alert.get("security_advisory") or {}).get("summary", "Dependabot alert"),
        "url": alert.get("html_url", ""),
        "state": alert.get("state", "open"),
        "detected_at": alert.get("created_at", ""),
    }


def normalize_code_scanning(repo: str, alert: dict) -> dict:
    rule = alert.get("rule") or {}
    return {
        "external_id": f"code_scanning:{repo}:{alert.get('number')}",
        "repo": repo,
        "alert_type": "code_scanning",
        "severity": _severity_from_code_scanning(alert),
        "title": rule.get("description", "Code scanning alert"),
        "url": alert.get("html_url", ""),
        "state": alert.get("state", "open"),
        "detected_at": alert.get("created_at", ""),
    }


def normalize_secret_scanning(repo: str, alert: dict) -> dict:
    state = alert.get("state", "open")
    return {
        "external_id": f"secret_scanning:{repo}:{alert.get('number')}",
        "repo": repo,
        "alert_type": "secret_scanning",
        "severity": "high",  # GitHub doesn't grade these; an exposed secret defaults to high
        "title": f"Exposed secret: {alert.get('secret_type_display_name') or alert.get('secret_type', 'unknown')}",
        "url": alert.get("html_url", ""),
        "state": "fixed" if state == "resolved" else state,  # map onto our open/dismissed/fixed set
        "detected_at": alert.get("created_at", ""),
    }


# ---------------------------------------------------------------- transport
def _get_sync(url: str, token: str, timeout: int = 15):
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "business-hub/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _push_entity_sync(app_id: str, api_key: str, entity_name: str, record: dict, timeout: int = 15):
    url = f"{BASE44_API}/apps/{app_id}/entities/{entity_name}"
    body = json.dumps(record).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"api_key": api_key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


async def fetch_repo_alerts(repo: str, token: str, get_fn=_get_sync) -> list:
    """Fetches all three alert types for one repo, normalized. A single
    endpoint failing (403 = feature disabled, 404 = repo not found) is
    skipped rather than aborting the whole scan."""
    out = []
    endpoints = [
        (f"{GITHUB_API}/repos/{repo}/dependabot/alerts?per_page=50", normalize_dependabot),
        (f"{GITHUB_API}/repos/{repo}/code-scanning/alerts?state=open&per_page=50", normalize_code_scanning),
        (f"{GITHUB_API}/repos/{repo}/secret-scanning/alerts?state=open&per_page=50", normalize_secret_scanning),
    ]
    for url, normalize in endpoints:
        try:
            raw = await asyncio.to_thread(get_fn, url, token)
            out.extend(normalize(repo, a) for a in raw)
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            print(f"[github] {url} failed (skipped): {e!r}")
    return out


# ---------------------------------------------------------------- the agent
class GitHubAgent(BaseAgent):
    name, description = "github", "Polls Dependabot/code-scanning/secret-scanning alerts across your repos."

    def __init__(self, ctx):
        super().__init__(ctx)
        self.interval = 30 * 60  # auto-scan every 30 minutes if configured
        self._get_fn = _get_sync  # swappable in tests
        self._push_fn = _push_entity_sync  # swappable in tests

    async def tick(self):
        if self.ctx.cfg.github_token and self.ctx.cfg.github_repos:
            await self.scan()

    async def scan(self):
        cfg = self.ctx.cfg
        if not cfg.github_token:
            await self.say("no GITHUB_TOKEN set - add one to .env to enable this.")
            return
        if not cfg.github_repos:
            await self.say("no GITHUB_REPOS configured - add owner/repo[,owner/repo...] to .env.")
            return

        new_count = synced_count = 0
        for repo in cfg.github_repos:
            alerts = await fetch_repo_alerts(repo, cfg.github_token, self._get_fn)
            for a in alerts:
                is_new = self.ctx.db.upsert_github_alert(**a)
                if not is_new:
                    continue
                new_count += 1
                await self.say(f"[{a['severity']}] {a['alert_type']} in {a['repo']}: {a['title']}")
                await self.publish("security.alert", "github_alert", a)
                if await self._sync_to_base44(a):
                    synced_count += 1
        await self.say(
            f"scan complete - {new_count} new alert(s) across {len(cfg.github_repos)} repo(s)"
            + (f", {synced_count} synced to Base44" if cfg.base44_app_id else "") + ".")

    async def _sync_to_base44(self, alert: dict) -> bool:
        cfg = self.ctx.cfg
        if not (cfg.base44_app_id and cfg.base44_api_key):
            return False
        record = {k: v for k, v in alert.items() if k != "external_id"}
        try:
            await asyncio.to_thread(self._push_fn, cfg.base44_app_id, cfg.base44_api_key, "GitHubAlert", record)
            self.ctx.db.mark_github_alert_synced(alert["external_id"])
            return True
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            await self.say(f"Base44 sync failed for this alert (kept locally): {e!r}")
            return False

    async def list_open(self):
        rows = self.ctx.db.github_alerts(state="open")
        if not rows:
            await self.say("no open alerts tracked. Run `gh-scan` first (needs GITHUB_TOKEN + GITHUB_REPOS).")
            return
        out = "\n".join(
            f"  [{r['severity']:<8}] {r['repo']:<28} {r['alert_type']:<15} {r['title'][:50]}" for r in rows)
        await self.say(f"OPEN ALERTS ({len(rows)})\n{out}")
