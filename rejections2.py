#!/usr/bin/env python3
"""
rejections2.py - the rejection count, with a built-in correctness check.

STRUCTURE, NOW KNOWN
--------------------
Each *_traj.json is:
    {repo, task_id, feature_id, agent_id, model, status, cost, steps,
     messages: [{role, content}, ...]}

The agent's shell command is in an ASSISTANT message. Its output is the
NEXT message. The system prompt, which lists every ssmp sub-command and
which broke the previous parser, is NOT an assistant message and is
therefore excluded by construction.

SELF-CHECK
----------
The per-run protocol call totals are already known from ssmp_metrics:
C1 = 146 and C2 = 293. This script counts the same commands from a
completely different source and prints whether the two agree. If they do
not, it says so and prints the assistant messages, rather than reporting
a number that has not been validated.

READ-ONLY. Writes nothing.

Usage:
    python3 rejections2.py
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

EXPECTED = {"c1": 146, "c2": 293}

SSMP_LINE = re.compile(r"^[^\S\n]*ssmp[^\S\n]+([a-z]+)([^\n]*)$",
                       re.IGNORECASE | re.MULTILINE)

ASSISTANT_ROLES = {"assistant", "ai", "model", "agent"}

REJECT_PAT = re.compile(
    r"REJECT|REFUS|DENIED|BLOCKED|NOT ALLOWED|OVERLAP|ALREADY (OWNED|CLAIMED"
    r"|HELD)|OWNED BY|HELD BY|CLAIMED BY|CONFLICT|FORBIDDEN|\bR1\b|\bR3\b"
    r"|MUST (READ|CONSULT)|BEFORE (EDIT|WRIT)|CANNOT|NOT YOURS|IS TAKEN",
    re.IGNORECASE)

ACCEPT_PAT = re.compile(
    r"ACCEPTED|REGISTERED|RECORDED|SUCCESS|GRANTED|RELEASED|ADDED|POSTED"
    r"|NOTED|\bOK\b|DECISION LOG|FILE REGISTRY|CONTRACT BOARD|STATE TRACKER"
    r"|SHARED MEMORY|NOW OWNS|CLAIMED\b",
    re.IGNORECASE)


def text_of(v):
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        out = []
        for x in v:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                for k in ("text", "content", "value"):
                    if isinstance(x.get(k), str):
                        out.append(x[k])
                        break
        return "\n".join(out)
    if isinstance(v, dict):
        for k in ("text", "content", "value"):
            if isinstance(v.get(k), str):
                return v[k]
    return ""


def classify(out):
    if not out.strip():
        return "no output"
    head = out[:800]
    r = bool(REJECT_PAT.search(head))
    a = bool(ACCEPT_PAT.search(head))
    if r and not a:
        return "rejected"
    if a and not r:
        return "accepted"
    if r and a:
        return "rejected"
    return "unclear"


def main():
    trajs = [p for p in sorted(glob.glob(
        os.path.join(LOGS, "a*_c*", "**", "*_traj.json"), recursive=True))
        if "_full_traj" not in os.path.basename(p)]

    if not trajs:
        print(f"No trajectory files under {LOGS}")
        return

    counts = defaultdict(Counter)
    found = defaultdict(int)
    examples = defaultdict(list)
    roles_seen = Counter()
    sample_pairs = []

    for path in trajs:
        m = RUN_RE.search(path)
        if not m:
            continue
        run, cond = m.group(0), m.group(2)
        try:
            obj = json.load(open(path))
        except Exception:
            continue
        msgs = obj.get("messages")
        if not isinstance(msgs, list):
            continue

        for i, msg in enumerate(msgs):
            if not isinstance(msg, dict):
                continue
            role = str(msg.get("role", "")).lower()
            roles_seen[role] += 1
            if role not in ASSISTANT_ROLES:
                continue
            content = text_of(msg.get("content"))
            if "ssmp" not in content.lower():
                continue

            out = ""
            if i + 1 < len(msgs) and isinstance(msgs[i + 1], dict):
                out = text_of(msgs[i + 1].get("content"))

            for mm in SSMP_LINE.finditer(content):
                verb = mm.group(1).lower()
                if verb not in VERBS:
                    continue
                found[cond] += 1
                verdict = classify(out)
                counts[cond][(verb, verdict)] += 1
                if len(sample_pairs) < 2:
                    sample_pairs.append(
                        (run, ("ssmp " + verb + mm.group(2)).strip()[:90],
                         " ".join(out.split())[:260]))
                if verdict == "rejected" and len(examples[verb]) < 5:
                    examples[verb].append(
                        (run, ("ssmp " + verb + mm.group(2)).strip()[:80],
                         " ".join(out.split())[:170]))

    print("=" * 76)
    print("0. SELF-CHECK  -  does this source agree with ssmp_metrics?")
    print("=" * 76)
    print()
    print("  {:<8}{:>16}{:>16}{:>14}".format(
        "cond", "from metrics", "from trajectories", "agree?"))
    print("  " + "-" * 54)
    ok = True
    for cond in ("c1", "c2"):
        exp = EXPECTED[cond]
        got = found.get(cond, 0)
        agree = "YES" if got == exp else "NO"
        if got != exp:
            ok = False
        print("  {:<8}{:>16}{:>16}{:>14}".format(
            cond.upper(), exp, got, agree))
    print()

    if not ok:
        print("  THE TWO SOURCES DISAGREE. The parser is still wrong, and no")
        print("  rejection number below should be trusted or quoted.")
        print()
        print("  message roles seen across all files:")
        for r, n in roles_seen.most_common(8):
            print(f"    {r!r:<16}{n}")
        print()
        if sample_pairs:
            print("  A command and its output as this parser paired them:")
            for run, cmd, out in sample_pairs:
                print(f"\n    {run}")
                print(f"    command : {cmd}")
                print(f"    output  : {out}")
        print()
        print("  Send this output and the parser will be corrected again.")
        return

    print("  Both sources agree exactly. The parser is reading the right")
    print("  commands, and the numbers below rest on a validated count.")
    print()

    print("=" * 76)
    print("1. OUTCOME OF EVERY ssmp CALL")
    print("=" * 76)
    for cond in ("c1", "c2"):
        print(f"\n  {cond.upper()}")
        print("  {:<12}{:>10}{:>10}{:>10}{:>10}{:>12}".format(
            "sub-command", "accepted", "REJECTED", "unclear", "no out",
            "reject %"))
        print("  " + "-" * 64)
        for verb in VERBS:
            a = counts[cond][(verb, "accepted")]
            r = counts[cond][(verb, "rejected")]
            u = counts[cond][(verb, "unclear")]
            n = counts[cond][(verb, "no output")]
            if a + r + u + n == 0:
                continue
            known = a + r
            pct = f"{100.0 * r / known:.1f}%" if known else "-"
            print("  {:<12}{:>10}{:>10}{:>10}{:>10}{:>12}".format(
                verb, a, r, u, n, pct))

    print()
    print("=" * 76)
    print("2. REJECTED CLAIMS  -  the number this was written for")
    print("=" * 76)
    print()
    for cond in ("c1", "c2"):
        a = counts[cond][("claim", "accepted")]
        r = counts[cond][("claim", "rejected")]
        u = counts[cond][("claim", "unclear")]
        known = a + r
        pct = f"{100.0 * r / known:.1f}%" if known else "not measurable"
        print(f"  {cond.upper()}   accepted {a:>4}   REJECTED {r:>4}   "
              f"unclear {u:>4}   ->  {pct} of decided claims")
    print()
    print("  'unclear' means an output existed but matched neither pattern.")
    print("  Those sit in NEITHER column and are not assumed accepted.")
    print()
    rc2 = counts["c2"][("claim", "rejected")]
    if rc2:
        print(f"  If the gate named the free range on rejection, up to {rc2}")
        print(f"  claim calls and their retries would not have been needed.")
        print("  That is an upper bound on the saving, not a prediction.")

    print()
    print("=" * 76)
    print("3. REJECTIONS, VERBATIM")
    print("=" * 76)
    for verb in VERBS:
        if not examples[verb]:
            continue
        print(f"\n  {verb}")
        for run, cmd, out in examples[verb]:
            print(f"    {run:<10} {cmd}")
            print(f"    {'':<10} -> {out}")

    print()
    print("=" * 76)
    print("Classification comes from matching each command's own output.")
    print("The patterns are in this script's source and must be quoted in")
    print("the thesis alongside any number taken from here.")
    print("=" * 76)


if __name__ == "__main__":
    main()
