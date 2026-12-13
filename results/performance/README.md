# DeltaCheck performance measurements

Apple M2 Pro, 16 GiB RAM, macOS 26.0 arm64, Temurin 21.0.3, Parallel GC.
Each arrow goes from GitHub main at `9952fa7069fa` to the optimized checker
(`git rev-parse HEAD:verification` at measurement time was
`5702eb6d1bf0f5f9645a3609e9d281eb504ef090`). Mode was `auto` with graph output off.
These are DeltaCheck comparisons. Stock TLC served as an independent correctness check.

## Three paired trials per workload and backend

Each cell shows the median across three fresh JVMs per build with a 3 GiB heap limit.
Wall time includes startup, parsing and search over the whole revision sequence.
Search time sums the per-revision search intervals. Speedup divides the baseline
median wall time by the candidate median. Peak RSS comes from macOS `/usr/bin/time -l`.
The runner alternates which build runs first. Small differences can reflect noise.

Object mode runs on one worker on both builds. Compact uses serialized states on the
baseline and packed states with serialized overflow on the candidate. Interned adds
integer-encoded memo tables to compact. The compact comparisons include the change
from one to six requested workers. Small or narrow frontiers can run entirely serially.
The backend with the largest relative improvement need not have the lowest absolute time.

| Protocol | Backend | Wall seconds | Speedup | Search seconds | Peak RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: |
| Chang–Roberts | object | 0.897 → 0.825 | 1.09× | 0.489 → 0.365 | 211 → 211 |
| Chang–Roberts | compact | 1.096 → 0.876 | 1.25× | 0.647 → 0.455 | 702 → 216 |
| Chang–Roberts | interned | 1.203 → 0.903 | 1.33× | 0.793 → 0.484 | 1,359 → 200 |
| TwoPhase | object | 1.287 → 0.820 | 1.57× | 0.969 → 0.527 | 241 → 190 |
| TwoPhase | compact | 2.231 → 0.902 | 2.47× | 1.935 → 0.599 | 1,328 → 218 |
| TwoPhase | interned | 2.624 → 0.863 | 3.04× | 2.321 → 0.550 | 2,198 → 209 |
| Alternating Bit | object | 1.297 → 0.754 | 1.72× | 0.920 → 0.394 | 345 → 195 |
| Alternating Bit | compact | 2.395 → 0.974 | 2.46× | 2.034 → 0.599 | 1,286 → 231 |
| Alternating Bit | interned | 2.434 → 1.068 | 2.28× | 2.056 → 0.670 | 1,869 → 248 |
| FLASH | object | 0.582 → 0.561 | 1.04× | 0.137 → 0.128 | 179 → 181 |
| FLASH | compact | 0.609 → 0.565 | 1.08× | 0.183 → 0.126 | 332 → 170 |
| FLASH | interned | 0.620 → 0.558 | 1.11× | 0.189 → 0.124 | 516 → 164 |
| MongoDB election | object | 3.018 → 2.286 | 1.32× | 2.579 → 1.864 | 740 → 711 |
| MongoDB election | compact | 4.163 → 2.013 | 2.07× | 3.734 → 1.567 | 1,369 → 1,046 |
| MongoDB election | interned | 5.648 → 2.350 | 2.40× | 5.201 → 1.914 | 3,087 → 949 |

[Raw paired trials](protocols.jsonl) include every revision, build, worker count and JVM version.
To repeat in the project root, choose an unused output path.

    ./scripts/setup.sh
    python3 experiments/compare_builds.py --case ring-5 --case twophase-5 --case ab-4 --case flash --case mongo --workers 6 --output .work/perf/repeat.jsonl

## Original workloads with one worker

All seven workloads from [the original timing archive](../raw/timings.jsonl) ran
in object mode with one worker, a 3 GiB heap and three paired trials per workload.
The geometric mean of the seven median wall-time ratios was 1.21×. This measures
`auto` on both builds. The archive's ten modes and nine repetitions per workload
were a different experiment. These trials do not reproduce its 630 runs.

