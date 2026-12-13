# DeltaCheck

DeltaCheck re-verifies evolving TLA+ specifications. It reuses TLC's successor
computations across revisions when a certificate, computed from the resolved source
text, proves that the reused object is unchanged. Five objects are reused separately:
projected effect rows keyed by witness values, guards (always re-evaluated), target
restrictions (primed bounds and TLC `CONSTRAINT`s), filtered adjacency rows, and
reachability witnesses. Tables are stored by certificate, so they survive renames and
reverts.

## Performance branch

`perf/m2-traversal` starts at `9952fa7069fa` on GitHub main. With a clean working
tree, use one of these commands to switch versions.

| Destination | Command |
| --- | --- |
| Original research checkout | `git switch oopsla/revision-evidence` |
| Exact pre-optimization main revision | `git switch --detach 9952fa7069fa` |
| Optimized engine | `git switch perf/m2-traversal` |

Run `./scripts/build.sh` after switching if you use the research harness. The
launcher below keeps its build separate and checks the source digest on each run.

### Quick start on a 16 GB Mac

Install Java 21 and run a finite safety model. The first invocation fetches and verifies
the pinned TLC jar and builds into `.build-fast/`. Later runs reuse matching classes.

    ./scripts/check.sh specs/generated/fixture/Fixture.tla specs/generated/fixture/Fixture.cfg

Pass more module/config pairs in revision order to reuse work. Read `states`,
`violations` and `trace_length` in each `DC_SEQUENCE` line. A successful process
exit can still report violations. The fixture should report six states and zero violations.
Set `DELTACHECK_GRAPHS=.work/graphs` to export states, edges and counterexamples.

The launcher uses `auto` and Parallel GC. Select storage with `DELTACHECK_ENGINE`.

| Setting | When to use it |
| --- | --- |
| `interned` (default) | Compact states and integer-encoded memo tables for large state spaces |
| `compact` | Compact states with ordinary memo tables for moderate cache sizes |
| `object` | Single-worker in-memory traversal for smaller models, fastest in the Chang–Roberts, TwoPhase and Alternating Bit trials |

    DELTACHECK_ENGINE=object ./scripts/check.sh specs/generated/fixture/Fixture.tla specs/generated/fixture/Fixture.cfg

Defaults are `DELTACHECK_HEAP=6g`, `DELTACHECK_WORKERS=6`,
`DELTACHECK_MEMO=300000` and `DELTACHECK_MAX_STATES=25000000`.
These are ceilings for the JVM heap and search budgets. Actual memory also depends
on value sizes, branching and native allocations. A large model can still exhaust
the heap before reaching the state limit.

### Measured performance

