#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/smoke.sh
python3 tests/differential.py
mkdir -p results/raw
cp .work/validation/summary.json results/raw/correctness.json
./scripts/bounded-check.sh
python3 scripts/evidence.py
python3 experiments/run.py --repeat 9
python3 experiments/analyze.py
./scripts/render.sh
