"""
patch_v3.py — appends the v3 fix to an already-installed ssmp.py, then copies
the updated module into the installed CooperBench package.

Why this exists
---------------
The first C2 pair (task 1465, features 1+5) recorded `blocked: 0` even though
agent1's patch hunks (@@ -1163, -1203, -1210, -1222) fell inside the line range
agent2 had claimed (src/jinja2/filters.py 1161-1230). Reading the two
trajectories showed why: neither agent edited the file with a shell redirect or
with `sed -i`. Both used an inline Python read-modify-write, for example

    cd /workspace/repo && python << 'PYSCRIPT'
    with open('src/jinja2/filters.py', 'r') as f:
        content = f.read()
    ...
    with open('src/jinja2/filters.py', 'w') as f:
        f.write(content)
    PYSCRIPT

The gate's write detector only recognised `>`, `>>`, `tee`, `sed -i`, `patch`,
`git apply`, `mv` and `cp`. A Python-mediated write matched none of them, so
`looks_like_write` returned False and the gate returned before any rule was
evaluated. C2 therefore executed as an exact copy of C0.

This is a detection defect, not a protocol defect: the rules were correct, the
gate simply never saw the writes. v3 teaches it to recognise writes performed
from inside a Python program.

Run once, from ~/thesis/ssmp:

    python3 patch_v3.py

It refuses to run twice, and it self-tests before reporting success.
"""

import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE / "ssmp.py"
MARK = "# ===== SSMP v3 fixes ====="

PATCH = r'''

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
'''

# ---------------------------------------------------------------- self-test

CASES = [
    ("python heredoc read-modify-write",
     "cd /workspace/repo && python << 'PYSCRIPT'\n"
     "with open('src/jinja2/filters.py', 'r') as f:\n"
     "    content = f.read()\n"
     "with open('src/jinja2/filters.py', 'w') as f:\n"
     "    f.write(content)\n"
     "PYSCRIPT", True),
    ("python heredoc writelines",
     "cd /workspace/repo && python << 'PYSCRIPT'\n"
     "with open('src/jinja2/filters.py', 'r') as f:\n"
     "    lines = f.readlines()\n"
     "with open('src/jinja2/filters.py', 'w') as f:\n"
     "    f.writelines(lines)\n"
     "PYSCRIPT", True),
    ("helper script written to /tmp, write visible in its source",
     "cd /workspace/repo && cat > /tmp/groupby_update.py << 'EOF'\n"
     "with open('src/jinja2/filters.py', 'w') as f:\n"
     "    f.writelines(lines)\n"
     "EOF", True),
    ("pathlib write_text",
     "cd /workspace/repo && python -c \"from pathlib import Path; "
     "Path('src/jinja2/filters.py').write_text(t)\"", True),
    ("append mode still counts as a write",
     "cd /workspace/repo && python -c \"open('src/jinja2/filters.py','a').write(x)\"", True),
    ("sed -i still detected",
     "cd /workspace/repo && sed -i '1200a\\    x = 1' src/jinja2/filters.py", True),
    ("pytest run is not a write",
     "cd /workspace/repo && python -m pytest tests/test_filters.py -v 2>&1 | head -100", False),
    ("read-only open is not a write",
     "cd /workspace/repo && python -c \"print(open('src/jinja2/filters.py','r').read())\"", False),
    ("grep is not a write",
     "cd /workspace/repo && grep -n 'sync_do_groupby' src/jinja2/filters.py", False),
]

CLAIM_PATH = "src/jinja2/filters.py"


def self_test(mod):
    ok = True
    print()
    for label, cmd, expected in CASES:
        is_write = mod.looks_like_write(cmd)
        paths = [p for p, _, _ in mod.target_edits(cmd)] if is_write else []
        hits = any(p.endswith(CLAIM_PATH) or CLAIM_PATH.endswith(p) for p in paths)
        got = is_write and hits
        mark = "  PASS  " if got == expected else "  FAIL  "
        if got != expected:
            ok = False
        print(f"{mark}{label}")
        if got != expected:
            print(f"          expected detected={expected}, got detected={got}, paths={paths}")
    return ok


def load(path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("_ssmp_v3_check", str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_ssmp_v3_check"] = mod
    spec.loader.exec_module(mod)
    return mod


def installed_path():
    try:
        import cooperbench.agents.mini_swe_agent_v2 as m
    except Exception:
        return None
    return Path(m.__file__).resolve().parent / "ssmp.py"


def main():
    if not TARGET.exists():
        sys.exit(f"ssmp.py not found at {TARGET}")

    text = TARGET.read_text()
    if MARK in text:
        print("Already patched. Nothing to do.")
    else:
        if "SSMP v2 fixes" not in text:
            print("WARNING: the v2 patch does not appear to be applied to this file.")
            print("         v3 still applies cleanly, but run patch_v2.py first if you")
            print("         have not: the line-range fix lives there.")
        TARGET.with_suffix(".py.pre_v3").write_text(text)
        TARGET.write_text(text + PATCH)
        print(f"Patched {TARGET}")
        print(f"Backup  {TARGET.with_suffix('.py.pre_v3')}")

    mod = load(TARGET)
    if not self_test(mod):
        sys.exit("\nSELF-TEST FAILED. Nothing was copied into the package.")
    print("\nSelf-test passed.")

    dest = installed_path()
    if dest is None:
        print("\nCould not import cooperbench, so the package copy was skipped.")
        print("Activate the venv and re-run, or copy ssmp.py across by hand.")
        return
    shutil.copy2(TARGET, dest)
    print(f"Copied  {TARGET}  ->  {dest}")
    print("\nThe gate now recognises Python-mediated writes. Re-run C2 to test.")


if __name__ == "__main__":
    main()
