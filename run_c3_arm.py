#!/usr/bin/env python3
"""run_c3_arm.py - unattended runner for condition C3 (SSMP_MODE=full).

Adapted from run_scaling_arm.py. Runs the 17 frozen primary-arm assignments
(draw_primary_t1559_seed42.json, a01..a17, recorded order) once each under C3,
with the primary arm's harness invocation (run_condition.sh) plus:
  --log-dir logs_c3, SSMP_METRICS_DIR=ssmp_metrics_c3, SSMP_MODE=full.
The harness's own eval.json is kept as the evaluation, exactly as in the
primary arm. logs/ and ssmp_metrics/ (frozen) are never written.

Refuses to start unless the assignment digest and the installed ssmp.py and
ssmp_c3.yaml match the recorded hashes (when the hash file is present).

Resumable: every assignment with a terminal line in logs_c3/progress.jsonl
("complete" or "excluded_infrastructure") is skipped. A "started" line with no
terminal line means the runner died mid-run; that attempt is treated as an
infrastructure failure (preserved, re-executed once) unless it had already
produced result.json + eval.json, in which case it is recorded as complete.

Infrastructure failure: no result.json, or any agent with status "Error".
Re-executed ONCE; the failed attempt is preserved as logs_c3/<name>_c3_attempt1/.
Stop rule: three consecutive failed attempts with the same reason -> stop.

Model: vertex_ai/gemini-2.5-flash only. No fallback. Model-call retries are
the harness's own (tenacity, 4 s exponential, up to 10 attempts, unchanged
from C1/C2); every "Retrying ..." line is counted per run.
"""

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

H = Path.home() / "thesis"
DRAW = H / "draw_primary_t1559_seed42.json"
DRAW_SHA = "cc8149c8229d0335c7edea74f0155e5346761851603f18f19b2b39dc442791eb"
CONFIG_SHA_FILE = H / "results" / "C3_config.sha256"
LOGS = H / "logs_c3"
METRICS = H / "ssmp_metrics_c3"
PROGRESS = LOGS / "progress.jsonl"
LOG = LOGS / "runner.log"
STOPFILE = LOGS / "STOP"
CB = str(H / ".venv" / "bin" / "cooperbench")
CFG = str(H / "ssmp" / "ssmp_c3.yaml")

MODEL = "vertex_ai/gemini-2.5-flash"
PAIR_TIMEOUT = 3600
TASK = 1559
REPO = "pallets_jinja_task"
COND = "c3"

RETRY_RE = re.compile(r"Retrying \S+ in [\d.]+ seconds as it raised (\w+)")
RL_RE = re.compile(r"RESOURCE_EXHAUSTED|RateLimitError|\"code\":\s*429|Error code: 429")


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
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def run_dir(name, feats):
    return LOGS / f"{name}_{COND}" / "coop" / REPO / str(TASK) / ("f" + "_f".join(map(str, feats)))


def run_tag(name, feats):
    return f"{name}_{COND}_{TASK}_" + "_".join(map(str, feats))


def verify_fixed_files():
    order = json.loads(DRAW.read_text())["drawn_order"]
    d = hashlib.sha256(json.dumps(order, separators=(",", ":")).encode()).hexdigest()
    if d != DRAW_SHA:
        return f"assignment digest mismatch {d}"
    if not CONFIG_SHA_FILE.exists():
        print(f"note: {CONFIG_SHA_FILE.name} not found; skipping file-hash check")
    else:
        for line in CONFIG_SHA_FILE.read_text().splitlines():
            want, rel = line.split(None, 1)
            p = (CONFIG_SHA_FILE.parent / rel).resolve()
            got = hashlib.sha256(p.read_bytes()).hexdigest()
            if got != want:
                return f"hash mismatch for {p}: {got} != {want}"
    for i, feats in enumerate(order, 1):
        s = json.loads((H / f"subset_a{i:02d}.json").read_text())[0]["features"]
        if sorted(s) != sorted(feats):
            return f"subset_a{i:02d}.json does not match drawn_order"
    return None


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


