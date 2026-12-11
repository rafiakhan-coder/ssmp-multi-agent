import json, pathlib, sys
H = pathlib.Path.home() / "thesis"
# C3 (SSMP_MODE=full) lives in its own directories; added 2026-10-03, opt-in with --c3.
# Without --c3 the behaviour and output are exactly as before.
ROOTS = {"c3": (H / "logs_c3", H / "ssmp_metrics_c3")}
CONDS = ("c0", "c1", "c2") + (("c3",) if "--c3" in sys.argv else ())
MARKS = ("ImportError while loading conftest", "error during collection", "Interrupted:",
         "SyntaxError", "IndentationError", "ImportError", "ModuleNotFoundError", "NameError")

def score(A):
    spec = json.load(open(H / f"subset_{A}.json"))[0]
    task, feats = spec["task"], spec["features"]
    leaf = "f" + "_f".join(str(x) for x in feats)
    ftag = "_".join(str(x) for x in feats)
    res = {}
    for c in CONDS:
        logs_root, metrics_root = ROOTS.get(c, (H / "logs", H / "ssmp_metrics"))
        base = logs_root / f"{A}_{c}" / "coop" / "pallets_jinja_task" / str(task) / leaf
        if not (base / "eval.json").exists():
            res[c] = None; continue
        e = json.loads((base / "eval.json").read_text())
        sizes = {n: (base / f"agent{n}.patch").stat().st_size
                 for n in feats if (base / f"agent{n}.patch").exists()}
        empty = bool(sizes) and all(v == 0 for v in sizes.values())
        conflict = e["merge"]["status"] == "conflicts"
        tp = tf = 0; hits = set()
        for k in sorted(k for k in e if k.startswith("feature") and isinstance(e[k], dict)):
            x = e[k]; o = x.get("test_output") or ""
            tp += x.get("tests_passed") or 0
            tf += x.get("tests_failed") or 0
            hits |= {m for m in MARKS if m in o}
        imp = (tp == 0) and bool(hits)
        why = [w for w, f in (("merge conflict", conflict), ("import fail", imp),
                              ("empty patch", empty)) if f]
        m = metrics_root / f"{A}_{c}_{task}_{ftag}.json"
        md = json.loads(m.read_text()) if m.exists() else {}
        res[c] = dict(unusable=bool(why), why=why, merge=e["merge"]["status"], sizes=sizes,
                      tp=tp, tf=tf, hits=sorted(hits),
                      consulted=md.get("agents_that_consulted"),
                      blocked=md.get("blocked_edits"), calls=md.get("ssmp_calls"))
    return feats, res

def show(A):
    feats, res = score(A)
    print("=" * 62)
    print(f"ASSIGNMENT {A}   features {feats}")
    for c in CONDS:
        r = res[c]
        if r is None:
            print(f"  {A}_{c} : nahi mila"); continue
        print(f"  {A}_{c}  merge={r['merge']:<9} tests {r['tp']}p/{r['tf']}f  "
              f"patch={r['sizes']}")
        if r["hits"]: print(f"          nishaan : {r['hits']}")
        if r["consulted"] is not None:
            print(f"          ssmp    : calls={r['calls']} consulted={r['consulted']} blocked={r['blocked']}")
        print(f"     >>> merged_tree_unusable = {r['unusable']}  "
              f"{'(' + ', '.join(r['why']) + ')' if r['why'] else ''}")
    return res

if __name__ == "__main__":
    args = [x for x in sys.argv[1:] if x != "--c3"]
    if args and args[0] != "all":
        show(args[0])
    else:
        names = sorted(p.stem.replace("subset_", "") for p in H.glob("subset_a*.json")
                       if (H / "logs" / f"{p.stem.replace('subset_', '')}_c0").exists())
        table = {}
        for A in names:
            table[A] = show(A)
        print("=" * 62)
        print("KHULASA  (merged_tree_unusable)")
        print(f"  {'':6s} " + " ".join(f"{c.upper():>7s}" for c in CONDS) + "   discordant?")
        disc = 0
        for A, r in table.items():
            v = {c: (r[c]['unusable'] if r[c] else None) for c in CONDS}
            d = "HAAN" if len({x for x in v.values() if x is not None}) > 1 else "nahi"
            if d == "HAAN": disc += 1
            print(f"  {A:6s} " + " ".join(f"{str(v[c]):>7s}" for c in CONDS) + f"   {d}")
        print(f"\n  kul assignments : {len(table)}")
        print(f"  kaam ke jorey   : {disc}")
