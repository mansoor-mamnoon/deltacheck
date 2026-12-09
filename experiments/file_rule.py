"""How often a sound file-level change test would allow whole-graph reuse on the mined corpus.

The file-level rule reuses the previous reachable graph when every TLA+ module of the revision
is byte-identical to its predecessor's and the configuration differs at most in its INVARIANT
lines (invariants do not change the reachable graph). It is sound, because the graph depends
only on the modules and the non-invariant configuration. For each warm revision of every timed
sequence this compares the rule with DeltaCheck's certificate test (the graph mode's
reused_graph flag) and estimates the rule's warm time from the measured per-revision medians:
graph-mode time where the rule applies, full-search time where only the certificate test applies.

Inputs: results/mined/timings-*.jsonl and the materialized revisions under .work/mined
(unpack results/mined/inputs.tar.gz there first). Output: results/mined/file-rule.json
"""

import collections
import glob
import json
import math
from pathlib import Path
import re
import statistics

ROOT = Path(__file__).resolve().parents[1]


def inputs(base, revision):
    folder = base / Path(revision["module"]).parent
    modules = {p.name: p.read_bytes() for p in folder.iterdir() if p.suffix == ".tla"}
    config = (base / revision["config"]).read_text()
    without_invariants = re.sub(r"(?m)^\s*INVARIANTS?\b.*$(\n\s+[A-Za-z_]\w*\s*$)*", "", config)
    return modules, without_invariants


def main():
    entries = {}
    for path in sorted((ROOT / ".work" / "mined").glob("*/manifest.json")):
        for entry in json.loads(path.read_text())["sequences"]:
            name = path.parent.name + "/" + entry["config"].removeprefix("specifications/").removesuffix(".cfg")
            entries[name] = (path.parent, entry)
    rows = [json.loads(line) for path in sorted((ROOT / "results" / "mined").glob("timings-*.jsonl"))
            for line in path.read_text().splitlines() if line.strip()]
    rows = [r for r in rows if r["repeat"] < 3]
    times, reused = collections.defaultdict(list), {}
    for r in rows:
        for i, v in enumerate(r["revisions"]):
            times[(r["workload"], r["mode"], i)].append(v["total_ms"])
            if r["mode"] == "graph":
                reused[(r["workload"], i)] = bool(v.get("reused_graph"))
    med = lambda w, m, i: statistics.median(times[(w, m, i)])
    file_rule = certificate = 0
    ratios = []
    for workload in sorted({r["workload"] for r in rows}):
        base, entry = entries[workload]
        revisions = entry["revisions"]
        full_warm = rule_warm = 0.0
        for i in range(1, len(revisions)):
            applies = inputs(base, revisions[i - 1]) == inputs(base, revisions[i])
            file_rule += applies
            certificate += reused[(workload, i)]
            full_warm += med(workload, "full", i)
            if applies:
                rule_warm += med(workload, "graph", i)
            elif reused[(workload, i)]:
                rule_warm += med(workload, "full", i)
            else:
                rule_warm += med(workload, "graph", i)
        ratios.append(full_warm / rule_warm)
    result = {"warm_revisions": sum(len(entries[w][1]["revisions"]) - 1 for w in {r["workload"] for r in rows}),
              "file_rule_applies": file_rule, "certificate_test_applies": certificate,
              "file_rule_vs_full_geo": math.exp(sum(map(math.log, ratios)) / len(ratios))}
    (ROOT / "results" / "mined" / "file-rule.json").write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
