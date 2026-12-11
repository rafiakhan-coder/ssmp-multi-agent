#!/usr/bin/env python3
"""tabulate_B.py - Rubric A against Rubric B (Part 3).

Reads coding/labels.jsonl (Rubric A, read-only), coding2/labels_B.jsonl (Rubric B) and coding/KEY.json.
McNemar exact and the discordant-pair count are imported unchanged from analyse.py.
Writes coding2/tabulate_B_results.json and coding2/tables_B.md, and prints everything.
"""
import json, sys, pathlib

H = pathlib.Path.home() / "thesis"
sys.path.insert(0, str(H))
from analyse import mcnemar_exact, discordant  # noqa: E402

key = json.loads((H / "coding" / "KEY.json").read_text())


def load(p):
    L = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    d = {x["blind_id"]: x for x in L}
    assert len(d) == len(L), f"duplicate ids in {p}"
    assert set(d) == set(key), f"{p}: unlabelled {sorted(set(key) - set(d))}"
    return d


A = load(H / "coding" / "labels.jsonl")
B = load(H / "coding2" / "labels_B.jsonl")
md, out = [], {}
ARMS2 = [("two_agent_frozen", "c0"), ("two_agent_frozen", "c1"), ("two_agent_frozen", "c2"), ("c3_two_agent", "c3")]
ALL = ARMS2 + [(f"scale_{n}", c) for n in (3, 4) for c in ("c0", "c1", "c2")]


def ids(arm, c):
    return sorted(b for b, k in key.items() if k["arm"] == arm and k["condition"] == c)


def cnt(L, arm, c, what):
    I = ids(arm, c)
    if what == "cf":
        return sum(L[b]["gate"] == "coordination_failure" for b in I)
    return sum(L[b]["gate"] == "coordination_failure" and L[b]["cause"] == what for b in I)


def table(title, head, body):
    md.append(f"**{title}**\n")
    md.append("| " + " | ".join(head) + " |")
    md.append("|" + "|".join(["---"] * len(head)) + "|")
    md.extend("| " + " | ".join(str(x) for x in r) + " |" for r in body)
    md.append("")


def name(arm, c):
    return {"two_agent_frozen": "", "c3_two_agent": "", "scale_3": "3-agent ", "scale_4": "4-agent "}[arm] + c.upper()


# ---- Table B1 (team size 2) and B1-ext (all arms)
for tag, arms in (("B1", ARMS2), ("B1-ext", ALL)):
    rows = []
    for lab, L, w in (("Rubric A, total", A, "cf"), ("Rubric B, total", B, "cf"),
                      ("Rubric A, commitment", A, "commitment"), ("Rubric B, commitment", B, "commitment"),
                      ("Rubric A, expectation", A, "expectation"), ("Rubric B, expectation", B, "expectation"),
                      ("Rubric A, communication", A, "communication"), ("Rubric B, communication", B, "communication")):
        rows.append([lab] + [cnt(L, a, c, w) for a, c in arms])
    rows.append(["runs"] + [len(ids(a, c)) for a, c in arms])
    out[tag] = {r[0]: dict(zip([name(a, c) for a, c in arms], r[1:])) for r in rows}
    title = ("Table B1 — coordination failures under each rubric, team size 2 (runs)" if tag == "B1" else
             "Table B1-ext — the same for every arm (runs)")
    table(title, [""] + [name(a, c) for a, c in arms], rows)

# ---- confidence under B
out["B_low_confidence"] = {name(a, c): sum(B[b]["confidence"] == "low" for b in ids(a, c)) for a, c in ALL}

# ---- Table B2: runs whose label changed
moved = []
for b in sorted(key):
    la = (A[b]["gate"], A[b]["cause"])
    lb = (B[b]["gate"], B[b]["cause"])
    if la != lb:
        k = key[b]
        ev = B[b]["evidence"] or A[b]["evidence"]
        q = ev[0] if ev else None
        moved.append(dict(blind_id=b, arm=k["arm"], condition=k["condition"].upper(),
                          A=f"{la[0]}" + (f" / {la[1]}" if la[1] else ""),
                          B=f"{lb[0]}" + (f" / {lb[1]}" if lb[1] else ""),
                          B_confidence=B[b]["confidence"],
                          quote=(f"{q['agent']} #{q['index']}: “{q['quote']}”" if q else "")))
