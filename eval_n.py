"""
eval_n.py — an N-agent evaluator for CooperBench coop runs.

Why this exists
---------------
CooperBench 0.0.29's evaluator is structurally two-agent. `evaluate.py:328`
reads `f1, f2 = features[0], features[1]` and `sandbox.test_merged` accepts
exactly two feature ids and two patches, returning `feature1`, `feature2` and
`both_passed`. A three-agent run would launch three agents and then evaluate
only the first two features, silently discarding the third patch and reporting a
success rate that is wrong.

Task success rate is this thesis's primary outcome measure, so team sizes 3 and
4 cannot be evaluated with the released package. This module supplies the
missing N-way path.

What it reuses, and why that matters
------------------------------------
Everything except branch setup and merging is taken unchanged from
`cooperbench.eval.sandbox`:

    _load_patch, _filter_test_files, _write_patch, _run_tests,
    get_image_name, get_backend, DEFAULT_DATASET_DIR

Per-feature test execution in particular (`_run_tests`) is already agnostic to
team size: it takes a tests patch and a feature patch by filename. Only two
things are genuinely two-agent and are rewritten here:

    _setup_branches   creates exactly agent1 and agent2
    _merge_naive      merges exactly agent1 into agent2

Reusing the upstream test runner is deliberate. It means a disagreement between
this evaluator and CooperBench's can only come from branch setup or merging, not
from how tests are run or parsed.

Semantics preserved from upstream
---------------------------------
1. Test files are stripped from agent patches before anything is applied.
2. A patch is applied with `git apply`, falling back to `git apply --3way`.
   Empty patch -> "skipped"; rejection -> "failed".
3. Branch order: upstream checks out `agent2` and merges `agent1` into it. Here
   the highest-numbered agent is checked out and the others are merged into it
   in descending order, so at N=2 the operation is byte-for-byte the upstream
   one.
4. There is no union-merge fallback. Upstream removed it deliberately, because
   concatenating both sides of a conflict rewards lucky non-overlap rather than
   real coordination. That reasoning holds at any team size.
5. On a clean merge the merged-tree result is authoritative, with no fallback.
6. On conflict or missing input, the lead (agent1) patch alone is tested against
   every feature suite, and is accepted only if all of them pass.
7. If every agent submitted a byte-identical patch, merging is skipped and the
   normalised single patch is tested.

Decisions this module does NOT make
-----------------------------------
`all_passed` requires every feature suite to pass, which is the N-way reading of
upstream's `both_passed`. Whether that is the right definition of success at team
size 4, and whether agent1 should remain the fallback lead when there are four
agents, are open research questions. They are reported here, not
decided: the per-feature results are all returned, so any other aggregation can
be computed later from the same evaluation.

Validation requirement
----------------------
This evaluator must reproduce CooperBench's own results at team size 2 before it
is used at 3 or 4. Run:

    python3 eval_n.py --validate <run_name>

It re-evaluates every two-agent pair in `logs/<run_name>` and compares each
feature's pass/fail and the merge status against the `eval.json` CooperBench
already wrote. Any disagreement is a defect in this module and must be resolved
before any N>2 result is reported.

Usage
-----
    python3 eval_n.py --validate gem_c1_b
    python3 eval_n.py --evaluate logs/gem3_c2_a/coop/<repo>/<task>/<feats>
    python3 eval_n.py --evaluate-run gem3_c2_a

No API calls are made. Cost is Docker time only.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from datetime import datetime
from pathlib import Path

from cooperbench.eval.sandbox import (  # reused unchanged
    DEFAULT_DATASET_DIR,
    _filter_test_files,
    _load_patch,
    _run_tests,
    _write_patch,
    get_backend,
    get_image_name,
)

import base64 as _b64


def _write_patch(sb, filename, content, chunk=48000):
    """Write a patch into the sandbox in pieces, overriding CooperBench's own.

    Upstream `_write_patch` passes the whole base64 payload on a single shell
    command line. A runaway agent patch (39,521 lines, 1.6 MB, observed in run
    gem4_c2_c) exceeds the argument-length limit and the write fails with
    "Failed to write patchN.patch", leaving the run unevaluable.

    Dropping such runs would bias the collection toward well-behaved agents, so
    the transport is corrected rather than the data. Nothing about what is
    evaluated changes: the same bytes reach the same path.
    """
    encoded = _b64.b64encode(content.encode()).decode()
    path = "/patches/" + filename
    r = sb.exec("bash", "-c", "> %s.b64" % path)
    if r.returncode != 0:
        raise RuntimeError("Failed to create %s.b64: %s" % (filename, r.stderr_read()))
    for i in range(0, len(encoded), chunk):
        r = sb.exec("bash", "-c",
                    "printf '%%s' '%s' >> %s.b64" % (encoded[i:i + chunk], path))
        if r.returncode != 0:
            raise RuntimeError("Failed writing chunk of %s: %s" % (filename, r.stderr_read()))
    r = sb.exec("bash", "-c",
                "base64 -d %s.b64 > %s && rm -f %s.b64" % (path, path, path))
    if r.returncode != 0:
        raise RuntimeError("Failed to decode %s: %s" % (filename, r.stderr_read()))


# --------------------------------------------------------------------------
# branch setup and merging, generalised to N agents
# --------------------------------------------------------------------------


def _setup_branches_n(sb, n: int) -> dict:
    """Create one branch per agent from the base commit and apply its patch.

    Mirrors `sandbox._setup_branches`, including the `git apply` then
    `git apply --3way` fallback and the applied / skipped / failed status.
    """
    per_agent = []
    for i in range(1, n + 1):
        per_agent.append(
            f"""
