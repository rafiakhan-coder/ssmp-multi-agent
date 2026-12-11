#!/usr/bin/env python3
"""
overhead.py - where the communication overhead actually goes.

WHAT IT ANSWERS
---------------
  1. How many protocol calls of each kind, per condition and per run.
  2. How many CLAIMS were REJECTED.  <- this number does not exist yet
     anywhere in the thesis, and it decides whether "tell the agent which
     range is free" is the biggest available saving or a small one.
  3. How much of each agent's action budget went to the protocol rather
     than to work.

READ-ONLY. This script opens files under ~/thesis/ssmp_metrics and
~/thesis/logs and writes nothing anywhere. It cannot damage the recorded
results.

NOTHING IS GUESSED. The metrics files may or may not record the RESULT of
each protocol call. If they do not, the script says so in plain words and
prints the real structure of one call, so the parser can be corrected
rather than trusted. It never reports a rejection count it could not
measure.

Usage:
    python3 overhead.py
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

COMPONENT = {
    "decide": "Decision Log",
    "claim": "File Registry",
    "release": "File Registry",
    "promise": "Contract Board",
    "status": "State Tracker",
    "read": "(whole memory)",
}

VERBS = ["read", "claim", "release", "promise", "status", "decide"]

CALL_LIST_KEYS = ("calls", "ssmp_call_log", "call_log", "ssmp_calls",
                  "log", "events", "history", "protocol_calls", "commands")

AGENT_KEYS = ("agent", "agent_id", "author", "who", "sender", "actor", "name")
CMD_KEYS = ("cmd", "command", "call", "line", "text", "raw", "args",
            "argv", "input", "invocation")
RESULT_KEYS = ("result", "response", "output", "reply", "message", "status",
               "outcome", "error", "reason", "detail")
BOOL_KEYS = ("ok", "accepted", "success", "allowed", "granted", "refused",
             "rejected", "blocked", "denied")

REJECT_PAT = re.compile(
    r"reject|refus|denied|not allowed|overlap|already (owned|claimed|held)"
    r"|conflict|blocked|cannot|forbidden|in use|taken by",
    re.IGNORECASE)


def as_text(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return " ".join(as_text(x) for x in v)
    if isinstance(v, dict):
        return " ".join(f"{k}={as_text(x)}" for k, x in v.items())
    return str(v)


def pick(d, keys):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k]
    return None


def find_call_list(obj, depth=0):
    """Return the first list of dicts that looks like a protocol call log."""
    if depth > 5:
        return None
    if isinstance(obj, list):
        dicts = [x for x in obj if isinstance(x, dict)]
        if len(dicts) >= 1 and len(dicts) == len(obj):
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


def verb_of(text):
    t = as_text(text).strip()
    t = re.sub(r"^\s*ssmp\s+", "", t)
    if not t:
        return None
    first = re.split(r"[\s;]+", t)[0].strip().lower()
    return first if first in COMPONENT else None


def parse_call(item):
    """Return (agent, verb, command_text, result_text, rejected_or_None)."""
    if not isinstance(item, dict):
        v = verb_of(item)
        return ("?", v, as_text(item), "", None)

    agent = as_text(pick(item, AGENT_KEYS)) or "?"
    cmd = pick(item, CMD_KEYS)
    if cmd is None:
        cmd = as_text(item)
    cmd_text = as_text(cmd)
    verb = verb_of(cmd_text)
    if verb is None:
        for k, v in item.items():
            got = verb_of(v)
            if got:
                verb = got
                break

    res_parts = []
    for k in RESULT_KEYS:
        if k in item and item[k] not in (None, ""):
            res_parts.append(f"{k}={as_text(item[k])}")
    res_text = " | ".join(res_parts)

    rejected = None
    for k in BOOL_KEYS:
        if k in item and isinstance(item[k], bool):
            neg = k in ("refused", "rejected", "blocked", "denied")
            rejected = item[k] if neg else (not item[k])
            break
    if rejected is None and res_text:
        rejected = bool(REJECT_PAT.search(res_text))

    return (agent, verb, cmd_text, res_text, rejected)


def steps_by_agent(run):
    """Map agent -> action steps, from the trajectory files of that run."""
    out = {}
    pat = os.path.join(LOGS, run, "**", "*_traj.json")
    for p in glob.glob(pat, recursive=True):
        base = os.path.basename(p)
        if "_full_traj" in base:
            continue
        try:
            d = json.load(open(p))
        except Exception:
            continue
        s = d.get("steps")
        if not isinstance(s, int):
            continue
        m = re.search(r"(agent\d+)", base) or re.search(r"(agent\d+)", p)
        out[m.group(1) if m else base] = s
    return out


def main():
    files = sorted(glob.glob(os.path.join(METRICS, "a*_c*_*.json")))
    if not files:
        print(f"No metrics files found under {METRICS}")
        print("Listing what is there instead:\n")
        for p in sorted(glob.glob(os.path.join(METRICS, "*")))[:30]:
            print("   ", p.replace(HOME, "~"))
        return

    per_run = {}
    unparsed = []
    sample_call = None
    result_field_seen = False

    for path in files:
        m = RUN_RE.search(os.path.basename(path))
        if not m:
            continue
        run, cond = m.group(0), m.group(2)
        try:
            obj = json.load(open(path))
        except Exception as exc:
            unparsed.append((path, f"not valid JSON: {exc}"))
            continue

        calls = find_call_list(obj)
        if not calls:
            unparsed.append((path, "no protocol call list recognised"))
            continue

        rec = per_run.setdefault(run, {
            "cond": cond, "verbs": Counter(), "rejected": Counter(),
            "unknown_result": Counter(), "by_agent": Counter(),
            "reject_examples": [], "total": 0})

        for item in calls:
            agent, verb, cmd, res, rejected = parse_call(item)
            if sample_call is None:
                sample_call = item
            if res:
                result_field_seen = True
            if verb is None:
                continue
            rec["verbs"][verb] += 1
            rec["by_agent"][agent] += 1
            rec["total"] += 1
            if rejected is True:
                rec["rejected"][verb] += 1
                if len(rec["reject_examples"]) < 3:
                    rec["reject_examples"].append(
                        (agent, cmd.strip()[:90], res.strip()[:110]))
            elif rejected is None:
                rec["unknown_result"][verb] += 1

    if unparsed:
        print("=" * 74)
        print("COULD NOT PARSE THESE FILES")
        print("=" * 74)
        for path, why in unparsed[:3]:
            print(f"  {path.replace(HOME, '~')}\n    reason: {why}")
        if len(unparsed) > 3:
            print(f"  ... and {len(unparsed) - 3} more.")
        print()

    if not per_run:
        print("No run could be measured.")
        return

    conds = sorted({r["cond"] for r in per_run.values()})

    print("=" * 74)
    print("1. WHERE THE PROTOCOL CALLS GO")
    print("=" * 74)
    print()
    hdr = "  {:<22}".format("sub-command")
    for c in conds:
        hdr += "{:>12}".format(c.upper())
    hdr += "{:>10}".format("C2 share")
    print(hdr)
    print("  " + "-" * (22 + 12 * len(conds) + 10))

    totals = {c: sum(r["verbs"].total() for r in per_run.values()
                     if r["cond"] == c) for c in conds}

    for verb in VERBS:
        line = "  {:<22}".format(f"{verb}  ({COMPONENT[verb]})"[:22])
        for c in conds:
            n = sum(r["verbs"][verb] for r in per_run.values()
                    if r["cond"] == c)
            line += "{:>12}".format(n)
        n2 = sum(r["verbs"][verb] for r in per_run.values()
                 if r["cond"] == "c2")
        t2 = totals.get("c2", 0)
        line += "{:>10}".format(f"{100.0 * n2 / t2:.1f}%" if t2 else "-")
        print(line)

    line = "  {:<22}".format("TOTAL")
    for c in conds:
        line += "{:>12}".format(totals[c])
    print("  " + "-" * (22 + 12 * len(conds) + 10))
    print(line)

    print()
    print("=" * 74)
    print("2. REJECTED CALLS  -  the number this script was written for")
    print("=" * 74)
    print()

    if not result_field_seen:
        print("  THE METRICS FILES DO NOT RECORD THE RESULT OF A CALL.")
        print()
        print("  Every call is logged, but whether it was accepted or")
        print("  rejected is not in these files. The rejection count")
        print("  therefore CANNOT be measured from ssmp_metrics alone, and")
        print("  this script will not guess it.")
        print()
        print("  Here is the full structure of one recorded call, so the")
        print("  parser can be pointed at the right field, or so it can be")
        print("  confirmed that the field genuinely does not exist:")
        print()
        print("  " + json.dumps(sample_call, indent=2)[:1200].replace(
            "\n", "\n  "))
        print()
        print("  If the field is absent here, the rejections are in the")
        print("  agent trajectories under ~/thesis/logs, because a rejection")
        print("  is returned to the agent as command output. That is a")
        print("  second pass and a second script.")
    else:
        hdr = "  {:<22}".format("sub-command")
        for c in conds:
            hdr += "{:>16}".format(c.upper() + "  rejected")
        print(hdr)
        print("  " + "-" * (22 + 16 * len(conds)))
        for verb in VERBS:
            line = "  {:<22}".format(verb)
            for c in conds:
                nrej = sum(r["rejected"][verb] for r in per_run.values()
                           if r["cond"] == c)
                ntot = sum(r["verbs"][verb] for r in per_run.values()
                           if r["cond"] == c)
                pct = f" ({100.0 * nrej / ntot:.0f}%)" if ntot else ""
                line += "{:>16}".format(f"{nrej}{pct}")
            print(line)

        nunk = sum(r["unknown_result"].total() for r in per_run.values())
        if nunk:
            print()
            print(f"  {nunk} calls carried no readable result and are counted")
            print("  in NEITHER column. They are not assumed to be accepted.")

        print()
        print("  Examples of rejections, verbatim:")
        shown = 0
        for run in sorted(per_run):
            for agent, cmd, res in per_run[run]["reject_examples"]:
                if shown >= 8:
                    break
                print(f"    {run:<10} {agent:<8} {cmd}")
                print(f"    {'':<10} {'':<8} -> {res}")
                shown += 1

    print()
    print("=" * 74)
    print("3. HOW MUCH OF THE ACTION BUDGET WENT TO THE PROTOCOL")
    print("=" * 74)
    print()
    print("  Every protocol call is one shell command, so it costs one step.")
    print()
    print("  {:<12}{:>8}{:>10}{:>10}{:>12}".format(
        "run", "cond", "calls", "steps", "protocol %"))
    print("  " + "-" * 52)

    agg = defaultdict(lambda: [0, 0])
    for run in sorted(per_run):
        rec = per_run[run]
        steps = sum(steps_by_agent(run).values())
        calls = rec["total"]
        pct = 100.0 * calls / steps if steps else 0.0
        print("  {:<12}{:>8}{:>10}{:>10}{:>11.1f}%".format(
            run, rec["cond"].upper(), calls, steps, pct))
        agg[rec["cond"]][0] += calls
        agg[rec["cond"]][1] += steps

    print("  " + "-" * 52)
    for c in conds:
        calls, steps = agg[c]
        pct = 100.0 * calls / steps if steps else 0.0
        print("  {:<12}{:>8}{:>10}{:>10}{:>11.1f}%".format(
            "ALL " + c.upper(), "", calls, steps, pct))

    print()
    print("=" * 74)
    print("Read this with the definitions already recorded in the thesis.")
    print("A rejection count of zero printed above means zero WAS MEASURED,")
    print("not that none occurred. Section 2 states which of the two it is.")
    print("=" * 74)


if __name__ == "__main__":
    main()
