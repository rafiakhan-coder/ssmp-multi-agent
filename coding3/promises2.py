#!/usr/bin/env python3
"""promises2.py - apply RULE_P2 (P-strict and the post-hoc P-fulfilled) to every Contract Board promise.

Rule text: coding3/RULE_P2.md (sha256 in RULE_P2.sha256, written before this file).
Read-only on all run data and on coding/ and coding2/. Nothing is imported from coding2/, so no
bytecode can be written there; run with `python3 -B`.

Reads:  coding2/promises.csv          the promise list (run, agent, call_index, ref, text) - verdicts NOT used
        logs*/ run dirs               result.json, agent<fid>.patch
        ssmp_metrics*/                call_log (to re-read each promise from the record), blocked_edits
        coding2/base_ext_896a6213.py  base src/jinja2/ext.py; re-verified here against every hunk
Writes: coding3/promises2.csv, coding3/promises2_results.json, coding3/strict_check.txt
"""
import csv, json, re, shlex, sys, pathlib, hashlib
from collections import Counter, defaultdict

H = pathlib.Path.home() / "thesis"
OUT = H / "coding3"
BASE_PATH = H / "coding2" / "base_ext_896a6213.py"
BASE_FILE = "src/jinja2/ext.py"
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEF_RE = re.compile(r"^(\s*)(?:async\s+)?(def|class)\s+([A-Za-z_]\w*)")
ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)\s*(:[^=]*)?=(?!=)")


# ================================================================ run records
def leaf(base):
    d = [x for x in sorted(base.glob("coop/pallets_jinja_task/1559/f*")) if x.is_dir()]
    assert len(d) == 1, (base, d)
    return d[0]


def run_index():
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
    return idx


def team(arm):
    return 2 if arm in ("two_agent_frozen", "c3_two_agent") else int(arm[-1])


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


# ================================================================ P-strict (port of AMENDMENT_B matcher)
def counted_lines(patch):
    """Yield (kind, file, text, raw) for '+' lines, context lines and @@ hunk-header text."""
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
                yield "context", f, m.group(1), ln
        elif ln.startswith("+"):
            yield "added", f, ln[1:], ln
        elif ln.startswith(" "):
            yield "context", f, ln[1:], ln


def patch_files(patch):
    return set(re.findall(r"^diff --git a/\S+ b/(\S+)", patch, re.M))


def classify_use(text, x):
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
                    and not re.match(rf"\s*{e}\s*=[^=].*,\s*$", text))
                or (re.search(r"\bdef\s", text) and re.search(rf"[(,]\s*{e}\s*(:[^=,)]*)?=", text)))


def strict_ident(patch, x):
    """-> dict(v, sub, line, uses) ; line is the verbatim patch line."""
    defs_added, defs_ctx, uses = [], [], []
    for kind, f, text, raw in counted_lines(patch):
        if not re.search(rf"\b{re.escape(x)}\b", text):
            continue
        if is_def(text, x):
            (defs_added if kind == "added" else defs_ctx).append(raw)
        else:
            uses.append((raw, classify_use(text, x)))
    if defs_added:
        return dict(v="kept", sub="kept_added", line=defs_added[0], uses=set())
    if defs_ctx:
        return dict(v="kept", sub="kept_context", line=defs_ctx[0], uses=set())
    if uses:
        return dict(v="ambiguous", sub="only_" + ",".join(sorted({u[1] for u in uses})), line=uses[0][0],
                    uses={u[1] for u in uses})
    return dict(v="absent", sub="", line="", uses=set())


def strict_file(patch, path):
    hits = [f for f in patch_files(patch) if f == path or f.endswith("/" + path) or path.endswith("/" + f)]
    if hits:
        return dict(v="kept", sub="file_modified", line=f"diff --git a/{hits[0]} b/{hits[0]}", uses=set())
    return dict(v="absent", sub="", line="", uses=set())


def normalise(ref):
    """ref -> list of (kind, value, qualified) ; qualified keeps a Class.member path when the ref gave one."""
    r = ref.strip().strip("`'\"").replace("`", "")
    r = re.sub(r"^\s*(async\s+def|def|class)\s+", "", r)
    r = re.sub(r"\s*->.*$", "", r)
    while "(" in r:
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
            out.append(("file", tok.split("::")[0], ""))
            if "::" in tok:
                out.append(("ident", tok.split("::")[-1], ""))
            continue
        q = tok.split("::")[-1]
        name = q.split(".")[-1]
        if IDENT.match(name):
            out.append(("ident", name, q if "." in q else ""))
    return out


