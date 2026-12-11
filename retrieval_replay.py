#!/usr/bin/env python3
"""
retrieval_replay.py - how much protocol traffic a retrieval layer removes.

WHAT THIS IS
------------
The same method as replay_gate.py: take the commands the agents REALLY
issued, and replay them against a modified rule. Nothing is re-run, no
API is called, no recorded result is touched.

WHAT IT MEASURES
----------------
  1. REDUNDANT READS.
     A read is redundant when the shared memory has not changed since
     that same agent's previous read. A retrieval layer that answered
     "nothing new since you last looked" would remove exactly these.

     Memory is treated as changed by: decide, claim, release, promise.
     read and status do not change it.

  2. REPEAT CLAIMS  (a PROXY, clearly labelled as one).
     The same agent claiming the same file again, with no release of its
     own in between. In every pilot transcript this pattern was an
     over-broad claim, a rejection, and a narrower re-claim. The metrics
     files do NOT record whether a call was rejected, so this is an UPPER
     BOUND on rejection-and-retry cycles, not a rejection count.

  3. The recomputed overhead if the redundant reads were removed.

READ-ONLY. Opens files under ~/thesis/ssmp_metrics and ~/thesis/logs.
Writes nothing anywhere.

LIMITATION, STATED UP FRONT
---------------------------
A replay counts what would have been avoided GIVEN THE SAME BEHAVIOUR.
It cannot predict how an agent would act differently if reads were
cheaper. This is the same limitation already recorded for the gate
replay, and it must be quoted alongside any number this script prints.

Usage:
    python3 retrieval_replay.py
"""

import glob
import json
import os
import re
from collections import Counter, defaultdict

HOME = os.path.expanduser("~")
METRICS = os.path.join(HOME, "thesis", "ssmp_metrics")
LOGS = os.path.join(HOME, "thesis", "logs")

RUN_RE = re.compile(r"(a\d+)_(c[012])")

MUTATORS = {"decide", "claim", "release", "promise"}
READERS = {"read", "status"}
VERBS = ["read", "claim", "release", "promise", "status", "decide"]

CALL_LIST_KEYS = ("calls", "ssmp_call_log", "call_log", "ssmp_calls",
                  "log", "events", "history", "protocol_calls", "commands")