| Workload | Base wall seconds | Candidate wall seconds | Speedup |
| --- | ---: | ---: | ---: |
| ab-3 | 0.530 | 0.492 | 1.08× |
| ab-4 | 1.297 | 0.754 | 1.72× |
| ring-4 | 0.625 | 0.608 | 1.03× |
| ring-5 | 0.897 | 0.825 | 1.09× |
| ring-history | 0.475 | 0.459 | 1.03× |
| twophase-4 | 0.560 | 0.488 | 1.15× |
| twophase-5 | 1.287 | 0.820 | 1.57× |

Three workloads come from [the first measurements](protocols.jsonl) and four from
[a follow-up session](original-auto.jsonl) on the same Mac with the same checker
sources. The smallest differences may be noise. Whole-sequence timings can also hide
slower individual edits. For example, outside these seven workloads, the FLASH object
run improved from 582 to 561 ms, but its second revision's median `total_ms` rose
from 102.7 to 111.7 ms.

    python3 experiments/compare_builds.py --case ring-4 --case twophase-4 --case ab-3 --case ring-history --engine object --repeat 3 --output .work/perf/original-auto.jsonl

## Larger histories

These are single pairs with a 6 GiB heap limit. Treat them as scale checks.

| Protocol | Backend | Wall seconds | Speedup | Search seconds | Peak RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: |
| TiDB | interned | 49.986 → 9.317 | 5.37× | 49.586 → 8.923 | 1,986 → 1,533 |
| MongoDB SERVER-45853 | interned | 49.548 → 13.919 | 3.56× | 49.140 → 13.484 | 2,244 → 2,221 |

[Raw scale checks](large.jsonl) use the same settings as above except for the heap
limit and repetition count.

    python3 experiments/compare_builds.py --case tidb --case raft --engine interned --workers 6 --heap 6g --repeat 1 --output .work/perf/repeat-large.jsonl

SERVER-45853 produced 371,368 states and no violations per revision, matching separate
six-worker stock TLC checks on the same normalized specifications. This scale check
compares counts and verdicts only. DeltaCheck reused the graph for the second
revision, took 0.951 seconds of search time and evaluated no actions, versus 5.452
seconds of search time on the base. Peak RSS was similar for this pair. Parallel
memo partitions can duplicate work. The first revision evaluated 1,361,790 actions
on the candidate and 463,819 on the base.

## Single-worker check across modes

All 12 object modes ran the five TwoPhase revisions at scale 5. This is a single
pair per mode with a 3 GiB heap limit, alternating which build ran first across
modes. Each pair matched on state counts, violation counts and trace lengths.
These samples are separate from the three-trial medians above.

| Mode | Base wall seconds | Candidate wall seconds | Speedup |
| --- | ---: | ---: | ---: |
| `full` | 1.395 | 1.120 | 1.25× |
| `fresh_exact` | 1.607 | 1.331 | 1.21× |
| `exact` | 1.236 | 1.115 | 1.11× |
| `fresh_projected` | 1.220 | 0.820 | 1.49× |
| `projected` | 1.165 | 0.782 | 1.49× |
| `projected_coarse` | 1.186 | 0.814 | 1.46× |
| `projected_bounded` | 1.670 | 1.185 | 1.41× |
| `rows` | 1.289 | 1.095 | 1.18× |
| `repair` | 1.352 | 1.144 | 1.18× |
| `combined` | 1.149 | 0.783 | 1.47× |
| `graph` | 1.549 | 1.122 | 1.38× |
| `auto` | 1.239 | 0.815 | 1.52× |

[Raw mode checks](modes.jsonl). To repeat a single pair, replace `repair` with the desired mode.

    python3 experiments/compare_builds.py --case twophase-5 --engine object --mode repair --repeat 1 --output .work/perf/repair.jsonl

## Scope

These are local results on the workloads shown. The Java search intervals exclude
process startup and parsing, and graph export is disabled for all timing runs. The compact `edges` counter
counts successor visits, including repeats across actions. The differential suite
compares sets of distinct edges, so the two counts can differ. No performance result
here covers the 22-million-state SERVER-47430 configuration.
