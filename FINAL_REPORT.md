# DeltaCheck final report

**Outcome: Reproducible technical research report.**

DeltaCheck integrates a revision-aware explicit-state checker with TLC. It enumerates and verifies configured finite safety models, retaining exact or projected action results when a source-dependency certificate permits it. Optional row retention and path-witness repair measure whether reusing more of the graph changes the trade-off.

## Evidence

- Exact graph comparisons against stock TLC passed for 103 configured revisions across all ten modes. The suite covers 32 public-protocol configurations from three families, 64 seeded generated revisions, and seven targeted revisions. It includes counterexamples, unreachable cycles, root changes, action and helper edits, constant and schema changes, fallback, and restored safety. The stock oracle shares the TLC evaluator and checks an independently executed traversal. [Correctness results](results/raw/correctness.json) · [Exact graph digests and churn](results/raw/graph-digests.json) · [Counterexamples](results/counterexamples/)
- The separate TLA+ model of witness repair passed 4,096 two-node and 114,688 three-node graph cases. The mathematical arguments state the conditions for certificate validity, projected residual equivalence, cycle-safe reachability and counterexample replay. [Bounded results](results/raw/bounded.json) · [Proof arguments](theory/correctness.md)
- All 630 local timing jobs finished. On capacity-four alternating-bit transport, retained projection achieved 1.88× the full traversal speed, with a paired 95% bootstrap interval of 1.82–1.97×. Fresh projection achieved 1.80×, and direct pairing gives a 1.05× retention benefit, with an interval of 1.02–1.09×. The largest revision reached 107,956 states, and the projected method used 3,869 action evaluations compared with 755,692 for full search on that revision. [Raw timing rows](results/raw/timings.jsonl) · [Sequence statistics](results/processed/sequences.csv) · [Revision statistics](results/processed/revisions.csv)
- On that same sequence, the exact-row baseline ran at 0.87× full speed and used 743 MiB median peak RSS, compared with 534 MiB for full and 171 MiB for retained projection. The 1,024-key variant used 305 MiB and substantially increased reevaluation. The historical invariant-only edit produced a 1.49× warm-revision ratio for witness repair, and its complete two-revision ratio was 0.99×. [Performance figure](figures/performance.pdf) · [Manuscript](paper/paper.pdf)

## Scientific scope

Prior explicit-state work already reuses transition computations across revisions, and PINS already uses read/write/copy dependencies. DeltaCheck's contribution is the restricted TLC certificate and the measured separation of within-run locality, cross-revision retention, and graph maintenance. The corpus provides one historical invariant edit and six controlled revision sequences. That scope supports the mechanism comparison and the observed costs, with limited evidence about routine production edits.

The row baseline adapts the reuse-and-retraverse mechanism to the same evaluator. It does not benchmark the original ISSE implementation. We measured one computer, in-memory revision passes, and exact closure with fresh invariant evaluation. Persistent caching across processes, adaptive admission, byte-level memory budgets, real action-changing histories, liveness and independent language semantics remain unevaluated. Cache-lookup time and time to first counterexample are not separately instrumented. The timing study measures complete closure plus replay. TACAS or FM workshop audiences are plausible after human review and a broader action-changing corpus.

## Artifact and review

Run scripts/smoke.sh for the small standalone check. Run scripts/reproduce.sh for the full validation, bounded model, timing checkpoint, figures, and PDFs. The runner resumes completed timing IDs. Options for clean timing runs are in the README. [Reproduction instructions](README.md) · [Public inputs and revision provenance](specs/README.md) · [Review and responses](reviews/adversarial-review.md)

The graduate presentation, speaker notes and technical defense discuss the evaluation and its limits. OpenAI Codex substantially assisted the work. Independent human review and course-specific permission are required before representing it in an academic setting. Contributor acknowledgement in the local repository does not assign academic authorship. [Slides](presentation/slides.pdf) · [Speaker notes](presentation/notes.md) · [Technical defense](presentation/technical-defense.md) · [Integrity disclosure](literature/integrity.md)
