"""
SSMP — Structured Shared-Memory Protocol
=========================================

A shared, typed memory that two CooperBench agents consult while working on the
same repository, plus an enforcement gate that can make that consultation
mandatory rather than optional.

Thesis context
--------------
CooperBench (Khatua et al., 2026) established that two coding agents cooperating
on one repository succeed roughly 30% less often than a single agent, and that
adding a free-form chat channel does not close that gap. SSMP replaces free-form
chat with four typed memory components and tests whether *enforcing* their use
changes outcomes.

    Decision Log    design decisions          -> expectation failures
    File Registry   file/line ownership       -> work overlap
    Contract Board  promises + real artifact  -> commitment failures
    State Tracker   ground truth from disk    -> unverifiable claims

Experimental conditions
-----------------------
    off        C0   no memory. CooperBench baseline.
    available  C1   memory exists, agents may use it. No gate.
    enforced   C2   memory exists and the edit path is gated.

C1 vs C2 is the decisive comparison: it isolates *enforcement* from mere
*availability*. The only difference between them in this file is the value of
`SSMPStore.mode`.

Where this runs
---------------
Host-side, inside the CooperBench harness process, exactly like the existing
`send_message` interception. The agent believes it is running a shell command
called `ssmp`; that command never reaches the container. This matters because in
`coop` mode the agent containers cannot reach the Redis instance -- see
`adapter.py`, where `--add-host=host.docker.internal:host-gateway` is added only
for `team` mode. Servicing SSMP on the host sidesteps that entirely.

Storage is Redis when the messaging connector is present (both agent threads
share one host process and one Redis, namespaced per run), and an in-process
dictionary otherwise, so unit tests need no infrastructure.
"""

from __future__ import annotations

import json
import re
import shlex
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Callable

# --------------------------------------------------------------------------
# 1. Record types -- the four components
# --------------------------------------------------------------------------


@dataclass
class Decision:
    """Decision Log entry. Targets expectation failures (42% in CooperBench)."""

    author: str
    text: str
    ts: float = field(default_factory=time.time)

    def render(self) -> str:
        return f"  [{self.author}] {self.text}"


@dataclass
class Claim:
    """File Registry entry. Targets work overlap (33% in CooperBench)."""

    owner: str
    path: str
    start: int
    end: int
    ts: float = field(default_factory=time.time)

    def overlaps(self, other: "Claim") -> bool:
        if self.path != other.path:
            return False
        return not (self.end < other.start or other.end < self.start)

    def render(self) -> str:
        return f"  {self.path}:{self.start}-{self.end} owned by {self.owner}"


@dataclass
class Contract:
    """Contract Board entry. Targets commitment failures (32% in CooperBench).

    `artifact` is mandatory: a function name, test name, or symbol the partner
    can grep for. A promise carrying no checkable artifact is rejected at write
    time, which is the whole point of the component.
    """

    promiser: str
    text: str
    artifact: str
    ts: float = field(default_factory=time.time)

    def render(self) -> str:
        return f"  [{self.promiser}] {self.text}  <verify: {self.artifact}>"


# --------------------------------------------------------------------------
# 2. The store
# --------------------------------------------------------------------------


