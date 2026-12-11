import csv, json, pathlib, sys
from collections import Counter
H = pathlib.Path.home() / "thesis"

# ---- C3 (SSMP_MODE=full), added 2026-10-03 ---------------------------------
# `python3 replay_gate.py --c3` reports the LIVE refusals recorded by the gate
# under C2 (ssmp_metrics/) and C3 (ssmp_metrics_c3/), by rule, plus C3 loop-guard
# escalations, and exits HERE: it imports no gate, replays nothing, writes no file.
# Without --c3 the script runs exactly as before.
if "--c3" in sys.argv:
    RULES = ["R1", "R2", "R3", "R3-overwrite", "R4", "R5"]
    def live(root, cond):
        per_rule, runs_with, esc, esc_runs, nruns = Counter(), Counter(), 0, set(), 0
        per_run = {}
        for p in sorted(H.glob(f"{root}/a*_{cond}_*.json")):
            if "_attempt" in p.name: continue
            d = json.loads(p.read_text()); nruns += 1
            rr = Counter(b.get("rule", "R?") for b in d.get("blocked_detail") or [])
            per_rule.update(rr); runs_with.update(rr.keys())
            e = d.get("loop_guard_escalations") or 0
            esc += e
            if e: esc_runs.add(p.name.split("_")[0])
            per_run[p.name.split("_")[0]] = (sum(rr.values()), e)
        return per_rule, runs_with, esc, esc_runs, nruns, per_run
    c2 = live("ssmp_metrics", "c2"); c3 = live("ssmp_metrics_c3", "c3")
    print("LIVE GATE REFUSALS BY RULE (from blocked_detail in the run metrics files)")
    print(f"  runs read: C2 {c2[4]}, C3 {c3[4]}\n")
    print(f"  {'rule':14s}{'C2 refusals':>13s}{'C2 runs':>9s}{'C3 refusals':>13s}{'C3 runs':>9s}")
    for r in RULES + sorted((set(c2[0]) | set(c3[0])) - set(RULES)):
        print(f"  {r:14s}{c2[0][r]:>13d}{c2[1][r]:>9d}{c3[0][r]:>13d}{c3[1][r]:>9d}")
    print(f"  {'total':14s}{sum(c2[0].values()):>13d}{'':>9s}{sum(c3[0].values()):>13d}")
    print(f"\n  C3 loop-guard escalations (threshold 5): {c3[2]} in {len(c3[3])} run(s) {sorted(c3[3])}")
    print("\n  per run (refusals C2 | refusals C3, escalations C3)")
    for a in sorted(set(c2[5]) | set(c3[5])):
        x2 = c2[5].get(a, ("-",))[0]; x3 = c3[5].get(a, ("-", "-"))
        print(f"    {a}  {x2!s:>4} | {x3[0]!s:>4}, {x3[1]!s:>3}")
    sys.exit(0)
# ---------------------------------------------------------------------------

try:
    import cooperbench.agents.mini_swe_agent_v2.ssmp as S
except Exception as exc:
    sys.exit(f"ssmp module import nahi hua: {exc}")

REQUIRED = ["SSMPGate", "get_shared_store", "reset_shared_store",
            "handle_ssmp", "strip_ssmp", "SSMP_CALL"]
missing = [n for n in REQUIRED if not hasattr(S, n)]
if missing:
    sys.exit(f"ssmp module mein ye nahi hain: {missing}")
print("gate source :", S.__file__)
print("module size :", pathlib.Path(S.__file__).stat().st_size, "bytes\n")

def rule_of(t):
    if "You have not consulted" in t: return "R1"
    if "as a whole" in t: return "R3-overwrite"
    if "which overlaps lines" in t: return "R3"
    return "R?"

def commands_with_time(tp):
    d = json.loads(tp.read_text())
    agent = d.get("agent_id") or tp.stem
    pending = None
    for m in d.get("messages") or []:
        if not isinstance(m, dict): continue
        ex = m.get("extra")
        if not isinstance(ex, dict): continue
        acts = ex.get("actions")
        if isinstance(acts, list):
            for a in acts:
                if isinstance(a, dict) and a.get("command"):
                    pending = a["command"]
        ts = ex.get("timestamp")
        if ts is not None and pending is not None:
            yield float(ts), agent, pending
            pending = None

def replay(A, cond="c1"):
    feats = json.load(open(H / f"subset_{A}.json"))[0]["features"]
    leaf = "f" + "_f".join(str(x) for x in feats)
    base = H / "logs" / f"{A}_{cond}" / "coop" / "pallets_jinja_task" / "1559" / leaf
    if not base.exists(): return None
    trajs = [p for p in sorted(base.glob("*_traj.json")) if "_full_traj" not in p.name]
    if not trajs: return None
    tl = []
    for t in trajs: tl.extend(commands_with_time(t))
    tl.sort(key=lambda x: x[0])
    if not tl: return None

    S.reset_shared_store()
    store = S.get_shared_store("enforced")
    noop = lambda _c: ""
    rules, rows = Counter(), []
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
            r = rule_of(refusal); rules[r] += 1
            rows.append({"assignment": A, "condition": cond, "timestamp": f"{ts:.3f}",
                         "agent": agent, "rule": r,
                         "command": residual.replace("\n", " ")[:300]})
    return dict(commands=len(tl), rules=rules, rows=rows)

only = sys.argv[1] if len(sys.argv) > 1 else None
names = sorted(p.stem.replace("subset_", "") for p in H.glob("subset_a*.json"))
if only: names = [n for n in names if n == only]

all_rows, total = [], Counter()
print(f"{'run':6s} {'commands':>9s} {'RUK JATIN':>11s}   tafseel")
print("-" * 62)
for a in names:
    r = replay(a, "c1")
    if r is None: continue
    n = sum(r["rules"].values()); total.update(r["rules"]); all_rows.extend(r["rows"])
    bits = ", ".join(f"{k}={v}" for k, v in sorted(r["rules"].items())) or "-"
    print(f"{a:6s} {r['commands']:>9d} {n:>11d}   {bits}")
print("-" * 62)
print("C1 ki jo commands gate rok deta :", sum(total.values()))
for k, v in sorted(total.items()): print(f"    {k:14s} : {v}")
print()
print("Muqable ke liye, C2 mein gate ne waqai roki:")
c2 = Counter()
for p in H.glob("ssmp_metrics/a*_c2_*.json"):
    for b in json.loads(p.read_text()).get("blocked_detail") or []:
        c2[b.get("rule", "R?")] += 1
print("    total          :", sum(c2.values()))
for k, v in sorted(c2.items()): print(f"    {k:14s} : {v}")

if all_rows:
    out = H / "gate_replay_c1.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        w.writeheader(); w.writerows(all_rows)
    print("\nHar roki gayi command yahan likhi gayi :", out)
