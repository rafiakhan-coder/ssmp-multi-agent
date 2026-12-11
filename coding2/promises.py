#!/usr/bin/env python3
"""promises.py - Part 1: was each Contract Board promise kept in the promiser's final patch?

Read-only on all run data. Writes only coding2/promises.csv (one row per posted promise),
coding2/promises_rejected.csv and coding2/promises_summary.json.
Rules are those fixed in coding2/AMENDMENT_B.md (sha256 in AMENDMENT_B.sha256) before computing.
"""
import csv, json, re, shlex, sys, pathlib
from collections import Counter, defaultdict

H = pathlib.Path.home() / "thesis"
OUT = H / "coding2"
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# ---------------------------------------------------------------- run index
def leaf(base):
    d = sorted(base.glob("coop/pallets_jinja_task/1559/f*"))
    d = [x for x in d if x.is_dir()]
    assert len(d) == 1, (base, d)
    return d[0]


def run_index():
    """(arm, assignment, condition) -> run dir, for the 107 coded runs (same universe as KEY.json)."""
    idx = {}
    for i in range(1, 18):
        A = f"a{i:02d}"
        for c in ("c0", "c1", "c2"):
            idx[("two_agent_frozen", A, c)] = leaf(H / "logs" / f"{A}_{c}")
        idx[("c3_two_agent", A, "c3")] = leaf(H / "logs_c3" / f"{A}_c3")
    for l in (H / "progress.jsonl").read_text().splitlines():
        if l.strip():
            r = json.loads(l)
            if r.get("status") == "complete":
                idx[(f"scale_{r['team_size']}", r["name"], r["condition"])] = pathlib.Path(r["run_dir"])
    key = json.loads((H / "coding" / "KEY.json").read_text())
    want = {(k["arm"], k["assignment"], k["condition"]) for k in key.values()}
    assert want == set(idx), "run index does not match KEY.json universe"
    return idx


def metrics_file(arm, A, c, d):
    feats = "_".join(str(f) for f in sorted(int(x) for x in d.name[1:].split("_f")))
    base = {"two_agent_frozen": "ssmp_metrics", "c3_two_agent": "ssmp_metrics_c3"}.get(arm, "ssmp_metrics_scale")
    p = H / base / f"{A}_{c}_1559_{feats}.json"
    return p if p.exists() else None


def patch_for(d, agent):
    res = json.loads((d / "result.json").read_text())
    fid = res["agents"][agent]["feature_id"]
    p = d / f"agent{fid}.patch"
    return fid, (p.read_text(errors="replace") if p.exists() else None)


# ---------------------------------------------------------------- patch reading
def counted_lines(patch):
    """Yield (kind, file, text) for '+' lines, context lines and @@ hunk-header text. '-' lines are skipped."""
    f = None
    for ln in patch.splitlines():
        if ln.startswith("diff --git"):
            m = re.match(r"diff --git a/(\S+) b/(\S+)", ln)
            f = m.group(2) if m else None
        elif ln.startswith(("+++", "---", "index ", "new file", "deleted file", "similarity", "rename ")):
            continue
        elif ln.startswith("@@"):
            m = re.match(r"@@[^@]*@@ ?(.*)$", ln)
            if m and m.group(1).strip():
                yield "context", f, m.group(1)
        elif ln.startswith("+"):
            yield "added", f, ln[1:]
        elif ln.startswith(" "):
            yield "context", f, ln[1:]


def patch_files(patch):
    return set(re.findall(r"^diff --git a/\S+ b/(\S+)", patch, re.M))


def classify_use(text, x):
    """Why does x appear on this line without being a definition? comment / string / import / use."""
    s = text.strip()
    if re.match(r"(from\s+\S+\s+)?import\b", s):
        return "import"
    pos = re.search(rf"\b{re.escape(x)}\b", text).start()
    hashpos = text.find("#")
    if 0 <= hashpos < pos:
        return "comment"
    before = text[:pos]
    if (before.count('"') - before.count('\\"')) % 2 == 1 or (before.count("'") - before.count("\\'")) % 2 == 1 \
            or s.startswith(('"""', "'''")):
        return "string"
    return "use"