class SSMPStore:
    """Shared memory for one run, shared by both agent threads.

    Parameters
    ----------
    mode
        "off" (C0), "available" (C1) or "enforced" (C2).
    redis_client
        An open redis client, or None to use the in-process fallback.
    prefix
        Run-scoped key prefix, so concurrent runs never collide.
    """

    MODES = ("off", "available", "enforced")

    def __init__(self, mode: str = "off", redis_client: Any = None, prefix: str = "ssmp:") -> None:
        if mode not in self.MODES:
            raise ValueError(f"mode must be one of {self.MODES}, got {mode!r}")
        self.mode = mode
        self._redis = redis_client
        self._prefix = prefix
        self._local: dict[str, list[str]] = {}
        # Per-agent protocol bookkeeping. Drives both the gate and the
        # compliance metric reported in Chapter 4.
        self.consulted: set[str] = set()
        self.blocked: list[dict] = []
        self.calls: list[dict] = []

    # -- low level ---------------------------------------------------------

    def _push(self, kind: str, payload: dict) -> None:
        blob = json.dumps(payload)
        if self._redis is not None:
            self._redis.rpush(f"{self._prefix}{kind}", blob)
        else:
            self._local.setdefault(kind, []).append(blob)

    def _all(self, kind: str) -> list[dict]:
        if self._redis is not None:
            raw = self._redis.lrange(f"{self._prefix}{kind}", 0, -1)
        else:
            raw = self._local.get(kind, [])
        out = []
        for item in raw:
            if isinstance(item, bytes):
                item = item.decode("utf-8")
            out.append(json.loads(item))
        return out

    # -- typed accessors ---------------------------------------------------

    def decisions(self) -> list[Decision]:
        return [Decision(**d) for d in self._all("decisions")]

    def claims(self) -> list[Claim]:
        return [Claim(**c) for c in self._all("claims")]

    def contracts(self) -> list[Contract]:
        return [Contract(**c) for c in self._all("contracts")]

    # -- writes ------------------------------------------------------------

    def add_decision(self, author: str, text: str) -> str:
        self._push("decisions", asdict(Decision(author=author, text=text)))
        self.flush()
        return f"ssmp: decision recorded ({len(self.decisions())} total)."

    def add_claim(self, owner: str, path: str, start: int, end: int) -> str:
        new = Claim(owner=owner, path=path, start=start, end=end)
        conflicts = [c for c in self.claims() if c.owner != owner and c.overlaps(new)]
        if conflicts:
            other = conflicts[0]
            return (
                f"ssmp: REJECTED. {path}:{start}-{end} overlaps a region already "
                f"owned by {other.owner} ({other.path}:{other.start}-{other.end}).\n"
                f"Pick a non-overlapping range, or message {other.owner} to hand it over."
            )
        self._push("claims", asdict(new))
        self.flush()
        return f"ssmp: {path}:{start}-{end} is now yours."

    def add_contract(self, promiser: str, text: str, artifact: str) -> str:
        if not artifact.strip():
            return (
                "ssmp: REJECTED. A promise needs a checkable artifact.\n"
                "Use: ssmp promise \"<what you will do>\" --ref <function_or_test_name>"
            )
        self._push("contracts", asdict(Contract(promiser=promiser, text=text, artifact=artifact)))
        self.flush()
        return f"ssmp: promise recorded, verifiable via `{artifact}`."

    # -- reads -------------------------------------------------------------

    def render(self, agent_id: str) -> str:
        """The full memory as the agent sees it. Marks consultation."""
        self.consulted.add(agent_id)
        parts = ["=== SHARED MEMORY ==="]

        decisions = self.decisions()
        parts.append(f"\n-- Decision Log ({len(decisions)}) --")
        parts += [d.render() for d in decisions] or ["  (empty)"]

        claims = self.claims()
        parts.append(f"\n-- File Registry ({len(claims)}) --")
        parts += [c.render() for c in claims] or ["  (nothing claimed)"]

        contracts = self.contracts()
        parts.append(f"\n-- Contract Board ({len(contracts)}) --")
        parts += [c.render() for c in contracts] or ["  (no promises)"]

        return "\n".join(parts)

    # -- state tracker -----------------------------------------------------

    def state(self, agent_id: str, exec_fn: Callable[[str], str]) -> str:
        """State Tracker: ground truth read from the workspace, never from a claim.

        `exec_fn` runs a shell command in the agent's own container and returns
        its stdout. Every contract's artifact is grepped for. Agents can read
        this but cannot write it, which is what makes it trustworthy.
        """
        self.consulted.add(agent_id)
        contracts = self.contracts()
        if not contracts:
            return "=== STATE TRACKER ===\n  (no promises to verify yet)"

        lines = ["=== STATE TRACKER ===", "  (verified against the files on disk, not against claims)"]
        for c in contracts:
            try:
                hit = exec_fn(f"grep -rn -- {shlex.quote(c.artifact)} . 2>/dev/null | head -3")
            except Exception as exc:  # never let verification crash the run
                hit = ""
                lines.append(f"  ? {c.artifact}: could not verify ({exc.__class__.__name__})")
                continue
            mark = "PRESENT" if hit.strip() else "ABSENT "
            lines.append(f"  [{mark}] {c.artifact}   (promised by {c.promiser})")
        return "\n".join(lines)

    # -- compliance metrics ------------------------------------------------

    def metrics(self) -> dict:
        """Secondary outcome measures for Chapter 4."""
        return {
            "mode": self.mode,
            "decisions": len(self.decisions()),
            "claims": len(self.claims()),
            "contracts": len(self.contracts()),
            "ssmp_calls": len(self.calls),
            "agents_that_consulted": sorted(self.consulted),
            "blocked_edits": len(self.blocked),
            "blocked_detail": self.blocked,
            "call_log": self.calls,
        }

    def flush(self) -> None:
        """Write the metrics to disk.

        Called after every write and every block, so the protocol-compliance
        record survives a crash or a `LimitsExceeded` exit. Destination is
        `$SSMP_METRICS_DIR` (default `./ssmp_metrics`), one file per run.
        Failures here are swallowed: metrics must never take down a paid run.
        """
        import os

        try:
            d = os.environ.get("SSMP_METRICS_DIR", "ssmp_metrics")
            os.makedirs(d, exist_ok=True)
            name = os.environ.get("SSMP_RUN_TAG") or f"run_{os.getpid()}"
            with open(os.path.join(d, f"{name}.json"), "w") as fh:
                json.dump(self.metrics(), fh, indent=2)
        except Exception:
            pass


# --------------------------------------------------------------------------
# 2b. One shared store per run
# --------------------------------------------------------------------------

_SHARED: SSMPStore | None = None


def get_shared_store(mode: str = "off", redis_client: Any = None, prefix: str = "ssmp:") -> SSMPStore:
    """Return the single store for this `cooperbench run` process.

    Coop mode runs both agents as two threads inside one host process, so a
    module-level singleton is genuinely shared memory between them. Each pair is
    a separate process, so runs never contaminate each other.
    """
    global _SHARED
    if _SHARED is None:
        _SHARED = SSMPStore(mode=mode, redis_client=redis_client, prefix=prefix)
    return _SHARED


def reset_shared_store() -> None:
    """Test helper: drop the singleton."""
    global _SHARED
    _SHARED = None


# --------------------------------------------------------------------------
# 3. Command interface exposed to the agent
# --------------------------------------------------------------------------

# Matches an `ssmp ...` invocation at the start of a line in the agent's bash
# command. Deliberately line-anchored, mirroring how `send_message` is scraped,
# so that an `ssmp` mentioned inside a heredoc body is not misread as a call.
SSMP_CALL = re.compile(r"^[ \t]*ssmp[ \t]+(?P<rest>.+?)[ \t]*$", re.MULTILINE)

USAGE = """ssmp: unrecognised command. Available:
  ssmp read                                   show the shared memory
  ssmp status                                 verify promises against the real files
  ssmp decide "<decision and why>"            record a design decision
  ssmp claim <path> <start>-<end>             take ownership of a file region
  ssmp promise "<what>" --ref <symbol>        record a promise with a checkable artifact"""

_RANGE = re.compile(r"^(\d+)\s*-\s*(\d+)$")


