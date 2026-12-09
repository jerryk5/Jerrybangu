"""
Real system-health + local-secrets-hygiene checks, using psutil - one of
the tools your Part-1 coverage table said the original hub already used
("psutil, RSS, Reddit, CSV"), so this reconstructs that rather than
inventing something unrelated.
"""
from __future__ import annotations

import stat
from pathlib import Path

from core.agent import BaseAgent

try:
    import psutil
    HAVE_PSUTIL = True
except ImportError:
    HAVE_PSUTIL = False


class SecurityAgent(BaseAgent):
    name, description = "security", "System resource checks + local secrets hygiene (.env permissions)."

    def __init__(self, ctx):
        super().__init__(ctx)
        self.interval = 15 * 60  # auto-scan every 15 minutes

    async def tick(self):
        await self.scan()

    async def scan(self):
        lines = []
        if HAVE_PSUTIL:
            cpu = psutil.cpu_percent(interval=0.2)
            mem = psutil.virtual_memory().percent
            disk = psutil.disk_usage(".").percent
            lines.append(f"cpu {cpu:.0f}% | mem {mem:.0f}% | disk {disk:.0f}%")
            if max(cpu, mem, disk) > 90:
                await self.publish("security.alert", "resource",
                                    {"cpu": cpu, "mem": mem, "disk": disk})
                lines.append("ALERT: a resource is over 90%")
        else:
            lines.append("psutil not installed - pip install psutil for resource checks")

        env_path = Path(".env")
        if env_path.exists():
            mode = stat.S_IMODE(env_path.stat().st_mode)
            if mode & 0o077:
                lines.append(f".env is readable by group/others (mode {oct(mode)}) - consider: chmod 600 .env")
            else:
                lines.append(".env permissions look fine (owner-only)")
        else:
            lines.append("no .env file yet (fine if you're running fully offline)")

        self.remember("scan", "\n".join(lines))
        await self.say("SECURITY SCAN\n" + "\n".join(f"  {l}" for l in lines))
