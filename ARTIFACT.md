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
- 16 GiB RAM is enough; each checker JVM uses at most 2 GiB of heap.

## Kick the tires (about 10 minutes)

    ./scripts/smoke.sh                                   # build, one stock-TLC comparison
    lean theory/lean/DeltaCheck.lean                     # all mechanized theorems (seconds)
    python3 tests/differential.py --only witnesses --only configuration
    ./scripts/reproduce-oopsla.sh paper                  # rebuild tables, figure and PDF from results/

## Claims and how to check them

| Claim (paper section) | Command | Time | Archived result |
| --- | --- | --- | --- |
| Reuse theorems hold under the stated hypotheses (§3, §7) | `lean theory/lean/DeltaCheck.lean` | seconds | `theory/lean/README.md` |
| 148 controlled revisions × 10 modes agree with stock TLC (§6.1) | `./scripts/reproduce-oopsla.sh suite` | ~15 min | `results/validation/summary.json` |
| 12 of 13 certificate/store mutants are killed (§6.1, Table 1) | `./scripts/reproduce-oopsla.sh mutants` | ~30 min | `results/mutants.json` |
| Mined corpus: 53 sequences, 221 revisions, validated against stock TLC (§6.2) | `./scripts/reproduce-oopsla.sh mine mined` | hours | `results/mined/` |
| Historical MongoDB, FLASH, TiDB timings (§6.4, Table 3) | `./scripts/reproduce-oopsla.sh history` | hours | `results/historical/` |
| Every number, table and figure in the paper | `./scripts/reproduce-oopsla.sh paper` | ~1 min | `paper/generated/` |

Timings depend on the machine; the paper's numbers come from one Apple M2 Pro
workstation that was also in interactive use. Ratios are paired within repetitions, and
the deterministic action-evaluation counts in the same files corroborate them.
The default repetition counts match the archive (2 for the mined corpus; 7, 3 and 7 for
MongoDB, TiDB and FLASH); `MINED_REPEAT` and `HISTORY_REPEAT` override them.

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