def handle_ssmp(store: SSMPStore, agent_id: str, rest: str, exec_fn: Callable[[str], str]) -> str:
    """Service one `ssmp ...` call and return the text the agent will see."""
    store.calls.append({"agent": agent_id, "cmd": rest, "ts": time.time()})
    try:
        argv = shlex.split(rest)
    except ValueError:
        return "ssmp: could not parse that command (unbalanced quotes?).\n" + USAGE
    if not argv:
        return USAGE

    verb, args = argv[0], argv[1:]

    if verb == "read":
        return store.render(agent_id)

    if verb == "status":
        return store.state(agent_id, exec_fn)

    if verb == "decide":
        if not args:
            return 'ssmp: decide needs text. Example: ssmp decide "groupby stays case-insensitive by default"'
        return store.add_decision(agent_id, " ".join(args))

    if verb == "claim":
        if len(args) < 2:
            return "ssmp: claim needs a path and a line range. Example: ssmp claim src/jinja2/filters.py 300-360"
        m = _RANGE.match(args[1])
        if not m:
            return f"ssmp: {args[1]!r} is not a line range. Use <start>-<end>, e.g. 300-360."
        return store.add_claim(agent_id, args[0], int(m.group(1)), int(m.group(2)))

    if verb == "promise":
        if "--ref" not in args:
            return (
                "ssmp: REJECTED. Every promise must carry a checkable artifact.\n"
                'Use: ssmp promise "<what you will do>" --ref <function_or_test_name>'
            )
        i = args.index("--ref")
        text = " ".join(args[:i])
        artifact = " ".join(args[i + 1 :])
        return store.add_contract(agent_id, text, artifact)

    return USAGE


def strip_ssmp(cmd: str) -> str:
    """Remove serviced `ssmp` lines, leaving whatever else the agent asked to run."""
    return SSMP_CALL.sub("", cmd)


# --------------------------------------------------------------------------
# 4. The enforcement gate -- the actual research contribution
# --------------------------------------------------------------------------

# Shell constructs that modify a file. The agent has only a `bash` tool -- there
# is no structured edit action to intercept -- so a write must be recognised
# from the command string. This is approximate by construction, and the
# limitation is stated in the write-up rather than hidden.
WRITE_PATTERNS = [
    re.compile(r"\bsed\b[^|;]*-i"),          # sed -i
    re.compile(r"\btee\b"),                   # tee file
    re.compile(r">>?\s*[^\s|&;<>]+"),         # > file, >> file, incl. heredoc targets
    re.compile(r"\bpatch\b"),                 # patch -p1
    re.compile(r"\bgit\s+apply\b"),
    re.compile(r"\b(mv|cp)\b"),
]

# Paths that are workspace scaffolding, not the code under evaluation.
_IGNORE_PATH = re.compile(r"^/(dev|tmp|proc)/|^/dev/null$")


def looks_like_write(cmd: str) -> bool:
    return any(p.search(cmd) for p in WRITE_PATTERNS)


def is_whole_file_write(cmd: str, path: str) -> bool:
    """True when the command replaces the file's entire contents.

    A truncating redirect (`> path`, including the `cat <<'EOF' > path` form the
    CooperBench prompt teaches) or a non-appending `tee path` destroys every
    line in the file. An appending redirect (`>>`) or `tee -a` does not.
    """
    quoted = re.escape(path)
    if re.search(rf"(?<!>)>\s*{quoted}(\s|$)", cmd):
        return True
    if re.search(rf"\btee\s+{quoted}(\s|$)", cmd):
        return True
    return False


def target_paths(cmd: str) -> list[str]:
    """Best-effort extraction of the files a command writes to."""
    out: list[str] = []
    for m in re.finditer(r">>?\s*([^\s|&;<>]+)", cmd):
        out.append(m.group(1))
    for m in re.finditer(r"\bsed\b[^|;]*-i[^|;]*?\s([^\s|&;<>]+)\s*$", cmd, re.MULTILINE):
        out.append(m.group(1))
    for m in re.finditer(r"\btee\s+(?:-a\s+)?([^\s|&;<>]+)", cmd):
        out.append(m.group(1))
    return [p for p in out if not _IGNORE_PATH.match(p)]


class SSMPGate:
    """Blocks a file-modifying command whose memory precondition is unmet.

    Two rules are enforced, chosen because each maps onto a measured CooperBench
    failure class and each is checkable from the command string alone:

      R1  An agent may not modify any file until it has run `ssmp read` at
          least once. Targets expectation failure: acting without having
          integrated the partner's stated plans.

      R3  An agent may not modify a file region owned by the other agent in the
          File Registry. Targets work overlap.

    A blocked command returns a refusal as its observation, in the same shape as
    a failed shell command, and is recorded for the protocol-compliance metric.
    """

    def __init__(self, store: SSMPStore, agent_id: str) -> None:
        self.store = store
        self.agent_id = agent_id

    def check(self, cmd: str) -> str | None:
        """Return refusal text to block the command, or None to allow it."""
        if self.store.mode != "enforced":
            return None
        if not looks_like_write(cmd):
            return None

        # R1 -- consult before acting.
        if self.agent_id not in self.store.consulted:
            return self._block(
                cmd,
                "R1",
                "BLOCKED by the shared-memory protocol.\n"
                "You have not consulted the shared memory yet, so you cannot modify files.\n"
                "Run `ssmp read` first, then retry this command.",
            )

        # R3 -- do not write into a region owned by the other agent.
        claims = self.store.claims()
        for path in target_paths(cmd):
            related = [c for c in claims if c.path.endswith(path) or path.endswith(c.path)]
            foreign = [c for c in related if c.owner != self.agent_id]
            if not foreign:
                continue
            owner = foreign[0]

            # A truncating write replaces the entire file, so it destroys every
            # region in it regardless of who owns what. This is the "divergent
            # architecture" symptom (29.7% in CooperBench Table 1): a whole-file
            # rewrite silently drops the partner's additions and still merges
            # cleanly. Blocked whenever the partner owns any part of the file.
            if is_whole_file_write(cmd, path):
                return self._block(
                    cmd,
                    "R3-overwrite",
                    f"BLOCKED by the shared-memory protocol.\n"
                    f"That command rewrites all of {path}, but {owner.owner} owns "
                    f"{owner.path}:{owner.start}-{owner.end} in it.\n"
                    f"A whole-file rewrite would silently discard their work and still merge cleanly.\n"
                    f"Edit only your own region instead (for example with `sed -i` on specific lines).",
                )

            # Targeted write: allowed only if this agent owns a region of the file.
            if not any(c.owner == self.agent_id for c in related):
                return self._block(
                    cmd,
                    "R3",
                    f"BLOCKED by the shared-memory protocol.\n"
                    f"{path} is registered to {owner.owner}, not to you.\n"
                    f"Claim a non-overlapping region with `ssmp claim {path} <start>-<end>`, "
                    f"or ask {owner.owner} to release it.",
                )

        return None

    def _block(self, cmd: str, rule: str, message: str) -> str:
        self.store.blocked.append(
            {"agent": self.agent_id, "rule": rule, "cmd": cmd[:400], "ts": time.time()}
        )
        self.store.flush()
        return message