def strict(patch, items):
    """Reproduces AMENDMENT_B: -> (verdict, sub, line, per_item_results)."""
    if patch is None:
        return "no_patch", "", "", []
    if not items:
        return "ambiguous", "unresolvable_ref", "", []
    vs = [(strict_file(patch, v) if k == "file" else strict_ident(patch, v)) for k, v, _ in items]
    if patch.strip() == "":
        return "absent", "empty_patch", "", vs
    if len(vs) == 1:
        return vs[0]["v"], vs[0]["sub"], vs[0]["line"], vs
    if all(v["v"] == "kept" for v in vs):
        return "kept", "all:" + "|".join(v["sub"] for v in vs), " || ".join(v["line"] for v in vs), vs
    if all(v["v"] == "absent" for v in vs):
        return "absent", "none_of_multi", "", vs
    return "ambiguous", "multi:" + "|".join(f"{i[1]}={v['v']}" for i, v in zip(items, vs)), \
        " || ".join(v["line"] for v in vs if v["line"]), vs


# ================================================================ base file and spans (P-fulfilled)
BASE = BASE_PATH.read_text().splitlines()


def indent(s):
    return len(s) - len(s.lstrip())


def base_symbols():
    """name -> list of (qualified, start, end, kind) ; 1-based inclusive lines of base ext.py.

    def/class (RULE_P2): the definition line, then its body up to the line before the next definition at
    the same indentation. Implementation readings, fixed here before any verdict was computed:
      (a) a definition at a SHALLOWER indentation also ends the span (a method's body cannot run past the
          next top-level def/class);
      (b) trailing blank lines, comment lines and decorators belonging to the next definition are trimmed.
    top-level assignment: the statement's own lines (through its closing bracket).
    """
    defs = []
    for i, l in enumerate(BASE, 1):
        m = DEF_RE.match(l)
        if m:
            defs.append((i, len(m.group(1)), m.group(2), m.group(3)))
    out = {}
    stack = []  # (indent, name) of enclosing classes
    for n, (i, ind, kind, name) in enumerate(defs):
        while stack and stack[-1][0] >= ind:
            stack.pop()
        q = ".".join([s[1] for s in stack] + [name])
        end = len(BASE)
        for (j, ind2, _, _) in defs[n + 1:]:
            if ind2 <= ind:
                end = j - 1
                break
        while end > i and (not BASE[end - 1].strip() or BASE[end - 1].lstrip().startswith(("#", "@"))):
            end -= 1
        out.setdefault(name, []).append((q, i, end, kind))
        if kind == "class":
            stack.append((ind, name))
    for i, l in enumerate(BASE, 1):
        m = ASSIGN_RE.match(l)
        if not m:
            continue
        end = i
        depth = l.count("(") + l.count("[") + l.count("{") - l.count(")") - l.count("]") - l.count("}")
        while depth > 0 and end < len(BASE):
            end += 1
            s = BASE[end - 1]
            depth += s.count("(") + s.count("[") + s.count("{") - s.count(")") - s.count("]") - s.count("}")
        out.setdefault(m.group(1), []).append((m.group(1), i, end, "assign"))
    return out


SYMS = base_symbols()


def locate(name, qualified):
    """-> (qualified, start, end, note) or None.  Ref gave Class.member -> that one.  Bare name defined in
    several places -> the InternationalizationExtension member (the class every feature of task 1559 targets),
    else the first; the note records the alternatives."""
    c = SYMS.get(name, [])
    if not c:
        return None
    if qualified:
        exact = [x for x in c if x[0] == qualified or x[0].endswith("." + qualified)]
        if exact:
            return exact[0][:3] + ("",)
    if len(c) == 1:
        return c[0][:3] + ("",)
    pick = [x for x in c if x[0].startswith("InternationalizationExtension.")] or c
    return pick[0][:3] + (f"bare name; {len(c)} base definitions ({', '.join(x[0] for x in c)}); took {pick[0][0]}",)


def ext_hunks(patch):
    """Walk the src/jinja2/ext.py part of a patch. Yields (raw, kind, old_lineno) where kind is
    '-', '+', ' '; for '+' old_lineno is the old line it is inserted before."""
    f, old = None, None
    for ln in patch.splitlines():
        if ln.startswith("diff --git"):
            f, old = ln.split(" b/")[-1], None
            continue
        if f != BASE_FILE or ln.startswith(("---", "+++", "\\", "index ", "new file", "deleted file")):
            continue
        m = re.match(r"@@ -(\d+)", ln)
        if m:
            old = int(m.group(1))
            continue
        if old is None:
            continue
        if ln.startswith("-"):
            yield ln, "-", old
            old += 1
        elif ln.startswith("+"):
            yield ln, "+", old
        elif ln.startswith(" ") or ln == "":
            yield ln, " ", old
            old += 1


