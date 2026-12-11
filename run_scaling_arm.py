#!/usr/bin/env python3
"""run_scaling_arm.py - unattended runner for the SSMP scaling arm (team sizes 3, 4).

Executes scaling_draw.json in recorded order, C0 -> C1 -> C2 per assignment,
with the same harness invocation as run_assignment.sh / run_condition.sh
except that logs go to logs_scale/ (via the harness's own --log-dir flag) and
SSMP metrics go to ssmp_metrics_scale/ (via SSMP_METRICS_DIR). The frozen
primary-arm directories logs/ and ssmp_metrics/ are never written.

Resumable: every (name, condition) with a terminal line in progress.jsonl
("complete" or "excluded_infrastructure") is skipped. A "started" line with no
terminal line means the previous attempt was interrupted (harness or runner
died), which counts as an infrastructure failure for the retry rule.

Infrastructure failure (the ONLY reason a run is re-executed, at most once):
  - no result.json produced by the harness, or
  - any agent whose status is "Error" (an exception: API/provider, container).
"Submitted" and "LimitsExceeded" are agent behaviour and are always kept.

Model: vertex_ai/gemini-2.5-flash. Pre-declared fallback rule (rule 4): if two
consecutive runs are excluded_infrastructure and every attempt of both failed
with a rate-limit error, switch to vertex_ai/gemini-2.5-flash-lite from the
NEXT assignment onward. The switch is written to progress.jsonl.

Stops: draw exhausted, killed, a file named scaling_arm.stop appears, or the
deadline (--deadline, ISO local time) has passed; a run in progress is never
interrupted by the deadline - the check happens between runs.
"""

import argparse
import datetime as dt
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

H = Path.home() / "thesis"
DRAW = H / "scaling_draw.json"
DIGEST = H / "scaling_draw.sha256"
PROGRESS = H / "progress.jsonl"
LOG = H / "scaling_arm.log"
LOGS = H / "logs_scale"
METRICS = H / "ssmp_metrics_scale"
ASIDE = LOGS / "_superseded_attempts"
STOPFILE = H / "scaling_arm.stop"
PY = str(H / ".venv" / "bin" / "python")
CB = str(H / ".venv" / "bin" / "cooperbench")

PRIMARY_MODEL = "vertex_ai/gemini-2.5-flash"
FALLBACK_MODEL = "vertex_ai/gemini-2.5-flash-lite"
PAIR_TIMEOUT = 3600  # identical to run_condition.sh default used by the primary arm
TASK = 1559
REPO = "pallets_jinja_task"

CONDS = {
    "c0": ("off", None),
    "c1": ("available", str(H / "ssmp" / "ssmp_c1.yaml")),
    "c2": ("enforced", str(H / "ssmp" / "ssmp_c2.yaml")),
}

# Identical to score_assignment.py
MARKS = ("ImportError while loading conftest", "error during collection", "Interrupted:",
         "SyntaxError", "IndentationError", "ImportError", "ModuleNotFoundError", "NameError")

RL_RE = re.compile(r"RESOURCE_EXHAUSTED|RateLimitError|\"code\":\s*429|Error code: 429|status_code=429")


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def log(msg):
    line = f"[{now()}] {msg}"
    with open(LOG, "a") as fh:
        fh.write(line + "\n")
    print(line, flush=True)


def append_progress(rec):
    with open(PROGRESS, "a") as fh:
        fh.write(json.dumps(rec) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def read_progress():
    out = []
    if PROGRESS.exists():
        for line in PROGRESS.read_text().splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return out


def run_dir(name, cond, feats):
    leaf = "f" + "_f".join(str(x) for x in feats)
    return LOGS / f"{name}_{cond}" / "coop" / REPO / str(TASK) / leaf


def run_tag(name, cond, feats):
    return f"{name}_{cond}_{TASK}_" + "_".join(str(x) for x in feats)


def docker_ok():
    try:
        return subprocess.run(["docker", "ps"], capture_output=True, timeout=60).returncode == 0
    except Exception:
        return False


def cleanup_containers():
    try:
        ids = subprocess.run(["docker", "ps", "-q", "--filter", "name=minisweagent"],
                             capture_output=True, text=True, timeout=60).stdout.split()
        if ids:
            subprocess.run(["docker", "rm", "-f", *ids], capture_output=True, timeout=300)
    except Exception as exc:
        log(f"container cleanup error: {exc}")


def move_aside(name, cond, feats, attempt):
    """Keep a failed attempt's evidence, out of the harness's way."""
    src = LOGS / f"{name}_{cond}"
    stamp = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    if src.exists():
        dst = ASIDE / f"{name}_{cond}_attempt{attempt}_{stamp}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        log(f"moved failed attempt {attempt} of {name}_{cond} to {dst}")
    m = METRICS / f"{run_tag(name, cond, feats)}.json"
    if m.exists():
        dst = ASIDE / f"{m.stem}_attempt{attempt}_{stamp}.metrics.json"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(m), str(dst))