# ===== SSMP v2 fixes =====
# Python runs a module top to bottom, so definitions here replace the ones
# above. Appending avoids having to match any existing text exactly.
#
# Two defects found in the first live run (c2_probe, 1 September 2026):
#   1. R3 compared ownership at FILE level, so once one agent claimed any line
#      of a file the other could not write anywhere in it. On task 1465 both
#      agents must extend the same function, so the second had no legal move.
#   2. The refusal told the agent to "ask agent2 to release it", but no release
#      verb existed. It named an action that could not be taken.

import re as _re
import time as _time

_SED_ADDR = _re.compile(r"^\s*(\d+)\s*(?:,\s*(\d+))?")


def _sed_range(script):
    """Read the line address off the front of a sed script, if it has one."""
    m = _SED_ADDR.match(script)
    if not m:
        return (None, None)
    a = int(m.group(1))
    return (a, int(m.group(2)) if m.group(2) else a)


def target_edits(cmd):
    """(path, first_line, last_line) for each file a command writes."""
    out = []
    for m in _re.finditer(r">>?\s*([^\s|&;<>]+)", cmd):
        out.append((m.group(1), None, None))
    for m in _re.finditer(r"\btee\s+(?:-a\s+)?([^\s|&;<>]+)", cmd):
        out.append((m.group(1), None, None))
    for m in _re.finditer(r"\bsed\b((?:\s+-[^\s]+)*)\s+([\'\"])(.*?)\2\s+([^\s|&;<>]+)", cmd, _re.S):
        if "-i" not in m.group(1):
            continue
        out.append((m.group(4), *_sed_range(m.group(3))))
    return [(p, a, b) for (p, a, b) in out if not _IGNORE_PATH.match(p)]


def ranges_overlap(a1, a2, b1, b2):
    """True when an edit spanning a1..a2 touches a claim spanning b1..b2."""
    if a1 is None or a2 is None:
        return True
    return not (a2 < b1 or b2 < a1)


def _release_claim(self, owner, path):
    """Give up your own claim so another agent can take the region."""
    mine = [c for c in self.claims()
            if c.owner == owner and (c.path.endswith(path) or path.endswith(c.path))]
    if not mine:
        return f"ssmp: you have no claim on {path}, so there is nothing to release."
    self._push("released", {"owner": owner, "path": path, "ts": _time.time()})
    self.flush()
    return f"ssmp: released your claim on {path}. Another agent can now claim it."


def _live_claims(self):
    """Everything registered, minus anything since released."""
    released = {(r["owner"], r["path"]) for r in self._all("released")}
    out = []
    for c in self._all("claims"):
        claim = Claim(**c)
        if any(o == claim.owner and (claim.path.endswith(p) or p.endswith(claim.path))
               for o, p in released):
            continue
        out.append(claim)
    return out


SSMPStore.release_claim = _release_claim
SSMPStore.claims = _live_claims


def _gate_check(self, cmd):
    """Refusal text to block the command, or None to allow it."""
    if self.store.mode != "enforced":
        return None
    if not looks_like_write(cmd):
        return None

    if self.agent_id not in self.store.consulted:
        return self._block(
            cmd, "R1",
            "BLOCKED by the shared-memory protocol.\n"
            "You have not consulted the shared memory yet, so you cannot modify files.\n"
            "Run `ssmp read` first, then retry this command.",
        )

    claims = self.store.claims()
    for path, a1, a2 in target_edits(cmd):
        related = [c for c in claims if c.path.endswith(path) or path.endswith(c.path)]
        foreign = [c for c in related if c.owner != self.agent_id]
        if not foreign:
            continue

        if is_whole_file_write(cmd, path):
            o = foreign[0]
            return self._block(
                cmd, "R3-overwrite",
                f"BLOCKED by the shared-memory protocol.\n"
                f"That command rewrites all of {path}, but {o.owner} owns lines "
                f"{o.start}-{o.end} of it.\n"
                f"A whole-file rewrite would silently discard their work and still merge cleanly.\n"
                f"Edit only the lines you need.",
            )

        hit = [c for c in foreign if ranges_overlap(a1, a2, c.start, c.end)]
        if hit:
            o = hit[0]
            where = f"lines {a1}-{a2}" if a1 is not None else "an unknown range"
            return self._block(
                cmd, "R3",
                f"BLOCKED by the shared-memory protocol.\n"
                f"You are editing {where} of {path}, which overlaps lines "
                f"{o.start}-{o.end} owned by {o.owner}.\n"
                f"You have three options:\n"
                f"  1. Edit a different part of the file and claim it first:\n"
                f"     ssmp claim {path} <start>-<end>\n"
                f"  2. Ask {o.owner} to run `ssmp release {path}` and say why.\n"
                f"  3. Ask {o.owner} to make the change on their side instead.",
            )

    return None


SSMPGate.check = _gate_check

USAGE = """ssmp: unrecognised command. Available:
  ssmp read                                   show the shared memory
  ssmp status                                 verify promises against the real files
  ssmp decide "<decision and why>"            record a design decision
  ssmp claim <path> <start>-<end>             take ownership of a file region
  ssmp release <path>                         give up your claim on a file
  ssmp promise "<what>" --ref <symbol>        record a promise with a checkable artifact"""

_handle_v1 = handle_ssmp


def handle_ssmp(store, agent_id, rest, exec_fn):
    """Service one `ssmp ...` call, with `release` added to the v1 verbs."""
    try:
        argv = shlex.split(rest)
    except ValueError:
        argv = []
    if argv and argv[0] == "release":
        store.calls.append({"agent": agent_id, "cmd": rest, "ts": _time.time()})
        if len(argv) < 2:
            return "ssmp: release needs a path. Example: ssmp release src/jinja2/filters.py"
        return store.release_claim(agent_id, argv[1])
    out = _handle_v1(store, agent_id, rest, exec_fn)
    return USAGE if out.startswith("ssmp: unrecognised command") else out


