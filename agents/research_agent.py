"""
Research digest. If RESEARCH_FEED_URL is set, fetches and lists that RSS
feed's latest headlines; otherwise falls back to an LLM-synthesized
digest, and finally to a plain offline notice - the same fallback chain
used everywhere else in the hub.

NOTE: this build's sandbox only allows network egress to package
registries and github, not arbitrary news sites, so the live-fetch path
is written and error-handled but NOT live-tested here - only the
fallback path is verified. Point RESEARCH_FEED_URL at a real feed on
your machine to try it for real.
"""
from __future__ import annotations

import asyncio
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from core.agent import BaseAgent


def _fetch_rss_titles(url: str, limit: int = 5, timeout: int = 10) -> list[str]:
    """Helper function to fetch and parse RSS/Atom feed titles synchronously."""
    req = urllib.request.Request(url, headers={"User-Agent": "business-hub/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        tree = ET.parse(resp)
        root = tree.getroot()

    titles = []
    # Handle standard RSS items or Atom entries
    for item in root.iter():
        if item.tag.endswith("item") or item.tag.endswith("entry"):
            title_el = item.find("title")
            if title_el is not None and title_el.text:
                cleaned_title = title_el.text.strip()
                if cleaned_title and cleaned_title not in titles:
                    titles.append(cleaned_title)
                    if len(titles) >= limit:
                        break

    # Fallback to general iteration if standard item/entry structure wasn't caught explicitly
    if not titles:
        for el in root.iter():
            if el.tag.endswith("title") and el.text:
                t = el.text.strip()
                if t:
                    titles.append(t)
        # Skip the channel/feed title itself if we matched it
        titles = titles[1:limit + 1] if len(titles) > 1 else titles[:limit]

    return titles[:limit]


class ResearchAgent(BaseAgent):
    name, description = "research", "Synthesizes headlines into a digest (RSS if configured, else LLM/offline)."

    async def news(self, limit: int = 5):
        """Fetch news from configured RSS feed, fallback to LLM summary, or offline notice."""
        feed_url = getattr(self.ctx.cfg, "research_feed_url", None)

        if feed_url:
            try:
                titles = await asyncio.to_thread(_fetch_rss_titles, feed_url, limit)
                if titles:
                    text = "\n".join(f"- {t}" for t in titles)
                    self.remember("digest", text, {"source": feed_url})
                    await self.publish("news.digest", "digest", {"text": text})
                    await self.say(f"From {feed_url}:\n{text}")
                    return
            except (urllib.error.URLError, ET.ParseError, OSError, ValueError) as e:
                await self.say(f"Feed fetch failed ({e!r}), falling back to AI/offline digest...")

        # Fallback to LLM-synthesized digest
        try:
            text = await self._ask(
                "You are a professional research analyst. Write a concise, professional 3-bullet news digest.",
                "General business/tech news today."
            )
        except Exception as e:
            text = None
            await self.say(f"LLM request failed: {e!r}")

        # Final fallback to offline notice
        if not text:
            text = (
                "No live source configured - set RESEARCH_FEED_URL to an RSS feed, add "
                "OPENROUTER_API_KEY, or swap in Tavily/Serper per your setup guide."
            )

        self.remember("digest", text)
        await self.publish("news.digest", "digest", {"text": text})
        await self.say(text)
