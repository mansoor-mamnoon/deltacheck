#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .deps .build
jar=.deps/tla2tools.jar
checksum=28db9aefb82351b746c3d87cfab58a9c82ae704ebcc9ee7544b79e68462d6f1b
verify() { printf '%s  %s\n' "$checksum" "$1" | shasum -a 256 -c -; }
if [[ ! -f "$jar" ]]; then
    trap 'rm -f "$jar.part"' EXIT
    curl --fail --silent --show-error --location --max-time 120 \
        https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar -o "$jar.part"
    verify "$jar.part"
    mv "$jar.part" "$jar"
fi
verify "$jar"
