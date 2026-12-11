#!/usr/bin/env python3
"""replay_gate_full.py - the C1 counterfactual gate replay for the frozen two-agent
arm (a01-a17), re-run over FULL trajectories.

replay_gate.py reads only `agent<feature>_traj.json`, which after a context
compaction holds just the post-summary messages; it skips `_full_traj.json`,
whose 'solver' segments carry the whole history. This script replays the same
gate over the full history (agent_timelines() in analyse_scale.py).

Three readings per run, so the correction can be audited:
  tail : replay_gate.py's original reading (must reproduce gate_replay_c1.csv)
  full : corrected reading
and, for C2, both readings are compared with the refusals the live gate
recorded in ssmp_metrics/ (fidelity check).

READ-ONLY on logs/ and ssmp_metrics/. Store flushes are redirected to a temp
dir by importing analyse_scale first. Writes only:
  gate_replay_c1_full.csv, gate_replay_full_summary.txt
gate_replay_c1.csv (the frozen output) is not touched.
"""
import csv
import json
from collections import Counter
from pathlib import Path

import analyse_scale as A  # sets SSMP_METRICS_DIR to a temp dir before importing ssmp

S = A.S
H = Path.home() / "thesis"
OUT_CSV = H / "gate_replay_c1_full.csv"
OUT_TXT = H / "gate_replay_full_summary.txt"
lines = []


def say(s=""):
    lines.append(s)
    print(s)


def replay_rows(base, full):
    if full:
        tl = A.agent_timelines(base)
    else:
        tl = []
        for t in sorted(base.glob("*_traj.json")):
            if "_full_traj" not in t.name:
                tl.extend(A.commands_with_time(t))
    if not tl:
        return None, []
    tl.sort(key=lambda x: x[0])
    S.reset_shared_store()
    store = S.get_shared_store("enforced")
    noop = lambda _c: ""
    rows = []
    for ts, agent, cmd in tl:
        for m in S.SSMP_CALL.finditer(cmd):
            rest = m.group(1) if m.lastindex else m.group("rest")
            try: S.handle_ssmp(store, agent, rest, noop)
            except Exception: pass
        residual = S.strip_ssmp(cmd)
        if not residual.strip(): continue
        try: refusal = S.SSMPGate(store, agent).check(residual)
        except Exception: refusal = None
        if refusal:
            rows.append({"timestamp": f"{ts:.3f}", "agent": agent, "rule": A.rule_of(refusal),
                         "command": residual.replace("\n", " ")[:300]})
    return len(tl), rows


def base_of(a, cond):
    feats = json.loads((H / f"subset_{a}.json").read_text())[0]["features"]
    leaf = "f" + "_f".join(str(x) for x in feats)
    return H / "logs" / f"{a}_{cond}" / "coop" / "pallets_jinja_task" / "1559" / leaf, feats


def actual_c2(a, feats):
    p = H / "ssmp_metrics" / f"{a}_c2_1559_{'_'.join(map(str, feats))}.json"
    if not p.exists():
        return None
    return Counter(b.get("rule", "R?") for b in json.loads(p.read_text()).get("blocked_detail") or [])


def fmt(c):
    return f"{sum(c.values()):>4d} (R1 {c.get('R1', 0)}, R3 {c.get('R3', 0)}, R3-ow {c.get('R3-overwrite', 0)})"


names = sorted(p.stem.replace("subset_", "") for p in H.glob("subset_a*.json"))
frozen = Counter()
with open(H / "gate_replay_c1.csv") as fh:
    for r in csv.DictReader(fh):
        frozen[r["rule"]] += 1

tot = {k: Counter() for k in ("c1_tail", "c1_full", "c2_tail", "c2_full", "c2_actual")}
per = []
csv_rows = []
compacted = {"c1": 0, "c2": 0}
for a in names:
    rec = {"a": a}
    for cond in ("c1", "c2"):
        base, feats = base_of(a, cond)
        if not base.exists():
            rec[cond] = None
            continue
        if any(base.glob("agent*_full_traj.json")):
            compacted[cond] += 1
        _, tail = replay_rows(base, full=False)
        n, full = replay_rows(base, full=True)
        ct, cf = Counter(r["rule"] for r in tail), Counter(r["rule"] for r in full)
        tot[f"{cond}_tail"].update(ct)
        tot[f"{cond}_full"].update(cf)
        rec[cond] = (ct, cf)
        if cond == "c1":
            for r in full:
                csv_rows.append({"assignment": a, "condition": "c1", **r})
        else:
            act = actual_c2(a, feats)
            rec["c2_actual"] = act
            if act is not None:
                tot["c2_actual"].update(act)
    per.append(rec)

say("=" * 78)
say("TWO-AGENT ARM: C1 COUNTERFACTUAL GATE REPLAY, FULL vs TAIL-ONLY TRAJECTORIES")
say("=" * 78)
say(f"runs with a _full_traj file (context compaction occurred): C1 {compacted['c1']}/17, C2 {compacted['c2']}/17")
say("")
say(f"{'':6s} {'C1 tail-only':>34s} {'C1 full':>34s}")
for r in per:
    if r.get("c1"):
        say(f"{r['a']:6s} {fmt(r['c1'][0]):>34s} {fmt(r['c1'][1]):>34s}")
say("")
say(f"frozen gate_replay_c1.csv : {fmt(frozen)}")
say(f"C1 tail-only (re-run)     : {fmt(tot['c1_tail'])}   reproduces frozen: {tot['c1_tail'] == frozen}")
say(f"C1 FULL (corrected)       : {fmt(tot['c1_full'])}")
say("")
say("FIDELITY CHECK on C2 (replay vs refusals the live gate recorded)")
say(f"{'':6s} {'actual':>34s} {'tail-only':>34s} {'full':>34s}")
for r in per:
    if r.get("c2"):
        say(f"{r['a']:6s} {fmt(r.get('c2_actual') or Counter()):>34s} {fmt(r['c2'][0]):>34s} {fmt(r['c2'][1]):>34s}")
say(f"{'total':6s} {fmt(tot['c2_actual']):>34s} {fmt(tot['c2_tail']):>34s} {fmt(tot['c2_full']):>34s}")
exact_full = [r["a"] for r in per if r.get("c2") and r.get("c2_actual") is not None and r["c2"][1] == r["c2_actual"]]
exact_tail = [r["a"] for r in per if r.get("c2") and r.get("c2_actual") is not None and r["c2"][0] == r["c2_actual"]]
n_c2 = sum(1 for r in per if r.get("c2") and r.get("c2_actual") is not None)
say(f"runs where replay equals the live gate rule-for-rule: full {len(exact_full)}/{n_c2}, tail-only {len(exact_tail)}/{n_c2}")

with open(OUT_CSV, "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=["assignment", "condition", "timestamp", "agent", "rule", "command"])
    w.writeheader()
    w.writerows(csv_rows)
OUT_TXT.write_text("\n".join(lines) + "\n")
say(f"\nwritten: {OUT_CSV.name} ({len(csv_rows)} rows), {OUT_TXT.name}")
