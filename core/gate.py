"""
Human-in-the-loop approval. Every agent action tagged risk="medium" or
"high" blocks here until you type `approve <id>` / `deny <id>` at the hub
prompt. risk="low" auto-approves. This is what every self.act(...) call in
your docs assumes exists — it didn't, so this is a fresh implementation.
"""
from __future__ import annotations

import asyncio


class Gate:
    def __init__(self, display: asyncio.Queue):
        self.display = display
        self.pending: dict[int, asyncio.Future] = {}
        self._next_id = 1

    async def request(self, agent_name: str, title: str, details: str, risk: str = "low") -> bool:
        if risk not in ("medium", "high"):
            return True
        gid = self._next_id
        self._next_id += 1
        fut = asyncio.get_running_loop().create_future()
        self.pending[gid] = fut
        await self.display.put(
            f"[gate] APPROVAL NEEDED #{gid} [{agent_name}] {title}\n{details}\n"
            f"        -> approve {gid}   or   deny {gid}")
        try:
            return await fut
        finally:
            self.pending.pop(gid, None)

    async def resolve(self, gid: int, approved: bool) -> bool:
        fut = self.pending.get(gid)
        if fut is None:
            await self.display.put(f"[gate] no pending approval #{gid}.")
            return False
        if not fut.done():
            fut.set_result(approved)
        await self.display.put(f"[gate] {'approved' if approved else 'denied'} #{gid}")
        return True

    def list_pending(self):
        return list(self.pending.keys())
