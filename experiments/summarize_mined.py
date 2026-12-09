"""Summarize mined-corpus timings and coverage into JSON and a LaTeX table.

Warm time is the sum of in-JVM total_ms over every revision after the first, i.e. the
re-verification work after each historical commit. Each variant's per-sequence value is
the median over repetitions. Ratios are baseline / candidate, so above one is faster.
"""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[1]
COMPARISONS = (
    ("Commit workflow vs. stock TLC", "stock_tlc", "projected_commit"),
    ("Commit workflow vs. cold DeltaCheck", "full_commit", "projected_commit"),
    ("Cold DeltaCheck vs. stock TLC", "stock_tlc", "full_commit"),
    ("Graph reuse vs. full", "full", "graph"),
    ("Adaptive vs. fresh projection", "fresh_projected", "auto"),
    ("Adaptive vs. full", "full", "auto"),
    ("Projected vs. graph reuse", "graph", "projected"),
    ("Projected vs. stock TLC", "stock_tlc", "projected"),
    ("Retention", "fresh_projected", "projected"),
    ("Projected vs. full", "full", "projected"),
    ("Guard plans (retained)", "projected_no_guards", "projected"),
    ("Content addressing", "projected_by_name", "projected"),
    ("Whole-action table first", "projected_plan_only", "projected"),
    ("Filtered rows", "projected_no_filtered", "projected"),
)


def geomean(values):
    return math.exp(sum(map(math.log, values)) / len(values)) if values else float("nan")


def geomean_ci(values, seed=480211, resamples=10000):
    """Percentile bootstrap 95% interval of the geometric mean, resampling sequences (the unit
    that varies independently); repetitions are already folded into each sequence's median."""
    if len(values) < 2:
        return None
    import random
    rng = random.Random(seed)
    logs = [math.log(v) for v in values]
    n = len(logs)
    means = sorted(math.exp(sum(rng.choices(logs, k=n)) / n) for _ in range(resamples))
    return means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def spread(rows):
    """Relative spread of one variant's warm time over repetitions: (max - min) / median."""
    costs = [sum(r.get("process_wall_ms", r["total_ms"]) for r in row["revisions"][1:]) for row in rows]
    middle = statistics.median(costs)
    return (max(costs) - min(costs)) / middle if middle > 0 and len(costs) > 1 else 0.0


SIZE_STRATA = (("small (<10k states)", 0, 10_000), ("medium (10k-100k)", 10_000, 100_000),
               ("large (>=100k)", 100_000, float("inf")))


def load(paths):
    rows = [json.loads(line) for path in paths for line in path.read_text().splitlines() if line.strip()]
    grouped = defaultdict(lambda: defaultdict(list))
    for row in rows:
        grouped[row["workload"]][row["mode"]].append(row)
    return grouped


def warm(rows, field="total_ms"):
    """Median over repetitions of the time after the first revision. A process-per-revision run
    counts each revision's whole process (JVM start-up, cache I/O), like stock TLC's rows."""
    def cost(r):
        return r.get("process_wall_ms", r[field])
    return statistics.median(sum(cost(r) for r in row["revisions"][1:]) for row in rows)


def edit_class(edit):
    """One semantic class per re-check, from the certificate comparison of DC_EDIT."""
    if edit.get("uncertified") and edit["uncertified"] == edit["groups"]:
        return "outside certified fragment"
    if edit.get("revert_of", -1) >= 0:
        return "revert to an earlier revision"
    if edit["added"] or edit["removed"]:
        return "actions added or removed"
    if edit["changed"]:
        return "action edited"
    if edit["guard_only"]:
        return "guard-only edit"
    if edit["restriction"] or edit["constraints_changed"]:
        return "bound or constraint edit"
    if edit["renamed"]:
        return "rename only"
    if edit["init_changed"]:
        return "initial predicate edit"
    if edit["invariants_changed"]:
        return "invariant-only edit"
    return "no semantic change to certified objects"


def edit_breakdown(grouped):
    """Classify every re-check once (edits are identical across modes and repetitions)."""
    from collections import Counter
    classes, zero = Counter(), Counter()
    for name, variants in grouped.items():
        rows = variants.get("projected")
        if not rows or "edit" not in rows[0]["revisions"][0]:
            continue
        for revision in rows[0]["revisions"][1:]:
            label = edit_class(revision["edit"])
            classes[label] += 1
            if revision["evaluations"] == 0:
                zero[label] += 1
    return {"recheck_classes": dict(classes), "zero_evaluation_by_class": dict(zero)}


