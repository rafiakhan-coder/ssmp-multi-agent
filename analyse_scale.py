#!/usr/bin/env python3
"""
analyse_scale.py - analysis of the SSMP scaling arm (team sizes 3 and 4).

Adapted from analyse.py (statistics), coopmetrics.py (message repetition) and
replay_gate.py (counterfactual gate replay). The statistical functions are
IMPORTED from analyse.py unchanged; the message functions are IMPORTED from
coopmetrics.py unchanged; the replay routine is copied from replay_gate.py
(which runs at import time and so cannot be imported) with only its paths
changed to logs_scale/.

Inputs (read-only): scaling_draw.json, progress.jsonl, logs_scale/,
ssmp_metrics_scale/, and, for the quoted two-agent row only, the frozen
outputs ANALYSIS_2026_09_25.txt and gate_replay_c1.csv. Nothing under logs/
or ssmp_metrics/ is read for recomputation, and nothing anywhere is written
except scaling_results.json and SCALING_ANALYSIS.txt.

Every number is computed here at run time. Nothing is hardcoded.
"""

import os
import tempfile

# The replay creates SSMP stores, whose flush() writes to $SSMP_METRICS_DIR
# (default ./ssmp_metrics, i.e. the FROZEN directory). Redirect before import.
os.environ["SSMP_METRICS_DIR"] = tempfile.mkdtemp(prefix="ssmp_replay_")
os.environ.pop("SSMP_RUN_TAG", None)

import csv
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

H = Path.home() / "thesis"
sys.path.insert(0, str(H))

from analyse import (mcnemar_exact, cohens_h, bootstrap_h, holm,  # noqa: E402
                     discordant, BOOTSTRAP, SEED, ALPHA)
from coopmetrics import messages_from, repeats  # noqa: E402
import cooperbench.agents.mini_swe_agent_v2.ssmp as S  # noqa: E402

LOGS = H / "logs_scale"
METRICS = H / "ssmp_metrics_scale"
CONDS = ("c0", "c1", "c2")
MIN_FOR_TEST = 8
OUT_JSON = H / "scaling_results.json"
OUT_TXT = H / "SCALING_ANALYSIS.txt"

_lines = []


def say(s=""):
    _lines.append(s)
    print(s)


# ------------------------------------------------------------ run records

def load_records():
    draw = json.loads((H / "scaling_draw.json").read_text())
    entries = {e["name"]: e for e in draw["assignments"]}
    prog = [json.loads(l) for l in (H / "progress.jsonl").read_text().splitlines() if l.strip()]
    complete = {}
    for r in prog:
        if r.get("status") == "complete":
            complete[(r["name"], r["condition"])] = r
    return draw, entries, prog, complete


def run_dir(rec):
    return Path(rec["run_dir"])


def metrics_of(rec):
    m = rec.get("metrics_file")
    return json.loads(Path(m).read_text()) if m and Path(m).exists() else None


def rate_limit_events(name, cond):
    """One 429 event = one 'raised RateLimitError' retry line in the harness stdout."""
    p = LOGS / f"{name}_{cond}.stdout.txt"
    if not p.exists():
        return 0
    return len(re.findall(r"raised RateLimitError", p.read_text(errors="replace")))


# ------------------------------------------------------------ replay (from replay_gate.py)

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


def _timeline_from_messages(messages, agent):
    """Every command of every action message, in issue order.

    Second deviation from replay_gate.py: its reader keeps only the LAST
    command when one model turn issues several (e.g. `ssmp read` then `ls`),
    so the earlier commands -- often the consultation -- are dropped. Here all
    are kept; commands in one message share its timestamp and are separated by
    a microsecond offset so the sort preserves their order.
    """
    pending = []
    for m in messages or []:
        if not isinstance(m, dict): continue
        ex = m.get("extra")
        if not isinstance(ex, dict): continue
        acts = ex.get("actions")
        if isinstance(acts, list):
            pending.extend(a["command"] for a in acts if isinstance(a, dict) and a.get("command"))
        ts = ex.get("timestamp")
        if ts is not None and pending:
            for i, c in enumerate(pending):
                yield float(ts) + i * 1e-6, agent, c
            pending = []


def _plain_traj_all(tp):
    d = json.loads(tp.read_text())
    return _timeline_from_messages(d.get("messages"), d.get("agent_id") or tp.stem)


