#!/usr/bin/env bash
# The leaderboard's Codex baselines: gpt-6.2-sol and gpt-6.2-astra at reasoning effort low, medium and xhigh
# on the full test set, with the settings used for the "Example: Codex ..." rows.
#   bash examples/run_baselines.sh            # both models, one after the other
#   bash examples/run_baselines.sh sol        # one model (we ran sol and astra at the same time)
# Each run ends in runs/codex-<model>-<effort>/answers.jsonl, checked and ready to submit.
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
export PYTHONIOENCODING=utf-8
for m in ${*:-sol astra}; do
  for e in low medium xhigh; do
    run="codex-$m-$e"
    for pass in 1 2; do  # the second pass re-runs items that still have no usable answer
      "$PY" examples/run_codex.py --split test --run "$run" --model "gpt-6.2-$m" --effort "$e" \
        --workers 8 --max-workers 24 --timeout 1800
    done
    "$PY" harness/check_answers.py --split test --answers "runs/$run/answers.jsonl" --ask-logs "runs/$run/ask"
  done
done
