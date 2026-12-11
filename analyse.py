#!/usr/bin/env python3
"""
analyse.py - the registered confirmatory analysis for the SSMP primary arm.

WHAT IT DOES
------------
Runs `score_assignment.py all`, parses its output, and computes exactly the
the planned analysis:

    McNemar exact test          H1 (C0 vs C2) and H2 (C1 vs C2)
    Holm-Bonferroni correction  across the two confirmatory tests
    Cohen's h                   with a paired bootstrap 95% CI, 10,000 resamples
    Registered sensitivity      restricted to assignments where every agent
                                submitted a non-empty patch in both conditions
    Exploratory counts          merge conflicts by condition

It does NOT hardcode any result. Every number comes from score_assignment.py,
so if a run is re-scored the analysis follows automatically.

Only the Python standard library is used, so there is no scipy dependency.

Usage:
    python3 analyse.py
"""

import math
import random
import re
import subprocess
import sys

ALPHA = 0.05
BOOTSTRAP = 10000
SEED = 42
BASE = "merged_tree_unusable"


# ---------------------------------------------------------------- statistics

def binom_cdf(k, n):
    """P(X <= k) for X ~ Binomial(n, 0.5)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)


def mcnemar_exact(b, c):
    """b = pairs favouring the treatment, c = pairs favouring the comparator.

    Returns (n, one_sided_p, two_sided_p). The one-sided test asks whether c is
    unusually small, i.e. whether the treatment wins more often than chance.
    """
    n = b + c
    if n == 0:
        return 0, 1.0, 1.0
    one = binom_cdf(c, n)
    two = min(1.0, 2.0 * binom_cdf(min(b, c), n))
    return n, one, two


def phi(p):
    """Arcsine transform used by Cohen's h."""
    p = min(max(p, 0.0), 1.0)
    return 2.0 * math.asin(math.sqrt(p))


def cohens_h(p_comparator, p_treatment):
    """Positive h means the treatment has the LOWER rate of the bad outcome."""
    return phi(p_comparator) - phi(p_treatment)


def bootstrap_h(rows, comparator, treatment, reps=BOOTSTRAP, seed=SEED):
    """Paired bootstrap over assignments. Returns (lo, hi) of a 95% interval."""
    rng = random.Random(seed)
    names = sorted(rows)
    n = len(names)
    if n == 0:
        return float("nan"), float("nan")
    out = []
    for _ in range(reps):
        pick = [names[rng.randrange(n)] for _ in range(n)]
        pc = sum(rows[a][comparator] for a in pick) / n
        pt = sum(rows[a][treatment] for a in pick) / n
        out.append(cohens_h(pc, pt))
    out.sort()
    lo = out[int(0.025 * reps)]
    hi = out[int(0.975 * reps) - 1]
    return lo, hi


def holm(pvalues):
    """Holm-Bonferroni. Takes {label: p}, returns {label: adjusted p}."""
    items = sorted(pvalues.items(), key=lambda kv: kv[1])
    m = len(items)
    adj = {}
    running = 0.0
    for i, (label, p) in enumerate(items):
        val = min(1.0, (m - i) * p)
        running = max(running, val)
        adj[label] = running
    return adj


# ---------------------------------------------------------------- parsing

RUN_RE = re.compile(
    r"^\s+(a\d+)_(c[012])\s+merge=(\S+).*?patch=\{(.*?)\}", re.MULTILINE)
KHULASA_RE = re.compile(
    r"^\s+(a\d+)\s+(True|False)\s+(True|False)\s+(True|False)\b", re.MULTILINE)


def submitters(patch_body):
    """Count how many features carry a non-empty patch."""
    vals = re.findall(r":\s*(\d+)", patch_body)
    return sum(1 for v in vals if int(v) > 0), len(vals)


def collect():
    """Run the scorer and return (outcome, conflict, subs)."""
    try:
        raw = subprocess.run(
            [sys.executable, "score_assignment.py", "all"],
            capture_output=True, text=True, timeout=1800).stdout
    except Exception as exc:
        sys.exit(f"Could not run score_assignment.py: {exc}")

    outcome, conflict, subs = {}, {}, {}

    for name, cond, merge, body in RUN_RE.findall(raw):
        conflict.setdefault(name, {})[cond] = (merge.lower().startswith("conflict"))
        got, total = submitters(body)
        subs.setdefault(name, {})[cond] = (got, total)

    for name, c0, c1, c2 in KHULASA_RE.findall(raw):
        outcome[name] = {
            "c0": 1 if c0 == "True" else 0,
            "c1": 1 if c1 == "True" else 0,
            "c2": 1 if c2 == "True" else 0,
        }

    if not outcome:
        print("Parsed no assignments from the KHULASA table.", file=sys.stderr)
        print("First 40 lines of what score_assignment.py printed:", file=sys.stderr)
        for line in raw.splitlines()[:40]:
            print("   |" + line, file=sys.stderr)
        sys.exit(1)
    if not subs:
        print("WARNING: parsed no per-run patch lines. The sensitivity reading "
              "and the submission covariate will be empty.", file=sys.stderr)
    return outcome, conflict, subs


# ---------------------------------------------------------------- reporting

def discordant(rows, comparator, treatment):
    """b favours the treatment, c favours the comparator."""
    b, c, bn, cn = 0, 0, [], []
    for a in sorted(rows):
        x, y = rows[a][comparator], rows[a][treatment]
        if x == 1 and y == 0:
            b += 1
            bn.append(a)
        elif x == 0 and y == 1:
            c += 1
            cn.append(a)
    return b, c, bn, cn


