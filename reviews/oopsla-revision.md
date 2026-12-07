# OOPSLA revision evidence

The original report asked whether keeping projected successor rows across edits pays. It measured only one historical pair and found that much of the largest reported benefit came from within-run projection. The submission candidate needs independent evidence for both language-level contribution and benefit specific to revisions.

## Verified additions

- Historical MongoDB SERVER-47430 changes a real election guard. The restricted parent and child have 39,952 and 34,024 states and 190,831 and 158,302 reachable edges respectively. Both satisfy the selected ElectionSafety invariant. The original checker and stock TLC agreed on every state and edge. [Upstream commit](https://github.com/mongodb/mongo/commit/6e182b5c907f2965516b852311c9be6da05932d8)
- An independent FLASH history changes a concrete cache update. The selected model reaches the same graph on both revisions. The stock TLC run agrees with DeltaCheck. This pair serves as a negative control for graph-change claims. [Upstream commit](https://github.com/tlaplus/Examples/commit/82b75aeeeb8ad2f0d57559efada99f7a5b451b94)
- The current implementation separately certificates pure target-state restrictions and their action relations. A regression checks that shrinking, reopening, and editing the bound changes the reachable graph with zero warm action evaluations while invalidating filtered adjacency rows. [Correctness argument](../theory/target-predicate-factoring.md)

## Prior art to distinguish

- Amayene already identified the MongoDB edit, measured fresh TLC and checked refinement. Historical selection in this case reproduces known evidence at a smaller bound. Timing work must quantify actual successor reuse against matched fresh projection. [Prior report and discussion](https://discuss.tlapl.us/msg06840.html)
- SiDECAR gives a generic syntax-directed framework for incremental verification. This rules out a generic novelty claim for syntax-directed incremental analysis. The DeltaCheck comparison should center on the concrete separation of filtered adjacency and projected raw transition values, and ask when this costs less than starting the projection cache fresh. [SiDECAR](https://arxiv.org/abs/1304.8034)
- ISSE studies changes to exploration parameters as well as software revisions. A claim about the first reuse under an evolving bound would overlap. Here the comparison is between separating source semantics, explicit target-state restrictions, and retained graph witnesses for TLA+ actions. [ISSE](https://doi.org/10.1145/1368088.1368128)
- Yin et al. reuse and adapt scheduling refinement constraints for concurrent programs. Their results motivate comparisons to strong incremental baselines. The retained object is a kernel of event-order constraints in a symbolic verifier, while this experiment retains exact successor outputs. [ISSTA 2025 paper](https://doi.org/10.1145/3728976)
- Semantic change-impact analysis can cut propagation at interprocedural boundaries using equivalence. The relevant open design question here is whether a relational evaluator can retain witness-indexed action effects through changed enablement conditions. [ISSTA 2017 paper](https://www.microsoft.com/en-us/research/wp-content/uploads/2017/05/issta2017-scia-final.pdf)

## Claims requiring further evidence

A stronger paper must establish coverage of multiple real behavior-changing revision sequences and measure cumulative wall time, cold and warm phases, peak memory, and adverse workloads. Fresh projection must do the same within-run factoring and normalization. A bound-sensitive baseline must have the same code and evaluator with the decomposition disabled. Direct comparison to relevant prior algorithms should include capability and scope, with stronger available reproductions incorporated if feasible.

MongoDB's vote change is presently invalidated at the entire BecomeLeader group. The upstream body selects a bounded candidate and vote quorum, computes a local new term, checks guarded votes and then updates the candidate, term, and configuration state. This is a concrete target for splitting guard and effect while preserving the witness. Such a design needs a proof and implementation for lexical scope and witness-dependent reads, along with measurements that show benefit beyond target factoring. A draft should distinguish this design until the evidence exists.

OOPSLA 2027 Round 2 lists an April 7, 2027 Anywhere-on-Earth deadline. The call specifies anonymous submission, a data-availability statement, ACM authorship policies, and a reserve reviewer requirement with exemptions. The manuscript and reproducible artifact require independent human review and accurate AI disclosure before an authorized submission. The acceptance decision is external. [Official call](https://2027.splashcon.org/track/splashoopsla2027)
