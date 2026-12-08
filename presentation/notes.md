# Speaker notes

## 1. Research question

Explain that the experiment checks revisions of a TLA+ model. Finiteness comes from the configured model. Every search completes its reachable closure, with no depth bound within the selected universe. Introduce the report as a reproducible local study with public upstream models and mostly controlled edits.

## 2. Two kinds of validity

Use early commit in two-phase commit. Actions for prepare or receipt still have the same semantics if their definitions and constants are unchanged. The revised commit guard can change which states enter the graph. Some states also lose their last path if the coordinator abort action is removed. Our experiment includes both effects and checks a state invariant expressing agreement.

## 3. Prior art and contribution boundary

ISSE already stores transition computations across versions, with Java code changes and matching of dynamically allocated program states. PINS has grouped actions, projected input and copy dependencies. Remix uses granularity and conformance to scale verification of implementations. Specula uses generated specifications and checking workflows. In Apalache the inspected incremental SMT context supports stack-level reuse while executing symbolic checks. The narrow question is the implementation, certainty and profitability of crossing a TLA+ revision boundary with projected action results.

## 4. Formal model

Start with the empty set and repeatedly add initial states and all action successors. Finiteness gives closure if evaluation terminates. Safety is the universal state predicate over the closed set. Two checkers can return distinct valid traces if there are multiple paths or violated states. Explicit self-edges belong to graph comparison. TLC prints a state label for the external oracle, while Java checks complete TLC values after hashing.

## 5. Revision certification

An action might call a helper whose text changed without any edits to the action itself. SANY supplies the resolved dependency, and comparing its source slice triggers invalidation. Include configured constants conservatively, regardless of whether a specific group uses them. The accepted standard operators come from a pinned implementation. Point out the scope restrictions in the paper and show how a Next form that cannot be split falls back to native TLC partitions.

## 6. Projection proof

If an action has an unconditional copy clause for y, the output field must equal the input field. It can be omitted from the memo key unless the remaining action observes it somewhere else. Scan the rest for state reads, conservatively including prime mentions. The proof compares possible residual outputs at states agreeing on the key. A disabled action has zero residuals. A nondeterministic action keeps every residual. This transformation changes evaluation cost and never discards concrete reached states.

## 7. Graph repair proof

A naive incoming-edge counter can keep a cycle even if its only root path disappeared. A retained witness must begin at a current root and proceed through already retained parents. Induct on parent order. The seeds include all new roots and are a subset of the true revised reachable set. Completing closure from the seeds gives exactly the reference set. A previously dropped state can be rediscovered through a surviving alternate path. The algorithm still reads reachable adjacency rows on an ordinary changed revision.

## 8. Benchmarks and alternatives

Two-phase commit supplies agreement, ring election supplies correctness of the winner, and alternating bit supplies type safety for bounded queues. The latter cannot establish end-to-end delivery. The historical pair removes a dead program-label option from TypeOK. Label the remaining edits controlled. The experiment travels through additions, removals and restorations. All variants use the same evaluator and exact-state representation. Fresh projected caching receives the within-run memoization benefit while forfeiting cross-revision retention.

## 9. Validation

Stock TLC and the experimental verifier share SANY and the evaluator, while the stock process has its own traversal and storage. The verifier compares full labels and edges and checks label uniqueness. With an unsafe configuration, TLC diagnoses the verdict first, and an invariant-free replay exports the complete graph. The bounded TLA+ model tests the graph lemma against a separate synchronous fixed-point calculation. The targeted regression is a case where total state counts agreed while edges differed, exposing global interned definition indexes.

## 10. Reading the results

Use the left panel for cumulative pipeline ratios. Right of one favors the reuse method. Each horizontal interval bootstraps paired repetitions of that workload. The right panel reports evaluator calls as a share of fresh search. It can move independently of elapsed time because parsing, invariant checks, matching and reconstructing outputs all consume time. Refer to the paper and raw measurements for per-revision times, wall-clock including JVM launch and resident set size.

## 11. Ablations

Fresh exact tables have little reuse because a group is enumerated once for each exact state. They test overhead. Fresh projected tables instead hit across distinct states in the same run. Compare FreshProj with Proj before attributing speedup to revision reuse. Rows versus Repair tests adding witness-derived seed retention. Combined also adds projected reuse when row lookup cannot answer. The memory cap applies to key count. Different keys can store differently sized outcomes.

## 12. Historical protocol fixes

These are real upstream edits, replayed from pinned commits and matched against stock TLC. On MongoDB the vote-guard fix leaves every action group's effect table valid, so the revised model is re-checked with no action evaluation. FLASH is a control whose bounded graph does not change. TiDB is the adverse case: its commits rewrite the main actions, so little can be reused, and multi-worker stock TLC wins. Ratios are medians of paired repetitions on one workstation that was in interactive use.

## 13. Limits and next result

The manuscript is a research report. The mined and historical results answer the earlier open question about real histories: reuse tracks how much of the certified state an edit leaves intact, not the size of the diff. The next experiment prices disk serialization and subsequent calls from separate CI processes. The work requires human review and course permission where applicable. Disclose AI assistance when presenting the work.
