# Reusing successors across target-bound changes

Consider an action clause of the syntactic form:

    BoundedStep == Step /\ Inside'

Here Step is a local nullary action and Inside is a local nullary state predicate. The compiler recognizes this shape through the resolved SANY tree. It separately certifies the transitive dependencies of both definitions. Predicate factoring leaves initial-state selection and invariant evaluation under TLC.

Let U(v,s) be the entire unfiltered set of successors of Step in revision v at source s. The successors in the configured graph are exactly the elements t of U(v,s) such that Inside(v,t) holds. The translation evaluates Inside on each candidate target after reconstructing it. This order is necessary when the predicate observes a projected-away slot preserved from the source state. An earlier rejected target stays in the raw cache and can be rediscovered if a later bound admits it. Conversely, reevaluation deletes previously admitted targets that are now outside the bound.

The two reusable objects have different dependency conditions:

- A raw memo row depends on the action identity and certificate, plus its full or projected source key. A pure bound-only edit cannot change this row.
- An adjacency row contains already filtered successors and additionally depends on the target predicate certificate. A bound edit invalidates these rows and prevents witness repair from preserving edges under an old filter.

Changes to model configuration participate through the relevant declarations referenced transitively by each certificate. The compiler accepts only unique scalar constant assignments to declared root names and tags their exact parsed values. It rejects operator overrides, operator constants and unresolved environments when certifying groups, and runs those inputs using TLC's native action partition. The tagged encoding retains set order conservatively. A new ordering may cause a miss.

Projection also recognizes local aliases of copy tuples and excludes post-state occurrences of bare variables from the source key. The remaining unprimed occurrences, argument expressions, and quantifier ranges still contribute reads. A recognized copy alias contributes its source identity to the certificate. These rules assume extensional pure operators and complete output states. They do not split arbitrary temporal expressions or replace TLC's standalone CONSTRAINT directive, whose invariant checks can examine successors outside its explored subgraph.

The differential fixture shrinks a bound, expands it, and changes the predicate text. It asserts complete graph agreement with stock TLC and zero raw action evaluations on the warm projected replays. It also asserts that repair does not use a filtered adjacency row across these edits. The MongoDB example supplies the corresponding population of real action semantics with explicit finite bounds.
