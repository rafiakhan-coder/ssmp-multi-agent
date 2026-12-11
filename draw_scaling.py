"""Draw the scaling-arm assignment list (team sizes 3 and 4), seed 42.

Overlap logic is copied verbatim from the primary-arm draw that produced
draw_primary_t1559_seed42.json (hunk ranges of feature.patch, base-file side).
Refuses to overwrite an existing draw.
"""
import json, re, itertools, pathlib, random, hashlib, datetime
import cooperbench.eval.sandbox as sb

H = pathlib.Path.home() / "thesis"
OUT = H / "scaling_draw.json"
if OUT.exists():
    raise SystemExit("scaling_draw.json already exists. Nothing written.")

root = pathlib.Path(sb.DEFAULT_DATASET_DIR)
tdir = root / "pallets_jinja_task" / "task1559"
feats = {int(d.name.replace("feature", "")): d
         for d in tdir.iterdir() if d.is_dir() and d.name.startswith("feature")}

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")
OLD = re.compile(r"^--- (?:a/)?(.+?)\s*$")

def ranges(text):
    out, cur = {}, None
    for line in text.splitlines():
        m = OLD.match(line)
        if m:
            cur = m.group(1).strip(); continue
        m = HUNK.match(line)
        if m and cur and cur != "/dev/null":
            s = int(m.group(1)); n = m.group(2)
            n = 1 if n is None else int(n)
            out.setdefault(cur, []).append((s, s) if n == 0 else (s, s + n - 1))
    return out

def hits(a, b):
    for p, ra in a.items():
        for s1, e1 in ra:
            for s2, e2 in b.get(p, []):
                if s1 <= e2 and s2 <= e1:
                    return True
    return False

R = {k: ranges((v / "feature.patch").read_text(errors="replace")) for k, v in feats.items()}
ks = sorted(R)
overlap = sorted(p for p in itertools.combinations(ks, 2) if hits(R[p[0]], R[p[1]]))
prim = json.loads((H / "draw_primary_t1559_seed42.json").read_text())
if [list(p) for p in overlap] != prim["source_pairs_sorted"]:
    raise SystemExit("Overlap pairs do not reproduce the primary draw. Nothing written.")
OV = set(overlap)

def ncp(g):
    return sum(1 for p in itertools.combinations(g, 2) if p in OV)

tri_all = list(itertools.combinations(ks, 3))
quad_all = list(itertools.combinations(ks, 4))
tri_q = sorted(t for t in tri_all if ncp(t) >= 1)
quad_q = sorted(q for q in quad_all if ncp(q) >= 1)

tri_o = random.Random(42).sample(tri_q, len(tri_q))
quad_o = random.Random(42).sample(quad_q, len(quad_q))

PILOTS = {(2, 6, 8): "pilot gem3_*", (1, 2, 6, 8): "pilot gem4_*"}
entries = []
i3 = i4 = 0
for k in range(max(len(tri_o), len(quad_o))):
    for size, lst in ((3, tri_o), (4, quad_o)):
        if k < len(lst):
            g = lst[k]
            if size == 3:
                i3 += 1; name = f"s3_{i3:02d}"
            else:
                i4 += 1; name = f"s4_{i4:02d}"
            entries.append({
                "name": name, "team_size": size, "features": list(g),
                "conflicting_pairs": ncp(g),
                "contains_seed_pair_2_6": (2 in g and 6 in g),
                "pilot_group": PILOTS.get(tuple(g)),
            })

rec = {
    "study": "SSMP scaling arm, team sizes 3 and 4",
    "task": "pallets_jinja_task/task1559",
    "drawn_on": datetime.datetime.now().isoformat(timespec="seconds"),
    "seed": 42,
    "method": ("random.Random(42).sample(sorted_qualifying, n), separately for triples "
               "and quads; interleaved triple, quad, ...; quads continue alone once "
               "triples are exhausted"),
    "criterion": ("group qualifies if at least one feature pair inside it has overlapping "
                  "hunk ranges of feature.patch on the base-file (old) side "
                  "(same logic as draw_primary_t1559_seed42.json)"),
    "conflicting_pairs_source": [list(p) for p in overlap],
    "counts": {"triples_total": len(tri_all), "triples_qualifying": len(tri_q),
               "quads_total": len(quad_all), "quads_qualifying": len(quad_q),
               "clean_quads": len(quad_all) - len(quad_q)},
    "assignments": entries,
}
OUT.write_text(json.dumps(rec, indent=2))
digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
(H / "scaling_draw.sha256").write_text(f"{digest}  scaling_draw.json\n")
print("counts:", rec["counts"])
print("first 12:", [(e["name"], e["features"], e["conflicting_pairs"]) for e in entries[:12]])
print("pilot groups:", [(e["name"], e["features"]) for e in entries if e["pilot_group"]])
print("SHA256:", digest)
