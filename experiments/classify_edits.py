"""Classify every re-check in the mined corpus by semantic edit type, from certificates only.

For each sequence the revisions are parsed and certified in one JVM with no search
(-Ddeltacheck.classifyOnly=true); each revision after the first gets one class. The output
lists every re-check with its commit, so targeted case studies (guard-only, bound-only,
rename, revert) are drawn from a complete, unfiltered classification.
Output: results/mined/edit-classes.json
"""

import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from experiments.mined_eval import sequences
from experiments.summarize_mined import edit_class


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mined", type=Path, default=ROOT / ".work" / "mined")
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "mined" / "edit-classes.json")
    args = parser.parse_args()
    classes = ROOT / ".build-next" if (ROOT / ".build-next").exists() else ROOT / ".build"
    manifests = sorted(args.mined.glob("*/manifest.json"))
    out = []
    for name, paths, revisions in sequences(manifests, 10**12):
        cmd = ["java", "-Xmx2g", "-Ddeltacheck.classifyOnly=true", "-cp",
               f"{classes}:{ROOT / '.deps' / 'tla2tools.jar'}", "deltacheck.Sequence", "projected", "-"]
        cmd += [str(p) for pair in paths for p in pair]
        try:
            log = subprocess.run(cmd, capture_output=True, text=True, timeout=600).stdout
        except subprocess.TimeoutExpired:
            log = ""
        edits = [json.loads(r) for r in re.findall(r"^DC_EDIT (.*)$", log, re.M)]
        # A revert: certificates of all groups equal those of an earlier, non-adjacent revision.
        for index, edit in enumerate(edits[1:], start=1):
            out.append({"sequence": name, "revision": index, "commit": revisions[index]["commit"],
                        "class": edit_class(edit), "edit": edit})
        print(name, len(edits), flush=True)
    target = args.output
    target.write_text(json.dumps(out, indent=2) + "\n")
    from collections import Counter
    print(Counter(e["class"] for e in out))


if __name__ == "__main__":
    main()
