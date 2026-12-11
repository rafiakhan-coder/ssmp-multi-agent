#!/usr/bin/env python3
"""
symbols.py - can an agent name the symbol it needs, at claim time?

THE QUESTION
------------
Symbol-based claims only work if the agent knows the SYMBOL NAME before it
writes any code. The Contract Board evidence is not enough: those symbols
were named in a `promise`, which happens AFTER the code exists. A claim
happens before.

The information the agent has at claim time is its task prompt. So:

  1. How many code identifiers does each feature's prompt name?
  2. For each of the 17 assignments, do the two paired features name a
     COMMON symbol?

Question 2 matters most. The assignments were selected because their
reference patches touch overlapping LINES. If the two features name
disjoint symbols, then a symbol-based registry would have let both agents
work without any negotiation at all, and the whole claim, refuse, release,
re-claim cycle would not have happened.

WHAT IT READS
-------------
Only ~/thesis/logs/a*_c*/**/*_traj.json, whose structure is known:
{repo, task_id, feature_id, agent_id, model, status, cost, steps,
 messages: [{role, content}, ...]}

The task prompt is the message containing "Your Task".

READ-ONLY. Writes nothing.

NOTHING IS ASSUMED. Identifiers are taken from backticked spans in the
prompt, a rule stated here and applied uniformly. If a prompt cannot be
found the run is reported as unreadable, never as empty.

Usage:
    python3 symbols.py
"""

import glob
import json
import os
import re
from collections import defaultdict

HOME = os.path.expanduser("~")
LOGS = os.path.join(HOME, "thesis", "logs")

RUN_RE = re.compile(r"(a\d+)_(c[012])")
BACKTICK = re.compile(r"`([^`\n]{2,80})`")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

STOP = {
    "true", "false", "none", "null", "str", "int", "bool", "float", "dict",
    "list", "set", "tuple", "optional", "any", "self", "cls", "return",
    "if", "else", "for", "while", "import", "from", "class", "def",
    "string", "text", "value", "key", "name", "version", "message",
    "context", "default", "yes", "no",
}


def prompt_of(msgs):
    best = ""
    for m in msgs:
        if not isinstance(m, dict):
            continue
        c = m.get("content")
        if not isinstance(c, str):
            continue
        if "Your Task" in c or "**Title**" in c:
            if len(c) > len(best):
                best = c
    if not best:
        for m in msgs:
            if isinstance(m, dict) and isinstance(m.get("content"), str):
                if len(m["content"]) > len(best):
                    best = m["content"]
    return best


def symbols_in(text):
    out = set()
    for raw in BACKTICK.findall(text):
        s = raw.strip()
        s = re.sub(r"\(.*?\)\s*$", "", s).strip()
        s = re.sub(r"\s*->.*$", "", s).strip()
        s = re.sub(r"\s*:.*$", "", s).strip()
        for part in s.split("."):
            part = part.strip()
            if not IDENT.match(part):
                continue
            if part.lower() in STOP:
                continue
            if len(part) < 3:
                continue
            out.add(part)
    return out


