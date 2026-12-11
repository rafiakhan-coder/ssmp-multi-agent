"""patch_v2.py - appends the v2 fixes to an already-installed ssmp.py."""

import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "ssmp.py"
MARK = "# ===== SSMP v2 fixes ====="

PATCH = '''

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

_SED_ADDR = _re.compile(r"^\\s*(\\d+)\\s*(?:,\\s*(\\d+))?")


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
    for m in _re.finditer(r">>?\\s*([^\\s|&;<>]+)", cmd):
        out.append((m.group(1), None, None))
    for m in _re.finditer(r"\\btee\\s+(?:-a\\s+)?([^\\s|&;<>]+)", cmd):
        out.append((m.group(1), None, None))
    for m in _re.finditer(r"\\bsed\\b((?:\\s+-[^\\s]+)*)\\s+([\\'\\"])(.*?)\\2\\s+([^\\s|&;<>]+)", cmd, _re.S):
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
    """Give up your own claim so the partner can take the region."""
    mine = [c for c in self.claims()
            if c.owner == owner and (c.path.endswith(path) or path.endswith(c.path))]
    if not mine:
        return f"ssmp: you have no claim on {path}, so there is nothing to release."
    self._push("released", {"owner": owner, "path": path, "ts": _time.time()})
    self.flush()
    return f"ssmp: released your claim on {path}. Your partner can now claim it."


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
            "BLOCKED by the shared-memory protocol.\\n"
            "You have not consulted the shared memory yet, so you cannot modify files.\\n"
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
                f"BLOCKED by the shared-memory protocol.\\n"
                f"That command rewrites all of {path}, but {o.owner} owns lines "
                f"{o.start}-{o.end} of it.\\n"
                f"A whole-file rewrite would silently discard their work and still merge cleanly.\\n"
                f"Edit only the lines you need.",
            )

        hit = [c for c in foreign if ranges_overlap(a1, a2, c.start, c.end)]
        if hit:
            o = hit[0]
            where = f"lines {a1}-{a2}" if a1 is not None else "an unknown range"
            return self._block(
                cmd, "R3",
                f"BLOCKED by the shared-memory protocol.\\n"
                f"You are editing {where} of {path}, which overlaps lines "
                f"{o.start}-{o.end} owned by {o.owner}.\\n"
                f"You have three options:\\n"
                f"  1. Edit a different part of the file and claim it first:\\n"
                f"     ssmp claim {path} <start>-<end>\\n"
                f"  2. Ask {o.owner} to run `ssmp release {path}` and say why.\\n"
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
'''


def main():
    if not TARGET.exists():
        sys.exit(f"ssmp.py not found at {TARGET}")
    text = TARGET.read_text()
    if MARK in text:
        print("Already patched. Nothing to do.")
        return
    TARGET.with_suffix(".py.pre_v2").write_text(text)
    TARGET.write_text(text + PATCH)
    print(f"Patched {TARGET}")


if __name__ == "__main__":
    main()
