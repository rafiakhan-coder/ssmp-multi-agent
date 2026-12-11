#!/usr/bin/env python3
"""compute.py - the four post-hoc analyses fixed in coding5/DECLARATION.md and OPERATIONAL_DEFINITIONS.md.

Tabulation and testing over existing records only: no agent, no model call, no run. Read-only on every
frozen directory; the only output is coding5/results.json. Run with:
    TMPDIR=<scratch> .venv/bin/python -B coding5/compute.py

analyse_scale redirects SSMP_METRICS_DIR to a fresh temp dir on import, so the replay stores never write
under ~/thesis.
"""
import os, sys, json, pathlib
from collections import Counter, defaultdict

H = pathlib.Path.home() / "thesis"
OUT = H / "coding5"
sys.dont_write_bytecode = True
sys.path.insert(0, str(H))
sys.path.insert(0, str(H / "coding4"))
sys.argv = [sys.argv[0], "--c3"]                 # score_assignment includes C3 only when --c3 is in argv
import analyse_scale as AS                       # noqa: E402  (redirects SSMP_METRICS_DIR first)
import analyse as AN                             # noqa: E402
import score_assignment as SA                    # noqa: E402
import tabulate_scaling as TS                    # noqa: E402
from coopmetrics import messages_from, repeats   # noqa: E402
S = AS.S
assert H.as_posix() not in os.environ["SSMP_METRICS_DIR"], os.environ["SSMP_METRICS_DIR"]

OWN = ("R3", "R3-overwrite")
PRIMARY_4 = {f"s4_{i:02d}" for i in range(1, 9)}


