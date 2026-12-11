#!/usr/bin/env python3
"""analysis6.py - Routes 2 and 3: packet lengths (R3), blinding leak, labels FULL vs STRIPPED (R2), agreement with the
earlier passes (R4), paired C0 vs C2 tests on coordination failure (R5). All tests exploratory.

Test choices, fixed in this script before any label was read:
  * analyse.mcnemar_exact on assignments paired across C0 and C2; the TWO-SIDED p is the headline because no direction
    is predicted (PREDICTIONS.md); the one-sided p (C2 fewer) is printed beside it; alpha = analyse.ALPHA.
  * Holm (analyse.holm) across the four primary tests of each packet version: team size 2, 3, 4 (s4_01-08),
    pooled 3+4 (primary). Sensitivity: size 4 and pooled with s4_01-17, Holm recomputed.
  * Cohen's kappa (unweighted) for agreement.
Writes coding6/analysis6_results.json.
"""
import json, sys, pathlib
from collections import Counter, defaultdict

H = pathlib.Path.home() / "thesis"
C6 = H / "coding6"
sys.dont_write_bytecode = True
sys.path.insert(0, str(H))
sys.path.insert(0, str(H / "coding4"))
import analyse as AN               # noqa: E402
import tabulate_scaling as TS      # noqa: E402

PRIMARY_4 = {f"s4_{i:02d}" for i in range(1, 9)}
CAUSES = ("expectation", "communication", "commitment")
SYMS = ("work_overlap", "divergent_architecture", "repetition", "unresponsiveness", "unverifiable_claims",
        "broken_commitment", "dependency_access", "placeholder_misuse", "parameter_flow", "timing_dependency")


