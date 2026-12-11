#!/usr/bin/env python3
"""inventory.py - the 149-run universe (107 original + 42 extension), by team size, condition, assignment.
Reads coding/KEY.json and scaling_ext/coding_ext/KEY_ext.json. Writes coding6/inventory.json."""
import json, pathlib
from collections import defaultdict
H = pathlib.Path.home() / "thesis"
TS = {"two_agent_frozen": 2, "c3_two_agent": 2, "scale_3": 3, "scale_4": 4}
k = json.loads((H / "coding/KEY.json").read_text())
kx = json.loads((H / "scaling_ext/coding_ext/KEY_ext.json").read_text())
runs = [dict(src="original_3oct", old_id=b, size=TS[v["arm"]], arm=v["arm"], assignment=v["assignment"], condition=v["condition"])
        for b, v in k.items()]
runs += [dict(src="extension_7oct", old_id=b, size=int(v["assignment"][1]), arm=f"scale_{v['assignment'][1]}",
              assignment=v["assignment"], condition=v["condition"]) for b, v in kx.items()]
g = defaultdict(list)
for r in runs:
    g[(r["size"], r["condition"])].append(r["assignment"])
print("total runs:", len(runs), " original:", len(k), " extension:", len(kx))
assert len({(r["assignment"], r["condition"]) for r in runs}) == len(runs)
for key in sorted(g):
    print(f"team size {key[0]}  {key[1].upper()}  {len(g[key]):3d}  {' '.join(sorted(g[key]))}")
(H / "coding6/inventory.json").write_text(json.dumps(dict(total=len(runs), runs=runs), indent=1))
