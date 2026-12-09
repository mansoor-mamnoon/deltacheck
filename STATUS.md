# Research status

Branch `oopsla/submission` (merged into `main`), 8 December 2026.

- **Stage:** OOPSLA-format anonymous manuscript ([paper/oopsla.tex](paper/oopsla.tex)) with an
  artifact that regenerates every number, table and figure (`scripts/reproduce-oopsla.sh`), and
  an anonymized archive (`scripts/package-artifact.sh`). The authors report that the proofs, code
  and measurements have been independently reviewed. A DOI is added after acceptance.
- **Measurements complete:** mined corpus 54 sequences × 13 variants × 3 repetitions on one M2
  Pro (run in two halves, identical checker digest), MongoDB/FLASH (7) and TiDB (5) histories,
  committed-configuration runs. No placeholders remain in the paper.
- **Headline (honest):** retention 1.29× fresh projection (CI 1.16–1.46); commit workflow 1.16×
  stock TLC, of which the engine alone gives 1.14× and the store 1.02× (not significant); graph
  reuse nearly matches projection; guard plans cost 3%.
- **Technique:** certified reuse of projected effect rows keyed by witnesses, freshly evaluated
  guards, target restrictions (primed bounds and TLC `CONSTRAINT`s), filtered rows, and
  reachability witnesses; content-addressed tables; graph reuse and an adaptive mode; an exact
  compact state store; interned memo tables; a persistent cross-process store.
- **Proofs:** Lean 4 (core only, axioms `propext`/`Quot.sound`): the reuse theorems, and for a
  TLA+ action core, soundness of the read/copy analysis and of certificates
  ([theory/lean](theory/lean/README.md)).
- **Java ↔ Lean:** translation validation. On 428 suite and mined revisions, all 366 distinct
  certified keys (317 whole-action, 44 plan-effect, 5 filtered-row) pass a Lean check proved to
  imply projectability; 1 action is outside the core. Read/copy mutants are rejected statically.
- **Soundness testing:** 152 controlled revisions in 17 series × 12 modes agree with stock TLC on
  complete state sets, edge sets and verdicts, in one JVM and with one JVM per revision. 16 of
  17 mutants are killed; the survivor is believed equivalent. Testing and formalization each
  found a real soundness bug, now fixed.
- **Scale:** MoveRange at its committed configuration (8,497,872 states) matches stock TLC.
  SERVER-45853 (371,368 states, invariant-only edit): the re-check takes 5.4 s with graph reuse,
  against 108 s for 1-worker and 37 s for 8-worker stock TLC. SERVER-47430 at its committed
  configuration (22.0M/14.4M states): with object tables DeltaCheck ran out of memory on 16 GiB;
  with interned tables it completes (5.4–6.5 GiB peak), matches TLC's state counts, and the
  guard-only child re-check evaluates no action, in 1,392 s (median of 3 runs, 1,100–1,603 s) against 2,065 s (TLC, 1 worker) and
  512 s (TLC, 8 workers). But a cold fresh-projected child run is faster still (935 s, median of 3, faster in every paired run; 647k
  evaluations; full traversal 2,004 s): at this scale projection pays, retention does not,
  because lookups and the exact store dominate and evaluation is cheap.
- **Negative results kept:** TiDB (edits rewrite the main actions, so reuse does not pay); all 9
  targeted guard-edit re-checks at committed configurations exceeded the budget; retained
  projection alone does not beat 8-worker TLC on SERVER-45853; resident TLC is not a sound
  baseline.
- **Not claimed:** temporal properties, symmetry, action constraints, a measured benefit of
  a time benefit of retention or guard/effect plans at full scale (measured: none on SERVER-47430), or acceptance at any venue. The manuscript discloses
  generative-AI assistance ([literature/integrity.md](literature/integrity.md)).

## Benchmark inventory (9 December 2026)

Run and archived (all timings in the paper from one Apple M2 Pro):

| Benchmark | Archived in | State |
| --- | --- | --- |
| Soundness suite, 17 series × 12 modes, one JVM and per-revision JVMs | `results/validation/` | done, all agree with stock TLC |
| Mutants | `results/mutants.json` | 16 of 17 killed |
| Mined corpus, 54 sequences × 13 variants × 3 repetitions | `results/mined/`, halves in `results/split/{A,B}` | done (merged) |
| MongoDB, FLASH (7 reps), TiDB (5 reps) histories | `results/historical/` | done |
| Component profile | `results/profile.json` | done |
| Committed configurations: MoveRange, SERVER-45853, SERVER-47430 (retained/fresh × 3) | `results/large/` | done |
| Targeted guard-edit re-checks at committed configurations | `results/targeted/` | done, all 9 exceed the budget |
| Counterexample ablation | `results/counterexamples/` | done |
| Role B replicated on a 4-core Intel Linux host | `results/split/B-linux/` | done; verdicts and state counts match, not used in the paper |

Not run:

- **Extended study** (`experiments/extended_study.py`): 47 larger re-checks from the same
  histories (32 graph-eligible, 15 partial edits) selected, none timed (`\ExtRun` = 0). Needs
  `.work/all-revisions` (the `edits` stage, which clones the mongo, etcd, vanlightly and ceph
  histories) and a 10 GiB heap. The paper does not cite it yet.
- **SERVER-47430 profile logs** (`results/large/*.log`, ignored by git) behind 11 macros
  (lookup, store and entry counts). The values are archived in `paper/generated/numbers.tex`
  and `paper_tables.py` keeps them when the logs are absent.
