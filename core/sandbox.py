"""
Runs a dev-team project's tests.py inside an ephemeral, locked-down Docker
container instead of directly on this machine, so LLM-written code can't
read secrets, reach the network, or damage the host while being graded.

Copied from your doc almost verbatim (cleaned up the imports).

  --network none          generated code can't phone home (no exfil, no C2)
  -v ...:/src:ro          host project mounted READ-ONLY
  --read-only + tmpfs     container filesystem is immutable except scratch space
  --memory/--cpus/--pids  caps stop fork bombs & crypto-miners
  no-new-privileges       no privilege escalation inside the container
"""
from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

DEFAULT_IMAGE = "python:3.12-slim"


def docker_available() -> bool:
    return shutil.which("docker") is not None


async def run_tests(project_dir: str, image: str = DEFAULT_IMAGE, timeout: int = 150):
    """Returns (passed: bool, log: str)."""
    src = str(Path(project_dir).resolve())
    cmd = [
        "docker", "run", "--rm",
        "--network", "none",
        "--read-only",
        "--tmpfs", "/tmp:rw,size=32m",
        "--tmpfs", "/app:rw,size=64m",
        "-w", "/app",
        "--memory", "256m", "--cpus", "1", "--pids-limit", "128",
        "--security-opt", "no-new-privileges",
        "-v", f"{src}:/src:ro",
        image, "sh", "-c",
        "cp -r /src/. /app/ && timeout 120 python tests.py",
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return False, "SANDBOX TIMEOUT"
    log = out.decode(errors="replace")
    passed = proc.returncode == 0 and "ALL TESTS PASSED" in log
    return passed, log
