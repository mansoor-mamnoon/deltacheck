"""Run one JVM per sequence, randomizing method order within workload/repetition."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import random
import re
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from differential import CLASSPATH, MODES, prepare

SEED = 842162
TIMEOUT_SECONDS = int(os.environ.get("DELTACHECK_TIMEOUT", "900"))
LOG_LIMIT = 8 * 1024 * 1024
DISK_BUDGET = 2 * 1024**3


def performance(mode, paths, destination, java_options=()):
    timer = ["/usr/bin/time", "-lp" if platform.system() == "Darwin" else "-v"]
    cmd = timer + ["java", "-XX:+UseParallelGC", "-Xms128m", "-Xmx2g", *java_options, "-cp", CLASSPATH,
                   "deltacheck.Sequence", mode, "-"]
    cmd.extend(str(path.resolve()) for pair in paths for path in pair)
    destination.mkdir(parents=True, exist_ok=True)
    log_file = destination / "timing.log"
    start = time.perf_counter()
    with log_file.open("wb") as log:
        with subprocess.Popen(cmd, cwd=destination, stdout=log, stderr=subprocess.STDOUT,
                              start_new_session=True) as process:
            try:
                code = process.wait(timeout=TIMEOUT_SECONDS)
                status = "ok" if code == 0 else f"exit-{code}"
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                status = "timeout"
    wall = (time.perf_counter() - start) * 1000
    if log_file.stat().st_size > LOG_LIMIT:
        raise RuntimeError(f"Excessive log in {destination}")
    log = log_file.read_text()
    rss = re.search(r"^\s*(\d+) +maximum resident set size\s*$", log, re.M)
    if rss:
        peak = int(rss[1])
    else:
        rss = re.search(r"Maximum resident set size \(kbytes\): (\d+)", log)
        peak = int(rss[1]) * 1024 if rss else None
    revisions = [json.loads(row) for row in re.findall(r"^DC_SEQUENCE (.*)$", log, re.M)]
    edits = [json.loads(row) for row in re.findall(r"^DC_EDIT (.*)$", log, re.M)]
    for revision, edit in zip(revisions, edits):
        revision["edit"] = edit
    if status == "ok" and (peak is None or len(revisions) != len(paths)):
        raise RuntimeError(f"Incomplete successful run in {destination}")
    return {"status": status, "wall_ms": wall, "rss_bytes": peak, "revisions": revisions,
            "runner": "single-JVM-per-sequence", "started_order_seed": SEED}


def commit_workflow(mode, paths, destination, java_options=(), persistent=True):
    """Check each revision in its own JVM, as after each commit, optionally sharing an on-disk
    memo cache. Wall times include JVM start-up and cache loading and writing."""
    import shutil
    destination.mkdir(parents=True, exist_ok=True)
    cache = destination / "cache"
    shutil.rmtree(cache, ignore_errors=True)
    revisions, total = [], 0.0
    for index, pair in enumerate(paths):
        options = [*java_options] + ([f"-Ddeltacheck.cacheDir={cache}"] if persistent else [])
        row = performance(mode, [pair], destination / f"process-{index}", options)
        if row["status"] != "ok":
            return {"status": row["status"], "revisions": revisions}
        revision = dict(row["revisions"][0])
        revision["revision"] = index
        revision["process_wall_ms"] = row["wall_ms"]
        log = (destination / f"process-{index}" / "timing.log").read_text()
        persisted = re.findall(r"^DC_PERSIST (.*)$", log, re.M)
        revision["persist"] = json.loads(persisted[-1]) if persisted else None
        revisions.append(revision)
        total += row["wall_ms"]
    return {"status": "ok", "wall_ms": total, "rss_bytes": None, "revisions": revisions,
            "runner": "process-per-revision" + ("-persistent" if persistent else "")}


def stock_tlc(paths, destination, workers="1"):
    """Time stock TLC on each revision in its own process, as a developer reruns it.

    -continue keeps exploring after invariant violations, so TLC visits the whole graph as
    DeltaCheck does. Each revision's wall time includes JVM start-up, which is part of the
    cost of rerunning TLC. Returns per-revision rows shaped like DeltaCheck's."""
    destination.mkdir(parents=True, exist_ok=True)
    revisions = []
    start = time.perf_counter()
    for index, (module, config) in enumerate(paths):
        folder = destination / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        for file in module.parent.glob("*.tla"):
            (folder / file.name).write_bytes(file.read_bytes())
        (folder / "Input.cfg").write_bytes(config.read_bytes())
        cmd = ["java", "-XX:+UseParallelGC", "-Xms128m", "-Xmx2g", "-cp", str(ROOT / ".deps" / "tla2tools.jar"),
               "tlc2.TLC", "-workers", workers, "-continue", "-noGenerateSpecTE", "-checkpoint", "0",
               "-metadir", str(folder / "states"), "-config", "Input.cfg", module.stem]
        began = time.perf_counter()
        result = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
        elapsed = (time.perf_counter() - began) * 1000
        # Progress lines also report distinct states; the final summary line is the last one.
        found = re.findall(r"([\d,]+) distinct states found, 0 states left on queue", result.stdout)
        if result.returncode not in (0, 12) or not found:
            return {"status": f"exit-{result.returncode}", "revisions": revisions}
        revisions.append({"revision": index, "total_ms": elapsed, "evaluations": 0,
                          "states": int(found[-1].replace(",", "")),
                          # With -continue TLC exits 0 after reporting violations.
                          "violations": int(result.returncode == 12
                                            or bool(re.search(r"Invariant \w+ is violated", result.stdout)))})
    return {"status": "ok", "wall_ms": (time.perf_counter() - start) * 1000, "rss_bytes": None,
            "revisions": revisions, "runner": f"stock-TLC-process-per-revision-workers-{workers}"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=7)
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "raw" / "timings.jsonl")
    args = parser.parse_args()
    batches = prepare(ROOT / ".work" / "timing-corpus")
    out = args.output.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.exists():
        out.touch()
    seen = {(row["workload"], row["repeat"], row["mode"]) for row in
            (json.loads(line) for line in out.read_text().splitlines())}
    log_root = ROOT / ".work" / "timings"
    rng = random.Random(SEED)
    for repetition in range(args.repeat):
        suites = list(batches)
        rng.shuffle(suites)
        for name in suites:
            variants = list(MODES)
            rng.shuffle(variants)
            for mode in variants:
                if (name, repetition, mode) in seen:
                    continue
                size = sum(path.stat().st_size for path in log_root.glob("*/*/*/timing.log"))
                if size > DISK_BUDGET:
                    raise RuntimeError("Experimental log disk budget exhausted")
                stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
                row = performance(mode, batches[name], log_root / name / str(repetition) / mode)
                row.update({"workload": name, "repeat": repetition, "mode": mode, "timestamp": stamp})
                with out.open("a") as data:
                    data.write(json.dumps(row, separators=(",", ":")) + "\n")
                if row["status"] != "ok":
                    print(name, repetition, mode, row["status"], flush=True)
        print(f"Finished repetition {repetition + 1} of {args.repeat}", flush=True)


if __name__ == "__main__":
    main()
