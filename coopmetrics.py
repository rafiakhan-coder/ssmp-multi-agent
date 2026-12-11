#!/usr/bin/env python3
"""
coopmetrics.py - CooperBench's own measures, computed on the SSMP runs.

WHAT IT MEASURES
----------------
  1. Conversation turns        CooperBench Figure 6(a)
  2. Communication overhead    CooperBench Figure 5(c)
  3. Repetition rate           CooperBench Figure 6(b)

reported per condition (C0 / C1 / C2) across the primary arm.

DEFINITIONS - stated here because they must appear in the thesis
----------------------------------------------------------------
  conversation turn : one message written by an agent into the chat channel.

  communication overhead : comm events as a percentage of all events, where
      an event is either a comm event or an agent action step. Reported twice:
        chat only      = messages / (messages + steps)
        chat + memory  = (messages + ssmp calls) / (messages + ssmp calls + steps)
      C0 has no memory, so both figures coincide there.

  repetition : a message is counted as a repeat when its normalised text is at
      least 90% similar (difflib ratio) to an EARLIER message by the SAME agent
      in the same run. The first occurrence is never a repeat. Reported as the
      percentage of that run's messages that are repeats.

NOTHING IS GUESSED. If a conversation file cannot be parsed, the script prints
its actual structure instead of silently skipping it, so the parser can be
corrected rather than trusted.

Usage:
    python3 coopmetrics.py
"""

import difflib
import glob
import json
import os
import re
import statistics
from collections import defaultdict

HOME = os.path.expanduser("~")
LOGS = os.path.join(HOME, "thesis", "logs")
METRICS = os.path.join(HOME, "thesis", "ssmp_metrics")
# C3 (SSMP_MODE=full), added 2026-10-03. Opt-in with --c3; without it the output
# is exactly as before. Superseded failed attempts (*_attempt1) are not runs.
import sys
WITH_C3 = "--c3" in sys.argv
LOGS_C3 = os.path.join(HOME, "thesis", "logs_c3")
METRICS_C3 = os.path.join(HOME, "thesis", "ssmp_metrics_c3")

RUN_RE = re.compile(r"(a\d+)_(c[0123])" if WITH_C3 else r"(a\d+)_(c[012])")
SIMILARITY = 0.90

TEXT_KEYS = ("content", "text", "message", "body", "msg")
AGENT_KEYS = ("agent", "agent_id", "sender", "from", "role", "author")


def norm(text):
    return " ".join(str(text or "").lower().split())


