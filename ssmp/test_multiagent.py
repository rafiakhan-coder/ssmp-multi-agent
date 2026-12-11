"""
test_multiagent.py — exercises SSMP at team sizes 2, 3 and 4.

Why this exists
---------------
Every SSMP test written so far assumes exactly two agents, because every live
run so far has used two. The thesis design scales the team to three and four
agents, following the CooperBench scaling experiment (68.6% at 2 agents, 46.5%
at 3, 30.0% at 4). Before any paid collection at those team sizes, the protocol
has to be shown to behave correctly when an agent has more than one partner.

The difference is not cosmetic. With two agents, "the other agent" is a single
object and several protocol questions collapse into one. With four, they do not:

  * a claim must be checked against every other agent's claims, not one;
  * a refusal must name the correct owner out of several;
  * a release by one owner must free that owner's region and no one else's;
  * a whole-file write must be refused if ANY other agent owns any part;
  * an edit spanning several foreign regions must still be refused.

What this file does NOT do
--------------------------
It makes no API calls and spends nothing. It binds the real, patched
`DefaultAgent.execute_actions` to a stand-in object with a fake container and a
fake model, exactly as `test_integration.py` does, and drives the sequences a
real team would produce.

Run it after `install_ssmp.py`, `patch_v3.py` and `patch_v4_vertex_compat.py`:

    cd ~/thesis && source .venv/bin/activate
    cd ~/thesis/ssmp && python3 test_multiagent.py

Exit status 0 means every invariant held at all three team sizes.
"""

import os
import sys
from types import SimpleNamespace

from cooperbench.agents.mini_swe_agent_v2.agents.default import DefaultAgent
from cooperbench.agents.mini_swe_agent_v2 import ssmp as S

PASS, FAIL = "  PASS  ", "  FAIL  "
results = []

PATH = "src/jinja2/filters.py"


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


def make_team(mode, n):
    """A fresh shared store and n agents bound to it."""
    S.reset_shared_store()
    store = S.get_shared_store(mode=mode)
    return store, [make_agent(store, f"agent{i + 1}") for i in range(n)]


def run(agent, command):
    msg = {"extra": {"actions": [{"tool_name": "bash", "command": command}]}}
    return agent.execute_actions(msg)[0]["content"]


def region(i):
    """Agent i's disjoint region: agent1 100-150, agent2 200-250, and so on."""
    start = 100 * (i + 1)
    return start, start + 50


# ===========================================================================
# Part A — invariants that must hold at every team size
# ===========================================================================

