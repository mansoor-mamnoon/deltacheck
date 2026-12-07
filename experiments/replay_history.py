"""Verify and time the pinned historical MongoDB vote-guard edit."""

import argparse
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from benchmarks.historical import mongo_vote
from differential import validate
from experiments.run import performance

MODES = ("full", "fresh_projected", "projected", "repair", "combined")
SEED = 705412


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=ROOT / ".work" / "historical" / "mongo-replay")
    parser.add_argument("--repeat", type=int, default=7)
    args = parser.parse_args()
    folder = args.work.resolve()
    revisions = mongo_vote(folder / "inputs", ROOT / ".deps" / "historical")
    evidence = validate(revisions, folder / "validation")
    (folder / "correctness.json").write_text(json.dumps(evidence, indent=2) + "\n")
    randomizer = random.Random(SEED)
    with (folder / "timings.jsonl").open("w") as output:
        for repetition in range(args.repeat):
            modes = list(MODES)
            randomizer.shuffle(modes)
            for mode in modes:
                row = performance(mode, revisions, folder / "timings" / str(repetition) / mode)
                if row["status"] != "ok":
                    raise RuntimeError(f"Incomplete run: {mode}, repetition {repetition}")
                for result, oracle in zip(row["revisions"], evidence["stock"], strict=True):
                    if result["states"] != oracle["states"] or (not result["violations"]) != oracle["safe"]:
                        raise RuntimeError(f"Timing run disagreed with the oracle: {mode}, repetition {repetition}")
                row.update({"workload": "mongo-vote", "mode": mode, "repeat": repetition, "order_seed": SEED})
                output.write(json.dumps(row, separators=(",", ":")) + "\n")
                output.flush()


if __name__ == "__main__":
    main()
