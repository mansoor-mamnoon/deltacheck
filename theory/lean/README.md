# Lean mechanization

`DeltaCheck.lean` checks with Lean 4 core alone (tested with `leanprover/lean4:v4.15.0`,
no Mathlib):

    lean theory/lean/DeltaCheck.lean

| Theorem | Statement |
| --- | --- |
| `memo_restore` | A projected row computed at `s` and restored at any `s'` agreeing on the read slots equals the successors of `s'`. |
| `raw_row_survives_bound` | Raw rows filtered at lookup give the successors under any new target bound. |
| `filtered_row_unsound` | Filtered adjacency rows are not valid across a bound change in general (counterexample). |
| `plan_correct` | Guards evaluated fresh plus effects from a valid memo equal the guarded action. |
| `memo_insert` | Recording a computed effect keeps the memo valid when the key determines the effect. |
| `run_valid`, `hit_correct` | Any sequence of lookups, records, retirements and evictions keeps a content-addressed store valid, and a hit is the current revision's result under certificate soundness. |
| `repair_correct`, `repair_verdict` | Closure from retained witness seeds equals revised reachability and gives the same safety verdict. |
| `constraint_is_restriction` | TLC's `CONSTRAINT` semantics equals reachability under the target-restricted initial predicate and relation. |

The trusted boundary is explicit: `Projectable` (the dependency scanner's read and copy
sets) and `CertSound` (equal certificates denote equal effects) are hypotheses. The
Java scanner that establishes them is validated by differential testing against stock
TLC, not by this proof.
