"""Verify and time the pinned historical MongoDB vote-guard edit."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from benchmarks.historical import flash, mongo_vote, tidb
from differential import validate
from experiments.run import commit_workflow, performance, stock_tlc

VARIANTS = (
    ("stock_tlc", "stock_tlc", ("1",)),
    ("stock_tlc_parallel", "stock_tlc", ("auto",)),
    ("full", "full", ()),
    ("graph", "graph", ()),
    ("auto", "auto", ()),
    ("full_commit", "full_commit", ()),
    ("projected_commit", "projected_commit", ()),
    ("fresh_projected", "fresh_projected", ()),
    ("projected", "projected", ()),
    ("repair", "repair", ()),
    ("combined", "combined", ()),
    ("combined_reset_memo", "combined", ("-Ddeltacheck.resetMemo=true",)),
    ("unfactored_fresh_projected", "fresh_projected", ("-Ddeltacheck.factorTargets=false",)),
    ("unfactored_projected", "projected", ("-Ddeltacheck.factorTargets=false",)),
    ("projected_no_guards", "projected", ("-Ddeltacheck.factorGuards=false",)),
    ("fresh_projected_no_guards", "fresh_projected", ("-Ddeltacheck.factorGuards=false",)),
    ("projected_by_name", "projected", ("-Ddeltacheck.contentAddressed=false",)),
    ("projected_plan_only", "projected", ("-Ddeltacheck.planOnly=true",)),
)
SEED = 705412


def fingerprint(files):
    return [sha256(file.read_bytes()).hexdigest() for file in files]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("mongo", "flash", "tidb"), default="mongo")
    parser.add_argument("--work", type=Path)
    parser.add_argument("--repeat", type=int, default=7)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    folder = (args.work or ROOT / ".work" / "historical" / f"{args.model}-replay").resolve()
    fetch = {"mongo": mongo_vote, "flash": flash, "tidb": tidb}[args.model]
    revisions = fetch(folder / "inputs", ROOT / ".deps" / "historical")
    table = folder / "timings.jsonl"
    manifest_path = folder / "timing-manifest.json"
    # FLASH has no target restriction, so the unfactored ablations do not apply.
    variants = [v for v in VARIANTS if args.model != "flash" or not v[0].startswith("unfactored")]
    if not args.validate_only:
        classes = sorted((ROOT / ".build" / "deltacheck").glob("*.class"))
        if not classes:
            raise RuntimeError("Run scripts/build.sh to compile the checker")
        manifest = {
            "model": args.model, "seed": SEED,
            "variants": [[label, mode, list(options)] for label, mode, options in variants],
            "checker": fingerprint(classes),
            "input": fingerprint([file for pair in revisions for file in pair]),
            "dependencies": fingerprint([ROOT / ".deps" / "tla2tools.jar"]),
        }
        if table.exists():
            if not manifest_path.exists() or json.loads(manifest_path.read_text()) != manifest:
                raise RuntimeError("This timing cohort has different inputs or binaries. Use a new --work directory.")
        else:
            manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    evidence = validate(revisions, folder / "validation")
    (folder / "correctness.json").write_text(json.dumps(evidence, indent=2) + "\n")
    if args.validate_only:
        return
    randomizer = random.Random(SEED)
    prior = [json.loads(line) for line in table.read_text().splitlines()] if table.exists() else []
    complete = {(row["mode"], row["repeat"]) for row in prior}
    with table.open("a") as output:
        for repetition in range(args.repeat):
            order = list(variants)
            randomizer.shuffle(order)
            for label, mode, options in order:
                if (label, repetition) in complete:
                    continue
                destination = folder / "timings" / str(repetition) / label
                if mode == "stock_tlc":
                    row = stock_tlc(revisions, destination, options[0])
                elif mode.endswith("_commit"):
                    row = commit_workflow(mode.removesuffix("_commit"), revisions, destination, options,
                                          persistent=mode == "projected_commit")
                else:
                    row = performance(mode, revisions, destination, options)
                if row["status"] != "ok":
                    raise RuntimeError(f"Incomplete run: {label}, repetition {repetition}")
                for result, oracle in zip(row["revisions"], evidence["stock"], strict=True):
                    if result["states"] != oracle["states"] or (not result["violations"]) != oracle["safe"]:
                        raise RuntimeError(f"Timing run disagreed with the oracle: {mode}, repetition {repetition}")
                row.update({"workload": args.model, "mode": label, "repeat": repetition, "order_seed": SEED})
                output.write(json.dumps(row, separators=(",", ":")) + "\n")
                output.flush()
                print(f"{args.model} {label} repetition {repetition + 1}/{args.repeat}", flush=True)


if __name__ == "__main__":
    main()
