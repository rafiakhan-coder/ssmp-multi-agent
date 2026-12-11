#!/usr/bin/env python3
"""route1.py - Route 1 mechanical measures per coding6/ROUTE1_DEFINITIONS.md (1a overlap, 1b ownership, 1c promises,
1d chat claims). Read-only on every frozen directory; writes coding6/route1_results.json, coding6/promises6.csv,
coding6/claims_ext_verdicts.csv.
Run: TMPDIR=<scratch> .venv/bin/python -B coding6/route1.py
"""
import csv, json, math, re, shlex, sys, pathlib
from collections import Counter, defaultdict
from itertools import combinations

H = pathlib.Path.home() / "thesis"
C6 = H / "coding6"
sys.dont_write_bytecode = True
sys.path.insert(0, str(H / "coding5"))
import compute as C5                       # noqa: E402  (coding5 code path: universe(), measure(); redirects SSMP_METRICS_DIR)
sys.path.insert(0, str(H / "coding3"))
import promises2 as P2                     # noqa: E402
sys.path.insert(0, str(H / "coding2"))
import promises as P                       # noqa: E402
import claims_verdict as CV                # noqa: E402
import promises_inplace as PI              # noqa: E402

OWN = ("R3", "R3-overwrite")
INF = math.inf


# ------------------------------------------------------------------ 1a
def intervals(patch):
    """{path: [(lo, hi), ...]} of base intervals touched (ROUTE1_DEFINITIONS 1a)."""
    out = defaultdict(list)
    if not patch:
        return out
    path, old_is_null, new_is_null, ptr, in_hunk = None, False, False, 0, False
    blk = None   # [has_removed, r1, r2, gap]

    def close():
        nonlocal blk
        if blk is not None and path is not None:
            if blk[0]:
                out[path].append((blk[1], blk[2]))
            else:
                out[path].append((blk[3] - 0.5, blk[3] - 0.5))
        blk = None

    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            close()
            m = re.match(r"diff --git a/(\S+) b/(\S+)", line)
            path = m.group(2) if m else None
            old_is_null = new_is_null = in_hunk = False
            continue
        if line.startswith("--- ") and not in_hunk:
            old_is_null = line.strip() == "--- /dev/null"
            continue
        if line.startswith("+++ ") and not in_hunk:
            new_is_null = line.strip() == "+++ /dev/null"
            if new_is_null:
                m = None
            if old_is_null or new_is_null:
                out[path].append((-INF, INF))
            continue
        m = re.match(r"@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@", line)
        if m:
            close()
            ptr, in_hunk = int(m.group(1)), True
            if m.group(2) == "0":      # hunk with no base lines: insertion after line a
                ptr += 1
            continue
        if not in_hunk or old_is_null or new_is_null:
            continue
        if line.startswith("-"):
            if blk is None:
                blk = [True, ptr, ptr, ptr]
            elif not blk[0]:
                blk = [True, ptr, ptr, blk[3]]
            else:
                blk[2] = ptr
            ptr += 1
        elif line.startswith("+"):
            if blk is None:
                blk = [False, None, None, ptr]
        elif line.startswith(" ") or line == "":
            close()
            ptr += 1
        elif line.startswith("\\"):
            continue
    close()
    return out


def overlap(A, B):
    for p in set(A) & set(B):
        for a1, a2 in A[p]:
            for b1, b2 in B[p]:
                if a1 <= b2 and b1 <= a2:
                    return True
    return False


def run_patches(d):
    res = json.loads((d / "result.json").read_text())
    out = {}
    for aid, v in res["agents"].items():
        p = d / f"agent{v['feature_id']}.patch"
        out[aid] = p.read_text(errors="replace") if p.exists() else None
    return out


# ------------------------------------------------------------------ 1c
def promises_of(run):
    rows = []
    if not run["metrics"]:
        return rows
    m = json.loads(run["metrics"].read_text())
    d = run["run_dir"]
    for n, x in enumerate(m["call_log"]):
        cmd = x["cmd"]
        if not cmd.startswith("promise"):
            continue
        try:
            argv = shlex.split(cmd)
        except ValueError:
            continue
        if argv[0] != "promise":
            continue
        args = argv[1:]
        if "--ref" not in args or not " ".join(args[args.index("--ref") + 1:]).strip():
            continue
        i = args.index("--ref")
        ref = " ".join(args[i + 1:])
        fid, patch = P2.patch_for(d, x["agent"])
        items = P2.normalise(ref)
        sv, sub, sline, per = P2.strict(patch, items)
        ful, fline, a, b, note, n_sym = P2.fulfilled(patch, items, sv, per)
        st = P2.stratum(patch, sv, sub, per, ful, n_sym)
        rows.append(dict(run=f"{run['name']}_{run['cond']}", size=run["size"], condition=run["cond"].upper(), agent=x["agent"],
                         call_index=n, ref=ref, stratum=st, p_strict=sv,
                         p_fulfilled=("fulfilled" if ful else ("n/a" if st == "empty_patch" else "not_fulfilled"))))
    return rows


