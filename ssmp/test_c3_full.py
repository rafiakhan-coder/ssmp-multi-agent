"""C3 pre-run validation: SSMP_MODE=full (rules R2, R4, R5 and the loop guard).

Free: no model calls, no containers. Exercises the installed module through the
same path the agent loop uses (SSMP_CALL.findall -> handle_ssmp -> strip_ssmp ->
SSMPGate.check), and proves that `enforced` (C2) behaves exactly as before v9 by
replaying every command of the frozen two-agent C2 arm through the pre-v9 module
and the installed module side by side.

Reads logs/ (frozen) read-only. Store flushes go to a temp dir.
"""
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["SSMP_METRICS_DIR"] = tempfile.mkdtemp(prefix="ssmp_c3_test_")
os.environ.pop("SSMP_RUN_TAG", None)

from cooperbench.agents.mini_swe_agent_v2 import ssmp as S  # noqa: E402

H = Path.home() / "thesis"
fails = 0
total = 0


def check(label, ok):
    global fails, total
    total += 1
    print(("PASS " if ok else "FAIL ") + label)
    fails += (not ok)


def run(store, agent, cmd):
    """One agent command through the default.py path. Returns (refusal, outputs)."""
    gate = S.SSMPGate(store, agent)
    calls = S.SSMP_CALL.findall(cmd)
    outs = [S.handle_ssmp(store, agent, r, lambda c: "") for r in calls]
    rest = S.strip_ssmp(cmd) if calls else cmd
    deny = gate.check(rest) if rest.strip() else None
    return deny, outs


def last_rule(store):
    return store.blocked[-1]["rule"] if store.blocked else None


EDIT = "sed -i '5a\\x = 1' src/jinja2/filters.py"
SUBMIT = "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"

# ---------------------------------------------------------------- mode
st = S.SSMPStore(mode="full")
check("01 mode 'full' accepted by SSMPStore", st.mode == "full")
check("02 MODES still contains off/available/enforced",
      all(m in S.SSMPStore.MODES for m in ("off", "available", "enforced")))

# ---------------------------------------------------------------- R1 under full
st = S.SSMPStore(mode="full")
d, _ = run(st, "agent1", EDIT)
c2 = S.SSMPStore(mode="enforced")
d2, _ = run(c2, "agent1", EDIT)
check("03 full: R1 still fires before any read, text identical to C2",
      last_rule(st) == "R1" and d == d2)

# ---------------------------------------------------------------- R2
st = S.SSMPStore(mode="full")
run(st, "agent1", "ssmp read")
d, _ = run(st, "agent1", EDIT)
check("04 full: write refused by R2 when Decision Log is empty",
      d is not None and last_rule(st) == "R2")
check("05 R2 refusal names the exact command", d is not None and 'ssmp decide "' in d)
run(st, "agent2", 'ssmp decide "agent2 owns filters"')
d, _ = run(st, "agent1", EDIT)
check("06 full: another agent's decision does NOT unlock R2 for agent1",
      d is not None and last_rule(st) == "R2")
run(st, "agent1", 'ssmp decide "add the x filter at line 5"')
d, _ = run(st, "agent1", EDIT)
check("07 full: same write allowed after one decide", d is None)
n_before = len(st.blocked)
for _ in range(10):
    run(st, "agent1", EDIT)
check("08 R2 is a one-time unlock: 10 further writes, no refusal",
      len(st.blocked) == n_before)

# ---------------------------------------------------------------- R4
st = S.SSMPStore(mode="full")
run(st, "agent1", "ssmp read")
run(st, "agent1", 'ssmp decide "x"')
run(st, "agent1", "ssmp claim src/jinja2/filters.py 1-50")
d, _ = run(st, "agent1", EDIT)
check("09 full: write to own claimed file refused by R4 with no promise",
      d is not None and last_rule(st) == "R4")
check("10 R4 refusal names the exact command",
      d is not None and 'ssmp promise "' in d and "--ref" in d)
run(st, "agent1", 'ssmp promise "add x"')  # no --ref: rejected, stores nothing
d, _ = run(st, "agent1", EDIT)
check("11 full: a promise WITHOUT --ref does not unlock R4",
      d is not None and last_rule(st) == "R4" and len(st.contracts()) == 0)
d_other, _ = run(st, "agent1", "sed -i '3a\\y' src/jinja2/utils.py")
check("12 full: R4 does not fire on a file the agent has not claimed", d_other is None)
run(st, "agent1", 'ssmp promise "add x filter" --ref do_x')
d, _ = run(st, "agent1", EDIT)
check("13 full: same write allowed after one promise --ref", d is None)

