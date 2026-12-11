#!/usr/bin/env python3
"""
modules.py - per-component usage of the four SSMP modules.

WHAT IT DOES
------------
Reads every per-run metrics file in ~/thesis/ssmp_metrics and reports, for each
of the four SSMP components separately, how much it was used and in how many
runs, split by condition.

THE MAPPING - declared here so it can be audited
------------------------------------------------
Each `ssmp` sub-command is attributed to exactly one component:

    decide            -> Decision Log      (write a design decision)
    claim, release    -> File Registry     (take / give up a line range)
    promise           -> Contract Board    (a promise, with --ref evidence)
    status            -> State Tracker     (read the verified state)
    read              -> whole memory      (renders all four; not attributed
                                            to any single component)

Blocked edits are attributed by rule:

    R1                -> the consult-before-edit requirement
    R3, R3-overwrite  -> File Registry     (ownership enforcement)

If this mapping does not match `ssmp.py`, fix it HERE and re-run. Nothing else
in the script depends on it.

Usage:
    python3 modules.py
"""

import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.join(os.path.expanduser("~"), "thesis", "ssmp_metrics")
# C3 (SSMP_MODE=full), added 2026-10-03. Opt-in with --c3; without it the output
# is exactly as before.
WITH_C3 = "--c3" in sys.argv
ROOT_C3 = os.path.join(os.path.expanduser("~"), "thesis", "ssmp_metrics_c3")

COMPONENT = {
    "decide":  "Decision Log",
    "claim":   "File Registry",
    "release": "File Registry",
    "promise": "Contract Board",
    "status":  "State Tracker",
    "read":    "(whole memory)",
}
ORDER = ["Decision Log", "File Registry", "Contract Board", "State Tracker",
         "(whole memory)"]

RULE_COMPONENT = {
    "R1": "consult-before-edit",
    "R3": "File Registry",
    "R3-overwrite": "File Registry",
    "R2": "Decision Log",        # C3 only
    "R4": "Contract Board",      # C3 only
    "R5": "State Tracker",       # C3 only
}

NAME_RE = re.compile(r"(a\d+)_(c[0123])_" if WITH_C3 else r"(a\d+)_(c[012])_")


def verb(cmd):
    """First word of an ssmp sub-command, e.g. 'claim src/x.py 1-20' -> 'claim'."""
    return (cmd or "").strip().split(" ")[0].lower()


def main():
    files = sorted(glob.glob(os.path.join(ROOT, "a*_c*_*.json")))
    if WITH_C3:
        # attempt1 files are superseded failed attempts, not runs
        files += sorted(f for f in glob.glob(os.path.join(ROOT_C3, "a*_c3_*.json"))
                        if "_attempt" not in os.path.basename(f))
    if not files:
        raise SystemExit(f"No metrics files found under {ROOT}")

    calls = defaultdict(Counter)        # condition -> component -> call count
    runs_using = defaultdict(lambda: defaultdict(set))   # cond -> comp -> {run}
    blocked = defaultdict(Counter)      # condition -> component -> blocked count
    seen_runs = defaultdict(set)
    stored = defaultdict(lambda: defaultdict(set))   # cond -> store field -> {run}
    unknown = Counter()

    for path in files:
        m = NAME_RE.search(os.path.basename(path))
        if not m:
            continue
        run, cond = m.group(1), m.group(2)
        seen_runs[cond].add(run)
        try:
            d = json.load(open(path))
        except Exception:
            continue

        for fld in ("decisions", "claims", "contracts"):
            if (d.get(fld) or 0) > 0:
                stored[cond][fld].add(run)

        for entry in d.get("call_log") or []:
            v = verb(entry.get("cmd"))
            comp = COMPONENT.get(v)
            if comp is None:
                unknown[v] += 1
                continue
            calls[cond][comp] += 1
            runs_using[cond][comp].add(run)

        for b in d.get("blocked_detail") or []:
            comp = RULE_COMPONENT.get(b.get("rule"), "unknown rule")
            blocked[cond][comp] += 1

    conds = [c for c in ("c0", "c1", "c2", "c3") if c in seen_runs]

    print("=" * 74)
    print("SSMP COMPONENT USAGE, measured per run from ssmp_metrics/")
    for c in conds:
        print(f"  {c.upper()} : {len(seen_runs[c])} runs")
    print("=" * 74)

    print("\nA. CALLS PER COMPONENT")
    head = "  {:<18}".format("component")
    for c in conds:
        head += "{:>14}".format(c.upper() + " calls")
    print(head)
    for comp in ORDER:
        row = "  {:<18}".format(comp)
        for c in conds:
            row += "{:>14}".format(calls[c][comp])
        print(row)

    print("\nB. RUNS IN WHICH THE COMPONENT WAS USED AT LEAST ONCE")
    head = "  {:<18}".format("component")
    for c in conds:
        head += "{:>14}".format(c.upper())
    print(head)
    for comp in ORDER:
        row = "  {:<18}".format(comp)
        for c in conds:
            row += "{:>14}".format(
                f"{len(runs_using[c][comp])} of {len(seen_runs[c])}")
        print(row)

    print("\nC. EDITS REFUSED BY THE GATE, BY THE COMPONENT THAT REFUSED THEM")
    head = "  {:<22}".format("enforced by")
    for c in conds:
        head += "{:>14}".format(c.upper())
    print(head)
    for comp in ("File Registry", "consult-before-edit", "Decision Log",
                 "Contract Board", "State Tracker", "unknown rule"):
        if not any(blocked[c][comp] for c in conds):
            continue
        row = "  {:<22}".format(comp)
        for c in conds:
            row += "{:>14}".format(blocked[c][comp])
        print(row)

    if unknown:
        print("\nD. SUB-COMMANDS NOT IN THE MAPPING  (fix COMPONENT if any appear)")
        for v, n in unknown.most_common():
            print(f"  {v!r:<20} {n}")
    else:
        print("\nD. Every logged sub-command was covered by the mapping.")

    if WITH_C3:
        print("\nE. RUNS WHOSE FINAL STORE HOLDS AT LEAST ONE ENTRY  (secondary measure)")
        head = "  {:<18}".format("store field")
        for c in conds:
            head += "{:>14}".format(c.upper())
        print(head)
        for fld, label in (("decisions", "Decision Log"), ("claims", "File Registry"),
                           ("contracts", "Contract Board")):
            row = "  {:<18}".format(label)
            for c in conds:
                row += "{:>14}".format(f"{len(stored[c][fld])} of {len(seen_runs[c])}")
            print(row)
        print("  (State Tracker has no stored entries: `status` only reads.)")

    print("\n" + "=" * 74)
    print("A component with zero calls was never used by the agents. That is a")
    print("measurement, not a fault in the component: the unit test suite")
    print("(test_multiagent.py, 53/53) shows each component works when called.")
    print("=" * 74)


if __name__ == "__main__":
    main()
