#!/usr/bin/env python3
"""build_packets6.py - FULL and STRIPPED packets for all 149 runs, per coding6/PACKET_RULE.md.

FULL: the unchanged coding/build_packets.build(), output redirected to coding6/ (as build_packets_ext.py did).
STRIPPED: derived mechanically from the FULL files. Writes coding6/packets/p001..p298, coding6/KEY6.json,
coding6/blocks.json, coding6/packet_stats.json. Read-only on every frozen directory.
Run: .venv/bin/python -B coding6/build_packets6.py
"""
import json, random, re, sys, shutil, pathlib, tempfile

H = pathlib.Path.home() / "thesis"
C6 = H / "coding6"
sys.dont_write_bytecode = True
sys.path.insert(0, str(H / "coding"))
argv = sys.argv[:]
import build_packets as BP  # noqa: E402  (sets argv for score_assignment)
sys.argv = argv
SA = BP.SA

SEED = 20261007
HDR = re.compile(r"^(=== SHARED MEMORY ===|=== STATE TRACKER ===|-- (Decision Log|File Registry|Contract Board) \(\d+\) --)$")
CALL = re.compile(r"^ssmp( |:)")
INLINE = re.compile(r"`(ssmp[ :][^`]*)`|\"(ssmp[ :][^\"]*)\"")
LEAK = {"ssmp": r"\bssmp\b", "shared memory": r"shared[- ]memory", "file registry": r"file registry",
        "contract board": r"contract board", "decision log": r"decision log", "state tracker": r"state tracker",
        "[COND]": r"\[COND\]", "BLOCKED by": r"BLOCKED by"}


def strip_message(t, cnt):
    out, lines, i = [], t.split("\n"), 0
    while i < len(lines):
        ln = lines[i]
        if HDR.match(ln.strip().strip("`").strip()):
            cnt["header_blocks"] += 1
            i += 1
            while i < len(lines) and lines[i].startswith("  "):
                cnt["block_lines"] += 1
                i += 1
            continue
        if CALL.match(ln.lstrip().lstrip("`\"'$> ")):
            cnt["call_lines"] += 1
            i += 1
            continue
        new, n = INLINE.subn("[protocol text removed]", ln)
        cnt["inline_spans"] += n
        out.append(new)
        i += 1
    s = "\n".join(out)
    if not s.strip():
        cnt["emptied_messages"] += 1
        s = "[message emptied by stripping]"
    return s


def patch_summary(t):
    if t is None:
        return dict(patch="no patch file")
    files = re.findall(r"^diff --git a/(\S+) b/\S+", t, re.M)
    add = sum(1 for l in t.split("\n") if l.startswith("+") and not l.startswith("+++"))
    rem = sum(1 for l in t.split("\n") if l.startswith("-") and not l.startswith("---"))
    return dict(patch_bytes=len(t), files=files, lines_added=add, lines_removed=rem)


def build_stripped(full, dst, bid, cnt):
    dst.mkdir(parents=True, exist_ok=True)
    conv = json.loads((full / "conversation.json").read_text())
    out = json.loads((full / "outcome.json").read_text())
    msgs = [dict(m, message=strip_message(m["message"], cnt)) for m in conv]
    (dst / "conversation.json").write_text(json.dumps(msgs, indent=1, ensure_ascii=False))
    agents = out["agents"]
    summ = {}
    for a in agents:
        p = full / f"{a}.patch"
        summ[a] = patch_summary(p.read_text() if p.exists() else None)
    o = {"agents": agents, "merge": out["merge"], "merged_tree_unusable": out["merged_tree_unusable"],
         "unusable_reasons": out["unusable_reasons"], "patch_summary": summ}
    (dst / "outcome.json").write_text(json.dumps(o, indent=1, ensure_ascii=False))
    L = [f"# Packet {bid}", "", f"Agents: {', '.join(f'{a} (feature {v['feature_id']})' for a, v in agents.items())}", "",
         "## Outcome", "",
         f"merged_tree_unusable = {o['merged_tree_unusable']}  reasons: {', '.join(o['unusable_reasons']) or '-'}",
         f"merge: {json.dumps(o['merge'])}", "", "## Patch summary", ""]
    for a, s in summ.items():
        if "patch" in s:
            L.append(f"- {a}: no patch file")
        else:
            L.append(f"- {a}: {s['patch_bytes']} bytes; files: {', '.join(s['files']) or '-'}; "
                     f"+{s['lines_added']} / -{s['lines_removed']} lines")
    L += ["", "## Conversation", "", f"{len(msgs)} messages.", ""]
    for m in msgs:
        L += [f"### [{m['index']}] {m['from']} -> {m['to']}", "", m["message"], ""]
    (dst / "packet.md").write_text("\n".join(L))