def agent_timelines(base):
    """Commands per agent over the WHOLE run.

    Deviation from replay_gate.py, found during this analysis: when an agent's
    context is compacted, `agent<feature>_traj.json` keeps only the messages
    after the last summary. The complete history is in the 'solver' segments of
    `agent<k>_full_traj.json` (k = agent index, agent_id 'agent<k>').
    replay_gate.py skips `_full_traj` files, so it misses every command issued
    before a compaction (typically the agent's opening `ssmp read`). Here the
    full segments are used whenever they exist.
    """
    tl, have_full = [], set()
    for p in sorted(base.glob("agent*_full_traj.json")):
        agent = p.name.replace("_full_traj.json", "")
        d = json.loads(p.read_text())
        segs = [s for s in (d.get("segments") or []) if isinstance(s, dict) and s.get("kind") == "solver"]
        if not segs: continue
        have_full.add(agent)
        for s in segs:
            tl.extend(_timeline_from_messages(s.get("messages"), agent))
    for p in sorted(base.glob("*_traj.json")):
        if "_full_traj" in p.name: continue
        d = json.loads(p.read_text())
        if (d.get("agent_id") or p.stem) in have_full: continue
        tl.extend(_plain_traj_all(p))
    return tl


def replay(base, full=True):
    if full:
        tl = agent_timelines(base)
    else:  # replay_gate.py's original reading, kept for comparison
        trajs = [p for p in sorted(base.glob("*_traj.json")) if "_full_traj" not in p.name]
        tl = []
        for t in trajs: tl.extend(commands_with_time(t))
    if not tl: return None
    tl.sort(key=lambda x: x[0])
    S.reset_shared_store()
    store = S.get_shared_store("enforced")
    noop = lambda _c: ""
    rules = Counter()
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
            rules[rule_of(refusal)] += 1
    return dict(commands=len(tl), rules=rules)


# ------------------------------------------------------------ frozen two-agent row (quoted)

def quote_two_agent():
    t = (H / "ANALYSIS_2026_09_25.txt").read_text()
    rows = re.findall(r"^\s+(a\d+)\s+(\d)\s+(\d)\s+(\d)\s+(\S+) (\S+) (\S+)\s*$", t, re.M)
    k = len(rows)
    usable = {c: sum(1 for r in rows if r[1 + i] == "0") for i, c in enumerate(CONDS)}
    conf = {}
    for c in CONDS:
        m = re.search(rf"^\s+{c.upper()}\s+(\d+) of (\d+)", t, re.M)
        conf[c] = int(m.group(1)) if m else None
    subs_all = {c: sum(1 for r in rows if r[4 + i].split("/")[0] == r[4 + i].split("/")[1])
                for i, c in enumerate(CONDS)}
    pv = {}
    for lab in ("H1", "H2"):
        m = re.search(rf"^\s+{lab}\s+raw p = ([\d.]+)\s+adjusted p = ([\d.]+)", t, re.M)
        pv[lab] = (float(m.group(1)), float(m.group(2))) if m else None
    hh = re.findall(r"Cohen's h\s+:\s+([+-][\d.]+)", t)
    replay = Counter()
    with open(H / "gate_replay_c1.csv") as fh:
        for r in csv.DictReader(fh):
            replay[r["rule"]] += 1
    return {"source": "ANALYSIS_2026_09_25.txt and gate_replay_c1.csv (frozen; quoted, not recomputed)",
            "assignments": k, "usable": usable, "merge_conflicts": conf,
            "all_submitted_runs": subs_all, "holm": pv, "cohens_h": hh,
            "c1_replay_refusals": dict(replay), "c1_replay_total": sum(replay.values())}


# ------------------------------------------------------------ main

