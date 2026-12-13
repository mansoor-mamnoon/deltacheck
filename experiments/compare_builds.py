"""Compare two DeltaCheck builds in alternating fresh JVMs. Run scripts/build.sh first."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.corpus import prepare
from benchmarks.historical import flash, mongo_vote, tidb

ENGINES = {"object": [], "compact": ["-Ddeltacheck.compact=true"],
           "interned": ["-Ddeltacheck.compact=true", "-Ddeltacheck.internedTables=true"]}
HISTORY = {"mongo": mongo_vote, "flash": flash, "tidb": tidb}
JAR = ROOT / ".deps/tla2tools.jar"


def build(rev, folder):
    files = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", rev, "verification"],
                                    cwd=ROOT, text=True).splitlines()
    sources = []
    for name in files:
        if name.endswith(".java"):
            source = folder / Path(name).name
            source.write_bytes(subprocess.check_output(["git", "show", f"{rev}:{name}"], cwd=ROOT))
            sources.append(source)
    subprocess.run(["javac", "-cp", JAR, "-d", folder, *sources], check=True)


def run(classes, paths, engine, mode):
    cmd = ["java", "-XX:+UseParallelGC", "-Xmx3g", *ENGINES[engine], "-cp", f"{classes}:{JAR}",
           "deltacheck.Sequence", mode, "-", *(path for pair in paths for path in pair)]
    if sys.platform == "darwin":
        cmd = ["/usr/bin/time", "-l", *cmd]
    start = time.monotonic()
    result = subprocess.run(cmd, capture_output=True, text=True)
    wall = time.monotonic() - start
    rows = [json.loads(line) for line in re.findall("^DC_SEQUENCE (.*)$", result.stdout, re.M)]
    if result.returncode or len(rows) != len(paths):
        raise RuntimeError(result.stdout[-2000:] + result.stderr[-2000:])
    rss = re.search(r"(\d+)\s+maximum resident set size", result.stderr)
    return dict(wall_s=wall, search_s=sum(r["search_ms"] for r in rows) / 1000,
                rss_mib=int(rss[1]) / 2**20 if rss else None, rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="9952fa7069fa")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--case", action="append")
    parser.add_argument("--engine", choices=ENGINES, action="append")
    parser.add_argument("--mode", default="auto")
    parser.add_argument("--output", type=Path, default=ROOT / ".work/perf/paired.jsonl")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch, args.output.open("x") as out:
        root = Path(scratch)
        build(args.base, root)
        cases = prepare(root)
        for case in args.case or ["ring-5", "twophase-5", "ab-4"]:
            if case in HISTORY:
                cases[case] = HISTORY[case](root / case, ROOT / ".deps/historical")
            for engine in args.engine or ENGINES:
                runs = {"base": [], "current": []}
                expected = None
                for i in range(args.repeat):
                    order = [("base", root), ("current", ROOT / ".build")]
                    for name, classes in order[::-1] if i % 2 else order:
                        sample = run(classes, cases[case], engine, args.mode)
                        check = [(r["states"], r["violations"], r["trace_length"], r.get("edges"))
                                 for r in sample["rows"]]
                        if expected is not None and check != expected:
                            raise ValueError(f"{case}/{engine} mismatch: {check} vs {expected}")
                        expected = check
                        runs[name].append(sample)
                        print(json.dumps(dict(case=case, engine=engine, mode=args.mode, build=name,
                                              base=args.base, trial=i, **sample)), file=out, flush=True)
                print(case, engine, args.mode, end="")
                for metric in ["wall_s", "search_s", "rss_mib"]:
                    if sample[metric] is not None:
                        before, after = [median(r[metric] for r in samples) for samples in runs.values()]
                        print(f"  {metric} {before:.3f} -> {after:.3f}", end="")
                print(flush=True)


if __name__ == "__main__":
    main()
