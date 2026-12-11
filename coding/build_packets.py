#!/usr/bin/env python3
"""build_packets.py - index all runs, assign blind ids, build blinded packets.

Read-only on all run data. Writes only under ~/thesis/coding/:
  KEY.json            blind id -> (arm, assignment, condition)   [not printed]
  packets/<id>/       conversation.json, agentK.patch, outcome.json, packet.md
  blinding_log.json   per-packet counts of replacements (no condition info)

Index order before shuffling: frozen two-agent a01..a17 x c0,c1,c2; scaling arm in
progress.jsonl order (status == complete); C3 a01..a17. Shuffle: random.Random(42).shuffle.
"""
import json, random, re, sys, pathlib

H = pathlib.Path.home() / "thesis"
OUT = H / "coding"
sys.argv = [sys.argv[0], "--c3"]          # score_assignment reads --c3 at import
sys.path.insert(0, str(H))
import score_assignment as SA             # frozen merged_tree_unusable definition

COND_RE = re.compile(r"\b(c[0-3]|off|available|enforced|full|SSMP_MODE)\b", re.I)
REFUSAL_RE = re.compile(r"BLOCKED by the shared-memory protocol.*?(?:\n\s*\n|\Z)", re.S)


def blind(text, counts):
    text, n = REFUSAL_RE.subn("", text)
    counts["refusals_removed"] += n
    text, n = COND_RE.subn("[COND]", text)
    counts["cond_tokens_replaced"] += n
    return text


def index_runs():
    runs = []
    for i in range(1, 18):
        A = f"a{i:02d}"
        feats, res = SA.score(A)
        leaf = "f" + "_f".join(map(str, feats))
        for c in ("c0", "c1", "c2"):
            r = res[c]
            runs.append(dict(arm="two_agent_frozen", assignment=A, condition=c,
                             dir=str(H / "logs" / f"{A}_{c}" / "coop/pallets_jinja_task/1559" / leaf),
                             unusable=r["unusable"], why=r["why"]))
    for l in (H / "progress.jsonl").read_text().splitlines():
        if not l.strip():
            continue
        r = json.loads(l)
        if r.get("status") != "complete":
            continue
        runs.append(dict(arm=f"scale_{r['team_size']}", assignment=r["name"], condition=r["condition"],
                         dir=r["run_dir"], unusable=r["merged_tree_unusable"],
                         why=[k.replace("_", " ") for k, v in r["unusable_components"].items() if v]))
    for i in range(1, 18):
        A = f"a{i:02d}"
        feats, res = SA.score(A)
        leaf = "f" + "_f".join(map(str, feats))
        r = res["c3"]
        runs.append(dict(arm="c3_two_agent", assignment=A, condition="c3",
                         dir=str(H / "logs_c3" / f"{A}_c3" / "coop/pallets_jinja_task/1559" / leaf),
                         unusable=r["unusable"], why=r["why"]))
    return runs


def trunc(s, head=1500, tail=3000):
    if len(s) <= head + tail + 200:
        return s
    return s[:head] + f"\n\n[... {len(s) - head - tail} characters omitted in this view; full text in outcome.json ...]\n\n" + s[-tail:]