def main():
    draw, entries, prog, complete = load_records()
    names_done = sorted({n for (n, c) in complete},
                        key=lambda x: (x[:2], int(x.split("_")[1])))
    full = [n for n in names_done if all((n, c) in complete for c in CONDS)]
    partial = [n for n in names_done if n not in full]
    started = {r["name"] for r in prog if r.get("status") == "started"}
    excluded = [r for r in prog if r.get("status") == "excluded_infrastructure"]
    infra = [r for r in prog if r.get("status") == "infra_failure"]
    interrupted = [r for r in prog if r.get("event") == "interrupted"]
    switches = [r for r in prog if r.get("event") == "model_switch"]

    res = {"generated": dt.datetime.now().isoformat(timespec="seconds"),
           "draw_sha256": (H / "scaling_draw.sha256").read_text().split()[0],
           "team_sizes": {}}

    # ---- what ran
    say("=" * 72)
    say("SSMP SCALING ARM - ANALYSIS (generated by analyse_scale.py)")
    say("=" * 72)
    say(f"draw sha256              : {res['draw_sha256']}")
    starts = [r["start"] for r in prog if r.get("status") == "started"]
    ends = [r["end"] for r in complete.values()]
    t0, t1 = min(starts), max(ends)
    wall = dt.datetime.fromisoformat(t1) - dt.datetime.fromisoformat(t0)
    run_secs = [(dt.datetime.fromisoformat(r["end"]) - dt.datetime.fromisoformat(r["start"])).total_seconds()
                for r in complete.values()]
    models = Counter()
    for r in complete.values():
        rj = run_dir(r) / "result.json"
        models[json.loads(rj.read_text()).get("model") if rj.exists() else r.get("model")] += 1
    n429 = {f"{n}_{c}": rate_limit_events(n, c) for (n, c) in complete}
    res["what_ran"] = {
        "first_start": t0, "last_end": t1, "wall_clock_hours": round(wall.total_seconds() / 3600, 2),
        "runs_complete": len(complete), "assignments_full": full, "assignments_partial": partial,
        "assignments_started_not_complete": sorted(started - set(full)),
        "excluded_infrastructure": excluded, "infra_failures": infra, "interrupted": interrupted,
        "model_switches": switches, "models_from_result_json": dict(models),
        "run_minutes_mean": round(sum(run_secs) / len(run_secs) / 60, 1),
        "run_minutes_min": round(min(run_secs) / 60, 1), "run_minutes_max": round(max(run_secs) / 60, 1),
        "rate_limit_events_per_run": {k: v for k, v in n429.items() if v},
        "rate_limit_events_total": sum(n429.values()),
        "runs_timed_out": [f"{n}_{c}" for (n, c), r in complete.items() if r.get("timed_out")],
        "runs_eval_error": [f"{n}_{c}" for (n, c), r in complete.items() if r.get("eval_error")],
        "runs_attempt2": [f"{n}_{c}" for (n, c), r in complete.items() if r.get("attempt", 1) > 1],
    }
    w = res["what_ran"]
    say(f"first start / last end   : {t0} / {t1}  ({w['wall_clock_hours']} h)")
    say(f"runs complete            : {len(complete)}")
    say(f"run duration, minutes    : mean {w['run_minutes_mean']}, min {w['run_minutes_min']}, max {w['run_minutes_max']}")
    say(f"models (result.json)     : {dict(models)}")
    say(f"model switches           : {len(switches)}")
    say(f"excluded (infrastructure): {len(excluded)}   infra failures: {len(infra)}   interrupted: {len(interrupted)}")
    say(f"runs re-executed (att. 2): {w['runs_attempt2']}")
    say(f"timed out / eval errors  : {w['runs_timed_out']} / {w['runs_eval_error']}")
    say(f"429 events (retried)     : {w['rate_limit_events_total']}  {w['rate_limit_events_per_run']}")
    say(f"assignments incomplete   : {partial or 'none'}")

    for size in (3, 4):
        A = [n for n in full if entries[n]["team_size"] == size]
        T = {"assignments": A, "n": len(A)}
        say("\n" + "=" * 72)
        say(f"TEAM SIZE {size}: {len(A)} assignments complete under C0, C1 and C2")
        say("=" * 72)
        outcome, subs = {}, {}
        say(f"  {'':7s} {'features':14s} {'cp':>3s} {'C0':>3s} {'C1':>3s} {'C2':>3s}   submitters c0/c1/c2   merge c0/c1/c2")
        per = {}
        for a in A:
            outcome[a] = {c: int(bool(complete[(a, c)]["merged_tree_unusable"])) for c in CONDS}
            subs[a] = {}
            for c in CONDS:
                ps = complete[(a, c)]["patch_sizes"]
                subs[a][c] = (sum(1 for v in ps.values() if v > 0), size)
            mg = [complete[(a, c)]["merge_status"] for c in CONDS]
            per[a] = {"features": entries[a]["features"], "conflicting_pairs": entries[a]["conflicting_pairs"],
                      "unusable": outcome[a],
                      "submitters": {c: "%d/%d" % subs[a][c] for c in CONDS},
                      "merge": dict(zip(CONDS, mg)),
                      "components": {c: complete[(a, c)]["unusable_components"] for c in CONDS},
                      "all_passed": {c: complete[(a, c)]["all_passed"] for c in CONDS},
                      "n_passed_features": {c: sum(1 for v in complete[(a, c)]["tests_per_feature"].values() if v["passed"]) for c in CONDS}}
            say(f"  {a:7s} {str(entries[a]['features']):14s} {entries[a]['conflicting_pairs']:>3d} "
                f"{outcome[a]['c0']:>3d} {outcome[a]['c1']:>3d} {outcome[a]['c2']:>3d}   "
                f"{'%d/%d' % subs[a]['c0']} {'%d/%d' % subs[a]['c1']} {'%d/%d' % subs[a]['c2']}            "
                f"{'/'.join(mg)}")
        T["per_assignment"] = per
        T["usable"] = {c: sum(1 - outcome[a][c] for a in A) for c in CONDS}
        T["all_passed"] = {c: sum(1 for a in A if per[a]["all_passed"][c]) for c in CONDS}
        T["unusable_components"] = {c: {k: sum(1 for a in A if per[a]["components"][c][k]) for k in
                                        ("merge_conflict", "import_fail", "empty_patch")} for c in CONDS}
        T["all_submitted_runs"] = {c: sum(1 for a in A if subs[a][c][0] == size) for c in CONDS}
        say(f"\n  usable merged trees      : " + "  ".join(f"{c.upper()} {T['usable'][c]}/{len(A)}" for c in CONDS))
        say(f"  every feature suite pass : " + "  ".join(f"{c.upper()} {T['all_passed'][c]}/{len(A)}" for c in CONDS))
        say(f"  unusable, by component   : {T['unusable_components']}")
        say(f"  runs, every agent nonempty patch: {T['all_submitted_runs']}")

        # ---- inference
        if len(A) < MIN_FOR_TEST:
            T["test"] = None
            say(f"\n  {len(A)} < {MIN_FOR_TEST} complete assignments: NO TEST IS PERFORMED at team size {size}.")
            for lab, comp in (("H1", "c0"), ("H2", "c1")):
                b, c, bn, cn = discordant(outcome, comp, "c2")
                say(f"  discordant (descriptive only) {lab} {comp.upper()} vs C2: favouring C2 {b} {bn}, favouring {comp.upper()} {c} {cn}")
                T[f"discordant_{lab}"] = {"b": b, "c": c, "b_names": bn, "c_names": cn}
        else:
            ps = {}
            T["test"] = {}
            for lab, comp in (("H1", "c0"), ("H2", "c1")):
                b, c, bn, cn = discordant(outcome, comp, "c2")
                n, one, two = mcnemar_exact(b, c)
                k = len(outcome)
                pc = sum(outcome[x][comp] for x in outcome) / k
                pt = sum(outcome[x]["c2"] for x in outcome) / k
                h = cohens_h(pc, pt)
                lo, hi = bootstrap_h(outcome, comp, "c2", BOOTSTRAP, SEED)
                ps[lab] = one
                T["test"][lab] = dict(b=b, c=c, one=one, two=two, h=h, ci=[lo, hi])
                say(f"  {lab}: b={b} c={c} one-sided p={one:.4f} two-sided p={two:.4f} h={h:+.4f} CI [{lo:+.4f},{hi:+.4f}]")
            adj = holm(ps)
            for lab in adj:
                T["test"][lab]["holm"] = adj[lab]
                say(f"  {lab} Holm-adjusted p = {adj[lab]:.4f}  -> {'REJECT H0' if adj[lab] < ALPHA else 'not rejected'}")

        # ---- coordination
        coord = {}
        for c in CONDS:
            cons = none = allc = 0
            refus = Counter()
            calls = 0
            for a in A:
                md = metrics_of(complete[(a, c)])
                ag = set((md or {}).get("agents_that_consulted") or [])
                cons += len(ag)
                allc += int(len(ag) == size)
                none += int(len(ag) == 0)
                calls += (md or {}).get("ssmp_calls") or 0
                if c == "c2":
                    for b in (md or {}).get("blocked_detail") or []:
                        refus[b.get("rule", "R?")] += 1
            conflicts = sum(1 for a in A if complete[(a, c)]["merge_status"] == "conflicts")
            turns = reps = 0
            for a in A:
                conv = run_dir(complete[(a, c)]) / "conversation.json"
                if conv.exists():
                    msgs = messages_from(json.loads(conv.read_text()))
                    turns += len(msgs)
                    reps += repeats(msgs)
            coord[c] = {"consulted_agents": cons if c != "c0" else None,
                        "agent_slots": size * len(A),
                        "assignments_all_consulted": allc if c != "c0" else None,
                        "assignments_none_consulted": none if c != "c0" else None,
                        "ssmp_calls": calls if c != "c0" else None,
                        "merge_conflicts": conflicts,
                        "c2_refusals": dict(refus) if c == "c2" else None,
                        "c2_refusals_total": sum(refus.values()) if c == "c2" else None,
                        "messages": turns, "repeated_messages": reps,
                        "repetition_pct": round(100.0 * reps / max(1, turns), 1)}
        # counterfactual replay: C1 (and C2 as a fidelity check against the gate's own record)
        for c in ("c1", "c2"):
            tot = Counter()
            ok = 0
            tail = Counter()
            for a in A:
                r = replay(run_dir(complete[(a, c)]))
                if r is not None:
                    ok += 1
                    tot.update(r["rules"])
                r2 = replay(run_dir(complete[(a, c)]), full=False)
                if r2 is not None:
                    tail.update(r2["rules"])
            coord[c]["replay_refusals"] = dict(tot)
            coord[c]["replay_total"] = sum(tot.values())
            coord[c]["replay_runs"] = ok
            coord[c]["replay_tail_only_refusals"] = dict(tail)
            coord[c]["replay_tail_only_total"] = sum(tail.values())
        T["coordination"] = coord
        say("\n  coordination measures")
        for c in CONDS:
            x = coord[c]
            say(f"   {c.upper()}: consulted {x['consulted_agents']}/{x['agent_slots']}  all-consulted {x['assignments_all_consulted']}  "
                f"none-consulted {x['assignments_none_consulted']}  ssmp calls {x['ssmp_calls']}  git conflicts {x['merge_conflicts']}/{len(A)}  "
                f"messages {x['messages']} repeats {x['repeated_messages']} ({x['repetition_pct']}%)")
        say(f"   C2 gate refusals (actual)          : {coord['c2']['c2_refusals_total']} {coord['c2']['c2_refusals']}")
        say(f"   C1 counterfactual replay refusals  : {coord['c1']['replay_total']} {coord['c1']['replay_refusals']} ({coord['c1']['replay_runs']} runs replayed)")
        say(f"   C2 replay (fidelity check vs actual): {coord['c2']['replay_total']} {coord['c2']['replay_refusals']}")
        say(f"   replay_gate.py reading (tail-only trajectories): C1 {coord['c1']['replay_tail_only_total']} {coord['c1']['replay_tail_only_refusals']}  "
            f"C2 {coord['c2']['replay_tail_only_total']} {coord['c2']['replay_tail_only_refusals']}")
        res["team_sizes"][str(size)] = T

    res["two_agent_quoted"] = quote_two_agent()
    q = res["two_agent_quoted"]
    say("\n" + "=" * 72)
    say("TEAM SIZE 2 - FROZEN PRIMARY ARM, QUOTED (not recomputed)")
    say("=" * 72)
    say(f"  source: {q['source']}")
    say(f"  assignments {q['assignments']}  usable {q['usable']}  merge conflicts {q['merge_conflicts']}")
    say(f"  Holm (raw, adjusted): {q['holm']}   Cohen's h (H1, H2): {q['cohens_h']}")
    say(f"  C1 counterfactual replay refusals: {q['c1_replay_total']} {q['c1_replay_refusals']}")

    OUT_JSON.write_text(json.dumps(res, indent=2, default=str))
    OUT_TXT.write_text("\n".join(_lines) + "\n")
    say(f"\nwritten: {OUT_JSON.name}, {OUT_TXT.name}")


if __name__ == "__main__":
    main()
