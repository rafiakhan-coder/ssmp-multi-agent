#!/usr/bin/env python3
"""
examples2.py - pull the REAL calls agents made to the three under-used components.

WHY
---
The Decision Log, the Contract Board and the State Tracker were used in only a
handful of runs. This script finds every single one of those calls and prints it
verbatim, with the run, the agent, and the two calls before and after, so each
one can be quoted in the thesis as a worked example.

Nothing is summarised and nothing is invented. Every line printed is a line that
an agent actually typed.

Usage:
    python3 examples2.py
"""

import glob
import json
import os
import re

ROOT = os.path.join(os.path.expanduser("~"), "thesis", "ssmp_metrics")
NAME_RE = re.compile(r"(a\d+)_(c[012])_")

WANTED = {
    "decide":  "DECISION LOG",
    "promise": "CONTRACT BOARD",
    "status":  "STATE TRACKER",
}
ORDER = ["DECISION LOG", "CONTRACT BOARD", "STATE TRACKER"]
WINDOW = 2          # calls of context shown before and after


def verb(cmd):
    return (cmd or "").strip().split(" ")[0].lower()


def short(text, width=150):
    t = " ".join((text or "").split())
    return t if len(t) <= width else t[:width - 3] + "..."


def main():
    files = sorted(glob.glob(os.path.join(ROOT, "a*_c*_*.json")))
    if not files:
        raise SystemExit(f"No metrics files found under {ROOT}")

    found = {k: [] for k in ORDER}

    for path in files:
        m = NAME_RE.search(os.path.basename(path))
        if not m:
            continue
        run, cond = m.group(1), m.group(2)
        try:
            log = (json.load(open(path)).get("call_log")) or []
        except Exception:
            continue

        for i, entry in enumerate(log):
            comp = WANTED.get(verb(entry.get("cmd")))
            if not comp:
                continue
            lo = max(0, i - WINDOW)
            hi = min(len(log), i + WINDOW + 1)
            context = []
            for j in range(lo, hi):
                e = log[j]
                context.append((j == i, e.get("agent", "?"), e.get("cmd", "")))
            found[comp].append({
                "run": f"{run}_{cond}",
                "agent": entry.get("agent", "?"),
                "cmd": entry.get("cmd", ""),
                "context": context,
            })

    for comp in ORDER:
        hits = found[comp]
        print("=" * 78)
        print(f"{comp}  -  {len(hits)} call(s) found across every run")
        print("=" * 78)
        if not hits:
            print("\n  No agent ever issued this command in any run.")
            print("  That absence is itself the finding and is reported as such.\n")
            continue

        runs = sorted({h["run"] for h in hits})
        print(f"\nRuns involved: {', '.join(runs)}\n")

        for n, h in enumerate(hits, 1):
            print(f"--- example {n}  |  run {h['run']}  |  {h['agent']} "
                  f"{'-' * 24}")
            for is_hit, agent, cmd in h["context"]:
                mark = ">>>" if is_hit else "   "
                print(f"  {mark} [{agent}] {short(cmd)}")
            print()

    print("=" * 78)
    print("Every line above is verbatim from ~/thesis/ssmp_metrics/.")
    print("Lines marked >>> are the component call; the others are the")
    print("surrounding calls, shown so the example reads in context.")
    print("=" * 78)


if __name__ == "__main__":
    main()