# ===== SSMP v3 fixes =====
# Appended by patch_v3.py. These definitions replace the ones above.
#
# Defect found on the first live C2 pair (task 1465, features 1+5):
# the gate reported zero blocked edits while both agents were in fact editing
# the same claimed region. Cause: both agents modified files from inside an
# inline Python program (`python << 'PYSCRIPT' ... open(path, 'w') ...`) rather
# than with a shell redirect or `sed -i`. Every write pattern the gate knew was
# a *shell* construct, so `looks_like_write` returned False and no rule ran.
#
# v3 adds recognition of writes performed by a Python program whose source text
# is present in the command string. The line range of such a write cannot be
# recovered, so it is reported as (None, None), which the existing R3 logic
# already treats conservatively as touching the whole file.
#
# Stated limitation: detection is textual. A script written to
# disk in one command and executed in a later one is caught at the moment it is
# written (its source text is in that command), but not at the moment it runs.
# A script fetched or generated at run time would not be caught at all.

import re as _re3

# open(path, mode) where mode implies writing.
_PY_OPEN_ANY = _re3.compile(
    r"open\s*\(\s*(['\"])(?P<path>[^'\"]+)\1\s*,\s*(['\"])(?P<mode>[^'\"]*)\3"
)
_PY_OPEN_W = _re3.compile(
    r"open\s*\(\s*['\"][^'\"]+['\"]\s*,\s*['\"][^'\"]*[wax+][^'\"]*['\"]"
)
# pathlib: Path('x').write_text(...) / .write_bytes(...)
_PY_PATHWRITE = _re3.compile(
    r"Path\s*\(\s*(['\"])([^'\"]+)\1\s*\)\s*\.\s*write_(?:text|bytes)\s*\("
)
# shutil.copy/copy2/copyfile/move into a destination path.
_PY_SHUTIL = _re3.compile(
    r"shutil\.(?:copy2?|copyfile|move)\s*\(\s*[^,]+,\s*(['\"])([^'\"]+)\1"
)

WRITE_PATTERNS = list(WRITE_PATTERNS) + [_PY_OPEN_W, _PY_PATHWRITE, _PY_SHUTIL]

_target_edits_prev = target_edits


def target_edits(cmd):
    """Paths a command writes, now including writes made from Python source.

    Shell-level detection is delegated to the previous implementation; the
    Python-level paths are appended. Ranges are (None, None) because the line
    numbers a Python read-modify-write touches are not recoverable from the
    command text.
    """
    out = list(_target_edits_prev(cmd))

    for m in _PY_OPEN_ANY.finditer(cmd):
        if any(ch in m.group("mode") for ch in "wax+"):
            out.append((m.group("path"), None, None))
    for m in _PY_PATHWRITE.finditer(cmd):
        out.append((m.group(2), None, None))
    for m in _PY_SHUTIL.finditer(cmd):
        out.append((m.group(2), None, None))

    seen = set()
    keep = []
    for path, a, b in out:
        if _IGNORE_PATH.match(path):
            continue
        if (path, a, b) in seen:
            continue
        seen.add((path, a, b))
        keep.append((path, a, b))
    return keep


# --- refusal text -----------------------------------------------------------
# The first C1 pair ended with agent1 submitting an empty patch. A refusal that
# does not name a mechanically passable alternative leaves an agent with no move
# it can reason its way to, and the run degenerates. Since a Python whole-file
# rewrite can never be range-checked, the only route through the gate is a
# line-addressed edit inside a region the agent has claimed. The refusal now
# says so explicitly, and shows the exact form.

def _gate_check_v3(self, cmd):
    """Return refusal text to block the command, or None to allow it.

    Same rules as v2. Only the wording of the R3 refusal changes, and the
    unknown-range case is separated from the known-overlap case so each can
    state the specific remedy that applies to it.
    """
    if self.store.mode != "enforced":
        return None
    if not looks_like_write(cmd):
        return None

    if self.agent_id not in self.store.consulted:
        return self._block(
            cmd, "R1",
            "BLOCKED by the shared-memory protocol.\n"
            "You have not consulted the shared memory yet, so you cannot modify files.\n"
            "Run `ssmp read` first, then retry this command.",
        )

    claims = self.store.claims()
    for path, a1, a2 in target_edits(cmd):
        related = [c for c in claims if c.path.endswith(path) or path.endswith(c.path)]
        foreign = [c for c in related if c.owner != self.agent_id]
        if not foreign:
            continue

        if a1 is None or is_whole_file_write(cmd, path):
            o = foreign[0]
            return self._block(
                cmd, "R3-overwrite",
                f"BLOCKED by the shared-memory protocol.\n"
                f"This command replaces {path} as a whole, and {o.owner} owns lines "
                f"{o.start}-{o.end} of it.\n"
                f"A whole-file write cannot be checked against the File Registry, so it is refused.\n"
                f"Do one of these:\n"
                f"  1. Make a line-addressed edit instead, after claiming your own region:\n"
                f"       ssmp claim {path} <start>-<end>\n"
                f"       sed -i '<line>a\\<text to insert>' {path}\n"
                f"     A `sed -i` edit carrying a line number is checked against the registry\n"
                f"     and is allowed anywhere outside lines {o.start}-{o.end}.\n"
                f"  2. Ask {o.owner} to run `ssmp release {path}` and say why you need it.\n"
                f"  3. Ask {o.owner} to make the change on their side instead.",
            )

        hit = [c for c in foreign if ranges_overlap(a1, a2, c.start, c.end)]
        if hit:
            o = hit[0]
            return self._block(
                cmd, "R3",
                f"BLOCKED by the shared-memory protocol.\n"
                f"You are editing lines {a1}-{a2} of {path}, which overlaps lines "
                f"{o.start}-{o.end} owned by {o.owner}.\n"
                f"Do one of these:\n"
                f"  1. Edit a part of the file outside lines {o.start}-{o.end}, and claim it first:\n"
                f"       ssmp claim {path} <start>-<end>\n"
                f"  2. Ask {o.owner} to run `ssmp release {path}` and say why you need it.\n"
                f"  3. Ask {o.owner} to make the change on their side instead.",
            )

    return None


