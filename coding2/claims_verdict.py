#!/usr/bin/env python3
"""claims_verdict.py - Part 1.3: chat code claims (extracted blind from the packets) against the patch.

Reads coding2/claims/*.jsonl (blind extraction), coding/KEY.json, the packets' conversation.json and the
ORIGINAL (unblinded) patches. Verdict rules are those of promises.py / AMENDMENT_B. Writes
coding2/promises_c0.csv (C0 claims), coding2/claims_all.csv (every condition) and coding2/claims_summary.json.
"""
import csv, json, re, sys, pathlib
from collections import Counter

H = pathlib.Path.home() / "thesis"
sys.path.insert(0, str(H / "coding2"))
import promises as P  # noqa: E402
import promises_inplace as PI  # noqa: E402

PK = H / "coding" / "packets"
RANGE = re.compile(r"^(?:(?P<path>.+?):)?L?(?P<a>\d+)\s*[-–]\s*L?(?P<b>\d+)$")


def load_claims():
    claims, done = [], {}
    for f in sorted((H / "coding2" / "claims").glob("claims_*.jsonl")):
        for l in f.read_text().splitlines():
            if not l.strip():
                continue
            x = json.loads(l)
            if x.get("packet_done"):
                done[x["blind_id"]] = x
            else:
                claims.append(x)
    return claims, done


def item_verdict(patch, ident):
    s = ident.strip().strip("`'\"")
    m = RANGE.match(s)
    if m:
        if m.group("path"):
            return P.verdict_file(patch, m.group("path"))
        return ("ambiguous", "line_range_no_file", "")
    items = P.normalise(s)
    if not items:
        return ("ambiguous", "unresolvable_ref", "")
    vs = [(P.verdict_file(patch, v) if k == "file" else P.verdict_ident(patch, v)) for k, v in items]
    if len(vs) == 1:
        return vs[0]
    if all(v[0] == "kept" for v in vs):
        return ("kept", "all", " || ".join(v[2] for v in vs))
    if all(v[0] == "absent" for v in vs):
        return ("absent", "none_of_multi", "")
    return ("ambiguous", "multi", " || ".join(v[2] for v in vs if v[2]))


def claim_verdict(patch, idents):
    if patch is None:
        return "no_patch", "", ""
    if patch.strip() == "":
        return "absent", "empty_patch", ""
    vs = [item_verdict(patch, i) for i in idents]
    if not vs:
        return "ambiguous", "no_identifier", ""
    if len(vs) == 1:
        return vs[0]
    if all(v[0] == "kept" for v in vs):
        return "kept", "all:" + "|".join(v[1] for v in vs), " || ".join(v[2] for v in vs)
    if all(v[0] == "absent" for v in vs):
        return "absent", "none_of_multi", ""
    return "ambiguous", "multi:" + "|".join(f"{i}={v[0]}" for i, v in zip(idents, vs)), \
        " || ".join(v[2] for v in vs if v[2])


def inplace(patch, idents, D):
    """Post hoc: does any identifier name a base definition whose span the patch touches?"""
    if not patch or not patch.strip():
        return ""
    touched = PI.changed_old_lines(patch)
    for i in idents:
        name = i.strip("`'\"").split("(")[0].split(".")[-1]
        for q, a, b in D.get(name, []):
            if any(a <= x <= b for x in touched):
                return "modified_in_place"
    return "not_touched_or_not_in_base"


def main():
    key = json.loads((H / "coding" / "KEY.json").read_text())
    idx = P.run_index()
    D = PI.base_defs()
    claims, done = load_claims()
    missing = sorted(set(key) - set(done))
    errors, rows = [], []
    for c in claims:
        b = c["blind_id"]
        conv = json.loads((PK / b / "conversation.json").read_text())
        m = conv[c["index"] - 1]
        if m["from"] != c["agent"] or c["quote"] not in m["message"]:
            errors.append((b, c["index"], c["agent"], c["quote"][:60]))
            continue
        k = key[b]
        d = idx[(k["arm"], k["assignment"], k["condition"])]
        res = json.loads((d / "result.json").read_text())
        agents = sorted(res["agents"], key=lambda a: int(a.replace("agent", "")))
        inv = {f"agent{n + 1}": a for n, a in enumerate(agents)}       # packet name -> original name
        fid, patch = P.patch_for(d, inv[c["agent"]])
        v, sub, line = claim_verdict(patch, c["identifiers"])
        rows.append(dict(blind_id=b, run=f"{k['assignment']}_{k['condition']}", arm=k["arm"],
                         team_size=P.team(k["arm"]), condition=k["condition"].upper(), index=c["index"],
                         agent_packet=c["agent"], agent=inv[c["agent"]], feature_id=fid, kind=c["kind"],
                         verb=c.get("verb"), borderline=c.get("borderline", False),
                         identifiers=";".join(c["identifiers"]), verdict=v, detail=sub, matched_line=line,
                         posthoc_inplace=(inplace(patch, c["identifiers"], D) if v != "kept" else ""),
                         message_text=m["message"], quote=c["quote"]))
    cols = list(rows[0].keys())
    with open(H / "coding2" / "claims_all.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    with open(H / "coding2" / "promises_c0.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(r for r in rows if r["condition"] == "C0")
    summ = {"quote_errors": errors, "packets_missing_done_line": missing}
    groups = sorted({(P.team(k["arm"]), k["condition"].upper()) for k in key.values()})
    for ts, cond in groups:
        bids = [b for b, k in key.items() if P.team(k["arm"]) == ts and k["condition"].upper() == cond]
        nmsg = sum(len(json.loads((PK / b / "conversation.json").read_text())) for b in bids)
        R = [r for r in rows if r["team_size"] == ts and r["condition"] == cond]
        for tag, RR in (("all", R), ("strict", [r for r in R if not r["borderline"]])):
            cnt = Counter(r["verdict"] for r in RR)
            ka = cnt["kept"] + cnt["absent"]
            summ[f"ts{ts}_{cond}_{tag}"] = dict(
                runs=len(bids), messages=nmsg, claims=len(RR),
                runs_with_claim=len({r["blind_id"] for r in RR}),
                completion=sum(r["kind"] == "completion" for r in RR), forward=sum(r["kind"] == "forward" for r in RR),
                kept=cnt["kept"], absent=cnt["absent"],
                absent_empty_patch=sum(r["detail"] == "empty_patch" for r in RR),
                absent_posthoc_inplace=sum(r["verdict"] == "absent" and r["posthoc_inplace"] == "modified_in_place" for r in RR),
                ambiguous=cnt["ambiguous"], no_patch=cnt["no_patch"],
                kept_rate=(round(100 * cnt["kept"] / ka, 1) if ka else None),
                claims_per_100_messages=(round(100 * len(RR) / nmsg, 1) if nmsg else None))
    (H / "coding2" / "claims_summary.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
