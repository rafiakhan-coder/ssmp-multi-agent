#!/usr/bin/env python3
"""make_validation.py - draw the 20-run human validation set and write coding sheets (Section 5).

Draw (seed 42): conditions in sorted order (c0, c1, c2, c3); for each, random.Random(42)-driven
sample of 4 blind ids from that condition; then 4 more from all remaining ids; sorted for output.
A single Random(42) instance is used throughout, so the draw is reproducible.
Sheets contain the blinded conversation, a one-line outcome, the rubric's 1.2 and 1.4 text
(copied from RUBRIC.md), and blank GATE / CAUSE / QUOTE fields. No annotator label is written.
"""
import json, random, re, pathlib

C = pathlib.Path.home() / "thesis" / "coding"
key = json.loads((C / "KEY.json").read_text())
rng = random.Random(42)
ids = sorted(key)
chosen = []
for cond in sorted({v["condition"] for v in key.values()}):
    pool = [b for b in ids if key[b]["condition"] == cond]
    chosen += rng.sample(pool, 4)
rest = [b for b in ids if b not in chosen]
chosen += rng.sample(rest, 20 - len(chosen))
chosen = sorted(chosen)
(C / "human_validation_set.txt").write_text(
    "# Human validation set: 20 blind ids, seed 42, at least 4 per condition (see make_validation.py)\n"
    + "\n".join(chosen) + "\n")

rubric = (C / "RUBRIC.md").read_text()
sec12 = re.search(r"### 1\.2 .*?(?=### 1\.3)", rubric, re.S).group(0).strip()
sec14 = re.search(r"### 1\.4 .*?(?=### 1\.5)", rubric, re.S).group(0).strip()

out_dir = C / "human_sheets"
out_dir.mkdir(exist_ok=True)
for b in chosen:
    pk = C / "packets" / b
    conv = json.loads((pk / "conversation.json").read_text())
    o = json.loads((pk / "outcome.json").read_text())
    feats = "; ".join(f"feature {x['feature_id']} ({x['agent']}) {x['tests_passed']}p/{x['tests_failed']}f"
                      for x in o["feature_results"])
    line = (f"merged_tree_unusable = {o['merged_tree_unusable']}"
            f" ({', '.join(o['unusable_reasons']) or 'usable'}); merge {o['merge'].get('status')}"
            + (f" (conflict with {o['merge']['conflict_with']})" if o["merge"].get("conflict_with") else "")
            + f"; tests: {feats}")
    L = [f"# Human coding sheet — {b}", "",
         f"Agents: {', '.join(f'{a} (feature {v['feature_id']})' for a, v in o['agents'].items())}. "
         f"Patches and full test output, if wanted: `coding/packets/{b}/`.", "",
         "## Outcome", "", line, "",
         f"## Conversation ({len(conv)} messages)", ""]
    if not conv:
        L += ["(no messages)", ""]
    for m in conv:
        L += [f"### [{m['index']}] {m['from']} → {m['to']}", "", m["message"], ""]
    L += ["---", "", "## Your coding", "",
          "Write after the colon. Gate: success / implementation_failure / coordination_failure. "
          "Cause (only if coordination_failure): expectation / commitment / communication. "
          "Quotes: agent, message index, exact text.", "",
          "GATE: ", "", "CAUSE: ", "", "TWO QUOTES:", "", "1. ", "", "2. ", "", "---", "",
          "## Rubric (from RUBRIC.md)", "", sec12, "", sec14, ""]
    (out_dir / f"{b}.md").write_text("\n".join(L))

print("validation set:", " ".join(chosen))
from collections import Counter
print("by condition:", dict(sorted(Counter(key[b]["condition"] for b in chosen).items())))
print("by arm:", dict(sorted(Counter(key[b]["arm"] for b in chosen).items())))
