"""Summarize completed historical replay cohorts with paired bootstrap intervals."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median

from analyze import bootstrap


def summarize(folder, expected_repeats):
    correctness = json.loads((folder / "correctness.json").read_text())
    raw = [json.loads(line) for line in (folder / "timings.jsonl").read_text().splitlines()]
    by_mode = defaultdict(dict)
    for row in raw:
        assert row["status"] == "ok"
        mode = by_mode[row["mode"]]
        assert row["repeat"] not in mode
        mode[row["repeat"]] = row
    full = by_mode["full"]
    fresh = by_mode["fresh_projected"]
    assert sorted(full) == list(range(expected_repeats))
    result = {}
    for name, group in sorted(by_mode.items()):
        assert sorted(group) == sorted(full)
        warm_fresh = []
        sequence_full = []
        peak = []
        counts = []
        for i, current in sorted(group.items()):
            revisions = current["revisions"]
            assert [(r["states"], r["violations"] == 0) for r in revisions] == [
                (r["states"], r["safe"]) for r in correctness["stock"]
            ]
            warm_fresh.append(sum(r["total_ms"] for r in fresh[i]["revisions"][1:])
                              / sum(r["total_ms"] for r in revisions[1:]))
            sequence_full.append(full[i]["wall_ms"] / current["wall_ms"])
            if current["rss_bytes"] is not None:
                peak.append(current["rss_bytes"] / 2**20)
            counts.append([r["evaluations"] for r in revisions])
        assert all(row == counts[0] for row in counts)
        result[name] = {
            "repetitions": len(group),
            "warm_pipeline_ratio_to_fresh_projection": {
                "median": median(warm_fresh), "bootstrap_95": bootstrap(warm_fresh, 839912)
            },
            "sequence_wall_ratio_to_full": {
                "median": median(sequence_full), "bootstrap_95": bootstrap(sequence_full, 218521)
            },
            "peak_rss_mib": median(peak) if peak else None,
            "action_evaluations_per_revision": counts[0],
        }
    return {"correctness": correctness, "timings": result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repeat", type=int, default=7)
    args = parser.parse_args()
    print(json.dumps(summarize(args.folder, args.repeat), indent=2))