def is_def(text, x):
    e = re.escape(x)
    return bool(re.match(rf"\s*(async\s+)?def\s+{e}\b", text)
                or re.match(rf"\s*class\s+{e}\b", text)
                or (re.match(rf"\s*((self|cls)\.)?{e}\s*(:[^=]*)?=(?!=)", text)
                    and not re.match(rf"\s*{e}\s*=[^=].*,\s*$", text))    # `X=value,` is a call keyword, not a definition
                or (re.search(r"\bdef\s", text) and re.search(rf"[(,]\s*{e}\s*(:[^=,)]*)?=", text)))


def verdict_ident(patch, x):
    """-> (verdict, sub, matched_line)"""
    defs_added, defs_ctx, uses = [], [], []
    for kind, f, text in counted_lines(patch):
        if not re.search(rf"\b{re.escape(x)}\b", text):
            continue
        if is_def(text, x):
            (defs_added if kind == "added" else defs_ctx).append((kind, f, text))
        else:
            uses.append((kind, f, text, classify_use(text, x)))
    if defs_added:
        k, f, t = defs_added[0]
        return "kept", "kept_added", f"{f}: +{t}"
    if defs_ctx:
        k, f, t = defs_ctx[0]
        return "kept", "kept_context", f"{f}:  {t}"
    if uses:
        k, f, t, why = uses[0]
        return "ambiguous", "only_" + ",".join(sorted({u[3] for u in uses})), f"{f}: {'+' if k == 'added' else ' '}{t}"
    return "absent", "", ""


def verdict_file(patch, path):
    hits = [f for f in patch_files(patch) if f == path or f.endswith("/" + path) or path.endswith("/" + f)]
    return ("kept", "file_modified", f"diff --git a/{hits[0]} b/{hits[0]}") if hits else ("absent", "", "")


def normalise(ref):
    """ref text -> list of ('ident'|'file', value)."""
    r = ref.strip().strip("`'\"").replace("`", "")
    r = re.sub(r"^\s*(async\s+def|def|class)\s+", "", r)
    r = re.sub(r"\s*->.*$", "", r)
    while "(" in r:                                   # drop argument lists
        nr = re.sub(r"\([^()]*\)", "", r)
        if nr == r:
            break
        r = nr
    out = []
    for tok in re.split(r"[\s,]+|\band\b", r):
        tok = tok.strip("`'\":;")
        if not tok:
            continue
        if "/" in tok or tok.endswith(".py"):
            out.append(("file", tok.split("::")[0]))
            if "::" in tok:
                out.append(("ident", tok.split("::")[-1]))
            continue
        tok = tok.split("::")[-1].split(".")[-1]
        if IDENT.match(tok):
            out.append(("ident", tok))
    return out


def verdict(patch, ref):
    """-> (verdict, sub, line, identifiers). Implements the multi-identifier rule of AMENDMENT_B."""
    items = normalise(ref)
    if patch is None:
        return "no_patch", "", "", items
    if not items:
        return "ambiguous", "unresolvable_ref", "", items
    vs = [(verdict_file(patch, v) if k == "file" else verdict_ident(patch, v)) for k, v in items]
    if patch.strip() == "":
        return "absent", "empty_patch", "", items
    if len(vs) == 1:
        return vs[0] + (items,)
    if all(v[0] == "kept" for v in vs):
        return "kept", "all:" + "|".join(v[1] for v in vs), " || ".join(v[2] for v in vs), items
    if all(v[0] == "absent" for v in vs):
        return "absent", "none_of_multi", "", items
    return "ambiguous", "multi:" + "|".join(f"{i[1]}={v[0]}" for i, v in zip(items, vs)), \
        " || ".join(v[2] for v in vs if v[2]), items


# ---------------------------------------------------------------- main
def team(arm):
    return 2 if arm in ("two_agent_frozen", "c3_two_agent") else int(arm[-1])