def preserve_attempt1(name, feats):
    """Keep the failed first attempt under an _attempt1 suffix."""
    src = LOGS / f"{name}_{COND}"
    if src.exists():
        dst = LOGS / f"{name}_{COND}_attempt1"
        if dst.exists():
            dst = LOGS / f"{name}_{COND}_attempt1_{dt.datetime.now():%Y%m%dT%H%M%S}"
        shutil.move(str(src), str(dst))
        log(f"preserved failed attempt 1 as {dst}")
    m = METRICS / f"{run_tag(name, feats)}.json"
    if m.exists():
        shutil.move(str(m), str(METRICS / f"{run_tag(name, feats)}_attempt1.json"))
    out = LOGS / f"{name}_{COND}.stdout.txt"
    if out.exists():
        shutil.move(str(out), str(LOGS / f"{name}_{COND}_attempt1.stdout.txt"))


def launch(name, feats):
    env = dict(os.environ)
    env.update({
        "MODEL": MODEL,
        "SSMP_MODE": "full",
        "SSMP_METRICS_DIR": str(METRICS),
        "SSMP_RUN_TAG": run_tag(name, feats),
        "VERTEXAI_LOCATION": "global",
        "PATH": str(H / ".venv" / "bin") + ":" + os.environ.get("PATH", ""),
        "VIRTUAL_ENV": str(H / ".venv"),
    })
    cmd = ["timeout", "-k", "120", str(PAIR_TIMEOUT),
           CB, "run", "-n", f"{name}_{COND}", "-a", "mini_swe_agent_v2", "-m", MODEL,
           "-r", REPO, "-t", str(TASK), "-f", ",".join(map(str, feats)),
           "--setting", "coop", "--backend", "docker", "-c", "1", "--eval-concurrency", "1",
           "--agent-config", CFG, "--log-dir", str(LOGS)]
    out = LOGS / f"{name}_{COND}.stdout.txt"
    log(f"LAUNCH {name}_{COND} feats={feats}")
    with open(out, "a") as fh:
        fh.write(f"\n===== {now()} launch =====\n{' '.join(cmd)}\n")
        fh.flush()
        rc = subprocess.run(cmd, cwd=str(H), env=env, stdout=fh, stderr=subprocess.STDOUT).returncode
    cleanup_containers()
    return rc, out


def retries_in(out):
    try:
        kinds = RETRY_RE.findall(out.read_text(errors="replace"))
    except Exception:
        return 0, 0
    return len(kinds), sum(1 for k in kinds if "RateLimit" in k)


def infra_verdict(d):
    rf = d / "result.json"
    if not rf.exists():
        return "no result.json produced", None
    try:
        res = json.loads(rf.read_text())
    except Exception as exc:
        return f"unreadable result.json: {exc}", None
    errs = {a: v.get("error") for a, v in res.get("agents", {}).items() if v.get("status") == "Error"}
    if errs:
        return "agent Error status: " + json.dumps(errs)[:1500], res
    return None, res


def reason_key(reason):
    """Coarse reason class, for the three-in-a-row stop rule."""
    r = reason or ""
    if RL_RE.search(r):
        return "rate_limit"
    if "no result.json" in r:
        return "no_result"
    m = re.search(r"(\w+Error|\w+Exception)", r)
    return m.group(1) if m else r[:60]


def complete_record(name, feats, attempt, t0, rc, out, res):
    d = run_dir(name, feats)
    ev = d / "eval.json"
    e = json.loads(ev.read_text()) if ev.exists() else None
    m = METRICS / f"{run_tag(name, feats)}.json"
    md = json.loads(m.read_text()) if m.exists() else {}
    n_retry, n_rl = retries_in(out)
    return {
        "name": name, "condition": COND, "features": feats, "status": "complete",
        "attempt": attempt, "start": t0, "end": now(), "exit_status": rc,
        "timed_out": rc == 124, "model": (res or {}).get("model", MODEL),
        "agent_status": {k: v.get("status") for k, v in (res or {}).get("agents", {}).items()},
        "eval_present": e is not None, "eval_error": (e or {}).get("error"),
        "merge_status": (e or {}).get("merge", {}).get("status"),
        "model_retries": n_retry, "rate_limit_retries": n_rl,
        "ssmp_calls": md.get("ssmp_calls"), "blocked_edits": md.get("blocked_edits"),
        "loop_guard_escalations": md.get("loop_guard_escalations"),
        "metrics_file": str(m) if m.exists() else None, "run_dir": str(d), "error": None,
    }