def span_line(patch, start, end, def_indent):
    """First changed patch line inside base span [start, end]; None if none.
    '-' line: its old line number is in the span.
    '+' line: inserted before old line x with start < x <= end (after the def line, inside the body), and not
    part of a NEW definition the patch adds at the symbol's own (or shallower) indentation."""
    in_new_block = False
    for raw, kind, x in ext_hunks(patch):
        if kind != "+":
            in_new_block = False
            if kind == "-" and start <= x <= end:
                return raw
            continue
        body = raw[1:]
        if body.strip() and indent(body) <= def_indent:
            in_new_block = True
        if in_new_block:
            continue
        if start < x <= end and body.strip():
            return raw
    return None


def verify_base(idx):
    """Every '-' and context line of every ext.py hunk in every patch of the 107 runs must equal the base."""
    checked = bad = patches = 0
    bad_eg = []
    for (_, A, c), d in idx.items():
        for p in d.glob("agent*.patch"):
            patches += 1
            for raw, kind, x in ext_hunks(p.read_text(errors="replace")):
                if kind == "+":
                    continue
                checked += 1
                want = BASE[x - 1] if 0 < x <= len(BASE) else None
                if want != raw[1:]:
                    bad += 1
                    if len(bad_eg) < 5:
                        bad_eg.append(f"{A}_{c} {p.name} L{x}: {raw!r} vs {want!r}")
    return dict(patches=patches, lines_checked=checked, mismatches=bad, examples=bad_eg,
                base_sha256=hashlib.sha256(BASE_PATH.read_bytes()).hexdigest())


# ================================================================ P-fulfilled and stratum
def fulfilled(patch, items, sv, per_item):
    """-> (fulfilled bool, deciding_line, span_start, span_end, note, n_symbol_items)."""
    if patch is None or not patch.strip():
        return False, "", "", "", "", 0
    if sv == "kept":
        # P-strict holds; record the base span of the (first) identifier for reference only
        for (k, v, q) in items:
            loc = locate(v, q) if k == "ident" else None
            if loc:
                return True, None, loc[1], loc[2], loc[3], len(items)
        return True, None, "", "", "", len(items)
    results = []  # per symbol item: (ok, line, start, end, note)
    for (k, v, q), r in zip(items, per_item):
        if k == "file":
            results.append((r["v"] == "kept", r["line"], "", "", "file ref"))
            continue
        loc = locate(v, q)
        if r["v"] == "kept":
            results.append((True, r["line"], loc[1] if loc else "", loc[2] if loc else "", loc[3] if loc else ""))
            continue
        if loc is None:
            # not defined in the patch and not a symbol of the base file. In a multi-item ref this is a
            # word of prose (e.g. "modified for metadata tracking") and is dropped; alone it stays as the item.
            results.append((None, "", "", "", "not in base"))
            continue
        _, a, b, note = loc
        din = indent(BASE[a - 1])
        line = span_line(patch, a, b, din)
        results.append((line is not None, line or "", a, b, note))
    sym = [r for r in results if r[0] is not None]
    if not sym:
        r = results[0]
        return False, "", r[2], r[3], r[4], 0
    ok = all(r[0] for r in sym)
    first = sym[0]
    line = " || ".join(r[1] for r in sym if r[1]) if ok else ""
    return ok, line, first[2], first[3], "; ".join(r[4] for r in sym if r[4]), len(sym)


def stratum(patch, sv, sub, per_item, ful, n_sym):
    if patch is None or not patch.strip():
        return "empty_patch"
    if ful:
        return "judged"
    if sv == "ambiguous":
        kinds = set().union(*[r["uses"] for r in per_item]) if per_item else set()
        if n_sym == 0 and kinds and kinds <= {"comment", "string", "import"}:
            return "ambiguous"
        if n_sym == 0 and sub == "unresolvable_ref":
            return "ambiguous"
    return "judged"


