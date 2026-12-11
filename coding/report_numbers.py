#!/usr/bin/env python3
"""report_numbers.py - every number the report uses that tabulate.py does not print.

Reads labels.jsonl, KEY.json, blinding_log.json, the packets, and (read-only) the raw
conversation.json of each run, to check quotes against the original record.
Writes coding/report_numbers.json.
"""
import json, sys, pathlib
from collections import Counter

C = pathlib.Path.home() / "thesis" / "coding"
sys.path.insert(0, str(C))
from build_packets import index_runs, COND_RE  # read-only: index_runs only reads run records

labels = [json.loads(l) for l in (C / "labels.jsonl").read_text().splitlines() if l.strip()]
key = json.loads((C / "KEY.json").read_text())
blog = json.loads((C / "blinding_log.json").read_text())
rows = [dict(x, **key[x["blind_id"]]) for x in labels]
R = {}

R["n_labels"] = len(labels)
R["gate_total"] = dict(Counter(r["gate"] for r in rows))
R["unusable_total"] = sum(r["gate"] != "success" for r in rows)
R["confidence_total"] = dict(Counter(r["confidence"] for r in rows))
R["low_by_gate"] = dict(Counter(r["gate"] for r in rows if r["confidence"] == "low"))
R["blinding"] = {"cond_tokens_replaced": sum(v["cond_tokens_replaced"] for v in blog.values()),
                 "refusals_removed": sum(v["refusals_removed"] for v in blog.values()),
                 "packets_with_cond_tokens": sum(v["cond_tokens_replaced"] > 0 for v in blog.values())}

# protocol vocabulary left in chat (the partial-blinding limitation), by condition
voc = {}
for r in rows:
    t = " ".join(m["message"] for m in json.loads((C / "packets" / r["blind_id"] / "conversation.json").read_text())).lower()
    hit = any(w in t for w in ("ssmp", "claim", "registry"))
    voc.setdefault(r["condition"], [0, 0])
    voc[r["condition"]][0] += hit
    voc[r["condition"]][1] += 1
R["protocol_vocabulary_in_chat"] = {c: f"{a}/{n}" for c, (a, n) in sorted(voc.items())}

# pooled cause / gate by condition across arms
R["pooled_by_condition"] = {c: {"runs": sum(r["condition"] == c for r in rows),
                                "coordination_failure": sum(r["condition"] == c and r["gate"] == "coordination_failure" for r in rows),
                                "causes": dict(Counter(r["cause"] for r in rows if r["condition"] == c and r["cause"]))}
                            for c in sorted({r["condition"] for r in rows})}

# quotes: packet check and raw-record check
dirs = {(x["arm"], x["assignment"], x["condition"]): pathlib.Path(x["dir"]) for x in index_runs()}
nq = in_packet = in_raw = with_cond = 0
for r in rows:
    conv = json.loads((C / "packets" / r["blind_id"] / "conversation.json").read_text())
    raw = json.loads((dirs[(r["arm"], r["assignment"], r["condition"])] / "conversation.json").read_text())
    for e in r["evidence"]:
        nq += 1
        in_packet += e["quote"] in conv[e["index"] - 1]["message"]
        if "[COND]" in e["quote"]:
            with_cond += 1
        in_raw += e["quote"] in (raw[e["index"] - 1].get("message") or "")
R["quotes"] = {"total": nq, "found_in_packet": in_packet, "found_verbatim_in_raw_record": in_raw,
               "containing_COND_mask": with_cond,
               "coordination_failures_with_>=2_quotes": sum(len(r["evidence"]) >= 2 for r in rows if r["gate"] == "coordination_failure")}

# predictions (Section 6 of the amendment)
def cnt(arm, cond, f):
    return sum(f(r) for r in rows if r["arm"] == arm and r["condition"] == cond)
F = "two_agent_frozen"
c0 = {k: cnt(F, "c0", lambda r, k=k: r["cause"] == k) for k in ("expectation", "commitment", "communication")}
R["pred1_C0_causes_frozen"] = c0
R["pred1_C0_causes_pooled"] = R["pooled_by_condition"]["c0"]["causes"]
R["pred2_work_overlap_primary"] = {arm: {c: cnt(arm, c, lambda r: r["primary_symptom"] == "work_overlap")
                                         for c in ("c0", "c1", "c2")} for arm in (F, "scale_3", "scale_4")}
R["pred3_expectation_C1_vs_C2_frozen"] = {c: cnt(F, c, lambda r: r["cause"] == "expectation") for c in ("c1", "c2")}
R["pred4_C2_vs_C3"] = {"C2": {k: cnt(F, "c2", lambda r, k=k: r["cause"] == k) for k in ("expectation", "commitment")},
                       "C3": {k: cnt("c3_two_agent", "c3", lambda r, k=k: r["cause"] == k) for k in ("expectation", "commitment")}}

R["coordination_failures"] = [{k: r[k] for k in ("blind_id", "arm", "condition", "primary_symptom", "cause", "confidence")}
                              for r in rows if r["gate"] == "coordination_failure"]
R["low_confidence"] = [{k: r.get(k) for k in ("blind_id", "arm", "condition", "gate", "cause", "note")}
                       for r in rows if r["confidence"] == "low"]
val = [l.strip() for l in (C / "human_validation_set.txt").read_text().splitlines() if l.strip().startswith("r")]
R["validation_set"] = {"ids": val,
                       "by_condition": dict(Counter(key[b]["condition"] for b in val)),
                       "annotator_gate_in_set": dict(Counter(next(r["gate"] for r in rows if r["blind_id"] == b) for b in val))}
R["high_confidence_coordination_failures_by_arm_condition"] = dict(Counter(
    f"{r['arm']}/{r['condition']}" for r in rows if r["gate"] == "coordination_failure" and r["confidence"] == "high"))
R["coordination_failures_by_confidence"] = dict(Counter(r["confidence"] for r in rows if r["gate"] == "coordination_failure"))
(C / "report_numbers.json").write_text(json.dumps(R, indent=1))
print(json.dumps({k: v for k, v in R.items() if k not in ("low_confidence",)}, indent=1))
for x in R["low_confidence"]:
    print(f"{x['blind_id']}  {x['arm']}/{x['condition']}  {x['gate']}/{x['cause']}  {x['note']}")
