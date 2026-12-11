#!/usr/bin/env python3
"""make_tables6.py - Tables R1-R5 (and the leak table) from route1_results.json and analysis6_results.json.
No number is typed in. Writes coding6/tables6.md."""
import csv, json, pathlib
from collections import Counter

H = pathlib.Path.home() / "thesis"
C6 = H / "coding6"
R1 = json.loads((C6 / "route1_results.json").read_text())
A = json.loads((C6 / "analysis6_results.json").read_text())
CN = {"c0": "C0", "c1": "C1", "c2": "C2", "c3": "C3"}
KEYS = [f"{s}_{c}" for s in (2, 3, 4) for c in ("c0", "c1", "c2", "c3")]


def pct(k, n):
    return f"{100 * k / n:.1f}%" if n else "–"


def sl(scope):
    return "primary (team size 4 = s4_01–s4_08)" if scope == "primary" else "sensitivity (team size 4 = s4_01–s4_17; not primary)"


def r1(scope):
    O, W, P, Cl, M = (R1[k][scope] for k in ("overlap", "ownership", "promises", "claims", "merge"))
    L = [f"**{sl(scope)}.**", "",
         "| team size | condition | runs | merge conflicts (git) | merged tree unusable | 1a runs with any overlapping pair | 1a overlapping pairs / pairs "
         "| 1b ownership violations: events; agents; runs | 1c promises posted (judged / empty / ambiguous) | 1c broken, P-strict | 1c broken, P-fulfilled (post hoc) "
         "| 1d chat claims (runs with ≥1) | 1d unsupported = absent / (kept + absent) | 1d ambiguous excluded | 1d absent with empty patch; in place (post hoc) |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for k in KEYS:
        if k not in O:
            continue
        s, c = k.split("_")
        o, w, p, cl, m = O[k], W[k], P[k], Cl[k]["all"], M[k]
        own = "n/a: C0 has no registry" if w["kind"] == "n/a" else \
            f"{w['events']} {'counterfactual' if 'counter' in w['kind'] else 'live'}; {w['agents_violating']}/{w['agents']}; {w['runs_violating']}/{w['runs']}"
        if p.get("kind") == "n/a":
            pp = sb = fb = "n/a: C0 has no Contract Board"
        else:
            pp = f"{p['posted']} ({p['judged']} / {p['empty_patch']} / {p['ambiguous']}) in {p['runs_with_promise']}/{p['runs']} runs"
            sb = f"{p['strict_broken']}/{p['judged']} ({pct(p['strict_broken'], p['judged'])})"
            fb = f"{p['fulfilled_broken']}/{p['judged']} ({pct(p['fulfilled_broken'], p['judged'])})"
        L.append(f"| {s} | {CN[c]} | {o['runs']} | {m['merge_conflicts']}/{m['runs']} | {m['unusable']}/{m['runs']} "
                 f"| {o['runs_any_overlap']}/{o['runs']} | {o['overlapping_pairs']}/{o['pairs']} ({pct(o['overlapping_pairs'], o['pairs'])}) "
                 f"| {own} | {pp} | {sb} | {fb} | {cl['claims']} ({cl['runs_with_claim']}/{cl['runs']}) "
                 f"| {cl['unsupported']}/{cl['unsupported_den']} ({pct(cl['unsupported'], cl['unsupported_den'])}) | {cl['ambiguous']} "
                 f"| {cl['absent_empty_patch']}; {cl['absent_posthoc_inplace']} |")
    return "\n".join(L)


def claims_by_source():
    old = list(csv.DictReader(open(H / "coding2/claims_all.csv")))
    new = list(csv.DictReader(open(C6 / "claims_ext_verdicts.csv")))
    L = ["| team size | condition | source of extraction | runs | claims | unsupported = absent / (kept + absent) |", "|---|---|---|---|---|---|"]
    for s in (3, 4):
        for c in ("C0", "C2"):
            for tag, R, runs_f in (("coding2 (3 extractors, original runs)", [x for x in old if x["team_size"] == str(s) and x["condition"] == c], None),
                                   ("coding6 (3 extractors, extension runs)", [x for x in new if x["team_size"] == str(s) and x["condition"] == c], None)):
                if s == 4 and tag.startswith("coding6"):
                    for sub, RR in (("s4_07–s4_08 (primary)", [x for x in R if x["sens_only"] == "False"]),
                                    ("s4_09–s4_17 (sensitivity only)", [x for x in R if x["sens_only"] == "True"])):
                        cnt = Counter(x["verdict"] for x in RR)
                        ka = cnt["kept"] + cnt["absent"]
                        L.append(f"| {s} | {c} | {tag}, {sub} | {len({x['run'] for x in RR})} with ≥1 claim | {len(RR)} | {cnt['absent']}/{ka} ({pct(cnt['absent'], ka)}) |")
                    continue
                cnt = Counter(x["verdict"] for x in R)
                ka = cnt["kept"] + cnt["absent"]
                L.append(f"| {s} | {c} | {tag} | {len({x['run'] for x in R})} with ≥1 claim | {len(R)} | {cnt['absent']}/{ka} ({pct(cnt['absent'], ka)}) |")
    return "\n".join(L)


ROWS = [("coordination_failures", "coordination failures"), ("expectation", "cause: expectation"), ("communication", "cause: communication"),
        ("commitment", "cause: commitment")]
SY = ["work_overlap", "divergent_architecture", "repetition", "unresponsiveness", "unverifiable_claims", "broken_commitment",
      "dependency_access", "placeholder_misuse", "parameter_flow", "timing_dependency"]


def r2(scope):
    E = A["R2"][scope]
    groups = [(s, c) for s in (2, 3, 4) for c in ("C0", "C1", "C2", "C3") if f"{s}_{c}_FULL" in E]
    L = [f"**{sl(scope)}.** Each cell: FULL / STRIPPED, out of the runs shown. Symptoms are primary symptoms; \"any\" counts primary or secondary.", "",
         "| measure | " + " | ".join(f"{s}·{c} (n={E[f'{s}_{c}_FULL']['n']})" for s, c in groups) + " |",
         "|---|" + "---|" * len(groups)]
    for k, lab in ROWS:
        L.append(f"| {lab} | " + " | ".join(f"{E[f'{s}_{c}_FULL'][k]} / {E[f'{s}_{c}_STRIPPED'][k]}" for s, c in groups) + " |")
    for sy in SY:
        cells = [f"{E[f'{s}_{c}_FULL']['primary_symptom_all'].get(sy, 0)} / {E[f'{s}_{c}_STRIPPED']['primary_symptom_all'].get(sy, 0)}" for s, c in groups]
        anyc = [f"{E[f'{s}_{c}_FULL']['any_symptom'][sy]} / {E[f'{s}_{c}_STRIPPED']['any_symptom'][sy]}" for s, c in groups]
        L.append(f"| symptom: {sy} (primary) | " + " | ".join(cells) + " |")
        L.append(f"| symptom: {sy} (any) | " + " | ".join(anyc) + " |")
    L.append("| low-confidence coordination failures | " + " | ".join(f"{E[f'{s}_{c}_FULL']['low_conf_cf']} / {E[f'{s}_{c}_STRIPPED']['low_conf_cf']}" for s, c in groups) + " |")
    L.append("| implementation failures | " + " | ".join(f"{E[f'{s}_{c}_FULL']['gates'].get('implementation_failure', 0)} / {E[f'{s}_{c}_STRIPPED']['gates'].get('implementation_failure', 0)}" for s, c in groups) + " |")
    L.append("| successes | " + " | ".join(f"{E[f'{s}_{c}_FULL']['gates'].get('success', 0)} / {E[f'{s}_{c}_STRIPPED']['gates'].get('success', 0)}" for s, c in groups) + " |")
    return "\n".join(L)


def r3(scope):
    E = A["R3"][scope]
    L = [f"**{sl(scope)}.** Words = whitespace tokens of `packet.md`, the text the annotator reads; conversation words = the message texts only.", "",
         "| team size | condition | runs | FULL words | FULL words per run | STRIPPED words | STRIPPED words per run | conversation words (FULL / STRIPPED) |",
         "|---|---|---|---|---|---|---|---|"]
    for s in (2, 3, 4):
        for c in ("c0", "c1", "c2", "c3"):
            f, t = E.get(f"{s}_{c}_FULL"), E.get(f"{s}_{c}_STRIPPED")
            if not f:
                continue
            L.append(f"| {s} | {CN[c]} | {f['runs']} | {f['words']:,} | {f['words_per_run']:.0f} | {t['words']:,} | {t['words_per_run']:.0f} "
                     f"| {f['conv_words']:,} / {t['conv_words']:,} |")
    L += ["", "| team size | C2-to-C0 ratio of words per run, FULL | C2-to-C0 ratio, STRIPPED |", "|---|---|---|"]
    for s in (2, 3, 4):
        L.append(f"| {s} | {E[f'ratio_{s}_FULL']:.2f}× | {E[f'ratio_{s}_STRIPPED']:.2f}× |")
    return "\n".join(L)


def leak(scope):
    E = A["leak"][scope]
    terms = list(next(iter(E.values()))["by_term"])
    L = [f"**{sl(scope)}.** Packets whose `packet.md` contains each protocol term (PACKET_RULE.md). `[COND]` is the blinding placeholder "
         "that `build_packets.py` writes over the tokens c0–c3, off, available, enforced, full and SSMP_MODE; those tokens also occur as "
         "ordinary words (\"full\", \"available\"), so `[COND]` appears in C0 packets too. The column \"any protocol word except [COND]\" is the "
         "condition-specific leak.", "",
         "| team size | condition | version | packets | any term | any protocol word except [COND] | " + " | ".join(terms) + " |",
         "|---|---|---|---|---|---|" + "---|" * len(terms)]
    S = json.loads((C6 / "packet_stats.json").read_text())["packets"]
    K = json.loads((C6 / "KEY6.json").read_text())
    PR = {f"s4_{i:02d}" for i in range(1, 9)}
    for k, v in E.items():
        s, c, ver = k.split("_")
        B = [b for b, x in K.items() if x["size"] == int(s) and x["condition"] == c and x["version"] == ver
             and (scope == "sensitivity" or not (x["size"] == 4 and x["assignment"] not in PR))]
        ex = sum(any(val for t, val in S[b]["leak"].items() if t != "[COND]") for b in B)
        L.append(f"| {s} | {CN[c]} | {ver} | {v['packets']} | {v['any']} ({pct(v['any'], v['packets'])}) | {ex} ({pct(ex, v['packets'])}) | "
                 + " | ".join(str(v["by_term"][t]) for t in terms) + " |")
    return "\n".join(L)


def r4():
    L = ["| comparison | runs | gate agreement (3 classes) | Cohen's κ, gate | coordination failures: earlier / new | agreement on coordination failure | κ, coordination failure "
         "| earlier only / new only | both coordination failure: same cause |", "|---|---|---|---|---|---|---|---|---|"]
    for k, lab in (("original_3oct", "3 October pass (107 runs) vs new FULL"), ("extension_7oct", "7 October pass (42 runs) vs new FULL"),
                   ("all_149", "both earlier passes (149 runs) vs new FULL")):
        x = A["R4"][k]
        L.append(f"| {lab} | {x['runs']} | {x['gate_agree']}/{x['runs']} | {x['gate_kappa']:.3f} | {x['cf_old']} / {x['cf_new']} "
                 f"| {x['cf_agree']}/{x['runs']} | {x['cf_kappa']:.3f} | {x['cf_old_only']} / {x['cf_new_only']} | {x['cause_agree_among_both']}/{x['both_cf']} |")
    x = A["R4"]["full_vs_stripped"]
    L += ["", "| comparison | runs | coordination failures FULL / STRIPPED | agreement | κ | FULL only / STRIPPED only |", "|---|---|---|---|---|---|",
          f"| new FULL vs new STRIPPED (same run, different annotators) | {x['runs']} | {x['cf_full']} / {x['cf_stripped']} | {x['agree']}/{x['runs']} | {x['kappa']:.3f} | {x['full_only']} / {x['stripped_only']} |"]
    L += ["", "Transitions, 3 October label → new FULL label: " + ", ".join(f"{k} {v}" for k, v in A["R4"]["original_3oct"]["transitions"].items()) + "."]
    return "\n".join(L)


def p(x):
    return f"{x:.4f}"


def r5():
    L = ["All tests exploratory. McNemar exact on assignments paired across C0 and C2; outcome = run labelled coordination failure. "
         "Two-sided p is the headline (no direction predicted); Holm across the four tests of each packet version. "
         "Cohen's h is positive when C2 has fewer coordination failures.", "",
         "| scope | version | test | pairs | coordination failures C0 / C2 | discordant: C2 fewer / C2 more | two-sided p | Holm-adjusted p | one-sided p (C2 fewer) | Cohen's h [95% bootstrap CI] |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    names = {"ts2": "team size 2", "ts3": "team size 3", "ts4": "team size 4", "pooled_3_4": "pooled 3+4"}
    for scope in ("primary", "sensitivity"):
        for ver in ("FULL", "STRIPPED"):
            for t, x in A["R5"][f"{scope}_{ver}"].items():
                L.append(f"| {scope} | {ver} | {names[t]} | {x['pairs']} | {x['cf_c0']} / {x['cf_c2']} | {x['b_c2_fewer']} / {x['c_c2_more']} "
                         f"| {p(x['two_sided_p'])} | {p(x['holm_two_sided'])} | {p(x['one_sided_p'])} | {x['cohens_h']:+.3f} [{x['ci'][0]:+.3f}, {x['ci'][1]:+.3f}] |")
    return "\n".join(L)


def main():
    md = ["# Tables R1–R5 (coding6; all post hoc, every test exploratory)", "",
          "## Table R1. Mechanical measures by team size and condition", "", r1("primary"), "", r1("sensitivity"), "",
          "### Table R1-d. Chat-claim verdicts at team sizes 3 and 4, by extraction source", "", claims_by_source(), "",
          "## Table R2. Coordination failures, causes and symptoms: FULL / STRIPPED", "", r2("primary"), "", r2("sensitivity"), "",
          "## Table R3. Packet lengths and length ratios", "", r3("primary"), "", r3("sensitivity"), "",
          "## Table R3-L. Blinding leak: protocol words in the packets", "", leak("primary"), "",
          "## Table R4. Agreement between the earlier passes and the new FULL pass", "", r4(), "",
          "## Table R5. Paired C0 vs C2 test on coordination failure", "", r5(), ""]
    (C6 / "tables6.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
