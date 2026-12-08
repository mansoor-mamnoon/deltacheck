#!/usr/bin/env bash
# Final timing campaign split over two machines. Usage: ./scripts/split-run.sh A|B
#
#   A: mined timing shard 0/2, MongoDB and FLASH histories, component profile
#   B: mined timing shard 1/2, TiDB history
#
# Each workload is timed entirely on one machine, so every paired ratio compares runs
# on the same hardware. Results land in results/split/<role>/ together with the
# machine's hardware description; ./scripts/merge-split.sh combines both roles.
# Requirements: macOS or Linux, JDK 17+ (java on PATH), Python 3.10+, curl.
# For clean timings: plug in power, quit other apps, and leave the machine alone.
set -euo pipefail
cd "$(dirname "$0")/.."
role=${1:?usage: $0 A|B}
case "$role" in A) shard=0 ;; B) shard=1 ;; *) echo "role must be A or B" >&2; exit 2 ;; esac

./scripts/build.sh
mkdir -p .work
if [[ ! -d .work/mined ]]; then tar -xzf results/mined/inputs.tar.gz -C .work; fi

out=results/split/$role
mkdir -p "$out/mined" "$out/historical"
python3 - "$role" > "$out/machine.json" <<'EOF'
import json, sys
sys.path[:0] = ["experiments", "tests", "."]
from mined_eval import machine_info
print(json.dumps(machine_info(sys.argv[1]), indent=2))
EOF
log=$out/progress.log
echo "role $role start $(date)" >> "$log"

# caffeinate keeps a Mac awake; elsewhere run directly.
awake=(); if command -v caffeinate > /dev/null; then awake=(caffeinate -i); fi

work=.work/mined-eval-$role
"${awake[@]}" python3 experiments/mined_eval.py --timing-only --repeat 5 --shard "$shard/2" \
    --machine "$role" --work "$work" --correctness results/mined/correctness.json
cp "$work/timings-$shard.jsonl" "$work/timing-manifest-$shard.json" "$out/mined/"
echo "mined done $(date)" >> "$log"

history() {
    local model=$1 repeat=$2 dir=.work/historical/$1-split-$role
    "${awake[@]}" python3 experiments/replay_history.py --model "$model" --repeat "$repeat" --work "$dir"
    mkdir -p "$out/historical/$model"
    cp "$dir/correctness.json" "$dir/timings.jsonl" "$out/historical/$model/"
    (cd experiments && python3 summarize_history.py "../$dir" --repeat "$repeat") > "$out/historical/$model/summary.json"
    echo "$model done $(date)" >> "$log"
}
if [[ "$role" == A ]]; then
    history mongo 7
    history flash 7
    "${awake[@]}" python3 experiments/profile.py --repeat 5
    echo "profile done $(date)" >> "$log"
else
    history tidb 5
fi
echo "role $role DONE $(date)" >> "$log"
