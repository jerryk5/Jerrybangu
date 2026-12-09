"""
Thin wrapper around the OpenRouter chat-completions API. Every agent's
self._ask() bottoms out here. With no OPENROUTER_API_KEY set, this returns
None immediately and every agent falls back to its deterministic/offline
behaviour — per your setup guide, that's a supported first-class mode
("Tier 0 — runs today with zero keys"), not a degraded one.

Uses stdlib urllib only, so the hub needs zero third-party packages to run
in offline mode.
"""
from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request


def _post_sync(api_key: str, model: str, system: str, user: str, temp: float, timeout: int = 60) -> str:
    body = json.dumps({
        "model": model,
        "temperature": temp,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


async def ask(cfg, system: str, user: str, temp: float = 0.7):
    if not cfg.has_llm:
        return None
    try:
        return await asyncio.to_thread(_post_sync, cfg.openrouter_api_key, cfg.model, system, user, temp)
    except (urllib.error.URLError, KeyError, ValueError, TimeoutError, OSError) as e:
        print(f"[llm] call failed, falling back to offline mode: {e!r}")
        return None
