# Soundness argument

Take one configured finite model with ordered state slots (V), initial set (I), named action relations (T_a), and pure state predicate (P). The result includes all states in the least fixed point of (X \mapsto I \cup \bigcup_a T_a[X]), all action edges at those sources (the exported graph deduplicates action labels), and the conjunction of (P) over those states. Here and in the PDF, a finite configuration is a bound on the model. Exploration runs to closure without a path-length cutoff.

The evaluator must enumerate the complete successor relation for each visited input. Model evaluation must terminate, and the model must use TLC's state-value equality and deterministic, extensional operators. Model-level effects, custom overrides, and temporal checking are outside the cache certificate. The supported configuration contains INIT, NEXT, zero or more state invariants, concrete constants, and disabled deadlock reporting. TLC's evaluator and SANY's symbol resolution are trusted.

## Exact reuse

For a named group, the certificate carries its root name and state schema, the configured constant declarations and assignments recorded by TLC, the exact source slices of the group and transitively visited local definitions, and the identities of encountered standard operators from the pinned JAR. SANY resolves local calls and binds formals. Source equality preserves expressions and local bindings, while transitive equality preserves their interpretation. Supported jar modules are pure and pinned. The scanner rejects structures such as module instantiation, overrides and higher-order arguments when their semantics would require additional information. A rejected group is enumerated fresh. If the tool cannot certify the decomposition, it evaluates the complete Next relation using TLC’s native uncached groups.

Under these premises, equal certificates imply equal action relations. The exact cache keys by a full state and returns the complete target set, including empty or nondeterministic sets. Every hit is therefore a valid substitute for reevaluation.

## Projected reuse

For an admitted action, take (C) to be the state slots constrained by a recognized `UNCHANGED` conjunct, and (R) the conservative set of all state slots mentioned in the remaining expression or transitively visited helpers, including primed mentions and bounded domains. Factoring is allowed through conjunction, a first-order local call in the factoring position, and bounded existential witnesses. Actual arguments and quantifier bounds are inspected without factoring. The argument intentionally counts some writes as reads.

For each input (s), an output must give every slot in (C) its value from (s). After instantiating the copies, the legality of the residual output can only depend on input slots in (R). Even if a copied slot occurs elsewhere in the expression, it appears in (R) and cannot create a hidden dependency. Induction over the supported expression and call structure gives a relation (D_a) from (s|_R) to values over (V \setminus C) such that

$$
 T_a(s) = \{s|_C \oplus d : d \in D_a(s|_R)\}.
$$

The same certificate, read slots, and residual slots are required at lookup. This handles disabled actions by retaining the empty delta set and nondeterminism by retaining the entire delta set. Equality uses exact TLC values with a hash for indexing followed by value equality. A capacity limit changes which entries are present, leaving the proof unchanged.

## Witness repair

Initialize `B` with the revised roots. Traverse the old parent forest in parent-before-child order. A non-root is added to `B` only if its parent is in `B` and at least one unchanged action row witnesses the revised edge. Induction on the insertion order proves every seed in `B` is newly reachable. Since revised roots are included in `B`, the closure from `B` equals closure from the revised roots by monotonicity and idempotence. Old cycles disconnected from all revised roots cannot prove each other reachable. Other incoming paths can rediscover a state during closure.

A row reused at a reached source is exact by the exact-reuse argument. Missing rows are evaluated only as their sources become reachable. The fast path for unchanged initial states and unchanged complete group collections reuses the old closure directly, with group order permuted if needed. It still checks the revised invariant at each state. In all cases the retained parent relation gives paths from the revised roots. The output path is replayed using freshly enumerated successors and reevaluated at its endpoint.

## Evidence boundaries

The above is a mathematical argument subject to its assumptions. `theory/model/RepairCheck.tla` independently checks the witness-seeding lemma on small, already materialized graphs. It uses synchronous closure and a ranked legal old parent forest. The bounded result does not certify the Java implementation or prove the SANY fragment correct. The differential test instead compares concrete graphs, checks safety and replays reported traces on the configured models.
