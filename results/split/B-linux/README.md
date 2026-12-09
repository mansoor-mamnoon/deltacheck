# Role B, replicated on a second machine

`./scripts/split-run.sh B` run in full on a 4-core Intel Linux host (see `machine.json`),
2026-12-08 09:02 to 2026-12-09 05:58 PST, at commit 1ec08f6:

- `mined/`: mined timing shard 1/2, 24 sequences, 13 variants, 5 repetitions, 1560 runs, all ok.
- `historical/tidb/`: TiDB history, 5 repetitions.

The paper's numbers come from `results/split/A` and `results/split/B`, both timed on the same
Apple M2 Pro. This directory is an independent replication on different hardware; merge-split.sh
does not read it, and its timings must not be paired with those of another machine.

Cross-check against `results/split/B` (M2 Pro), on the 117 sequence/variant pairs both runs
timed: every revision's state count and verdict match, 0 mismatches; the median wall time
here is 3.0x the M2 Pro's.
