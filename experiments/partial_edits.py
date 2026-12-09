"""Partial action edits: the re-checks that graph reuse cannot serve and finer reuse targets.

Selection (fixed rule, no case added or removed by hand): every re-check in
results/mined/edit-classes-all.json (all re-checks of all mined histories, classified from
certificates alone) that is inside the certified fragment, keeps at least one action group's
certificate unchanged, and changes, adds, removes or guard-edits at least one other group.
Graph reuse never applies to these re-checks, because an action changed.

For each selected re-check, the parent and child revisions (normalized as in the mined corpus,
at the configuration published with them) are checked in one JVM per variant with the compact
store: full traversal, graph reuse, fresh projection, retained projection, and retained
projection without guard/effect plans. The child's time and action evaluations are recorded.
Variants run in a seeded random order; a case is repeated up to --repeat times while its
slowest variant stays under --repeat-below seconds. Runs over the state budget or time limit
are recorded as such.

Output: results/partial/<sequence>--<commit>.json and results/partial/selection.json
"""

import argparse
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from targeted import parent_and_child, run  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = (
    ("full", "full", ()),
    ("graph", "graph", ()),
    ("fresh_projected", "fresh_projected", ()),
    ("projected", "projected", ()),
    ("projected_no_guards", "projected", ("-Ddeltacheck.factorGuards=false",)),
)
SEED = 20261209


def selected(classes):
    out = []
    for e in classes:
        edit = e["edit"]
        touched = edit["changed"] + edit["guard_only"] + edit["restriction"] + edit["added"] + edit["removed"]
        if e["class"] != "outside certified fragment" and edit["same"] > 0 and touched > 0:
            out.append(e)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--heap", default="10g")
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--budget", type=int, default=10_000_000)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--repeat-below", type=float, default=120.0)
    args = parser.parse_args()
    classes = json.loads((ROOT / "results" / "mined" / "edit-classes-all.json").read_text())
    cases = selected(classes)
    out = ROOT / "results" / "partial"
    out.mkdir(parents=True, exist_ok=True)
    (out / "selection.json").write_text(json.dumps(
        {"rule": "inside the certified fragment, at least one action group unchanged and at least one "
                 "changed, added, removed or guard-edited (edit-classes-all.json)",
         "settings": vars(args),
         "selected": [{"sequence": e["sequence"], "commit": e["commit"], "class": e["class"],
                       "edit": e["edit"]} for e in cases]}, indent=2) + "\n")
    randomizer = random.Random(SEED)
    # Smallest specifications first, so most results land early.
    for case in cases:
        target = out / f"{case['sequence'].replace('/', '__')}--{case['commit'][:10]}.json"
        if target.exists():
            continue
        pair = parent_and_child(case["sequence"], case["commit"])
        record = {"sequence": case["sequence"], "commit": case["commit"], "class": case["class"],
                  "edit": case["edit"], "repetitions": []}
        for repetition in range(args.repeat):
            order = list(VARIANTS)
            randomizer.shuffle(order)
            runs = {}
            for label, mode, options in order:
                runs[label] = run(mode, options, pair, args.heap, args.timeout, args.budget)
                print(case["sequence"], case["commit"][:10], repetition, label, runs[label]["status"],
                      round(runs[label]["wall_s"], 1), flush=True)
            record["repetitions"].append(runs)
            slowest = max(r["wall_s"] for r in runs.values())
            if any(r["status"] != "ok" for r in runs.values()) or slowest > args.repeat_below:
                break
        target.write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main()