# ---------------------------------------------------------------- R5
st = S.SSMPStore(mode="full")
d, _ = run(st, "agent1", SUBMIT)
check("14 full: submit refused by R5 before ssmp status",
      d is not None and last_rule(st) == "R5")
run(st, "agent1", "ssmp read")
d, _ = run(st, "agent1", SUBMIT)
check("15 full: `ssmp read` does NOT satisfy R5", d is not None and last_rule(st) == "R5")
run(st, "agent1", "ssmp status")
d, _ = run(st, "agent1", SUBMIT)
check("16 full: submit allowed after ssmp status", d is None)
st = S.SSMPStore(mode="full")
d, _ = run(st, "agent2", "ssmp status; " + SUBMIT)
check("17 full: `ssmp status; echo COMPLETE...` in one command is allowed", d is None)
st = S.SSMPStore(mode="full")
d, _ = run(st, "agent2", "git push origin HEAD && " + SUBMIT)
check("18 full: chained submit (`git push && echo COMPLETE...`) is gated by R5",
      d is not None and last_rule(st) == "R5")

# ---------------------------------------------------------------- C2 unchanged
st = S.SSMPStore(mode="enforced")
run(st, "agent1", "ssmp read")
run(st, "agent1", "ssmp claim src/jinja2/filters.py 1-50")
d_w, _ = run(st, "agent1", EDIT)
d_s, _ = run(st, "agent1", SUBMIT)
check("19 enforced: write allowed with no decide (R2 absent in C2)", d_w is None)
check("20 enforced: claimed-file write allowed with no promise (R4 absent in C2)", d_w is None)
check("21 enforced: submit allowed with no status (R5 absent in C2)", d_s is None)
check("22 enforced: no refusal recorded at all", st.blocked == [])
st = S.SSMPStore(mode="enforced")
run(st, "agent1", EDIT)
check("23 enforced: blocked_detail keys unchanged {agent,rule,cmd,ts}",
      set(st.blocked[0]) == {"agent", "rule", "cmd", "ts"})
check("24 enforced: metrics() carries no loop-guard keys",
      not any(k.startswith("loop_guard") for k in st.metrics()))
for m in ("off", "available"):
    st = S.SSMPStore(mode=m)
    d, _ = run(st, "agent1", EDIT)
    d2, _ = run(st, "agent1", SUBMIT)
    check(f"25 {m}: gate allows everything, as before", d is None and d2 is None)

# ---------------------------------------------------------------- R3 identical in full and enforced
cmds = [
    "sed -i '10,20s/a/b/' src/jinja2/filters.py",
    "sed -i '200a\\z' src/jinja2/filters.py",
    "cat <<'EOF' > src/jinja2/filters.py\nx\nEOF",
    "python3 - <<'PY'\nopen('src/jinja2/filters.py','w').write('x')\nPY",
]
same = True
for c in cmds:
    out = []
    for mode in ("enforced", "full"):
        st = S.SSMPStore(mode=mode)
        for a in ("agent1", "agent2"):
            run(st, a, "ssmp read")
            run(st, a, f'ssmp decide "{a}"')
            run(st, a, f'ssmp promise "p" --ref sym_{a}')
        run(st, "agent2", "ssmp claim src/jinja2/filters.py 1-50")
        d, _ = run(st, "agent1", c)
        out.append((d, last_rule(st)))
    same &= out[0] == out[1]
check("26 R3 / R3-overwrite: same rule and same text under full and enforced", same)

# ---------------------------------------------------------------- loop guard
st = S.SSMPStore(mode="full")
run(st, "agent1", "ssmp read")
msgs = [run(st, "agent1", EDIT)[0] for _ in range(4)]
check("27 loop guard: refusals 1-4 are NOT escalated",
      all("in a row" not in m for m in msgs) and not any(b["escalated"] for b in st.blocked))
m5 = run(st, "agent1", EDIT)[0]
check("28 loop guard: refusal 5 IS escalated", m5 is not None and "refusal 5 in a row" in m5
      and st.blocked[-1]["escalated"] is True)
check("29 escalated message carries the literal command with the path filled in",
      'ssmp decide "src/jinja2/filters.py:' in m5)
check("30 escalation never allows the write (still refused, rule R2)",
      m5 is not None and last_rule(st) == "R2")
met = st.metrics()
check("31 escalation logged in metrics (loop_guard_escalations == 1, threshold 5)",
      met.get("loop_guard_escalations") == 1 and met.get("loop_guard_threshold") == 5)
m6 = run(st, "agent1", EDIT)[0]
check("32 refusal 6 stays escalated and is logged", "refusal 6 in a row" in m6
      and st.metrics()["loop_guard_escalations"] == 2)
