"""Larger real re-checks: every re-check outside the timed corpus that either level of reuse targets.

Selection (fixed rule, nothing added or removed by hand), from results/mined/edit-classes-all.json:
every re-check inside the certified fragment whose commit is not in the timed corpus
(results/mined/edit-classes.json), and that is either
  * graph-eligible: no action certificate changed (class "no semantic change to certified
    objects", "invariant-only edit" or "revert to an earlier revision"), or
  * a partial edit: at least one action group unchanged and at least one changed, added,
    removed or guard-edited.
These re-checks were left out of the timed corpus because a full search of them exceeds its
budget (250,000 states or 60 s), so they are the larger models of the same histories.

Each case checks the parent and child revisions at their published configuration in one JVM per
variant: full search first (if it fails, the case stops there and is recorded as failed), then
graph mode, fresh tables and retained tables in a seeded random order, plus retained tables
without guard plans for partial edits. A case is repeated up to --repeat times while its slowest
variant stays under --repeat-below seconds.

Output: results/extended/<sequence>--<commit>.json and results/extended/selection.json
"""

import argparse
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from targeted import parent_and_child, run  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GRAPH_CLASSES = ("no semantic change to certified objects", "invariant-only edit", "revert to an earlier revision")
SEED = 20261209


def kind(entry):
    edit = entry["edit"]
    touched = edit["changed"] + edit["guard_only"] + edit["restriction"] + edit["added"] + edit["removed"]
    if entry["class"] == "outside certified fragment":
        return None
    if entry["class"] in GRAPH_CLASSES:
        return "graph-eligible"
    if edit["same"] > 0 and touched > 0:
        return "partial"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--heap", default="10g")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--budget", type=int, default=3_000_000)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--repeat-below", type=float, default=120.0)
    args = parser.parse_args()
    timed = {e["commit"] for e in json.loads((ROOT / "results" / "mined" / "edit-classes.json").read_text())}
    classes = json.loads((ROOT / "results" / "mined" / "edit-classes-all.json").read_text())
    cases = [dict(e, kind=kind(e)) for e in classes if kind(e) and e["commit"] not in timed]
    out = ROOT / "results" / "extended"
    out.mkdir(parents=True, exist_ok=True)
    (out / "selection.json").write_text(json.dumps(
        {"rule": "inside the certified fragment, not in the timed corpus, and graph-eligible "
                 "(no action certificate changed) or a partial edit (some action groups kept, some changed)",
         "settings": vars(args),
         "selected": [{"sequence": e["sequence"], "commit": e["commit"], "class": e["class"], "kind": e["kind"],
                       "edit": e["edit"]} for e in cases]}, indent=2) + "\n")
    randomizer = random.Random(SEED)
    for case in cases:
        target = out / f"{case['sequence'].replace('/', '__')}--{case['commit'][:10]}.json"
        if target.exists():
            continue
        pair = parent_and_child(case["sequence"], case["commit"])
        variants = [("graph", "graph", ()), ("fresh_projected", "fresh_projected", ()), ("projected", "projected", ())]
        if case["kind"] == "partial":
            variants.append(("projected_no_guards", "projected", ("-Ddeltacheck.factorGuards=false",)))
        record = {"sequence": case["sequence"], "commit": case["commit"], "class": case["class"],
                  "kind": case["kind"], "edit": case["edit"], "repetitions": []}
        for repetition in range(args.repeat):
            runs = {"full": run("full", (), pair, args.heap, args.timeout, args.budget)}
            print(case["sequence"], case["commit"][:10], repetition, "full", runs["full"]["status"],
                  round(runs["full"]["wall_s"], 1), flush=True)
            if runs["full"]["status"] == "ok":
                order = list(variants)
                randomizer.shuffle(order)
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
