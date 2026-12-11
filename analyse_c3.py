#!/usr/bin/env python3
"""analyse_c3.py - outcome, merge conflicts, consultation, paired C2 vs C3 test,
and the run log summary for the C3 arm (SSMP_MODE=full).

Every figure is read from the run records:
  - merged_tree_unusable, merge status, consultation: score_assignment.score()
    (frozen definition, unchanged), over logs/ + ssmp_metrics/ for C1/C2 and
    logs_c3/ + ssmp_metrics_c3/ for C3;
  - runs, retries, wall clock: logs_c3/progress.jsonl.
Read-only. Writes nothing; redirect stdout to keep the output.

Paired test: McNemar exact (binomial on the discordant pairs, p = 0.5).
  b = C2 usable, C3 unusable  (C3 worse)
  c = C2 unusable, C3 usable  (C3 better)
  one-sided H1 (planned): C3 worse than C2  -> P(X >= b), X ~ Bin(b+c, .5)
  two-sided: min(1, 2 * min(P(X >= b), P(X <= b)))
A separate, later comparison: NOT Holm-corrected with the primary arm's tests.
"""
import datetime as dt
import json
import sys
from math import comb
from pathlib import Path

sys.argv.append("--c3")  # score_assignment reads its condition set at import
import score_assignment as SA  # noqa: E402

H = Path.home() / "thesis"
PROGRESS = H / "logs_c3" / "progress.jsonl"


def binom_tail_ge(k, n):
    return sum(comb(n, i) for i in range(k, n + 1)) / 2 ** n if n else 1.0


def binom_tail_le(k, n):
    return sum(comb(n, i) for i in range(0, k + 1)) / 2 ** n if n else 1.0


def main():
    names = [f"a{i:02d}" for i in range(1, 18)]
    res = {}
    for a in names:
        _feats, r = SA.score(a)
        res[a] = r
    done = [a for a in names if res[a].get("c3") is not None]

    print("SCRIPT: analyse_c3.py (scoring by score_assignment.score, frozen definition)")
    print(f"C3 runs with eval.json: {len(done)} of 17  {[a for a in names if a not in done] or ''}\n")

    print("1. PER ASSIGNMENT  merged_tree_unusable (why) | merge")
    print(f"  {'id':4s} {'C1':>6s} {'C2':>6s} {'C3':>6s}   C3 detail")
    for a in names:
        r = res[a]
        v = {c: (str(r[c]["unusable"]) if r.get(c) else "-") for c in ("c1", "c2", "c3")}
        det = ""
        if r.get("c3"):
            x = r["c3"]
            det = f"merge={x['merge']} tests {x['tp']}p/{x['tf']}f why={x['why']} consulted={x['consulted']}"
        print(f"  {a:4s} {v['c1']:>6s} {v['c2']:>6s} {v['c3']:>6s}   {det}")

    print("\n2. TOTALS over the assignments C3 completed "
          f"(n = {len(done)}; C1/C2 restricted to the same set)")
    print(f"  {'measure':34s} {'C1':>8s} {'C2':>8s} {'C3':>8s}")
    def tot(fn, c):
        return sum(1 for a in done if res[a].get(c) and fn(res[a][c]))
    def row(label, fn):
        print(f"  {label:34s} " + " ".join(f"{tot(fn, c):>4d}/{len(done):<3d}" for c in ("c1", "c2", "c3")))
    row("merged_tree_unusable", lambda x: x["unusable"])
    row("merge conflict (git)", lambda x: x["merge"] == "conflicts")
    row("import/collection failure", lambda x: "import fail" in x["why"])
    row("all patches empty", lambda x: "empty patch" in x["why"])
    cons = {c: sum(len(res[a][c]["consulted"] or []) for a in done if res[a].get(c)) for c in ("c1", "c2", "c3")}
    print(f"  {'agents that consulted':34s} " + " ".join(f"{cons[c]:>4d}/{2*len(done):<3d}" for c in ("c1", "c2", "c3")))
    for c in ("c1", "c2", "c3"):
        miss = [a for a in done if res[a].get(c) and res[a][c]["consulted"] is None]
        if miss:
            print(f"  NOTE: no metrics file (consultation unknown) for {c}: {miss}")

    print("\n3. PAIRED TEST C2 vs C3 on merged_tree_unusable  (separate, later comparison; no Holm)")
    pairs = [(res[a]["c2"]["unusable"], res[a]["c3"]["unusable"]) for a in done if res[a].get("c2")]
    b = sum(1 for u2, u3 in pairs if not u2 and u3)
    c = sum(1 for u2, u3 in pairs if u2 and not u3)
    n = b + c
    both_u = sum(1 for u2, u3 in pairs if u2 and u3)
    both_ok = sum(1 for u2, u3 in pairs if not u2 and not u3)
    p1 = binom_tail_ge(b, n)
    p2 = min(1.0, 2 * min(binom_tail_ge(b, n), binom_tail_le(b, n))) if n else 1.0
    print(f"  pairs: {len(pairs)}  concordant unusable {both_u}, concordant usable {both_ok}")
    print(f"  discordant: b (C2 usable -> C3 unusable) = {b},  c (C2 unusable -> C3 usable) = {c}")
    print(f"  McNemar exact one-sided (H1: C3 worse) p = {p1:.4f}")
    print(f"  McNemar exact two-sided               p = {p2:.4f}")

    print("\n4. RUN LOG (logs_c3/progress.jsonl)")
    recs = [json.loads(l) for l in PROGRESS.read_text().splitlines() if l.strip()] if PROGRESS.exists() else []
    comp = [r for r in recs if r.get("status") == "complete"]
    excl = [r for r in recs if r.get("status") == "excluded_infrastructure"]
    infra = [r for r in recs if r.get("status") == "infra_failure"]
    attempts = [r for r in recs if r.get("status") == "started"]
    models = sorted({r.get("model") for r in comp + attempts if r.get("model")})
    print(f"  attempts started {len(attempts)}, complete {len(comp)}, infrastructure failures {len(infra)}, "
          f"excluded {len(excl)}")
    print(f"  models seen: {models}")
    print(f"  model-call retries (harness 'Retrying' lines), total {sum(r.get('model_retries') or 0 for r in comp + infra)}, "
          f"of which rate-limit {sum(r.get('rate_limit_retries') or 0 for r in comp + infra)}")
    print(f"  runs that hit the {SA_TIMEOUT}s pair timeout: {[r['name'] for r in comp if r.get('timed_out')]}")
    if attempts:
        t0 = min(dt.datetime.fromisoformat(r["start"]) for r in attempts)
        ends = [dt.datetime.fromisoformat(r["end"]) for r in comp + infra if r.get("end")]
        if ends:
            t1 = max(ends)
            print(f"  wall clock: {t0} -> {t1}  = {(t1 - t0).total_seconds() / 3600:.2f} h")
    st = {}
    for r in comp:
        k = tuple(sorted((r.get("agent_status") or {}).values()))
        st[k] = st.get(k, 0) + 1
    print(f"  agent exit statuses per run: {st}")
    stops = [r for r in recs if r.get("event") == "stopped_repeated_failure"]
    if stops:
        print(f"  ARM STOPPED by the repeated-failure rule: {stops[-1]}")


SA_TIMEOUT = 3600

if __name__ == "__main__":
    main()
