#!/usr/bin/env python3
"""
symbols2.py - symbol-level conflict, with harness boilerplate removed.

WHY A SECOND VERSION
--------------------
symbols.py reported that 17 of 17 assignments share a symbol. That result
is an artefact. The shared names were dominated by tokens that appear in
EVERY feature prompt, such as `git`, `send_message` and `parse_config`.
`send_message` is the agents' chat command and `git` is prompt boilerplate.
Neither is a claimable unit of code. The class name
`InternationalizationExtension` has the same problem: every i18n feature
mentions it, and no agent claims a whole class.

THE FIX, AND WHY IT IS NOT HAND-PICKING
---------------------------------------
No blocklist is written by hand. A name is discounted by its DOCUMENT
FREQUENCY: how many of the feature prompts mention it. A name appearing in
nearly every prompt carries no information about which feature it belongs
to. This is the standard information-retrieval treatment and it is applied
uniformly.

Because any single threshold could be accused of being chosen to suit the
answer, the result is reported at SEVERAL thresholds, and the document
frequency of every name is printed so the reader can judge.

Class names are additionally reported separately from function and method
names, because the claimable unit is a function or a method.

READ-ONLY. Reads only ~/thesis/logs/a*_c*/**/*_traj.json, and, if it can
find one, a copy of src/jinja2/ext.py, to check which names are real
Python symbols.

Usage:
    python3 symbols2.py
"""

import ast
import glob
import json
import os
import re
from collections import Counter, defaultdict

HOME = os.path.expanduser("~")
LOGS = os.path.join(HOME, "thesis", "logs")
THESIS = os.path.join(HOME, "thesis")

RUN_RE = re.compile(r"(a\d+)_(c[012])")
BACKTICK = re.compile(r"`([^`\n]{2,80})`")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
THRESHOLDS = [0.3, 0.5, 0.7, 1.01]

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
        if isinstance(m, dict) and isinstance(m.get("content"), str):
            c = m["content"]
            if ("Your Task" in c or "**Title**" in c) and len(c) > len(best):
                best = c
    if not best:
        for m in msgs:
            if isinstance(m, dict) and isinstance(m.get("content"), str):
                if len(m["content"]) > len(best):
                    best = m["content"]
    return best


def names_in(text):
    out = set()
    for raw in BACKTICK.findall(text):
        s = re.sub(r"\(.*?\)\s*$", "", raw.strip()).strip()
        s = re.sub(r"\s*->.*$", "", s).strip()
        s = re.sub(r"\s*:.*$", "", s).strip()
        for part in s.split("."):
            part = part.strip()
            if IDENT.match(part) and part.lower() not in STOP \
                    and len(part) >= 3:
                out.add(part)
    return out


def find_ext_py():
    pats = [
        os.path.join(THESIS, "**", "jinja2", "ext.py"),
        os.path.join(THESIS, "**", "src", "jinja2", "ext.py"),
        os.path.join(HOME, "**", "src", "jinja2", "ext.py"),
    ]
    best = None
    for pat in pats:
        for p in glob.glob(pat, recursive=True):
            try:
                if best is None or os.path.getsize(p) > os.path.getsize(best):
                    best = p
            except OSError:
                pass
        if best:
            return best
    return None


def symbol_table(path):
    """Return (classes, callables) from a python file."""
    try:
        tree = ast.parse(open(path, encoding="utf-8", errors="replace").read())
    except Exception:
        return set(), set()
    classes, callables = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            classes.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            callables.add(node.name)
    return classes, callables


