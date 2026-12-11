#!/usr/bin/env python3
"""make_scaling_tables.py - Tables S3-1, S4-1, S-ALL and S-GATE.

Team sizes 3 and 4: from coding4/scaling_measures.json (tabulate_scaling.py).
Team size 2: QUOTED from frozen tables, not recomputed. Each quoted figure carries its source file and a
literal string that must occur in that file; the script stops if any is missing. Group A at team size 2 is
additionally checked against the recomputation in scaling_measures.json["ts2_check"].
Writes coding4/tables_S.md.
"""
import json, pathlib, sys

H = pathlib.Path.home() / "thesis"
M = json.loads((H / "coding4/scaling_measures.json").read_text())

# ------------------------------------------------------------------ team size 2, quoted
SRC = {
    "FC": "coding/tables.md",
    "AN": "ANALYSIS_2026_09_25.txt",
    "C3": "results/C3_paper_tables.md",
    "CM": "results/C3_measure/coopmetrics.py--c3.txt",
    "GR": "gate_replay_full_summary.txt",
    "PF": "coding3/tables_F.md",
}
# (row, cond) -> (cell text, source key, literal that must appear in the source)
Q = {
    ("cf", "C0"): ("4/17", "FC", "| coordination_failure | 4 | 3 | 0 |"),
    ("cf", "C1"): ("3/17", "FC", "| coordination_failure | 4 | 3 | 0 |"),
    ("cf", "C2"): ("0/17", "FC", "| coordination_failure | 4 | 3 | 0 |"),
    ("cf", "C3"): ("3/17", "FC", "| coordination_failure | 3 |"),
    ("exp", "C0"): ("2/17", "FC", "| expectation | 2 (50%) | 2 (67%) | 0 (–) | 42 |"),
    ("exp", "C1"): ("2/17", "FC", "| expectation | 2 (50%) | 2 (67%) | 0 (–) | 42 |"),
    ("exp", "C2"): ("0/17", "FC", "| expectation | 2 (50%) | 2 (67%) | 0 (–) | 42 |"),
    ("exp", "C3"): ("1/17", "FC", "| expectation | 1 (33%) | 42 |"),
    ("com", "C0"): ("2/17", "FC", "| communication | 2 (50%) | 0 (0%) | 0 (–) | 26 |"),
    ("com", "C1"): ("0/17", "FC", "| communication | 2 (50%) | 0 (0%) | 0 (–) | 26 |"),
    ("com", "C2"): ("0/17", "FC", "| communication | 2 (50%) | 0 (0%) | 0 (–) | 26 |"),
    ("com", "C3"): ("0/17", "FC", "| communication | 0 (0%) | 26 |"),
    ("cmt", "C0"): ("0/17", "FC", "| commitment | 0 (0%) | 1 (33%) | 0 (–) | 32 |"),
    ("cmt", "C1"): ("1/17", "FC", "| commitment | 0 (0%) | 1 (33%) | 0 (–) | 32 |"),
    ("cmt", "C2"): ("0/17", "FC", "| commitment | 0 (0%) | 1 (33%) | 0 (–) | 32 |"),
    ("cmt", "C3"): ("2/17", "FC", "| commitment | 2 (67%) | 32 |"),
    ("wo", "C0"): ("2/17", "FC", "| work_overlap | 2 | 1 | 0 |"),
    ("wo", "C1"): ("1/17", "FC", "| work_overlap | 2 | 1 | 0 |"),
    ("wo", "C2"): ("0/17", "FC", "| work_overlap | 2 | 1 | 0 |"),
    ("wo", "C3"): ("0/17", "FC", "| work_overlap | 0 |"),
    ("uc", "C0"): ("1/17", "FC", "| unverifiable_claims | 1 | 1 | 0 |"),
    ("uc", "C1"): ("1/17", "FC", "| unverifiable_claims | 1 | 1 | 0 |"),
    ("uc", "C2"): ("0/17", "FC", "| unverifiable_claims | 1 | 1 | 0 |"),
    ("uc", "C3"): ("0/17", "FC", "| unverifiable_claims | 0 |"),
    ("ur", "C0"): ("1/17", "FC", "| unresponsiveness | 1 | 0 | 0 |"),
    ("ur", "C1"): ("0/17", "FC", "| unresponsiveness | 1 | 0 | 0 |"),
    ("ur", "C2"): ("0/17", "FC", "| unresponsiveness | 1 | 0 | 0 |"),
    ("ur", "C3"): ("0/17", "FC", "| unresponsiveness | 0 |"),
    ("mc", "C0"): ("7/17 (41.2%)", "AN", "C0   7 of 17"),
    ("mc", "C1"): ("4/17 (23.5%)", "AN", "C1   4 of 17"),
    ("mc", "C2"): ("2/17 (11.8%)", "AN", "C2   2 of 17"),
    ("mc", "C3"): ("1/17 (5.9%)", "C3", "| Git merge conflicts (of 17) | 4 | 2 | 1 |"),
    ("bps", "C0"): ("n/a", None, None),
    ("bps", "C1"): ("6/21 (28.6%)", "PF", "| C1 | 24 | 3 | 0 | 21 | 15 | 71.4%"),
    ("bps", "C2"): ("0/6 (0.0%)", "PF", "| C2 | 6 | 0 | 0 | 6 | 6 | 100.0%"),
    ("bps", "C3"): ("18/80 (22.5%)", "PF", "| C3 | 104 | 24 | 0 | 80 | 62 | 77.5%"),
    ("bpf", "C0"): ("n/a", None, None),
    ("bpf", "C1"): ("1/21 (4.8%)", "PF", "| 20 | 95.2% (empty_patch 3) |"),
    ("bpf", "C2"): ("0/6 (0.0%)", "PF", "| 6 | 100.0% (empty_patch 0) |"),
    ("bpf", "C3"): ("5/80 (6.3%)", "PF", "| 75 | 93.8% (empty_patch 24) |"),
    ("rep", "C0"): ("0.0% (0/53; 16 runs)", "CM", "repetition %                       0.0           9.6           3.3           1.2"),
    ("rep", "C1"): ("9.6% (12/125)", "CM", "repeated messages, total             0            12             5             2"),
    ("rep", "C2"): ("3.3% (5/153)", "CM", "conversation turns, total            53           125           153           167"),
    ("rep", "C3"): ("1.2% (2/167)", "CM", "repetition %                       0.0           9.6           3.3           1.2"),
    ("own", "C0"): ("n/a", None, None),
    ("own", "C1"): ("19 counterfactual (R3 3, R3-ow 16)", "GR", "C1 FULL (corrected)       :  489 (R1 470, R3 3, R3-ow 16)"),
    ("own", "C2"): ("27 live (R3 6, R3-ow 21)", "C3", "| R3-overwrite whole-file write over another agent's range | 21 | 38 |"),
    ("own", "C3"): ("49 live (R3 11, R3-ow 38)", "C3", "| R3 write into another agent's range | 6 | 11 |"),
    ("cons", "C0"): ("n/a", None, None),
    ("cons", "C1"): ("10/34", "C3", "| Agents that consulted the memory (of 34) | 10 | 34 | 34 |"),
    ("cons", "C2"): ("34/34", "C3", "| Agents that consulted the memory (of 34) | 10 | 34 | 34 |"),
    ("cons", "C3"): ("34/34", "C3", "| Agents that consulted the memory (of 34) | 10 | 34 | 34 |"),
}
missing = []
for k, (_, s, lit) in Q.items():
    if s and lit not in (H / SRC[s]).read_text():
        missing.append((k, SRC[s], lit))
