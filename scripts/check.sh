#!/usr/bin/env bash
# Run adaptive search with a bounded heap on a 16 GiB laptop.
set -euo pipefail
if (( $# < 2 || $# % 2 )); then
    echo "Usage: $0 (module.tla config.cfg)+" >&2
    exit 2
fi
case "${DELTACHECK_ENGINE:-interned}" in
    object)   compact=false; interned=false ;;
    compact)  compact=true;  interned=false ;;
    interned) compact=true;  interned=true ;;
    *) echo "DELTACHECK_ENGINE must be object, compact or interned" >&2; exit 2 ;;
esac
root=$(cd "$(dirname "$0")/.." && pwd)
jar="$root/.deps/tla2tools.jar"
"$root/scripts/setup.sh" >&2
sources=("$root"/verification/*/*.java)
# Keep the performance build separate from the research harness and other branches.
digest=$(shasum -a 256 "${sources[@]}" "$root/scripts/setup.sh" | shasum -a 256 | cut -d' ' -f1)
classes="$root/.build-fast/$digest"
if [[ ! -f "$classes/.ready" ]]; then
    mkdir -p "$classes"
    javac -cp "$jar" -d "$classes" "${sources[@]}"
    touch "$classes/.ready"
fi
exec java -XX:+UseParallelGC "-Xmx${DELTACHECK_HEAP:-6g}" \
    "-Ddeltacheck.compact=$compact" "-Ddeltacheck.internedTables=$interned" \
    "-Ddeltacheck.workers=${DELTACHECK_WORKERS:-6}" \
    "-Ddeltacheck.stateLimit=${DELTACHECK_MAX_STATES:-25000000}" \
    "-Ddeltacheck.memoCapacity=${DELTACHECK_MEMO:-300000}" \
    -cp "$classes:$jar" deltacheck.Sequence auto "${DELTACHECK_GRAPHS:--}" "$@"
