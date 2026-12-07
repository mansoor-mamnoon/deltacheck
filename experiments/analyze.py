"""Produce tables, paired bootstrap intervals, and the paper's vector figure."""
import csv
import json
from pathlib import Path
import random
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results" / "raw"
OUT = ROOT / "results" / "processed"
PAPER = ROOT / "paper"
WORKLOADS = ("twophase-4", "twophase-5", "ring-4", "ring-5", "ab-3", "ab-4", "ring-history")
METHODS = ("fresh_exact", "exact", "fresh_projected", "projected",
           "projected_coarse", "projected_bounded", "rows", "repair", "combined")
LABEL = {"twophase-4": "2PC (4)", "twophase-5": "2PC (5)", "ring-4": "Ring (4)",
         "ring-5": "Ring (5)", "ab-3": "AB (3)", "ab-4": "AB (4)", "ring-history": "Ring history"}


def write_csv(path, rows):
    with path.open("w", newline="") as file:
        table = csv.DictWriter(file, rows[0].keys(), lineterminator="\n")
        table.writeheader()
        table.writerows(rows)


def bootstrap(values, seed):
    rng = random.Random(seed)
    n = len(values)
    sampled = sorted(median(rng.choices(values, k=n)) for _ in range(5000))
    return sampled[124], sampled[4874]


def total(row, field, start=0):
    return sum(record[field] for record in row["revisions"][start:])


def summarize(raw, correctness):
    keys = {(row["workload"], row["mode"], row["repeat"]): row for row in raw}
    if len(keys) != len(raw):
        raise ValueError("Duplicate run IDs")
    failed = [row for row in raw if row["status"] != "ok"]
    if failed:
        raise ValueError(f"Resolve or report incomplete timing runs ({len(failed)})")
    repetitions = sorted({row["repeat"] for row in raw})
    for workload in WORKLOADS:
        for mode in ("full", *METHODS):
            for repeat in repetitions:
                sample = keys[workload, mode, repeat]
                trace = [(row["states"], not bool(row["violations"])) for row in sample["revisions"]]
                expected = [(row["states"], row["safe"]) for row in correctness[workload]["stock"]]
                if trace != expected:
                    raise ValueError((workload, mode, repeat, trace, expected))
    results, by_revision = [], []
    for workload in WORKLOADS:
        baseline = [keys[workload, "full", i] for i in repetitions]
        fresh_projection = [keys[workload, "fresh_projected", i] for i in repetitions]
        for mode in ("full", *METHODS):
            rr = [keys[workload, mode, i] for i in repetitions]
            observations = [total(b, "total_ms") / total(r, "total_ms") for b, r in zip(baseline, rr)]
            first = [r["revisions"][0]["total_ms"] for r in rr]
            later = [total(b, "total_ms", 1) / total(r, "total_ms", 1) for b, r in zip(baseline, rr)]
            walls = [b["wall_ms"] / r["wall_ms"] for b, r in zip(baseline, rr)]
            lower, upper = bootstrap(observations, 283291)
            reset_pairs = [total(b, "total_ms") / total(r, "total_ms") for b, r in zip(fresh_projection, rr)]
            reset_low, reset_high = bootstrap(reset_pairs, 943213)
            evaluations = total(rr[0], "evaluations")
            results.append(dict(workload=workload, mode=mode, runs=len(rr), ratio=median(observations),
                low=lower, high=upper, warm_ratio=median(later), process_ratio=median(walls),
                versus_fresh_projected=median(reset_pairs), reset_low=reset_low, reset_high=reset_high,
                ms=median(total(r, "total_ms") for r in rr), first_ms=median(first),
                prepare_ms=median(total(r, "prepare_ms") for r in rr),
                search_ms=median(total(r, "search_ms") for r in rr),
                rss_mib=median(r["rss_bytes"] / 2**20 for r in rr),
                evaluation_fraction=evaluations / total(baseline[0], "evaluations"),
                peak_entries=max(v["entries"] for v in rr[0]["revisions"])))
            for i, v in enumerate(rr[0]["revisions"]):
                base_v = baseline[0]["revisions"][i]
                by_revision.append(dict(workload=workload, mode=mode, revision=i,
                    states=v["states"], violations=v["violations"], evaluations=v["evaluations"],
                    evaluation_fraction=v["evaluations"] / max(base_v["evaluations"], 1),
                    reused_rows=v["reused_rows"], hits=v["hits"], groups=v["groups"],
                    kept_groups=v["kept_groups"], entries=v["entries"],
                    ms=median(r["revisions"][i]["total_ms"] for r in rr),
                    search_ms=median(r["revisions"][i]["search_ms"] for r in rr)))
    return results, by_revision, len(repetitions)


