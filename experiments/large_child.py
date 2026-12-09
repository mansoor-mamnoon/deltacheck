"""SERVER-47430 at its committed configuration (about 22 million states): the reduced plan.

Each DeltaCheck run over this model takes about an hour per revision, so instead of every mode
over both revisions this measures what the comparison needs: the commit workflow (a parent process
that saves its tables, then a child process that loads them), the resident workflow with retained
projection over parent and child, and cold baselines on the child alone (full traversal and
projection with an empty store, i.e. fresh projection). States are kept in memory-mapped files.
Results append to results/large/mongo-server47430.jsonl.
"""

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
import large

NAME = "mongo-server47430"


def main():
    source, directory, root, commits = large.WORKLOADS[NAME]
    work = ROOT / ".work" / "large" / NAME
    revisions = large.materialize(NAME, source, directory, root, commits, work / "inputs")
    large.STORE_DIR = work / "mapped"
    log = ROOT / "results" / "large" / f"{NAME}.jsonl"

    def record(entry):
        entry.update({"workload": NAME, "commits": commits})
        with log.open("a") as handle:
            handle.write(json.dumps(entry) + "\n")
        print(NAME, entry.get("runner"), entry.get("mode"), round(entry.get("wall_s", 0), 1), flush=True)

    def guarded(*args, **kwargs):
        try:
            return large.deltacheck(*args, **kwargs)
        except RuntimeError as error:
            return {"status": "failed", "reason": str(error)[-1500:]}

    if "--repeat" in sys.argv:
        # Further repetitions of the two runs the retained-versus-fresh comparison rests on:
        # resident retained projection over parent and child, and fresh projection on the child
        # alone, both with interned tables. The first run of each is repetition 0.
        count = int(sys.argv[sys.argv.index("--repeat") + 1])
        large.EXTRA_OPTIONS = ["-Ddeltacheck.internedTables=true", "-Ddeltacheck.tableDir={work}/tables"]
        for repetition in range(1, count + 1):
            for directory in ("projected-interned", "cold-fresh_projected-interned"):
                shutil.rmtree(work / directory, ignore_errors=True)
            record({"runner": "resident", "mode": "projected", "tables": "interned", "repetition": repetition,
                    **guarded("projected", revisions, work / "projected-interned", "8g")})
            record({"runner": "cold-child", "mode": "fresh_projected", "tables": "interned",
                    "repetition": repetition,
                    **guarded("fresh_projected", [revisions[1]], work / "cold-fresh_projected-interned", "8g")})
        return
    if "--interned" in sys.argv:
        # Tables as interned value ids in memory-mapped int chunks (InternedTable). The
        # process-per-revision workflow is not run: persisting tens of millions of entries
        # through value serialization is not a format this scale can use.
        large.EXTRA_OPTIONS = ["-Ddeltacheck.internedTables=true", "-Ddeltacheck.tableDir={work}/tables"]
        tag = "interned"
        record({"runner": "resident", "mode": "projected", "tables": tag,
                **guarded("projected", revisions, work / "projected-interned", "8g")})
        record({"runner": "cold-child", "mode": "fresh_projected", "tables": tag,
                **guarded("fresh_projected", [revisions[1]], work / "cold-fresh_projected-interned", "8g")})
        large.EXTRA_OPTIONS = []
        record({"runner": "cold-child", "mode": "full",
                **guarded("full", [revisions[1]], work / "cold-full", "8g")})
        return
    cache = work / "persistent-cache"
    shutil.rmtree(cache, ignore_errors=True)
    for index, revision in enumerate(revisions):
        record({"runner": "process-per-revision", "mode": "projected", "revision": index,
                **guarded("projected", [revision], work / f"process-{index}", "12g", persistent=cache)})
    record({"runner": "resident", "mode": "projected",
            **guarded("projected", revisions, work / "projected", "12g")})
    for mode in ("full", "fresh_projected"):
        record({"runner": "cold-child", "mode": mode,
                **guarded(mode, [revisions[1]], work / f"cold-{mode}", "12g")})


if __name__ == "__main__":
    main()
