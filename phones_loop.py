#!/usr/bin/env python3
"""
Build/verify loop for the phone-brokering vertical (Part 7).

Runs each part's tests in order and STOPS at the first failure, so a break is found where it was made, not three
parts later. Then runs the older hub suites to prove nothing else was disturbed. Writes phones/BUILD_LOG.md.

    python3 phones_loop.py                 everything
    python3 phones_loop.py --from 3        start at part 7.3 (still runs the regression suites at the end)
    python3 phones_loop.py --no-regression only the phone parts
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PARTS = [
    ("7.1 foundation: helpers, data, database, folders, docs", "tests/phones/test_p1_foundation.py"),
    ("7.2 find -> enrich -> verify", "tests/phones/test_p2_find_enrich_verify.py"),
    ("7.3 write -> approve -> send", "tests/phones/test_p3_write_send.py"),
    ("7.4 replies -> buyers -> deals -> profit", "tests/phones/test_p4_replies_deals.py"),
    ("7.5 hub wiring: commands, conductor, demo", "tests/phones/test_p5_hub.py"),
]
REGRESSION = [
    ("hub smoke test", "tests/smoke_test.py"),
    ("dev-team loop", "tests/dev_loop_test.py"),
    ("telegram bridge", "tests/telegram_test.py"),
    ("github alerts", "tests/github_test.py"),
]


def run(script: str):
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, script], cwd=ROOT, capture_output=True, text=True, timeout=300)
        out, ok = (r.stdout + r.stderr), r.returncode == 0
    except subprocess.TimeoutExpired as e:
        out, ok = f"TIMEOUT after 300s\n{(e.stdout or b'').decode(errors='ignore') if isinstance(e.stdout, bytes) else e.stdout or ''}", False
    m = re.search(r"(\d+) checks passed", out)
    return ok, (int(m.group(1)) if m else 0), time.time() - t0, out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", type=int, default=1, help="first phone part to run (1-5)")
    ap.add_argument("--no-regression", action="store_true")
    args = ap.parse_args()

    rows, failed = [], None
    for i, (label, script) in enumerate(PARTS, start=1):
        if i < args.start:
            continue
        print(f"\n=== part {label}")
        ok, n, secs, out = run(script)
        rows.append((label, "PASS" if ok else "FAIL", n, secs))
        print(f"    {'PASS' if ok else 'FAIL'}  {n} checks  {secs:.1f}s")
        if not ok:
            failed = (label, out)
            break

    if failed is None and not args.no_regression:
        for label, script in REGRESSION:
            print(f"\n=== regression: {label}")
            ok, _, secs, out = run(script)
            rows.append((f"regression: {label}", "PASS" if ok else "FAIL", 0, secs))
            print(f"    {'PASS' if ok else 'FAIL'}  {secs:.1f}s")
            if not ok:
                failed = (label, out)
                break

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    total = sum(r[2] for r in rows)
    lines = [f"# Phone brokering build log", "", f"Last run: {stamp}  -  {'ALL GREEN' if failed is None else 'STOPPED AT A FAILURE'}",
             f"Checks passed this run: {total}", "", "| Part | Result | Checks | Seconds |", "|---|---|---|---|"]
    lines += [f"| {l} | {r} | {n or ''} | {s:.1f} |" for l, r, n, s in rows]
    if failed:
        lines += ["", f"## First failure: {failed[0]}", "", "```", failed[1].strip()[-3000:], "```"]
    (ROOT / "phones" / "BUILD_LOG.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n" + "-" * 60)
    if failed:
        print(f"STOPPED at: {failed[0]}\n\n{failed[1].strip()[-1800:]}")
        return 1
    print(f"ALL GREEN: {total} phone checks + {len(REGRESSION) if not args.no_regression else 0} older suites. Log: phones/BUILD_LOG.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