SSMPGate.check = _gate_check_v3


# ===== SSMP v4: provider role compatibility =====
# Appended by patch_v4_vertex_compat.py.
#
# CooperBench emits messages with `role: "exit"`. Anthropic's LiteLLM path
# accepted them; Gemini's rejects the whole request. models/litellm_model.py
# does `import litellm` and calls `litellm.completion(...)` as a module
# attribute, so replacing that attribute covers both of its call sites.
#
# Only the copy sent to the provider is filtered. `self.messages` inside the
# agent is untouched, so default.py:204 still sees the exit message.

import litellm as _litellm_compat

_PROVIDER_ROLES = {
    "system", "developer", "user", "assistant", "model", "tool", "function",
}


def _strip_internal_roles(messages):
    """Drop harness-only messages that no provider understands."""
    if not isinstance(messages, list):
        return messages
    out = []
    for m in messages:
        if isinstance(m, dict) and m.get("role") not in _PROVIDER_ROLES:
            continue
        out.append(m)
    return out


def _wrap_completion(fn):
    def _wrapped(*args, **kwargs):
        if "messages" in kwargs:
            kwargs["messages"] = _strip_internal_roles(kwargs["messages"])
        elif len(args) >= 2 and isinstance(args[1], list):
            args = (args[0], _strip_internal_roles(args[1])) + args[2:]
        return fn(*args, **kwargs)

    _wrapped.__name__ = "_ssmp_role_filtered"
    _wrapped.__wrapped__ = fn
    return _wrapped


for _name in ("completion", "acompletion"):
    _fn = getattr(_litellm_compat, _name, None)
    if _fn is not None and getattr(_fn, "__name__", "") != "_ssmp_role_filtered":
        setattr(_litellm_compat, _name, _wrap_completion(_fn))


# ===== SSMP v6: measurement fixes =====
# Two defects found in live Gemini runs on task 1559. Both corrupt measurement
# rather than behaviour, and both are corrected here.
#
# Defect A -- the compliance metric under-reports consultation.
# flush() writes the metrics file, and was called only after a store WRITE
# (decision, claim, release, contract) or a BLOCK. `ssmp read` and `ssmp status`
# do neither, so a consultation not followed by a later write or block never
# reached disk. Run gem_c2_b recorded agents_that_consulted: ["agent1"] while
# the trajectories show BOTH agents ran `ssmp read`. agents_that_consulted and
# ssmp_calls are reported secondary outcomes, so this is a measurement error.
# Fix: flush after every serviced `ssmp` call.
#
# Defect B -- a release permanently erased the owner's later claims on that file.
# A release was recorded as the pair (owner, path), and claims() dropped every
# claim matching that pair regardless of when it was made. Observed in gem_c2_b:
#
#     agent1  claim src/jinja2/ext.py 1-30000
#     agent2  claim src/jinja2/ext.py 70-320     -> rejected, overlap
#     agent1  release src/jinja2/ext.py          -> yields, as intended
#     agent1  claim src/jinja2/ext.py 200-400    -> accepted, then vanished
#     agent2  claim src/jinja2/ext.py 70-199     -> accepted
#
# The registry ended the run reporting one live claim where there were two, and
# agent1's region was left unprotected for the remainder of the run.
# Fix: a release suppresses only claims registered BEFORE it. The store stays
# append-only and the negotiation history remains fully recoverable.


def _live_claims_v6(self):
    """Live claims: a release cancels only the claims that preceded it."""
    releases = self._all("released")
    out = []
    for raw in self._all("claims"):
        claim = Claim(**raw)
        cancelled = False
        for r in releases:
            if r.get("owner") != claim.owner:
                continue
            p = r.get("path", "")
            if not (claim.path.endswith(p) or p.endswith(claim.path)):
                continue
            if float(r.get("ts", 0.0)) >= float(claim.ts):
                cancelled = True
                break
        if not cancelled:
            out.append(claim)
    return out


SSMPStore.claims = _live_claims_v6

_handle_ssmp_pre_v6 = handle_ssmp


def handle_ssmp(store, agent_id, rest, exec_fn):
    """Service one `ssmp` call, then persist the compliance record."""
    out = _handle_ssmp_pre_v6(store, agent_id, rest, exec_fn)
    try:
        store.flush()
    except Exception:
        pass
    return out


# ===== SSMP v7: chained `ssmp` commands on one line =====
# Defect observed live in run gem4_c2_a (team size 4, C2). agent3 issued, on a
# single line:
#
#     ssmp read; ssmp claim src/jinja2/ext.py 1-100; ls -la; send_message ...
#
# SSMP_CALL was line-anchored and captured everything after the first `ssmp `
# to the end of the line, so handle_ssmp received "read; ssmp claim ...".
# shlex.split makes the first token "read;", which matches no verb, so the call
# fell through to the usage message and the consultation was never recorded.
# agent3 was then held under R1 for the whole run: 14 refusals, more than half
# of that run's blocked edits. It wrote nothing and does not appear in
# agents_that_consulted.
#
# Consultation is the central measured behaviour of this study. An agent that
# runs `ssmp read` must be recorded as having consulted, whatever separator it
# put after the command. This is a measurement defect of the same class as the
# v3 write-detection defect and the v6 flush defect.
#
# v7 changes three things and no rule:
#   1. A call is recognised at the start of a line OR immediately after a
#      semicolon, and ends at the next unquoted semicolon rather than at the end
#      of the line. Semicolons inside quotes are preserved.
#   2. strip_ssmp removes only the serviced segments and tidies the separators
#      they leave behind, so non-SSMP commands chained on the same line reach
#      the container and are gate-checked as usual. A line containing no call is
#      returned byte-for-byte unchanged, which matters for heredoc bodies.
#   3. handle_ssmp tolerates a verb carrying a trailing semicolon.
#
# Stated limitation: recognition remains textual and line-oriented. A heredoc
# body line beginning with `ssmp ` is still read as a call, and only `;` is
# treated as a separator, not `&&` or `||`.