git checkout $BASE_SHA 2>&1
git checkout -b agent{i} 2>&1
apply_patch {i}
git add -A
git commit -m "Agent {i} changes" --allow-empty 2>&1
"""
        )

    commands = (
        """
cd /workspace/repo
git config user.email "eval@cooperbench.local"
git config user.name "CooperBench Eval"

BASE_SHA=$(git rev-parse HEAD)
echo "BASE_SHA=$BASE_SHA"

apply_patch() {
    local n=$1
    if [ -s /patches/patch${n}.patch ]; then
        if git apply /patches/patch${n}.patch 2>&1; then
            echo "PATCH${n}_APPLIED"
        elif git apply --3way /patches/patch${n}.patch 2>&1; then
            echo "PATCH${n}_APPLIED"
        else
            echo "PATCH${n}_FAILED"
        fi
    else
        echo "PATCH${n}_SKIPPED"
    fi
}
"""
        + "".join(per_agent)
        + '\necho "SETUP_COMPLETE"\n'
    )

    result = sb.exec("bash", "-c", commands)
    output = result.stdout_read() + result.stderr_read()

    if "SETUP_COMPLETE" not in output:
        return {"error": f"Branch setup failed: {output}"}

    base_sha = None
    for line in output.split("\n"):
        if line.startswith("BASE_SHA="):
            base_sha = line.split("=")[1].strip()
            break

    def _status(i: int) -> str:
        if f"PATCH{i}_APPLIED" in output:
            return "applied"
        if f"PATCH{i}_SKIPPED" in output:
            return "skipped"
        return "failed"

    return {
        "output": output,
        "error": None,
        "base_sha": base_sha,
        "apply_status": {f"agent{i}": _status(i) for i in range(1, n + 1)},
    }


def _merge_naive_n(sb, base_sha: str, n: int) -> dict:
    """Merge every agent branch into the highest-numbered one.

    At N=2 this reduces exactly to upstream's `checkout agent2; merge agent1`.
    For larger teams the remaining branches are merged in descending order, and
    the first conflict stops the merge: there is no union fallback, for the same
    reason upstream removed one.
    """
    steps = []
    for i in range(n - 1, 0, -1):
        steps.append(
            f"""
if ! git merge agent{i} --no-commit --no-ff 2>&1; then
    echo "MERGE_STATUS=conflicts"
    echo "CONFLICT_WITH=agent{i}"
    git merge --abort 2>/dev/null || true
    exit 0
fi
git commit -m "Temp merge agent{i}" 2>&1 || true
"""
        )

    commands = (
        f"""
