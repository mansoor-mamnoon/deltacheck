# Research status

- Stage: technical report, artifact, and presentation assembled.
- Verified correctness: stock TLC agreement on all 103 model revisions. All ten modes agree on complete reachable-state and edge sets and on verdicts in the differential suite. Bounded witness checks cover 118,784 configurations.
- Verified performance: 630 completed timing jobs, 9 repetitions per method/workload. The largest sequence's strongest projected result is 1.88× over full and 1.05× over fresh projection. Ring differences are small and retained graph rows can lose on high-churn revisions.
- Hypothesis supported under explicit assumptions: transitive certificates and copy-aware action projections can preserve exact configured finite safety verification. Runtime benefit is workload-dependent.
- Hardware: Apple M2 Pro, 12 logical CPUs, 16 GiB RAM, macOS 26.0 arm64, about 239 GiB disk free at setup. Java 21.0.3, Python 3.11.4, Tectonic 0.17.0. Java 19.0.2 and 11.0.23, Rust 1.100.0 and Git 2.56.1 are also installed.
- Resources: about ten minutes of cumulative timed process wall across all 630 jobs. Highest observed peak process RSS was about 773 MiB. An individual JVM had a 2 GiB heap cap and the checker had a state budget.
- Novelty boundary: ISSE establishes cross-version explicit reuse, and PINS establishes copy-aware transition projection. The remaining claim is the restricted TLC integration and empirical ablation.
- Residual work for a stronger submission: independent human review, action-changing historical corpus expansion, and fresh-process persistence experiments.
- Final classification: reproducible technical research report. See [FINAL_REPORT.md](FINAL_REPORT.md).