def as_text(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return " ".join(as_text(x) for x in v)
    if isinstance(v, dict):
        return " ".join(f"{k}={as_text(x)}" for k, x in v.items())
    return str(v)


def find_call_list(obj, depth=0):
    if depth > 5:
        return None
    if isinstance(obj, list):
        dicts = [x for x in obj if isinstance(x, dict)]
        if dicts and len(dicts) == len(obj):
            joined = " ".join(as_text(x) for x in dicts[:6]).lower()
            if any(v in joined for v in VERBS):
                return obj
        for x in obj:
            got = find_call_list(x, depth + 1)
            if got:
                return got
        return None
    if isinstance(obj, dict):
        for k in CALL_LIST_KEYS:
            if k in obj:
                got = find_call_list(obj[k], depth + 1)
                if got:
                    return got
        for v in obj.values():
            got = find_call_list(v, depth + 1)
            if got:
                return got
    return None


def split_call(item):
    """Return (agent, verb, target, ts) from one logged call."""
    agent = as_text(item.get("agent") or item.get("agent_id")
                    or item.get("author") or "?")
    cmd = as_text(item.get("cmd") or item.get("command")
                  or item.get("call") or item.get("line") or "")
    cmd = re.sub(r"^\s*ssmp\s+", "", cmd.strip())
    parts = re.split(r"\s+", cmd) if cmd else []
    verb = parts[0].lower() if parts else ""
    target = parts[1] if len(parts) > 1 else ""
    try:
        ts = float(item.get("ts") or item.get("timestamp") or 0.0)
    except (TypeError, ValueError):
        ts = 0.0
    return agent, verb, target, ts


def steps_for(run):
    total = 0
    for p in glob.glob(os.path.join(LOGS, run, "**", "*_traj.json"),
                       recursive=True):
        if "_full_traj" in os.path.basename(p):
            continue
        try:
            d = json.load(open(p))
        except Exception:
            continue
        s = d.get("steps")
        if isinstance(s, int):
            total += s
    return total


def replay(calls):
    """Walk one run's calls in time order and apply the improved read."""
    events = []
    for it in calls:
        if isinstance(it, dict):
            events.append(split_call(it))
    events.sort(key=lambda e: e[3])

    version = 0
    last_seen = {}
    claimed_files = defaultdict(set)
    redundant = 0
    useful = 0
    repeat_claims = 0
    verbs = Counter()

    for agent, verb, target, _ in events:
        if verb:
            verbs[verb] += 1

        if verb == "read":
            if last_seen.get(agent) == version:
                redundant += 1
            else:
                useful += 1
                last_seen[agent] = version
            continue

        if verb == "claim":
            if target and target in claimed_files[agent]:
                repeat_claims += 1
            if target:
                claimed_files[agent].add(target)
            version += 1
            continue

        if verb == "release":
            if target:
                claimed_files[agent].discard(target)
            else:
                claimed_files[agent].clear()
            version += 1
            continue

        if verb in MUTATORS:
            version += 1

    return {"redundant": redundant, "useful": useful,
            "repeat_claims": repeat_claims, "verbs": verbs,
            "total": sum(verbs.values())}


def main():
    files = sorted(glob.glob(os.path.join(METRICS, "a*_c*_*.json")))
    if not files:
        print(f"No metrics files found under {METRICS}")
        return

    runs = {}
    for path in files:
        m = RUN_RE.search(os.path.basename(path))
        if not m:
            continue
        run, cond = m.group(0), m.group(2)
        try:
            obj = json.load(open(path))
        except Exception:
            continue
        calls = find_call_list(obj)
        if not calls:
            continue
        rec = replay(calls)
        rec["cond"] = cond
        rec["steps"] = steps_for(run)
        runs[run] = rec

    if not runs:
        print("No run could be replayed.")
        return

    conds = sorted({r["cond"] for r in runs.values()})

    def agg(cond, key):
        return sum(r[key] for r in runs.values() if r["cond"] == cond)

    print("=" * 76)
    print("1. REDUNDANT READS  -  what a retrieval layer removes")
    print("=" * 76)
    print()
    print("  A read is redundant when the shared memory has not changed")
    print("  since that same agent's previous read.")
    print()
    print("  {:<22}{:>12}{:>12}{:>14}".format(
        "", "C1", "C2", "C2 removed"))
    print("  " + "-" * 60)
    for label, key in (("reads issued", "read"),):
        line = "  {:<22}".format(label)
        for c in conds:
            line += "{:>12}".format(sum(r["verbs"]["read"]
                                        for r in runs.values()
                                        if r["cond"] == c))
        print(line)
    for label, key in (("of those, useful", "useful"),
                       ("of those, REDUNDANT", "redundant")):
        line = "  {:<22}".format(label)
        for c in conds:
            line += "{:>12}".format(agg(c, key))
        if key == "redundant":
            tot = sum(r["verbs"]["read"] for r in runs.values()
                      if r["cond"] == "c2")
            red = agg("c2", "redundant")
            line += "{:>14}".format(
                f"{100.0 * red / tot:.1f}%" if tot else "-")
        print(line)

    print()
    print("=" * 76)
    print("2. REPEAT CLAIMS  -  a PROXY, not a rejection count")
    print("=" * 76)
    print()
    print("  Same agent, same file, claimed again with no release of its")
    print("  own in between. In every pilot transcript this pattern was an")
    print("  over-broad claim, a rejection, and a narrower re-claim.")
    print()
    print("  THE LOG DOES NOT RECORD OUTCOMES. This is an UPPER BOUND on")
    print("  rejection-and-retry cycles. It is not a rejection count and")
    print("  must never be reported as one.")
    print()
    for c in conds:
        print("  {:<8} claims issued {:>5}     repeat claims {:>5}".format(
            c.upper(),
            sum(r["verbs"]["claim"] for r in runs.values()
                if r["cond"] == c),
            agg(c, "repeat_claims")))

    print()
    print("=" * 76)
    print("3. OVERHEAD, BEFORE AND AFTER")
    print("=" * 76)
    print()
    print("  {:<10}{:>10}{:>10}{:>10}{:>11}{:>11}".format(
        "cond", "calls", "saved", "after", "before %", "after %"))
    print("  " + "-" * 62)
    for c in conds:
        calls = agg(c, "total")
        saved = agg(c, "redundant")
        steps = agg(c, "steps")
        before = 100.0 * calls / steps if steps else 0.0
        after = 100.0 * (calls - saved) / (steps - saved) \
            if steps - saved else 0.0
        print("  {:<10}{:>10}{:>10}{:>10}{:>10.1f}%{:>10.1f}%".format(
            c.upper(), calls, saved, calls - saved, before, after))

    print()
    print("  Protocol calls as a share of recorded action steps. The other")
    print("  overhead definition in the thesis also counts chat messages;")
    print("  the two are different formulas and must not be swapped.")

    print()
    print("=" * 76)
    print("4. PER RUN")
    print("=" * 76)
    print()
    print("  {:<12}{:>7}{:>8}{:>8}{:>11}{:>9}{:>10}".format(
        "run", "cond", "calls", "reads", "redundant", "repeat", "saved %"))
    print("  " + "-" * 66)
    for run in sorted(runs):
        r = runs[run]
        pct = 100.0 * r["redundant"] / r["total"] if r["total"] else 0.0
        mark = "   <<<" if pct >= 25 or r["total"] >= 40 else ""
        print("  {:<12}{:>7}{:>8}{:>8}{:>11}{:>9}{:>9.1f}%{}".format(
            run, r["cond"].upper(), r["total"], r["verbs"]["read"],
            r["redundant"], r["repeat_claims"], pct, mark))

    print()
    print("=" * 76)
    print("5. THE OUTLIER RUN, IN FULL")
    print("=" * 76)
    print()
    worst = max(runs, key=lambda k: runs[k]["total"])
    r = runs[worst]
    print(f"  {worst}  -  {r['total']} calls, {r['steps']} steps")
    print()
    for v in VERBS:
        n = r["verbs"][v]
        if n:
            bar = "#" * min(60, n)
            print("  {:<10}{:>5}  {}".format(v, n, bar))
    print()
    print(f"  redundant reads in this run alone : {r['redundant']}")
    print(f"  repeat claims in this run alone   : {r['repeat_claims']}")

    print()
    print("=" * 76)
    print("LIMITATION. A replay counts what would have been avoided GIVEN")
    print("THE SAME BEHAVIOUR. It cannot predict how an agent would act if")
    print("reads were cheaper. Quote this sentence with every number above.")
    print("=" * 76)


if __name__ == "__main__":
    main()
