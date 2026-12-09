#!/usr/bin/env bash
# Combine results/split/A and results/split/B into the archived results and regenerate tables.
set -euo pipefail
cd "$(dirname "$0")/.."
for role in A B; do
    [[ -f results/split/$role/progress.log ]] && grep -q DONE "results/split/$role/progress.log" \
        || { echo "role $role has not finished" >&2; exit 1; }
done
python3 - <<'EOF'
import json
a, b = (json.load(open(f"results/split/{r}/machine.json")) for r in "AB")
# Two machines may differ; the paper reports both. Paired ratios never cross machines.
for m in (a, b):
    print(m["label"], m["model"], m["cpu"], int(m["memory_bytes"]) // 2**30, "GiB", m["java"], m.get("commit"))
# Both machines must time the same checker; mined_eval also records a digest of its sources.
import glob
digests = {json.dumps(json.load(open(f))["checker"]) for f in glob.glob("results/split/*/mined/timing-manifest-*.json")}
if len(digests) != 1:
    raise SystemExit(f"Machines timed different checker sources: {sorted(digests)}")
EOF
merged=.work/mined-merged
rm -rf "$merged" && mkdir -p "$merged"
cp results/split/*/mined/* "$merged/"
cp .work/mined-eval/correctness*.json "$merged/" 2> /dev/null || true
# Keep repetitions 0..REPEATS-1 of every workload on both machines (the same rule for all).
REPEATS=${REPEATS:-3}
python3 - "$merged" "$REPEATS" <<'EOF2'
import json, pathlib, sys
merged, keep = pathlib.Path(sys.argv[1]), int(sys.argv[2])
for path in merged.glob("timings-*.jsonl"):
    rows = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    kept = [r for r in rows if r["repeat"] < keep]
    path.write_text("".join(json.dumps(r) + "\n" for r in kept))
    print(path.name, len(rows), "->", len(kept), "rows")
EOF2
for role in A B; do
    for dir in results/split/$role/historical/*/; do
        model=$(basename "$dir")
        mkdir -p "results/historical/$model"
        cp "$dir"/* "results/historical/$model/"
        python3 -c "import json;m=json.load(open('results/split/$role/machine.json'));json.dump(m,open('results/historical/$model/machine.json','w'),indent=2)"
    done
done
python3 experiments/summarize_mined.py --work "$merged"
cp "$merged"/timings-*.jsonl "$merged"/timing-manifest-*.json results/mined/
python3 experiments/plot_mined.py
python3 experiments/paper_tables.py
