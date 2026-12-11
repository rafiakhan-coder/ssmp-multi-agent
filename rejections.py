#!/usr/bin/env python3
"""
rejections.py - the one number that is still missing.

WHY THIS EXISTS
---------------
Two earlier scripts hit the same wall: ~/thesis/ssmp_metrics records only
{agent, cmd, ts}. It does not record whether a protocol call was accepted
or rejected.

A rejection is returned to the agent as the OUTPUT of its shell command,
so it must be in the agent trajectories under ~/thesis/logs.

WHAT IT MEASURES
----------------
  1. For every ssmp command found in a trajectory, whether its output
     reads as an acceptance or a rejection.
  2. The rejection rate per sub-command, per condition.
  3. Rejected claims specifically, which is the number that decides
     whether "tell the agent which range is free" is worth building.

READ-ONLY. It opens files and writes nothing.

IT WILL NOT GUESS. If it cannot find ssmp commands with their outputs in
the trajectories, it prints the real structure of one trajectory and
stops. A missing number is reported as missing, never as zero.

Usage:
    python3 rejections.py
"""

import glob
import json
import os
import re
from collections import Counter, defaultdict

HOME = os.path.expanduser("~")
LOGS = os.path.join(HOME, "thesis", "logs")

RUN_RE = re.compile(r"(a\d+)_(c[012])")
VERBS = ["read", "claim", "release", "promise", "status", "decide"]

SSMP_CMD = re.compile(r"(?:^|[\s;&|])ssmp\s+([a-z]+)([^\n;]*)", re.IGNORECASE)

REJECT_PAT = re.compile(
    r"REJECT|REFUS|DENIED|BLOCKED|NOT ALLOWED|OVERLAP|ALREADY (OWNED|CLAIMED"
    r"|HELD)|OWNED BY|HELD BY|CLAIMED BY|CONFLICT|FORBIDDEN|\bR1\b|\bR3\b"
    r"|MUST (READ|CONSULT)|CONSULT .* BEFORE|CANNOT (CLAIM|WRITE|EDIT)",
    re.IGNORECASE)

ACCEPT_PAT = re.compile(
    r"ACCEPTED|REGISTERED|RECORDED|CLAIMED\s|OK\b|SUCCESS|GRANTED|RELEASED"
    r"|ADDED|POSTED|NOTED",
    re.IGNORECASE)

CMD_KEYS = ("action", "command", "cmd", "content", "input", "text", "code",
            "tool_input", "bash", "call")
OUT_KEYS = ("observation", "output", "result", "stdout", "response",
            "content", "text", "return", "message")


def as_text(v, depth=0):
    if v is None or depth > 3:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float, bool)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "\n".join(as_text(x, depth + 1) for x in v)
    if isinstance(v, dict):
        return "\n".join(f"{k}: {as_text(x, depth + 1)}" for k, x in v.items())
    return str(v)


def pick_text(d, keys):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return as_text(d[k])
    return ""


def step_records(obj, depth=0):
    """Find the list of agent steps inside a trajectory file."""
    if depth > 5:
        return None
    if isinstance(obj, list):
        dicts = [x for x in obj if isinstance(x, dict)]
        if dicts and len(dicts) >= 2:
            joined = " ".join(as_text(x) for x in dicts[:8]).lower()
            if "ssmp" in joined or "bash" in joined or "command" in joined:
                return obj
        for x in obj:
            got = step_records(x, depth + 1)
            if got:
                return got
        return None
    if isinstance(obj, dict):
        for k in ("trajectory", "steps", "history", "messages", "actions",
                  "turns", "log", "events", "traj"):
            if k in obj:
                got = step_records(obj[k], depth + 1)
                if got:
                    return got
        for v in obj.values():
            got = step_records(v, depth + 1)
            if got:
                return got
    return None


def classify(out):
    if not out.strip():
        return "no output"
    if REJECT_PAT.search(out):
        return "rejected"
    if ACCEPT_PAT.search(out):
        return "accepted"
    return "unclear"