def jl(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def kappa(a, b):
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return None if pe == 1 else (po - pe) / (1 - pe)


def in_scope(k, sens):
    return sens or not (k["size"] == 4 and k["assignment"] not in PRIMARY_4)


def main():
    key = json.loads((C6 / "KEY6.json").read_text())
    stats = json.loads((C6 / "packet_stats.json").read_text())["packets"]
    labs = {x["blind_id"]: x for x in jl(C6 / "labels6.jsonl")}
    res = {"labels": len(labs), "packets": len(key), "missing_labels": sorted(set(key) - set(labs))}
    dup = [b for b, n in Counter(x["blind_id"] for x in jl(C6 / "labels6.jsonl")).items() if n > 1]
    res["duplicate_labels"] = dup

    # ---- R3 lengths and leak
    R3, LEAK = {}, {}
    for scope in ("primary", "sensitivity"):
        sens = scope == "sensitivity"
        g = defaultdict(list)
        for b, k in key.items():
            if in_scope(k, sens):
                g[(k["size"], k["condition"], k["version"])].append(b)
        out, lk = {}, {}
        for (s, c, v), B in sorted(g.items()):
            out[f"{s}_{c}_{v}"] = dict(runs=len(B), words=sum(stats[b]["words"] for b in B),
                                       conv_words=sum(stats[b]["conv_words"] for b in B),
                                       words_per_run=sum(stats[b]["words"] for b in B) / len(B))
            lk[f"{s}_{c}_{v}"] = dict(packets=len(B), any=sum(any(stats[b]["leak"].values()) for b in B),
                                      by_term={t: sum(stats[b]["leak"][t] for b in B) for t in stats[B[0]]["leak"]})
        for s in (2, 3, 4):
            for v in ("FULL", "STRIPPED"):
                a, c = out.get(f"{s}_c0_{v}"), out.get(f"{s}_c2_{v}")
                out[f"ratio_{s}_{v}"] = c["words_per_run"] / a["words_per_run"]
        R3[scope], LEAK[scope] = out, lk
    res["R3"], res["leak"] = R3, LEAK

    # ---- R2 labels by size, condition, version
    R2 = {}
    for scope in ("primary", "sensitivity"):
        sens = scope == "sensitivity"
        g = defaultdict(list)
        for b, k in key.items():
            if in_scope(k, sens) and b in labs:
                g[(k["size"], k["condition"].upper(), k["version"])].append(dict(labs[b], assignment=k["assignment"]))
        out = {}
        for (s, c, v), L in sorted(g.items()):
            A = TS.group_a(L)
            cf = [x for x in L if x["gate"] == "coordination_failure"]
            A["any_symptom"] = {sy: sum(1 for x in cf if x["primary_symptom"] == sy or sy in x["secondary_symptoms"]) for sy in SYMS}
            A["primary_symptom_all"] = dict(Counter(x["primary_symptom"] for x in cf))
            A["gates"] = dict(Counter(x["gate"] for x in L))
            A["low_conf_cf"] = sum(x["confidence"] == "low" for x in cf)
            out[f"{s}_{c}_{v}"] = A
        R2[scope] = out
    res["R2"] = R2

    # ---- R5 paired tests C0 vs C2 on coordination failure
    def cf_of(size_set, cond, ver, sens):
        o = {}
        for b, k in key.items():
            if k["size"] in size_set and k["condition"] == cond and k["version"] == ver and in_scope(k, sens) and b in labs:
                o[(k["size"], k["assignment"])] = int(labs[b]["gate"] == "coordination_failure")
        return o

    R5 = {}
    for scope in ("primary", "sensitivity"):
        sens = scope == "sensitivity"
        for ver in ("FULL", "STRIPPED"):
            tests, pv = {}, {}
            for lab, ss in (("ts2", {2}), ("ts3", {3}), ("ts4", {4}), ("pooled_3_4", {3, 4})):
                a, c = cf_of(ss, "c0", ver, sens), cf_of(ss, "c2", ver, sens)
                rows = {f"{x[0]}|{x[1]}": {"c0": a[x], "c2": c[x]} for x in sorted(set(a) & set(c))}
                b_, c_, bn, cn = AN.discordant(rows, "c0", "c2")
                n_, one, two = AN.mcnemar_exact(b_, c_)
                k = len(rows)
                p0 = sum(v["c0"] for v in rows.values()) / k
                p2 = sum(v["c2"] for v in rows.values()) / k
                lo, hi = AN.bootstrap_h(rows, "c0", "c2")
                tests[lab] = dict(pairs=k, cf_c0=sum(v["c0"] for v in rows.values()), cf_c2=sum(v["c2"] for v in rows.values()),
                                  b_c2_fewer=b_, c_c2_more=c_, two_sided_p=two, one_sided_p=one,
                                  cohens_h=AN.cohens_h(p0, p2), ci=[lo, hi], gap=sum(v["c2"] for v in rows.values()) - sum(v["c0"] for v in rows.values()))
                pv[lab] = two
            adj = AN.holm(pv)
            for lab in tests:
                tests[lab]["holm_two_sided"] = adj[lab]
                tests[lab]["reject"] = adj[lab] < AN.ALPHA
            R5[f"{scope}_{ver}"] = tests
    res["R5"] = R5

    # ---- R4 agreement with the earlier passes; and FULL vs STRIPPED
    k1 = json.loads((H / "coding/KEY.json").read_text())
    kx = json.loads((H / "scaling_ext/coding_ext/KEY_ext.json").read_text())
    early = {}
    for x in jl(H / "coding/labels.jsonl"):
        early[x["blind_id"]] = x
    for x in jl(H / "scaling_ext/labels_ext.jsonl"):
        early[x["blind_id"]] = x
    pairs = defaultdict(list)
    fs = {}
    for b, k in key.items():
        if b not in labs:
            continue
        fs.setdefault((k["assignment"], k["condition"]), {})[k["version"]] = labs[b]
        if k["version"] == "FULL":
            pairs[k["earlier_pass"]].append((early[k["earlier_id"]], labs[b], k))
    R4 = {}
    for tag, P in list(pairs.items()) + [("all_149", [p for v in pairs.values() for p in v])]:
        g_old = [p[0]["gate"] for p in P]
        g_new = [p[1]["gate"] for p in P]
        cf_old = [int(x == "coordination_failure") for x in g_old]
        cf_new = [int(x == "coordination_failure") for x in g_new]
        both = [p for p in P if p[0]["gate"] == p[1]["gate"] == "coordination_failure"]
        R4[tag] = dict(runs=len(P), gate_agree=sum(a == b for a, b in zip(g_old, g_new)), gate_kappa=kappa(g_old, g_new),
                       cf_old=sum(cf_old), cf_new=sum(cf_new), cf_agree=sum(a == b for a, b in zip(cf_old, cf_new)),
                       cf_kappa=kappa(cf_old, cf_new), cf_old_only=sum(a == 1 and b == 0 for a, b in zip(cf_old, cf_new)),
                       cf_new_only=sum(a == 0 and b == 1 for a, b in zip(cf_old, cf_new)), both_cf=len(both),
                       cause_agree_among_both=sum(p[0]["cause"] == p[1]["cause"] for p in both),
                       transitions=dict(Counter(f"{a}->{b}" for a, b in zip(g_old, g_new))))
    FS = [(v["FULL"], v["STRIPPED"]) for v in fs.values() if "FULL" in v and "STRIPPED" in v]
    a = [int(x[0]["gate"] == "coordination_failure") for x in FS]
    b = [int(x[1]["gate"] == "coordination_failure") for x in FS]
    R4["full_vs_stripped"] = dict(runs=len(FS), cf_full=sum(a), cf_stripped=sum(b), agree=sum(x == y for x, y in zip(a, b)),
                                  kappa=kappa(a, b), full_only=sum(x == 1 and y == 0 for x, y in zip(a, b)),
                                  stripped_only=sum(x == 0 and y == 1 for x, y in zip(a, b)))
    res["R4"] = R4
    (C6 / "analysis6_results.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("labels", "packets", "missing_labels", "duplicate_labels")}, default=str))


if __name__ == "__main__":
    main()
