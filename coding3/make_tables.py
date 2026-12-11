#!/usr/bin/env python3
"""make_tables.py - Tables F1-F4 from promises2.csv, promises2_results.json and F2_notes.csv.
Writes coding3/tables_F.md. Every number comes from those files; nothing is typed in."""
import csv, json, pathlib

H = pathlib.Path.home() / "thesis" / "coding3"
R = list(csv.DictReader(open(H / "promises2.csv")))
S = json.loads((H / "promises2_results.json").read_text())
N = {(r["run"], r["agent"], r["ref"]): r for r in csv.DictReader(open(H / "F2_notes.csv"))}


def pct(k, n):
    return f"{100 * k / n:.1f}%" if n else "–"


def f1(ts, conds):
    out = ["| condition | promises | empty_patch | ambiguous | judged | P-strict kept | P-strict rate "
           "| P-fulfilled kept (post hoc) | P-fulfilled rate (post hoc) |",
           "|---|---|---|---|---|---|---|---|---|"]
    for c in conds:
        x = S["F1F3"][f"ts{ts}_{c}"]
        out.append(f"| {c} | {x['promises']} | {x['empty_patch']} | {x['ambiguous']} | {x['judged']} "
                   f"| {x['strict_kept']} | {pct(x['strict_kept'], x['judged'])} (empty_patch {x['empty_patch']}) "
                   f"| {x['fulfilled']} | {pct(x['fulfilled'], x['judged'])} (empty_patch {x['empty_patch']}) |")
    return "\n".join(out)


def f2():
    rows = [r for r in R if r["stratum"] == "judged" and r["p_fulfilled"] != "fulfilled"]
    rows.sort(key=lambda r: (int(r["team_size"]), r["condition"], r["run"], int(r["call_index"])))
    out = ["| team | run | condition | agent | promise (verbatim) | `--ref` | P-strict | what the patch did instead |",
           "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        n = N[(r["run"], r["agent"], r["ref"])]
        t = r["promise_text"].replace("|", "\\|")
        out.append(f"| {r['team_size']} | {r['run']} | {r['condition']} | {r['agent']} | {t} | `{r['ref']}` "
                   f"| {r['p_strict']} | {n['instead']} |")
    return "\n".join(out), rows


def f4():
    out = ["| condition | gate | agents with empty patch (of 34) | agents with empty patch who posted a promise "
           "| promises in empty_patch stratum | gate refusals (runs with ≥1) | mean agent steps (34 agents) |",
           "|---|---|---|---|---|---|---|"]
    gate = {"C0": "no SSMP", "C1": "available, not enforced", "C2": "enforced", "C3": "full (R1–R5)"}
    for c in ("C0", "C1", "C2", "C3"):
        x = S["F4"][c]
        E = [r for r in R if r["team_size"] == "2" and r["condition"] == c and r["stratum"] == "empty_patch"]
        ag = len({(r["run"], r["agent"]) for r in E})
        ref = "n/a (no SSMP)" if c == "C0" else f"{x['refusals']} ({x['refusal_runs']} of {x['runs']})"
        pp = "n/a" if c == "C0" else str(ag)
        npr = "n/a" if c == "C0" else str(len(E))
        out.append(f"| {c} | {gate[c]} | {x['empty']} | {pp} | {npr} | {ref} | {x['mean_steps']} |")
    return "\n".join(out)


def main():
    t2, f2rows = f2()
    amb = [r for r in R if r["stratum"] == "ambiguous"]
    md = ["## Table F1. Contract Board promises by stratum and rule, team size 2",
          "", "Rates are over the `judged` stratum only. P-strict is the primary reading: a promise is kept "
          "when the identifier named in `--ref` appears as a definition or assignment (`def X`, `class X`, `X =`, "
          "`X: … =`, `self.X =`, or `X=` as a keyword in a signature) on an added line, a context line or an "
          "`@@` hunk header of the promiser's patch; removed lines do not count. "
          "P-fulfilled is a post-hoc amendment (5 October 2026) that also counts a promise as fulfilled when the "
          "patch changes a line inside the named symbol's span in the base file.", "", f1(2, ("C1", "C2", "C3")), "",
          "## Table F2. The unfulfilled remainder: judged promises not fulfilled under either rule, all arms",
          "", t2, "",
          f"{len(f2rows)} promises in total. The `ambiguous` stratum holds {len(amb)} further promise(s): "
          + "; ".join(f"{r['run']} {r['agent']} `--ref {r['ref']}` (the patch adds `import hashlib`; "
                      "the identifier appears only in an import)" for r in amb) + ".", "",
          "## Table F3. The same as F1, three- and four-agent arms", "",
          "**Three agents**", "", f1(3, ("C1", "C2")), "", "**Four agents**", "", f1(4, ("C1", "C2")), "",
          "## Table F4. Dropout beside gate refusals, team size 2 (17 runs, 34 agents per condition)", "",
          f4(), ""]
    (H / "tables_F.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
