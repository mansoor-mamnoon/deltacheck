"""Targeted case studies for guard/effect plans, chosen by a fixed rule.

Selection: every re-check in results/mined/edit-classes-all.json (all 341 re-checks of all mined
histories, classified from certificates alone) in which at least one action group changed only in
its guards. No other case is added or removed. For each selected commit and its parent revision
(normalized as in the mined corpus, at the configuration committed with them), this runs the
compact store in one JVM per pair, once per mode:
  fresh_projected, projected, projected without plans, graph and auto,
and records per-revision evaluations, times and state counts. Runs that exceed the state budget
or time limit are recorded as such.
Output: results/targeted/<sequence>--<commit>.json
"""

import argparse
import json
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = (
    ("fresh_projected", "fresh_projected", ()),
    ("projected", "projected", ()),
    ("projected_no_guards", "projected", ("-Ddeltacheck.factorGuards=false",)),
    ("graph", "graph", ()),
    ("auto", "auto", ()),
)


def parent_and_child(sequence, commit):
    source, config = sequence.split("/", 1)
    manifest = json.loads((ROOT / ".work" / "all-revisions" / source / "manifest.json").read_text())
    for entry in manifest["sequences"]:
        name = entry["config"].removeprefix("specifications/").removesuffix(".cfg")
        if name != config:
            continue
        revisions = entry["revisions"]
        for index, revision in enumerate(revisions):
            if revision["commit"] == commit and index > 0:
                base = ROOT / ".work" / "all-revisions" / source
                return [(base / r["module"], base / r["config"]) for r in revisions[index - 1:index + 1]]
    raise ValueError(f"{sequence} {commit} not found")


def run(mode, options, pair, heap, timeout, budget):
    cmd = ["nice", "-n", "19", "java", f"-Xmx{heap}", "-XX:+UseParallelGC", "-Ddeltacheck.compact=true",
           "-Ddeltacheck.memoCapacity=200000000", f"-Ddeltacheck.stateLimit={budget}", *options,
           "-cp", f"{ROOT / '.build'}:{ROOT / '.deps' / 'tla2tools.jar'}", "deltacheck.Sequence", mode, "-"]
    cmd += [str(p) for revision in pair for p in revision]
    started = time.perf_counter()
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "wall_s": time.perf_counter() - started}
    rows = [json.loads(r) for r in re.findall(r"^DC_SEQUENCE (.*)$", result.stdout, re.M)]
    if result.returncode != 0 or len(rows) != 2:
        tail = (result.stdout + result.stderr).strip().splitlines()
        reason = next((line for line in tail if "Exception" in line or "budget" in line), tail[-1] if tail else "")
        return {"status": "failed", "reason": reason[:300], "wall_s": time.perf_counter() - started}
    return {"status": "ok", "wall_s": time.perf_counter() - started, "revisions": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--heap", default="6g")
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--budget", type=int, default=30_000_000)
    args = parser.parse_args()
    classes = json.loads((ROOT / "results" / "mined" / "edit-classes-all.json").read_text())
    selected = [e for e in classes if e["edit"]["guard_only"] > 0]
    out = ROOT / "results" / "targeted"
    out.mkdir(parents=True, exist_ok=True)
    (out / "selection.json").write_text(json.dumps(
        {"rule": "every re-check with at least one guard-only group in edit-classes-all.json",
         "selected": [{"sequence": e["sequence"], "commit": e["commit"], "class": e["class"],
                       "edit": e["edit"]} for e in selected]}, indent=2) + "\n")
    for case in selected:
        target = out / f"{case['sequence'].replace('/', '__')}--{case['commit'][:10]}.json"
        if target.exists():
            continue
        pair = parent_and_child(case["sequence"], case["commit"])
        record = {"sequence": case["sequence"], "commit": case["commit"], "edit": case["edit"], "runs": {}}
        for label, mode, options in VARIANTS:
            record["runs"][label] = run(mode, options, pair, args.heap, args.timeout, args.budget)
            print(case["sequence"], case["commit"][:10], label, record["runs"][label]["status"],
                  round(record["runs"][label]["wall_s"], 1), flush=True)
            if record["runs"][label]["status"] != "ok" and label == "fresh_projected":
                break
        target.write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main()
