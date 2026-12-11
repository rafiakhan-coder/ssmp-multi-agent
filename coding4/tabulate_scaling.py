#!/usr/bin/env python3
"""tabulate_scaling.py - every coordination measure for team sizes 3 and 4, plus the team-size-2 checks.

Tabulation only: no agent, no model call, no run. Read-only on every frozen directory. The only outputs
are coding4/scaling_measures.json. Run with:  .venv/bin/python -B coding4/tabulate_scaling.py

The gate replay builds SSMP stores whose flush() writes to $SSMP_METRICS_DIR. analyse_scale.py already
redirects that to a fresh temp directory on import; TMPDIR is pointed at the session scratchpad first, so
nothing is written under ~/thesis.
"""
import os, sys, json, csv, pathlib, tempfile
from collections import Counter, defaultdict

H = pathlib.Path.home() / "thesis"
OUT = H / "coding4"
sys.dont_write_bytecode = True
sys.path.insert(0, str(H))
import analyse_scale as AS                      # noqa: E402  (replay, metrics_of; redirects SSMP_METRICS_DIR)
from coopmetrics import messages_from, repeats  # noqa: E402  (frozen repetition definition)
assert H.as_posix() not in os.environ["SSMP_METRICS_DIR"], os.environ["SSMP_METRICS_DIR"]

TS = {"two_agent_frozen": 2, "c3_two_agent": 2, "scale_3": 3, "scale_4": 4}
OWN = ("R3", "R3-overwrite")


def labels():
    key = json.loads((H / "coding/KEY.json").read_text())
    L = [json.loads(l) for l in (H / "coding/labels.jsonl").read_text().splitlines() if l.strip()]
    assert len(L) == len(key) == 107 and {x["blind_id"] for x in L} == set(key)
    out = defaultdict(list)
    for x in L:
        k = key[x["blind_id"]]
        out[(TS[k["arm"]], k["condition"].upper())].append(dict(x, assignment=k["assignment"]))
    return out


def group_a(rows):
    cf = [r for r in rows if r["gate"] == "coordination_failure"]
    cause = Counter(r["cause"] for r in cf)
    prim = Counter(r["primary_symptom"] for r in cf)
    sec = Counter(s for r in rows for s in r["secondary_symptoms"])
    anys = lambda s: sum(1 for r in rows if r["primary_symptom"] == s or s in r["secondary_symptoms"])
    return dict(n=len(rows), coordination_failures=len(cf),
                expectation=cause["expectation"], communication=cause["communication"], commitment=cause["commitment"],
                work_overlap=prim["work_overlap"], unverifiable_claims=prim["unverifiable_claims"],
                unresponsiveness=prim["unresponsiveness"],
                work_overlap_any=anys("work_overlap"), unverifiable_claims_any=anys("unverifiable_claims"),
                unresponsiveness_any=anys("unresponsiveness"),
                low_confidence=sum(r["confidence"] == "low" for r in rows),
                cf_runs=sorted(r["assignment"] for r in cf))


def group_b(size, cond, recs):
    conflicts = msgs = reps = 0
    consulted = 0
    live = Counter()
    replay = Counter()
    replay_runs = 0
    for rec in recs:
        d = pathlib.Path(rec["run_dir"])
        e = json.loads((d / "eval_n.json").read_text())
        conflicts += e["merge"]["status"] == "conflicts"
        conv = d / "conversation.json"
        if conv.exists():
            m = messages_from(json.loads(conv.read_text()))
            msgs += len(m)
            reps += repeats(m)
        if cond == "C0":
            continue
        md = AS.metrics_of(rec) or {}
        consulted += len(set(md.get("agents_that_consulted") or []))
        for b in md.get("blocked_detail") or []:
            live[b.get("rule", "R?")] += 1
        r = AS.replay(d, full=True)
        if r is not None:
            replay_runs += 1
            replay.update(r["rules"])
    res = dict(runs=len(recs), merge_conflicts=conflicts, messages=msgs, repeated=reps,
               repetition_pct=round(100.0 * reps / max(1, msgs), 1))
    if cond != "C0":
        res.update(consulted=consulted, agent_slots=size * len(recs),
                   live_refusals=dict(live), live_total=sum(live.values()),
                   live_ownership=sum(live[k] for k in OWN),
                   replay_refusals=dict(replay), replay_runs=replay_runs,
                   replay_ownership=sum(replay[k] for k in OWN))
    return res


