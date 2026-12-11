#!/usr/bin/env python3
"""inventory.py - Part 0. Team sizes, conditions, runs and agents per run, from KEY.json + run records."""
import json, pathlib
from collections import Counter, defaultdict
H = pathlib.Path.home() / "thesis"
key = json.loads((H / "coding/KEY.json").read_text())
prog = {(r["name"], r["condition"]): r for r in map(json.loads, filter(str.strip, (H / "progress.jsonl").read_text().splitlines()))
        if r.get("status") == "complete"}
def leaf(base):
    d = [x for x in sorted(base.glob("coop/pallets_jinja_task/1559/f*")) if x.is_dir()]
    assert len(d) == 1; return d[0]
def run_dir(arm, A, c):
    if arm == "two_agent_frozen": return leaf(H / "logs" / f"{A}_{c}")
    if arm == "c3_two_agent": return leaf(H / "logs_c3" / f"{A}_{c}")
    return pathlib.Path(prog[(A, c)]["run_dir"])
TS = {"two_agent_frozen": 2, "c3_two_agent": 2, "scale_3": 3, "scale_4": 4}
inv = defaultdict(lambda: defaultdict(lambda: dict(runs=0, agents=Counter(), arms=set(), dirs=set())))
for v in key.values():
    arm, A, c = v["arm"], v["assignment"], v["condition"]
    d = run_dir(arm, A, c)
    n = len(json.loads((d / "result.json").read_text())["agents"])
    e = inv[TS[arm]][c.upper()]
    e["runs"] += 1; e["agents"][n] += 1; e["arms"].add(arm); e["dirs"].add(d.relative_to(H).parts[0] + "/")
out = {str(ts): {c: dict(runs=e["runs"], agents_per_run=dict(e["agents"]), arm=sorted(e["arms"]), log_dir=sorted(e["dirs"]))
                 for c, e in sorted(conds.items())} for ts, conds in sorted(inv.items())}
out["total_runs"] = sum(e["runs"] for conds in inv.values() for e in conds.values())
print(json.dumps(out, indent=1))
(H / "coding4/inventory.json").write_text(json.dumps(out, indent=1))
