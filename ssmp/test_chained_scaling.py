"""Scaling-arm pre-run check: chained `ssmp` calls on one line are each serviced.

Feeds the exact line observed in pilot gem4_c2_a through the same path the agent
loop uses (SSMP_CALL.findall -> handle_ssmp for each match -> strip_ssmp) and
asserts that both `read` and `claim` are recorded as calls, that the agent is
recorded as having consulted, and that the non-SSMP remainder survives.
"""
import os, sys, tempfile
os.environ["SSMP_METRICS_DIR"] = tempfile.mkdtemp()
from cooperbench.agents.mini_swe_agent_v2 import ssmp as S

fails = 0
def check(label, ok):
    global fails
    print(("PASS " if ok else "FAIL ") + label)
    fails += (not ok)

for mode in ("available", "enforced"):
    for sep in (";", "&&"):
        store = S.SSMPStore(mode=mode)
        line = f"ssmp read{sep} ssmp claim src/jinja2/ext.py 1-100{sep} ls -la"
        calls = S.SSMP_CALL.findall(line)
        outs = [S.handle_ssmp(store, "agent3", r, lambda c: "") for r in calls]
        verbs = [c["cmd"].split()[0] for c in store.calls]
        tag = f"[{mode}, '{sep}']"
        check(f"{tag} two calls parsed: {calls}", len(calls) == 2)
        check(f"{tag} read recorded as a call: {verbs}", "read" in verbs)
        check(f"{tag} claim recorded as a call", "claim" in verbs)
        check(f"{tag} agent3 recorded as consulted", "agent3" in store.consulted)
        check(f"{tag} claim registered in store", len(store.claims()) == 1)
        check(f"{tag} remainder preserved: {S.strip_ssmp(line)!r}",
              S.strip_ssmp(line).strip() == "ls -la")

print(f"\n{24 - fails}/24 checks passed" if True else "")
sys.exit(1 if fails else 0)