def count_rate_limits(stdout_path, d):
    n = 0
    files = [stdout_path] + [Path(p) for p in glob.glob(str(d / "*traj.json"))]
    for f in files:
        try:
            n += len(RL_RE.findall(Path(f).read_text(errors="replace")))
        except Exception:
            pass
    return n


def launch(name, cond, feats, model):
    mode, cfg = CONDS[cond]
    env = dict(os.environ)
    env.update({
        "MODEL": model,
        "SSMP_MODE": mode,
        "SSMP_METRICS_DIR": str(METRICS),
        "SSMP_RUN_TAG": run_tag(name, cond, feats),
    })
    env["PATH"] = str(H / ".venv" / "bin") + ":" + env.get("PATH", "")
    env["VIRTUAL_ENV"] = str(H / ".venv")
    cmd = ["timeout", "-k", "120", str(PAIR_TIMEOUT),
           CB, "run", "-n", f"{name}_{cond}", "-a", "mini_swe_agent_v2", "-m", model,
           "-r", REPO, "-t", str(TASK), "-f", ",".join(str(x) for x in feats),
           "--setting", "coop", "--backend", "docker", "-c", "1", "--eval-concurrency", "1",
           "--log-dir", str(LOGS)]
    if cfg:
        cmd += ["--agent-config", cfg]
    LOGS.mkdir(parents=True, exist_ok=True)
    out = LOGS / f"{name}_{cond}.stdout.txt"
    log(f"LAUNCH {name}_{cond} mode={mode} model={model} feats={feats}")
    with open(out, "a") as fh:
        fh.write(f"\n===== {now()} launch =====\n{' '.join(cmd)}\n")
        fh.flush()
        rc = subprocess.run(cmd, cwd=str(H), env=env, stdout=fh,
                            stderr=subprocess.STDOUT).returncode
    cleanup_containers()
    return rc, out


def infra_verdict(d):
    """Return (is_infra_failure, reason, result_dict_or_None)."""
    rf = d / "result.json"
    if not rf.exists():
        return True, "no result.json produced", None
    try:
        res = json.loads(rf.read_text())
    except Exception as exc:
        return True, f"unreadable result.json: {exc}", None
    errs = {a: v.get("error") for a, v in res.get("agents", {}).items()
            if v.get("status") == "Error"}
    if errs:
        return True, "agent Error status: " + json.dumps(errs)[:1500], res
    return False, None, res


def evaluate(d):
    """eval_n.py on the run directory; one retry if the evaluator itself errors."""
    for i in (1, 2):
        p = subprocess.run([PY, str(H / "eval_n.py"), "--evaluate", str(d), "--out", "eval_n.json"],
                           cwd=str(H), capture_output=True, text=True, timeout=3600)
        with open(d.parent / f"{d.name}.eval_n.stdout.txt", "a") as fh:
            fh.write(p.stdout + p.stderr)
        ef = d / "eval_n.json"
        if ef.exists():
            e = json.loads(ef.read_text())
            if not e.get("error"):
                return e, None
            err = e.get("error")
        else:
            err = f"eval_n exit {p.returncode}: {p.stderr[-800:]}"
        log(f"evaluator error (try {i}) on {d}: {str(err)[:300]}")
        cleanup_containers()
        time.sleep(30)
    return None, str(err)[:2000]


