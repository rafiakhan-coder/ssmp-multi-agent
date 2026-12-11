# SSMP: Structured Shared-Memory Protocol for Multi-Agent Coding

Code accompanying the paper "A Structured Shared-Memory Protocol for Mitigating Coordination Failures in Multi-Agent Code Generation" (Rafia Fatima Khan and Atif Hussain Waraich, Department of Computer Science, University of Engineering and Technology, Lahore).

CooperBench (Khatua et al., 2026) shows that two coding agents
working on the same repository succeed noticeably less often than a single
agent, and that a free-form chat channel does not close the gap. **SSMP**
replaces free-form chat with four typed memory components and tests whether
*enforcing* their use changes outcomes.

| Component | Records | Targets |
|---|---|---|
| Decision Log | design decisions | expectation failures |
| File Registry | file / line-range ownership | work overlap |
| Contract Board | promises with a reference to a real artifact | commitment failures |
| State Tracker | ground truth read from disk | unverifiable claims |

The agent sees these as five shell commands (`ssmp read | status | decide | claim | promise`).
The harness intercepts them host-side, so they never reach the container.

## Conditions

Selected with the `SSMP_MODE` environment variable:

| Mode | Condition | Meaning |
|---|---|---|
| `off` | C0 | baseline, no memory |
| `available` | C1 | memory exists, use is optional |
| `enforced` | C2 | memory exists and the **enforcement gate** blocks edits made without consulting it, and writes to files another agent owns |
| `full` | C3 | full enforcement: the gate requires use of all four components (Decision Log, File Registry, Contract Board, State Tracker); see `ssmp/ssmp_c3.yaml` |

C1 vs C2 isolates *enforcement* from mere *availability*.

## Layout

| Path | Contents |
|---|---|
| `ssmp/ssmp.py` | the protocol: four memory components and the enforcement gate |
| `ssmp/install_ssmp.py` | patches an installed CooperBench to load SSMP (backs up every file it touches; `--uninstall` reverts) |
| `ssmp/ssmp_c*.yaml` | agent configs per condition |
| `ssmp/test_*.py` | integration tests, no API calls |
| `run_condition.sh`, `run_assignment.sh`, `run_c3_arm.py`, `run_scaling_arm.py` | run harness |
| `coopmetrics.py`, `modules.py`, `score_assignment.py`, `replay_gate*.py`, `analyse*.py`, ... | metrics and analysis |
| `coding*/` | analysis scripts for the blind failure-coding study (keys and coded data are not included) |
| `subset_*.json` | task / feature-pair subsets |

## Running

Requires Python 3, Docker, and CooperBench 0.0.29 installed in a virtualenv.

```bash
cd ssmp
python3 install_ssmp.py          # patch CooperBench
python3 test_integration.py      # free, no model calls

cd ..
SSMP_MODE=off       ./run_condition.sh c0 coop subset_pilot.json
SSMP_MODE=available ./run_condition.sh c1 coop subset_pilot.json ssmp/ssmp_c1.yaml
SSMP_MODE=enforced  ./run_condition.sh c2 coop subset_pilot.json ssmp/ssmp_c2.yaml

# C3 runs the 17 drawn assignments unattended; it takes no arguments and sets
# SSMP_MODE=full itself. It expects the repository checked out at ~/thesis.
python3 run_c3_arm.py            # or ./launch_c3_arm.sh to run detached
```

Model access is configured through your own provider credentials in the
environment (the experiments used Gemini 2.5 Flash via Vertex AI). No keys are
stored in this repository.

## Reproducing the experiments

Needed to re-run an arm:
- CooperBench 0.0.29 and its dataset, installed separately (not redistributed here).
- The SSMP patch (`ssmp/install_ssmp.py`) and the per-condition configs in `ssmp/`.
- The drawn assignment, `draw_primary_t1559_seed42.json`, and the `subset_*.json` files.
- Provider credentials in your own environment. The runs used Gemini 2.5 Flash (`vertex_ai/gemini-2.5-flash`, location `global`) on Vertex AI, run on Google Cloud free-trial credit. The scaling-arm runner declares a `gemini-2.5-flash-lite` fallback, but it was not used in any reported run.

Analysis scripts write their outputs to a local `results/` folder (git-ignored).

Run records (logs and per-run metrics) and the coded data are available from the
corresponding author on reasonable request.

## What is not included

Run logs, per-run metrics, the CooperBench dataset, blinded coding keys and
sheets, and the written reports. These are large or contain study material
that is not part of the code.

## Citation

If you use this code, please cite: R. F. Khan and A. H. Waraich, "A Structured Shared-Memory Protocol for Mitigating Coordination Failures in Multi-Agent Code Generation", manuscript under review, 2026.

## License

MIT, see `LICENSE`.
