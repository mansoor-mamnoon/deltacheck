"""Verify and time the pinned historical MongoDB vote-guard edit."""

import argparse
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from benchmarks.historical import flash, mongo_vote
from differential import validate
from experiments.run import performance

VARIANTS = (
    ("full", "full", ()),
    ("fresh_projected", "fresh_projected", ()),
    ("projected", "projected", ()),
    ("repair", "repair", ()),
    ("combined", "combined", ()),
    ("unfactored_fresh_projected", "fresh_projected", ("-Ddeltacheck.factorTargets=false",)),
    ("unfactored_projected", "projected", ("-Ddeltacheck.factorTargets=false",)),
)
SEED = 705412


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("mongo", "flash"), default="mongo")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--repeat", type=int, default=7)
    args = parser.parse_args()
    folder = (args.work or ROOT / ".work" / "historical" / f"{args.model}-replay").resolve()
    fetch = mongo_vote if args.model == "mongo" else flash
    revisions = fetch(folder / "inputs", ROOT / ".deps" / "historical")
    evidence = validate(revisions, folder / "validation")
    (folder / "correctness.json").write_text(json.dumps(evidence, indent=2) + "\n")
    randomizer = random.Random(SEED)
    table = folder / "timings.jsonl"
    prior = [json.loads(line) for line in table.read_text().splitlines()] if table.exists() else []
    complete = {(row["mode"], row["repeat"]) for row in prior}
    variants = VARIANTS if args.model == "mongo" else VARIANTS[:5]
    with table.open("a") as output:
        for repetition in range(args.repeat):
            order = list(variants)
            randomizer.shuffle(order)
            for label, mode, options in order:
                if (label, repetition) in complete:
                    continue
                row = performance(mode, revisions, folder / "timings" / str(repetition) / label, options)
                if row["status"] != "ok":
                    raise RuntimeError(f"Incomplete run: {label}, repetition {repetition}")
                for result, oracle in zip(row["revisions"], evidence["stock"], strict=True):
                    if result["states"] != oracle["states"] or (not result["violations"]) != oracle["safe"]:
                        raise RuntimeError(f"Timing run disagreed with the oracle: {mode}, repetition {repetition}")
                row.update({"workload": args.model, "mode": label, "repeat": repetition, "order_seed": SEED})
                output.write(json.dumps(row, separators=(",", ":")) + "\n")
                output.flush()


if __name__ == "__main__":
    main()