def group_c(size, cond):
    arm = f"scale_{size}"
    R = [r for r in csv.DictReader(open(H / "coding3/promises2.csv")) if r["arm"] == arm and r["condition"] == cond]
    J = [r for r in R if r["stratum"] == "judged"]
    sk = sum(r["p_strict"] == "kept" for r in J)
    fk = sum(r["p_fulfilled"] == "fulfilled" for r in J)
    return dict(posted=len(R), empty_patch=sum(r["stratum"] == "empty_patch" for r in R),
                ambiguous=sum(r["stratum"] == "ambiguous" for r in R), judged=len(J),
                strict_broken=len(J) - sk, fulfilled_broken=len(J) - fk,
                runs_with_promise=len({r["run"] for r in R}))


def main():
    L = labels()
    prog = [json.loads(l) for l in (H / "progress.jsonl").read_text().splitlines() if l.strip()]
    complete = {(r["name"], r["condition"]): r for r in prog if r.get("status") == "complete"}
    key = json.loads((H / "coding/KEY.json").read_text())
    res = {"counts": {}, "A": {}, "B": {}, "C": {}}

    # check 1: totals
    per_size = Counter(TS[v["arm"]] for v in key.values())
    res["counts"] = {str(k): v for k, v in sorted(per_size.items())}
    res["counts"]["total"] = sum(per_size.values())

    # check 2: team-size-2 reproduction
    res["ts2_check"] = {c: group_a(L[(2, c)]) for c in ("C0", "C1", "C2", "C3")}

    for size in (3, 4):
        for cond in ("C0", "C1", "C2"):
            k = f"ts{size}_{cond}"
            res["A"][k] = group_a(L[(size, cond)])
            names = sorted(v["assignment"] for v in key.values() if v["arm"] == f"scale_{size}" and v["condition"] == cond.lower())
            recs = [complete[(n, cond.lower())] for n in names]
            res["B"][k] = group_b(size, cond, recs)
            if cond != "C0":
                res["C"][k] = group_c(size, cond)
            print(k, "A", res["A"][k], "\n   B", res["B"][k], "\n   C", res["C"].get(k), flush=True)

    # stored values to check the recomputation against
    sr = json.loads((H / "scaling_results.json").read_text())["team_sizes"]
    chk = []
    for size in (3, 4):
        co = sr[str(size)]["coordination"]
        for cond in ("C0", "C1", "C2"):
            b, s = res["B"][f"ts{size}_{cond}"], co[cond.lower()]
            pairs = [("merge_conflicts", b["merge_conflicts"], s["merge_conflicts"]),
                     ("messages", b["messages"], s["messages"]),
                     ("repeated", b["repeated"], s["repeated_messages"])]
            if cond != "C0":
                pairs += [("consulted", b["consulted"], s["consulted_agents"]),
                          ("replay", b["replay_refusals"], s.get("replay_refusals"))]
            if cond == "C2":
                pairs += [("live", b["live_refusals"], s["c2_refusals"])]
            for name, mine, stored in pairs:
                chk.append(dict(ts=size, cond=cond, measure=name, recomputed=mine, stored=stored, match=mine == stored))
    res["stored_check"] = chk
    (OUT / "scaling_measures.json").write_text(json.dumps(res, indent=1, default=str))
    print("\nstored-value check:", sum(c["match"] for c in chk), "of", len(chk), "match")
    for c in chk:
        if not c["match"]:
            print("  MISMATCH", c)
    print("counts", res["counts"])
    print("ts2 CF:", {c: v["coordination_failures"] for c, v in res["ts2_check"].items()})


if __name__ == "__main__":
    main()