out["B2"] = moved
direction = {}
for m in moved:
    direction[f"{m['A']} -> {m['B']}"] = direction.get(f"{m['A']} -> {m['B']}", 0) + 1
out["B2_direction"] = direction
table(f"Table B2 — runs whose label changed between Rubric A and Rubric B ({len(moved)} of {len(key)})",
      ["blind id", "arm", "cond.", "Rubric A", "Rubric B", "B conf.", "quote that drove the change (Rubric B evidence)"],
      [[m["blind_id"], m["arm"], m["condition"], m["A"], m["B"], m["B_confidence"],
        m["quote"].replace("|", "\\|").replace("\n", " ")] for m in moved])
table("Table B2a — direction of change", ["Rubric A → Rubric B", "runs"], sorted(direction.items()))


# ---- Table B3: paired C0 vs C2 on commitment (two-agent frozen arm), McNemar exact
def paired(L, arm_a, ca, arm_b, cb, cause):
    X = {key[b]["assignment"]: L[b] for b in ids(arm_a, ca)}
    Y = {key[b]["assignment"]: L[b] for b in ids(arm_b, cb)}
    sh = sorted(set(X) & set(Y))
    tab = {a: {ca: int(X[a]["cause"] == cause), cb: int(Y[a]["cause"] == cause)} for a in sh}
    b_, c_, bn, cn = discordant(tab, ca, cb)
    n, one, two = mcnemar_exact(b_, c_)
    return dict(assignments=len(sh), b_comparator_only=b_, c_treatment_only=c_, b_assignments=bn,
                c_assignments=cn, both=sum(tab[a][ca] and tab[a][cb] for a in sh), neither=sum(
                    not tab[a][ca] and not tab[a][cb] for a in sh), one_sided_p=one, two_sided_p=two)


body = []
for lab, L in (("Rubric B", B), ("Rubric A (reference)", A)):
    for (aa, ca, ab, cb) in (("two_agent_frozen", "c0", "two_agent_frozen", "c2"),
                             ("two_agent_frozen", "c2", "c3_two_agent", "c3")):
        r = paired(L, aa, ca, ab, cb, "commitment")
        out[f"B3 {lab} {ca}-{cb}"] = r
        body.append([lab, f"{ca.upper()} vs {cb.upper()}", r["assignments"],
                     f"{r['b_comparator_only']} ({', '.join(r['b_assignments']) or '–'})",
                     f"{r['c_treatment_only']} ({', '.join(r['c_assignments']) or '–'})",
                     r["both"], r["neither"], f"{r['one_sided_p']:.3f}", f"{r['two_sided_p']:.3f}"])
table("Table B3 — paired commitment failures, McNemar exact — EXPLORATORY",
      ["rubric", "pair", "assignments", "first only", "second only", "both", "neither",
       "one-sided p (second fewer)", "two-sided p"], body)
md.append("McNemar exact, imported unchanged from `analyse.py`. One-sided p tests whether commitment failure "
          "appears less often under the second condition. Exploratory; not corrected for multiplicity.\n")

# ---- predictions
b1 = out["B1"]
cols = [name(a, c) for a, c in ARMS2]
p1 = {c: (b1["Rubric B, commitment"][c], b1["Rubric A, commitment"][c]) for c in cols}
out["predictions"] = {
    "B-P1 (B > A commitment in every condition, ts2)": {"per_condition": p1,
                                                        "held": all(x > y for x, y in p1.values())},
    "B-P2 (C0 < C1, C2 and C3 under B)": {"held": all(b1["Rubric B, commitment"]["C0"] < b1["Rubric B, commitment"][c]
                                                      for c in ("C1", "C2", "C3"))},
}
md.append("**Predictions (AMENDMENT_B.md)**\n")
for k, v in out["predictions"].items():
    md.append(f"- {k}: {'HELD' if v['held'] else 'NOT HELD'} " + (json.dumps(v.get("per_condition")) if "per_condition" in v else ""))
md.append("")

(H / "coding2" / "tabulate_B_results.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
(H / "coding2" / "tables_B.md").write_text("\n".join(md))
print("\n".join(md))
