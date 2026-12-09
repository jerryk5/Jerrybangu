"""
Marketing Agent - upgraded version.

Purpose
-------
Creates platform-specific marketing copy and lightweight campaign assets.

This agent is intentionally focused on content generation. It does not
automatically publish, spend advertising money, contact customers, or access
social-media accounts.

It is designed to work with the existing BaseAgent._ask(), remember(), and
say() interfaces used by the AI development team.
"""

from __future__ import annotations

import re
from typing import Any

from core.agent import BaseAgent


class MarketingAgent(BaseAgent):
    name = "marketing"
    description = (
        "Creates platform-specific marketing copy, campaign ideas, "
        "calls-to-action, and content variations."
    )

    SUPPORTED_PLATFORMS = {
        "facebook",
        "instagram",
        "linkedin",
        "x",
        "twitter",
        "tiktok",
        "whatsapp",
        "website",
        "email",
        "general",
    }

    MAX_TEXT_LENGTH = 12000

    @staticmethod
    def _clean(value: Any, default: str = "") -> str:
        text = str(value or "").strip()
        return text or default

    @classmethod
    def _platform(cls, platform: str) -> str:
        value = cls._clean(platform, "general").lower()
        return value if value in cls.SUPPORTED_PLATFORMS else "general"

    @staticmethod
    def _fallback(platform: str, business: str, offer: str, audience: str) -> str:
        business = business or "Our business"
        offer = offer or "our services"
        audience = audience or "customers"

        if platform == "linkedin":
            return (
                f"{business} helps {audience} with {offer}. "
                "We focus on practical value, reliable service, and a better "
                "customer experience. Get in touch to learn more."
            )
        if platform in {"instagram", "tiktok"}:
            return (
                f"Looking for {offer}? 👀\n\n"
                f"{business} is here to help {audience}. "
                "Send us a message to learn more."
            )
        if platform == "whatsapp":
            return (
                f"Hello! {business} is currently offering {offer}. "
                f"If you are interested, reply here and we will share the details."
            )
        return (
            f"{business}: {offer}. "
            f"A practical option for {audience}. "
            "Message us for more information."
        )

    async def draft(
        self,
        platform: str,
        business: str = "",
        offer: str = "",
        audience: str = "",
        tone: str = "natural",
        call_to_action: str = "",
    ):
        """Generate one platform-specific marketing post."""
        platform = self._platform(platform)
        business = self._clean(business)
        offer = self._clean(offer)
        audience = self._clean(audience)
        tone = self._clean(tone, "natural")
        call_to_action = self._clean(call_to_action)

        prompt = (
            "You are a professional marketing copywriter. "
            f"Write one concise {platform} marketing post. "
            f"Tone: {tone}. "
            "Avoid unsupported claims, fake statistics, and exaggerated promises. "
            "Make the copy useful and natural. "
            f"Business: {business or 'not specified'}. "
            f"Offer: {offer or 'not specified'}. "
            f"Audience: {audience or 'not specified'}. "
            f"Call to action: {call_to_action or 'use a natural CTA'}. "
            "Return only the final post."
        )

        context = (
            f"Platform: {platform}\n"
            f"Business: {business}\n"
            f"Offer: {offer}\n"
            f"Audience: {audience}\n"
            f"Tone: {tone}\n"
            f"CTA: {call_to_action}"
        )

        text = await self._ask(prompt, context, temp=0.7)
        text = self._clean(text)

        if not text:
            text = self._fallback(platform, business, offer, audience)

        text = text[:self.MAX_TEXT_LENGTH]
        self.remember("draft", text, {"platform": platform})
        await self.say(text)

        return {
            "ok": True,
            "platform": platform,
            "text": text,
        }

    async def generate_campaign(
        self,
        business: str,
        offer: str,
        audience: str = "",
        goal: str = "awareness",
        tone: str = "natural",
    ):
        """Generate a compact campaign concept for multiple platforms."""
        business = self._clean(business, "Business")
        offer = self._clean(offer, "the offer")
        audience = self._clean(audience, "target customers")
        goal = self._clean(goal, "awareness")
        tone = self._clean(tone, "natural")

        prompt = (
            "You are a marketing strategist. Create a concise campaign plan "
            "for a small business. Include: campaign idea, target audience, "
            "core message, CTA, and one short post concept for Facebook, "
            "Instagram, LinkedIn, WhatsApp, and TikTok. "
            "Do not invent statistics or customer results."
        )

        context = (
            f"Business: {business}\n"
            f"Offer: {offer}\n"
            f"Audience: {audience}\n"
            f"Goal: {goal}\n"
            f"Tone: {tone}"
        )

        text = await self._ask(prompt, context, temp=0.7)
        text = self._clean(text)

        if not text:
            text = (
                f"CAMPAIGN: {business} - {offer}\n"
                f"Audience: {audience}\n"
                f"Goal: {goal}\n"
                "Core message: Show the practical value of the offer.\n"
                "CTA: Contact us to learn more."
            )

        text = text[:self.MAX_TEXT_LENGTH]
        self.remember("campaign", text, {"business": business, "goal": goal})
        await self.say(text)

        return {"ok": True, "campaign": text}

    async def hashtags(
        self,
        topic: str,
        platform: str = "instagram",
        count: int = 8,
    ):
        """Generate a small set of relevant hashtags."""
        platform = self._platform(platform)
        topic = self._clean(topic, "business")
        try:
            count = max(1, min(int(count), 20))
        except (TypeError, ValueError):
            count = 8

        prompt = (
            f"Generate {count} relevant hashtags for {platform}. "
            "Keep them specific to the topic, avoid spammy or misleading tags, "
            "and return hashtags only."
        )

        text = self._clean(
            await self._ask(prompt, f"Topic: {topic}", temp=0.5)
        )

        if not text:
            words = re.findall(r"[A-Za-z0-9]+", topic.lower())
            base = "_".join(words[:3]) or "business"
            tags = [f"#{base}", "#business", "#customers", "#services"]
            text = " ".join(tags[:count])

        self.remember("hashtags", text, {"topic": topic, "platform": platform})
        await self.say(text)

        return {
            "ok": True,
            "platform": platform,
            "topic": topic,
            "hashtags": text,
        }

    async def content_ideas(
        self,
        topic: str,
        count: int = 10,
    ):
        """Generate reusable content ideas."""
        topic = self._clean(topic, "the business")
        try:
            count = max(1, min(int(count), 30))
        except (TypeError, ValueError):
            count = 10

        prompt = (
            f"Generate {count} practical content ideas about {topic}. "
            "Mix educational, customer-focused, behind-the-scenes, "
            "problem/solution, and promotional ideas. Number the ideas."
        )

        text = self._clean(await self._ask(prompt, f"Topic: {topic}", temp=0.7))

        if not text:
            text = "\n".join(
                [
                    "1. Explain a common customer problem and how the business solves it.",
                    "2. Show how the product or service is used.",
                    "3. Share a frequently asked question.",
                    "4. Introduce the people behind the business.",
                    "5. Explain one useful tip related to the offer.",
                ][:count]
            )

        self.remember("content_ideas", text, {"topic": topic})
        await self.say(text)

        return {"ok": True, "topic": topic, "ideas": text}

    async def health_check(self):
        """Verify that the marketing agent can be instantiated and called."""
        try:
            result = await self._ask(
                "Reply with exactly OK.",
                "Marketing agent health check.",
                temp=0,
            )
            ok = bool(self._clean(result))
            await self.say("marketing agent: OK" if ok else "marketing agent: fallback mode")
            return {"ok": ok}
        except Exception as exc:
            await self.say(f"marketing agent error: {exc!r}")
            return {"ok": False, "error": repr(exc)}
