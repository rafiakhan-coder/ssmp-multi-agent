#!/bin/bash
NAME=$1
SETTING=$2
SUBSET=${3:-subset_24.json}
AGENT_CONFIG=${4:-}
PAIR_TIMEOUT=${PAIR_TIMEOUT:-3600}

MODEL="${MODEL:-anthropic/claude-haiku-4-5-20251001}"
AGENT="mini_swe_agent_v2"
REPO="pallets_jinja_task"

export SSMP_METRICS_DIR="$HOME/thesis/ssmp_metrics"

python3 -c "
import json,sys
for p in json.load(open(sys.argv[1])):
    print(p['task'], ','.join(str(x) for x in p['features']))
" "$SUBSET" | while read TASK FEATS; do
  echo "=== $NAME | task $TASK | features $FEATS ==="
  export SSMP_RUN_TAG="${NAME}_${TASK}_${FEATS//,/_}"
  timeout --foreground "$PAIR_TIMEOUT" \
    cooperbench run -n "$NAME" -a "$AGENT" -m "$MODEL" -r "$REPO" \
      -t "$TASK" -f "$FEATS" --setting "$SETTING" \
      --backend docker -c 1 --eval-concurrency 1 \
      ${AGENT_CONFIG:+--agent-config "$AGENT_CONFIG"}
  RC=$?
  [ $RC -eq 124 ] && echo ">>> TIMED OUT after ${PAIR_TIMEOUT}s -- moving on"
  docker rm -f $(docker ps -q --filter "name=minisweagent") 2>/dev/null
done