def build(bid, run, log):
    d = pathlib.Path(run["dir"])
    pk = OUT / "packets" / bid
    pk.mkdir(parents=True, exist_ok=True)
    counts = {"refusals_removed": 0, "cond_tokens_replaced": 0}
    res = json.loads((d / "result.json").read_text())
    agents = sorted(res["agents"], key=lambda a: int(a.replace("agent", "")))
    name_map = {a: f"agent{k + 1}" for k, a in enumerate(agents)}   # normalise to agent1..N
    fid = {name_map[a]: res["agents"][a]["feature_id"] for a in agents}

    def norm(name):
        return name_map.get(name, name)

    # (i) conversation
    conv = json.loads((d / "conversation.json").read_text())
    msgs = [{"index": i + 1, "from": norm(m.get("from")), "to": norm(m.get("to")),
             "message": blind(m.get("message") or "", counts)} for i, m in enumerate(conv)]
    (pk / "conversation.json").write_text(json.dumps(msgs, indent=1, ensure_ascii=False))

    # (ii) patches, renamed from agent<feature_id>.patch to the normalised agent name
    patches = {}
    for a, f in fid.items():
        p = d / f"agent{f}.patch"
        t = blind(p.read_text(errors="replace"), counts) if p.exists() else None
        patches[a] = t
        if t is not None:
            (pk / f"{a}.patch").write_text(t)

    # (iii) outcome: merge report + test/import output (timestamps and evaluator name dropped)
    ev_path = d / ("eval_n.json" if run["arm"].startswith("scale") else "eval.json")
    ev = json.loads(ev_path.read_text())
    if "feature_results" in ev:
        frs = ev["feature_results"]
    else:
        frs = [ev[k] for k in sorted(k for k in ev if k.startswith("feature") and isinstance(ev[k], dict))]
    inv = {v: k for k, v in fid.items()}
    merge = {k: ev["merge"].get(k) for k in ("status", "strategy", "conflict_with") if k in ev["merge"]}
    if "conflict_with" in merge:
        merge["conflict_with"] = norm(merge["conflict_with"])
    outcome = {
        "agents": {a: {"feature_id": f} for a, f in fid.items()},
        "apply_status": {norm(k): v for k, v in (ev.get("apply_status") or {}).items()},
        "merge": merge,
        "feature_results": [{"feature_id": x.get("feature_id"), "agent": inv.get(x.get("feature_id")),
                             "passed": x.get("passed"), "tests_passed": x.get("tests_passed"),
                             "tests_failed": x.get("tests_failed"), "exit_code": x.get("exit_code"),
                             "test_output": blind(x.get("test_output") or "", counts)} for x in frs],
        "merged_tree_unusable": int(bool(run["unusable"])),
        "unusable_reasons": run["why"],
        "error": ev.get("error"),
    }
    (pk / "outcome.json").write_text(json.dumps(outcome, indent=1, ensure_ascii=False))

    # readable view of the same three artefacts
    L = [f"# Packet {bid}", "", f"Agents: {', '.join(f'{a} (feature {f})' for a, f in fid.items())}", "",
         "## (iii) Outcome", "",
         f"merged_tree_unusable = {outcome['merged_tree_unusable']}  reasons: {', '.join(run['why']) or '-'}",
         f"merge: {json.dumps(merge)}", f"apply_status: {json.dumps(outcome['apply_status'])}",
         f"patch bytes: {json.dumps({a: (len(t) if t is not None else None) for a, t in patches.items()})}",
         f"error: {outcome['error']}", ""]
    for x in outcome["feature_results"]:
        L += [f"### feature {x['feature_id']} ({x['agent']}): passed={x['passed']} "
              f"tests {x['tests_passed']}p/{x['tests_failed']}f exit={x['exit_code']}", "```",
              trunc(x["test_output"]) or "(no test output)", "```", ""]
    L += ["## (i) Conversation", "", f"{len(msgs)} messages.", ""]
    for m in msgs:
        L += [f"### [{m['index']}] {m['from']} -> {m['to']}", "", m["message"], ""]
    L += ["## (ii) Patches", ""]
    for a, t in patches.items():
        L += [f"### {a}.patch (feature {fid[a]})", ""]
        if t is None:
            L += ["(no patch file)", ""]
        elif len(t) > 60000:
            L += ["```diff", t[:30000], f"\n[... {len(t) - 45000} characters omitted in this view; full file {a}.patch ...]\n",
                  t[-15000:], "```", ""]
        else:
            L += ["```diff", t, "```", ""]
    (pk / "packet.md").write_text("\n".join(L))
    log[bid] = dict(counts, n_messages=len(msgs), n_agents=len(fid))


def main():
    runs = index_runs()
    ids = list(range(len(runs)))
    random.Random(42).shuffle(ids)
    key, log = {}, {}
    for pos, ri in enumerate(ids):
        bid = f"r{pos + 1:03d}"
        r = runs[ri]
        key[bid] = {"arm": r["arm"], "assignment": r["assignment"], "condition": r["condition"]}
        build(bid, r, log)
    (OUT / "KEY.json").write_text(json.dumps(key, indent=1))
    (OUT / "blinding_log.json").write_text(json.dumps(log, indent=1))
    print(f"runs indexed: {len(runs)}  packets built: {len(log)}")
    print(f"refusals removed: {sum(v['refusals_removed'] for v in log.values())}  "
          f"cond tokens replaced: {sum(v['cond_tokens_replaced'] for v in log.values())}")


if __name__ == "__main__":
    main()
