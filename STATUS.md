# Research status

Branch `oopsla/submission`, 7 December 2026.

- **Stage:** OOPSLA-format manuscript ([paper/oopsla.tex](paper/oopsla.tex)) with an artifact
  that regenerates every table and figure (`scripts/reproduce-oopsla.sh`). The authors report
  that the proofs, code and measurements have been independently reviewed (8 December 2026).
  The anonymized artifact accompanies the submission as supplementary material; a DOI is added after acceptance.
- **Technique:** certified reuse of five objects: projected effect rows keyed by witnesses,
  freshly evaluated guards, target restrictions (primed bounds and TLC `CONSTRAINT`s),
  filtered adjacency rows, and reachability witnesses. Tables are content-addressed by
  certificate in a store with a bounded retired set, and a whole-action table sits in front
  of each guard/effect plan.
- **Proofs:** Lean 4 (core only) proves the reuse theorems under two explicit hypotheses:
  projectability of each memoized effect, and certificate soundness
  ([theory/lean](theory/lean/README.md)).
- **Soundness testing:** 148 controlled revisions in 16 series × 10 modes agree with stock
  TLC on complete state sets, edge sets and verdicts. 12 of 13 certificate and store mutants
  are killed; the survivor is believed equivalent. Testing found and fixed one real
  soundness bug (missing inline effect text in certificates) and one test gap (key-position
  descriptors).
- **Historical edits** (warm re-check, ratio to fresh projection; medians over 7, 7 and 3
  repetitions):
  - MongoDB SERVER-47430: 0 action evaluations; combined 2.54×, retained projection 1.38×;
    one-worker stock TLC 0.32×.
  - FLASH control: unchanged 414-state graph; modest gains.
  - TiDB: an adverse case. Edits rewrite the main actions and reuse does not pay (combined
    0.98×); multi-worker stock TLC is fastest (4.15×).
- **Mined histories:** 53 sequences (221 revisions) from `tlaplus/Examples` and PingCAP's
  TLA+ repository; all revisions agree with stock TLC in eight modes. 63% of groups in
  re-checks are certified, and 81 of 168 re-checks need no action evaluation. Retention
  is 1.31× fresh projection by geometric mean (up to 7.38×; 29 sequences faster, 3
  slower) with 2.83× fewer action evaluations. Plans, content addressing and the
  whole-action table are neutral on public histories (≈1.0×) and pay off on targeted
  edits such as MongoDB's. Against stock TLC the ratio is 6.87×, but that includes TLC's
  per-run JVM start-up, so the paper treats it as an end-to-end figure, not an
  algorithmic one. MongoDB's upstream configurations exceed the 250,000-state budget, and
  etcd's use `VIEW`/action constraints.
- **Measurement caveat:** one workstation that was in interactive use during the campaign.
  Method order is randomized, ratios are paired, and evaluation counts corroborate the
  timings.
- **Not claimed:** temporal properties, symmetry, action constraints, persistence across
  processes, or acceptance at any venue. The manuscript discloses generative-AI assistance
  ([literature/integrity.md](literature/integrity.md)).