if missing:
    print("QUOTED TEAM-SIZE-2 FIGURE NOT FOUND IN ITS SOURCE:", *missing, sep="\n  ")
    sys.exit(2)
# Group A at size 2: quoted values must equal the recomputation from labels.jsonl
amap = {"cf": "coordination_failures", "exp": "expectation", "com": "communication", "cmt": "commitment",
        "wo": "work_overlap", "uc": "unverifiable_claims", "ur": "unresponsiveness"}
for (row, c), (txt, _, _) in Q.items():
    if row in amap:
        assert int(txt.split("/")[0]) == M["ts2_check"][c][amap[row]], (row, c)

ROWS = [("cf", "Coordination failures, total"), ("exp", "  expectation"), ("com", "  communication"),
        ("cmt", "  commitment"), ("wo", "Work overlap"), ("uc", "Unverifiable claims"),
        ("ur", "Unresponsiveness"), ("mc", "Merge conflicts"), ("bps", "Broken promises, P-strict"),
        ("bpf", "Broken promises, P-fulfilled (post hoc)"), ("rep", "Message repetition"),
        ("own", "Ownership violations"), ("cons", "Agents that consulted the memory")]
NA_C0 = {"bps": "n/a: C0 has no Contract Board", "bpf": "n/a: C0 has no Contract Board",
         "own": "n/a: C0 has no claims, so no ownership exists", "cons": "n/a: C0 has no memory"}


