#!/usr/bin/env python3
"""append_label6.py - the coding/append_label.py validator, applied to the coding6 packets.

Identical checks to coding/append_label.py (gate consistent with merged_tree_unusable; fields per RUBRIC.md 1.6;
symptoms and cause from the fixed lists; a coordination_failure has >= 2 quotes; every quote an exact substring of
the message at that index, sent by that agent). Two administrative differences only:
  - order is enforced within the annotator's block (--block NN, coding6/blocks.json), not across all packets,
    because blocks are coded by separate instances;
  - labels go to coding6/labels6.jsonl (appended under a file lock).
Usage: python3 -B append_label6.py --block NN '<json>'      |   python3 -B append_label6.py --block NN --next
"""
import json, os, sys, fcntl, pathlib, datetime

C = pathlib.Path.home() / "thesis" / "coding6"
LABELS, PROGRESS, PACKETS = C / "labels6.jsonl", C / "progress6.txt", C / "packets"
GATES = {"success", "implementation_failure", "coordination_failure"}
SYMPTOMS = {"work_overlap", "divergent_architecture", "repetition", "unresponsiveness",
            "unverifiable_claims", "broken_commitment", "dependency_access",
            "placeholder_misuse", "parameter_flow", "timing_dependency"}
CAUSES = {"expectation", "commitment", "communication"}
KEYS = {"blind_id", "gate", "primary_symptom", "secondary_symptoms", "cause", "evidence", "confidence", "note"}


def fail(msg):
    print("REFUSED:", msg)
    sys.exit(1)


def done():
    if not LABELS.exists():
        return []
    return [json.loads(l)["blind_id"] for l in LABELS.read_text().splitlines() if l.strip()]


def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[0] != "--block":
        fail("usage: --block NN '<json>'  or  --block NN --next")
    blocks = json.loads((C / "blocks.json").read_text())
    blk = a[1].zfill(2)
    if blk not in blocks:
        fail(f"no block {a[1]!r}")
    mine = blocks[blk]
    d = set(done())
    nxt = next((i for i in mine if i not in d), None)
    if a[2:] == ["--next"]:
        print(nxt or "BLOCK DONE")
        return
    raw = a[2] if len(a) > 2 else sys.stdin.read()
    try:
        L = json.loads(raw)
    except Exception as e:
        fail(f"not valid JSON: {e}")
    if not isinstance(L, dict):
        fail("label must be a JSON object")
    if set(L) - KEYS:
        fail(f"unknown keys {sorted(set(L) - KEYS)}")
    bid = L.get("blind_id")
    if bid != nxt:
        fail(f"blind_id {bid} is not the next uncoded id of block {blk} ({nxt})")
    out = json.loads((PACKETS / bid / "outcome.json").read_text())
    conv = json.loads((PACKETS / bid / "conversation.json").read_text())
    g = L.get("gate")
    if g not in GATES:
        fail(f"gate {g!r} not one of {sorted(GATES)}")
    if (g == "success") != (out["merged_tree_unusable"] == 0):
        fail(f"gate {g} inconsistent with merged_tree_unusable={out['merged_tree_unusable']}")
    if L.get("confidence") not in ("high", "low"):
        fail("confidence must be 'high' or 'low'")
    ev = L.get("evidence") or []
    if g == "coordination_failure":
        if L.get("primary_symptom") not in SYMPTOMS:
            fail(f"primary_symptom {L.get('primary_symptom')!r} not in the ten")
        sec = L.get("secondary_symptoms") or []
        if not isinstance(sec, list) or set(sec) - SYMPTOMS or L["primary_symptom"] in sec:
            fail("secondary_symptoms must be a list drawn from the ten, not repeating the primary")
        if L.get("cause") not in CAUSES:
            fail(f"cause {L.get('cause')!r} not one of {sorted(CAUSES)}")
        if len(ev) < 2:
            fail("coordination_failure needs at least two quotes")
    else:
        if L.get("cause") is not None or L.get("primary_symptom") is not None or L.get("secondary_symptoms"):
            fail("only coordination_failure carries symptoms and a cause (use null / [])")
    for e in ev:
        idx, ag, q = e.get("index"), e.get("agent"), e.get("quote")
        if not isinstance(idx, int) or not 1 <= idx <= len(conv):
            fail(f"evidence index {idx!r} out of range 1..{len(conv)}")
        m = conv[idx - 1]
        if m["from"] != ag:
            fail(f"message {idx} is from {m['from']}, not {ag}")
        if not q or len(q.strip()) < 10:
            fail("quote empty or shorter than 10 characters")
        if q not in m["message"]:
            fail(f"quote not found verbatim in message {idx}: {q[:80]!r}")
    rec = {k: L.get(k) for k in ("blind_id", "gate", "primary_symptom", "secondary_symptoms",
                                 "cause", "evidence", "confidence", "note")}
    rec["secondary_symptoms"] = rec["secondary_symptoms"] or []
    rec["evidence"] = ev
    rec["block"] = blk
    with open(LABELS, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    rest = next((i for i in mine if i not in set(done())), None)
    if rest is None:
        with open(PROGRESS, "a") as f:
            f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')}  block {blk} complete, {len(done())} labels in total\n")
    print(f"OK {bid} appended. Next in block {blk}: {rest or 'BLOCK DONE'}")


if __name__ == "__main__":
    main()
