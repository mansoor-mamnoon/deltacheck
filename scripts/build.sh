#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/setup.sh
find verification -name '*.java' -print0 | xargs -0 javac -cp .deps/tla2tools.jar -d .build
