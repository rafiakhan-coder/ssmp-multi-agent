#!/usr/bin/env python3
"""make_paper_tables.py - compact paper tables from coding5/results.json -> results/Exposure_and_compliance_paper_tables.md."""
import json, pathlib
H = pathlib.Path.home() / "thesis"
R = json.loads((H / "coding5/results.json").read_text())
C, O, E = R["E1"]["primary"], R["E2"]["primary"], R["E3_E4_E5"]["primary"]
CS, OS, ES = R["E1"]["sensitivity"], R["E2"]["sensitivity"], R["E3_E4_E5"]["sensitivity"]
pc = lambda k, n: f"{100 * k / n:.1f}%"
fp = lambda x: f"{x:.4f}" if x >= 1e-4 else f"{x:.1e}"
L = ["# Exposure and compliance: paper tables", "",
     "All analyses are post hoc and exploratory (`coding5/DECLARATION.md`, sha256 `99b4e1a0…9ebf`). Team size 4 is the "
     "per-protocol 8 assignments; the all-17 sensitivity figures are given in brackets. C1 at team sizes 3 and 4 covers "
     "7 and 6 assignments (not extended).", "",
     "## Table E1. Protocol compliance (unit = agent)", "",
     "Compliant = consulted the shared memory before the first file-modifying command (the gate's own predicate). "
     "One-sided exact McNemar on agents paired by assignment and feature; Holm across the six tests; Cohen's h on non-compliance.", "",
     "| team size | C0 | C1 | C2 | C1 vs C2: b / c, p, Holm p, h | C0 vs C2: b / c, p, Holm p, h |", "|---|---|---|---|---|---|"]
for s in (2, 3, 4):
    t1, t0 = C[f"test_{s}_c1_vs_c2"], C[f"test_{s}_c0_vs_c2"]
    c2 = f"{C[f'{s}_c2']['compliant']}/{C[f'{s}_c2']['agents']} ({pc(C[f'{s}_c2']['compliant'], C[f'{s}_c2']['agents'])})"
    if s == 4:
        c2 += f" [{CS['4_c2']['compliant']}/{CS['4_c2']['agents']}]"
    L.append(f"| {s} | {C[f'{s}_c0']['compliant']}/{C[f'{s}_c0']['agents']} | {C[f'{s}_c1']['compliant']}/{C[f'{s}_c1']['agents']} "
             f"({pc(C[f'{s}_c1']['compliant'], C[f'{s}_c1']['agents'])}) | {c2} "
             f"| {t1['b_favour_treat']} / {t1['c_favour_comp']}, {fp(t1['one_sided_p'])}, {fp(t1['holm_p'])}, {t1['cohens_h']:+.2f} "
             f"(paired: C1 {t1['compliant_comp']}/{t1['pairs']}, C2 {t1['compliant_c2']}/{t1['pairs']}) "
             f"| {t0['b_favour_treat']} / {t0['c_favour_comp']}, {fp(t0['one_sided_p'])}, {fp(t0['holm_p'])}, {t0['cohens_h']:+.2f} |")
L += ["", "C0 has no shared memory; no C0 agent issued an `ssmp` command, so C0 compliance is 0 by construction. "
      "Agents consulting at any time under C2: " + ", ".join(f"{C[f'{s}_c2']['consulted_ever']}/{C[f'{s}_c2']['agents']}" for s in (2, 3, 4))
      + f" [{CS['4_c2']['consulted_ever']}/{CS['4_c2']['agents']}].", "",
      "## Table E2. Ownership violations (R3 + R3-overwrite)", "",
      "| team size | C0 | C1, counterfactual replay: events (agents) | C2, live gate refusals: events (agents) | C2 refusals per run |", "|---|---|---|---|---|"]
for s in (2, 3, 4):
    a, b = O[f"{s}_c1"], O[f"{s}_c2"]
    extra = f" [{OS['4_c2']['events']} ({OS['4_c2']['agents_violating']}/{OS['4_c2']['agents']})]" if s == 4 else ""
    pr = f"{b['events'] / b['runs']:.1f}" + (f" [{OS['4_c2']['events'] / OS['4_c2']['runs']:.1f}]" if s == 4 else "")
    L.append(f"| {s} | n/a | {a['events']} ({a['agents_violating']}/{a['agents']}) | {b['events']} ({b['agents_violating']}/{b['agents']}){extra} | {pr} |")
L += ["", "C1 and C2 are not directly comparable (counterfactual vs live). Team-size-2 figures reproduce `gate_replay_full_summary.txt` "
      "and `C3_paper_tables.md`; C3 at team size 2: " + f"{O['2_c3']['events']} live ({O['2_c3']['agents_violating']}/{O['2_c3']['agents']} agents).", "",
      "## Table E3. Exposure", "", "| team size | condition | runs | agent pairs | words | messages | words per run | ratio to C0 |", "|---|---|---|---|---|---|---|---|"]
for blk, tag in ((E, ""), (ES, " (sensitivity)")):
    for s in (2, 3, 4):
        if tag and s != 4:
            continue
        for c in ("c0", "c1", "c2", "c3"):
            k = f"{s}_{c}"
            if k not in blk:
                continue
            v = blk[k]
            w0 = blk[f"{s}_c0"]["words"] / blk[f"{s}_c0"]["runs"]
            L.append(f"| {s}{tag} | {c.upper()} | {v['runs']} | {v['pairs']} | {v['words']:,} | {v['messages']} | {v['words'] / v['runs']:.0f} | {v['words'] / v['runs'] / w0:.2f}× |")
L += ["", "## Table E4. Coordination failures: raw count beside post-hoc rates", "",
      "| team size | condition | coordination failures (runs) | per 1,000 words (post hoc) | per 100 messages (post hoc) | per agent pair (post hoc) |", "|---|---|---|---|---|---|"]
for blk, tag in ((E, ""), (ES, " (sensitivity)")):
    keys = [f"{s}_{c}" for s in (2, 3, 4) for c in ("c0", "c1", "c2", "c3")] + ["pooled_c0", "pooled_c1", "pooled_c2"]
    for k in keys:
        if k not in blk or (tag and not (k.startswith("4_") or k.startswith("pooled"))):
            continue
        v = blk[k]; r = v["rates"]["coordination_failures"]
        s, c = k.split("_")
        L.append(f"| {s}{tag} | {c.upper()} | {r['count']}/{v['runs']} | {r['per_1000_words']:.3f} | {r['per_100_messages']:.2f} | {r['per_pair']:.3f} |")
L += ["", "Cause and symptom rates for every cell are in `results/Exposure_and_compliance_report.md`, Table E4. Enforcement lengthens "
      "conversations by design, so the per-word and per-message rates quantify the length confound; they do not correct it.", "",
      "## Table E5. Pooled scaled arm (team sizes 3 + 4) beside team size 2", ""]
t5 = (H / "coding5/tables_E.md").read_text()
L.append(t5[t5.index("| measure | team size 2"):].replace("### Table E5-H1", "#### Registered outcome, paired test"))
(H / "results/Exposure_and_compliance_paper_tables.md").write_text("\n".join(L))
print("\n".join(L))
