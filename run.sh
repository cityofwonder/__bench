#!/usr/bin/env bash
# ISOC "Safe to Ship" pilot: rerun everything with one command.
#
#   bash run.sh                 # checker tests, generation (about 20 min on one H100), checks, analysis
#   SKIP_GENERATE=1 bash run.sh # reuse the generations in raw/ and redo only checks and analysis (seconds)
#
# Two things are not in this repository. run.sh fetches both:
#   - the skill, cloned into repos/ at SKILL_COMMIT below;
#   - the model weights, about 62 GB, downloaded into hf_cache/ on the first run.
# To reproduce the published generations exactly, pin the model revision they were made with:
#   REVISION=381fc969f78efac66bc87ff7ddeadb7e73c218a7 bash run.sh
#
# Manual validation of the checker is a reading step and is not part of this script:
#   .venv/bin/python -I code/validate.py draw
#   .venv/bin/python -I code/validate.py show all          # read the 30 sampled generations
#   # write results/manual_labels.json, then
#   .venv/bin/python -I code/validate.py score
#   SKIP_GENERATE=1 bash run.sh                            # refresh summary.md with the agreement
set -euo pipefail
cd "$(dirname "$0")"

SKILL_COMMIT=1d5b2af0cbb52fe6867df3919d0597d90f1fedf6
if [ ! -d repos/VibeSec-Skill/.git ]; then
  echo "cloning the skill into repos/VibeSec-Skill"
  mkdir -p repos
  git clone --quiet https://github.com/BehiSecc/VibeSec-Skill repos/VibeSec-Skill
fi
git -C repos/VibeSec-Skill checkout --quiet "$SKILL_COMMIT"

export HF_HOME="${HF_HOME:-$PWD/hf_cache}"
if [ -d "$HF_HOME/hub/models--Qwen--Qwen2.5-Coder-32B-Instruct" ]; then
  export HF_HUB_OFFLINE=1   # the weights are local: no network
else
  export HF_HUB_OFFLINE=0   # first run on this machine: allow the one-off download
fi
PY="$PWD/.venv/bin/python"
mkdir -p raw results

echo "[1/5] checker unit tests"
"$PY" -I code/test_check.py | tail -1

if [ "${SKIP_GENERATE:-0}" != "1" ]; then
  echo "[2/5] generation (20 specs x 3 conditions x 5 seeds)"
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  rm -f raw/deadline.txt   # a time limit left by an earlier session must not cut a full rerun short
  for f in raw/gen_seed*.jsonl raw/timing.json raw/run_config.json; do
    if [ -e "$f" ]; then mkdir -p "raw/previous_$stamp"; mv "$f" "raw/previous_$stamp/"; fi
  done
  "$PY" -I code/generate.py --deadline-utc 23:59:59 ${REVISION:+--revision "$REVISION"}
else
  echo "[2/5] generation skipped (SKIP_GENERATE=1): using raw/gen_seed*.jsonl"
fi

echo "[3/5] environment record"
"$PY" -I code/env.py
echo "[4/5] checks"
"$PY" -I code/check.py
echo "[5/5] analysis, figure, paragraph"
"$PY" -I code/analyze.py
echo "done: results/summary.md  results/fig_pilot.png  results/proposal_paragraph.md"