def runs_in_order():
    inv = json.loads((C6 / "inventory.json").read_text())["runs"]
    src = {}
    for r in BP.index_runs():
        src[(r["assignment"], r["condition"])] = r
    for l in (H / "scaling_ext/progress_ext_scored.jsonl").read_text().splitlines():
        r = json.loads(l) if l.strip() else {}
        if r.get("status") == "complete":
            src[(r["name"], r["condition"])] = dict(arm=f"scale_{r['team_size']}", assignment=r["name"], condition=r["condition"],
                                                    dir=r["run_dir"], unusable=r["merged_tree_unusable"],
                                                    why=[k.replace("_", " ") for k, v in r["unusable_components"].items() if v])
    out = []
    for x in inv:
        r = dict(src[(x["assignment"], x["condition"])])
        assert r["arm"] == x["arm"], (r, x)
        r.update(size=x["size"], old_id=x["old_id"], src=x["src"])
        out.append(r)
    assert len(out) == 149
    return out


def words(s):
    return len(s.split())


def main():
    runs = runs_in_order()
    entries = [(i, v) for i in range(len(runs)) for v in ("FULL", "STRIPPED")]
    pos = list(range(len(entries)))
    random.Random(SEED).shuffle(pos)
    pk = C6 / "packets"
    assert not pk.exists(), "packets already built"
    pk.mkdir()
    BP.OUT = C6
    key, stats, mism = {}, {}, []
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="full_", dir=C6))
    full_dir = {}
    for i, r in enumerate(runs):            # FULL content once per run, then copied under its blind id
        BP.OUT = tmp
        log = {}
        BP.build(f"run{i:03d}", r, log)
        full_dir[i] = tmp / "packets" / f"run{i:03d}"
        old = (H / "coding/packets" if r["src"] == "original_3oct" else H / "scaling_ext/coding_ext/packets") / r["old_id"]
        for f in ("conversation.json", "outcome.json"):
            if (full_dir[i] / f).read_bytes() != (old / f).read_bytes():
                mism.append((r["old_id"], f))
    for k, p in enumerate(pos):
        bid = f"p{k + 1:03d}"
        i, v = entries[p]
        r = runs[i]
        dst = pk / bid
        cnt = dict(header_blocks=0, block_lines=0, call_lines=0, inline_spans=0, emptied_messages=0)
        if v == "FULL":
            shutil.copytree(full_dir[i], dst)
            md = (dst / "packet.md").read_text().replace(f"# Packet run{i:03d}", f"# Packet {bid}", 1)
            (dst / "packet.md").write_text(md)
        else:
            build_stripped(full_dir[i], dst, bid, cnt)
        md = (dst / "packet.md").read_text()
        conv = json.loads((dst / "conversation.json").read_text())
        key[bid] = dict(arm=r["arm"], size=r["size"], assignment=r["assignment"], condition=r["condition"], version=v,
                        earlier_id=r["old_id"], earlier_pass=r["src"])
        stats[bid] = dict(words=words(md), conv_words=sum(words(m["message"]) for m in conv), messages=len(conv),
                          leak={t: bool(re.search(rx, md, re.I)) for t, rx in LEAK.items()}, strip_counts=cnt)
    shutil.rmtree(tmp)
    # blocks
    blocks, cur, pending = [], [], []
    order = [f"p{k + 1:03d}" for k in range(len(pos))]
    twin = lambda b: (key[b]["assignment"], key[b]["condition"])
    queue = list(order)
    while queue or pending:
        cur = []
        nxt = []
        for b in pending:
            if twin(b) in {twin(x) for x in cur} or len(cur) >= 10:
                nxt.append(b)
            else:
                cur.append(b)
        while len(cur) < 10 and queue:
            b = queue.pop(0)
            if twin(b) in {twin(x) for x in cur}:
                nxt.append(b)
            else:
                cur.append(b)
        pending = nxt
        blocks.append(sorted(cur))
    for bl in blocks:
        assert len({twin(b) for b in bl}) == len(bl), bl
    assert sorted(b for bl in blocks for b in bl) == order
    (C6 / "KEY6.json").write_text(json.dumps(key, indent=1))
    (C6 / "blocks.json").write_text(json.dumps({f"{n + 1:02d}": bl for n, bl in enumerate(blocks)}, indent=1))
    (C6 / "packet_stats.json").write_text(json.dumps(dict(full_reproduction_mismatches=mism, packets=stats), indent=1))
    print("packets:", len(key), " blocks:", len(blocks), [len(b) for b in blocks])
    print("FULL reproduction mismatches:", mism)
    tot = {}
    for b, s in stats.items():
        for k2, v2 in s["strip_counts"].items():
            tot[k2] = tot.get(k2, 0) + v2
    print("strip counts:", tot)


if __name__ == "__main__":
    main()