import re as _re7

SSMP_CALL_V7 = _re7.compile(
    r"(?:^|(?<=;))[ \t]*ssmp[ \t]+((?:'[^']*'|\"[^\"]*\"|[^;\n])+)",
    _re7.MULTILINE,
)

SSMP_CALL = SSMP_CALL_V7


def strip_ssmp(cmd):
    """Remove serviced `ssmp` segments, leaving everything else runnable."""
    out = []
    for line in cmd.split("\n"):
        if not SSMP_CALL_V7.search(line):
            out.append(line)
            continue
        cleaned = SSMP_CALL_V7.sub("", line)
        cleaned = _re7.sub(r"[ \t]*;[ \t]*", ";", cleaned)
        cleaned = cleaned.strip().strip(";").strip()
        out.append(cleaned)
    return "\n".join(out)


_handle_ssmp_pre_v7 = handle_ssmp


def handle_ssmp(store, agent_id, rest, exec_fn):
    """Service one `ssmp` call, tolerating a verb that carries a trailing `;`."""
    rest = (rest or "").strip()
    if rest.endswith(";"):
        rest = rest.rstrip(";").strip()
    head = rest.split(None, 1)
    if head and head[0].endswith(";"):
        verb = head[0].rstrip(";")
        rest = verb if len(head) == 1 else verb + " " + head[1]
    return _handle_ssmp_pre_v7(store, agent_id, rest, exec_fn)


# ===== SSMP v8: `&&` and `||` chaining =====
# v7 taught the parser about `;`. Run gem4_c2_b then showed agents using `&&`
# instead, and every one of agent4's real edits was silently discarded:
#
#     ssmp claim src/jinja2/ext.py 1-10 && sed -i '1i\ ...
#     ssmp status && git add src/jinja2/ext.py && git commit -m "feat(i18n): ...
#
# The `ssmp` call was serviced, but the whole remainder of the line was removed
# with it, so the `sed` never ran and the `git commit` never happened. agent4
# registered claims, consulted the State Tracker, and submitted zero lines in
# both team-size-4 C2 runs. Its work never reached the container.
#
# v8 adds `&&` and `||` to the separators recognised by v7, so a call ends at
# the next unquoted `;`, `&&` or `||`, and the remainder is preserved and run.
#
# Conditional semantics are NOT honoured, and this is deliberate.
# `ssmp claim X && sed ...` means "run sed only if the claim succeeded". v8 runs
# the remainder regardless. This is safe with respect to the protocol, because
# it is the GATE, not the claim, that decides whether a write is allowed: a
# rejected claim confers no ownership, so a following write into a region owned
# by another agent is still refused by R3. Honouring the conditional would mean
# threading each call's success back into command assembly, which is more
# machinery than the correction warrants. It is stated as a limitation instead.
#
# Unchanged: every rule, the gate, the metrics, and the treatment of quoted
# separators. A line containing no call is returned byte-for-byte, so heredoc
# bodies keep their indentation.

import re as _re8

SSMP_CALL_V8 = _re8.compile(
    r"(?:^|(?<=;)|(?<=&&)|(?<=\|\|))[ \t]*ssmp[ \t]+"
    r"((?:'[^']*'|\"[^\"]*\"|&(?!&)|\|(?!\|)|[^;&|\n])+)",
    _re8.MULTILINE,
)

SSMP_CALL = SSMP_CALL_V8

_SEP_DUP_V8 = _re8.compile(r"(?:;|&&|\|\|)\s*(?=(?:;|&&|\|\|))")
_SEP_LEAD_V8 = _re8.compile(r"^\s*(?:;|&&|\|\|)\s*")
_SEP_TRAIL_V8 = _re8.compile(r"\s*(?:;|&&|\|\|)\s*$")


def strip_ssmp(cmd):
    """Remove serviced `ssmp` segments, leaving the rest of the line runnable."""
    out = []
    for line in cmd.split("\n"):
        if not SSMP_CALL_V8.search(line):
            out.append(line)
            continue
        cleaned = SSMP_CALL_V8.sub("", line)
        prev = None
        while prev != cleaned:
            prev = cleaned
            cleaned = _SEP_DUP_V8.sub("", cleaned)
            cleaned = _SEP_LEAD_V8.sub("", cleaned)
            cleaned = _SEP_TRAIL_V8.sub("", cleaned)
        out.append(cleaned.strip())
    return "\n".join(out)


_handle_ssmp_pre_v8 = handle_ssmp


def handle_ssmp(store, agent_id, rest, exec_fn):
    """Service one `ssmp` call, tolerating a trailing separator of any kind."""
    rest = _SEP_TRAIL_V8.sub("", (rest or "").strip()).strip()
    return _handle_ssmp_pre_v8(store, agent_id, rest, exec_fn)


# ===== SSMP v9: condition C3, SSMP_MODE=full =====
# Added 2026-10-02 for the C3 arm.
#
# `full` is `enforced` plus three one-time unlock rules that gate the three
# components C2 left ungated, and a loop guard that changes refusal WORDING only.
#
#   R2  no file modification until the Decision Log holds an entry by this agent.
#   R4  no write to a file this agent has claimed until it has posted a promise
#       carrying --ref (an empty artifact is rejected at write time, so any
#       stored contract has one).
#   R5  no submission (`echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`) until this
#       agent has run `ssmp status` at least once.
#
# C2 is untouched. Every mode other than `full` is delegated to the v3 check
# unchanged. Under `full` the v3 check itself, not a copy, is run first against a
# read-only view of the store that reports mode `enforced`. Any command C2 would
# refuse is therefore refused by the same rule with the same text, and R2/R4/R5
# are evaluated only on commands C2 allows.
#
# "Modify a file" for R2 uses the same predicate as R1 (`looks_like_write`), so
# its known over-inclusion (e.g. `2>/dev/null`) applies to R2 exactly as to R1.
#
# Loop guard: a counter per (agent, rule). A refusal by rule r increments
# (agent, r) and zeroes the agent's other counters. A gated command that is
# allowed (a write or a submission) zeroes all of the agent's counters. Commands
# that are neither do not touch them. From the 5th consecutive refusal onward
# the refusal carries a copy-ready command with the refused file's path filled in.
# The command is still refused: the guard never allows anything.

