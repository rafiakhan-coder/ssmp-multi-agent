#!/bin/bash
# Launch (or resume) the scaling-arm runner fully detached from the calling shell.
cd "$HOME/thesis" || exit 1
setsid nohup .venv/bin/python run_scaling_arm.py --deadline 2026-10-01T07:00:00 \
  >> scaling_arm.nohup 2>&1 < /dev/null &
echo $! > scaling_arm.pid