cd /workspace/repo
git checkout agent{n} 2>&1
"""
        + "".join(steps)
        + f"""
echo "MERGE_STATUS=clean"
git diff {base_sha} HEAD > /patches/naive_diff.patch
"""
    )

    result = sb.exec("bash", "-c", commands)
    output = result.stdout_read() + result.stderr_read()

    conflict = "MERGE_STATUS=conflicts" in output
    conflict_with = None
    for line in output.split("\n"):
        if line.startswith("CONFLICT_WITH="):
            conflict_with = line.split("=", 1)[1].strip()
            break

    diff = ""
    if not conflict:
        diff = sb.exec("cat", "/patches/naive_diff.patch").stdout_read()

    return {
        "conflict": conflict,
        "conflict_with": conflict_with,
        "diff": diff,
        "output": output,
    }


# --------------------------------------------------------------------------
# the evaluator
# --------------------------------------------------------------------------


def _error_result(message: str, feature_ids=None) -> dict:
    """Same shape as a successful result, so callers never special-case it."""
    feature_ids = list(feature_ids or [])
    return {
        "features": feature_ids,
        "n_agents": len(feature_ids),
        "setting": "coop",
        "apply_status": {},
        "merge": {"status": "error", "strategy": None, "diff": ""},
        "feature_results": [
            {"feature_id": f, "passed": False, "exit_code": None,
             "tests_passed": 0, "tests_failed": 0, "test_output": ""}
            for f in feature_ids
        ],
        "n_passed": 0,
        "all_passed": False,
        "error": message,
        "evaluator": "eval_n.py",
    }


def _blank(feature_id: int) -> dict:
    return {"passed": False, "exit_code": None, "tests_passed": 0,
            "tests_failed": 0, "output": "", "feature_id": feature_id}


def test_merged_n(
    repo_name: str,
    task_id: int,
    feature_ids: list[int],
    patches: list,
    timeout: int = 600,
    backend: str = "docker",
    dataset_dir=None,
) -> dict:
    """Evaluate a coop run with any number of agents.

    `feature_ids[i]` is the feature assigned to agent i+1, and `patches[i]` is
    that agent's patch (a string, a Path, or None).
    """
    n = len(feature_ids)
    if n < 2:
        return _error_result("at least two features are required", feature_ids)
    if len(patches) != n:
        return _error_result("patches and feature_ids differ in length", feature_ids)

    root = Path(dataset_dir) if dataset_dir is not None else DEFAULT_DATASET_DIR
    task_dir = root / repo_name / f"task{task_id}"

    tests_paths = [task_dir / f"feature{f}" / "tests.patch" for f in feature_ids]
    for p in tests_paths:
        if not p.exists():
            return _error_result(f"Tests patch not found: {p}", feature_ids)

    contents = [_filter_test_files(_load_patch(p) or "") for p in patches]
    tests_contents = [p.read_text() for p in tests_paths]

    sb = get_backend(backend).create_sandbox(get_image_name(repo_name, task_id), timeout)

    try:
        for i, c in enumerate(contents, 1):
            _write_patch(sb, f"patch{i}.patch", c)
        for i, c in enumerate(tests_contents, 1):
            _write_patch(sb, f"tests{i}.patch", c)

        setup = _setup_branches_n(sb, n)
        if setup.get("error"):
            return _error_result(setup["error"], feature_ids)

        base_sha = setup.get("base_sha")
        if not base_sha:
            return _error_result("Failed to get base commit SHA", feature_ids)

        apply_status = setup["apply_status"]
        any_apply_failed = "failed" in apply_status.values()

        # All patches byte-identical: nothing to merge. Normalise and test.
        all_identical = all(c for c in contents) and len(set(contents)) == 1
        if all_identical:
            normalize = """
cd /workspace/repo
git checkout $BASE_SHA 2>&1 >/dev/null
git checkout -b identical-merge 2>&1 >/dev/null
if git apply /patches/patch1.patch 2>/dev/null \\
   || git apply --recount /patches/patch1.patch 2>/dev/null; then
    git add -A
    git commit -m 'merged' --allow-empty >/dev/null 2>&1
    git diff $BASE_SHA HEAD > /patches/merged.patch
    echo "NORMALIZED"
