"""Mutation campaign for the certificate compiler and the reuse store.

Each mutant (selected with -Ddeltacheck.mutant=NAME) weakens exactly one obligation that
soundness depends on. A mutant is killed when some revision series produces a reachable
graph or verdict that differs from full search or from stock TLC. Series run in a fixed
order and stop at the first kill.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MUTANTS = {
    "no-effect-text": "effect certificate omits the text of inline effect conjuncts",
    "no-key-descriptors": "effect certificate omits how witness key positions are bound",
    "drop-read": "read set loses its highest slot",
    "extra-copy": "copy set gains a slot the action may write",
    "no-constants": "certificates omit configured constant values",
    "names-only": "certificates keep definition names but not their text",
    "no-module-qualifier": "source slices are not qualified by module",
    "filtered-rows": "adjacency certificate omits the target predicate",
    "revive-by-name": "a group reuses its previous table by name despite a new certificate",
    "skip-last-guard": "the last guard of a plan is not evaluated",
    "whole-without-guards": "the whole-action table of a planned group is certified without its guards",
    "ignore-overrides": "a constant or definition overridden in the configuration is certified without its replacement",
    "graph-ignores-init": "the graph-reuse baseline reuses the old graph although the initial states changed",
    "filtered-without-predicate-reads": "the filtered-row key omits slots the target restriction reads from the source",
    "primed-copy-not-read": "a copied variable read only through its prime (x' = y' with UNCHANGED y) is left out of the read set",
    "ignore-value-overrides": "a definition replaced by a configured value is certified by its text instead of the value",
    "interned-no-witness": "interned tables encode an effect key without its witness values",
}
# Mutants of code that is only active under an option run with that option.
MUTANT_OPTIONS = {"interned-no-witness": "-Ddeltacheck.internedTables=true"}
SERIES = ["witnesses", "primed", "keys", "configuration", "modules", "constraints", "bounds", "targeted", "random",
          "twophase-4", "ring-4", "ab-3", "ring-history"]


def run(mutant, work):
    options = f"-Ddeltacheck.mutant={mutant} {MUTANT_OPTIONS.get(mutant, '')}".strip()
    environment = dict(os.environ, DELTACHECK_JAVA_OPTS=options)
    for series in SERIES:
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, str(ROOT / "tests" / "differential.py"), "--only", series,
             "--work", str(work / mutant)], env=environment, capture_output=True, text=True)
        if result.returncode != 0:
            tail = (result.stdout + result.stderr).strip().splitlines()[-1:]
            return {"killed": True, "series": series, "seconds": round(time.monotonic() - started, 1),
                    "evidence": tail[0][:300] if tail else ""}
    return {"killed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=ROOT / ".work" / "mutants")
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "mutants.json")
    parser.add_argument("--only", action="append")
    args = parser.parse_args()
    results = {}
    for mutant in args.only or MUTANTS:
        results[mutant] = {"description": MUTANTS[mutant], **run(mutant, args.work.resolve())}
        print(mutant, json.dumps(results[mutant]), flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n")
    killed = sum(r["killed"] for r in results.values())
    print(f"{killed}/{len(results)} mutants killed")


if __name__ == "__main__":
    main()
