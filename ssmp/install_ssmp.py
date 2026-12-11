#!/usr/bin/env python3
"""
install_ssmp.py — wire SSMP into an installed CooperBench 0.0.29.

What this does
--------------
1. Copies `ssmp.py` into the installed cooperbench package.
2. Patches `agents/mini_swe_agent_v2/agents/default.py` so that an `ssmp ...`
   line inside the agent's bash command is serviced host-side (exactly like the
   existing `send_message` interception), and so a file-modifying command can be
   blocked by the enforcement gate.
3. Patches `agents/mini_swe_agent_v2/adapter.py` to build one shared store per
   run and attach it to both agent threads.
4. Generates two agent configs, `ssmp_c1.yaml` and `ssmp_c2.yaml`, from the
   installed `coop.yaml`, each carrying the protocol instructions in the
   agent's prompt.

Every edited file is backed up once to `<file>.pre_ssmp`. Running this script
twice is safe; it detects an existing install and stops.

Usage
-----
    python3 install_ssmp.py            # install
    python3 install_ssmp.py --check    # report status only
    python3 install_ssmp.py --uninstall

Selecting a condition at run time
---------------------------------
    SSMP_MODE=off        ->  C0   (default; identical to stock CooperBench)
    SSMP_MODE=available  ->  C1   memory exists, no gate
    SSMP_MODE=enforced   ->  C2   memory exists, edit path gated
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARKER = "# --- SSMP ---"

# --------------------------------------------------------------------------
# Patch 1: default.py -- interception + gate inside execute_actions
# --------------------------------------------------------------------------

DEFAULT_ANCHOR = '            cmd = action.get("command", "")\n            if self.comm:\n'

DEFAULT_INSERT = '''            cmd = action.get("command", "")

            # --- SSMP ---
            # Service `ssmp ...` lines host-side and apply the enforcement gate.
            # Placed here for the same reason send_message is: this is the only
            # point that sees the raw proposed command and can substitute a
            # synthetic observation while keeping `outputs` aligned 1:1 with
            # `actions` (tool_call_ids are zipped positionally downstream).
            _store = getattr(self, "ssmp_store", None)
            if _store is not None and _store.mode != "off":
                from cooperbench.agents.mini_swe_agent_v2 import ssmp as _ssmp

                _gate = getattr(self, "ssmp_gate", None)
                _deny_of = (lambda c: _gate.check(c)) if _gate is not None else (lambda c: None)
                _calls = _ssmp.SSMP_CALL.findall(cmd)

                if _calls:
                    # Service every `ssmp ...` line, then deal with whatever else
                    # the agent put in the same command. Handled inline rather
                    # than falling through, so the ssmp output is never lost.
                    _exec = lambda c: self.env.execute({"command": c}).get("output", "")
                    _parts = [
                        _ssmp.handle_ssmp(_store, self.agent_id or "agent", r, _exec)
                        for r in _calls
                    ]
                    _rest = _ssmp.strip_ssmp(cmd)

                    if _rest.strip() and self.comm:
                        for _r, _c, _w in _parse_send_messages(_rest):
                            _parts.append(
                                self._handle_send_message(
                                    {"recipient": _r, "content": _c, "wait": _w}
                                )["output"]
                            )
                        _rest = _strip_send_message(_rest)

                    if _rest.strip():
                        _deny = _deny_of(_rest)
                        if _deny:
                            _parts.append(_deny)
                            outputs.append(
                                {
                                    "output": "\\n".join(_parts),
                                    "returncode": 1,
                                    "exception_info": "",
                                }
                            )
                            continue
                        _eo = self.env.execute({**action, "command": _rest})
                        _eo["output"] = "\\n".join(_parts) + "\\n" + _eo.get("output", "")
                        outputs.append(_eo)
                        continue

                    outputs.append(
                        {"output": "\\n".join(_parts), "returncode": 0, "exception_info": ""}
                    )
                    continue

                _deny = _deny_of(cmd)
                if _deny:
                    outputs.append({"output": _deny, "returncode": 1, "exception_info": ""})
                    continue
            # --- end SSMP ---

            if self.comm:
'''

# --------------------------------------------------------------------------
# Patch 2: adapter.py -- build one shared store per run, attach to both agents
# --------------------------------------------------------------------------

ADAPTER_ANCHOR = "        agent.extra_template_vars.update(extra_vars)\n"

ADAPTER_INSERT = '''        agent.extra_template_vars.update(extra_vars)

        # --- SSMP ---
        # One store per `cooperbench run` process. Coop runs both agents as two
        # threads in this process, so a module-level singleton is exactly the
        # shared memory both of them need -- and it sidesteps the fact that in
        # coop mode the containers cannot reach Redis.
        from cooperbench.agents.mini_swe_agent_v2 import ssmp as _ssmp

        _store = _ssmp.get_shared_store(
            mode=os.environ.get("SSMP_MODE", "off"),
            redis_client=getattr(comm, "_client", None),
            prefix=(getattr(comm, "_prefix", "") or "") + "ssmp:",
        )
        agent.ssmp_store = _store
        agent.ssmp_gate = _ssmp.SSMPGate(_store, agent_id or "agent")
        agent.extra_template_vars["ssmp_enabled"] = _store.mode != "off"
        agent.extra_template_vars["ssmp_enforced"] = _store.mode == "enforced"
        # --- end SSMP ---
'''

# --------------------------------------------------------------------------
# Prompt section added to the agent's instance_template for C1 and C2
# --------------------------------------------------------------------------

PROMPT_C1 = """