def pct(k, n):
    return f"{100 * k / n:.1f}%"


def cell(size, cond, row):
    k = f"ts{size}_{cond}"
    A, B, C = M["A"][k], M["B"][k], M["C"].get(k)
    n = A["n"]
    if row in amap:
        return f"{A[amap[row]]}/{n}"
    if row == "mc":
        return f"{B['merge_conflicts']}/{n} ({pct(B['merge_conflicts'], n)})"
    if row == "rep":
        return f"{B['repetition_pct']:.1f}% ({B['repeated']}/{B['messages']})"
    if cond == "C0" and row in NA_C0:
        return "n/a"
    if row == "bps":
        return f"{C['strict_broken']}/{C['judged']} ({pct(C['strict_broken'], C['judged'])}); posted {C['posted']}, empty {C['empty_patch']}"
    if row == "bpf":
        return f"{C['fulfilled_broken']}/{C['judged']} ({pct(C['fulfilled_broken'], C['judged'])}); posted {C['posted']}, empty {C['empty_patch']}"
    if row == "own":
        if cond == "C1":
            r = B["replay_refusals"]
            return f"{B['replay_ownership']} counterfactual (R3 {r.get('R3', 0)}, R3-ow {r.get('R3-overwrite', 0)})"
        r = B["live_refusals"]
        return f"{B['live_ownership']} live (R3 {r.get('R3', 0)}, R3-ow {r.get('R3-overwrite', 0)})"
    if row == "cons":
        return f"{B['consulted']}/{B['agent_slots']}"


def change(size, row):
    a, b = f"ts{size}_C0", f"ts{size}_C2"
    if row in NA_C0:
        return "n/a (" + NA_C0[row].split(": ")[1] + ")"
    if row in amap:
        x, y = M["A"][a][amap[row]], M["A"][b][amap[row]]
        return f"{y - x:+d} runs"
    if row == "mc":
        x, y = M["B"][a]["merge_conflicts"], M["B"][b]["merge_conflicts"]
        return f"{y - x:+d} runs"
    if row == "rep":
        x, y = M["B"][a]["repetition_pct"], M["B"][b]["repetition_pct"]
        return f"{y - x:+.1f} pp"


def size_table(size):
    n = M["A"][f"ts{size}_C0"]["n"]
    out = [f"| measure | C0 (n={n}) | C1 (n={n}) | C2 (n={n}) | change C0 → C2 |", "|---|---|---|---|---|"]
    for row, lab in ROWS:
        out.append(f"| {lab} | " + " | ".join(cell(size, c, row) for c in ("C0", "C1", "C2")) + f" | {change(size, row)} |")
    return "\n".join(out)


