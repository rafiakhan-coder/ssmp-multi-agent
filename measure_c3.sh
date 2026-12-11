#!/bin/bash
# Phase 4 for C3: every measurement script, output to results/C3_measure/<script>.txt.
# Read-only on logs/, ssmp_metrics/, logs_c3/, ssmp_metrics_c3/.
cd "$HOME/thesis" || exit 1
O=results/C3_measure; mkdir -p $O
S=$(mktemp -d); export SSMP_METRICS_DIR=$S   # no store flush can reach a real metrics dir
P=.venv/bin/python
$P modules.py --c3              > $O/modules.py--c3.txt 2>&1
$P replay_gate.py --c3          > $O/replay_gate.py--c3.txt 2>&1
$P coopmetrics.py --c3          > $O/coopmetrics.py--c3.txt 2>&1
$P score_assignment.py all --c3 > $O/score_assignment.py--c3.txt 2>&1
$P analyse_c3.py                > $O/analyse_c3.py.txt 2>&1
ls -la $O; ls $S