## Shared Memory (SSMP)

You and the other agent share a structured memory. It persists for the whole
task; ordinary messages scroll out of your context, these entries do not.

Run these as ordinary shell commands, one per line:

  ssmp read                              show everything in the shared memory
  ssmp status                            check promises against the real files
  ssmp decide "<decision and why>"       record a design decision
  ssmp claim <path> <start>-<end>        take ownership of a file region
  ssmp promise "<what>" --ref <symbol>   record a promise plus how to verify it

Guidance:

- Run `ssmp read` before you start editing, and again after the other agent
  tells you something. It is the only reliable record of what was agreed.
- Claim the file region you intend to edit before you edit it. Overlapping
  claims are rejected, which tells you about a collision before it becomes a
  merge conflict.
- Every promise needs `--ref` naming a function or test the other agent can
  grep for. A promise with no artifact is rejected.
- `ssmp status` reads the actual files on disk, not what either of you claimed.
"""

PROMPT_C2_EXTRA = """
Enforcement is active. You cannot modify any file until you have run
`ssmp read` at least once, and you cannot write to a file region registered to
the other agent. Blocked commands return an explanation instead of running.
"""

# --------------------------------------------------------------------------


def find_package() -> Path:
    """Locate the installed cooperbench package without executing it.

    find_spec only reads the module's location, so this still works if one of
    cooperbench's own dependencies is broken -- which is exactly when you least
    want the installer to fall over.
    """
    import importlib.util

    spec = importlib.util.find_spec("cooperbench")
    if spec is None or not spec.origin:
        sys.exit(
            "cooperbench was not found.\n"
            "Activate your virtual environment first:  source ~/thesis/.venv/bin/activate"
        )
    return Path(spec.origin).resolve().parent


def backup(path: Path) -> None:
    bak = path.with_suffix(path.suffix + ".pre_ssmp")
    if not bak.exists():
        shutil.copy2(path, bak)


def restore(path: Path) -> bool:
    bak = path.with_suffix(path.suffix + ".pre_ssmp")
    if bak.exists():
        shutil.copy2(bak, path)
        return True
    return False


def patch_file(path: Path, anchor: str, replacement: str, label: str) -> str:
    text = path.read_text()
    if MARKER in text:
        return f"  {label}: already patched, skipped"
    if anchor not in text:
        sys.exit(
            f"\nFAILED on {label}.\n"
            f"Could not find the expected code in {path}.\n"
            f"This script targets CooperBench 0.0.29. Nothing was changed."
        )
    if text.count(anchor) != 1:
        sys.exit(f"\nFAILED on {label}: anchor found {text.count(anchor)} times, expected 1.")
    backup(path)
    path.write_text(text.replace(anchor, replacement))
    return f"  {label}: patched"


def ensure_os_import(path: Path) -> str:
    text = path.read_text()
    if "\nimport os\n" in text or text.startswith("import os\n"):
        return "  adapter.py: `import os` already present"
    backup(path)
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("import ") or line.startswith("from "):
            lines.insert(i, "import os")
            break
    path.write_text("\n".join(lines))
    return "  adapter.py: added `import os`"


def make_configs(pkg: Path, out_dir: Path) -> list[str]:
    src = pkg / "agents" / "mini_swe_agent_v2" / "config" / "coop.yaml"
    if not src.exists():
        sys.exit(f"Could not find {src}")
    text = src.read_text()

    # instance_template is a block scalar under `agent:`. Everything up to the
    # next top-level key belongs to it, so appending our section at the end of
    # that block is a matter of finding where the block ends.
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if l.startswith("  instance_template:")), None)
    if start is None:
        sys.exit("Could not find `instance_template:` in coop.yaml")
    end = start + 1
    while end < len(lines) and (lines[end].startswith("    ") or not lines[end].strip()):
        end += 1

    made = []
    for name, extra in (("ssmp_c1.yaml", PROMPT_C1), ("ssmp_c2.yaml", PROMPT_C1 + PROMPT_C2_EXTRA)):
        block = ["    " + l if l.strip() else "" for l in extra.split("\n")]
        new = lines[:end] + block + lines[end:]
        dest = out_dir / name
        dest.write_text("\n".join(new))
        made.append(f"  wrote {dest}")
    return made


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    args = ap.parse_args()

    pkg = find_package()
    mini = pkg / "agents" / "mini_swe_agent_v2"
    default_py = mini / "agents" / "default.py"
    adapter_py = mini / "adapter.py"
    ssmp_dest = mini / "ssmp.py"

    if args.check:
        print(f"cooperbench: {pkg}")
        print(f"  ssmp.py present : {ssmp_dest.exists()}")
        print(f"  default.py      : {'patched' if MARKER in default_py.read_text() else 'NOT patched'}")
        print(f"  adapter.py      : {'patched' if MARKER in adapter_py.read_text() else 'NOT patched'}")
        return

    if args.uninstall:
        for p in (default_py, adapter_py):
            print(f"  {p.name}: {'restored' if restore(p) else 'no backup found'}")
        if ssmp_dest.exists():
            ssmp_dest.unlink()
            print("  ssmp.py: removed")
        print("\nSSMP uninstalled. CooperBench is back to stock.")
        return

    src = HERE / "ssmp.py"
    if not src.exists():
        sys.exit(f"ssmp.py not found next to this script (looked in {HERE})")

    print(f"cooperbench found at: {pkg}\n")
    shutil.copy2(src, ssmp_dest)
    print(f"  ssmp.py -> {ssmp_dest}")
    print(patch_file(default_py, DEFAULT_ANCHOR, DEFAULT_INSERT, "default.py"))
    print(ensure_os_import(adapter_py))
    print(patch_file(adapter_py, ADAPTER_ANCHOR, ADAPTER_INSERT, "adapter.py"))
    for line in make_configs(pkg, HERE):
        print(line)

    print(
        "\nDone.\n\n"
        "Run a condition like this:\n"
        f"  SSMP_MODE=off       cooperbench run ...                                   # C0\n"
        f"  SSMP_MODE=available cooperbench run ... --agent-config {HERE}/ssmp_c1.yaml  # C1\n"
        f"  SSMP_MODE=enforced  cooperbench run ... --agent-config {HERE}/ssmp_c2.yaml  # C2\n\n"
        "To revert:  python3 install_ssmp.py --uninstall"
    )


if __name__ == "__main__":
    main()
