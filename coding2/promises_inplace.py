#!/usr/bin/env python3
"""promises_inplace.py - POST HOC supplement to promises.py (not in AMENDMENT_B's fixed rules).

Git hunk headers name the enclosing class, not the method, so a promise about an EXISTING method
that the agent edited in place reads as `absent` under the fixed rule when its `def` line is outside
the diff context. For every absent/ambiguous row with a non-empty patch whose identifier is defined
in the base ext.py (pallets/jinja 896a6213, verified against every patch's context lines), this
records whether any changed line of the promiser's patch falls inside that definition's base span.
Writes coding2/promises_inplace.csv. promises.csv is not modified.
"""
import csv, re, sys, pathlib

H = pathlib.Path.home() / "thesis"
sys.path.insert(0, str(H / "coding2"))
import promises as P  # noqa: E402

BASE = (H / "coding2" / "base_ext_896a6213.py").read_text().splitlines()


def base_defs():
    """name -> list of (qualified name, start, end) in 1-based base lines."""
    out, cls = {}, None
    for i, l in enumerate(BASE, 1):
        m = re.match(r"^(\s*)(?:async\s+)?(def|class)\s+([A-Za-z_]\w*)", l)
        if not m:
            continue
        ind = len(m.group(1))
        if ind == 0:
            cls = m.group(3) if m.group(2) == "class" else None
        end = len(BASE)
        for j in range(i, len(BASE)):
            s = BASE[j]
            if s.strip() and len(s) - len(s.lstrip()) <= ind and not s.lstrip().startswith((")", "]")):
                end = j
                break
        q = f"{cls}.{m.group(3)}" if ind > 0 and cls else m.group(3)
        out.setdefault(m.group(3), []).append((q, i, end))
    return out


def changed_old_lines(patch):
    """Old-file line numbers touched by the patch in src/jinja2/ext.py ('-' lines, and the
    position of '+' lines, attributed to the old line they are inserted before)."""
    f, old, touched = None, None, set()
    for ln in patch.splitlines():
        if ln.startswith("diff --git"):
            f, old = ln.split(" b/")[-1], None
            continue
        if f != "src/jinja2/ext.py" or ln.startswith(("---", "+++", "\\")):
            continue
        m = re.match(r"@@ -(\d+)", ln)
        if m:
            old = int(m.group(1))
            continue
        if old is None:
            continue
        if ln.startswith("-"):
            touched.add(old)
            old += 1
        elif ln.startswith("+"):
            touched.add(old)
        elif ln.startswith(" "):
            old += 1
    return touched


def main():
    D = base_defs()
    idx = {f"{k[1]}_{k[2]}": d for k, d in P.run_index().items()}
    rows = []
    for r in csv.DictReader(open(H / "coding2" / "promises.csv")):
        if r["verdict"] not in ("absent", "ambiguous") or r["detail"] == "empty_patch":
            continue
        _, patch = P.patch_for(idx[r["run"]], r["agent"])
        ref = r["ref"].strip().strip("`'\"")
        ref = re.sub(r"^\s*(def|class)\s+", "", ref).split()[0] if ref else ref
        name = ref.split(".")[-1]
        cands = D.get(name, [])
        if "." in ref:
            cands = [c for c in cands if c[0] == ref] or cands
        elif len(cands) > 1:
            cands = [c for c in cands if c[0].startswith("InternationalizationExtension.")] or cands
        if not cands:
            rows.append(dict(r, base_def="", base_span="", inplace="not_in_base", touched_lines=""))
            continue
        q, a, b = cands[0]
        hit = sorted(x for x in changed_old_lines(patch) if a <= x <= b)
        rows.append(dict(r, base_def=q, base_span=f"{a}-{b}",
                         inplace="modified_in_place" if hit else "not_touched",
                         touched_lines=(f"{hit[0]}..{hit[-1]} ({len(hit)})" if hit else "")))
    cols = list(rows[0].keys()) if rows else []
    with open(H / "coding2" / "promises_inplace.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(r["team_size"], r["condition"], r["run"], r["agent"], r["ref"][:45], r["verdict"], "->",
              r["inplace"], r["base_def"], r["base_span"], r["touched_lines"])


if __name__ == "__main__":
    main()