def s_all():
    out = ["| measure | 2·C0 | 2·C1 | 2·C2 | 2·C3 | 3·C0 | 3·C1 | 3·C2 | 4·C0 | 4·C1 | 4·C2 |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for row, lab in ROWS:
        cells = [Q[(row, c)][0] for c in ("C0", "C1", "C2", "C3")]
        for size in (3, 4):
            for c in ("C0", "C1", "C2"):
                v = cell(size, c, row)
                cells.append(v.split(";")[0] if row in ("bps", "bpf") else v)
        out.append(f"| {lab} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def s_gate():
    def r(size):
        return M["B"][f"ts{size}_C2"]["live_refusals"]
    rows = [("R1 consult before first edit", "R1"), ("R2 Decision Log entry before first edit", "R2"),
            ("R3 write into another agent's range", "R3"),
            ("R3-overwrite whole-file write over another agent's range", "R3-overwrite"),
            ("R4 contract before first edit of a claimed file", "R4"), ("R5 state check before submission", "R5")]
    ts2_c2 = {"R1": 14, "R3": 6, "R3-overwrite": 21}
    ts2_c3 = {"R1": 15, "R2": 4, "R3": 11, "R3-overwrite": 38, "R4": 4, "R5": 2}
    out = ["| rule | 2·C2 (17 runs) | 2·C3 (17 runs) | 3·C2 (7 runs) | 4·C2 (6 runs) |", "|---|---|---|---|---|"]
    for lab, k in rows:
        c3 = str(ts2_c3.get(k, 0))
        c2 = "— (rule not in C2)" if k in ("R2", "R4", "R5") else str(ts2_c2[k])
        s3 = "— (rule not in C2)" if k in ("R2", "R4", "R5") else str(r(3).get(k, 0))
        s4 = "— (rule not in C2)" if k in ("R2", "R4", "R5") else str(r(4).get(k, 0))
        out.append(f"| {lab} | {c2} | {c3} | {s3} | {s4} |")
    t2, t3 = sum(ts2_c2.values()), sum(ts2_c3.values())
    s3t, s4t = M["B"]["ts3_C2"]["live_total"], M["B"]["ts4_C2"]["live_total"]
    out.append(f"| **total** | **{t2}** | **{t3}** | **{s3t}** | **{s4t}** |")
    out.append(f"| per run | {t2 / 17:.1f} | {t3 / 17:.1f} | {s3t / 7:.1f} | {s4t / 6:.1f} |")
    out.append(f"| per agent | {t2 / 34:.1f} | {t3 / 34:.1f} | {s3t / 21:.1f} | {s4t / 24:.1f} |")
    return "\n".join(out)


def main():
    # the S-GATE team-size-2 numbers are quoted; check them too
    c3 = (H / SRC["C3"]).read_text()
    for lit in ("| R1 consult before first edit | 14 | 15 |", "| R2 Decision Log entry before first edit | — | 4 |",
                "| R3 write into another agent's range | 6 | 11 |",
                "| R3-overwrite whole-file write over another agent's range | 21 | 38 |",
                "| R4 contract before first edit of a claimed file | — | 4 |",
                "| R5 state check before submission | — | 2 |", "| **Total** | **41** | **74** |"):
        assert lit in c3, lit
    md = ["## Table S3-1. Team size 3, every measure by condition (7 assignments; 3 agents per run)", "",
          size_table(3), "",
          "## Table S4-1. Team size 4, every measure by condition (6 assignments; 4 agents per run)", "",
          size_table(4), "",
          "## Table S-ALL. All three team sizes side by side", "",
          "Column heads are team size · condition. C3 exists at team size 2 only. Team-size-2 cells are quoted "
          "from the frozen files listed below the table, not recomputed.", "", s_all(), "",
          "Team-size-2 sources: coordination failures, causes and symptoms: `coding/tables.md`. "
          "Merge conflicts C0–C2: `ANALYSIS_2026_09_25.txt`; C3: `results/C3_paper_tables.md` (Table C3-3). "
          "Broken promises: `coding3/tables_F.md` (Table F1; broken = judged − kept). "
          "Repetition: `results/C3_measure/coopmetrics.py--c3.txt` (C0: 16 runs measured; a14_c0's conversation "
          "could not be parsed). Ownership violations C1: `gate_replay_full_summary.txt` (C1 FULL, corrected replay; "
          "the frozen tail-only `gate_replay_c1.csv` gives 15: R3 2, R3-ow 13); C2 and C3: `results/C3_paper_tables.md` "
          "(Table C3-2). Agents that consulted: `results/C3_paper_tables.md` (Table C3-3).", "",
          "## Table S-GATE. Live gate refusals by rule and team size (conditions with a gate)", "",
          s_gate(), "",
          "Team-size-2 columns quoted from `results/C3_paper_tables.md` (Table C3-2). Team sizes 3 and 4: the "
          "`blocked_detail` records in `ssmp_metrics_scale/`. C1 has no live gate and C0 has no SSMP, so neither "
          "appears. C3 was not collected at team sizes 3 and 4.", ""]
    (H / "coding4/tables_S.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