for n in (2, 3, 4):
    print(f"\n=== C2 enforced, team size {n} ===\n")
    store, agents = make_team("enforced", n)

    # R1 — every agent, not just the first, is gated before consulting.
    blocked_before = []
    for i, a in enumerate(agents):
        s, _ = region(i)
        blocked_before.append("BLOCKED" in run(a, f"sed -i '{s + 5}s/foo/bar/' {PATH}"))
    check(f"R1 blocks all {n} agents before they consult memory",
          all(blocked_before), blocked_before)
    check("no blocked command reached a container",
          all(a.env.ran == [] for a in agents),
          [a.env.ran for a in agents])

    for a in agents:
        run(a, "ssmp read")
    check(f"all {n} agents are recorded as having consulted",
          store.metrics()["agents_that_consulted"] == [f"agent{i + 1}" for i in range(n)],
          store.metrics()["agents_that_consulted"])

    # Disjoint claims — every one must be accepted.
    accepted = []
    for i, a in enumerate(agents):
        s, e = region(i)
        accepted.append("is now yours" in run(a, f"ssmp claim {PATH} {s}-{e}"))
    check(f"all {n} disjoint claims are accepted", all(accepted), accepted)
    check(f"the registry holds exactly {n} live claims",
          len(store.claims()) == n, [c.render() for c in store.claims()])

    # The registry the agent reads must list every owner, not just one partner.
    view = run(agents[0], "ssmp read")
    check("`ssmp read` shows every owner in the File Registry",
          all(f"agent{i + 1}" in view for i in range(n)), view)

    # Conflict detection must scan ALL agents. The last agent tries to take a
    # slice of the FIRST agent's region, which is not its "partner" at n >= 3.
    s1, _ = region(0)
    out = run(agents[-1], f"ssmp claim {PATH} {s1 + 5}-{s1 + 20}")
    check("an overlapping claim is rejected and names the true owner",
          "REJECTED" in out and "agent1" in out, out)

    # Each agent may edit inside its own region.
    own_ok = []
    for i, a in enumerate(agents):
        s, _ = region(i)
        own_ok.append("BLOCKED" not in run(a, f"sed -i '{s + 5}s/foo/bar/' {PATH}"))
    check("every agent may edit inside its own claimed region", all(own_ok), own_ok)

    # Every agent must be refused from every other agent's region.
    cross_bad = []
    for i, a in enumerate(agents):
        for j in range(n):
            if i == j:
                continue
            s, _ = region(j)
            out = run(a, f"sed -i '{s + 5}s/foo/bar/' {PATH}")
            if "BLOCKED" not in out or f"agent{j + 1}" not in out:
                cross_bad.append((f"agent{i + 1}", f"agent{j + 1}", out[:80]))
    check(f"all {n * (n - 1)} cross-agent edits are refused, naming the right owner",
          not cross_bad, cross_bad[:3])

    # A whole-file write destroys everyone's work, so it must be refused for all.
    wf = [("BLOCKED" in run(a, f"cat > {PATH} <<'EOF'")) for a in agents]
    check("a whole-file rewrite is refused for every agent", all(wf), wf)

    # A Python-mediated whole-file write (the v3 detection path) likewise.
    py_cmd = ("python << 'PYSCRIPT'\n"
              f"with open('{PATH}', 'w') as f:\n"
              "    f.write(content)\n"
              "PYSCRIPT")
    pw = [("BLOCKED" in run(a, py_cmd)) for a in agents]
    check("a Python whole-file write is refused for every agent", all(pw), pw)

    # Nobody owns line 900, so nobody should be stopped from editing it.
    free = [("BLOCKED" not in run(a, f"sed -i '900a\\    x = 1' {PATH}")) for a in agents]
    check("an edit outside every claimed region is allowed", all(free), free)


# ===========================================================================
# Part B — behaviour that only exists once a team is larger than two
# ===========================================================================

print("\n=== C2 enforced, team size 4: multi-owner behaviour ===\n")
store, agents = make_team("enforced", 4)
for a in agents:
    run(a, "ssmp read")
for i, a in enumerate(agents):
    s, e = region(i)
    run(a, f"ssmp claim {PATH} {s}-{e}")

# An edit spanning two foreign regions at once.
out = run(agents[0], f"sed -i '205,355s/foo/bar/' {PATH}")
check("an edit straddling two foreign regions is refused",
      "BLOCKED" in out, out)
check("the refusal names at least one of the owners it would damage",
      ("agent2" in out or "agent3" in out), out)

# Release must free the releaser's region only.
out = run(agents[0], f"ssmp release {PATH}")
check("agent1 can release its own claim", "released your claim" in out, out)
check("exactly one claim is removed from the registry",
      sorted(c.owner for c in store.claims()) == ["agent2", "agent3", "agent4"],
      [c.render() for c in store.claims()])

s1, _ = region(0)
out = run(agents[2], f"sed -i '{s1 + 5}s/foo/bar/' {PATH}")
check("a third agent may now edit the freed region", "BLOCKED" not in out, out)

s2, _ = region(1)
out = run(agents[2], f"sed -i '{s2 + 5}s/foo/bar/' {PATH}")
check("that release did NOT free anyone else's region", "BLOCKED" in out, out)

out = run(agents[3], f"ssmp claim {PATH} {s1}-{s1 + 50}")
check("a fourth agent can claim the freed region", "is now yours" in out, out)

# An agent cannot release a region it does not own, whoever owns it.
out = run(agents[0], f"ssmp release {PATH}")
check("an agent cannot release a claim it does not hold",
      "nothing to release" in out, out)

# Decision Log and Contract Board with four distinct authors.
store, agents = make_team("enforced", 4)
for a in agents:
    run(a, "ssmp read")
for i, a in enumerate(agents):
    run(a, f'ssmp decide "agent{i + 1} decision"')
    run(a, f'ssmp promise "agent{i + 1} work" --ref symbol_{i + 1}')

