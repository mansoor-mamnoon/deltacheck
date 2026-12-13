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
