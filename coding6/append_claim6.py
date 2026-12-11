#!/usr/bin/env python3
"""append_claim6.py - validate one claim record (CLAIM_EXTRACTOR_PROMPT.md) and append it to coding6/claims_ext.jsonl.
Refuses unless: the packet is one of x001-x042; for a claim, the index is in range, the sender matches, the quote is a
verbatim substring (>= 10 characters) of that message, kind is completion/forward, identifiers is a non-empty list;
for a packet_done record, n_messages matches the packet."""
import json, sys, fcntl, pathlib
H = pathlib.Path.home() / "thesis"
PK = H / "scaling_ext/coding_ext/packets"
OUT = H / "coding6/claims_ext.jsonl"


def fail(m):
    print("REFUSED:", m); sys.exit(1)


raw = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
try:
    x = json.loads(raw)
except Exception as e:
    fail(f"not valid JSON: {e}")
b = x.get("blind_id")
if not isinstance(b, str) or not (PK / b / "conversation.json").exists():
    fail(f"unknown packet {b!r}")
conv = json.loads((PK / b / "conversation.json").read_text())
if x.get("packet_done"):
    if set(x) != {"blind_id", "packet_done", "n_messages", "n_claims"}:
        fail("packet_done record must have exactly blind_id, packet_done, n_messages, n_claims")
    if x["n_messages"] != len(conv):
        fail(f"n_messages {x['n_messages']} != {len(conv)}")
else:
    keys = {"blind_id", "index", "agent", "quote", "kind", "verb", "identifiers", "borderline"}
    if set(x) != keys:
        fail(f"keys must be exactly {sorted(keys)}")
    i = x["index"]
    if not isinstance(i, int) or not 1 <= i <= len(conv):
        fail(f"index {i!r} out of range 1..{len(conv)}")
    m = conv[i - 1]
    if m["from"] != x["agent"]:
        fail(f"message {i} is from {m['from']}, not {x['agent']}")
    q = x["quote"]
    if not isinstance(q, str) or len(q.strip()) < 10 or q not in m["message"]:
        fail(f"quote not found verbatim in message {i}: {str(q)[:80]!r}")
    if x["kind"] not in ("completion", "forward"):
        fail("kind must be completion or forward")
    if not isinstance(x["identifiers"], list) or not x["identifiers"] or not all(isinstance(s, str) and s.strip() for s in x["identifiers"]):
        fail("identifiers must be a non-empty list of strings")
    if not isinstance(x["borderline"], bool):
        fail("borderline must be true or false")
with open(OUT, "a") as f:
    fcntl.flock(f, fcntl.LOCK_EX)
    f.write(json.dumps(x, ensure_ascii=False) + "\n")
print("OK", b, "packet done" if x.get("packet_done") else f"claim at message {x['index']}")