def plot(table):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    matplotlib.rcParams.update({"font.size": 10, "pdf.fonttype": 42})
    modes = ("exact", "fresh_projected", "projected", "rows", "repair", "combined")
    fig, (left, right) = plt.subplots(1, 2, figsize=(9.3, 3.7), sharey=True,
                                      gridspec_kw={"width_ratios": [1.18, 1]})
    colors = ("#555d6b", "#6c569d", "#08747d", "#b14b17", "#a23855", "#2556a1")
    marks = ("o", "s", "D", "v", "^", "P")
    for j, mode in enumerate(modes):
        yy = [i + (j - 2.5) * 0.105 for i in range(len(WORKLOADS))]
        values = [table[w, mode] for w in WORKLOADS]
        ratios = [row["ratio"] for row in values]
        left.errorbar(ratios, yy, xerr=[[r - row["low"] for r, row in zip(ratios, values)],
                                      [row["high"] - r for r, row in zip(ratios, values)]],
                      fmt=marks[j], color=colors[j], capsize=1.7, markersize=4, lw=0.85, label=mode)
        right.scatter([100 * v["evaluation_fraction"] for v in values], yy,
                      color=colors[j], marker=marks[j], s=15)
    left.axvline(1.0, color="0.55", ls="--", lw=0.85)
    left.set_xscale("log", base=2)
    from matplotlib.ticker import FuncFormatter
    left.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:g}"))
    left.set_yticks(range(len(WORKLOADS)), labels=[LABEL[name] for name in WORKLOADS])
    left.invert_yaxis()
    left.set_xlabel("Full / method pipeline time (×)")
    right.set_xlabel("Full successor evaluations used (%)")
    right.set_xlim(-2, 103)
    for ax in (left, right):
        ax.grid(axis="x", color="0.92")
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    labels = [mode.replace("_", " ") for mode in modes]
    fig.legend(left.get_legend_handles_labels()[0], labels, loc="lower center", ncols=6,
               bbox_to_anchor=(0.51, 0.02), frameon=False)
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    fig.savefig(ROOT / "figures" / "performance.pdf", metadata={"CreationDate": None, "ModDate": None})
    plt.close(fig)