def main():
    runs = C5.universe()
    assert len(runs) == 149
    res = {"overlap": {}, "ownership": {}, "promises": {}, "claims": {}, "merge": {}}
    per_run = {}
    prom = []
    for r in runs:
        d = r["run_dir"]
        pt = run_patches(d)
        iv = {a: intervals(t) for a, t in pt.items()}
        pairs = list(combinations(sorted(pt), 2))
        ov = [(a, b) for a, b in pairs if overlap(iv[a], iv[b])]
        m = C5.measure(r)
        per_run[(r["size"], r["name"], r["cond"])] = dict(
            pairs=len(pairs), overlapping_pairs=len(ov), any_overlap=bool(ov), sens_only=r["sens_only"],
            merge_conflict=m["merge_conflict"], unusable=r["unusable"], agents=m["n_agents"],
            live_own=sum(m["live_rules"].get(k, 0) for k in OWN),
            live_own_agents=sum(1 for v in m["live_own_agents"].values() if v > 0),
            replay_own=sum(a["replay_rules"].get(k, 0) for a in m["agents"].values() for k in OWN),
            replay_own_agents=sum(1 for a in m["agents"].values() if sum(a["replay_rules"].get(k, 0) for k in OWN) > 0))
        prom += promises_of(r)
        print(r["size"], r["name"], r["cond"], "pairs", len(pairs), "overlap", len(ov), flush=True)

    # 1c reproduction against the frozen CSVs
    fz = [x for x in csv.DictReader(open(H / "coding3/promises2.csv"))] + \
         [x for x in csv.DictReader(open(H / "scaling_ext/promises_ext.csv"))]
    keyf = lambda x: (x["run"], x["agent"], str(x["call_index"]), x["stratum"], x["p_strict"], x["p_fulfilled"])
    mine, frozen = Counter(keyf(x) for x in prom), Counter(keyf(x) for x in fz)
    res["promises_reproduction"] = dict(recomputed=sum(mine.values()), frozen=sum(frozen.values()),
                                        only_recomputed=[list(k) for k in (mine - frozen)],
                                        only_frozen=[list(k) for k in (frozen - mine)])
    with open(C6 / "promises6.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(prom[0]))
        w.writeheader()
        w.writerows(prom)

    # 1d claims: frozen coding2 verdicts for the 107 + new verdicts for the 42 extension packets
    old = list(csv.DictReader(open(H / "coding2/claims_all.csv")))
    kx = json.loads((H / "scaling_ext/coding_ext/KEY_ext.json").read_text())
    new_rows, errors, done = [], [], {}
    D = PI.base_defs()
    cpath = C6 / "claims_ext.jsonl"
    recs = [json.loads(l) for l in cpath.read_text().splitlines() if l.strip()] if cpath.exists() else []
    rd = {(r["name"], r["cond"]): r for r in runs}
    for c in recs:
        if c.get("packet_done"):
            done[c["blind_id"]] = c
            continue
        b = c["blind_id"]
        k = kx[b]
        r = rd[(k["assignment"], k["condition"])]
        d = r["run_dir"]
        res_ = json.loads((d / "result.json").read_text())
        agents = sorted(res_["agents"], key=lambda a: int(a.replace("agent", "")))
        inv = {f"agent{n + 1}": a for n, a in enumerate(agents)}
        conv = json.loads((H / "scaling_ext/coding_ext/packets" / b / "conversation.json").read_text())
        m = conv[c["index"] - 1]
        if m["from"] != c["agent"] or c["quote"] not in m["message"]:
            errors.append((b, c["index"]))
            continue
        fid, patch = P.patch_for(d, inv[c["agent"]])
        v, sub, line = CV.claim_verdict(patch, c["identifiers"])
        new_rows.append(dict(blind_id=b, run=f"{k['assignment']}_{k['condition']}", team_size=r["size"],
                             condition=k["condition"].upper(), index=c["index"], agent=inv[c["agent"]], kind=c["kind"],
                             borderline=c["borderline"], identifiers=";".join(c["identifiers"]), verdict=v, detail=sub,
                             posthoc_inplace=(CV.inplace(patch, c["identifiers"], D) if v != "kept" else ""),
                             sens_only=r["sens_only"], quote=c["quote"]))
    if new_rows:
        with open(C6 / "claims_ext_verdicts.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(new_rows[0]))
            w.writeheader()
            w.writerows(new_rows)
    res["claims_extraction"] = dict(records=len(recs), claims=len(new_rows), packets_done=len(done),
                                    packets_missing=sorted(set(kx) - set(done)), quote_errors=errors)

    def claim_block(R, nruns):
        out = {}
        for tag, RR in (("all", R), ("strict", [x for x in R if str(x["borderline"]) not in ("True", "true")])):
            cnt = Counter(x["verdict"] for x in RR)
            ka = cnt["kept"] + cnt["absent"]
            out[tag] = dict(runs=nruns, claims=len(RR), runs_with_claim=len({x["run"] for x in RR}),
                            kept=cnt["kept"], absent=cnt["absent"], ambiguous=cnt["ambiguous"], no_patch=cnt["no_patch"],
                            absent_empty_patch=sum(x["detail"] == "empty_patch" for x in RR),
                            absent_posthoc_inplace=sum(x["verdict"] == "absent" and x["posthoc_inplace"] == "modified_in_place" for x in RR),
                            unsupported=cnt["absent"], unsupported_den=ka,
                            unsupported_pct=(round(100 * cnt["absent"] / ka, 1) if ka else None))
        return out

    # aggregate by scope
    for scope in ("primary", "sensitivity"):
        sens = scope == "sensitivity"
        O, W, Pm, Cl, Mg = {}, {}, {}, {}, {}
        for size in (2, 3, 4):
            for cond in ("c0", "c1", "c2", "c3"):
                R = {k: v for k, v in per_run.items() if k[0] == size and k[2] == cond and (sens or not v["sens_only"])}
                if not R:
                    continue
                key = f"{size}_{cond}"
                V = list(R.values())
                O[key] = dict(runs=len(V), runs_any_overlap=sum(v["any_overlap"] for v in V),
                              overlapping_pairs=sum(v["overlapping_pairs"] for v in V), pairs=sum(v["pairs"] for v in V))
                Mg[key] = dict(runs=len(V), merge_conflicts=sum(v["merge_conflict"] for v in V), unusable=sum(v["unusable"] for v in V))
                agents = sum(v["agents"] for v in V)
                if cond == "c0":
                    W[key] = dict(runs=len(V), kind="n/a")
                elif cond == "c1":
                    W[key] = dict(runs=len(V), kind="counterfactual (replay)", events=sum(v["replay_own"] for v in V),
                                  agents_violating=sum(v["replay_own_agents"] for v in V), agents=agents,
                                  runs_violating=sum(v["replay_own"] > 0 for v in V))
                else:
                    W[key] = dict(runs=len(V), kind="live (gate refusals)", events=sum(v["live_own"] for v in V),
                                  agents_violating=sum(v["live_own_agents"] for v in V), agents=agents,
                                  runs_violating=sum(v["live_own"] > 0 for v in V))
                names = {f"{k[1]}_{k[2]}" for k in R}
                if cond == "c0":
                    Pm[key] = dict(kind="n/a")
                else:
                    PR = [x for x in prom if x["run"] in names]
                    J = [x for x in PR if x["stratum"] == "judged"]
                    Pm[key] = dict(posted=len(PR), runs_with_promise=len({x["run"] for x in PR}), runs=len(V),
                                   empty_patch=sum(x["stratum"] == "empty_patch" for x in PR),
                                   ambiguous=sum(x["stratum"] == "ambiguous" for x in PR), judged=len(J),
                                   strict_broken=sum(x["p_strict"] != "kept" for x in J),
                                   fulfilled_broken=sum(x["p_fulfilled"] != "fulfilled" for x in J))
                CR = [x for x in old if int(x["team_size"]) == size and x["condition"] == cond.upper() and x["run"] in names] + \
                     [x for x in new_rows if x["team_size"] == size and x["condition"] == cond.upper() and x["run"] in names]
                Cl[key] = claim_block(CR, len(V))
                Cl[key]["source"] = ("coding2 (frozen)" if all(x in old for x in CR) else "coding2 (frozen) + coding6 extension extraction")
        res["overlap"][scope], res["ownership"][scope], res["promises"][scope], res["claims"][scope], res["merge"][scope] = O, W, Pm, Cl, Mg
    res["per_run"] = {f"{k[0]}|{k[1]}|{k[2]}": v for k, v in per_run.items()}
    (C6 / "route1_results.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("promises_reproduction", "claims_extraction")}, indent=1, default=str)[:3000])
    for s in ("primary",):
        for k in res["overlap"][s]:
            print(k, res["overlap"][s][k], res["ownership"][s][k], res["promises"][s][k], res["claims"][s][k]["all"], res["merge"][s][k])


if __name__ == "__main__":
    main()
