#!/usr/bin/env python3
"""missing_measures.py - M7 message repetition, M1 unusable merged tree, M8 unsupported claims,
at team sizes 3 and 4, with team size 2 recomputed first as a reproduction check.

Read-only over every frozen record. Writes only coding5/missing_measures.json.
Definitions are NOT re-implemented where a frozen implementation exists:
  M7  coopmetrics.messages_from / coopmetrics.repeats          (>=20 chars, normalised, >=90% difflib, same agent, earlier msg)
  M1  score_assignment.score (team size 2, eval.json) and the verbatim score() of run_scaling_arm.py (sizes 3, 4, eval_n.json)
  M8  coding3/promises2.csv and scaling_ext/promises_ext.csv, strata/p_strict as stored
Run: python3 -B coding5/missing_measures.py
"""
import csv, json, pathlib, subprocess, sys
from collections import Counter, defaultdict

sys.dont_write_bytecode = True
H = pathlib.Path.home() / "thesis"
sys.path.insert(0, str(H))
sys.argv = [sys.argv[0], "--c3"]            # score_assignment reads --c3 at import time
import coopmetrics as CM                    # noqa: E402
import score_assignment as SA               # noqa: E402

MARKS = SA.MARKS


def jl(p):
    return [json.loads(l) for l in pathlib.Path(p).read_text().splitlines() if l.strip()]


def score_n(d, feats, e):
    """verbatim from run_scaling_arm.score (the unusable parts only); d = leaf dir holding agentN.patch."""
    sizes = {n: (d / f"agent{n}.patch").stat().st_size for n in feats if (d / f"agent{n}.patch").exists()}
    empty = bool(sizes) and all(v == 0 for v in sizes.values())
    tp = 0
    hits = set()
    conflict = e["merge"]["status"] == "conflicts"
    for fr in e.get("feature_results", []):
        o = fr.get("test_output") or ""
        tp += fr.get("tests_passed") or 0
        hits |= {m for m in MARKS if m in o}
    imp = (tp == 0) and bool(hits)
    return dict(conflict=conflict, imp=imp, empty=empty, unusable=bool(conflict or imp or empty))


def pr(rows):
    """messages / repeats over a list of message lists"""
    return sum(len(m) for m in rows), sum(CM.repeats(m) for m in rows)


# ---------------------------------------------------------------- runs
def runs_small():
    """team size 2: a01..a17, C0-C2 in logs/, C3 in logs_c3/"""
    out = []
    for a in sorted(p.stem.split("_")[1] for p in H.glob("subset_a[0-9][0-9].json")):
        A = f"a{a[1:]}"
        spec = json.load(open(H / f"subset_{A}.json"))[0]
        leaf = "f" + "_f".join(str(x) for x in spec["features"])
        for c in ("c0", "c1", "c2", "c3"):
            root = H / ("logs_c3" if c == "c3" else "logs")
            d = root / f"{A}_{c}" / "coop" / "pallets_jinja_task" / str(spec["task"]) / leaf
            out.append(dict(size=2, name=A, cond=c.upper(), dir=d, feats=spec["features"], src="orig"))
    return out


def runs_scaled():
    out = []
    for src, prog in (("orig", H / "progress.jsonl"), ("ext", H / "scaling_ext/progress_ext_scored.jsonl"),
                      ("c3", H / "scaling_c3/progress_c3_scored.jsonl")):
        for r in jl(prog):
            if r.get("status") == "complete":
                out.append(dict(size=r["team_size"], name=r["name"], cond=r["condition"].upper(),
                                dir=pathlib.Path(r["run_dir"]), feats=r["features"], src=src,
                                progress_unusable=r.get("merged_tree_unusable"), metrics=r.get("metrics_file")))
    return out


ORIG_NAMES = {r["name"] for r in jl(H / "progress.jsonl") if r.get("status") == "complete"}


def subsets(r):
    """sets a run belongs to"""
    s = []
    if r["size"] == 2:
        return ["ts2"]
    if r["src"] == "orig" or (r["src"] == "c3" and r["name"] in ORIG_NAMES):
        s.append(f"ts{r['size']}_orig")
    if r["size"] == 3:
        s.append("ts3_all17")
    else:
        num = int(r["name"].split("_")[1])
        if num <= 8:
            s.append("ts4_primary8")
        s.append("ts4_all17")
    return s