def report_test(label, rows, comparator, treatment, full=True):
    b, c, bn, cn = discordant(rows, comparator, treatment)
    n, one, two = mcnemar_exact(b, c)
    k = len(rows)
    pc = sum(rows[a][comparator] for a in rows) / k
    pt = sum(rows[a][treatment] for a in rows) / k

    print(f"\n{label}   ({comparator.upper()} vs {treatment.upper()})")
    print(f"  assignments analysed        : {k}")
    print(f"  {BASE} rate  : {comparator.upper()} {pc:.4f}   "
          f"{treatment.upper()} {pt:.4f}")
    print(f"  discordant pairs            : {n}")
    print(f"    favouring {treatment.upper()} (b)          : {b}  {bn}")
    print(f"    favouring {comparator.upper()} (c)          : {c}  {cn}")
    print(f"  McNemar exact, one-sided p  : {one:.4f}")
    print(f"  McNemar exact, two-sided p  : {two:.4f}")

    if full:
        h = cohens_h(pc, pt)
        lo, hi = bootstrap_h(rows, comparator, treatment)
        print(f"  Cohen's h                   : {h:+.4f}"
              f"   (positive favours {treatment.upper()})")
        print(f"  bootstrap 95% CI            : [{lo:+.4f}, {hi:+.4f}]"
              f"   ({BOOTSTRAP} resamples, seed {SEED})")
    return one


def restricted(outcome, subs, comparator, treatment):
    """Keep assignments where EVERY agent submitted in BOTH conditions."""
    keep = {}
    for a in outcome:
        ok = True
        for cond in (comparator, treatment):
            got, total = subs.get(a, {}).get(cond, (0, 0))
            if total == 0 or got != total:
                ok = False
        if ok:
            keep[a] = outcome[a]
    return keep


def main():
    outcome, conflict, subs = collect()
    k = len(outcome)

    print("=" * 66)
    print(f"REGISTERED CONFIRMATORY ANALYSIS - {BASE}")
    print(f"assignments : {k}    alpha : {ALPHA}")
    print("=" * 66)

    print("\nOutcome table (1 = unusable, the unfavourable outcome)")
    print(f"  {'':6s} {'C0':>4s} {'C1':>4s} {'C2':>4s}   submitters c0/c1/c2")
    for a in sorted(outcome):
        s = subs.get(a, {})
        fmt = lambda c: "%d/%d" % s.get(c, (0, 0)) if c in s else " - "
        print(f"  {a:6s} {outcome[a]['c0']:>4d} {outcome[a]['c1']:>4d} "
              f"{outcome[a]['c2']:>4d}   {fmt('c0')} {fmt('c1')} {fmt('c2')}")

    print("\n" + "-" * 66)
    print("PRIMARY, all assignments")
    print("-" * 66)
    p1 = report_test("H1", outcome, "c0", "c2")
    p2 = report_test("H2", outcome, "c1", "c2")

    adj = holm({"H1": p1, "H2": p2})
    print("\nHolm-Bonferroni across the two confirmatory tests (one-sided)")
    for lab in ("H1", "H2"):
        mark = "REJECT H0" if adj[lab] < ALPHA else "not rejected"
        print(f"  {lab}  raw p = {({'H1': p1, 'H2': p2})[lab]:.4f}   "
              f"adjusted p = {adj[lab]:.4f}   -> {mark}")

    print("\n" + "-" * 66)
    print("REGISTERED SENSITIVITY: every agent submitted, in both conditions")
    print("-" * 66)
    for lab, comp in (("H1", "c0"), ("H2", "c1")):
        rows = restricted(outcome, subs, comp, "c2")
        if not rows:
            print(f"\n{lab}   no eligible assignments")
            continue
        report_test(lab + " restricted", rows, comp, "c2", full=False)
        print(f"  eligible assignments        : {sorted(rows)}")
    print("\n  No inferential weight is claimed for the restricted reading.")
    print("  It is reported alongside the full reading, never in place of it.")

    print("\n" + "-" * 66)
    print("EXPLORATORY: merge conflicts by condition (counts only, no p-value)")
    print("-" * 66)
    for cond in ("c0", "c1", "c2"):
        hits = [a for a in sorted(conflict) if conflict[a].get(cond)]
        print(f"  {cond.upper()}  {len(hits):>2d} of {k}   {hits}")

    print("\n" + "-" * 66)
    print("SUBMISSION COVARIATE")
    print("-" * 66)
    buckets = {}
    for a in sorted(outcome):
        for cond in ("c0", "c1", "c2"):
            got, total = subs.get(a, {}).get(cond, (0, 0))
            if total == 0:
                continue
            key = "all submitted" if got == total else (
                "none submitted" if got == 0 else "partial dropout")
            hit = buckets.setdefault(key, [0, 0])
            hit[0] += 1
            hit[1] += 1 - outcome[a][cond]
    for key in ("all submitted", "partial dropout", "none submitted"):
        if key in buckets:
            n, good = buckets[key]
            print(f"  {key:16s} : {n:>3d} runs, {good:>2d} usable "
                  f"({100.0 * good / n:.1f}%)")

    print("\n" + "=" * 66)
    print("Every figure above is derived from score_assignment.py at run time.")
    print("Nothing is hardcoded. Re-run after any re-scoring.")
    print("=" * 66)


if __name__ == "__main__":
    main()
