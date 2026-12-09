# Running the final timing campaign on two machines

The final timings are split between two Macs. Each workload is timed entirely on one
machine, so every speed-up compares runs on the same hardware. Every result records the
machine it came from (model, CPU, memory, Java version, but no host or user names), and
the paper reports both machines.

| Role | Work |
| --- | --- |
| A | Mined corpus, half 1 (27 sequences, 5 repetitions × 13 variants; the merge keeps the first 3 of every sequence); MongoDB and FLASH histories; component profile |
| B | Mined corpus, half 2 (27 sequences, balanced by state count); TiDB history |

## Machine B (the second Mac)

1. Get the code. Either get collaborator access to the repository and run
   `git clone -b oopsla/submission https://github.com/mansoor-mamnoon/deltacheck`,
   or unzip a copy of the `oopsla/submission` branch.
   Both machines must time the same checker: run `git pull` right before starting,
   and do not update the code while the script runs. The merge refuses mismatched sources.
2. Install a JDK 17 or newer (`java -version` must work) and Python 3.10 or newer.
3. Plug in power, quit other apps, and run:

       ./scripts/split-run.sh B

   The script downloads the pinned TLC jar (SHA-256 checked), builds the checker, unpacks
   the archived inputs (`results/mined/inputs.tar.gz`), and keeps the Mac awake. If it is
   interrupted, run the same command again: finished runs are skipped.
4. When `results/split/B/progress.log` ends with `DONE`, send back the folder
   `results/split/B`: either commit and push it on a branch, or zip it.

## Machine A

Run `./scripts/split-run.sh A`. On the original machine this starts automatically
after mined validation finishes.

## Merging

Put `results/split/B` next to `results/split/A`, then run `./scripts/merge-split.sh`.
It refuses to run until both roles are done. It archives the timings and machine
descriptions, then regenerates the summary, the figure and the paper's tables.