else
    cp /patches/patch1.patch /patches/merged.patch
    echo "RAW"
fi
"""
            sb.exec("bash", "-c", f"export BASE_SHA={base_sha}\n{normalize}")
            results = [
                _run_tests(sb, f"tests{i}.patch", "merged.patch", base_sha)
                for i in range(1, n + 1)
            ]
            return _package(
                repo_name, task_id, feature_ids,
                {f"agent{i}": "applied" for i in range(1, n + 1)},
                {"status": "identical", "strategy": "skip-merge-identical",
                 "diff": contents[0][:5000]},
                results,
            )

        merge = _merge_naive_n(sb, base_sha, n)

        if any_apply_failed:
            merge_status = "missing_input"
        elif merge["conflict"]:
            merge_status = "conflicts"
        else:
            merge_status = "clean"

        strategy = "naive"
        merged_diff = merge["diff"]

        if merge_status == "clean":
            sb.exec("cp", "/patches/naive_diff.patch", "/patches/merged.patch")
            if sb.exec("test", "-f", "/patches/merged.patch").returncode != 0:
                return _error_result("Failed to create merged.patch", feature_ids)
            results = [
                _run_tests(sb, f"tests{i}.patch", "merged.patch", base_sha)
                for i in range(1, n + 1)
            ]
        else:
            results = [_blank(f) for f in feature_ids]
            # Lead-only fallback, exactly as upstream: the lead is agent1, and
            # its patch alone must satisfy EVERY feature suite to be accepted.
            if apply_status.get("agent1") == "applied":
                solo = []
                for i in range(1, n + 1):
                    r = _run_tests(sb, f"tests{i}.patch", "patch1.patch", base_sha)
                    solo.append(r)
                    if not r["passed"]:
                        break
                if len(solo) == n and all(r["passed"] for r in solo):
                    results = solo
                    strategy = "solo-agent1"

        return _package(
            repo_name, task_id, feature_ids, apply_status,
            {"status": merge_status,
             "strategy": strategy,
             "conflict_with": merge.get("conflict_with"),
             "diff": merged_diff[:5000] if merged_diff else ""},
            results,
        )

    except Exception as exc:  # noqa: BLE001 - mirror upstream's behaviour
        return _error_result(str(exc), feature_ids)
    finally:
        sb.terminate()


def _package(repo_name, task_id, feature_ids, apply_status, merge, results) -> dict:
    """Build the result dict.

    `features` is the N-way record. For a two-agent run the legacy
    `feature1` / `feature2` / `both_passed` keys are also emitted, so that a
    result from this module can be compared field by field against one written
    by CooperBench.
    """
    feats = []
    for f, r in zip(feature_ids, results):
        feats.append({
            "feature_id": f,
            "passed": r["passed"],
            "exit_code": r.get("exit_code"),
            "tests_passed": r.get("tests_passed", 0),
            "tests_failed": r.get("tests_failed", 0),
            "test_output": r.get("output", ""),
        })

    out = {
        "repo": repo_name,
        "task_id": task_id,
        "features": feature_ids,
        "n_agents": len(feature_ids),
        "setting": "coop",
        "apply_status": apply_status,
        "merge": merge,
        "feature_results": feats,
        "n_passed": sum(1 for f in feats if f["passed"]),
        "all_passed": all(f["passed"] for f in feats),
        "error": None,
        "evaluated_at": datetime.now().isoformat(),
        "evaluator": "eval_n.py",
    }
    if len(feature_ids) == 2:
        out["feature1"] = feats[0]
        out["feature2"] = feats[1]
        out["both_passed"] = out["all_passed"]
    return out


# --------------------------------------------------------------------------
# driving it from a log directory
# --------------------------------------------------------------------------


def evaluate_log_dir(log_dir, backend="docker", dataset_dir=None) -> dict:
    """Evaluate one pair/triple/quad directory produced by a coop run."""
    log_dir = Path(log_dir)
    result_file = log_dir / "result.json"
    if not result_file.exists():
        raise FileNotFoundError(f"no result.json in {log_dir}")
    info = json.loads(result_file.read_text())

    feature_ids = list(info["features"])
    patches = []
    for f in feature_ids:
        p = log_dir / f"agent{f}.patch"
        patches.append(p.read_text() if p.exists() else "")

    return test_merged_n(
        repo_name=info["repo"],
        task_id=info["task_id"],
        feature_ids=feature_ids,
        patches=patches,
        backend=backend,
        dataset_dir=dataset_dir,
    )


def _pair_dirs(run_name: str):
    return sorted(Path(p) for p in glob.glob(f"logs/{run_name}/coop/*/*/*"))


def validate(run_name: str, backend="docker", dataset_dir=None) -> bool:
    """Re-evaluate a two-agent run and compare against CooperBench's own result.

    This is the gate on using the module at all. Anything other than a full
    match means this evaluator is not a drop-in replacement, and no N>2 number
    derived from it may be reported.
    """
    dirs = _pair_dirs(run_name)
    if not dirs:
        print(f"no run directories under logs/{run_name}/coop")
        return False

    ok = True
    for d in dirs:
        ref_file = d / "eval.json"
        if not ref_file.exists():
            print(f"  SKIP  {d}  (no eval.json to compare against)")
            continue
        ref = json.loads(ref_file.read_text())
        if len(ref.get("features", [])) != 2:
            print(f"  SKIP  {d}  (not a two-agent run)")
            continue

        print(f"\n  evaluating {d} ...")
        got = evaluate_log_dir(d, backend=backend, dataset_dir=dataset_dir)

        checks = [
            ("feature1.passed", ref.get("feature1", {}).get("passed"),
             got["feature_results"][0]["passed"]),
            ("feature2.passed", ref.get("feature2", {}).get("passed"),
             got["feature_results"][1]["passed"]),
            ("both_passed", ref.get("both_passed"), got["all_passed"]),
            ("merge.status", (ref.get("merge") or {}).get("status"),
             got["merge"]["status"]),
        ]
        for name, expected, actual in checks:
            good = expected == actual
            print("    %s %-16s cooperbench=%-8s eval_n=%-8s"
                  % ("PASS " if good else "FAIL ", name, expected, actual))
            if not good:
                ok = False

    print("\n" + ("VALIDATION PASSED" if ok else "VALIDATION FAILED"))
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--validate", metavar="RUN_NAME",
                    help="re-evaluate a 2-agent run and compare with CooperBench")
    ap.add_argument("--evaluate", metavar="LOG_DIR",
                    help="evaluate one run directory with any team size")
    ap.add_argument("--evaluate-run", metavar="RUN_NAME",
                    help="evaluate every directory under logs/<RUN_NAME>/coop")
    ap.add_argument("--backend", default="docker")
    ap.add_argument("--dataset-dir", default=None)
    ap.add_argument("--out", default="eval_n.json",
                    help="filename written inside each log directory")
    a = ap.parse_args()

    if a.validate:
        sys.exit(0 if validate(a.validate, a.backend, a.dataset_dir) else 1)

    targets = []
    if a.evaluate:
        targets = [Path(a.evaluate)]
    elif a.evaluate_run:
        targets = _pair_dirs(a.evaluate_run)
    else:
        ap.print_help()
        sys.exit(2)

    for d in targets:
        print(f"\n=== {d} ===")
        r = evaluate_log_dir(d, backend=a.backend, dataset_dir=a.dataset_dir)
        (d / a.out).write_text(json.dumps(r, indent=2))
        print("  merge     :", r["merge"]["status"], "/", r["merge"]["strategy"])
        if r.get("error"):
            print("  ERROR     :", str(r["error"])[:2000])
        for f in r.get("feature_results", []):
            print("  feature %-3s: %s  (%d passed, %d failed)"
                  % (f["feature_id"], "PASS" if f["passed"] else "FAIL",
                     f["tests_passed"], f["tests_failed"]))
        print("  all_passed:", r["all_passed"], " n_passed:", r["n_passed"])
        print("  written   :", d / a.out)


if __name__ == "__main__":
    main()
