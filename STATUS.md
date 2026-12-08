# Research status

Branch `oopsla/submission`, 7 December 2026.

- **Stage:** OOPSLA-format manuscript ([paper/oopsla.tex](paper/oopsla.tex)) with an artifact
  that regenerates every table and figure (`scripts/reproduce-oopsla.sh`). Independent human
  review is still required before submission (see below).
- **Technique:** certified reuse of five objects: projected effect rows keyed by witnesses,
  freshly evaluated guards, target restrictions (primed bounds and TLC `CONSTRAINT`s),
  filtered adjacency rows, and reachability witnesses. Tables are content-addressed by
  certificate in a store with a bounded retired set, and a whole-action table sits in front
  of each guard/effect plan.
- **Proofs:** Lean 4 (core only) proves the reuse theorems under two explicit hypotheses:
  projectability of each memoized effect, and certificate soundness
  ([theory/lean](theory/lean/README.md)).
- **Soundness testing:** 141 controlled revisions in 15 series × 10 modes agree with stock
  TLC on complete state sets, edge sets and verdicts. 10 of 11 certificate and store mutants
  are killed; the survivor is believed equivalent. Testing found and fixed one real
  soundness bug (missing inline effect text in certificates) and one test gap (key-position
  descriptors).
- **Historical edits** (warm re-check, ratio to fresh projection; medians, 7 or 5
  repetitions):
  - MongoDB SERVER-47430: 0 action evaluations; combined 2.44×, retained projection 1.37×;
    one-worker stock TLC 0.34×.
  - FLASH control: unchanged 414-state graph; modest gains.
  - TiDB: an adverse case. Edits rewrite the main actions and reuse does not pay (combined
    0.86×); multi-worker stock TLC is fastest.
- **Mined histories:** 53 sequences (221 revisions) from `tlaplus/Examples` and PingCAP's
  TLA+ repository, each validated against stock TLC before timing. MongoDB's upstream
  configurations exceed the 250,000-state budget, and etcd's use `VIEW`/action
  constraints. Mined-corpus timings are in [results/mined](results/mined/) once the
  campaign finishes.
- **Measurement caveat:** one workstation that was in interactive use during the campaign.
  Method order is randomized, ratios are paired, and evaluation counts corroborate the
  timings.
- **Not claimed:** temporal properties, symmetry, action constraints, persistence across
  processes, or acceptance at any venue. Submission requires independent human review of
  the proofs, code and measurements, and an accurate AI-assistance disclosure
  ([literature/integrity.md](literature/integrity.md)).