def latex(rows, by_revision, count, correctness):
    table = {(row["workload"], row["mode"]): row for row in rows}
    slash = " " + "\\" * 2 + "\n"
    out = []
    for workload in WORKLOADS:
        base = table[workload, "full"]
        cols = [LABEL[workload], f'{base["ms"]:.0f}']
        cols += [f'{table[workload, mode]["ratio"]:.2f}' for mode in
                 ("exact", "fresh_projected", "projected", "rows", "repair", "combined")]
        cols += [f'{table[workload, "projected"]["evaluation_fraction"] * 100:.1f}']
        out.append(" & ".join(cols) + slash)
    (PAPER / "timing-table.tex").write_text("".join(out) + "\x5cbottomrule\n")
    columns = []
    for workload in WORKLOADS:
        base = table[workload, "full"]
        p = table[workload, "projected"]
        b = table[workload, "projected_bounded"]
        c = table[workload, "combined"]
        columns.append(" & ".join([LABEL[workload], f'{base["rss_mib"]:.0f}', f'{p["rss_mib"]:.0f}',
                                   f'{b["rss_mib"]:.0f}', f'{c["rss_mib"]:.0f}',
                                   f'{p["peak_entries"]:,}', f'{b["peak_entries"]:,}']) + slash)
    (PAPER / "memory-table.tex").write_text("".join(columns) + "\x5cbottomrule\n")
    rows = [row for row in by_revision if row["mode"] == "projected" and row["workload"] == "ab-4"]
    ab = table["ab-4", "projected"]
    ab_full = table["ab-4", "full"]
    ab_rows = table["ab-4", "rows"]
    ab_bound = table["ab-4", "projected_bounded"]
    ab_fresh = table["ab-4", "fresh_projected"]
    two = table["twophase-5", "projected"]
    history = table["ring-history", "repair"]
    full_ab = [row for row in by_revision if row["mode"] == "full" and row["workload"] == "ab-4"]
    values = {
        "ABFullCalls": f'{full_ab[2]["evaluations"]:,}',
        "ABProjCalls": f'{rows[2]["evaluations"]:,}',
        "ABProjSpeed": f'{ab["ratio"]:.2f}',
        "ABFullFirst": f'{ab_full["first_ms"]:.0f}',
        "ABProjFirst": f'{ab["first_ms"]:.0f}',
        "ABFreshFirst": f'{ab_fresh["first_ms"]:.0f}',
        "ABFullPrepare": f'{ab_full["prepare_ms"]:.0f}',
        "ABProjPrepare": f'{ab["prepare_ms"]:.0f}',
        "ABProjLow": f'{ab["low"]:.2f}',
        "ABProjHigh": f'{ab["high"]:.2f}',
        "ABFreshSpeed": f'{ab_fresh["ratio"]:.2f}',
        "ABCrossSpeed": f'{ab["versus_fresh_projected"]:.2f}',
        "ABCrossLow": f'{ab["reset_low"]:.2f}',
        "ABCrossHigh": f'{ab["reset_high"]:.2f}',
        "ABWallSpeed": f'{ab["process_ratio"]:.2f}',
        "ABRowSpeed": f'{ab_rows["ratio"]:.2f}',
        "ABRowMemory": f'{ab_rows["rss_mib"]:.0f}',
        "ABFullMemory": f'{ab_full["rss_mib"]:.0f}',
        "ABProjMemory": f'{ab["rss_mib"]:.0f}',
        "ABBoundMemory": f'{ab_bound["rss_mib"]:.0f}',
        "ABBoundCallsPct": f'{ab_bound["evaluation_fraction"] * 100:.1f}',
        "ABProjCallsPct": f'{ab["evaluation_fraction"] * 100:.1f}',
        "TwoCrossSpeed": f'{two["versus_fresh_projected"]:.2f}',
        "TwoProjSpeed": f'{two["ratio"]:.2f}',
        "HistoryRepairFull": f'{history["ratio"]:.2f}',
        "HistoryRepairFirst": f'{history["first_ms"]:.0f}',
        "RunsPerCase": str(count), "TimedJobs": str(count * len(WORKLOADS) * (1 + len(METHODS))),
        "CorpusMax": f'{max(s["max_states"] for s in correctness.values()):,}',
        "CorrectRevisions": str(sum(s["revisions"] for s in correctness.values())),
        "PublicRevisions": str(sum(correctness[w]["revisions"] for w in WORKLOADS)),
        "MaxProjectionGain": f'{max(table[w, "projected"]["ratio"] for w in WORKLOADS):.2f}',
        "MinProjectionGain": f'{min(table[w, "projected"]["ratio"] for w in WORKLOADS):.2f}',
        "ABLargestEvaluations": f'{rows[2]["evaluations"]:,}',
        "ABLargestStates": f'{rows[2]["states"]:,}',
        "HistoryRepairWarm": f'{table["ring-history", "repair"]["warm_ratio"]:.2f}',
    }
    (PAPER / "metrics.tex").write_text("".join("\\newcommand{\\" + name + "}{" + value + "}\n"
                                             for name, value in values.items()))
    plot(table)


def main():
    raw = [json.loads(line) for line in (RAW / "timings.jsonl").read_text().splitlines()]
    correctness = json.loads((RAW / "correctness.json").read_text())
    OUT.mkdir(exist_ok=True)
    rows, by_revision, count = summarize(raw, correctness)
    write_csv(OUT / "sequences.csv", rows)
    write_csv(OUT / "revisions.csv", by_revision)
    latex(rows, by_revision, count, correctness)


if __name__ == "__main__":
    main()