def score(d, feats, e):
    """merged_tree_unusable, defined exactly as in score_assignment.py."""
    sizes = {n: (d / f"agent{n}.patch").stat().st_size
             for n in feats if (d / f"agent{n}.patch").exists()}
    empty = bool(sizes) and all(v == 0 for v in sizes.values())
    all_nonempty = len(sizes) == len(feats) and all(v > 0 for v in sizes.values())
    per_feat = {}
    tp = tf = 0
    hits = set()
    conflict = merge = None
    if e is not None:
        merge = e["merge"]["status"]
        conflict = merge == "conflicts"
        for fr in e.get("feature_results", []):
            o = fr.get("test_output") or ""
            per_feat[str(fr["feature_id"])] = {"passed": fr.get("passed"),
                                               "tests_passed": fr.get("tests_passed") or 0,
                                               "tests_failed": fr.get("tests_failed") or 0}
            tp += fr.get("tests_passed") or 0
            tf += fr.get("tests_failed") or 0
            hits |= {m for m in MARKS if m in o}
    imp = (tp == 0) and bool(hits) if e is not None else None
    unusable = None if e is None else bool(conflict or imp or empty)
    return {
        "patch_sizes": {str(k): v for k, v in sizes.items()},
        "every_agent_nonempty_patch": all_nonempty,
        "merge_status": merge,
        "merge_strategy": (e or {}).get("merge", {}).get("strategy"),
        "tests_per_feature": per_feat,
        "tests_passed_total": tp,
        "tests_failed_total": tf,
        "import_markers": sorted(hits),
        "unusable_components": {"merge_conflict": conflict, "import_fail": imp,
                                "empty_patch": empty},
        "merged_tree_unusable": unusable,
        "all_passed": (e or {}).get("all_passed"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deadline", default=None,
                    help="ISO local time; no NEW run starts after it")
    ap.add_argument("--only", default=None,
                    help="dry run: NAME:COND, run just that one and exit")
    a = ap.parse_args()
    deadline = dt.datetime.fromisoformat(a.deadline) if a.deadline else None

    import hashlib
    digest = hashlib.sha256(DRAW.read_bytes()).hexdigest()
    recorded = DIGEST.read_text().split()[0]
    if digest != recorded:
        log(f"FATAL draw digest mismatch {digest} != {recorded}")
        sys.exit(1)
    draw = json.loads(DRAW.read_text())["assignments"]
    METRICS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    log(f"runner start pid={os.getpid()} draw sha256={digest} entries={len(draw)} "
        f"deadline={deadline}")

    prog = read_progress()
    model = PRIMARY_MODEL
    for r in prog:
        if r.get("event") == "model_switch":
            model = r["to_model"]
    rl_exclusion_streak = 0
    infra_streak = 0

    jobs = [(e, c) for e in draw for c in ("c0", "c1", "c2")]
    if a.only:
        n_, c_ = a.only.split(":")
        jobs = [(e, c) for e, c in jobs if e["name"] == n_ and c == c_]

    pending_switch = None
    last_name = None
    for entry, cond in jobs:
        name, feats, size = entry["name"], entry["features"], entry["team_size"]

        if name != last_name and pending_switch:
            model = pending_switch
            append_progress({"event": "model_switch", "from_model": PRIMARY_MODEL,
                             "to_model": model, "effective_from_assignment": name,
                             "time": now(),
                             "reason": "two consecutive runs excluded for rate-limit errors after backoff"})
            log(f"MODEL SWITCH -> {model} effective from {name}")
            pending_switch = None
        last_name = name

        prog = read_progress()
        mine = [r for r in prog if r.get("name") == name and r.get("condition") == cond]
        if any(r.get("status") in ("complete", "excluded_infrastructure") for r in mine):
            continue

        if STOPFILE.exists():
            log("stop file present; exiting between runs")
            return
        if deadline and dt.datetime.now() >= deadline:
            log(f"deadline {deadline} passed; exiting between runs (next would be {name}_{cond})")
            return

        while not docker_ok():
            log("docker not reachable; waiting 10 min (no run consumed)")
            time.sleep(600)

        started = [r for r in mine if r.get("status") == "started"]
        attempt = len(started) + 1
        if attempt > 1:
            prev_dir = run_dir(name, cond, feats)
            if (prev_dir / "result.json").exists() and not (prev_dir / "eval_n.json").exists():
                # Agent phase finished before the runner died: nothing to re-run.
                attempt -= 1
                log(f"{name}_{cond}: result.json from interrupted runner found; evaluating it")
                rc, out = 0, LOGS / f"{name}_{cond}.stdout.txt"
                t0 = [r for r in started][-1].get("start")
                goto_eval = True
            elif any(r.get("status") == "infra_failure" and r.get("attempt") == attempt - 1
                     for r in mine):
                # Attempt failed at infrastructure and was moved aside; the
                # runner died before the retry began. Just take the retry.
                move_aside(name, cond, feats, attempt - 1)
                goto_eval = False
            else:
                append_progress({"name": name, "condition": cond, "event": "interrupted",
                                 "attempt": attempt - 1, "time": now(),
                                 "note": "previous attempt started but never finished (harness/runner died)"})
                move_aside(name, cond, feats, attempt - 1)
                goto_eval = False
        else:
            goto_eval = False

        if attempt > 2:
            append_progress({"name": name, "condition": cond, "team_size": size, "features": feats,
                             "status": "excluded_infrastructure", "attempt": attempt - 1,
                             "reason": "two attempts interrupted", "time": now(),
                             "model": model})
            log(f"EXCLUDED {name}_{cond}: two interrupted attempts")
            continue

        while True:
            if not goto_eval:
                t0 = now()
                append_progress({"name": name, "condition": cond, "team_size": size,
                                 "features": feats, "status": "started", "attempt": attempt,
                                 "start": t0, "model": model})
                rc, out = launch(name, cond, feats, model)
            goto_eval = False
            d = run_dir(name, cond, feats)
            infra, reason, res = infra_verdict(d)
            n429 = count_rate_limits(out, d)
            timed_out = rc == 124
            if infra:
                rl = bool(RL_RE.search(reason or "")) or (n429 > 0 and "no result.json" in (reason or ""))
                log(f"INFRA FAILURE {name}_{cond} attempt {attempt}: rc={rc} {str(reason)[:400]}")
                append_progress({"name": name, "condition": cond, "team_size": size,
                                 "features": feats, "status": "infra_failure", "attempt": attempt,
                                 "start": t0, "end": now(), "model": model, "rc": rc,
                                 "reason": reason, "rate_limit_failure": rl,
                                 "n_429": n429, "run_dir": str(d)})
                infra_streak += 1
                if attempt == 1:
                    move_aside(name, cond, feats, 1)
                    attempt = 2
                    wait = 300 if (rl or n429) else 60
                    if infra_streak >= 4:
                        wait = 1800
                        log("4+ consecutive infrastructure failures: provider probably down, waiting 30 min")
                    log(f"retrying {name}_{cond} once after {wait}s")
                    time.sleep(wait)
                    continue
                append_progress({"name": name, "condition": cond, "team_size": size,
                                 "features": feats, "status": "excluded_infrastructure",
                                 "attempt": 2, "time": now(), "model": model,
                                 "reason": reason, "rate_limit_failure": rl, "run_dir": str(d)})
                log(f"EXCLUDED {name}_{cond} after two infrastructure failures")
                prev_rl = [r for r in read_progress()
                           if r.get("name") == name and r.get("condition") == cond
                           and r.get("status") == "infra_failure"]
                both_rl = all(r.get("rate_limit_failure") for r in prev_rl[-2:])
                rl_exclusion_streak = rl_exclusion_streak + 1 if both_rl else 0
                if rl_exclusion_streak >= 2 and model == PRIMARY_MODEL and pending_switch is None:
                    pending_switch = FALLBACK_MODEL
                    log("sustained rate limiting after backoff: fallback scheduled for next assignment")
                wait = 1800 if infra_streak >= 4 else 300 if (rl or n429) else 60
                time.sleep(wait)
                break

            infra_streak = 0
            rl_exclusion_streak = 0
            e, eval_err = evaluate(d)
            s = score(d, feats, e)
            m = METRICS / f"{run_tag(name, cond, feats)}.json"
            md = json.loads(m.read_text()) if m.exists() else {}
            rec = {
                "name": name, "condition": cond, "team_size": size, "features": feats,
                "status": "complete", "attempt": attempt, "start": t0, "end": now(),
                "model": (res or {}).get("model", model), "harness_rc": rc,
                "timed_out": timed_out,
                "agent_status": {k: v.get("status") for k, v in (res or {}).get("agents", {}).items()},
                "eval_error": eval_err,
                **s,
                "n_429": n429,
                "ssmp_agents_that_consulted": md.get("agents_that_consulted"),
                "ssmp_calls": md.get("ssmp_calls"),
                "ssmp_blocked_edits": md.get("blocked_edits"),
                "run_dir": str(d),
                "metrics_file": str(m) if m.exists() else None,
            }
            append_progress(rec)
            log(f"DONE {name}_{cond} attempt={attempt} rc={rc} n_429={n429} "
                f"(outcome recorded in progress.jsonl)")
            time.sleep(300 if n429 else 60)
            break

    log("draw exhausted" if not a.only else f"dry run {a.only} finished")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("interrupted")
    except Exception as exc:  # never die silently
        import traceback
        log("RUNNER CRASH: " + traceback.format_exc())
        raise
