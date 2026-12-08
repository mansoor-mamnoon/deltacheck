# DeltaCheck

DeltaCheck re-verifies evolving TLA+ specifications. It reuses TLC's successor
computations across revisions when a certificate, computed from the resolved source
text, proves that the reused object is unchanged. Five objects are reused separately:
projected effect rows keyed by witness values, guards (always re-evaluated), target
restrictions (primed bounds and TLC `CONSTRAINT`s), filtered adjacency rows, and
reachability witnesses. Tables are stored by certificate, so they survive renames and
reverts.

**OOPSLA manuscript:** [paper/oopsla.tex](paper/oopsla.tex) (build with
`./scripts/reproduce-oopsla.sh paper`). Status and limits: [STATUS.md](STATUS.md).

| Evidence | Result |
| --- | --- |
| Lean 4 proofs | Memo restoration, bound and constraint factoring, guard/effect plans, store validity across revisions, witness-repair exactness ([theory/lean](theory/lean/README.md)) |
| Differential suite | 148 revisions in 16 series × 10 modes agree with stock TLC on states, edges and verdicts |
| Fault injection | 12 of 13 certificate and store mutants killed; the survivor is believed equivalent |
| Mined histories | 53 sequences (221 revisions) from TLA+ Examples and PingCAP, all validated against stock TLC. 63% of groups certified; 81 of 168 re-checks need no action evaluation; retention 1.31× fresh projection by geometric mean (up to 7.38×) ([results/mined](results/mined/)) |
| MongoDB SERVER-47430 | Revised model checked with 0 action evaluations; re-check 2.54× fresh projection and about 8× one-worker stock TLC |
| TiDB, FLASH | Adverse case and control: reuse does not pay when edits rewrite the main actions |

Acceptance at any venue is decided by peer review. Submission still requires an
independent human review of the proofs, code and measurements.

Earlier technical-report material (630 timing runs on controlled sequences) remains
available:
- [Technical report PDF](paper/paper.pdf), [final report](FINAL_REPORT.md), [research log](RESEARCH_LOG.md)
- [Specification provenance](specs/README.md), [soundness argument](theory/correctness.md), and [literature audit](literature/related_work.md)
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
  12 of 13 mutants are killed. The survivor drops module qualifiers from source slices;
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

### Reproducing the OOPSLA evidence

    ./scripts/reproduce-oopsla.sh                 # every stage
    ./scripts/reproduce-oopsla.sh suite mutants   # selected stages

The stages are `proofs`, `suite`, `mutants`, `mine`, `mined`, `history` and `paper`.
Each writes its archived outputs under `results/`, and `paper` regenerates
`paper/generated/` and `paper/oopsla.pdf` from them.

### Before submission

Artifact-evaluation instructions are in [ARTIFACT.md](ARTIFACT.md).
`./scripts/package-artifact.sh` builds `dist/deltacheck-artifact.tar.gz`, an
anonymized archive of the committed tree. The archive is tested: it builds, passes the
smoke test, checks the Lean proofs and regenerates the paper with no placeholders. Three
steps remain for the authors, because they cannot be done from this repository: upload
that archive (for example to Zenodo) to obtain a DOI for the data-availability
statement, review the proofs, code and measurements independently, and approve the
generative-AI disclosure in the manuscript. The OOPSLA 2027 Round 2 deadline is
7 April 2027 (AoE).

Acceptance at any venue depends on external peer review. This repository can only
make the evidence complete and reproducible.

## Contributors

- Vignesh Nydhruva ([CaptMD-11](https://github.com/CaptMD-11))

See the [AI assistance and academic integrity disclosure](literature/integrity.md).