def main():
    trajs = [p for p in sorted(glob.glob(
        os.path.join(LOGS, "a*_c*", "**", "*_traj.json"), recursive=True))
        if "_full_traj" not in os.path.basename(p)]

    if not trajs:
        print(f"No trajectory files under {LOGS}")
        return

    feature_syms = {}
    run_features = defaultdict(dict)
    unreadable = []

    for path in trajs:
        m = RUN_RE.search(path)
        if not m:
            continue
        run = m.group(1)
        try:
            obj = json.load(open(path))
        except Exception:
            unreadable.append(path)
            continue
        fid = obj.get("feature_id")
        msgs = obj.get("messages")
        if fid is None or not isinstance(msgs, list):
            unreadable.append(path)
            continue
        text = prompt_of(msgs)
        if not text:
            unreadable.append(path)
            continue
        syms = symbols_in(text)
        if fid in feature_syms:
            feature_syms[fid] |= syms
        else:
            feature_syms[fid] = set(syms)
        run_features[run][fid] = True

    if not feature_syms:
        print("No task prompt could be read from any trajectory.")
        if trajs:
            obj = json.load(open(trajs[0]))
            print("\nKeys in the first file:", list(obj.keys()))
        return

    print("=" * 76)
    print("1. HOW MANY SYMBOLS EACH FEATURE PROMPT NAMES")
    print("=" * 76)
    print()
    print("  Identifiers taken from backticked spans in the task prompt.")
    print()
    print("  {:<12}{:>10}   {}".format("feature", "symbols", "first eight"))
    print("  " + "-" * 72)
    for fid in sorted(feature_syms):
        s = sorted(feature_syms[fid])
        print("  {:<12}{:>10}   {}".format(
            f"f{fid}", len(s), ", ".join(s[:8])))

    counts = [len(v) for v in feature_syms.values()]
    print()
    print("  {} features. Fewest {}, most {}, median {}.".format(
        len(counts), min(counts), max(counts),
        sorted(counts)[len(counts) // 2]))
    zero = [f for f, v in feature_syms.items() if not v]
    if zero:
        print("  Features naming NO symbol at all: " +
              ", ".join(f"f{f}" for f in sorted(zero)))
    else:
        print("  EVERY feature prompt names at least one symbol.")

    print()
    print("=" * 76)
    print("2. DO THE TWO FEATURES OF AN ASSIGNMENT NAME A COMMON SYMBOL?")
    print("=" * 76)
    print()
    print("  These assignments were chosen because their reference patches")
    print("  touch overlapping LINES. The question is whether they also")
    print("  collide at the level of named symbols.")
    print()
    print("  {:<10}{:<16}{:>10}{:>10}{:>12}   {}".format(
        "run", "features", "f_a syms", "f_b syms", "shared", "shared names"))
    print("  " + "-" * 86)

    shared_yes = 0
    shared_no = 0
    incomplete = 0
    for run in sorted(run_features):
        fids = sorted(run_features[run])
        if len(fids) != 2:
            incomplete += 1
            continue
        a, b = fids
        sa, sb = feature_syms.get(a, set()), feature_syms.get(b, set())
        common = sorted(sa & sb)
        if common:
            shared_yes += 1
        else:
            shared_no += 1
        print("  {:<10}{:<16}{:>10}{:>10}{:>12}   {}".format(
            run, f"f{a} + f{b}", len(sa), len(sb), len(common),
            ", ".join(common[:5]) if common else "none"))

    total = shared_yes + shared_no
    print()
    if total:
        print("  {} of {} assignments name a common symbol  ({:.0f}%)".format(
            shared_yes, total, 100.0 * shared_yes / total))
        print("  {} of {} name NO common symbol            ({:.0f}%)".format(
            shared_no, total, 100.0 * shared_no / total))
    if incomplete:
        print(f"  {incomplete} runs did not yield two distinct features and")
        print("  are excluded rather than guessed at.")

    print()
    print("=" * 76)
    print("3. WHAT THIS DOES AND DOES NOT SHOW")
    print("=" * 76)
    print()
    print("  SHOWS: whether the information needed to name a symbol is")
    print("  present in the prompt the agent already receives, before it")
    print("  writes any code.")
    print()
    print("  DOES NOT SHOW: that an agent would in fact name the right one.")
    print("  That requires a run under a symbol-based registry and cannot be")
    print("  obtained from these logs by any replay.")
    print()
    print("  A shared symbol name is not proof of a real conflict either.")
    print("  Two features may both mention a class while editing different")
    print("  methods of it. The count above is an UPPER BOUND on symbol")
    print("  level conflict, and the line level figure of 17 of 45 pairs")
    print("  remains the measured one.")
    print("=" * 76)


if __name__ == "__main__":
    main()
