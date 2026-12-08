"""Validate and time every mined revision sequence.

Correctness: each sequence is checked in every listed mode, and each revision's full graph
is compared with an independent stock TLC traversal. Timing: one JVM per sequence and
variant, methods in seeded random order, graph export off. Results are appended to a
resumable JSONL file bound to a manifest of the binaries and inputs.
"""

import argparse
from hashlib import sha256
import json
import os
import platform
import re
import subprocess
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from differential import validate
from experiments.run import commit_workflow, performance, stock_tlc

CORRECTNESS_MODES = ("full", "fresh_exact", "exact", "fresh_projected", "projected",
                     "rows", "repair", "combined", "graph", "auto")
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
    ("projected_no_guards", "projected", ("-Ddeltacheck.factorGuards=false",)),
    ("projected_by_name", "projected", ("-Ddeltacheck.contentAddressed=false",)),
    ("projected_plan_only", "projected", ("-Ddeltacheck.planOnly=true",)),
    ("projected_no_filtered", "projected", ("-Ddeltacheck.noFilteredRows=true",)),
)
SEED = 20261207


def digest(paths):
    return [sha256(path.read_bytes()).hexdigest() for path in paths]


def sequences(manifest_paths, limit_states):
    for manifest_path in manifest_paths:
        manifest = json.loads(manifest_path.read_text())
        base = manifest_path.parent
        source = manifest["summary"].get("source", base.name)
        for entry in manifest["sequences"]:
            revisions = [r for r in entry["revisions"] if r["states"] <= limit_states]
            if len(revisions) >= 2:
                name = source + "/" + entry["config"].removeprefix("specifications/").removesuffix(".cfg")
                yield name, [(base / r["module"], base / r["config"]) for r in revisions], revisions


def balanced_share(corpus, index, count):
    """Greedy size-balanced split (largest first, by states over all revisions); deterministic."""
    loads = [0] * count
    owner = {}
    for name, _, revisions in sorted(corpus, key=lambda c: (-sum(r["states"] for r in c[2]), c[0])):
        target = min(range(count), key=lambda i: (loads[i], i))
        owner[name] = target
        loads[target] += sum(r["states"] for r in revisions)
    return [entry for entry in corpus if owner[entry[0]] == index]