Across all seven original workloads, single-worker `auto` with object storage
achieved a [1.21× geometric mean speedup](results/performance/README.md#original-workloads-with-one-worker)
over main. This comparison used three pairs per workload and covers one mode.
The full original 630-run experiment has not been repeated on this branch.

On a 16 GiB M2 Pro, the median wall time fell in all 15 tested protocol/backend
combinations. Across three paired trials per combination, object mode ran
1.04–1.72× as fast as the base and compact with interned tables ran 1.11–3.04×
as fast. The latter comparison includes six requested workers versus one on the
base. For the MongoDB election pair, median peak RSS with interned tables fell
from 3,087 to 949 MiB. These measurements cover the tested inputs and JVM settings.
A separate single-pair check across all 12 single-worker object modes on TwoPhase
showed 1.11–1.52× speedups. In single-pair scale checks, compact with interned tables took 9.32 s
versus 49.99 s on TiDB and 13.92 s versus 49.55 s on SERVER-45853. See
[all timings, raw runs and commands](results/performance/README.md).

### Engine changes

All search modes skip repeat normalization of unchanged input references, hash
states on demand and avoid building sets for empty or single-successor actions.
Each thread caches hashes of up to 2,048 frozen values by reference. State comparison
still checks value equality on a hash match. Witness enumeration reuses a lookup
buffer per action and snapshots retained keys.
Target predicates still run on every uncached row.

With graph export disabled (`-`), `auto` and `graph` keep the BFS parent tree for
counterexamples and skip per-action adjacency storage. The graph reuse test still
checks roots, schema, row certificates and constraints before rechecking invariants.

Compact search (`-Ddeltacheck.compact=true`) stores each state as two bytes per
variable when its values fit in a per-search dictionary. After 65,536 distinct values,
states with new values use TLC serialization. Set `-Ddeltacheck.packedValues=0` for
serialization throughout or a smaller positive cap for high-cardinality models.
`store_bytes` includes the index, per-state arrays and used payload. It excludes
dictionary values, spare chunk capacity and memo tables. Stored values preserve
representations visible to `ToString`. When IDs or encodings differ, the state
index still uses TLC equality to resolve matching fingerprints. Use peak RSS for process memory.

Compact search grows storage on demand, probes constrained targets once and
streams graph exports during rechecks. The state limit applies to new admitted
states, including initial states. Edges back to known states remain valid at the limit.

For CPU-heavy compact searches, try `-Ddeltacheck.workers=6` (default 1).
After the first 4,096 states, workers expand up to 32 states each per batch. On graph
reuse they evaluate revised invariants in batches of up to 256 states each without
computing successors. A coordinator commits results in BFS order. The `parallel_batches` field
counts batches actually used. Narrow frontiers, models with unknown effects,
profiling and persistent caches use serial evaluation.
When a reuse certificate is unavailable, a separate check follows the selected
operators, including recursive calls and higher-order arguments. It permits concurrent
fresh evaluation of pure definitions without granting reuse. Memo entry
budgets are divided among workers. Duplicated projections can cost time and memory,
so try one worker for small models or workloads with high reuse.

For large memo tables use `-Ddeltacheck.internedTables=true`. Each table now starts
with a 4 KiB chunk for small rows, grows on demand and decodes hits directly from
its buffer. A small identity cache skips repeated fingerprinting of the same
frozen value. Fingerprint matches still require exact equality. Add `-Ddeltacheck.tableDir=.work/tables` for memory-mapped chunks.

### Correctness on this branch

- Fresh stock TLC agreed on reachable states, distinct edges and safety verdicts
  across 156 revisions in 18 series. All 12 object modes and all nine compact modes
  matched (3,276 revision/mode checks). The compact run used interned tables and
  six workers where eligible.
- Compact `auto` matched the archived counts and verdicts on 54 additional histories
  (224 revisions). Those replays checked counts and safety, without exporting graphs.
- Separate JVMs with persistent caches passed 93 checks over 31 revisions in
  `full`, `projected` and `auto`.
- [Validation records](results/performance/validation.json) include the Java source
  tree ID, stock graph sizes and the per-revision replay results. The research tables
  below refer to the older engine and suite.

### Verify and measure

Use Java 21 and Python 3.11. The runtime tests exercise spill boundaries, state limits,
representation-sensitive values, parallel trace order and serial fallback. A
1,048,576-state grid exercises a graph recheck and validates a 2,047-state
counterexample under a 256 MiB heap limit.
`tests/replay_fast.py` runs the archived histories in compact `auto` mode on a
2 GiB heap and compares state counts, violation counts and verdicts to the archived
manifests and TLC results. For a fresh stock-TLC graph comparison, run the
differential tests below.

    ./scripts/build.sh
    python3 tests/runtime.py
    python3 tests/replay_fast.py
    python3 tests/differential.py --work .work/verify-object
    DELTACHECK_JAVA_OPTS="-Ddeltacheck.compact=true -Ddeltacheck.internedTables=true -Ddeltacheck.workers=6" \
      DELTACHECK_MODES=full,fresh_exact,exact,fresh_projected,projected,projected_coarse,projected_bounded,graph,auto \
      python3 tests/differential.py --work .work/verify-packed

Compare the committed branch tip with the base revision.

    python3 experiments/compare_builds.py --output .work/perf/paired.jsonl

The runner compiles both Git revisions in a temporary directory and alternates
fresh 3 GiB JVMs. It reports median elapsed and search time plus peak RSS on macOS
and checks state counts, violations, trace lengths and compact edge counts. Use a new output path for each run. Defaults cover three five-revision
protocols in object, compact and compact with interned tables. Select workloads with
`--case mongo --case flash --case tidb` (pinned downloads), a backend with
`--engine object|compact|interned`, or a mode with `--mode projected`.
Use `--workers 6` to compare the new parallel compact path to the single-worker
base. For the MongoDB SERVER-45853 invariant edit, use `--case raft --engine interned`.
It downloads six checksum-pinned files and applies the same safety configuration
normalization as `experiments/large.py`. The comparison runner uses a 500,000-state
limit for both builds and accepts `--heap 6g` to raise both JVM heap limits.
Graph comparisons against stock TLC are separate (`python3 tests/differential.py`).
Once stock TLC has validated a reference graph, the suite compares identical exports
byte for byte and parses differing exports to check semantic equivalence.

## Archived research results

The measurements below predate this performance branch.

**OOPSLA manuscript:** [paper/oopsla.tex](paper/oopsla.tex) (build with
`./scripts/reproduce-oopsla.sh paper`). Status and limits: [STATUS.md](STATUS.md).

| Evidence | Result |
| --- | --- |
| Lean 4 proofs | Reuse algorithms, plus soundness of the read/copy analysis and certificates for a TLA+ action core, with no `sorry` and standard axioms only ([theory/lean](theory/lean/README.md)) |
| Differential suite | 152 revisions in 17 series × 12 modes (incl. graph reuse and adaptive) agree with stock TLC on states, edges and verdicts |
| Java ↔ Lean | Translation validation: every certified key Java uses on 428 suite and mined revisions (366 distinct: 317 whole-action, 44 plan-effect, 5 filtered-row) passes a Lean check proved to imply projectability (`Core.projectable_of_check`); planted analysis bugs are rejected ([tests/translation_validate.py](tests/translation_validate.py)) |
| Fault injection | 15 of 16 mutants killed; the survivor is believed equivalent |
| Mined histories | 54 sequences (224 revisions) from TLA+ Examples and PingCAP, all validated against stock TLC; 13 variants × 3 repetitions on one M2 Pro. 56% of groups certified; 81 of 170 re-checks need no action evaluation; retention 1.29× fresh projection by geometric mean (95% CI 1.16–1.46, up to 6.64×). Commit workflow 1.16× stock TLC, but cold DeltaCheck is already 1.14×: across processes the store adds 1.02× (CI 0.98–1.08). Graph reuse captures nearly all of retention (projected vs. graph 1.03×); guard plans 0.97×, other ablations ≈1.00× ([results/mined](results/mined/)) |
| MongoDB SERVER-47430 (reduced) | Revised model checked with 0 action evaluations; re-check 1.79× fresh projection (same engine) |
| TiDB, FLASH | Adverse case and control: reuse does not pay when edits rewrite the main actions |
| Scale | Exact compact state store: MongoDB MoveRange at its committed configuration, unreduced (8,497,872 states), matches stock TLC's count. SERVER-45853 (371,368 states, invariant-only edit): child re-check 5.4 s with graph reuse/`auto` vs 108 s stock TLC (1 worker) and 37 s (8 workers); retained projection 33 s. SERVER-47430 at its committed configuration (22.0M / 14.4M states): stock TLC 2,780 s / 2,065 s (1 worker), 640 s / 512 s (8 workers). With object tables DeltaCheck exhausted 16 GiB; with interned tables it completes (5.4–6.5 GiB peak, same state counts), and the guard-only child re-check evaluates no action: 1,392 s (median of 3 runs, 1,100–1,603 s) vs 2,065 s (TLC, 1 worker) and 512 s (TLC, 8 workers), but a cold fresh-projected child run is faster (935 s, median of 3) than the retained one, so at this scale projection pays (full traversal: 2,004 s) and retention does not ([results/large](results/large/)) |
| Resident TLC | Not a sound baseline: a second in-process TLC run reuses the first revision ([experiments/resident_tlc](experiments/resident_tlc/README.md)) |
| Real edits | Every re-check of 122 mined histories classified from certificates ([results/mined/edit-classes-all.json](results/mined/edit-classes-all.json)) |

Acceptance at any venue is decided by peer review.

The final timing campaign was run in two halves ([SPLIT.md](SPLIT.md)), both on the same machine, and merged with `scripts/merge-split.sh`.

Earlier technical-report material (630 timing runs on controlled sequences) remains
available:
- [Technical report PDF](paper/paper.pdf), [final report](FINAL_REPORT.md), [research log](RESEARCH_LOG.md)
- [Specification provenance](specs/README.md), [soundness argument](theory/correctness.md), and [literature audit](literature/related_work.md)
- [Course paper](paper-iclr/main.pdf) (CS 264 final paper; source `paper-iclr/main.tex`)
- [Presentation PDF](presentation/slides.pdf), [speaker notes](presentation/notes.md), and [technical defense](presentation/technical-defense.md)
- [Raw measurements](results/raw/) and [processed results](results/processed/)

## Architecture

![DeltaCheck uses SANY and TLC to certify successor reuse, recomputes exact reachability and safety, and compares results with a separate stock TLC process.](figures/architecture.svg)

The [incremental checker](verification/incremental/) compares transitive action dependencies across revisions to decide which successor computations it can reuse. The [graph repair mode](verification/graph_repair/) uses surviving paths as seeds for reachability. The [differential harness](tests/differential.py) compares complete graphs and safety verdicts against a separate stock TLC traversal.

## Reproduce verification

Java 21 and Python 3.11 are sufficient for the checker and the stock TLC smoke test.

    ./scripts/smoke.sh

For the full run, also install Tectonic and Matplotlib 3.9.2. A local virtual environment keeps plotting dependencies isolated.

    python3 -m venv .deps/plot-env
    source .deps/plot-env/bin/activate
    python -m pip install -r experiments/requirements.txt
    ./scripts/reproduce.sh

The timing runner resumes completed workload, method, and repetition IDs in the committed timing file. For fresh timings, direct the runner to a new output path.

    python3 experiments/run.py --repeat 9 --output .work/new-timings.jsonl

To render that dataset, use a separate checkout and replace its results/raw/timings.jsonl with the completed file before running the analysis and render scripts.

A direct invocation takes an ordered list of module/configuration pairs. Use a dash in place of the graph directory to suppress graph export.

    java -Xmx2g -cp .build:.deps/tla2tools.jar deltacheck.Sequence projected .work/example \
      specs/generated/fixture/Fixture.tla specs/generated/fixture/Fixture.cfg \
      specs/generated/fixture/Fixture.tla specs/generated/fixture/Fixture.cfg

Inputs use TLC INIT and NEXT with state invariants, optional state CONSTRAINTs and CHECK_DEADLOCK FALSE. The checker requires finite state values and supports neither symmetry, action constraints, nor temporal properties through this entry point. Uncertified action definitions and shapes use fresh TLC evaluation. Cache and graph state live in one JVM per revision sequence.

## Historical protocol replay

The historical-revision extension now includes pinned MongoDB, FLASH, and TiDB protocol
revision series, with provenance and replay instructions in
[Historical replay and provenance](specs/HISTORICAL_REPLAY.md). The MongoDB vote-guard
edit, FLASH cache-coherence change and TiDB's three-revision series all have paired
measurements, and their bounded reachable state and edge sets were independently matched
against stock TLC ([results/historical](results/historical/)). FLASH acts as a
no-semantic-change control, and TiDB is the adverse case in which edits rewrite the main
actions.

Additional bounded checks exercise target-predicate factoring, including shrink,
re-expansion, and predicate edits. The bounded TLA+ model explored 16,384 cases and
includes a negative control that exposes stale filtered adjacency. See
[the target-factoring argument and limits](theory/target-predicate-factoring.md).

## Current research work (branch `oopsla/submission`)

### Added on this branch

- **Guard/effect plans (default on).** The certificate compiler peels bounded
  existentials, root operator calls and nullary LETs down to a conjunction. It evaluates
  the leading state-level conjuncts as guards at every source and memoizes only the
  remaining effect, keyed by the effect's projected reads and every peeled symbol's
  value. On the MongoDB SERVER-47430 vote-guard edit, the revised revision now needs
  0 action evaluations. Before, retained projection needed 20,251 and fresh projection
  81,657. Disable with `-Ddeltacheck.factorGuards=false`.
- **Two-level memo.** A planned group first looks up a whole-action table certified by
  its full certificate (one lookup per state) and uses the plan only on a miss. Timing
  MongoDB showed that plans alone lose wall time because they re-evaluate guards for
  every witness at every state. `-Ddeltacheck.planOnly=true` disables the whole-action
  table.
- **Content-addressed memo store.** Tables are keyed by certificate, projection and
  residual, not by action name. Tables a revision no longer uses move to a bounded LRU
  store (`-Ddeltacheck.retiredEntries`, default 300,000 rows), so a later revert or
  rewrap reuses them. Disable with `-Ddeltacheck.contentAddressed=false`.
- **Lean 4 mechanization** of memo restoration, target factoring, guard plans, store
  validity across revision sequences and witness-repair exactness:
  [theory/lean](theory/lean/README.md).
- **Multi-module specifications.** Definitions from modules the root `EXTENDS` in its own
  directory (the common `MCSpec.tla` wrapper pattern) are certified by module-qualified
  source text.
- **TLC state constraints.** `CONSTRAINT` follows TLC: initial states and successors
  outside the constraint are discarded. It is treated as a target restriction, so raw
  rows survive constraint edits.
- **Mined real histories.** `benchmarks/mine_history.py --source {examples,mongo,tidb,etcd}`
  takes every commit that touched a spec's directory in a pinned repository, following
  renames. It normalizes each configuration to the supported safety fragment and keeps
  revisions that finish within the state budget. `experiments/mined_eval.py` validates
  every mined revision against stock TLC and times the variants and ablations.
  `experiments/summarize_mined.py` produces the tables.
- **Mutation campaign.** `python3 tests/mutants.py` injects one certificate or store fault
  at a time (`-Ddeltacheck.mutant=NAME`) and requires the differential suite to detect it.
  15 of 16 mutants are killed. The survivor drops module qualifiers from source slices;
  we believe it is equivalent, and the argument is in
  [results/mutants.json](results/mutants.json). The campaign first exposed an undetected
  key-layout fault, which a new series now covers.
- **TiDB validated.** All ten modes agree with stock TLC on the three-revision TiDB series
  (up to 151,030 states and 1,080,820 edges): [results/historical/tidb](results/historical/tidb/).
- **Stock TLC baseline.** Timing harnesses also run stock TLC once per revision with
  `-continue`, with one worker and with automatic workers.
- **Library imports.** CommunityModules and TLAPS imports are resolved from pinned
  sources, so the checker and stock TLC evaluate the same TLA+ definitions.
- **Certification coverage on real specs.** Diagnosing the mined corpus showed that only
  2.4% of action groups were certified. Whole revisions fell back over tabs, quantified
  `Next` disjuncts, configuration overrides, instances, or constants declared in other
  modules. Every `Next` disjunct is now a group. Overrides (`C <- D`, `D = value`) are
  part of certificates. Instance-derived definitions fall back per group, and lines with
  tabs or non-ASCII text are sliced whole. `-Ddeltacheck.debug=true` prints a
  `DC_FALLBACK` reason. A configuration series and two new mutants cover these cases.
- **Soundness regression found and fixed.** The full differential suite caught an early
  version of the guard planner that omitted inline effect text from certificates. A
  dedicated witness series now reproduces that failure when the fix is reverted.
- Differential suite: 148 revisions × 10 modes agree with stock TLC on complete state
  sets, edge sets and verdicts (`python3 tests/differential.py`, about 4 minutes).
  `DELTACHECK_JAVA_OPTS` passes JVM flags, `--work` selects a work directory, and
  `-Ddeltacheck.debug=true` lists each action group's plan and certificate.

### Large workloads, persistence and baselines

- **Compact exact store** (`-Ddeltacheck.compact=true`, optional `-Ddeltacheck.storeDir`). States
  use packed value IDs or serialized bytes with exact comparison on every index match. `-Ddeltacheck.memoCapacity` lifts the
  300,000-row memo default.
- **Persistent store** (`-Ddeltacheck.cacheDir`, `-Ddeltacheck.cacheBytes`). Memo tables
  survive across JVM processes. Files are versioned and bound to the toolchain identity,
  CRC-checked and written atomically, and eviction is LRU. A corrupt or foreign file is
  discarded.
- **Baselines and adaptive reuse.** Mode `graph` reuses the old graph only when no
  certificate changed. Mode `auto` takes that path when it applies and retained projection
  otherwise.
- **Diagnostics.** `-Ddeltacheck.profile=true` reports per-component time,
  `-Ddeltacheck.classifyOnly=true` classifies edits without searching, and `DC_EDIT` records
  the edit class of every revision.
- **Reviewer response.** [reviews/response-matrix.md](reviews/response-matrix.md) maps each
  reviewer critique to its evidence and states what remains open.

### Reproducing the OOPSLA evidence

    ./scripts/reproduce-oopsla.sh                 # every stage
    ./scripts/reproduce-oopsla.sh suite mutants   # selected stages

The stages are `proofs`, `suite`, `compact`, `persist`, `mutants`, `mine`, `edits`, `mined`,
`history`, `profile`, `large`, `targeted` and `paper`.
Each writes its archived outputs under `results/`, and `paper` regenerates
`paper/generated/` and `paper/oopsla.pdf` from them.

### Before submission

Artifact-evaluation instructions are in [ARTIFACT.md](ARTIFACT.md).
`./scripts/package-artifact.sh` builds `dist/deltacheck-artifact.tar.gz`, an
anonymized archive of the committed tree. The archive is tested: it builds, passes the
smoke test, checks the Lean proofs and regenerates the paper with no placeholders. The authors report that the
proofs, code and measurements have been independently reviewed, and the manuscript's
generative-AI disclosure reflects that. The anonymized archive is submitted to reviewers as
supplementary material; after acceptance, archive it (for example on Zenodo) and add
the DOI to the data-availability statement. The OOPSLA 2027 Round 2 deadline is
7 April 2027 (AoE).

Acceptance at any venue depends on external peer review. This repository can only
make the evidence complete and reproducible.

## Contributors

- Vignesh Nydhruva ([CaptMD-11](https://github.com/CaptMD-11))

See the [AI assistance and academic integrity disclosure](literature/integrity.md).