st = S.SSMPStore(mode="full")
run(st, "agent1", "ssmp read")
for _ in range(4):
    run(st, "agent1", EDIT)
run(st, "agent1", SUBMIT)  # R5 refusal: a different rule breaks the R2 streak
m = run(st, "agent1", EDIT)[0]
check("33 a different rule's refusal resets the streak (no escalation)",
      "in a row" not in m)
st = S.SSMPStore(mode="full")
run(st, "agent1", "ssmp read")
for _ in range(4):
    run(st, "agent1", EDIT)
for _ in range(4):
    run(st, "agent1", "cat src/jinja2/filters.py")  # not gated: does not reset
m = run(st, "agent1", EDIT)[0]
check("34 ungated commands between refusals do not reset the streak", "refusal 5 in a row" in m)
st = S.SSMPStore(mode="full")
run(st, "agent1", "ssmp read")
for _ in range(4):
    run(st, "agent2", EDIT)
m = run(st, "agent1", EDIT)[0]
check("35 counter is per agent (agent2's refusals do not escalate agent1)", "in a row" not in m)
st = S.SSMPStore(mode="enforced")
for _ in range(6):
    run(st, "agent1", EDIT)
check("36 enforced: no loop guard (6 R1 refusals, none escalated, same text)",
      len({run(st, 'agent1', EDIT)[0]} ) == 1 and "in a row" not in run(st, "agent1", EDIT)[0])

# ---------------------------------------------------------------- chained-command parser
for sep in (";", "&&"):
    for mode in ("enforced", "full"):
        st = S.SSMPStore(mode=mode)
        line = f'ssmp decide "x"{sep} ssmp claim a.py 1-10'
        calls = S.SSMP_CALL.findall(line)
        run(st, "agent1", line)
        verbs = [c["cmd"].split()[0] for c in st.calls]
        check(f"37 [{mode} '{sep}'] `ssmp decide \"x\"{sep} ssmp claim a.py 1-10` parsed as two calls",
              len(calls) == 2 and verbs == ["decide", "claim"]
              and len(st.decisions()) == 1 and len(st.claims()) == 1)

# ---------------------------------------------------------------- C2 equivalence on real data
# Every command of the frozen two-agent C2 arm, replayed in time order through the
# pre-v9 module and through the installed module, both under `enforced`.
import importlib.machinery  # noqa: E402
# The backup has no .py suffix, so the loader must be given explicitly.
_pre = str(H / "ssmp" / "ssmp.py.pre_v9")
spec = importlib.util.spec_from_file_location(
    "ssmp_pre_v9", _pre, loader=importlib.machinery.SourceFileLoader("ssmp_pre_v9", _pre))
OLD = importlib.util.module_from_spec(spec)
sys.modules["ssmp_pre_v9"] = OLD  # dataclasses resolve their module through sys.modules
spec.loader.exec_module(OLD)
sys.path.insert(0, str(H))
import analyse_scale as A  # noqa: E402  (read-only timeline reader)


def replay_with(mod, tl):
    store = mod.SSMPStore(mode="enforced")
    outs = []
    for _ts, agent, cmd in tl:
        gate = mod.SSMPGate(store, agent)
        calls = mod.SSMP_CALL.findall(cmd)
        for r in calls:
            outs.append(("call", mod.handle_ssmp(store, agent, r, lambda c: "")))
        rest = mod.strip_ssmp(cmd) if calls else cmd
        if rest.strip():
            outs.append(("gate", gate.check(rest)))
    return outs, [(b["agent"], b["rule"], b["cmd"]) for b in store.blocked]


n_cmds = n_runs = 0
identical = True
for i in range(1, 18):
    a = f"a{i:02d}"
    feats = json.loads((H / f"subset_{a}.json").read_text())[0]["features"]
    base = H / "logs" / f"{a}_c2" / "coop" / "pallets_jinja_task" / "1559" / ("f" + "_f".join(map(str, feats)))
    tl = sorted(A.agent_timelines(base), key=lambda x: x[0])
    if not tl:
        continue
    n_runs += 1
    n_cmds += len(tl)
    o_old = replay_with(OLD, tl)
    o_new = replay_with(S, tl)
    if o_old != o_new:
        identical = False
        print(f"     difference in {a}")
check(f"38 enforced, real data: {n_cmds} commands from {n_runs} frozen C2 runs give "
      f"byte-identical replies and refusals under pre-v9 and v9", identical and n_runs == 17)

print(f"\n{total - fails}/{total} checks passed")
sys.exit(1 if fails else 0)
