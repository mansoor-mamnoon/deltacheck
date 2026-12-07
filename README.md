# DeltaCheck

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

The pinned MongoDB vote-guard replay exercises a real change to the election relation. It runs separately from the original report workload. [Historical replay and provenance](specs/HISTORICAL_REPLAY.md)

## Contributors

- Vignesh Nydhruva ([CaptMD-11](https://github.com/CaptMD-11))

See the [AI assistance and academic integrity disclosure](literature/integrity.md).