def machine_info(label):
    """Hardware and runtime facts for the disclosure; no host or user names."""
    def sysctl(key):
        try:
            return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True).stdout.strip()
        except OSError:
            return None
    java = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines()
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    info = {"label": label, "model": sysctl("hw.model"), "cpu": sysctl("machdep.cpu.brand_string"),
            "cores": sysctl("hw.ncpu"), "memory_bytes": sysctl("hw.memsize"),
            "os": platform.platform(), "java": java[0] if java else None, "commit": commit or None}
    if platform.system() == "Linux":  # sysctl has no hw.* keys there
        cpuinfo = Path("/proc/cpuinfo").read_text()
        name = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.M)
        meminfo = re.search(r"^MemTotal:\s*(\d+) kB", Path("/proc/meminfo").read_text(), re.M)
        product = Path("/sys/class/dmi/id/product_name")
        info.update({"model": product.read_text().strip() if product.exists() else None,
                     "cpu": name[1].strip() if name else None, "cores": str(os.cpu_count()),
                     "memory_bytes": str(int(meminfo[1]) * 1024) if meminfo else None})
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, action="append",
                        help="Mined manifest (repeatable; default: every .work/mined/*/manifest.json)")
    parser.add_argument("--work", type=Path, default=ROOT / ".work" / "mined-eval")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--limit-states", type=int, default=250_000)
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--timing-only", action="store_true")
    parser.add_argument("--shard", help="Only shard i of n, given as i/n: validation takes sequences i, i+n, ...; "
                        "timing takes a size-balanced share, so machines can split the work")
    parser.add_argument("--machine", default="local",
                        help="Label recorded on every timing row (e.g. A or B); paired ratios never mix machines")
    parser.add_argument("--correctness", type=Path, action="append", default=[],
                        help="Extra stock-TLC correctness file(s), e.g. results/mined/correctness.json")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    manifests = [path.resolve() for path in args.manifest] if args.manifest else sorted(
        (ROOT / ".work" / "mined").glob("*/manifest.json"))
    corpus = list(sequences(manifests, args.limit_states))
    print(f"{len(corpus)} sequences, {sum(len(paths) for _, paths, _ in corpus)} revisions", flush=True)

    # Shards write their own files; every file is merged when loading.
    correctness = {}
    for part in [*args.correctness, *sorted(work.glob("correctness*.json"))]:
        correctness.update(json.loads(part.read_text()))
    shard = tuple(map(int, args.shard.split("/"))) if args.shard else None
    correctness_path = work / (f"correctness-{shard[0]}.json" if shard else "correctness.json")
    own = json.loads(correctness_path.read_text()) if correctness_path.exists() else {}
    if not args.timing_only:
        for index, (name, paths, _) in enumerate(corpus):
            if shard and index % shard[1] != shard[0]:
                continue
            if name in correctness:
                continue
            evidence = validate(paths, work / "validation" / name.replace("/", "__"),
                                modes=CORRECTNESS_MODES)
            correctness[name] = own[name] = evidence
            correctness_path.write_text(json.dumps(own, indent=2) + "\n")
            print(f"validated {name}: {evidence['revisions']} revisions", flush=True)
    if args.validate_only:
        return

    if shard:
        corpus = balanced_share(corpus, *shard)
        print(f"shard {shard[0]}/{shard[1]}: {len(corpus)} sequences", flush=True)
    # Sources, not class files: two machines with different JDK builds compile the same checker.
    sources = sorted((ROOT / "verification").rglob("*.java"))
    manifest = {"seed": SEED, "variants": [list(map(str, v[:2])) + [list(v[2])] for v in VARIANTS],
                "checker": digest(sources), "dependencies": digest([ROOT / ".deps" / "tla2tools.jar"]),
                "machine": machine_info(args.machine),
                "inputs": {name: digest([p for pair in paths for p in pair]) for name, paths, _ in corpus}}
    suffix = f"-{shard[0]}" if shard else ""
    manifest_path = work / f"timing-manifest{suffix}.json"
    table = work / f"timings{suffix}.jsonl"
    if table.exists() and json.loads(manifest_path.read_text()) != manifest:
        raise RuntimeError("Timing cohort differs from the recorded binaries or inputs; use a new --work")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    done = set()
    if table.exists():
        for line in table.read_text().splitlines():
            row = json.loads(line)
            done.add((row["workload"], row["mode"], row["repeat"]))
    randomizer = random.Random(SEED)
    with table.open("a") as output:
        for repetition in range(args.repeat):
            for name, paths, _ in corpus:
                order = list(VARIANTS)
                randomizer.shuffle(order)
                for label, mode, options in order:
                    if (name, label, repetition) in done:
                        continue
                    destination = work / "timings" / name.replace("/", "__") / str(repetition) / label
                    if mode == "stock_tlc":
                        row = stock_tlc(paths, destination, options[0])
                    elif mode.endswith("_commit"):
                        row = commit_workflow(mode.removesuffix("_commit"), paths, destination, options,
                                              persistent=mode == "projected_commit")
                    else:
                        row = performance(mode, paths, destination, options)
                    if row["status"] != "ok":
                        raise RuntimeError(f"{name} {label} {repetition}: {row['status']}")
                    oracle = correctness.get(name, {}).get("stock")
                    if oracle:
                        for result, expected in zip(row["revisions"], oracle, strict=True):
                            if result["states"] != expected["states"] or (not result["violations"]) != expected["safe"]:
                                raise RuntimeError(f"Timing run disagreed with stock TLC: {name} {label}")
                    row.update({"workload": name, "mode": label, "repeat": repetition, "order_seed": SEED,
                                "machine": args.machine})
                    output.write(json.dumps(row, separators=(",", ":")) + "\n")
                    output.flush()
            print(f"timing repetition {repetition + 1}/{args.repeat} complete", flush=True)


if __name__ == "__main__":
    main()