def pick(d, keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None


def messages_from(obj, depth=0):
    """Return a list of (agent, text) from whatever shape the file has."""
    if depth > 4:
        return []
    if isinstance(obj, list):
        out = []
        for item in obj:
            if isinstance(item, dict):
                t = pick(item, TEXT_KEYS)
                a = pick(item, AGENT_KEYS)
                if t is not None:
                    out.append((str(a or "?"), str(t)))
                else:
                    out.extend(messages_from(item, depth + 1))
        return out
    if isinstance(obj, dict):
        for key in ("messages", "conversation", "log", "events", "history",
                    "turns", "chat"):
            if key in obj:
                got = messages_from(obj[key], depth + 1)
                if got:
                    return got
        out = []
        for v in obj.values():
            if isinstance(v, (list, dict)):
                out.extend(messages_from(v, depth + 1))
        return out
    return []


def describe(obj, depth=0, limit=3):
    """Print the shape of an object we could not parse."""
    pad = "    " * depth
    if isinstance(obj, dict):
        print(f"{pad}dict with keys: {list(obj.keys())[:12]}")
        for k, v in list(obj.items())[:limit]:
            print(f"{pad}  '{k}' ->")
            describe(v, depth + 2, limit)
    elif isinstance(obj, list):
        print(f"{pad}list of {len(obj)}")
        if obj:
            describe(obj[0], depth + 1, limit)
    else:
        s = str(obj)
        print(f"{pad}{type(obj).__name__}: {s[:80]}")


def steps_for(run_dir):
    total = 0
    for p in glob.glob(os.path.join(run_dir, "**", "*_traj.json"),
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


def ssmp_calls_for(run):
    root = METRICS_C3 if run.endswith("_c3") else METRICS
    for p in sorted(glob.glob(os.path.join(root, f"{run}_*.json"))):
        if "_attempt" in os.path.basename(p):
            continue
        try:
            d = json.load(open(p))
        except Exception:
            continue
        n = d.get("ssmp_calls")
        if isinstance(n, int):
            return n
    return 0


def repeats(msgs):
    seen = defaultdict(list)
    n = 0
    for agent, text in msgs:
        t = norm(text)
        if len(t) < 20:
            continue
        if any(difflib.SequenceMatcher(None, t, old).ratio() >= SIMILARITY
               for old in seen[agent]):
            n += 1
        else:
            seen[agent].append(t)
    return n


def main():
    convs = sorted(glob.glob(os.path.join(LOGS, "a*_c*", "**",
                                          "conversation.json"), recursive=True))
    if WITH_C3:
        convs += sorted(p for p in glob.glob(os.path.join(LOGS_C3, "a*_c3", "**",
                                                          "conversation.json"), recursive=True)
                        if "_attempt" not in p)
    if not convs:
        print(f"No conversation.json found under {LOGS}")
        print("Listing what is there instead, two levels down:\n")
        for p in sorted(glob.glob(os.path.join(LOGS, "a01_c0", "**", "*"),
                                  recursive=True))[:40]:
            print("   ", p.replace(HOME, "~"))
        return

    rows = defaultdict(list)
    unparsed = []

    for path in convs:
        m = RUN_RE.search(path)
        if not m:
            continue
        run, cond = m.group(0), m.group(2)
        try:
            obj = json.load(open(path))
        except Exception as exc:
            unparsed.append((path, f"not valid JSON: {exc}"))
            continue

        msgs = messages_from(obj)
        if not msgs:
            unparsed.append((path, "no messages recognised"))
            continue

        run_dir = os.path.join(LOGS_C3 if cond == "c3" else LOGS, run)
        steps = steps_for(run_dir)
        calls = ssmp_calls_for(run) if cond != "c0" else 0
        rep = repeats(msgs)

        rows[cond].append({
            "run": run,
            "turns": len(msgs),
            "steps": steps,
            "calls": calls,
            "repeats": rep,
        })

    if unparsed:
        print("=" * 72)
        print("COULD NOT PARSE THESE FILES - structure printed so it can be fixed")
        print("=" * 72)
        for path, why in unparsed[:3]:
            print(f"\n{path.replace(HOME, '~')}\n  reason: {why}")
            try:
                describe(json.load(open(path)))
            except Exception:
                pass
        if len(unparsed) > 3:
            print(f"\n... and {len(unparsed) - 3} more with the same problem.")
        print()

    if not rows:
        print("No run could be measured. Send the structure printed above.")
        return

    print("=" * 72)
    print("COOPERBENCH MEASURES ON THE SSMP PRIMARY ARM")
    print("=" * 72)

    hdr = "  {:<24}".format("measure")
    conds = [c for c in ("c0", "c1", "c2", "c3") if c in rows]
    for c in conds:
        hdr += "{:>14}".format(c.upper())
    print("\n" + hdr)
    print("  " + "-" * (24 + 14 * len(conds)))

    def line(label, fn, fmt="{:.1f}"):
        s = "  {:<24}".format(label)
        for c in conds:
            try:
                s += "{:>14}".format(fmt.format(fn(rows[c])))
            except Exception:
                s += "{:>14}".format("-")
        print(s)

    line("runs measured", lambda r: len(r), "{:.0f}")
    line("conversation turns, mean", lambda r: statistics.mean(
        x["turns"] for x in r))
    line("conversation turns, total", lambda r: sum(
        x["turns"] for x in r), "{:.0f}")
    line("agent steps, total", lambda r: sum(x["steps"] for x in r), "{:.0f}")
    line("ssmp calls, total", lambda r: sum(x["calls"] for x in r), "{:.0f}")

    print()
    line("comm overhead %, chat only", lambda r: 100.0 * sum(
        x["turns"] for x in r) / max(1, sum(x["turns"] + x["steps"] for x in r)))
    line("comm overhead %, +memory", lambda r: 100.0 * sum(
        x["turns"] + x["calls"] for x in r) / max(1, sum(
            x["turns"] + x["calls"] + x["steps"] for x in r)))

    print()
    line("repeated messages, total", lambda r: sum(
        x["repeats"] for x in r), "{:.0f}")
    line("repetition %", lambda r: 100.0 * sum(x["repeats"] for x in r)
         / max(1, sum(x["turns"] for x in r)))

    print("\n" + "=" * 72)
    print("PER RUN")
    print("=" * 72)
    print("  {:<10}{:>8}{:>8}{:>8}{:>10}{:>10}".format(
        "run", "turns", "steps", "ssmp", "repeats", "repeat%"))
    for c in conds:
        for x in sorted(rows[c], key=lambda y: y["run"]):
            pct = 100.0 * x["repeats"] / max(1, x["turns"])
            print("  {:<10}{:>8}{:>8}{:>8}{:>10}{:>9.1f}%".format(
                x["run"], x["turns"], x["steps"], x["calls"],
                x["repeats"], pct))

    print("\n" + "=" * 72)
    print("Definitions are in the header of this script and must be quoted")
    print("in the thesis alongside these numbers. A repeat is >= 90% similar")
    print("to an EARLIER message by the SAME agent; first occurrences never")
    print("count. Messages under 20 characters are ignored.")
    print("=" * 72)


if __name__ == "__main__":
    main()
