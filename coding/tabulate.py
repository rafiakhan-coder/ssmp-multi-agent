#!/usr/bin/env python3
"""tabulate.py - join labels.jsonl to KEY.json and tabulate (Section 4).

Reads only coding/labels.jsonl and coding/KEY.json. Writes
coding/tabulate_results.json and coding/tables.md, and prints everything.
McNemar exact and the discordant-pair count are imported unchanged from analyse.py.
"""
import json, sys, pathlib
from collections import Counter

H = pathlib.Path.home() / "thesis"
C = H / "coding"
sys.path.insert(0, str(H))
from analyse import mcnemar_exact, discordant  # noqa: E402

GATES = ("success", "implementation_failure", "coordination_failure")
CAUSES = ("expectation", "commitment", "communication")
SYMPTOMS = ("work_overlap", "divergent_architecture", "repetition", "unresponsiveness",
            "unverifiable_claims", "broken_commitment", "dependency_access",
            "placeholder_misuse", "parameter_flow", "timing_dependency")
COOPERBENCH = {"expectation": 42, "commitment": 32, "communication": 26}
ARMS = [("two_agent_frozen", "Two-agent (frozen primary arm)"), ("scale_3", "Three-agent (scaling arm)"),
        ("scale_4", "Four-agent (scaling arm)"), ("c3_two_agent", "Two-agent C3 arm")]

labels = [json.loads(l) for l in (C / "labels.jsonl").read_text().splitlines() if l.strip()]
key = json.loads((C / "KEY.json").read_text())
L = {x["blind_id"]: x for x in labels}
assert len(L) == len(labels), "duplicate blind ids in labels.jsonl"
missing = sorted(set(key) - set(L))
assert not missing, f"unlabelled packets: {missing}"
rows = [dict(L[b], **key[b]) for b in sorted(key)]

out, md = {}, []


def pct(a, n):
    return f"{100 * a / n:.0f}%" if n else "–"


def table(title, head, body):
    md.append(f"**{title}**\n")
    md.append("| " + " | ".join(head) + " |")
    md.append("|" + "|".join(["---"] * len(head)) + "|")
    for r in body:
        md.append("| " + " | ".join(str(x) for x in r) + " |")
    md.append("")


for arm, title in ARMS:
    R = [r for r in rows if r["arm"] == arm]
    conds = sorted({r["condition"] for r in R})
    by = {c: [r for r in R if r["condition"] == c] for c in conds}
    cf = {c: [r for r in by[c] if r["gate"] == "coordination_failure"] for c in conds}
    CU = [c.upper() for c in conds]
    o = out[arm] = {"n": {c: len(by[c]) for c in conds}}
    md.append(f"### {title}\n")

    o["A"] = {g: {c: sum(r["gate"] == g for r in by[c]) for c in conds} for g in GATES}
    table(f"Table A — gate outcome by condition ({title}; runs)", ["gate"] + CU,
          [[g] + [o["A"][g][c] for c in conds] for g in GATES] + [["total"] + [len(by[c]) for c in conds]])

    o["B"] = {k: {c: sum(r["cause"] == k for r in cf[c]) for c in conds} for k in CAUSES}
    table(f"Table B — cause among coordination failures ({title})",
          ["cause"] + [f"{c} n (%)" for c in CU] + ["CooperBench %†"],
          [[k] + [f"{o['B'][k][c]} ({pct(o['B'][k][c], len(cf[c]))})" for c in conds] + [COOPERBENCH[k]]
           for k in CAUSES] + [["coordination failures"] + [len(cf[c]) for c in conds] + ["–"]])

    o["C"] = {s: {c: sum(r["primary_symptom"] == s for r in cf[c]) for c in conds} for s in SYMPTOMS}
    table(f"Table C — primary symptom among coordination failures ({title}; runs)", ["primary symptom"] + CU,
          [[s] + [o["C"][s][c] for c in conds] for s in SYMPTOMS])

    o["D"] = {c: {"low": sum(r["confidence"] == "low" for r in by[c]), "n": len(by[c])} for c in conds}
    table(f"Table D — low-confidence labels ({title})", ["condition", "low / runs", "share"],
          [[c.upper(), f"{o['D'][c]['low']} / {o['D'][c]['n']}", pct(o['D'][c]['low'], o['D'][c]['n'])]
           for c in conds])

md.append("† CooperBench (arXiv:2601.13295) figures for reference only: different models, task set and "
          "sample; percentages of their coordination failures.\n")


def paired(arm_a, ca, arm_b, cb, label):
    A = {r["assignment"]: r for r in rows if r["arm"] == arm_a and r["condition"] == ca}
    B = {r["assignment"]: r for r in rows if r["arm"] == arm_b and r["condition"] == cb}
    shared = sorted(set(A) & set(B))
    res = {"assignments": len(shared)}
    body = []
    for k in CAUSES:
        tab = {a: {ca: int(A[a]["cause"] == k), cb: int(B[a]["cause"] == k)} for a in shared}
        # b = cause under comparator only (favours treatment), c = under treatment only
        b, c, bn, cn = discordant(tab, ca, cb)
        n, one, two = mcnemar_exact(b, c)
        res[k] = {"b_comparator_only": b, "c_treatment_only": c, "b_assignments": bn,
                  "c_assignments": cn, "both": sum(tab[a][ca] and tab[a][cb] for a in shared),
                  "one_sided_p": one, "two_sided_p": two}
        body.append([k, f"{b} ({', '.join(bn) or '–'})", f"{c} ({', '.join(cn) or '–'})",
                     res[k]["both"], f"{one:.3f}", f"{two:.3f}"])
    out[label] = res
    table(f"Paired {ca.upper()} vs {cb.upper()} per cause, {len(shared)} assignments — EXPLORATORY",
          ["cause", f"{ca.upper()} only", f"{cb.upper()} only", "both", f"one-sided p ({cb.upper()} fewer)",
           "two-sided p"], body)


md.append("### Paired comparisons (exploratory; cause was not registered beyond H4)\n")
paired("two_agent_frozen", "c0", "two_agent_frozen", "c2", "paired_c0_c2")
paired("two_agent_frozen", "c2", "c3_two_agent", "c3", "paired_c2_c3")
md.append("McNemar exact test, imported unchanged from `analyse.py`. The one-sided p tests whether the "
          "cause appears less often under the second condition. Not corrected for multiplicity.\n")

out["low_confidence"] = [{"blind_id": r["blind_id"], "arm": r["arm"], "condition": r["condition"],
                          "gate": r["gate"], "note": r.get("note")} for r in rows if r["confidence"] == "low"]
(C / "tabulate_results.json").write_text(json.dumps(out, indent=1))
(C / "tables.md").write_text("\n".join(md))
print("\n".join(md))
