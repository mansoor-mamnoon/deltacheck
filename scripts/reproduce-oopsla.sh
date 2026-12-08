#!/usr/bin/env bash
# Regenerate every result in paper/oopsla.tex from pinned inputs.
# Stages can be selected: ./scripts/reproduce-oopsla.sh proofs translation suite compact persist mutants mine edits
#   mined history profile large targeted paper
set -euo pipefail
cd "$(dirname "$0")/.."
stages=("${@:-proofs translation suite compact persist mutants mine edits mined history profile large targeted paper}")
stages=(${stages[@]})
has() { [[ " ${stages[*]} " == *" $1 "* ]]; }

./scripts/build.sh

if has proofs; then
    if command -v lean >/dev/null; then theory/lean/check.sh; else
        echo "lean not found; install elan and leanprover/lean4:v4.15.0 to check theory/lean" >&2; fi
fi
if has translation; then
    # Java's whole-action keys against the Lean core, on the suite and mined inputs.
    [[ -d .work/validation ]] || python3 tests/differential.py
    [[ -d .work/mined ]] || { mkdir -p .work && tar -xzf results/mined/inputs.tar.gz -C .work; }
    python3 tests/translation_validate.py --suite .work/validation
    for mutant in drop-read extra-copy primed-copy-not-read ignore-overrides; do
        python3 tests/translation_validate.py --suite .work/validation --mutant "$mutant" || true
    done
fi
if has suite; then
    python3 tests/differential.py
    mkdir -p results/validation && cp .work/validation/summary.json results/validation/summary.json
fi
if has compact; then
    # The compact exact state store, in the eight modes that run on it.
    DELTACHECK_JAVA_OPTS="-Ddeltacheck.compact=true" \
    DELTACHECK_MODES=full,fresh_exact,exact,fresh_projected,projected,projected_coarse,projected_bounded,graph \
        python3 tests/differential.py --work .work/compact-suite
fi
if has persist; then
    # Every revision in its own JVM through the persistent store.
    DELTACHECK_PROCESS_PER_REVISION=1 python3 tests/differential.py --work .work/persist-suite \
        --only witnesses --only keys --only configuration --only primed --only modules \
        --only constraints --only bounds --only targeted --only tlc --only random --only interning
    mkdir -p results/validation && cp .work/persist-suite/summary.json results/validation/persist-summary.json
fi
if has mutants; then python3 tests/mutants.py; fi
if has mine; then
    for source in examples mongo tidb etcd; do
        # MINE_REPLAY=1 materializes exactly the archived revisions (acceptance under the
        # 60 s reference limit otherwise depends on the machine's speed).
        replay=()
        if [[ "${MINE_REPLAY:-0}" == 1 ]]; then replay=(--replay "results/mined/$source-manifest.json"); fi
        python3 benchmarks/mine_history.py --source "$source" --timeout 60 "${replay[@]}"
    done
fi
if has edits; then
    for source in examples mongo tidb etcd vanlightly-kafka vanlightly-raft vanlightly-bookkeeper vanlightly-vsr ceph; do
        python3 benchmarks/mine_history.py --source "$source" --no-run --output ".work/all-revisions/$source"
    done
    python3 experiments/classify_edits.py --mined .work/all-revisions --output results/mined/edit-classes-all.json
    python3 experiments/classify_edits.py
fi
if has mined; then
    DELTACHECK_TIMEOUT=1800 python3 experiments/mined_eval.py --validate-only
    # Defaults match the archived cohorts: 2 mined repetitions; 7, 3 and 7 for MongoDB, TiDB, FLASH.
    python3 experiments/mined_eval.py --timing-only --repeat "${MINED_REPEAT:-2}"
    python3 experiments/summarize_mined.py
    "${PLOT_PYTHON:-python3}" experiments/plot_mined.py
    mkdir -p results/mined && cp .work/mined-eval/timings.jsonl results/mined/
    for source in .work/mined/*/; do cp "$source/manifest.json" "results/mined/$(basename "$source")-manifest.json"; done
fi
if has history; then
    for model in mongo tidb flash; do
        work=".work/historical/$model-oopsla"
        default=7; [[ "$model" == tidb ]] && default=3
        repeat="${HISTORY_REPEAT:-$default}"
        python3 experiments/replay_history.py --model "$model" --repeat "$repeat" --work "$work"
        mkdir -p "results/historical/$model"
        cp "$work/correctness.json" "$work/timings.jsonl" "results/historical/$model/"
        (cd experiments && python3 summarize_history.py "../$work" --repeat "$repeat") \
            > "results/historical/$model/summary.json"
    done
fi
if has profile; then python3 experiments/profile.py --repeat "${PROFILE_REPEAT:-5}"; fi
if has large; then python3 experiments/large.py --heap "${LARGE_HEAP:-10g}"; fi
if has targeted; then python3 experiments/targeted.py; fi
if has paper; then
    python3 experiments/paper_tables.py
    mkdir -p .work/render .deps/tex-cache
    (cd paper && XDG_CACHE_HOME="$PWD/../.deps/tex-cache" tectonic --keep-logs --outdir ../.work/render oopsla.tex)
    cp .work/render/oopsla.pdf paper/oopsla.pdf
fi
