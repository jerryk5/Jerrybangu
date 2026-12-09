"""
Market Intelligence Agent.

Collects lightweight trend signals from a configured public Reddit
subreddit, with an LLM/offline fallback. This module does not publish
content, spend money, or make business decisions automatically.

Environment/config expected by the surrounding project:
- TRENDS_SUBREDDIT: optional subreddit name, e.g. "technology"
- OPENROUTER_API_KEY: optional, used through BaseAgent._ask(...)
"""

from __future__ import annotations

import asyncio
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from core.agent import BaseAgent


def _clean_subreddit(value: str) -> str:
    """Normalize a subreddit name and reject unsafe/invalid values."""
    value = (value or "").strip()
    value = re.sub(r"^https?://(www\.)?reddit\.com/r/", "", value)
    value = value.strip("/").split("/")[0]
    if not value:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_+-]{2,50}", value):
        raise ValueError("Invalid subreddit name.")
    return value


def _fetch_reddit_posts(
    subreddit: str,
    limit: int = 10,
    timeout: int = 10,
) -> list[dict[str, Any]]:
    """Fetch public top-post metadata from Reddit's JSON endpoint."""
    subreddit = _clean_subreddit(subreddit)
    if not subreddit:
        return []

    limit = max(1, min(int(limit), 25))
    timeout = max(3, min(int(timeout), 30))

    url = (
        f"https://www.reddit.com/r/{subreddit}/top.json"
        f"?limit={limit}&t=day"
    )
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "AI-Dev-Team-MarketIntel/1.0 "
                          "(market intelligence utility)"
        },
    )

    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.loads(response.read().decode("utf-8"))

    posts: list[dict[str, Any]] = []
    for child in data.get("data", {}).get("children", []):
        item = child.get("data", {})
        title = str(item.get("title", "")).strip()
        if not title:
            continue

        posts.append(
            {
                "title": title,
                "score": int(item.get("score") or 0),
                "comments": int(item.get("num_comments") or 0),
                "url": str(item.get("url") or ""),
                "permalink": (
                    "https://www.reddit.com"
                    + str(item.get("permalink") or "")
                ),
                "created_utc": item.get("created_utc"),
            }
        )

    return posts


class MarketIntelAgent(BaseAgent):
    """
    Produces a compact market/trend intelligence digest.

    The agent is deliberately read-oriented:
    - it can collect public trend signals;
    - it can ask the configured LLM to interpret them;
    - it stores the result through the existing memory layer;
    - it does not automatically post, advertise, purchase, or contact leads.
    """

    name = "marketintel"
    description = (
        "Market intelligence and trend digest using configured public "
        "signals with LLM/offline fallback."
    )

    async def trends(
        self,
        subreddit: str | None = None,
        limit: int = 10,
        include_analysis: bool = True,
    ) -> dict[str, Any]:
        """
        Generate a trend digest.

        Returns a structured dictionary so the PM/UI can consume the result
        without parsing a human-readable message.
        """
        configured = subreddit or getattr(self.ctx.cfg, "trends_subreddit", "")
        configured = _clean_subreddit(configured)

        result: dict[str, Any] = {
            "ok": False,
            "agent": self.name,
            "source": None,
            "subreddit": configured or None,
            "items": [],
            "digest": "",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }

        if configured:
            try:
                posts = await asyncio.to_thread(
                    _fetch_reddit_posts,
                    configured,
                    limit,
                )

                if posts:
                    result["source"] = f"reddit:r/{configured}"
                    result["items"] = posts

                    titles = "\n".join(
                        f"- {item['title']}"
                        for item in posts
                    )

                    if include_analysis:
                        prompt = (
                            "You are a market intelligence analyst. "
                            "Analyze the supplied public trend signals. "
                            "Identify 3-5 themes, explain what each may "
                            "indicate for a business, and clearly separate "
                            "observed signals from interpretation. Do not "
                            "invent statistics or claim causation."
                        )
                        answer = await self._ask(
                            prompt,
                            f"Public trend signals from r/{configured}:\n{titles}",
                        )
                        digest = answer.strip() if answer else titles
                    else:
                        digest = titles

                    result["digest"] = digest
                    result["ok"] = True
                    self.remember(
                        "trend",
                        digest,
                        {
                            "source": result["source"],
                            "items": len(posts),
                        },
                    )
                    await self.publish(
                        "trends.updated",
                        "update",
                        result,
                    )
                    await self.say(
                        f"Market intelligence from r/{configured}:\n{digest}"
                    )
                    return result

            except (
                urllib.error.HTTPError,
                urllib.error.URLError,
                json.JSONDecodeError,
                OSError,
                ValueError,
            ) as exc:
                result["error"] = f"Public trend source failed: {exc!r}"
                await self.say(
                    "Public trend source failed; using fallback mode."
                )

        # LLM fallback when no usable public source is configured.
        fallback = await self._ask(
            "You are a market intelligence analyst. "
            "Provide a cautious, clearly labeled trend brief covering "
            "consumer behavior, technology, and real estate. "
            "Do not invent current statistics, events, or sources. "
            "State that the brief is an LLM-generated hypothesis when "
            "live evidence is unavailable.",
            "Generate three plausible trend hypotheses for business "
            "planning. Keep observations and hypotheses separate.",
        )

        if fallback and fallback.strip():
            result["source"] = "llm-fallback"
            result["digest"] = fallback.strip()
            result["ok"] = True
        else:
            result["source"] = "offline"
            result["digest"] = (
                "No live market source is configured and no LLM response "
                "was available. Set TRENDS_SUBREDDIT and/or "
                "OPENROUTER_API_KEY to enable richer intelligence."
            )

        self.remember(
            "trend",
            result["digest"],
            {"source": result["source"]},
        )
        await self.publish("trends.updated", "update", result)
        await self.say(result["digest"])
        return result

    async def health_check(self) -> dict[str, Any]:
        """Return configuration status without making an external request."""
        subreddit = getattr(self.ctx.cfg, "trends_subreddit", "")
        api_key = getattr(self.ctx.cfg, "openrouter_api_key", None)

        return {
            "agent": self.name,
            "ok": bool(subreddit or api_key),
            "reddit_configured": bool(subreddit),
            "llm_configured": bool(api_key),
            "live_fetch_note": (
                "Reddit access is attempted only when a subreddit is configured."
            ),
        }
