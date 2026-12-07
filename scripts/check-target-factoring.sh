#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/setup.sh
root="$(pwd)"
mkdir -p .work/target-factoring
cp theory/target-model/* .work/target-factoring/
cd .work/target-factoring
python3 - "$root" <<'PY'
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
tool = ["java", "-Xmx1g", "-cp", str(root / ".deps" / "tla2tools.jar"), "tlc2.TLC",
        "-workers", "1", "-seed", "1234", "-fp", "0", "-checkpoint", "0", "-noGenerateSpecTE"]
for config, expected in (("TargetFactoring", 0), ("FilteredReuse", 12)):
    log = Path(f"{config}.log")
    with log.open("w") as out:
        result = subprocess.run(tool + ["-config", f"{config}.cfg", "TargetFactoring"],
                                stdout=out, stderr=subprocess.STDOUT, timeout=60)
    text = log.read_text()
    if result.returncode != expected:
        sys.exit(text)
    if expected:
        assert "FilteredReuseAlwaysSound is violated" in text
    else:
        assert "16384 distinct states found, 0 states left on queue" in text
    print(f"{config}: {'expected counterexample' if expected else '16,384 cases passed'}")
PY
