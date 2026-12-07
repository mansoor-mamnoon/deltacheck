#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
project="$PWD"
mkdir -p .deps/tex-cache .work/render
export XDG_CACHE_HOME="$project/.deps/tex-cache"
export SOURCE_DATE_EPOCH=1796668067
(cd paper && tectonic --keep-logs --outdir "$project/.work/render" main.tex)
cp .work/render/main.pdf paper/paper.pdf
(cd presentation && tectonic --keep-logs --outdir "$project/.work/render" slides.tex)
cp .work/render/slides.pdf presentation/slides.pdf
