# Speaker notes

## 1. Title

The question is not only whether incremental checking can be sound, but whether it pays on real specification histories.

## 2. The problem

Every commit to a TLA+ specification triggers a full TLC run. Most of the state space and most action evaluations repeat the previous run. The talk asks which work survives an edit, how to reuse it soundly, and what reuse buys in practice.

## 3. Separate what an edit can affect

The key move is to stop treating "the action" as the unit of reuse. Effect rows, guards, target restrictions, filtered rows and the reachable graph each have their own validity condition. Each carries a certificate computed from resolved source text, so a renamed action keeps its table and an edited helper invalidates every caller.

## 4. The reuse rule

If an action reads only R and copies C, two states that agree on R have the same successors up to the copied slots. Soundness depends entirely on R and C being right, which motivates the next slide.

## 5. Four independent checks

The Lean proofs cover the algorithms and the analysis on a core. Translation validation connects them to the Java code on every input: all keys Java actually uses pass a check proved to imply soundness. Differential testing compares complete state and edge sets with stock TLC, and fault injection shows that the tests catch planted bugs. Mention that testing and the formalization each found a real bug.

## 6. What real edits look like

Most commits change no action certificate at all. Guard-only edits, the case the most sophisticated mechanism targets, are rare. This predicts that simple reuse captures most of the benefit.

## 7. Mined histories

Retention gives about 1.3× over a fresh run of the same checker, with a confidence interval clearly above one. A trivial graph-reuse baseline captures nearly all of it. Guard plans cost a few percent. Present this as a finding, not a failure.

## 8. Per-sequence picture

The distribution is skewed: a minority of sequences give the large ratios.

## 9. Against stock TLC

This is the honest comparison. Most of the advantage over stock TLC comes from the engine; the persistent store adds an amount indistinguishable from zero across processes. Do not quote the resident 6.7× as the headline.

## 10. At scale

Invariant-only edits are the clear win: seconds instead of minutes. For the large guard edit, interning makes the run fit in memory, and the re-check evaluates no action, yet a fresh projected run is faster because lookups and exact storage dominate.

## 11. Where reuse does not pay

List the negative results plainly: TiDB, the large guard edit, cross-process persistence, cold-run cost and the lack of parallelism.

## 12. Takeaways

Reuse can be made provably sound and validated against the implementation. Real edits make the cheap mechanism the important one. Next steps are parallel search and a larger benchmark of real edit histories. Read the AI-assistance disclosure.
