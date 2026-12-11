#!/bin/bash
# Usage: ./run_condition.sh <run_name> <setting>
NAME=$1
SETTING=$2
MODEL="anthropic/claude-haiku-4-5-20251001"
AGENT="mini_swe_agent_v2"
REPO="pallets_jinja_task"

python3 -c "
import json
for p in json.load(open('subset_test.json')):
    print(p['task'], f\"{p['features'][0]},{p['features'][1]}\")
" | while read TASK FEATS; do
  echo \"=== \$NAME | task \$TASK | features \$FEATS ===\"
  cooperbench run -n \"\$NAME\" -a \$AGENT -m \$MODEL -r \$REPO \
    -t \$TASK -f \$FEATS --setting \$SETTING \
    --backend docker -c 1 --eval-concurrency 1
done