def main():
    LOGS.mkdir(parents=True, exist_ok=True)
    METRICS.mkdir(parents=True, exist_ok=True)
    bad = verify_fixed_files()
    if bad:
        log(f"FATAL: {bad}. Nothing run.")
        append_progress({"event": "fatal", "time": now(), "error": bad})
        sys.exit(1)
    order = json.loads(DRAW.read_text())["drawn_order"]
    log(f"runner start pid={os.getpid()} model={MODEL} assignments={len(order)}")
    append_progress({"event": "runner_start", "pid": os.getpid(), "time": now(), "model": MODEL})

    fail_streak = []  # reason keys of consecutive failed attempts
    for i, feats in enumerate(order, 1):
        name = f"a{i:02d}"
        mine = [r for r in read_progress() if r.get("name") == name]
        if any(r.get("status") in ("complete", "excluded_infrastructure") for r in mine):
            continue
        if STOPFILE.exists():
            log("STOP file present; exiting between runs")
            return

        attempt = 1 + sum(1 for r in mine if r.get("status") == "infra_failure")
        dangling = [r for r in mine if r.get("status") == "started"]
        n_terminal_attempts = sum(1 for r in mine if r.get("status") == "infra_failure")
        if len(dangling) > n_terminal_attempts:
            # Runner died during an attempt.
            d = run_dir(name, feats)
            out = LOGS / f"{name}_{COND}.stdout.txt"
            reason, res = infra_verdict(d)
            if reason is None and (d / "eval.json").exists():
                log(f"{name}: interrupted attempt had finished; recording it")
                append_progress(complete_record(name, feats, attempt, dangling[-1].get("start"), 0, out, res))
                continue
            append_progress({"name": name, "condition": COND, "features": feats,
                             "status": "infra_failure", "attempt": attempt,
                             "start": dangling[-1].get("start"), "end": now(),
                             "error": "runner interrupted mid-run (machine or process stopped)",
                             "reason_key": "interrupted"})
            attempt += 1
            if attempt == 2:
                preserve_attempt1(name, feats)

        if attempt > 2:
            append_progress({"name": name, "condition": COND, "features": feats,
                             "status": "excluded_infrastructure", "time": now(),
                             "error": "two failed attempts"})
            log(f"EXCLUDED {name}: two failed attempts")
            continue

        while True:
            while not docker_ok():
                log("docker not reachable; waiting 10 min (no run consumed)")
                time.sleep(600)
            t0 = now()
            append_progress({"name": name, "condition": COND, "features": feats,
                             "status": "started", "attempt": attempt, "start": t0, "model": MODEL})
            rc, out = launch(name, feats)
            d = run_dir(name, feats)
            reason, res = infra_verdict(d)
            if reason is None:
                rec = complete_record(name, feats, attempt, t0, rc, out, res)
                append_progress(rec)
                fail_streak = []
                log(f"DONE {name} attempt={attempt} rc={rc} merge={rec['merge_status']} "
                    f"agents={rec['agent_status']} retries={rec['model_retries']}")
                time.sleep(60)
                break

            n_retry, n_rl = retries_in(out)
            key = reason_key(reason)
            append_progress({"name": name, "condition": COND, "features": feats,
                             "status": "infra_failure", "attempt": attempt, "start": t0,
                             "end": now(), "exit_status": rc, "error": reason, "reason_key": key,
                             "model_retries": n_retry, "rate_limit_retries": n_rl})
            log(f"INFRA FAILURE {name} attempt {attempt}: rc={rc} {reason[:300]}")
            fail_streak.append(key)
            if len(fail_streak) >= 3 and len(set(fail_streak[-3:])) == 1:
                append_progress({"event": "stopped_repeated_failure", "time": now(),
                                 "reason_key": key, "last_error": reason[:1500],
                                 "next_unrun": name})
                log(f"STOP: three consecutive failures with reason '{key}'. Remaining runs left unrun.")
                return
            if attempt == 1:
                preserve_attempt1(name, feats)
                attempt = 2
                time.sleep(300 if key == "rate_limit" else 60)
                continue
            append_progress({"name": name, "condition": COND, "features": feats,
                             "status": "excluded_infrastructure", "time": now(),
                             "error": reason[:1500]})
            log(f"EXCLUDED {name} after two infrastructure failures")
            time.sleep(300 if key == "rate_limit" else 60)
            break

    append_progress({"event": "runner_finished", "time": now()})
    log("all assignments processed")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        log("RUNNER CRASH: " + traceback.format_exc())
        raise
