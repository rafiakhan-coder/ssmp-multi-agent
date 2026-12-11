#!/bin/bash
# Launch (or resume) the C3 runner fully detached from the calling shell.
cd "$HOME/thesis" || exit 1
mkdir -p logs_c3
setsid nohup .venv/bin/python run_c3_arm.py >> logs_c3/runner.nohup 2>&1 < /dev/null &
echo $! > logs_c3/runner.pid
