#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/setup.sh
mkdir -p .work/bounded
cp theory/model/* .work/bounded/
python3 - <<'PY'
from pathlib import Path
import subprocess

root = Path.cwd()
folder = root / ".work" / "bounded"
for n in (2, 3):
    out = folder / f"Bound{n}.log"
    with out.open("w") as log:
        subprocess.run(["java", "-XX:+UseParallelGC", "-Xmx2g", "-cp", str(root / ".deps/tla2tools.jar"),
                        "tlc2.TLC", "-seed", "1234", "-fp", "0", "-workers", "1",
                        "-checkpoint", "0", "-noGenerateSpecTE", "-config", f"Bound{n}.cfg", "RepairCheck"],
                       cwd=folder, stdout=log, stderr=subprocess.STDOUT, timeout=180, check=True)
    for line in out.read_text().splitlines():
        if "distinct states" in line or "No error has been found" in line:
            print(line)
PY