LOOP_GUARD_THRESHOLD = 5
SUBMIT_MARKER = "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
_SUBMIT_RE = _re8.compile(r"\becho\s+['\"]?" + SUBMIT_MARKER + r"\b")

SSMPStore.MODES = ("off", "available", "enforced", "full")

_gate_check_pre_v9 = SSMPGate.check
_metrics_pre_v9 = SSMPStore.metrics


def is_submit(cmd):
    return bool(_SUBMIT_RE.search(cmd or ""))


def _verb_of(call_cmd):
    parts = (call_cmd or "").strip().split(None, 1)
    return parts[0].lower() if parts else ""


def has_decided(store, agent):
    return any(d.author == agent for d in store.decisions())


def has_promised(store, agent):
    return any(c.promiser == agent and c.artifact.strip() for c in store.contracts())


def has_checked_status(store, agent):
    return any(c.get("agent") == agent and _verb_of(c.get("cmd")) == "status" for c in store.calls)


class _EnforcedView:
    """Read-only view of a store that reports mode `enforced`."""

    def __init__(self, store):
        object.__setattr__(self, "_s", store)

    mode = "enforced"

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_s"), name)


class _C2Probe:
    """Stands in for an SSMPGate so the v3 check runs unmodified, recording nothing."""

    def __init__(self, gate):
        self.store = _EnforcedView(gate.store)
        self.agent_id = gate.agent_id
        self.hit = None

    def _block(self, cmd, rule, message):
        self.hit = (rule, message)
        return message


def _first_path(cmd):
    for path, _a, _b in target_edits(cmd):
        return path
    return "<file>"


def _escalation_command(rule, cmd):
    path = _first_path(cmd)
    if rule == "R1":
        return "ssmp read"
    if rule == "R2":
        return f'ssmp decide "{path}: <your design decision for this file>"'
    if rule == "R4":
        return f'ssmp promise "<what you will add to {path}>" --ref <symbol you will create>'
    if rule == "R5":
        return "ssmp status"
    if rule == "R3":
        return f"ssmp claim {path} <start>-<end>"
    if rule == "R3-overwrite":
        return f"ssmp claim {path} <start>-<end>   and then   sed -i '<line>a\\<text to insert>' {path}"
    return "ssmp read"


def _guard_state(store):
    st = store.__dict__.get("_loop_guard")
    if st is None:
        st = {"streak": {}, "escalations": []}
        store.__dict__["_loop_guard"] = st
    return st


def _full_block(self, cmd, rule, message):
    st = _guard_state(self.store)
    streak = st["streak"]
    for key in [k for k in streak if k[0] == self.agent_id and k[1] != rule]:
        streak[key] = 0
    n = streak.get((self.agent_id, rule), 0) + 1
    streak[(self.agent_id, rule)] = n
    escalated = n >= LOOP_GUARD_THRESHOLD
    if escalated:
        exact = _escalation_command(rule, cmd)
        message = (
            f"BLOCKED by the shared-memory protocol (rule {rule}). This is refusal {n} in a row "
            f"for the same reason, and retrying will not change the result.\n"
            f"Run this, as its own command, and then retry:\n\n"
            f"    {exact}\n\n" + message
        )
        st["escalations"].append(
            {"agent": self.agent_id, "rule": rule, "streak": n, "cmd": cmd[:400], "ts": _time.time()}
        )
    self.store.blocked.append(
        {"agent": self.agent_id, "rule": rule, "cmd": cmd[:400], "ts": _time.time(),
         "escalated": escalated, "streak": n}
    )
    self.store.flush()
    return message


def _full_allow(self):
    streak = _guard_state(self.store)["streak"]
    for key in [k for k in streak if k[0] == self.agent_id]:
        streak[key] = 0


def _gate_check_v9(self, cmd):
    """Refusal text to block the command, or None to allow it."""
    if self.store.mode != "full":
        return _gate_check_pre_v9(self, cmd)

    probe = _C2Probe(self)
    _gate_check_pre_v9(probe, cmd)
    if probe.hit:
        return _full_block(self, cmd, *probe.hit)

    write = looks_like_write(cmd)
    submit = is_submit(cmd)
    if not write and not submit:
        return None
    agent = self.agent_id

    if write:
        if not has_decided(self.store, agent):
            path = _first_path(cmd)
            return _full_block(
                self, cmd, "R2",
                "BLOCKED by the shared-memory protocol.\n"
                "You have not recorded a design decision in the Decision Log yet, so you cannot modify files.\n"
                "Record one first, then retry this command:\n"
                f'  ssmp decide "<your design decision for {path}>"',
            )
        if not has_promised(self.store, agent):
            mine = [c for c in self.store.claims() if c.owner == agent]
            for path, _a, _b in target_edits(cmd):
                if any(c.path.endswith(path) or path.endswith(c.path) for c in mine):
                    return _full_block(
                        self, cmd, "R4",
                        "BLOCKED by the shared-memory protocol.\n"
                        f"You have claimed {path}, but you have not posted a promise on the Contract Board yet.\n"
                        "Before your first edit of a claimed file, post one, then retry this command:\n"
                        '  ssmp promise "<what you will add>" --ref <symbol you will create>',
                    )

    if submit and not has_checked_status(self.store, agent):
        return _full_block(
            self, cmd, "R5",
            "BLOCKED by the shared-memory protocol.\n"
            "You have not checked the State Tracker yet, so you cannot finish.\n"
            "Run this first, then echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT again:\n"
            "  ssmp status",
        )

    _full_allow(self)
    return None


SSMPGate.check = _gate_check_v9


def _metrics_v9(self):
    out = _metrics_pre_v9(self)
    if self.mode == "full":
        st = _guard_state(self)
        out["loop_guard_threshold"] = LOOP_GUARD_THRESHOLD
        out["loop_guard_escalations"] = len(st["escalations"])
        out["loop_guard_detail"] = list(st["escalations"])
    return out


SSMPStore.metrics = _metrics_v9