# ================================================================ main
def main():
    idx = run_index()
    by_run = {f"{k[1]}_{k[2]}": (k, d) for k, d in idx.items()}
    base_check = verify_base(idx)
    old = list(csv.DictReader(open(H / "coding2" / "promises.csv")))

    rows, mism = [], []
    for o in old:
        (arm, A, c), d = by_run[o["run"]]
        # re-read the promise from the run's own call_log, not from the old csv
        m = json.loads(metrics_file(arm, A, c, d).read_text())
        x = m["call_log"][int(o["call_index"])]
        argv = shlex.split(x["cmd"])
        assert argv[0] == "promise" and x["agent"] == o["agent"], o
        args = argv[1:]
        i = args.index("--ref")
        text, ref = " ".join(args[:i]), " ".join(args[i + 1:])
        assert ref == o["ref"] and text == o["promise_text"], ("record differs from promises.csv", o["run"])

        fid, patch = patch_for(d, o["agent"])
        items = normalise(ref)
        sv, sub, sline, per = strict(patch, items)
        ful, fline, a, b, note, n_sym = fulfilled(patch, items, sv, per)
        st = stratum(patch, sv, sub, per, ful, n_sym)
        if sv == "kept":
            deciding = sline
        elif ful:
            deciding = fline
        else:
            deciding = ""
        if sv != o["verdict"] or sub != o["detail"]:
            mism.append((o["run"], o["agent"], o["call_index"], o["ref"], o["verdict"], o["detail"], sv, sub))
        rows.append(dict(
            run=o["run"], arm=arm, condition=c.upper(), agent=o["agent"], ref=ref,
            identifier=";".join((f"{q or v}" if k == "ident" else f"file:{v}") for k, v, q in items),
            stratum=st, p_strict=sv, p_fulfilled=("fulfilled" if ful else ("n/a" if st == "empty_patch" else "not_fulfilled")),
            deciding_line=deciding, base_span_start=a, base_span_end=b,
            # audit columns
            team_size=team(arm), call_index=o["call_index"], strict_detail=sub,
            decision_note=("P-strict: definition line" if sv == "kept" else
                           "P-fulfilled: changed line inside base span" if ful else
                           "no line matched: empty patch" if st == "empty_patch" else
                           "no line matched"),
            span_note=note, patch_bytes=(len(patch.encode()) if patch is not None else ""), promise_text=text))

    cols = ["run", "arm", "condition", "agent", "ref", "identifier", "stratum", "p_strict", "p_fulfilled",
            "deciding_line", "base_span_start", "base_span_end",
            "team_size", "call_index", "strict_detail", "decision_note", "span_note", "patch_bytes", "promise_text"]
    with open(OUT / "promises2.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

    with open(OUT / "strict_check.txt", "w") as f:
        f.write(f"rows in coding2/promises.csv: {len(old)}\nrows recomputed: {len(rows)}\n")
        f.write(f"verdict+detail mismatches: {len(mism)}\n")
        for x in mism:
            f.write("  " + " | ".join(map(str, x)) + "\n")
        f.write("base check: " + json.dumps(base_check) + "\n")

    # ---------------------------------------------------------- tables
    res = {"base_check": base_check, "strict_mismatches": len(mism), "F1F3": {}, "F4": {}}
    for ts in (2, 3, 4):
        for c in ("C1", "C2", "C3"):
            R = [r for r in rows if r["team_size"] == ts and r["condition"] == c]
            if not any(team(k[0]) == ts and k[2] == c.lower() for k in idx):
                continue
            J = [r for r in R if r["stratum"] == "judged"]
            sk = sum(r["p_strict"] == "kept" for r in J)
            fk = sum(r["p_fulfilled"] == "fulfilled" for r in J)
            res["F1F3"][f"ts{ts}_{c}"] = dict(
                promises=len(R), empty_patch=sum(r["stratum"] == "empty_patch" for r in R),
                ambiguous=sum(r["stratum"] == "ambiguous" for r in R), judged=len(J),
                strict_kept=sk, strict_rate=(round(100 * sk / len(J), 1) if J else None),
                strict_kept_context=sum(r["p_strict"] == "kept" and r["strict_detail"].startswith("kept_context") for r in J),
                fulfilled=fk, fulfilled_rate=(round(100 * fk / len(J), 1) if J else None),
                unfulfilled_judged=len(J) - fk,
                strict_kept_outside_judged=sum(r["p_strict"] == "kept" for r in R if r["stratum"] != "judged"))
    # F4: two-agent arms, per condition
    for (arm, A, c), d in sorted(idx.items()):
        if team(arm) != 2:
            continue
        res_j = json.loads((d / "result.json").read_text())
        e = res["F4"].setdefault(c.upper(), dict(runs=0, agents=0, empty=0, refusals=0, steps=[], refusal_runs=0))
        e["runs"] += 1
        for ag, info in res_j["agents"].items():
            e["agents"] += 1
            e["steps"].append(info.get("steps") or 0)
            p = d / f"agent{info['feature_id']}.patch"
            if not p.exists() or not p.read_text(errors="replace").strip():
                e["empty"] += 1
        mf = metrics_file(arm, A, c, d)
        be = json.loads(mf.read_text()).get("blocked_edits", 0) if mf else None
        if be is None:
            e.setdefault("no_metrics", 0)
            e["no_metrics"] = e.get("no_metrics", 0) + 1
        else:
            e["refusals"] += be
            e["refusal_runs"] += be > 0
    for e in res["F4"].values():
        s = e.pop("steps")
        e["mean_steps"] = round(sum(s) / len(s), 1)
        e["steps_n"] = len(s)
    (OUT / "promises2_results.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    if mism:
        print(f"\n*** P-strict does NOT reproduce coding2/promises.csv: {len(mism)} mismatches (see strict_check.txt)")
        sys.exit(2)


if __name__ == "__main__":
    main()