def summarize(grouped, correctness):
    per_sequence = {}
    for name, variants in sorted(grouped.items()):
        if any(label not in variants for _, _, label in COMPARISONS) or "full" not in variants:
            continue
        first = variants["projected"][0]["revisions"]
        groups = sum(r["groups"] for r in first[1:])
        certified = sum(r["certified_groups"] for r in first[1:])
        kept = sum(r["kept_groups"] for r in first[1:])
        evaluations = {label: statistics.median(sum(r["evaluations"] for r in row["revisions"][1:])
                                                 for row in rows)
                       for label, rows in variants.items()}
        per_sequence[name] = {
            "revisions": len(first),
            "max_states": max(r["states"] for r in first),
            "groups": groups, "certified_groups": certified, "kept_groups": kept,
            "zero_evaluation_revisions": sum(r["evaluations"] == 0 for r in first[1:]),
            "warm_ms": {label: warm(rows) for label, rows in variants.items()},
            "repetition_spread": {label: spread(rows) for label, rows in variants.items()},
            "wall_ms": {label: statistics.median(r["wall_ms"] for r in rows) for label, rows in variants.items()},
            "warm_evaluations": evaluations,
            "stock_tlc_revisions": len(correctness.get(name, {}).get("stock", [])),
        }
    comparisons = {}
    for title, baseline, candidate in COMPARISONS:
        ratios = {name: s["warm_ms"][baseline] / s["warm_ms"][candidate]
                  for name, s in per_sequence.items() if s["warm_ms"][candidate] > 0}
        evaluation_ratios = [s["warm_evaluations"][baseline] / s["warm_evaluations"][candidate]
                             for s in per_sequence.values()
                             if s["warm_evaluations"][candidate] > 0 and s["warm_evaluations"][baseline] > 0]
        values = sorted(ratios.values())
        comparisons[title] = {
            "baseline": baseline, "candidate": candidate, "sequences": len(values),
            "geomean": geomean(values), "geomean_ci95": geomean_ci(values),
            "median": statistics.median(values) if values else None,
            "by_size": {label: {"sequences": len(part), "geomean": geomean(part), "geomean_ci95": geomean_ci(part)}
                        for label, low, high in SIZE_STRATA
                        for part in [[r for n, r in ratios.items()
                                      if low <= per_sequence[n]["max_states"] < high]] if part},
            "min": values[0] if values else None, "max": values[-1] if values else None,
            "faster": sum(v > 1.05 for v in values), "slower": sum(v < 1 / 1.05 for v in values),
            "evaluation_geomean": geomean(evaluation_ratios) if evaluation_ratios else None,
        }
    revisions = sum(s["revisions"] for s in per_sequence.values())
    warm_revisions = sum(s["revisions"] - 1 for s in per_sequence.values())
    totals = {
        "sequences": len(per_sequence), "revisions": revisions, "warm_revisions": warm_revisions,
        "certified_fraction": sum(s["certified_groups"] for s in per_sequence.values())
            / max(1, sum(s["groups"] for s in per_sequence.values())),
        "kept_fraction_of_certified": sum(s["kept_groups"] for s in per_sequence.values())
            / max(1, sum(s["certified_groups"] for s in per_sequence.values())),
        "zero_evaluation_revisions": sum(s["zero_evaluation_revisions"] for s in per_sequence.values()),
        "stock_tlc_revisions": sum(s["stock_tlc_revisions"] for s in per_sequence.values()),
    }
    repetitions = min((len(rows) for variants in grouped.values() for rows in variants.values()), default=0)
    variants = sorted({label for s in per_sequence.values() for label in s["repetition_spread"]})
    dispersion = {label: {"median_relative_spread": statistics.median(
                              s["repetition_spread"][label] for s in per_sequence.values()),
                          "max_relative_spread": max(s["repetition_spread"][label] for s in per_sequence.values())}
                  for label in variants}
    return {"totals": totals, "dispersion": dispersion, "comparisons": comparisons, "sequences": per_sequence,
            "edits": edit_breakdown(grouped), "repetitions": repetitions}


def latex(summary):
    lines = [r"\begin{tabular}{lrrrrrr}", r"\toprule",
             r"Comparison & Seq. & Geomean & 95\% CI & Range & Faster & Slower\\", r"\midrule"]
    for title, c in summary["comparisons"].items():
        if not c["sequences"]:
            continue
        ci = c.get("geomean_ci95")
        interval = f"{ci[0]:.2f}--{ci[1]:.2f}" if ci else "--"
        lines.append(f"{title} & {c['sequences']} & {c['geomean']:.2f}$\\times$ & {interval} & "
                     f"{c['min']:.2f}--{c['max']:.2f} & {c['faster']} & {c['slower']}\\\\")
    lines += [r"\bottomrule", r"\end{tabular}", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=ROOT / ".work" / "mined-eval")
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "mined")
    args = parser.parse_args()
    correctness = {}
    for part in sorted(args.work.glob("correctness*.json")):
        correctness.update(json.loads(part.read_text()))
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "correctness.json").write_text(json.dumps(correctness, indent=2) + "\n")
    # Machines time disjoint workloads (mined_eval --shard); every ratio is paired within a workload.
    parts = sorted(args.work.glob("timings*.jsonl"))
    summary = summarize(load(parts), correctness)
    summary["machines"] = [json.loads(m.read_text()).get("machine")
                           for m in sorted(args.work.glob("timing-manifest*.json"))]
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (ROOT / "paper" / "mined-table.tex").write_text(latex(summary))
    print(json.dumps({"totals": summary["totals"], "comparisons": summary["comparisons"]}, indent=2))


if __name__ == "__main__":
    main()
