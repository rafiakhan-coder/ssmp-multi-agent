#!/usr/bin/env python3
"""agreement.py - annotator vs human agreement on the 20-run validation set (Section 5).

Run AFTER the operator has filled the GATE and CAUSE fields on every sheet in
coding/human_sheets/. Reads the sheets, human_validation_set.txt and labels.jsonl.
Prints and writes coding/agreement_results.json:
  - gate agreement over all sheets, Cohen's kappa, Wilson 95% interval
  - cause agreement among runs BOTH parties called coordination_failure, kappa, Wilson 95%
"""
import json, math, re, sys, pathlib
from collections import Counter

C = pathlib.Path.home() / "thesis" / "coding"
GATES = {"success", "implementation_failure", "coordination_failure"}
CAUSES = {"expectation", "commitment", "communication"}


def norm(v):
    return re.sub(r"[\s\-]+", "_", v.strip().strip("`*_ ").lower()) if v else ""


def field(text, name):
    text = text.split("## Your coding", 1)[-1].split("## Rubric", 1)[0]
    m = re.search(rf"^[ \t]*\**{name}\**[ \t]*:[ \t]*\**[ \t]*(.*)$", text, re.M | re.I)
    return norm(m.group(1)) if m else ""


def wilson(k, n, z=1.959963984540054):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


def kappa(pairs):
    n = len(pairs)
    if n == 0:
        return float("nan")
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return float("nan") if pe == 1 else (po - pe) / (1 - pe)


ids = [l.strip() for l in (C / "human_validation_set.txt").read_text().splitlines()
       if re.fullmatch(r"r\d{3}", l.strip())]
labels = {json.loads(l)["blind_id"]: json.loads(l) for l in (C / "labels.jsonl").read_text().splitlines() if l.strip()}
human, problems = {}, []
for b in ids:
    t = (C / "human_sheets" / f"{b}.md").read_text()
    g, c = field(t, "GATE"), field(t, "CAUSE")
    if g not in GATES:
        problems.append(f"{b}: GATE {g!r} not one of {sorted(GATES)}")
    elif g == "coordination_failure" and c not in CAUSES:
        problems.append(f"{b}: CAUSE {c!r} not one of {sorted(CAUSES)}")
    human[b] = (g, c if g == "coordination_failure" else None)
if problems:
    print("Sheets not filled in (or unreadable) — nothing computed:")
    print("\n".join("  " + p for p in problems))
    sys.exit(1)

gp = [(labels[b]["gate"], human[b][0]) for b in ids]
gk = sum(a == h for a, h in gp)
both = [b for b in ids if labels[b]["gate"] == "coordination_failure" and human[b][0] == "coordination_failure"]
cp = [(labels[b]["cause"], human[b][1]) for b in both]
ck = sum(a == h for a, h in cp)
res = {
    "n_sheets": len(ids),
    "gate": {"agree": gk, "n": len(gp), "raw": gk / len(gp), "wilson95": wilson(gk, len(gp)), "kappa": kappa(gp),
             "confusion_annotator_vs_human": {f"{a}|{h}": v for (a, h), v in Counter(gp).items()}},
    "cause": {"agree": ck, "n": len(cp), "raw": ck / len(cp) if cp else None, "wilson95": wilson(ck, len(cp)),
              "kappa": kappa(cp), "both_coordination_failure": both,
              "confusion_annotator_vs_human": {f"{a}|{h}": v for (a, h), v in Counter(cp).items()}},
    "disagreements": [{"blind_id": b, "annotator": [labels[b]["gate"], labels[b]["cause"]], "human": list(human[b])}
                      for b in ids if (labels[b]["gate"], labels[b]["cause"]) != human[b]],
}
(C / "agreement_results.json").write_text(json.dumps(res, indent=1))
g, c = res["gate"], res["cause"]
print(f"Gate  : {g['agree']}/{g['n']} = {g['raw']:.2f}  Wilson 95% [{g['wilson95'][0]:.2f}, {g['wilson95'][1]:.2f}]  "
      f"kappa = {g['kappa']:.2f}")
if c["n"]:
    print(f"Cause : {c['agree']}/{c['n']} = {c['raw']:.2f}  Wilson 95% [{c['wilson95'][0]:.2f}, {c['wilson95'][1]:.2f}]  "
          f"kappa = {c['kappa']:.2f}  (runs both called coordination_failure)")
else:
    print("Cause : no run was called coordination_failure by both parties")
for d in res["disagreements"]:
    print(f"  disagree {d['blind_id']}: annotator {d['annotator']}  human {d['human']}")
