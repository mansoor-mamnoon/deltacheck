"""Large real workloads at their committed configurations (millions of states).

Workloads are consecutive real revisions of MongoDB specifications, materialized byte-for-byte
from pinned commits and normalized like the mined corpus (INIT/NEXT, invariants, CONSTRAINT; no
symmetry or temporal properties, so every checker explores the unreduced graph).

For each workload this runs, with the compact exact state store:
  * every mode in one JVM per sequence (resident, editor-style),
  * retained projection with one JVM per revision and a persistent cache (commit workflow),
  * stock TLC per revision with 1 and with 8 workers, recording wall time, TLC's own reported
    exploration time and its distinct-state count.
Correctness at this scale is checked by distinct-state counts and verdicts against stock TLC
(complete graph comparison is reserved for the corpus below 250,000 states).
Results append to results/large/<workload>.jsonl; each record is one run.
"""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
import mine_history as mh

JAR = ROOT / ".deps" / "tla2tools.jar"
MODES = ("full", "fresh_projected", "projected", "graph", "auto")
WORKLOADS = {
    # SERVER-47430: the election guard fix, at the configuration committed with it.
    "mongo-server47430": ("mongo", "src/mongo/db/repl/tla_plus/MongoReplReconfig", "MCMongoReplReconfig",
                          ["aa30f3747a32237e5dbb187c5bedd19108ad2f4e", "6e182b5c907f2965516b852311c9be6da05932d8"]),
    # SERVER-45853: enables two more invariants and edits comments; no action changes.
    "mongo-server45853": ("mongo", "src/mongo/db/repl/tla_plus/RaftMongo", "MCRaftMongo",
                          ["90738ed5ec26818b06d521f6ce6e5c37b2ce7697", "348880238de3229826053491b1163c88dc3a0575"]),
}


def materialize(name, source, directory, root, commits, out):
    repo = (ROOT / ".deps" / "history" / source).resolve()
    revisions = []
    for index, commit in enumerate(commits):
        module = mh.git(repo, "show", f"{commit}:{directory}/{root}.tla").decode()
        cfg = mh.git(repo, "show", f"{commit}:{directory}/{root}.cfg").decode()
        deps = mh.dependencies(repo, commit, Path(directory), module)
        normalized, reason = mh.normalize(module, cfg, deps.values())
        if not normalized:
            raise ValueError(f"{name} {commit}: {reason}")
        folder = out / f"{index}-{commit[:10]}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{root}.tla").write_text(normalized[0])
        (folder / f"{root}.cfg").write_text(normalized[1])
        for dep, text in deps.items():
            (folder / f"{dep}.tla").write_text(text)
        revisions.append((folder / f"{root}.tla", folder / f"{root}.cfg"))
    return revisions


def timed(cmd, cwd, log):
    started = time.perf_counter()
    with open(log, "w") as out:
        code = subprocess.run(["/usr/bin/time", "-l", *cmd], cwd=cwd, stdout=out, stderr=subprocess.STDOUT).returncode
    wall = time.perf_counter() - started
    text = Path(log).read_text()
    rss = re.search(r"(\d+)\s+maximum resident set size", text)
    return code, wall, int(rss[1]) if rss else None, text


STORE_DIR = None
EXTRA_OPTIONS = []
CLASSES = Path(os.environ.get("DELTACHECK_CLASSES", ROOT / ".build"))


