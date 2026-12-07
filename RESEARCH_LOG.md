# Research log

## 2026-12-07

Inspected OS, memory, storage, and installed tools. Initialized an isolated Git repository. Pinned and inspected the TLC 1.8.0 JAR, public TLA+ Examples (efba04f0a2b0bafea3959d7564c0a3d4019b1cea), and Specular source (01e9893345246c48ad6be204c305f696c1401c59). The novelty assessment treats ISSE and PINS as prior art for cross-version exploration and projected transition caching, respectively.

The upstream corpus supplies transaction commit, election, and reliable transport families. The historical Chang–Roberts pair removes an unused label from the type invariant. The controlled suite also changes initialization, named group membership, action bodies, and a shared helper, including variants with independently checkable agreement or election violations.

## Reference and soundness checkpoints

A same-JVM load regression produced six states and omitted toggling edges after a schema change. TLC stores definition and variable indexes on interned names. Reset those indexes before constructing each evaluator, retained the failing sequence, and reran exact edge comparisons. Implemented exact, projected, bounded, row and repair modes. Stock TLC agreed on 103 model revisions across the public corpus and generated or targeted cases. The independent witness-rule model passed 4,096 two-node and 114,688 three-node cases.

Measured timing only after the changed engine passed the full differential suite. The benchmark runner uses a single JVM per ordered sequence and interleaves methods with a fixed seed. Correctness graph export and stock TLC launches are outside performance windows. Preserved graph digests, state and edge churn counts, and representative counterexamples.

The final end-to-end reproduction command reran all oracle, differential, and bounded correctness checks, loaded the completed 630-run timing checkpoint, regenerated all figures and tables, and compiled both PDFs. Inspected the rendered eight-page manuscript and twelve-slide presentation. The local repository has no remote.