def main():
    R = runs_small() + runs_scaled()
    res = dict(checks={}, M7={}, M1={}, M8={}, runs={})
    miss = [str(r["dir"]) for r in R if not (r["dir"] / "conversation.json").exists()]
    res["missing_conversation"] = miss

    # ---------------- M7
    M7 = defaultdict(lambda: [0, 0, 0, 0])      # key -> runs, msgs, repeated
    per_run7 = {}
    for r in R:
        cj = r["dir"] / "conversation.json"
        if not cj.exists():
            continue
        m = CM.messages_from(json.loads(cj.read_text()))
        k, rep = len(m), CM.repeats(m)
        per_run7[f"{r['name']}_{r['cond']}"] = (k, rep)
        for s in subsets(r):
            x = M7[(s, r["cond"])]
            x[0] += 1; x[1] += k; x[2] += rep; x[3] += (k == 0)
    res["M7"] = {f"{s}|{c}": dict(runs=v[0], messages=v[1], repeated=v[2], zero_message_runs=v[3], rate=(round(100.0 * v[2] / v[1], 2) if v[1] else None))
                 for (s, c), v in sorted(M7.items())}

    # ---------------- M1
    M1 = defaultdict(lambda: Counter())
    per_run1 = {}
    mism = []
    for r in R:
        if r["size"] == 2:
            continue
        e = json.loads((r["dir"] / "eval_n.json").read_text())
        z = score_n(r["dir"], r["feats"], e)
        per_run1[f"{r['name']}_{r['cond']}"] = z
        if r.get("progress_unusable") is not None and bool(r["progress_unusable"]) != z["unusable"]:
            mism.append(f"{r['name']}_{r['cond']}")
        for s in subsets(r):
            c = M1[(s, r["cond"])]
            c["runs"] += 1; c["unusable"] += z["unusable"]; c["conflict"] += z["conflict"]
            c["import_fail"] += z["imp"]; c["empty"] += z["empty"]
            c["conflict_only"] += z["conflict"] and not (z["imp"] or z["empty"])
    # team size 2 through the frozen score_assignment
    for A in sorted({r["name"] for r in R if r["size"] == 2}):
        feats, sc = SA.score(A)
        for cond, v in sc.items():
            if v is None:
                continue
            c = M1[("ts2", cond.upper())]
            c["runs"] += 1; c["unusable"] += v["unusable"]
            c["conflict"] += "merge conflict" in v["why"]; c["import_fail"] += "import fail" in v["why"]
            c["empty"] += "empty patch" in v["why"]
    res["M1"] = {f"{s}|{c}": dict(v) for (s, c), v in sorted(M1.items())}
    res["checks"]["M1_progress_mismatch_runs"] = mism

    # ---------------- M8
    prom = [(r, "frozen") for r in csv.DictReader(open(H / "coding3/promises2.csv"))]
    prom += [(r, "ext") for r in csv.DictReader(open(H / "scaling_ext/promises_ext.csv"))]
    M8 = defaultdict(lambda: Counter())
    def key_sets(r):
        arm = r["arm"]
        if arm in ("two_agent_frozen", "c3_two_agent"):
            return ["ts2"]
        size = int(r["team_size"])
        name = "_".join(r["run"].split("_")[:2])
        out = []
        if prom_src in ("frozen", "c3") and (prom_src == "frozen" or name in ORIG_NAMES):
            out.append(f"ts{size}_orig")
        if size == 3:
            out.append("ts3_all17")
        else:
            if int(name.split("_")[1]) <= 8:
                out.append("ts4_primary8")
            out.append("ts4_all17")
        return out
    sys.path.insert(0, str(H / "coding6"))
    import route1 as R1                       # noqa: E402  (frozen promise logic used by scaling_c3/analysis_c3s.py)
    c3rows = []
    for r in R:
        if r["src"] == "c3":
            for p in R1.promises_of(dict(metrics=pathlib.Path(r["metrics"]) if r.get("metrics") and pathlib.Path(r["metrics"]).exists() else None,
                                         run_dir=r["dir"], name=r["name"], cond="c3", size=r["size"])):
                c3rows.append(dict(p, arm=f"scale_{r['size']}", condition="C3", team_size=str(r["size"]),
                                   run=f"{r['name']}_c3"))
    prom += [(p, "c3") for p in c3rows]
    for r, prom_src in prom:
        for s in key_sets(r):
            c = M8[(s, r["condition"])]
            c["posted"] += 1
            c[r["stratum"]] += 1          # judged / empty_patch / ambiguous
            if r["stratum"] == "judged":
                c["unsupported_strict"] += r["p_strict"] != "kept"
                c["unsupported_fulfilled"] += r["p_fulfilled"] != "fulfilled"
    res["M8"] = {f"{s}|{c}": dict(v) for (s, c), v in sorted(M8.items())}

    # ---------------- reproduction check for M7 via the frozen script itself (team size 2)
    out = subprocess.run([sys.executable, "-B", str(H / "coopmetrics.py"), "--c3"], capture_output=True, text=True, cwd="/", check=True).stdout
    res["checks"]["coopmetrics_stdout_repetition_lines"] = [l for l in out.splitlines()
                                                           if l.strip().startswith(("repeated messages", "repetition %", "conversation turns, total", "runs measured"))]
    exp = {"ts3_all17|C3": (133, 93), "ts4_primary8|C3": (84, 66), "ts4_all17|C3": (206, 130)}
    res["checks"]["C3_M8_expected_vs_got"] = {k: dict(expected=list(v), got=[res["M8"][k]["judged"], res["M8"][k]["judged"] - res["M8"][k]["unsupported_strict"]])
                                              for k, v in exp.items()}
    res["checks"]["run_totals"] = {f"size{z}": sum(1 for r in R if r["size"] == z) for z in (2, 3, 4)}
    (H / "coding5/missing_measures.json").write_text(json.dumps(res, indent=1, sort_keys=True))
    print(json.dumps({k: res[k] for k in ("checks", "missing_conversation")}, indent=1))
    for k in ("M7", "M1", "M8"):
        print("==", k)
        for kk, v in res[k].items():
            print(kk, v)


if __name__ == "__main__":
    main()
