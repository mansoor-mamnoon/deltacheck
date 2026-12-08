# Lean mechanization

Both files check with Lean 4 core alone (tested with `leanprover/lean4:v4.15.0`, no
Mathlib). The script also prints the axioms each main theorem depends on (only `propext` and
`Quot.sound`) and fails on any `sorry`, `admit` or declared axiom:

    theory/lean/check.sh

| Theorem | Statement |
| --- | --- |
| `memo_restore` | A projected row computed at `s` and restored at any `s'` agreeing on the read slots equals the successors of `s'`. |
| `raw_row_survives_bound` | Raw rows filtered at lookup give the successors under any new target bound. |
| `filtered_row_unsound` | Filtered adjacency rows are not valid across a bound change in general (counterexample). |
| `plan_correct` | Guards evaluated fresh plus effects from a valid memo equal the guarded action. |
| `memo_insert` | Recording a computed effect keeps the memo valid when the key determines the effect. |
| `run_valid`, `hit_correct` | Any sequence of lookups, records, retirements and evictions keeps a content-addressed store valid, and a hit is the current revision's result under certificate soundness. |
| `repair_correct`, `repair_verdict` | Closure from retained witness seeds equals revised reachability and gives the same safety verdict. |
| `filtered_projectable` | A filtered action (action ∧ target restriction on slots `RB`) is projectable along `R ∪ (RB ∩ C)`, the key of the filtered-row tables. |
| `constraint_is_restriction` | TLC's `CONSTRAINT` semantics equals reachability under the target-restricted initial predicate and relation. |

### `Core.lean`: discharging the hypotheses for a TLA+ core

| Theorem | Statement |
| --- | --- |
| `copies_hold` | Every successor preserves the variables the analysis reports as copied. |
| `transfer` | Successors carry over between sources that agree on what the analysis reports as read. |
| `projectable` | The executable read set `R` and copy set `C` satisfy `DeltaCheck.Projectable` for every core action, with no assumption about the analysis. |
| `cert_sound`, `cert_sound_iff` | Two definition tables that agree on every definition an action reaches give it the same successors. |

The core covers guards, assignments, `UNCHANGED`, conjunction, disjunction, bounded
existentials over state-dependent domains, `LET`, and (possibly recursive) calls to named
definitions, over expressions with unprimed and primed variables, bound variables and pure
operators. The analysis is position-sensitive, like the Java scanner: `UNCHANGED` copies only
in conjunction positions, and elsewhere it counts as a read. A copied variable that also occurs
primed is read. The Java scanner missed this until it was found while formalizing (see the
`primed` differential series).

What remains trusted: that the Java scanner computes this analysis on SANY's tree (checked by
review and by differential testing, not mechanically), that SANY's resolution and TLC's
evaluator are functions of the certified text and configured values, and that TLA+ constructs
outside the core (set and function operators, `CHOOSE`, `IF`, `CASE`) behave as pure
expression operators, which is how the core models them.

The trusted boundary of `DeltaCheck.lean` alone is explicit: `Projectable` (the dependency scanner's read and copy
sets) and `CertSound` (equal certificates denote equal effects) are hypotheses. The
Java scanner that establishes them is validated by differential testing against stock
TLC, not by this proof.