def main():
    trajs = sorted(glob.glob(os.path.join(LOGS, "a*_c*", "**", "*_traj.json"),
                             recursive=True))
    trajs = [p for p in trajs if "_full_traj" not in os.path.basename(p)]

    if not trajs:
        print(f"No *_traj.json found under {LOGS}")
        print("\nListing what is there, two levels down:\n")
        for p in sorted(glob.glob(os.path.join(LOGS, "a12_c2", "**", "*"),
                                  recursive=True))[:40]:
            print("   ", p.replace(HOME, "~"))
        return

    print(f"Found {len(trajs)} trajectory files.\n")

    tally = defaultdict(Counter)
    examples = defaultdict(list)
    files_with_ssmp = 0
    sample_step = None
    first_file = None

    for path in trajs:
        m = RUN_RE.search(path)
        if not m:
            continue
        cond = m.group(2)
        run = m.group(0)
        try:
            obj = json.load(open(path))
        except Exception:
            continue
        if first_file is None:
            first_file = (path, obj)

        steps = step_records(obj)
        if not steps:
            continue

        found_here = False
        for st in steps:
            if not isinstance(st, dict):
                continue
            cmd = pick_text(st, CMD_KEYS)
            if "ssmp" not in cmd.lower():
                continue
            if sample_step is None:
                sample_step = st
            out = pick_text(st, OUT_KEYS)
            if out == cmd:
                out = ""
            for mm in SSMP_CMD.finditer(cmd):
                verb = mm.group(1).lower()
                if verb not in VERBS:
                    continue
                found_here = True
                verdict = classify(out)
                tally[cond][(verb, verdict)] += 1
                if verdict == "rejected" and len(examples[verb]) < 4:
                    examples[verb].append(
                        (run, ("ssmp " + verb + mm.group(2)).strip()[:80],
                         " ".join(out.split())[:150]))
        if found_here:
            files_with_ssmp += 1

    if not tally:
        print("=" * 74)
        print("NO ssmp COMMAND WITH ITS OUTPUT WAS FOUND IN THE TRAJECTORIES")
        print("=" * 74)
        print()
        print("  The rejection count therefore CANNOT be measured from these")
        print("  files either, and this script will not guess it.")
        print()
        if first_file:
            path, obj = first_file
            print(f"  Structure of {os.path.basename(path)}:")
            print()
            if isinstance(obj, dict):
                print("  top-level keys:", list(obj.keys())[:15])
                for k, v in list(obj.items())[:4]:
                    print(f"\n  '{k}' ->")
                    s = json.dumps(v, indent=2, default=str)[:700]
                    print("    " + s.replace("\n", "\n    "))
            else:
                print("    " + json.dumps(obj, indent=2,
                                          default=str)[:900].replace(
                          "\n", "\n    "))
        print()
        print("  Send this output and the parser will be corrected.")
        return

    print(f"ssmp commands with output found in {files_with_ssmp} files.\n")
    conds = sorted(tally)

    print("=" * 74)
    print("1. OUTCOME OF EVERY ssmp CALL")
    print("=" * 74)
    for cond in conds:
        print(f"\n  {cond.upper()}")
        print("  {:<12}{:>10}{:>10}{:>10}{:>10}{:>12}".format(
            "sub-command", "accepted", "REJECTED", "unclear", "no out",
            "reject %"))
        print("  " + "-" * 64)
        for verb in VERBS:
            a = tally[cond][(verb, "accepted")]
            r = tally[cond][(verb, "rejected")]
            u = tally[cond][(verb, "unclear")]
            n = tally[cond][(verb, "no output")]
            known = a + r
            if a + r + u + n == 0:
                continue
            pct = f"{100.0 * r / known:.1f}%" if known else "-"
            print("  {:<12}{:>10}{:>10}{:>10}{:>10}{:>12}".format(
                verb, a, r, u, n, pct))

    print()
    print("=" * 74)
    print("2. REJECTED CLAIMS  -  the number this was written for")
    print("=" * 74)
    print()
    for cond in conds:
        a = tally[cond][("claim", "accepted")]
        r = tally[cond][("claim", "rejected")]
        u = tally[cond][("claim", "unclear")]
        known = a + r
        pct = f"{100.0 * r / known:.1f}%" if known else "not measurable"
        print(f"  {cond.upper()}   claims accepted {a:>4}   "
              f"REJECTED {r:>4}   unclear {u:>4}   ->  {pct}")
    print()
    print("  'unclear' means the output existed but matched neither an")
    print("  acceptance nor a rejection pattern. Those are counted in")
    print("  NEITHER column and are not assumed to be accepted.")

    print()
    print("=" * 74)
    print("3. REJECTIONS, VERBATIM")
    print("=" * 74)
    for verb in VERBS:
        if not examples[verb]:
            continue
        print(f"\n  {verb}")
        for run, cmd, out in examples[verb]:
            print(f"    {run:<10} {cmd}")
            print(f"    {'':<10} -> {out}")

    print()
    print("=" * 74)
    print("Every classification above comes from matching the command's own")
    print("output text. The patterns are in the source of this script and")
    print("must be quoted in the thesis alongside any number taken from it.")
    print("=" * 74)


if __name__ == "__main__":
    main()
