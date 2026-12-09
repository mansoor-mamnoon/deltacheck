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
  with interned tables it completes (6.5 GiB peak), matches TLC's state counts, and the
  guard-only child re-check evaluates no action, in 1,100 s against 2,065 s (TLC, 1 worker) and
  512 s (TLC, 8 workers). But a cold fresh-projected child run is faster still (935 s, 647k
  evaluations; full traversal 2,004 s): at this scale projection pays, retention does not,
  because lookups and the exact store dominate and evaluation is cheap.
- **Negative results kept:** TiDB (edits rewrite the main actions, so reuse does not pay); all 9
  targeted guard-edit re-checks at committed configurations exceeded the budget; retained
  projection alone does not beat 8-worker TLC on SERVER-45853; resident TLC is not a sound
  baseline.
- **Not claimed:** temporal properties, symmetry, action constraints, a measured benefit of
  a time benefit of retention or guard/effect plans at full scale (measured: none on SERVER-47430), or acceptance at any venue. The manuscript discloses
  generative-AI assistance ([literature/integrity.md](literature/integrity.md)).
