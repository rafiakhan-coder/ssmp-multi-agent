"""
test_integration.py — proves the SSMP wiring works inside the real CooperBench
class, without any API calls and without spending anything.

It binds the real, patched `DefaultAgent.execute_actions` to a stand-in object
with a fake container and a fake model, then drives the exact sequence a real
agent would produce. Run it after `install_ssmp.py`.

    python3 test_integration.py
"""

import sys
from types import SimpleNamespace

from cooperbench.agents.mini_swe_agent_v2.agents.default import DefaultAgent
from cooperbench.agents.mini_swe_agent_v2 import ssmp as S

PASS, FAIL = "  PASS  ", "  FAIL  "
results = []


def check(label, condition, detail=""):
    results.append(bool(condition))
    print(f"{PASS if condition else FAIL}{label}")
    if detail and not condition:
        print(f"          {detail}")


class FakeEnv:
    """Stands in for the docker container. Records what actually got executed."""

    def __init__(self):
        self.ran = []

    def execute(self, action):
        cmd = action.get("command", "")
        self.ran.append(cmd)
        out = "src/jinja2/filters.py:310:def sync_do_groupby(" if "grep" in cmd else ""
        return {"output": out, "returncode": 0, "exception_info": ""}


class FakeModel:
    def format_observation_messages(self, message, outputs, tvars):
        return [{"role": "tool", "content": o["output"]} for o in outputs]


def make_agent(store, agent_id):
    a = SimpleNamespace(
        ssmp_store=store,
        ssmp_gate=S.SSMPGate(store, agent_id),
        agent_id=agent_id,
        comm=None,
        env=FakeEnv(),
        model=FakeModel(),
        get_template_vars=lambda: {},
        add_messages=lambda *m: list(m),
    )
    a.execute_actions = DefaultAgent.execute_actions.__get__(a, SimpleNamespace)
    return a


def run(agent, command):
    msg = {"extra": {"actions": [{"tool_name": "bash", "command": command}]}}
    return agent.execute_actions(msg)[0]["content"]


# ---------------------------------------------------------------- C2 enforced
print("\n=== C2  (SSMP_MODE=enforced) ===\n")
S.reset_shared_store()
store = S.get_shared_store(mode="enforced")
a1, a2 = make_agent(store, "agent1"), make_agent(store, "agent2")

out = run(a1, "sed -i '310s/foo/bar/' src/jinja2/filters.py")
check("R1 blocks an edit before the memory is consulted", "BLOCKED" in out, out)
check("R1 blocked command never reached the container", a1.env.ran == [], a1.env.ran)

out = run(a1, "ssmp read")
check("`ssmp read` is serviced host-side", "SHARED MEMORY" in out, out)
check("`ssmp read` never reached the container", a1.env.ran == [], a1.env.ran)

out = run(a1, "ssmp claim src/jinja2/filters.py 300-360")
check("agent1 can claim a region", "is now yours" in out, out)

out = run(a2, "ssmp claim src/jinja2/filters.py 340-400")
check("overlapping claim by agent2 is rejected", "REJECTED" in out, out)

out = run(a1, "sed -i '310s/foo/bar/' src/jinja2/filters.py")
check("after consulting, agent1's own edit is allowed", "BLOCKED" not in out, out)
check("allowed command did reach the container", len(a1.env.ran) == 1, a1.env.ran)

run(a2, "ssmp read")
out = run(a2, "cat > src/jinja2/filters.py <<'EOF'")
check("R3 blocks agent2 overwriting a file agent1 owns", "BLOCKED" in out, out)

out = run(a1, 'ssmp promise "add case_sensitive"')
check("promise with no artifact is rejected", "REJECTED" in out, out)

out = run(a1, 'ssmp promise "add case_sensitive" --ref sync_do_groupby')
check("promise with an artifact is accepted", "verifiable via" in out, out)

out = run(a1, "ssmp status")
check("State Tracker verifies the artifact against real files", "PRESENT" in out, out)

out = run(a1, "ssmp decide \"groupby stays case-insensitive\"\nls -la src/")
check("mixed line: ssmp serviced AND the rest still ran",
      "decision recorded" in out and any("ls -la" in c for c in a1.env.ran), out)

m = store.metrics()
check("compliance metrics recorded blocked edits", m["blocked_edits"] == 2, m)
check("compliance metrics recorded both agents consulting",
      m["agents_that_consulted"] == ["agent1", "agent2"], m)

# --------------------------------------------------------------- C1 available
print("\n=== C1  (SSMP_MODE=available) ===\n")
S.reset_shared_store()
store = S.get_shared_store(mode="available")
b1 = make_agent(store, "agent1")

out = run(b1, "sed -i '310s/foo/bar/' src/jinja2/filters.py")
check("no gate: edit allowed with no prior consultation", "BLOCKED" not in out, out)
check("the edit reached the container", len(b1.env.ran) == 1, b1.env.ran)

out = run(b1, "ssmp read")
check("memory is still available to use", "SHARED MEMORY" in out, out)

# --------------------------------------------------------------------- C0 off
print("\n=== C0  (SSMP_MODE=off) ===\n")
S.reset_shared_store()
store = S.get_shared_store(mode="off")
c1 = make_agent(store, "agent1")

out = run(c1, "sed -i '310s/foo/bar/' src/jinja2/filters.py")
check("edits are never gated", "BLOCKED" not in out, out)

run(c1, "ssmp read")
check("`ssmp` is NOT intercepted, it falls through to the container as usual",
      any("ssmp read" in c for c in c1.env.ran), c1.env.ran)

print(f"\n{sum(results)}/{len(results)} checks passed\n")
sys.exit(0 if all(results) else 1)
