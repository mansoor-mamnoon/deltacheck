#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/build.sh
mkdir -p .work
python3 tests/oracle.py specs/generated/fixture/Fixture.tla specs/generated/fixture/Fixture.cfg
