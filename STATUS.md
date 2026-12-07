# Research status

- Stage: literature and independent reference pipeline.
- Verified environment: Apple M2 Pro, 12 logical CPUs, 16 GiB physical RAM, arm64 macOS 26.0, approximately 239 GiB free at setup. OpenJDK 21.0.3 is active. Other installed versions are Corretto 19.0.2 and Oracle 11.0.23. Available tooling includes Python 3.11.4, Rust 1.100.0, Git 2.56.1, and Tectonic 0.17.0.
- Verified tool: TLC 1.8.0 release JAR fetched locally and SHA-256 recorded in the setup script.
- Resource policy: one checker process at a time, 2 GiB JVM cap, explicit per-job timeouts, isolated dependencies. System memory free percentage at setup was 34%.
- Current hypothesis: stable per-action semantics can support reuse across revisions, but evaluating the gain requires strong same-runtime baselines and workloads with different levels of semantic and reachable-state churn.
- Next checkpoint: confirm complete exact graph export against unmodified TLC and pin the public corpus.
- Manuscript: evidence collection in progress.
- Reference checkpoint: stock TLC and the exact-state traversal agreed on all six states and fourteen edges of the nondeterministic fixture.
