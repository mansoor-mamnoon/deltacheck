"""Generate every evaluation table and number macro used by paper/oopsla.tex from results/.

Inputs (all committed): results/mutants.json, results/historical/<model>/{summary,correctness}.json,
results/mined/summary.json and results/validation/summary.json. Outputs go to paper/generated/.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
OUT = ROOT / "paper" / "generated"


def load(path):
    return json.loads(path.read_text()) if path.exists() else None


def macro(name, value):
    return f"\\newcommand{{\\{name}}}{{{value}}}\n"


def fmt(value, digits=2):
    return f"{value:.{digits}f}"


def thousands(value):
    return f"{value:,}"


def mutants_table(mutants):
    rows = []
    for name, result in mutants.items():
        outcome = f"killed ({result['series']})" if result["killed"] else "survived$^\\dagger$"
        rows.append(f"\\texttt{{{name}}} & {result['description']} & {outcome}\\\\")
    return "\n".join([r"\begin{tabular}{@{}lp{0.5\linewidth}l@{}}", r"\toprule",
                      r"Mutant & Weakened obligation & Outcome\\", r"\midrule", *rows,
                      r"\bottomrule", r"\end{tabular}", ""])


HISTORY_ROWS = (
    ("stock_tlc", "Stock TLC, 1 worker"),
    ("stock_tlc_parallel", "Stock TLC, all workers"),
    ("full", "Full traversal"),
    ("fresh_projected_no_guards", "Fresh projection, whole actions"),
    ("fresh_projected", "Fresh projection, plans"),
    ("projected_no_guards", "Retained projection, whole actions"),
    ("projected_by_name", "Retained projection, name-keyed"),
    ("projected_plan_only", "Retained projection, plans only"),
    ("unfactored_fresh_projected", "Fresh projection, no target factoring"),
    ("unfactored_projected", "Retained projection, no target factoring"),
    ("projected", "Retained projection, plans"),
    ("repair", "Witness repair"),
    ("combined", "Combined"),
)


def history_table(histories):
    models = [m for m in ("mongo", "tidb", "flash") if histories.get(m)]
    header = " & ".join(f"\\multicolumn{{2}}{{c}}{{{ {'mongo': 'MongoDB', 'tidb': 'TiDB', 'flash': 'FLASH'}[m] }}}"
                        for m in models)
    lines = [r"\begin{tabular}{@{}l" + "rr" * len(models) + "@{}}", r"\toprule",
             f" & {header}\\\\",
             "Method & " + " & ".join(["Evals & Warm"] * len(models)) + r"\\", r"\midrule"]
    for key, label in HISTORY_ROWS:
        cells = []
        for m in models:
            timing = histories[m]["timings"].get(key)
            if timing is None:
                cells += ["--", "--"]
                continue
            evaluations = sum(timing["action_evaluations_per_revision"][1:])
            ratio = timing["warm_pipeline_ratio_to_fresh_projection"]["median"]
            # Stock TLC does not count DeltaCheck's action evaluations.
            shown = "n/a" if key.startswith("stock_tlc") else thousands(evaluations)
            cells += [shown, fmt(ratio) + r"$\times$"]
        lines.append(label + " & " + " & ".join(cells) + r"\\")
    lines += [r"\bottomrule", r"\end{tabular}", ""]
    return "\n".join(lines)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    numbers = []
    mutants = load(RESULTS / "mutants.json")
    if mutants:
        (OUT / "mutants-table.tex").write_text(mutants_table(mutants))
        numbers.append(macro("MutantsTotal", len(mutants)))
        numbers.append(macro("MutantsKilled", sum(m["killed"] for m in mutants.values())))
    validation = load(RESULTS / "validation" / "summary.json")
    if validation:
        numbers.append(macro("SuiteRevisions", sum(v["revisions"] for v in validation.values())))
        numbers.append(macro("SuiteSeries", len(validation)))
    histories = {}
    for model in ("mongo", "tidb", "flash"):
        histories[model] = load(RESULTS / "historical" / model / "summary.json")
    if any(histories.values()):
        (OUT / "history-table.tex").write_text(history_table(histories))
        for model, summary in histories.items():
            if not summary:
                continue
            name = {"mongo": "Mongo", "tidb": "Tidb", "flash": "Flash"}[model]
            timings = summary["timings"]
            for key, label in (("projected", "Projected"), ("combined", "Combined"),
                               ("projected_no_guards", "ProjectedNoGuards"), ("repair", "Repair"),
                               ("projected_plan_only", "PlanOnly"), ("stock_tlc", "Stock"),
                               ("stock_tlc_parallel", "StockParallel")):
                if key in timings:
                    numbers.append(macro(f"{name}{label}Warm",
                                         fmt(timings[key]["warm_pipeline_ratio_to_fresh_projection"]["median"])))
                    numbers.append(macro(f"{name}{label}Seq",
                                         fmt(timings[key]["sequence_wall_ratio_to_full"]["median"])))
                    numbers.append(macro(f"{name}{label}Evals", thousands(
                        sum(timings[key]["action_evaluations_per_revision"][1:]))))
            for key, label in (("projected", "Projected"), ("full", "Full")):
                if key in timings and timings[key]["peak_rss_mib"] is not None:
                    numbers.append(macro(f"{name}{label}Rss", f"{timings[key]['peak_rss_mib']:.0f}"))
            for key, label in (("full", "Full"), ("fresh_projected", "Fresh"),
                               ("fresh_projected_no_guards", "FreshNoGuards"),
                               ("unfactored_fresh_projected", "UnfactoredFresh")):
                if key in timings:
                    numbers.append(macro(f"{name}{label}Evals", thousands(
                        sum(timings[key]["action_evaluations_per_revision"][1:]))))
    mined = load(RESULTS / "mined" / "summary.json")
    if mined:
        totals = mined["totals"]
        numbers.append(macro("MinedSequences", totals["sequences"]))
        numbers.append(macro("MinedRevisions", totals["revisions"]))
        numbers.append(macro("MinedWarmRevisions", totals["warm_revisions"]))
        numbers.append(macro("MinedCertified", fmt(100 * totals["certified_fraction"], 0) + r"\%"))
        numbers.append(macro("MinedKept", fmt(100 * totals["kept_fraction_of_certified"], 0) + r"\%"))
        numbers.append(macro("MinedZeroEval", totals["zero_evaluation_revisions"]))
        for title, comparison in mined["comparisons"].items():
            key = "".join(word.capitalize() for word in re.split(r"[^A-Za-z0-9]+", title) if word)
            numbers.append(macro(f"Mined{key}Geo", fmt(comparison["geomean"])))
            numbers.append(macro(f"Mined{key}Faster", comparison["faster"]))
            numbers.append(macro(f"Mined{key}Slower", comparison["slower"]))
            numbers.append(macro(f"Mined{key}Max", fmt(comparison["max"])))
            if comparison["evaluation_geomean"] is not None:
                numbers.append(macro(f"Mined{key}EvalGeo", fmt(comparison["evaluation_geomean"])))
        (OUT / "mined-table.tex").write_text((ROOT / "paper" / "mined-table.tex").read_text())
    # Any macro the manuscript uses without data yet renders as a visible placeholder.
    defined = {re.search(r"newcommand\{\\(\w+)\}", line)[1] for line in numbers}
    used = set()
    for tex in (ROOT / "paper").rglob("*.tex"):
        if "generated" not in tex.parts:
            used |= set(re.findall(r"\\((?:Mined|Mongo|Tidb|Flash|Mutants|Suite)\w*)", tex.read_text()))
    missing = sorted(used - defined)
    numbers += [macro(name, r"\textbf{??}") for name in missing]
    for table in ("mutants-table", "history-table", "mined-table"):
        if not (OUT / f"{table}.tex").exists():
            (OUT / f"{table}.tex").write_text(r"\textbf{?? table pending data ??}" + "\n")
    (OUT / "numbers.tex").write_text("".join(numbers))
    print(f"{len(numbers) - len(missing)} macros, {len(missing)} placeholders: {missing}")


if __name__ == "__main__":
    main()
