#!/bin/bash
A=$1
[ -z "$A" ] && { echo "istemal: ./run_assignment.sh a02"; exit 1; }
cd "$HOME/thesis" || exit 1
[ -f "subset_${A}.json" ] || { echo "subset_${A}.json nahi mili"; exit 1; }
SSMP=$(python3 -c "import cooperbench.agents.mini_swe_agent_v2 as m,pathlib;print(pathlib.Path(m.__file__).parent/'ssmp.py')")
SZ=$(stat -c%s "$SSMP"); docker ps >/dev/null 2>&1 && DOK=1 || DOK=0
echo "ssmp.py : $SZ bytes | docker : $DOK"
if [ "$SZ" -lt 40000 ] || [ "$DOK" -eq 0 ]; then echo ">>> STOP. Kuch nahi chalaya gaya."; exit 1; fi
for cond in c0 c1 c2; do
  case $cond in
    c0) MODE=off;       CFG="" ;;
    c1) MODE=available; CFG="$HOME/thesis/ssmp/ssmp_c1.yaml" ;;
    c2) MODE=enforced;  CFG="$HOME/thesis/ssmp/ssmp_c2.yaml" ;;
  esac
  echo ""; echo "########## ${A} ${cond} ##########"
  MODEL="vertex_ai/gemini-2.5-flash" SSMP_MODE=$MODE \
    ./run_condition.sh ${A}_${cond} coop subset_${A}.json $CFG
done
echo ""; echo "########## SCORECARD ##########"
python3 score_assignment.py "$A"
