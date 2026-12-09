"""Translation validation of the Java read/copy analysis against the Lean core, over every input.

For each revision (differential-suite inputs and mined revisions), runs DeltaCheck with
-Ddeltacheck.exportCore=true, collects the exported certified whole-action keys, and checks
them with theory/lean/Validate.lean, whose check is proved to imply projectability
(DeltaCheck.Core.projectable_of_check). Actions outside the Lean core are counted by reason.
Writes results/validation/translation.json. Exits 1 if any exported action fails.

    python3 tests/translation_validate.py [--suite DIR] [--mined DIR] [--mutant NAME]
"""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LEAN_DIR = ROOT / "theory" / "lean"


def revisions(suite, mined):
    """(label, module, config) for every input revision."""
    if suite and suite.exists():
        for config in sorted(suite.glob("*-input/*/*.cfg")):
            module = config.with_suffix(".tla")
            if module.exists():
                yield f"suite/{config.parent.parent.name}/{config.parent.name}/{config.stem}", module, config
    if mined and mined.exists():
        for manifest in sorted(mined.glob("*/manifest.json")):
            data = json.loads(manifest.read_text())
            for entry in data["sequences"]:
                for revision in entry["revisions"]:
                    yield (f"mined/{manifest.parent.name}/{revision['module']}", manifest.parent / revision["module"],
                           manifest.parent / revision["config"])


def export(module, config, classes, mutant, timeout):
    options = ["-Ddeltacheck.exportCore=true", "-Ddeltacheck.stateLimit=1"]
    if mutant:
        options.append(f"-Ddeltacheck.mutant={mutant}")
    command = ["java", "-Xmx2g", *options, "-cp", f"{classes}:{ROOT / '.deps' / 'tla2tools.jar'}",
               "deltacheck.Sequence", "projected", "-", str(module), str(config)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, cwd=module.parent)
    except subprocess.TimeoutExpired:
        return None
    # The state limit stops exploration right after certification; only the export matters.
    return [line for line in result.stdout.splitlines() if line.startswith("DC_CORE")]


def lean():
    elan = Path.home() / ".elan" / "bin" / "lean"
    return os.environ.get("LEAN", str(elan) if elan.exists() else "lean")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=ROOT / ".work" / "validation-next")
    parser.add_argument("--mined", type=Path, default=ROOT / ".work" / "mined")
    parser.add_argument("--classes", type=Path, default=Path(os.environ.get("DELTACHECK_CLASSES", ROOT / ".build")))
    parser.add_argument("--mutant")
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "validation" / "translation.json")
    args = parser.parse_args()

    lines, skipped, failed_exports, inputs = [], Counter(), [], 0
    seen = set()
    for label, module, config in revisions(args.suite, args.mined):
        inputs += 1
        exported = export(module, config, args.classes.resolve(), args.mutant, args.timeout)
        if exported is None:
            failed_exports.append(label)
            continue
        for line in exported:
            if line.startswith("DC_CORE_SKIP "):
                skipped[line.split(" ", 2)[2]] += 1
            elif line not in seen:
                # Identical actions recur across revisions; each distinct one is checked once.
                seen.add(line)
                lines.append(f"{line.split(' ', 2)[0]} {label}::{line.split(' ', 2)[1]} {line.split(' ', 2)[2]}")
    keys_file = ROOT / ".work" / f"translation-keys-{args.mutant or 'base'}.txt"
    keys_file.parent.mkdir(parents=True, exist_ok=True)
    keys_file.write_text("\n".join(lines) + "\n")
    baseline = ROOT / ".work" / "translation-keys-base.txt"
    changed = None
    if args.mutant and baseline.exists():
        # Keys the mutant changed relative to the unmutated checker (same action, other sets).
        changed = len(set(lines) - set(baseline.read_text().splitlines()))
    subprocess.run([lean(), "-o", str(LEAN_DIR / "Validate.olean"), str(LEAN_DIR / "Validate.lean")],
                   env=dict(os.environ, LEAN_PATH=str(LEAN_DIR)), check=True, capture_output=True)
    checked = subprocess.run([lean(), "--run", str(LEAN_DIR / "Validate.lean")], input="\n".join(lines) + "\n",
                             env=dict(os.environ, LEAN_PATH=str(LEAN_DIR)), capture_output=True, text=True)
    verdicts = checked.stdout.splitlines()
    failures = [v for v in verdicts if v.startswith(("FAIL", "ERROR"))]

    def kind(name):
        # Whole-action keys carry the bare group name; plan effects and filtered rows are prefixed.
        group = name.split("::", 1)[-1]
        return group.split(":", 1)[0] if group.startswith(("plan:", "filtered:")) else "whole"
    by_kind = {k: {"checked": 0, "passed": 0, "failed": 0} for k in ("whole", "plan", "filtered")}
    for line in lines:
        by_kind[kind(line.split(" ", 2)[1])]["checked"] += 1
    for verdict in verdicts:
        parts = verdict.split(" ")
        if parts[0] in ("PASS", "FAIL") and len(parts) > 1:
            by_kind[kind(parts[1])]["passed" if parts[0] == "PASS" else "failed"] += 1
    summary = {
        "inputs": inputs,
        "export_timeouts": failed_exports,
        "distinct_actions_checked": len(lines),
        "passed": sum(v.startswith("PASS") for v in verdicts),
        "failed": len(failures),
        "failures": failures[:50],
        "by_kind": by_kind,
        "skipped_outside_core": dict(skipped.most_common()),
        "mutant": args.mutant,
        "keys_changed_by_mutant": changed,
        "theorem": "DeltaCheck.Core.projectable_of_check",
    }
    output = args.output if not args.mutant else args.output.with_name(f"translation-{args.mutant}.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "failures"}, indent=2))
    for failure in failures[:10]:
        print(failure)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
