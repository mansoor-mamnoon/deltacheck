# Artifact: Certified Semantic Memoization for Re-Verifying Evolving TLA+ Specifications

This artifact supports every claim in the paper. Every number in the paper is read from
`results/` by `experiments/paper_tables.py`; nothing in the manuscript is typed by hand.

## Requirements

- Java 21 (tested with OpenJDK 21.0.3) and Python 3.11. The TLC 1.8.0 JAR is downloaded
  and checked against its SHA-256 by `scripts/setup.sh`.
- For the proofs: Lean 4 `leanprover/lean4:v4.15.0`, core library only (no Mathlib).
- For figures and PDFs: Matplotlib 3.9.2 (`experiments/requirements.txt`) and Tectonic.
- Network access to GitHub to fetch the pinned upstream specifications (the miner uses
  blobless clones; `MINE_REPLAY=1` replays an archived manifest exactly).
- 16 GiB RAM is enough. Checker JVMs use at most 2 GiB of heap, except the committed-configuration
  workloads (`large`), which use up to 10 GiB with memory-mapped state stores and tables.

## Kick the tires (about 10 minutes)

    ./scripts/smoke.sh                                   # build, one stock-TLC comparison
    theory/lean/check.sh                                 # all mechanized theorems and their axioms (seconds)
    python3 tests/differential.py --only witnesses --only configuration
    ./scripts/reproduce-oopsla.sh paper                  # rebuild tables, figure and PDF from results/

## Claims and how to check them

| Claim (paper section) | Command | Time | Archived result |
| --- | --- | --- | --- |
| Reuse theorems hold under the stated hypotheses (§3, §7) | `theory/lean/check.sh` | seconds | `theory/lean/README.md` |
| 152 controlled revisions × 12 modes agree with stock TLC (§6.1) | `./scripts/reproduce-oopsla.sh suite` | ~15 min | `results/validation/summary.json` |
| 16 of 17 certificate/store/table mutants are killed (§6.1, Table 1) | `./scripts/reproduce-oopsla.sh mutants` | ~30 min | `results/mutants.json` |
| Mined corpus: 54 sequences, 224 revisions, validated against stock TLC (§6.2) | `./scripts/reproduce-oopsla.sh mine mined` | hours | `results/mined/` |
| Historical MongoDB, FLASH, TiDB timings (§6.4, Table 3) | `./scripts/reproduce-oopsla.sh history` | hours | `results/historical/` |
| Core analysis and certificates sound for a TLA+ core (§7) | `theory/lean/check.sh` | seconds | `theory/lean/Core.lean` |
| Java's whole-action keys pass the Lean check on every input (§7) | `./scripts/reproduce-oopsla.sh translation` | ~15 min | `results/validation/translation*.json` |
| Compact store agrees with stock TLC (§6.1) | `./scripts/reproduce-oopsla.sh compact` | ~15 min | `.work/compact-suite` |
| One JVM per revision with the persistent store agrees with stock TLC (§6.1) | `./scripts/reproduce-oopsla.sh persist` | ~30 min | `.work/persist-suite` |
| Edit classes of all mined histories (§6.2, Table 2) | `./scripts/reproduce-oopsla.sh edits` | ~20 min | `results/mined/edit-classes*.json` |
| Component profile (§6.6) | `./scripts/reproduce-oopsla.sh profile` | ~1 h | `results/profile.json` |
| Committed-configuration MongoDB workloads (§6.5) | `./scripts/reproduce-oopsla.sh large` | many hours, 16 GiB | `results/large/` |
| Targeted guard-only cases (§6.4) | `./scripts/reproduce-oopsla.sh targeted` | hours | `results/targeted/` |
| Every number, table and figure in the paper | `./scripts/reproduce-oopsla.sh paper` | ~1 min | `paper/generated/` |

Timings depend on the machine. The paper's timings come from one 16 GiB Apple M2 Pro laptop
that was not a dedicated idle machine (`results/split/*/machine.json`). The mined corpus was run
in two halves on it (`./scripts/split-run.sh A|B`, merged by `./scripts/merge-split.sh`; see
`SPLIT.md`), and the merge refuses halves timed with different checker sources. The
deterministic action-evaluation counts in the same files corroborate the timings. Repetition
counts: 3 for the mined corpus (the merge keeps the first 3 of every sequence), and 7, 5 and 7
for MongoDB, TiDB and FLASH. The timing manifests record a digest of the checker sources at timing time. After the
campaign only `verification/incremental/CoreExport.java` changed (commit cf1b118); it runs only
with `-Ddeltacheck.exportCore=true`, which no timed run sets, so a rerun's digest differs but its
timings measure the same code path.

Mining keeps a revision only if full traversal finishes within 60 seconds, so a slower
machine can keep fewer revisions (a 4-core Linux workstation kept 205 of the 212
Examples revisions). `MINE_REPLAY=1 ./scripts/reproduce-oopsla.sh mine` instead
materializes exactly the archived revisions from the pinned commits and checks every
input against the archived digests.

## Layout

- `verification/` — the checker (`incremental/` certificates, plans and store; `graph_repair/`;
  `reference/` traversal on TLC).
- `tests/` — stock-TLC oracle, differential suite, mutation campaign.
- `benchmarks/` — controlled corpus, pinned historical edits, history miner.
- `experiments/` — timing harnesses, summaries, table and figure generation.
- `theory/lean/` — mechanization; `theory/*.md` — prose arguments and bounded TLA+ models.
- `paper/oopsla.tex` — manuscript; `paper/generated/` — generated numbers and tables.

## Debugging aids

`-Ddeltacheck.debug=true` prints each action group's plan and certificate digest and the
reason a revision falls back to native evaluation (`DC_FALLBACK`). Ablation flags:
`factorGuards`, `planOnly`, `contentAddressed`, `factorTargets`, `resetMemo` (all
`-Ddeltacheck.<flag>=...`).
