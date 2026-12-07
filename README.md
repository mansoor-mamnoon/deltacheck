# DeltaCheck

> **Research status (7 December 2026):** active OOPSLA-oriented research branch, not a
submission-ready or accepted paper. The published project report and its claims are
unchanged. Historical-revision evidence and an anonymous working manuscript are being
developed on `oopsla/revision-evidence`.

DeltaCheck checks successive finite TLA+ safety models with TLC's evaluator. It supports exact and projected successor reuse, retained adjacency rows, and reachability repair based on surviving paths. The artifact compares each method with fresh traversal and uses a separate stock TLC process to check complete reachable-state sets, edge sets, and safety verdicts.

In 630 local timing runs, retained projection delivered up to 1.88× the speed of full traversal. On that workload, retaining projections across edits improved on fresh projection by 1.05×. Stock TLC agreed on all 103 tested revisions.

- [Research paper PDF](paper/paper.pdf) and [LaTeX sources](paper/)
- [Final report](FINAL_REPORT.md), [status](STATUS.md), and [research log](RESEARCH_LOG.md)
- [Specification provenance](specs/README.md), [soundness argument](theory/correctness.md), and [literature audit](literature/related_work.md)
- [Graduate presentation PDF](presentation/slides.pdf), [speaker notes](presentation/notes.md), and [technical defense](presentation/technical-defense.md)
- [Raw measurements and correctness evidence](results/raw/) and [processed results](results/processed/)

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

Inputs use TLC INIT and NEXT with state invariants and CHECK_DEADLOCK FALSE. The checker requires finite state values and supports neither symmetry, TLC constraints, nor temporal properties through this entry point. Uncertified action definitions and shapes use fresh TLC evaluation. Cache and graph state live in one JVM per revision sequence.

## Historical protocol replay

The historical-revision extension now includes pinned MongoDB, FLASH, and TiDB protocol
revision series, with provenance and replay instructions in
[Historical replay and provenance](specs/HISTORICAL_REPLAY.md). The MongoDB vote-guard
edit and FLASH cache-coherence change have paired measurements; MongoDB's bounded
reachable state and edge sets were independently matched against stock TLC. FLASH acts
as a no-semantic-change control. TiDB's three-revision series is implemented, but its
full independent validation and paired performance analysis are still in progress.

Additional bounded checks exercise target-predicate factoring, including shrink,
re-expansion, and predicate edits. The bounded TLA+ model explored 16,384 cases and
includes a negative control that exposes stale filtered adjacency. See
[the target-factoring argument and limits](theory/target-predicate-factoring.md).

## Current research work

### Completed on this branch

- Added pinned, reproducible historical revision material for MongoDB, FLASH, and TiDB.
- Recorded seven paired MongoDB timing rounds and seven FLASH control rounds across
  the documented verification modes; local raw records and manifests are under
  `.work/historical/mongo-replay/` and `.work/historical/flash-replay/` (these generated
  work directories are not committed; use the replay commands to reproduce them).
- Independently checked the bounded MongoDB parent and child graphs against stock TLC:
  39,952 states / 190,831 edges and 34,024 states / 158,302 edges, respectively; the
  configured `ElectionSafety` invariant held in both revisions.
- Added a bounded target-predicate factoring model and its negative control, plus
  documentation of the proof assumptions and unsupported cases.
- Audited close prior work and documented the novelty and OOPSLA-suitability concerns
  in `literature/` and `reviews/`.
- Started `paper/oopsla.tex` and its bibliography as an anonymous working manuscript.
  These are a draft, not a reviewed, final, or submission-ready paper.

### In progress

- TiDB historical replay: complete stock-TLC graph validation for all revisions and
  finish paired comparisons that separate graph repair from retained memoization.
- A guarded witness-factoring prototype in Java is currently unvalidated and disabled
  by default (`-Ddeltacheck.factorGuards=true` opts into it). Do not use it for research
  claims until it passes adversarial differential checks and the real MongoDB case is
  independently matched against stock TLC.
- Strengthen the manuscript's closest-work comparison, algorithm statement, and
  evaluation after the remaining evidence is available. No claim here guarantees
  OOPSLA acceptance.

### Next steps

1. Finish and archive TiDB validation and all paired raw results; update the evidence
   tables from generated data only.
2. Differentially validate the guarded witness-factoring prototype, including multiple
   witnesses, disabled guards, nondeterminism, helper edits, and fallback behavior; fix
   or remove it based on the results.
3. Re-run the complete correctness regression suite on the final source state and
   record exact commands, tool versions, and outcomes.
4. Reassess novelty against the audited incremental model-checking literature, then
   revise the contribution and paper claims to match the proven and measured result.
5. Compile and inspect the manuscript PDF, update figures/tables and reproducibility
   instructions, and obtain independent human review before any submission.

The branch is pushed separately from `main`; its commits are intentionally small so
that the research history and evidence can be reviewed incrementally.

## Contributors

- Vignesh Nydhruva ([CaptMD-11](https://github.com/CaptMD-11))

See the [AI assistance and academic integrity disclosure](literature/integrity.md).
