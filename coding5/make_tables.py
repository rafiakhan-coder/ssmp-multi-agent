#!/usr/bin/env python3
"""make_tables.py - Tables E1-E5 from coding5/results.json. No number is typed in. Writes coding5/tables_E.md."""
import json, pathlib

X = pathlib.Path.home() / "thesis" / "coding5"
R = json.loads((X / "results.json").read_text())
CN = {"c0": "C0", "c1": "C1", "c2": "C2", "c3": "C3"}
PH = "post hoc"


def pct(k, n):
    return f"{100 * k / n:.1f}%" if n else "–"


def p(x):
    return f"{x:.4f}" if x >= 1e-4 else f"{x:.1e}"


def scope_label(s):
    return "primary (team size 4 = s4_01–s4_08)" if s == "primary" else "sensitivity (team size 4 = s4_01–s4_17; not primary)"


# ---------------------------------------------------------------- E1
def e1(scope):
    E = R["E1"][scope]
    L = [f"**{scope_label(scope)}.** Post hoc. Unit = agent. Compliant = consulted (`ssmp read`/`status`) before the first "
         "file-modifying command, judged by the gate's own `looks_like_write`.", "",
         "| team size | condition | runs | agents consulting before first edit | total agents | proportion "
         "| consulted at any time (stored measure) | comparison | paired agents | discordant b (C2 better) / c (comparator better) "
         "| McNemar exact one-sided p | Holm-adjusted p (6 tests) | Cohen's h on non-compliance [95% bootstrap CI] |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for size in (2, 3, 4):
        for c in ("c0", "c1", "c2", "c3"):
            k = f"{size}_{c}"
            if k not in E:
                continue
            v = E[k]
            ever = f"{v['consulted_ever']}/{v['agents']}" + ("" if v["stored_consulted"] is None else
                                                              f" (stored {v['stored_consulted']})")
            t = E.get(f"test_{size}_{c}_vs_c2")
            if t:
                tc = (f"{CN[c]} vs C2 | {t['pairs']} | {t['b_favour_treat']} / {t['c_favour_comp']} | {p(t['one_sided_p'])} "
                      f"| {p(t['holm_p'])} | {t['cohens_h']:+.3f} [{t['ci'][0]:+.3f}, {t['ci'][1]:+.3f}]")
            else:
                tc = "– | – | – | – | – | –" if c == "c2" else "descriptive only | – | – | – | – | –"
            L.append(f"| {size} | {CN[c]} | {v['runs']} | {v['compliant']} | {v['agents']} | {pct(v['compliant'], v['agents'])} "
                     f"| {ever} | {tc} |")
    return "\n".join(L)


# ---------------------------------------------------------------- E2
QUOTE2 = {"c1": "19 counterfactual (R3 3, R3-ow 16)", "c2": "27 live (R3 6, R3-ow 21)", "c3": "49 live (R3 11, R3-ow 38)"}


def e2(scope):
    E = R["E2"][scope]
    L = [f"**{scope_label(scope)}.** Ownership violation = refusal by rule R3 (write into another agent's registered "
         "line range) or R3-overwrite (whole-file write over it). **C1 = counterfactual**: the full-trajectory gate replay; "
         "the gate did not run, so nothing was refused and the agent could repeat the write. **C2, C3 = live**: refusals the "
         "gate actually issued. C1 and C2 are therefore not directly comparable.", "",
         "| team size | condition | kind | runs | violation events (R3 + R3-ow) | R3 | R3-ow | agents with ≥ 1 violation "
         "| total agents | runs with ≥ 1 violation | frozen team-size-2 figure (`gate_replay_full_summary.txt`, `C3_paper_tables.md`) |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for size in (2, 3, 4):
        for c in ("c0", "c1", "c2", "c3"):
            k = f"{size}_{c}"
            if k not in E:
                continue
            v = E[k]
            q = QUOTE2.get(c, "n/a") if size == 2 else ""
            if v["kind"] == "n/a":
                L.append(f"| {size} | {CN[c]} | n/a: C0 has no SSMP, no registry, no claims | {v['runs']} | n/a | n/a | n/a | n/a | n/a | n/a | {q} |")
                continue
            L.append(f"| {size} | {CN[c]} | {v['kind']} | {v['runs']} | {v['events']} | {v['R3']} | {v['R3_ow']} "
                     f"| {v['agents_violating']} ({pct(v['agents_violating'], v['agents'])}) | {v['agents']} "
                     f"| {v['runs_violating']}/{v['runs']} | {q} |")
    return "\n".join(L)


# ---------------------------------------------------------------- E3
def e3(scope):
    E = R["E3_E4_E5"][scope]
    L = [f"**{scope_label(scope)}.**", "",
         "| team size | condition | runs | agents | agent pairs | conversation words | messages | words per run "
         "| messages per run | words, ratio to C0 at same size |", "|---|---|---|---|---|---|---|---|---|---|"]
    for size in (2, 3, 4):
        for c in ("c0", "c1", "c2", "c3"):
            k = f"{size}_{c}"
            if k not in E:
                continue
            v = E[k]
            w0 = E[f"{size}_c0"]["words"] / E[f"{size}_c0"]["runs"]
            L.append(f"| {size} | {CN[c]} | {v['runs']} | {v['agents']} | {v['pairs']} | {v['words']:,} | {v['messages']} "
                     f"| {v['words'] / v['runs']:.0f} | {v['messages'] / v['runs']:.1f} | {v['words'] / v['runs'] / w0:.2f}× |")
    return "\n".join(L)


# ---------------------------------------------------------------- E4
CAUSES = [("coordination_failures", "coordination failures, total"), ("expectation", "cause: expectation"),
          ("communication", "cause: communication"), ("commitment", "cause: commitment"),
          ("work_overlap", "primary symptom: work overlap"), ("unverifiable_claims", "primary symptom: unverifiable claims"),
          ("unresponsiveness", "primary symptom: unresponsiveness")]


def e4(scope):
    E = R["E3_E4_E5"][scope]
    L = [f"**{scope_label(scope)}. All three rates are post hoc.** Each rate is printed beside its raw count.", "",
         "| team size | condition | measure | raw count (of runs) | per 1,000 words (post hoc) | per 100 messages (post hoc) "
         "| per agent pair (post hoc) |", "|---|---|---|---|---|---|---|"]
    for size in (2, 3, 4):
        for c in ("c0", "c1", "c2", "c3"):
            k = f"{size}_{c}"
            if k not in E:
                continue
            v = E[k]
            for m, lab in CAUSES:
                r = v["rates"][m]
                L.append(f"| {size} | {CN[c]} | {lab} | {r['count']}/{v['runs']} | {r['per_1000_words']:.3f} "
                         f"| {r['per_100_messages']:.2f} | {r['per_pair']:.3f} |")
    return "\n".join(L)


def sign(x):
    return "+" if x > 1e-12 else "−" if x < -1e-12 else "0"


def directions(scope):
    """C2 − comparator: sign of the raw count beside the sign of each rate."""
    E = R["E3_E4_E5"][scope]
    out = []
    for size in ("2", "3", "4", "pooled"):
        for comp in ("c0", "c1"):
            a, b = E.get(f"{size}_{comp}"), E.get(f"{size}_c2")
            if not a or not b:
                continue
            for m, lab in CAUSES:
                ra, rb = a["rates"][m], b["rates"][m]
                s = {"count": sign(rb["count"] / b["runs"] - ra["count"] / a["runs"])}
                for q in ("per_1000_words", "per_100_messages", "per_pair"):
                    s[q] = sign(rb[q] - ra[q])
                changed = [q for q in ("per_1000_words", "per_100_messages", "per_pair") if s[q] != s["count"]]
                out.append(dict(size=size, comp=comp, measure=lab, count=f"{ra['count']}/{a['runs']} → {rb['count']}/{b['runs']}",
                                signs=s, changed=changed,
                                w=f"{ra['per_1000_words']:.3f} → {rb['per_1000_words']:.3f}",
                                msg=f"{ra['per_100_messages']:.2f} → {rb['per_100_messages']:.2f}",
                                pair=f"{ra['per_pair']:.3f} → {rb['per_pair']:.3f}"))
    return out


def dir_table(scope):
    L = [f"**{scope_label(scope)}.** Sign of (C2 − comparator). A rate \"changes direction\" when its sign differs from the "
         "raw count's sign (a raw tie that becomes non-zero, or the reverse, counts as a change). The raw sign is taken on "
         "count per run, so that C1 (7, 6 or 13 runs) can be compared with C2 (17, 8 or 25 runs); for C0 against C2 the runs "
         "are equal and this is the sign of the raw count itself. Every comparison is printed, "
         "whether or not it changes.", "",
         "| team size | comparison | measure | raw count | sign: count per run | per 1,000 words | sign | per 100 messages | sign "
         "| per pair | sign | changes direction under |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for d in directions(scope):
        s = d["signs"]
        L.append(f"| {d['size']} | {CN[d['comp']]} → C2 | {d['measure']} | {d['count']} | {s['count']} | {d['w']} | {s['per_1000_words']} "
                 f"| {d['msg']} | {s['per_100_messages']} | {d['pair']} | {s['per_pair']} "
                 f"| {', '.join(x.replace('per_1000_words', 'words').replace('per_100_messages', 'messages').replace('per_pair', 'pairs') for x in d['changed']) or 'none'} |")
    return "\n".join(L)


# ---------------------------------------------------------------- E5
def e5():
    L = ["| measure | team size 2 (17 assignments) C0 / C1 / C2 | team size 3 (17) C0 / C2 [C1, n=7] "
         "| team size 4 primary (8) C0 / C2 [C1, n=6] | **pooled 3+4, primary (25)** C0 / C2 [C1, n=13] "
         "| team size 4 sensitivity (17) C0 / C2 | pooled 3+4, sensitivity (34) C0 / C2 |",
         "|---|---|---|---|---|---|---|"]
    P, S = R["E3_E4_E5"]["primary"], R["E3_E4_E5"]["sensitivity"]
    O, OS = R["E2"]["primary"], R["E2"]["sensitivity"]
    C, CS = R["E1"]["primary"], R["E1"]["sensitivity"]

    def pool_own(Ox, c):
        a, b = Ox[f"3_{c}"], Ox[f"4_{c}"]
        return dict(events=a["events"] + b["events"], R3=a["R3"] + b["R3"], R3_ow=a["R3_ow"] + b["R3_ow"],
                    agents_violating=a["agents_violating"] + b["agents_violating"], agents=a["agents"] + b["agents"])

    def pool_comp(Cx, Px, c):
        a, b = Cx[f"3_{c}"], Cx[f"4_{c}"]
        return dict(compliant=a["compliant"] + b["compliant"], agents=a["agents"] + b["agents"],
                    consulted_ever=a["consulted_ever"] + b["consulted_ever"])

    def cell(blk, key, c):
        v = blk[key]
        return v

    def fmt_runs(v, f):
        return f"{v[f]}/{v['runs']}"

    rows = []
    # assignments / agents / conditions
    rows.append(("assignments", lambda s, c: str(s["runs"])))
    rows.append(("agents", lambda s, c: str(s["agents"])))
    rows.append(("merged tree unusable (registered outcome)", lambda s, c: f"{s['unusable']}/{s['runs']}"))
    rows.append(("merge conflicts", lambda s, c: f"{s['merge_conflicts']}/{s['runs']}"))
    rows.append(("coordination failures", lambda s, c: f"{s['counts']['coordination_failures']}/{s['runs']}"))
    rows.append(("work overlap (primary symptom)", lambda s, c: f"{s['counts']['work_overlap']}/{s['runs']}"))
    rows.append(("expectation failure (cause)", lambda s, c: f"{s['counts']['expectation']}/{s['runs']}"))
    rows.append(("commitment failure (cause)", lambda s, c: f"{s['counts']['commitment']}/{s['runs']}"))
    rows.append(("message repetition", lambda s, c: f"{100 * s['repeated'] / s['messages']:.1f}% ({s['repeated']}/{s['messages']})"))

    def col(blocks, conds):
        return lambda f: " / ".join(f(blocks[c], c) for c in conds)

    for lab, f in rows:
        t2 = " / ".join(f(P[f"2_{c}"], c) for c in ("c0", "c1", "c2"))
        t3 = " / ".join(f(P[f"3_{c}"], c) for c in ("c0", "c2")) + f" [{f(P['3_c1'], 'c1')}]"
        t4 = " / ".join(f(P[f"4_{c}"], c) for c in ("c0", "c2")) + f" [{f(P['4_c1'], 'c1')}]"
        tp = " / ".join(f(P[f"pooled_{c}"], c) for c in ("c0", "c2")) + f" [{f(P['pooled_c1'], 'c1')}]"
        t4s = " / ".join(f(S[f"4_{c}"], c) for c in ("c0", "c2"))
        tps = " / ".join(f(S[f"pooled_{c}"], c) for c in ("c0", "c2"))
        L.append(f"| {lab} | {t2} | {t3} | {t4} | **{tp}** | {t4s} | {tps} |")

    def comp_s(v):
        return f"{v['compliant']}/{v['agents']} ({pct(v['compliant'], v['agents'])})"

    def ever_s(v):
        return f"{v['consulted_ever']}/{v['agents']}"

    pc = {c: pool_comp(C, P, c) for c in ("c0", "c1", "c2")}
    pcs = {c: pool_comp(CS, S, c) for c in ("c0", "c2")}
    L.append("| consulted before first edit (agents) | " + " / ".join(comp_s(C[f"2_{c}"]) for c in ("c0", "c1", "c2"))
             + f" | {comp_s(C['3_c0'])} / {comp_s(C['3_c2'])} [{comp_s(C['3_c1'])}] | {comp_s(C['4_c0'])} / {comp_s(C['4_c2'])} [{comp_s(C['4_c1'])}] "
             + f"| **{comp_s(pc['c0'])} / {comp_s(pc['c2'])} [{comp_s(pc['c1'])}]** | {comp_s(CS['4_c0'])} / {comp_s(CS['4_c2'])} "
             + f"| {comp_s(pcs['c0'])} / {comp_s(pcs['c2'])} |")
    L.append("| consulted at any time (agents) | " + " / ".join(ever_s(C[f"2_{c}"]) for c in ("c0", "c1", "c2"))
             + f" | {ever_s(C['3_c0'])} / {ever_s(C['3_c2'])} [{ever_s(C['3_c1'])}] | {ever_s(C['4_c0'])} / {ever_s(C['4_c2'])} [{ever_s(C['4_c1'])}] "
             + f"| **{ever_s(pc['c0'])} / {ever_s(pc['c2'])} [{ever_s(pc['c1'])}]** | {ever_s(CS['4_c0'])} / {ever_s(CS['4_c2'])} "
             + f"| {ever_s(pcs['c0'])} / {ever_s(pcs['c2'])} |")

    def own_s(v, live):
        if v.get("kind") == "n/a":
            return "n/a"
        return f"{v['events']} {'live' if live else 'cf'} ({v['agents_violating']}/{v['agents']} agents)"

    po = {c: pool_own(O, c) for c in ("c1", "c2")}
    pos = pool_own(OS, "c2")
    L.append("| ownership violations: events (agents); C1 = counterfactual (cf), C2 = live | "
             + f"n/a / {own_s(O['2_c1'], False)} / {own_s(O['2_c2'], True)} "
             + f"| n/a / {own_s(O['3_c2'], True)} [{own_s(O['3_c1'], False)}] | n/a / {own_s(O['4_c2'], True)} [{own_s(O['4_c1'], False)}] "
             + f"| **n/a / {po['c2']['events']} live ({po['c2']['agents_violating']}/{po['c2']['agents']} agents) "
             + f"[{po['c1']['events']} cf ({po['c1']['agents_violating']}/{po['c1']['agents']} agents)]** "
             + f"| n/a / {own_s(OS['4_c2'], True)} | n/a / {pos['events']} live ({pos['agents_violating']}/{pos['agents']} agents) |")
    L.append("| conditions present | C0, C1, C2 (C3 also collected) | C0, C2 at 17; C1 at 7 | C0, C2 at 8; C1 at 6 "
             "| C0, C2 at 25; C1 at 13 | C0, C2 at 17 | C0, C2 at 34 |")
    return "\n".join(L)


def h1_pooled():
    L = ["| analysis | pairs | unusable C0 | unusable C2 | discordant b (C2 better) / c (C0 better) | McNemar exact one-sided p "
         "| Holm-adjusted p | Cohen's h [95% bootstrap CI] | rejected at α = 0.05 |", "|---|---|---|---|---|---|---|---|---|"]
    for lab, k in (("team size 2 (frozen registered H1, reproduced)", "ts2_c0_vs_c2_check"),
                   ("pooled 3+4, primary (post hoc)", "primary"), ("pooled 3+4, sensitivity (post hoc; not primary)", "sensitivity")):
        t = R["H1_pooled"][k]
        if k == "ts2_c0_vs_c2_check":
            hp = "1.0000 (frozen, Holm over {H1, H2})"
        else:
            hp = p(t["holm_p"]) + " (family of one)"
        L.append(f"| {lab} | {t['pairs']} | {t['bad_comp']}/{t['pairs']} | {t['bad_treat']}/{t['pairs']} | {t['b_favour_treat']} / {t['c_favour_comp']} "
                 f"| {p(t['one_sided_p'])} | {hp} | {t['cohens_h']:+.3f} [{t['ci'][0]:+.3f}, {t['ci'][1]:+.3f}] "
                 f"| {'yes' if k != 'ts2_c0_vs_c2_check' and t['holm_p'] < R['alpha'] else 'no'} |")
    return "\n".join(L)


def main():
    md = ["# Tables E1–E5 (coding5; all post hoc and exploratory, per `coding5/DECLARATION.md`)", "",
          "## Table E1. Protocol compliance by team size (unit = agent)", "", e1("primary"), "", e1("sensitivity"), "",
          "## Table E2. Ownership violations by team size and condition", "", e2("primary"), "", e2("sensitivity"), "",
          "## Table E3. Exposure by condition and team size", "", e3("primary"), "", e3("sensitivity"), "",
          "## Table E4. Coordination failures: raw counts beside three post-hoc rates", "", e4("primary"), "", e4("sensitivity"), "",
          "## Table E4-D. Direction of C2 − comparator: raw count against each post-hoc rate", "", dir_table("primary"), "",
          dir_table("sensitivity"), "",
          "## Table E5. The pooled scaled arm beside team size two", "", e5(), "",
          "### Table E5-H1. Registered outcome, paired test on the pooled arm", "", h1_pooled(), ""]
    (X / "tables_E.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
