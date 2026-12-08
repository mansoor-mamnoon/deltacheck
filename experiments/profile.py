"""Where does the time go? Profile warm re-checks per component (-Ddeltacheck.profile=true).

For each workload and mode, runs the whole sequence in one JVM (repeat times) and records the
DC_PROFILE line of every revision after the first, together with the parse/prepare/search split.
Output: results/profile.json (medians over repetitions).
"""

import argparse
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from benchmarks.historical import flash, mongo_vote, tidb
from experiments.mined_eval import sequences

MODES = ("full", "fresh_projected", "projected", "combined", "graph")
FIELDS = ("group_ms", "effect_ms", "guard_ms", "lookup_ms", "restrict_ms", "witness_other_ms",
          "invariant_ms", "store_ms", "gc_ms")


def run(mode, paths, classes, java_options=()):
    cmd = ["java", "-XX:+UseParallelGC", "-Xmx4g", "-Ddeltacheck.profile=true", *java_options,
           "-cp", f"{classes}:{ROOT / '.deps' / 'tla2tools.jar'}", "deltacheck.Sequence", mode, "-"]
    cmd += [str(p) for pair in paths for p in pair]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=3600).stdout
    sequence = [json.loads(r) for r in re.findall(r"^DC_SEQUENCE (.*)$", out, re.M)]
    profile = [json.loads(r) for r in re.findall(r"^DC_PROFILE (.*)$", out, re.M)]
    warm = list(zip(sequence, profile))[1:]
    totals = {field: sum(p[field] for _, p in warm) for field in FIELDS}
    for field in ("total_ms", "parse_ms", "prepare_ms", "search_ms", "evaluations"):
        totals[field] = sum(s[field] for s, _ in warm)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--largest-mined", type=int, default=5)
    parser.add_argument("--classes", type=Path, default=ROOT / ".build")
    args = parser.parse_args()
    cache = ROOT / ".deps" / "historical"
    workloads = {
        "mongo": mongo_vote(ROOT / ".work" / "profile" / "mongo", cache),
        "tidb": tidb(ROOT / ".work" / "profile" / "tidb", cache),
        "flash": flash(ROOT / ".work" / "profile" / "flash", cache),
    }
    mined = sorted(sequences(sorted((ROOT / ".work" / "mined").glob("*/manifest.json")), 250_000),
                   key=lambda item: -max(r["states"] for r in item[2]) * len(item[1]))
    for name, paths, _ in mined[:args.largest_mined]:
        workloads[name] = paths
    results = {}
    for name, paths in workloads.items():
        results[name] = {}
        for mode in MODES:
            samples = [run(mode, paths, args.classes) for _ in range(args.repeat)]
            results[name][mode] = {k: statistics.median(s[k] for s in samples) for k in samples[0]}
            print(name, mode, json.dumps(results[name][mode]), flush=True)
    out = ROOT / "results" / "profile.json"
    out.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main()