def main():
    trajs = [p for p in sorted(glob.glob(
        os.path.join(LOGS, "a*_c*", "**", "*_traj.json"), recursive=True))
        if "_full_traj" not in os.path.basename(p)]
    if not trajs:
        print(f"No trajectory files under {LOGS}")
        return

    feature_names = {}
    run_features = defaultdict(set)

    for path in trajs:
        m = RUN_RE.search(path)
        if not m:
            continue
        run = m.group(1)
        try:
            obj = json.load(open(path))
        except Exception:
            continue
        fid = obj.get("feature_id")
        msgs = obj.get("messages")
        if fid is None or not isinstance(msgs, list):
            continue
        text = prompt_of(msgs)
        if not text:
            continue
        got = names_in(text)
        feature_names.setdefault(fid, set())
        feature_names[fid] |= got
        run_features[run].add(fid)

    if not feature_names:
        print("No task prompt could be read.")
        return

    nfeat = len(feature_names)
    df = Counter()
    for syms in feature_names.values():
        for s in syms:
            df[s] += 1

    ext = find_ext_py()
    classes, callables = (set(), set())
    if ext:
        classes, callables = symbol_table(ext)

    print("=" * 78)
    print("0. SOURCE OF TRUTH FOR REAL PYTHON SYMBOLS")
    print("=" * 78)
    print()
    if ext:
        print("  ", ext.replace(HOME, "~"))
        print(f"   {len(classes)} classes, {len(callables)} functions "
              f"and methods parsed with ast.")
    else:
        print("   No copy of src/jinja2/ext.py was found under ~/thesis.")
        print("   The analysis below therefore rests on document frequency")
        print("   alone. That is sufficient for the main question and the")
        print("   'real symbol' column is simply omitted rather than faked.")

    print()
    print("=" * 78)
    print("1. DOCUMENT FREQUENCY  -  which names carry information")
    print("=" * 78)
    print()
    print(f"  {nfeat} feature prompts. A name in all of them tells you")
    print("  nothing about which feature it belongs to.")
    print()
    print("  {:<38}{:>8}{:>10}{:>12}".format(
        "name", "in", "share", "real symbol"))
    print("  " + "-" * 70)
    for name, n in df.most_common(24):
        kind = ""
        if ext:
            if name in classes:
                kind = "class"
            elif name in callables:
                kind = "function"
            else:
                kind = "NOT IN FILE"
        print("  {:<38}{:>8}{:>9.0f}%{:>12}".format(
            name, f"{n}/{nfeat}", 100.0 * n / nfeat, kind))
    if len(df) > 24:
        print(f"  ... and {len(df) - 24} names mentioned less often.")

    print()
    print("=" * 78)
    print("2. SHARED SYMBOLS, AT SEVERAL THRESHOLDS")
    print("=" * 78)
    print()
    print("  A name is kept only if it appears in at most the stated share")
    print("  of the feature prompts. The last row keeps everything and")
    print("  reproduces the artefactual result of symbols.py.")
    print()
    print("  {:<24}{:>14}{:>18}{:>18}".format(
        "names kept if in", "names kept", "assignments with", "with NO"))
    print("  {:<24}{:>14}{:>18}{:>18}".format(
        "", "", "a shared name", "shared name"))
    print("  " + "-" * 74)

    pairs = []
    for run in sorted(run_features):
        fids = sorted(run_features[run])
        if len(fids) == 2:
            pairs.append((run, fids[0], fids[1]))

    results = {}
    for th in THRESHOLDS:
        keep = {s for s, n in df.items() if n / nfeat <= th}
        yes = no = 0
        detail = []
        for run, a, b in pairs:
            sa = feature_names[a] & keep
            sb = feature_names[b] & keep
            common = sorted(sa & sb)
            if common:
                yes += 1
            else:
                no += 1
            detail.append((run, a, b, common))
        results[th] = detail
        lab = "everything" if th > 1 else f"<= {th:.0%} of prompts"
        print("  {:<24}{:>14}{:>18}{:>18}".format(
            lab, len(keep), f"{yes} of {len(pairs)}", f"{no} of {len(pairs)}"))

    print()
    print("=" * 78)
    print("3. PER ASSIGNMENT, AT THE 30 PER CENT THRESHOLD")
    print("=" * 78)
    print()
    print("  A name is kept only if it appears in at most 30 per cent of the")
    print("  ten feature prompts, that is in three of them or fewer.")
    print()
    print("  {:<10}{:<14}{:>10}   {}".format(
        "run", "features", "shared", "shared names"))
    print("  " + "-" * 76)
    for run, a, b, common in results[0.3]:
        print("  {:<10}{:<14}{:>10}   {}".format(
            run, f"f{a} + f{b}", len(common),
            ", ".join(common[:6]) if common else "none"))

    yes = sum(1 for _, _, _, c in results[0.3] if c)
    tot = len(results[0.3])
    print()
    if tot:
        print(f"  {yes} of {tot} assignments still share an informative name.")
        print(f"  {tot - yes} of {tot} do not.")

    print()
    print("=" * 78)
    print("4. WHAT THIS DOES AND DOES NOT SHOW")
    print("=" * 78)
    print()
    print("  SHOWS: whether the two features of an assignment, which were")
    print("  selected because their reference patches touch overlapping")
    print("  LINES, also name the same piece of code in their prompts.")
    print()
    print("  Where they do not, a registry keyed on symbols rather than line")
    print("  ranges would have had nothing to refuse, and the claim, refuse,")
    print("  release, re-claim cycle would not have arisen.")
    print()
    print("  DOES NOT SHOW: that an agent would in fact name the right")
    print("  symbol. That needs a live arm under a symbol-based registry.")
    print()
    print("  A shared name is still an UPPER BOUND on conflict: two features")
    print("  may name the same class while editing different methods of it.")
    print("  The measured line-level figure, 17 conflicting pairs of 45,")
    print("  remains the one reported in the methodology.")
    print("=" * 78)


if __name__ == "__main__":
    main()
