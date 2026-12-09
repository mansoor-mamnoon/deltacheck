# DeltaCheck technical defense

## Does this repeat incremental state-space exploration?

Cross-version explicit exploration is established by Lauterburg et al. ISSE carries old exploration computations across Java program changes. LTSmin PINS already allows a transition cache to use read and copy projections. The contribution here is a scoped TLC integration with transitive source certificates, a soundness argument under stated semantics, and comparisons that isolate same-run and cross-revision reuse on configured distributed protocols. Broad claims of priority are unsupported.

## How does a helper edit propagate?

SANY resolves calls to definition nodes. The scanner includes the complete source slice of each visited local definition and traverses its body, arguments and bounded-domain expressions under the admitted fragment. A change invalidates all groups with a different certificate. All configured constants participate even when one is irrelevant. Literal standard imports are verified against the pinned JAR. Model substitutions, higher-order cases and semantic environments that lack a certificate run fresh.

## Why can you reconstruct successor states from a delta?

For each state slot in the copy set, a recognized positive conjunct requires post-state value to equal pre-state value. Any other occurrence of that slot is still counted in the read set. Two inputs that agree on the read set admit the same residual-output assignments after copy instantiation. Store every possible residual of a nondeterministic action, including zero residuals for disabled actions. The full state at a hit is the copied input fields plus one cached residual, for each residual.

## What does exact equality mean?

State keys store TLC values and use hash indexing followed by equality on all selected fields. Colliding fingerprints alone cannot create a cache hit or a reached-state match. The external oracle uses stock TLC and compares the entire set of output state labels, every unlabeled ordered-pair edge, and verdict. It also checks that each state label is unique on the tested graph. The stock oracle and the experimental checker share TLC's semantics, so a common evaluator error could survive both.

## Explain deletion, cycle handling, and multiple paths.

A predecessor forest gives one old path from a root to any old reached state. A node enters the seed set only through surviving edges from a new root. No disconnected cycle can justify its own existence. The algorithm may invalidate one representative path even when a second path exists. Completing fresh closure from all revised roots plus the valid seeds discovers the alternate path under the same relation. Growth, shrinkage, add/delete combinations and root edits fit that argument.

## Which correctness claims are mechanically checked?

Lean 4 proves the reuse theorems (projection, plans, filtered rows, repair), and, for a core of TLA+ actions, proves that the executable read/copy analysis and the certificates are sound. Only `propext` and `Quot.sound` are used as axioms. The Java scanner is not extracted from Lean. Instead, translation validation exports every certified key Java uses (whole-action, plan-effect and filtered-row) together with the action in Core syntax, and a Lean checker proved to imply projectability accepts all 366 distinct keys over 428 revisions. Planted read/copy bugs are rejected statically. What remains trusted: the translator's rendering of TLC semantics, SANY's name resolution, TLC's evaluator, and how the checker combines guards, witnesses and target predicates. Those are covered by algorithm-level theorems and by differential testing against stock TLC.

## Why no benchmark ranking against JPF, Apalache, or stock TLC?

JPF and Apalache explore different state spaces (Java heaps; bounded symbolic paths), so a ranking would compare different problems. Stock TLC is compared directly, in two settings. In the commit workflow, both sides start one JVM per revision. DeltaCheck with its persistent store is 1.16× stock TLC by geometric mean, but DeltaCheck with no reuse is already 1.14×, so the store adds only 1.02× (CI 0.98–1.08). The resident comparison (6.74×) mostly measures JVM start-up and is not a headline. At scale, 8-worker TLC beats every DeltaCheck mode on SERVER-47430, because DeltaCheck's search is single-threaded.

## Why should someone care that fresh projection is fast?

Transition calls can drop by orders of magnitude when unrelated state fields differ. That effect already occurs within one revision. The meaningful incremental comparison is between the same projected cache cleared at every boundary and one that retains compatible entries. Persistent caching cannot be justified from a comparison against fresh naive traversal alone.

## Does a smaller cache lower peak memory?

An entry cap bounds only how many keys are retained. Cache values have variable numbers of residuals, and the process also retains live states, allocation pools and transient objects. If limiting keys increases costly reevaluation, process RSS can rise. A real byte budget would need accountable state and result allocation and a calibrated policy.

## How do revisions affect the strength of the performance result?

The mined corpus has 54 sequences (224 revisions), timed with 13 variants × 3 repetitions on one shared laptop. 95% bootstrap CIs are reported, and the median repetition spread is ≤5%. The edit study classifies all 341 re-checks of 97 public histories. Large workloads (MoveRange 8.5M states, SERVER-45853, SERVER-47430 at 22M/14M states) were run once per mode, and the deterministic evaluation counts corroborate them. Limits: few large guard-only edits exist, and the one measured at scale (SERVER-47430) shows that retention does not beat fresh projection there.

## Can an edited specification be represented as new authority about code?

Yes only with a separate correctness argument for the implementation-to-model link. DeltaCheck's claims are about finite model behavior. The controlled defects are intentional experiment variants. They do not constitute disclosures about deployed software.

## What should receive human review?

Check the source-to-semantics certificate assumptions and projection proof, determine whether the controlled edits represent the intended system semantics, and rerun the artifact on an independent machine. Review the actual course or conference policy for substantial AI assistance before submission or presenting it for credit. The accompanying report documents provenance and leaves authorship unassigned.
