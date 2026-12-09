"""
agents/automation.py
--------------------
AutomationAgent — recurring-task scheduler + VLC media controller.

Scheduler
---------
    add_recurring(name, interval_minutes, message)  — register a task
    remove_recurring(task_id)                       — delete a task
    pause_recurring(task_id)                        — suspend without deleting
    resume_recurring(task_id)                       — re-enable
    list_recurring()                                — show all tasks + next-run
    tick()                                          — called every 60 s by the bus

VLC
---
    vlc_play(path_or_url)   — open and play a file or stream
    vlc_pause()             — toggle pause
    vlc_stop()              — stop playback
    vlc_volume(level)       — set volume 0-200 (100 = original)
    vlc_next()              — skip to next item in playlist
    vlc_prev()              — go to previous item
    vlc_queue(path_or_url)  — add to current playlist
    vlc_status()            — report current playback state

VLC backend priority:
    1. python-vlc  (pip install python-vlc)  — full feature set
    2. subprocess  (vlc binary on PATH)       — play-only fallback
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
import time
from datetime import datetime, timezone
from typing import Optional

from core.agent import BaseAgent

logger = logging.getLogger(__name__)

__all__ = ["AutomationAgent"]

_POLL_INTERVAL = 60          # seconds between tick() calls
_PAYLOAD_TRIM  = 200         # max chars stored per reminder payload

# ---------------------------------------------------------------------------
# VLC backend detection
# ---------------------------------------------------------------------------
try:
    import vlc as _vlc        # python-vlc
    _VLC_BINDING = True
    logger.info("automation: python-vlc binding available")
except ImportError:
    _vlc = None               # type: ignore
    _VLC_BINDING = False
    logger.warning("automation: python-vlc not found — using subprocess fallback")


class AutomationAgent(BaseAgent):
    name: str        = "automation"
    description: str = "Recurring task scheduler with VLC media control."

    # ------------------------------------------------------------------ #
    # Lifecycle                                                            #
    # ------------------------------------------------------------------ #

    def __init__(self, ctx):
        super().__init__(ctx)
        self.interval: int = _POLL_INTERVAL

        # VLC state
        self._vlc_instance: Optional[object] = None
        self._vlc_player:   Optional[object] = None
        self._vlc_playlist: list[str]        = []
        self._vlc_proc:     Optional[subprocess.Popen] = None  # subprocess fallback

    def topics(self) -> list[str]:
        return ["automation.command"]

    # ------------------------------------------------------------------ #
    # Scheduler — task management                                          #
    # ------------------------------------------------------------------ #

    async def add_recurring(
        self,
        name: str,
        interval_minutes: int,
        message: str,
        *,
        enabled: bool = True,
    ) -> int:
        """Register a new recurring task. Returns the task ID."""
        if interval_minutes < 1:
            await self.say("interval must be at least 1 minute.")
            return -1
        tid = self.ctx.db.add_recurring(name, interval_minutes, message)
        logger.info("automation: added task #%d '%s' every %dm", tid, name, interval_minutes)
        await self.say(
            f"task #{tid} '{name}' scheduled — fires every {interval_minutes} min."
        )
        return tid

    async def remove_recurring(self, task_id: int) -> None:
        """Permanently delete a recurring task."""
        self.ctx.db.remove_recurring(task_id)
        await self.say(f"task #{task_id} removed.")
        logger.info("automation: removed task #%d", task_id)

    async def pause_recurring(self, task_id: int) -> None:
        """Suspend a task without deleting it."""
        self.ctx.db.set_recurring_enabled(task_id, False)
        await self.say(f"task #{task_id} paused.")

    async def resume_recurring(self, task_id: int) -> None:
        """Re-enable a paused task."""
        self.ctx.db.set_recurring_enabled(task_id, True)
        await self.say(f"task #{task_id} resumed.")

    async def list_recurring(self) -> None:
        """Print all tasks with next-fire time and enabled status."""
        rows = self.ctx.db.recurring_tasks()
        if not rows:
            await self.say(
                'No recurring tasks. Add one: recurring-add "Name | 30 | Message"'
            )
            return

        now = time.time()
        lines = ["RECURRING TASKS", ""]
        for r in rows:
            next_run = r["last_run"] + r["interval_minutes"] * 60
            mins_left = max(0, int((next_run - now) / 60))
            status = "▶" if r.get("enabled", True) else "⏸"
            lines.append(
                f"  {status} #{r['id']:<4} {r['name']:<24} "
                f"every {r['interval_minutes']}min  "
                f"next in ~{mins_left}min"
            )

        await self.say("\n".join(lines))

    # ------------------------------------------------------------------ #
    # Scheduler — tick                                                     #
    # ------------------------------------------------------------------ #

    async def tick(self) -> None:
        """Poll all enabled tasks and fire any that are due."""
        now = time.time()
        try:
            tasks = self.ctx.db.recurring_tasks()
        except Exception as exc:
            logger.error("automation tick: db error fetching tasks: %s", exc)
            return

        for task in tasks:
            if not task.get("enabled", True):
                continue
            try:
                due = task["last_run"] + task["interval_minutes"] * 60
                if now < due:
                    continue

                self.ctx.db.mark_recurring_run(task["id"], now)
                msg = f"reminder — {task['name']}: {task['message']}"
                await self.say(msg)
                await self.publish(
                    "automation.reminder",
                    "fired",
                    {"id": task["id"], "name": task["name"], "message": task["message"]},
                )
                logger.info("automation: fired task #%d '%s'", task["id"], task["name"])
            except Exception as exc:
                logger.error(
                    "automation tick: error processing task #%s: %s",
                    task.get("id", "?"), exc,
                )

    # ------------------------------------------------------------------ #
    # VLC — internal setup                                                 #
    # ------------------------------------------------------------------ #

    def _ensure_vlc_instance(self) -> bool:
        """Initialise the python-vlc instance if not already done."""
        if not _VLC_BINDING:
            return False
        if self._vlc_instance is None:
            self._vlc_instance = _vlc.Instance("--no-xlib")
            self._vlc_player   = self._vlc_instance.media_player_new()
            logger.info("automation: VLC instance created")
        return True

    def _vlc_state_label(self) -> str:
        if not self._vlc_player:
            return "no player"
        state = self._vlc_player.get_state()
        return str(state).split(".")[-1].lower()  # e.g. "playing", "paused", "stopped"

    # ------------------------------------------------------------------ #
    # VLC — public commands                                                #
    # ------------------------------------------------------------------ #

    async def vlc_play(self, path_or_url: str) -> None:
        """Open and immediately play a file path or network URL."""
        self._vlc_playlist.append(path_or_url)

        if self._ensure_vlc_instance():
            media = self._vlc_instance.media_new(path_or_url)
            self._vlc_player.set_media(media)
            self._vlc_player.play()
            await self.say(f"VLC ▶ playing: {path_or_url}")
        else:
            # Subprocess fallback — kills any previous process first
            await self._vlc_subprocess_play(path_or_url)

    async def vlc_pause(self) -> None:
        """Toggle pause/resume on the current media."""
        if self._ensure_vlc_instance() and self._vlc_player:
            self._vlc_player.pause()
            await self.say(f"VLC ⏸/▶ toggled ({self._vlc_state_label()})")
        else:
            await self.say("VLC pause requires python-vlc; use vlc_stop() with subprocess fallback.")

    async def vlc_stop(self) -> None:
        """Stop playback (binding or subprocess)."""
        if self._vlc_player:
            self._vlc_player.stop()
            await self.say("VLC ⏹ stopped.")
        elif self._vlc_proc and self._vlc_proc.poll() is None:
            self._vlc_proc.terminate()
            self._vlc_proc = None
            await self.say("VLC ⏹ subprocess stopped.")
        else:
            await self.say("VLC: nothing playing.")

    async def vlc_volume(self, level: int) -> None:
        """Set volume. 0 = mute, 100 = original, 200 = double."""
        level = max(0, min(200, level))
        if self._ensure_vlc_instance() and self._vlc_player:
            self._vlc_player.audio_set_volume(level)
            await self.say(f"VLC 🔊 volume → {level}")
        else:
            await self.say("Volume control requires python-vlc.")

    async def vlc_next(self) -> None:
        """Skip to the next item in the internal playlist."""
        if not self._vlc_playlist:
            await self.say("VLC: playlist is empty.")
            return
        idx = self._vlc_playlist.index(
            self._vlc_player.get_media().get_mrl()
            if (self._vlc_player and self._vlc_player.get_media()) else self._vlc_playlist[0]
        ) if self._vlc_player and self._vlc_player.get_media() else -1
        nxt = (idx + 1) % len(self._vlc_playlist)
        await self.vlc_play(self._vlc_playlist[nxt])

    async def vlc_prev(self) -> None:
        """Go back to the previous item in the internal playlist."""
        if not self._vlc_playlist:
            await self.say("VLC: playlist is empty.")
            return
        idx = self._vlc_playlist.index(
            self._vlc_player.get_media().get_mrl()
            if (self._vlc_player and self._vlc_player.get_media()) else self._vlc_playlist[0]
        ) if self._vlc_player and self._vlc_player.get_media() else 1
        prev = (idx - 1) % len(self._vlc_playlist)
        await self.vlc_play(self._vlc_playlist[prev])

    async def vlc_queue(self, path_or_url: str) -> None:
        """Add a file/URL to the playlist without interrupting playback."""
        self._vlc_playlist.append(path_or_url)
        await self.say(f"VLC queued: {path_or_url} (position {len(self._vlc_playlist)})")

    async def vlc_status(self) -> None:
        """Report current playback state, volume, and playlist length."""
        if self._ensure_vlc_instance() and self._vlc_player:
            state  = self._vlc_state_label()
            vol    = self._vlc_player.audio_get_volume()
            media  = self._vlc_player.get_media()
            title  = media.get_mrl() if media else "none"
            length = self._vlc_player.get_length() // 1000  # seconds
            pos    = int(self._vlc_player.get_time() // 1000)
            await self.say(
                f"VLC STATUS\n"
                f"  state   : {state}\n"
                f"  track   : {title}\n"
                f"  position: {_fmt_time(pos)} / {_fmt_time(length)}\n"
                f"  volume  : {vol}\n"
                f"  playlist: {len(self._vlc_playlist)} item(s)"
            )
        elif self._vlc_proc and self._vlc_proc.poll() is None:
            await self.say("VLC STATUS\n  state: playing (subprocess, no detail available)")
        else:
            await self.say("VLC STATUS\n  state: idle")

    # ------------------------------------------------------------------ #
    # VLC — subprocess fallback                                            #
    # ------------------------------------------------------------------ #

    async def _vlc_subprocess_play(self, path_or_url: str) -> None:
        """Launch VLC binary as a subprocess (play-only, no runtime control)."""
        if self._vlc_proc and self._vlc_proc.poll() is None:
            self._vlc_proc.terminate()

        try:
            self._vlc_proc = await asyncio.create_subprocess_exec(
                "vlc", "--play-and-exit", path_or_url,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            await self.say(f"VLC ▶ (subprocess) playing: {path_or_url}")
        except FileNotFoundError:
            await self.say(
                "VLC not found. Install python-vlc (`pip install python-vlc`) "
                "or ensure the vlc binary is on PATH."
            )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fmt_time(seconds: int) -> str:
    """Format seconds as MM:SS or HH:MM:SS."""
    seconds = max(0, seconds)
    h, rem = divmod(seconds, 3600)
    m, s   = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
