"""Check the compact launcher's search settings on the archived mined histories."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile

from differential import sequence
from oracle import ROOT

sys.path.insert(0, str(ROOT))
from experiments.mined_eval import sequences


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--work", type=Path, default=ROOT / ".work/replay-fast")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    archive = ROOT / "results/mined"
    stock = json.loads((archive / "correctness.json").read_text())
    # Long histories can exceed the single-revision smoke timeout on a laptop.
    os.environ.setdefault("DELTACHECK_TIMEOUT", "900")
    os.environ["DELTACHECK_JAVA_OPTS"] = (
        f"-Ddeltacheck.workers={args.workers} -Ddeltacheck.compact=true -Ddeltacheck.internedTables=true")
    seen = set()
    count = batches = 0
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        with tarfile.open(archive / "inputs.tar.gz") as inputs:
            # This archive needs only regular files and directories.
            for entry in inputs:
                if not (entry.isfile() or entry.isdir()) or not (Path(tmp) / entry.name).resolve().is_relative_to(tmp):
                    raise ValueError(entry.name)
                inputs.extract(entry, tmp)
        manifests = sorted(Path(tmp).glob("mined/*/manifest.json"))
        for name, paths, revisions in sequences(manifests, 250_000):
            for (module, config), revision in zip(paths, revisions, strict=True):
                for path, field in [(module, "module_sha256"), (config, "config_sha256")]:
                    if sha256(path.read_bytes()).hexdigest() != revision[field]:
                        raise ValueError(f"Unexpected input: {path}")
            rows = sequence("auto", paths, work / name, export=False)
            for row, revision, oracle in zip(rows, revisions, stock[name]["stock"], strict=True):
                if (row["states"] != oracle["states"] or row["violations"] != revision["violations"]
                        or (row["violations"] == 0) != oracle["safe"]):
                    raise AssertionError((name, row, revision, oracle))
                count += 1
                batches += row["parallel_batches"]
            seen.add(name)
            print(f"{name}: {len(rows)} revisions", flush=True)
    if seen != set(stock):
        raise AssertionError(seen ^ set(stock))
    print(f"Passed {len(seen)} histories, {count} revisions, {batches} parallel batches")


if __name__ == "__main__":
    main()
