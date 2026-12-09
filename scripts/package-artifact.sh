#!/usr/bin/env bash
# Build an anonymized artifact archive for double-blind review from the committed tree.
# Output: dist/deltacheck-artifact.tar.gz and its SHA-256. The script fails if any
# identifying string survives. Upload the archive (e.g. to Zenodo) to obtain a DOI.
set -euo pipefail
cd "$(dirname "$0")/.."
out=dist
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
mkdir -p "$out"
git archive --format=tar --prefix=deltacheck-artifact/ HEAD | tar -x -C "$stage"
root="$stage/deltacheck-artifact"

# This script names the identifying strings it checks for, so it is not shipped.
rm "$root/scripts/package-artifact.sh"
# Class presentation material names the presenter and is not part of the artifact.
rm -rf "$root/presentation"

# Remove the contributor section from the README and repository links from every document.
python3 - "$root" <<'EOF'
import re, sys
from pathlib import Path
root = Path(sys.argv[1])
for path in root.rglob("*.md"):
    text = path.read_text()
    if path == root / "README.md":
        text = re.sub(r"(?ms)^## Contributors\n.*?(?=^## |\Z)", "", text)
        text = re.sub(r"(?m)^.*presentation/.*\n", "", text)
    text = re.sub(r"https://github\.com/[^/\s)]+/deltacheck[^\s)`]*", "<anonymized repository>", text)
    path.write_text(text)
EOF

# Every identifying string must be gone. Extend this list when contributors change.
patterns="${ANONYMIZE_PATTERNS:-mansoor|mamnoon|nydhruva|vignesh|CaptMD|muneer}"
if grep -r -l -i -E "$patterns" "$root"; then
    echo "Identifying strings remain in the files above" >&2
    exit 1
fi
tar -C "$stage" -czf "$out/deltacheck-artifact.tar.gz" deltacheck-artifact
shasum -a 256 "$out/deltacheck-artifact.tar.gz" | tee "$out/deltacheck-artifact.tar.gz.sha256"