def jl(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


# ------------------------------------------------------------------ run universe

def universe():
    runs = []
    for i in range(1, 18):
        A = f"a{i:02d}"
        feats, res = SA.score(A)
        spec = json.load(open(H / f"subset_{A}.json"))[0]
        leaf = "f" + "_f".join(str(x) for x in feats)
        ftag = "_".join(str(x) for x in feats)
        for c in ("c0", "c1", "c2", "c3"):
            lr, mr = SA.ROOTS.get(c, (H / "logs", H / "ssmp_metrics"))
            base = lr / f"{A}_{c}" / "coop" / "pallets_jinja_task" / str(spec["task"]) / leaf
            assert res[c] is not None, (A, c)
            m = mr / f"{A}_{c}_{spec['task']}_{ftag}.json"
            runs.append(dict(size=2, name=A, cond=c, run_dir=base, metrics=(m if m.exists() else None),
                             eval=base / "eval.json", unusable=res[c]["unusable"], src="frozen", sens_only=False))
    old = {(r["name"], r["condition"]): r for r in jl(H / "progress.jsonl") if r.get("status") == "complete"}
    new = {(r["name"], r["condition"]): r for r in jl(H / "scaling_ext/progress_ext_scored.jsonl")
           if r.get("status") == "complete"}
    key = json.loads((H / "coding/KEY.json").read_text())
    in_key = {(v["assignment"], v["condition"]) for v in key.values() if v["arm"].startswith("scale_")}
    for src, D in (("frozen", old), ("ext", new)):
        for (n, c), r in sorted(D.items()):
            if src == "frozen" and (n, c) not in in_key:
                continue
            m = r.get("metrics_file")
            runs.append(dict(size=r["team_size"], name=n, cond=c, run_dir=pathlib.Path(r["run_dir"]),
                             metrics=(pathlib.Path(m) if m and pathlib.Path(m).exists() else None),
                             eval=pathlib.Path(r["run_dir"]) / "eval_n.json",
                             unusable=bool(r["merged_tree_unusable"]), src=src,
                             sens_only=(r["team_size"] == 4 and n not in PRIMARY_4)))
    return runs


def labels():
    lab = {}
    key = json.loads((H / "coding/KEY.json").read_text())
    for x in jl(H / "coding/labels.jsonl"):
        k = key[x["blind_id"]]
        lab[(k["assignment"], k["condition"])] = dict(x, assignment=k["assignment"])
    kx = json.loads((H / "scaling_ext/coding_ext/KEY_ext.json").read_text())
    for x in jl(H / "scaling_ext/labels_ext.jsonl"):
        k = kx[x["blind_id"]]
        lab[(k["assignment"], k["condition"])] = dict(x, assignment=k["assignment"])
    return lab


# ------------------------------------------------------------------ per-run measurement

def replay_agents(base):
    """The analyse_scale.replay loop (enforced store, full timelines), recording per agent:
    consulted-before-first-edit, first edit, any ssmp command, and the replayed refusals by rule."""
    tl = AS.agent_timelines(base)
    tl.sort(key=lambda x: x[0])
    S.reset_shared_store()
    store = S.get_shared_store("enforced")
    noop = lambda _c: ""
    per = defaultdict(lambda: dict(first_edit=None, consulted_before=None, ssmp_cmds=0, rules=Counter()))
    for ts, agent, cmd in tl:
        a = per[agent]
        for m in S.SSMP_CALL.finditer(cmd):
            a["ssmp_cmds"] += 1
            rest = m.group(1) if m.lastindex else m.group("rest")
            try: S.handle_ssmp(store, agent, rest, noop)
            except Exception: pass
        residual = S.strip_ssmp(cmd)
        if not residual.strip(): continue
        if a["first_edit"] is None and S.looks_like_write(residual):
            a["first_edit"] = ts
            a["consulted_before"] = agent in store.consulted
        try: refusal = S.SSMPGate(store, agent).check(residual)
        except Exception: refusal = None
        if refusal:
            a["rules"][AS.rule_of(refusal)] += 1
    out = {}
    for ag, a in per.items():
        ever = ag in store.consulted
        out[ag] = dict(edited=a["first_edit"] is not None, consulted_ever=ever, ssmp_cmds=a["ssmp_cmds"],
                       compliant=(a["consulted_before"] if a["first_edit"] is not None else ever),
                       replay_rules=dict(a["rules"]))
    return out, len(tl)


def measure(run):
    d = run["run_dir"]
    res = json.loads((d / "result.json").read_text())
    agents = {aid: v["feature_id"] for aid, v in res["agents"].items()}
    rep, ncmd = replay_agents(d)
    md = json.loads(run["metrics"].read_text()) if run["metrics"] else {}
    live = Counter()
    live_agents = Counter()
    for b in md.get("blocked_detail") or []:
        live[b.get("rule", "R?")] += 1
        if b.get("rule") in OWN:
            live_agents[b.get("agent")] += 1
    per_agent = {}
    for aid, f in agents.items():
        r = rep.get(aid, dict(edited=False, consulted_ever=False, ssmp_cmds=0, compliant=False, replay_rules={}))
        per_agent[aid] = dict(feature=f, **r)
    e = json.loads(run["eval"].read_text())
    conv = d / "conversation.json"
    msgs = messages_from(json.loads(conv.read_text())) if conv.exists() else []
    n = len(agents)
    return dict(agents=per_agent, n_agents=n, pairs=n * (n - 1) // 2, commands=ncmd,
                stored_consulted=sorted(set(md.get("agents_that_consulted") or [])) if md else None,
                live_rules=dict(live), live_own_agents=dict(live_agents),
                merge_conflict=e["merge"]["status"] == "conflicts",
                messages=len(msgs), words=sum(len(t.split()) for _, t in msgs), repeated=repeats(msgs),
                has_conversation=conv.exists())


# ------------------------------------------------------------------ tests

def paired_test(rows, comp, treat):
    b, c, bn, cn = AN.discordant(rows, comp, treat)
    n_, one, two = AN.mcnemar_exact(b, c)
    k = len(rows)
    pc = sum(v[comp] for v in rows.values()) / k
    pt = sum(v[treat] for v in rows.values()) / k
    lo, hi = AN.bootstrap_h(rows, comp, treat)
    return dict(pairs=k, b_favour_treat=b, c_favour_comp=c, bad_comp=sum(v[comp] for v in rows.values()),
                bad_treat=sum(v[treat] for v in rows.values()), one_sided_p=one, two_sided_p=two,
                cohens_h=AN.cohens_h(pc, pt), ci=[lo, hi])


def sel(runs, size, cond, sens):
    return [r for r in runs if r["size"] == size and r["cond"] == cond and (sens or not r["sens_only"])]


def main():
    runs = universe()
    lab = labels()
    for r in runs:
        r["m"] = measure(r)
        print(r["size"], r["name"], r["cond"], "agents", r["m"]["n_agents"],
              "compliant", sum(a["compliant"] for a in r["m"]["agents"].values()), flush=True)

    res = {"universe": Counter(f"{r['size']}_{r['cond']}{'_sensonly' if r['sens_only'] else ''}" for r in runs)}

    # ---------------- Part 1: compliance
    E1 = {}
    for scope in ("primary", "sensitivity"):
        sens = scope == "sensitivity"
        rows_out, pv = {}, {}
        for size in (2, 3, 4):
            for cond in ("c0", "c1", "c2", "c3"):
                R = sel(runs, size, cond, sens)
                if not R:
                    continue
                ag = [a for r in R for a in r["m"]["agents"].values()]
                stored = [len(r["m"]["stored_consulted"]) for r in R if r["m"]["stored_consulted"] is not None]
                rows_out[f"{size}_{cond}"] = dict(
                    runs=len(R), agents=len(ag), compliant=sum(a["compliant"] for a in ag),
                    consulted_ever=sum(a["consulted_ever"] for a in ag), no_edit=sum(not a["edited"] for a in ag),
                    no_edit_consulted=sum((not a["edited"]) and a["consulted_ever"] for a in ag),
                    agents_with_ssmp_cmd=sum(a["ssmp_cmds"] > 0 for a in ag),
                    stored_consulted=(sum(stored) if cond != "c0" else None))
            for comp in ("c0", "c1"):
                A = {(r["name"], f): a for r in sel(runs, size, comp, sens) for _, a in r["m"]["agents"].items()
                     for f in [a["feature"]]}
                B = {(r["name"], f): a for r in sel(runs, size, "c2", sens) for _, a in r["m"]["agents"].items()
                     for f in [a["feature"]]}
                both = sorted(set(A) & set(B))
                rows = {f"{n}|f{f}": {comp: int(not A[(n, f)]["compliant"]), "c2": int(not B[(n, f)]["compliant"])}
                        for n, f in both}
                t = paired_test(rows, comp, "c2")
                t["assignments"] = len({n for n, _ in both})
                t["compliant_comp"] = t["pairs"] - t["bad_comp"]
                t["compliant_c2"] = t["pairs"] - t["bad_treat"]
                rows_out[f"test_{size}_{comp}_vs_c2"] = t
                pv[f"test_{size}_{comp}_vs_c2"] = t["one_sided_p"]
        adj = AN.holm(pv)
        for k, p in adj.items():
            rows_out[k]["holm_p"] = p
            rows_out[k]["reject"] = p < AN.ALPHA
        E1[scope] = rows_out
    res["E1"] = E1

    # ---------------- Part 2: ownership violations
    E2 = {}
    for scope in ("primary", "sensitivity"):
        sens = scope == "sensitivity"
        o = {}
        for size in (2, 3, 4):
            for cond in ("c0", "c1", "c2", "c3"):
                R = sel(runs, size, cond, sens)
                if not R:
                    continue
                if cond == "c0":
                    o[f"{size}_{cond}"] = dict(runs=len(R), kind="n/a")
                    continue
                if cond == "c1":
                    rules = Counter()
                    agents_v = 0
                    for r in R:
                        for a in r["m"]["agents"].values():
                            rules.update(a["replay_rules"])
                            agents_v += sum(a["replay_rules"].get(k, 0) for k in OWN) > 0
                    kind = "counterfactual (replay)"
                else:
                    rules = Counter()
                    agents_v = 0
                    for r in R:
                        rules.update(r["m"]["live_rules"])
                        agents_v += len([x for x, v in r["m"]["live_own_agents"].items() if v > 0])
                    kind = "live (gate refusals)"
                # replay figures for live conditions too, as the fidelity check
                rep = Counter()
                for r in R:
                    for a in r["m"]["agents"].values():
                        rep.update(a["replay_rules"])
                ag_total = sum(r["m"]["n_agents"] for r in R)
                o[f"{size}_{cond}"] = dict(runs=len(R), kind=kind, R3=rules.get("R3", 0),
                                           R3_ow=rules.get("R3-overwrite", 0),
                                           events=sum(rules.get(k, 0) for k in OWN), agents_violating=agents_v,
                                           agents=ag_total, all_rules=dict(rules), replay_rules=dict(rep),
                                           runs_violating=sum(1 for r in R if (
                                               sum(r["m"]["live_rules"].get(k, 0) for k in OWN) if cond != "c1" else
                                               sum(a["replay_rules"].get(k, 0) for a in r["m"]["agents"].values() for k in OWN)) > 0))
        E2[scope] = o
    res["E2"] = E2

    # ---------------- Part 3: exposure and rates; Part 4 pooled
    CAUSES = ("coordination_failures", "expectation", "communication", "commitment",
              "work_overlap", "unverifiable_claims", "unresponsiveness")

    def block(R):
        L = [lab[(r["name"], r["cond"])] for r in R if (r["name"], r["cond"]) in lab]
        A = TS.group_a(L)
        m = [r["m"] for r in R]
        return dict(runs=len(R), labelled=len(L), agents=sum(x["n_agents"] for x in m), pairs=sum(x["pairs"] for x in m),
                    words=sum(x["words"] for x in m), messages=sum(x["messages"] for x in m),
                    repeated=sum(x["repeated"] for x in m), runs_without_conversation=sum(not x["has_conversation"] for x in m),
                    merge_conflicts=sum(x["merge_conflict"] for x in m), unusable=sum(r["unusable"] for r in R),
                    counts={k: A[k] for k in CAUSES}, cf_runs=A["cf_runs"])

    def rates(b):
        return {k: dict(count=v, per_1000_words=(1000 * v / b["words"] if b["words"] else None),
                        per_100_messages=(100 * v / b["messages"] if b["messages"] else None),
                        per_pair=(v / b["pairs"] if b["pairs"] else None)) for k, v in b["counts"].items()}

    E34 = {}
    for scope in ("primary", "sensitivity"):
        sens = scope == "sensitivity"
        o = {}
        for size in (2, 3, 4):
            for cond in ("c0", "c1", "c2", "c3"):
                R = sel(runs, size, cond, sens)
                if R:
                    b = block(R)
                    b["rates"] = rates(b)
                    o[f"{size}_{cond}"] = b
        # pooled scaled arm (3 + 4)
        for cond in ("c0", "c1", "c2"):
            R = sel(runs, 3, cond, sens) + sel(runs, 4, cond, sens)
            b = block(R)
            b["rates"] = rates(b)
            b["assignments"] = sorted({r["name"] for r in R})
            ag = [a for r in R for a in r["m"]["agents"].values()]
            b["compliant"] = sum(a["compliant"] for a in ag)
            b["consulted_ever"] = sum(a["consulted_ever"] for a in ag)
            o[f"pooled_{cond}"] = b
        E34[scope] = o
    res["E3_E4_E5"] = E34

    # pooled H1 and ts2 reproduction of H1 inputs
    H1 = {}
    for scope in ("primary", "sensitivity"):
        sens = scope == "sensitivity"
        u = {}
        for size in (3, 4):
            c0 = {r["name"]: r for r in sel(runs, size, "c0", sens)}
            c2 = {r["name"]: r for r in sel(runs, size, "c2", sens)}
            for n in sorted(set(c0) & set(c2)):
                u[n] = {"c0": int(c0[n]["unusable"]), "c2": int(c2[n]["unusable"])}
        t = paired_test(u, "c0", "c2")
        t["holm_p"] = AN.holm({"pooled": t["one_sided_p"]})["pooled"]
        H1[scope] = t
    c0 = {r["name"]: r for r in sel(runs, 2, "c0", False)}
    c2 = {r["name"]: r for r in sel(runs, 2, "c2", False)}
    H1["ts2_c0_vs_c2_check"] = paired_test({n: {"c0": int(c0[n]["unusable"]), "c2": int(c2[n]["unusable"])} for n in c0}, "c0", "c2")
    res["H1_pooled"] = H1

    # pooled ownership (sum of per-size)
    res["alpha"] = AN.ALPHA
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res["E1"]["primary"], indent=1, default=str)[:6000])


if __name__ == "__main__":
    main()