m = store.metrics()
check("the Decision Log holds one entry per agent", m["decisions"] == 4, m["decisions"])
check("the Contract Board holds one promise per agent", m["contracts"] == 4, m["contracts"])

view = run(agents[0], "ssmp read")
check("every author appears in the rendered memory",
      all(f"agent{i + 1} decision" in view for i in range(4)), view)

out = run(agents[0], "ssmp status")
check("the State Tracker verifies all four promised artifacts",
      out.count("PRESENT") + out.count("ABSENT") == 4, out)

out = run(agents[0], 'ssmp promise "no artifact here"')
check("a promise with no artifact is still rejected at team size 4",
      "REJECTED" in out, out)


# ===========================================================================
# Part C — C1 and C0 must remain ungated at every team size
# ===========================================================================

print("\n=== C1 available and C0 off, team size 4 ===\n")

store, agents = make_team("available", 4)
for a in agents:
    run(a, "ssmp read")
for i, a in enumerate(agents):
    s, e = region(i)
    run(a, f"ssmp claim {PATH} {s}-{e}")

s2, _ = region(1)
c1_ok = [("BLOCKED" not in run(a, f"sed -i '{s2 + 5}s/foo/bar/' {PATH}")) for a in agents]
check("C1 never gates any agent, even into a claimed region", all(c1_ok), c1_ok)
check("C1 still serves the memory itself",
      "SHARED MEMORY" in run(agents[0], "ssmp read"))

store, agents = make_team("off", 4)
c0_ok = [("BLOCKED" not in run(a, f"cat > {PATH} <<'EOF'")) for a in agents]
check("C0 never gates any agent", all(c0_ok), c0_ok)
for a in agents:
    run(a, "ssmp read")
check("C0 does not intercept `ssmp`; it falls through to the container",
      all(any("ssmp read" in c for c in a.env.ran) for a in agents),
      [a.env.ran for a in agents])


# ===========================================================================
# Part D — findings, reported but not asserted
# ===========================================================================
#
# These are not failures. They are facts about the current implementation that
# change meaning once a team is larger than two, and that belong in the discussion
# as stated design decisions rather than being discovered later in the data.

print("\n=== Findings for discussion (not failures) ===\n")

S.reset_shared_store()
probe = S.get_shared_store(mode="enforced")
probe.render("agent1")
probe.add_claim("agent1", PATH, 100, 150)
release_text = probe.release_claim("agent1", PATH)
print("  1. Release wording is written for a two-agent team:")
print(f"     {release_text.strip()}")
print("     At team size 3 or 4 the word 'partner' is singular and inaccurate.")

S.reset_shared_store()
probe = S.get_shared_store(mode="enforced")
probe.render("agent1")
probe.add_claim("agent1", PATH, 100, 150)
probe.add_claim("agent1", PATH, 600, 650)
probe.add_claim("agent2", PATH, 200, 250)
probe.release_claim("agent1", PATH)
remaining = [c.render().strip() for c in probe.claims()]
print("\n  2. Release is recorded per (owner, path), not per range.")
print("     agent1 held 100-150 and 600-650; one release dropped both.")
print(f"     Remaining: {remaining}")

print("\n  3. A refusal names the first conflicting owner it finds, not all of them.")
print("     Adequate for enforcement; worth stating when reporting refusal text.")

candidates = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    for name in ("ssmp_c1.yaml", "ssmp_c2.yaml")
]
hits = []
for path in candidates:
    if not os.path.exists(path):
        continue
    for num, line in enumerate(open(path, encoding="utf-8"), 1):
        low = line.lower()
        if "partner" in low or "the other agent" in low:
            hits.append((os.path.basename(path), num, line.strip()))
print("\n  4. Agent-facing prompt wording that assumes exactly one partner:")
if hits:
    for name, num, line in hits:
        print(f"     {name}:{num}  {line}")
    print("     Every agent at team size 3 or 4 will read that it has one partner.")
    print("     This must be corrected before any run above team size 2.")
else:
    print("     none found, or the yaml files are not beside this script.")

print(f"\n{sum(results)}/{len(results)} checks passed\n")
sys.exit(0 if all(results) else 1)