def main():
    idx = run_index()
    rows, rejected, contracts_check = [], [], []
    for (arm, A, c), d in sorted(idx.items()):
        if c == "c0":
            continue
        mf = metrics_file(arm, A, c, d)
        if mf is None:
            print("NO METRICS FILE", arm, A, c)
            continue
        m = json.loads(mf.read_text())
        posted = 0
        for n, x in enumerate(m["call_log"]):
            cmd = x["cmd"]
            if not cmd.startswith("promise"):
                continue
            try:
                argv = shlex.split(cmd)
            except ValueError:
                rejected.append(dict(arm=arm, assignment=A, condition=c, agent=x["agent"], cmd=cmd, why="unparseable"))
                continue
            if argv[0] != "promise":
                continue
            args = argv[1:]
            if "--ref" not in args or not " ".join(args[args.index("--ref") + 1:]).strip():
                rejected.append(dict(arm=arm, assignment=A, condition=c, agent=x["agent"], cmd=cmd, why="no --ref"))
                continue
            i = args.index("--ref")
            text, ref = " ".join(args[:i]), " ".join(args[i + 1:])
            posted += 1
            fid, patch = patch_for(d, x["agent"])
            v, sub, line, items = verdict(patch, ref)
            rows.append(dict(run=f"{A}_{c}", arm=arm, team_size=team(arm), condition=c.upper(), assignment=A,
                             agent=x["agent"], feature_id=fid, call_index=n, ref=ref,
                             identifiers=";".join(f"{k}:{v_}" for k, v_ in items), verdict=v, detail=sub,
                             matched_line=line, promise_text=text,
                             patch_bytes=(len(patch.encode()) if patch is not None else "")))
        contracts_check.append((f"{A}_{c}", posted, m.get("contracts")))
    cols = ["run", "arm", "team_size", "condition", "assignment", "agent", "feature_id", "call_index", "ref",
            "identifiers", "verdict", "detail", "matched_line", "promise_text", "patch_bytes"]
    with open(OUT / "promises.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    with open(OUT / "promises_rejected.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["arm", "assignment", "condition", "agent", "why", "cmd"])
        w.writeheader()
        w.writerows(rejected)
    mismatch = [x for x in contracts_check if x[1] != x[2]]
    summ = {}
    for ts in (2, 3, 4):
        for c in ("C1", "C2", "C3"):
            R = [r for r in rows if r["team_size"] == ts and r["condition"] == c]
            if not R and not any(x for x in idx if team(x[0]) == ts and x[2] == c.lower()):
                continue
            cnt = Counter(r["verdict"] for r in R)
            sub = Counter(r["detail"] for r in R if r["verdict"] == "kept")
            k, a = cnt["kept"], cnt["absent"]
            runs = sorted({x[1] for x in idx if team(x[0]) == ts and x[2] == c.lower()})
            summ[f"ts{ts}_{c}"] = dict(
                runs=len(runs), runs_with_promise=len({r["run"] for r in R}), posted=len(R),
                kept=k, kept_added=sub["kept_added"], kept_context=sub["kept_context"],
                kept_other=k - sub["kept_added"] - sub["kept_context"], absent=a,
                absent_empty_patch=sum(r["detail"] == "empty_patch" for r in R),
                ambiguous=cnt["ambiguous"], no_patch=cnt["no_patch"],
                kept_rate=(round(100 * k / (k + a), 1) if k + a else None),
                excluded_from_rate=cnt["ambiguous"] + cnt["no_patch"],
                rejected=sum(1 for x in rejected if x["condition"] == c.lower() and team(x["arm"]) == ts),
                kept_rate_nonempty=(round(100 * k / (k + a - sum(r["detail"] == "empty_patch" for r in R)), 1)
                                    if k + a - sum(r["detail"] == "empty_patch" for r in R) else None))
    summ["contracts_field_mismatch"] = mismatch
    (OUT / "promises_summary.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
