"""
Minimal async pub/sub bus. Agents subscribe to topics (via their topics()
method, wired up in main.py) and get a Msg on every publish to a topic
they're subscribed to. Nothing like this was in your docs — they only show
agents calling self.publish(...) and reading msg.type/msg.payload — so this
is the missing piece that actually makes those calls do something.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Msg:
    type: str
    payload: dict
    topic: str = ""
    source: str = ""
    ts: float = field(default_factory=time.time)


class Bus:
    def __init__(self):
        self._subs: dict[str, list] = {}

    def subscribe(self, topic: str, agent) -> None:
        self._subs.setdefault(topic, [])
        if agent not in self._subs[topic]:
            self._subs[topic].append(agent)

    async def publish(self, topic: str, msg: Msg) -> None:
        msg.topic = topic
        for agent in list(self._subs.get(topic, [])):
            try:
                await agent.on_message(msg)
            except Exception as e:  # one subscriber's bug shouldn't take the bus down
                print(f"[bus] {agent.name} failed handling {topic}/{msg.type}: {e!r}")