def deltacheck(mode, revisions, work, heap, persistent=None):
    options = [f"-Xmx{heap}", "-XX:+UseParallelGC", "-Ddeltacheck.compact=true", "-Ddeltacheck.profile=true",
               "-Ddeltacheck.stateLimit=2000000000", "-Ddeltacheck.memoCapacity=200000000"]
    if STORE_DIR:
        # Reached states in memory-mapped files, paged to disk by the operating system.
        options.append(f"-Ddeltacheck.storeDir={STORE_DIR / mode}")
    if persistent:
        options.append(f"-Ddeltacheck.cacheDir={persistent}")
    options += [option.replace("{work}", str(work)) for option in EXTRA_OPTIONS]
    cmd = ["java", *options, "-cp", f"{CLASSES}:{JAR}", "deltacheck.Sequence", mode, "-"]
    cmd += [str(p) for pair in revisions for p in pair]
    work.mkdir(parents=True, exist_ok=True)
    code, wall, rss, text = timed(cmd, work, work / "run.log")
    if code != 0:
        raise RuntimeError(f"{mode} failed: {text[-3000:]}")
    rows = [json.loads(r) for r in re.findall(r"^DC_SEQUENCE (.*)$", text, re.M)]
    profiles = [json.loads(r) for r in re.findall(r"^DC_PROFILE (.*)$", text, re.M)]
    persist = [json.loads(r) for r in re.findall(r"^DC_PERSIST (.*)$", text, re.M)]
    for i, row in enumerate(rows):
        row["profile"] = profiles[i] if i < len(profiles) else None
        row["persist"] = persist[i] if i < len(persist) else None
    return {"wall_s": wall, "rss_bytes": rss, "revisions": rows, "jvm_options": options}


def stock(revision, work, workers, heap):
    module, cfg = revision
    work.mkdir(parents=True, exist_ok=True)
    for file in module.parent.glob("*.tla"):
        shutil.copy(file, work / file.name)
    shutil.copy(cfg, work / "Input.cfg")
    cmd = ["java", f"-Xmx{heap}", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC", "-workers", str(workers),
           "-continue", "-noGenerateSpecTE", "-metadir", str(work / "states"), "-config", "Input.cfg", module.stem]
    code, wall, rss, text = timed(cmd, work, work / "tlc.log")
    found = re.findall(r"([\d,]+) distinct states found, 0 states left on queue", text)
    finished = re.search(r"Finished in (?:(\d+)h )?(?:(\d+)min )?(\d+)s", text)
    exploration = None
    if finished:
        exploration = int(finished[1] or 0) * 3600 + int(finished[2] or 0) * 60 + int(finished[3])
    shutil.rmtree(work / "states", ignore_errors=True)
    return {"wall_s": wall, "tlc_reported_s": exploration, "rss_bytes": rss, "exit": code,
            "states": int(found[-1].replace(",", "")) if found else None,
            "violated": bool(re.search(r"Invariant \w+ is violated", text))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workload", action="append", choices=sorted(WORKLOADS))
    parser.add_argument("--heap", default="10g")
    parser.add_argument("--skip-stock", action="store_true")
    parser.add_argument("--store-dir", type=Path, help="Keep reached states in memory-mapped files here")
    parser.add_argument("--mode", action="append", choices=MODES, help="Only these resident modes")
    parser.add_argument("--skip-commit", action="store_true")
    args = parser.parse_args()
    global STORE_DIR
    STORE_DIR = args.store_dir.resolve() if args.store_dir else None
    out = ROOT / "results" / "large"
    out.mkdir(parents=True, exist_ok=True)
    for name in args.workload or sorted(WORKLOADS):
        source, directory, root, commits = WORKLOADS[name]
        work = ROOT / ".work" / "large" / name
        revisions = materialize(name, source, directory, root, commits, work / "inputs")
        log = out / f"{name}.jsonl"

        def record(entry):
            entry.update({"workload": name, "commits": commits})
            with log.open("a") as handle:
                handle.write(json.dumps(entry) + "\n")
            print(name, entry.get("mode"), entry.get("runner"), round(entry.get("wall_s", 0), 1), flush=True)

        if not args.skip_stock:
            for index, revision in enumerate(revisions):
                for workers in (1, 8):
                    result = stock(revision, work / "stock" / f"{index}-w{workers}", workers, args.heap)
                    record({"runner": f"stock-tlc-{workers}", "revision": index, **result})
        for mode in args.mode or MODES:
            try:
                result = deltacheck(mode, revisions, work / mode, args.heap)
            except RuntimeError as error:
                result = {"status": "failed", "reason": str(error)[-1500:]}
            record({"runner": "resident", "mode": mode, **result})
        if args.skip_commit:
            continue
        cache = work / "persistent-cache"
        shutil.rmtree(cache, ignore_errors=True)
        for index, revision in enumerate(revisions):
            result = deltacheck("projected", [revision], work / f"process-{index}", args.heap, persistent=cache)
            record({"runner": "process-per-revision", "mode": "projected", "revision": index, **result})


if __name__ == "__main__":
    main()
