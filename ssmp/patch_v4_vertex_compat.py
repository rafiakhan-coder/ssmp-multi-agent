"""
patch_v4_vertex_compat.py — appends a provider-compatibility shim to ssmp.py.

CooperBench appends a message with `role: "exit"` when an agent finishes or
hits its action limit (agents/default.py:174 and :389, environments/docker.py:158),
then re-sends the whole history. Anthropic's LiteLLM path tolerated that role.
Gemini's does not, and raises before any request is sent:

    Exception: Invalid Message passed in - {'role': 'exit', 'content': ''}

This shim wraps `litellm.completion` and drops messages whose role no provider
accepts. models/litellm_model.py does `import litellm` then calls
`litellm.completion(...)` as a module attribute, so replacing that attribute
covers both call sites (lines 140 and 250) without editing the harness.

It does NOT touch `self.messages` inside the agent, so the episode-termination
check at default.py:204 is unchanged. Only the copy sent to the provider is
filtered, and the dropped messages carry empty content.

Provider compatibility fix, not an experimental manipulation. Applied
identically to every condition and team size. Note it when describing the method.

    python3 patch_v4_vertex_compat.py
"""

import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE / "ssmp.py"
MARK = "# ===== SSMP v4: provider role compatibility ====="

PATCH = r'''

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
'''

CASES = [
    ("drops the harness exit message",
     [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
      {"role": "exit", "content": ""}],
     [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]),
    ("keeps every real role untouched",
     [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
      {"role": "assistant", "content": "a"}, {"role": "tool", "content": "t"}],
     [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
      {"role": "assistant", "content": "a"}, {"role": "tool", "content": "t"}]),
    ("handles an empty list", [], []),
    ("drops several internal roles at once",
     [{"role": "user", "content": "u"}, {"role": "exit", "content": ""},
      {"role": "assistant", "content": "a"}, {"role": "exit", "content": ""}],
     [{"role": "user", "content": "u"}, {"role": "assistant", "content": "a"}]),
]


def self_test(mod):
    ok = True
    print()
    for label, given, expected in CASES:
        got = mod._strip_internal_roles(given)
        good = got == expected
        print(f"{'  PASS  ' if good else '  FAIL  '}{label}")
        if not good:
            ok = False
            print(f"          expected {expected}")
            print(f"          got      {got}")

    import litellm
    fn = getattr(litellm, "completion", None)
    good = getattr(fn, "__name__", "") == "_ssmp_role_filtered"
    print(f"{'  PASS  ' if good else '  FAIL  '}litellm.completion is wrapped")
    if not good:
        ok = False

    seen = {}

    def _fake(model, messages=None, **kw):
        seen["messages"] = messages
        return "ok"

    wrapped = mod._wrap_completion(_fake)
    wrapped(model="m", messages=[{"role": "user", "content": "u"},
                                 {"role": "exit", "content": ""}])
    good = seen["messages"] == [{"role": "user", "content": "u"}]
    print(f"{'  PASS  ' if good else '  FAIL  '}keyword call is filtered")
    if not good:
        ok = False
        print(f"          got {seen['messages']}")

    wrapped("m", [{"role": "user", "content": "u"}, {"role": "exit", "content": ""}])
    good = seen["messages"] == [{"role": "user", "content": "u"}]
    print(f"{'  PASS  ' if good else '  FAIL  '}positional call is filtered")
    if not good:
        ok = False
        print(f"          got {seen['messages']}")

    return ok


def load(path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("_ssmp_v4_check", str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_ssmp_v4_check"] = mod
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
        TARGET.with_suffix(".py.pre_v4").write_text(text)
        TARGET.write_text(text + PATCH)
        print(f"Patched {TARGET}")
        print(f"Backup  {TARGET.with_suffix('.py.pre_v4')}")

    mod = load(TARGET)
    if not self_test(mod):
        sys.exit("\nSELF-TEST FAILED. Nothing was copied into the package.")
    print("\nSelf-test passed.")

    dest = installed_path()
    if dest is None:
        print("\nCould not import cooperbench, so the package copy was skipped.")
        print("Activate the venv and re-run.")
        return
    shutil.copy2(TARGET, dest)
    print(f"Copied  {TARGET}  ->  {dest}")
    print("\nThe harness can now talk to Vertex Gemini. Re-run the condition.")


if __name__ == "__main__":
    main()
