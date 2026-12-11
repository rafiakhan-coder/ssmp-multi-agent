#!/usr/bin/env python3
"""append_label_B.py - Rubric B copy of coding/append_label.py; only paths differ.
Validate one label and append it to coding2/labels_B.jsonl.

Usage:  python3 append_label_B.py label.json        (or JSON on stdin)
        python3 append_label_B.py --next            (print the next blind id to code)

Refuses (exit 1, nothing written) unless:
  - blind_id is the next uncoded id in blind-id order
  - gate is consistent with the packet's merged_tree_unusable
  - fields follow RUBRIC_B.md 1.6 (symptoms / cause from the fixed lists)
  - every evidence quote is an exact substring of the message at that index, sent by that agent
  - a coordination_failure has at least two quotes
Writes a progress line to progress.txt after every tenth label.
"""
import json, os, sys, pathlib, datetime

C = pathlib.Path.home() / "thesis" / "coding2"
LABELS, PROGRESS = C / "labels_B.jsonl", C / "progress_B.txt"
PACKETS = pathlib.Path.home() / "thesis" / "coding" / "packets"   # re-used, read-only
GATES = {"success", "implementation_failure", "coordination_failure"}
SYMPTOMS = {"work_overlap", "divergent_architecture", "repetition", "unresponsiveness",
            "unverifiable_claims", "broken_commitment", "dependency_access",
            "placeholder_misuse", "parameter_flow", "timing_dependency"}
CAUSES = {"expectation", "commitment", "communication"}
KEYS = {"blind_id", "gate", "primary_symptom", "secondary_symptoms", "cause", "evidence",
        "confidence", "note"}


def done():
    if not LABELS.exists():
        return []
    return [json.loads(l)["blind_id"] for l in LABELS.read_text().splitlines() if l.strip()]


def next_id():
    ids = sorted(p.name for p in PACKETS.iterdir() if p.is_dir())
    d = set(done())
    return next((i for i in ids if i not in d), None)


def fail(msg):
    print("REFUSED:", msg)
    sys.exit(1)


def main():
    if sys.argv[1:] == ["--next"]:
        print(next_id() or "ALL DONE")
        return
    raw = open(sys.argv[1]).read() if len(sys.argv) > 1 else sys.stdin.read()
    try:
        L = json.loads(raw)
    except Exception as e:
        fail(f"not valid JSON: {e}")
    if set(L) - KEYS:
        fail(f"unknown keys {sorted(set(L) - KEYS)}")
    bid = L.get("blind_id")
    if bid != next_id():
        fail(f"blind_id {bid} is not the next uncoded id ({next_id()})")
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
    with open(LABELS, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    n = len(done())
    if n % 10 == 0 or next_id() is None:
        with open(PROGRESS, "a") as f:
            f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')}  {n} labels written, "
                    f"last {bid}, next {next_id() or 'none'}\n")
    print(f"OK {bid} appended ({n} labels). Next: {next_id() or 'ALL DONE'}")


if __name__ == "__main__":
    main()
