"""Generate every evaluation table and number macro used by paper/oopsla.tex from results/.

Inputs (all committed): results/mutants.json, results/historical/<model>/{summary,correctness}.json,
results/mined/summary.json and results/validation/summary.json. Outputs go to paper/generated/.
"""

import json
import math
import re
import sys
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
    return "\n".join([r"\begin{tabular}{@{}lp{0.36\linewidth}l@{}}", r"\toprule",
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


EDIT_ORDER = ("no semantic change to certified objects", "invariant-only edit", "initial predicate edit",
              "bound or constraint edit", "guard-only edit", "rename only", "revert to an earlier revision",
              "action edited", "actions added or removed", "outside certified fragment")


def edits_table(corpus, everything):
    from collections import Counter
    c1 = Counter(e["class"] for e in corpus)
    z1 = Counter(e["class"] for e in corpus if e.get("zero_evaluation"))
    c2 = Counter(e["class"] for e in everything)
    lines = [r"\begin{tabular}{@{}lrr@{}}", r"\toprule",
             r"Edit class (certificate comparison) & Mined corpus & All histories\\", r"\midrule"]
    for label in EDIT_ORDER:
        lines.append(f"{label[0].upper() + label[1:]} & {c1.get(label, 0)} & {c2.get(label, 0)}\\\\")
    lines += [r"\midrule", f"Total re-checks & {len(corpus)} & {len(everything)}\\\\",
              r"\bottomrule", r"\end{tabular}", ""]
    return "\n".join(lines)


LARGE_REPEATS = {}


def large_table(records):
    """One row per workload/runner: cold and warm seconds and peak memory."""
    lines = [r"\begin{tabular}{@{}llrrrr@{}}", r"\toprule",
             r"Workload & Runner & States & Parent (s) & Child (s) & Peak RSS (GiB)\\", r"\midrule"]
    for workload, rows in records.items():
        name = {"mongo-server47430": "SERVER-47430", "mongo-server45853": "SERVER-45853"}.get(workload, workload)
        stock = {}
        for r in rows:
            if r["runner"].startswith("stock"):
                stock.setdefault(r["runner"], {})[r["revision"]] = r
        for runner, label in (("stock-tlc-1", "Stock TLC, 1 worker"), ("stock-tlc-8", "Stock TLC, 8 workers")):
            if runner in stock and 0 in stock[runner] and 1 in stock[runner]:
                a, b = stock[runner][0], stock[runner][1]
                rss = max(a["rss_bytes"] or 0, b["rss_bytes"] or 0) / 2**30
                lines.append(f"{name} & {label} & {thousands(b['states'] or 0)} & {a['wall_s']:.0f} & {b['wall_s']:.0f} & {rss:.1f}\\\\")
        for r in rows:
            if r["runner"] == "resident" and "revisions" not in r:
                lines.append(f"{name} & DeltaCheck {r['mode'].replace('_', ' ')} & \\multicolumn{{4}}{{l}}{{did not complete}}\\\\")
                continue
            if "mode" not in r or r["runner"].startswith("stock"):
                continue
            label = r["mode"].replace("_", " ") + ("$^\\ast$" if r.get("tables") == "interned" else "")
            if id(r) in LARGE_REPEATS:
                label += f" (median of {LARGE_REPEATS[id(r)]})"
            if r["runner"] == "cold-child" and "revisions" in r:
                child = r["revisions"][0]
                lines.append(f"{name} & DeltaCheck {label}, cold & {thousands(child['states'])} & -- & "
                             f"{child['total_ms']/1000:.1f} & {(r['rss_bytes'] or 0)/2**30:.1f}\\\\")
                continue
            if r["runner"] == "cold-child":
                lines.append(f"{name} & DeltaCheck {label}, cold & \\multicolumn{{4}}{{l}}{{did not complete}}\\\\")
                continue
            if r["runner"] == "resident":
                revs = r["revisions"]
                lines.append(f"{name} & DeltaCheck {label} & {thousands(revs[-1]['states'])} & "
                             f"{revs[0]['total_ms']/1000:.0f} & {revs[1]['total_ms']/1000:.1f} & {(r['rss_bytes'] or 0)/2**30:.1f}\\\\")
        if any(r["runner"] == "process-per-revision" and r.get("status") == "failed" for r in rows):
            lines.append(f"{name} & DeltaCheck projected & \\multicolumn{{4}}{{l}}{{exceeded 16\\,GiB RAM}}\\\\")
        commit = {r["revision"]: r for r in rows if r["runner"] == "process-per-revision" and "revisions" in r}
        if 0 in commit and 1 in commit:
            lines.append(f"{name} & DeltaCheck commit workflow & {thousands(commit[1]['revisions'][0]['states'])} & "
                         f"{commit[0]['wall_s']:.0f} & {commit[1]['wall_s']:.1f} & {max(commit[0]['rss_bytes'] or 0, commit[1]['rss_bytes'] or 0)/2**30:.1f}\\\\")
        lines.append(r"\midrule")
    lines[-1] = r"\bottomrule"
    lines += [r"\end{tabular}", ""]
    return "\n".join(lines)


PROFILE_FIELDS = (("effect_ms", "Effects"), ("guard_ms", "Guards"), ("lookup_ms", "Lookup and reconstruction"),
                  ("restrict_ms", "Target restriction"), ("witness_other_ms", "Witnesses and other"),
                  ("invariant_ms", "Invariants"), ("gc_ms", "GC"))


def profile_table(profile, workload="mongo"):
    data = profile.get(workload, {})
    modes = [m for m in ("full", "fresh_projected", "projected", "graph", "auto") if m in data]
    lines = [r"\begin{tabular}{@{}l" + "r" * len(modes) + "@{}}", r"\toprule",
             "Component (ms) & " + " & ".join(m.replace("_", " ") for m in modes) + r"\\", r"\midrule"]
    for field, label in PROFILE_FIELDS:
        lines.append(label + " & " + " & ".join(f"{data[m].get(field, 0):.0f}" for m in modes) + r"\\")
    lines.append(r"\midrule")
    lines.append("Warm revision total & " + " & ".join(f"{data[m]['total_ms']:.0f}" for m in modes) + r"\\")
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
        numbers.append(macro("MinedRepeat", mined.get("repetitions", "??")))
        if mined.get("dispersion"):
            spreads = [v["median_relative_spread"] for v in mined["dispersion"].values()]
            numbers.append(macro("MinedSpreadMax", f"{100 * max(spreads):.1f}"))
            worst = [v["max_relative_spread"] for v in mined["dispersion"].values()]
            numbers.append(macro("MinedSpreadWorst", f"{100 * max(worst):.0f}"))
        # Size of the corpus: states per sequence and the full search's warm time.
        import statistics as _st
        seq_states = [v["max_states"] for v in mined["sequences"].values()]
        numbers.append(macro("MinedMedianStates", thousands(round(_st.median(seq_states)))))
        numbers.append(macro("MinedUnderThousand", sum(x < 1000 for x in seq_states)))
        numbers.append(macro("MinedOverHundredK", sum(x >= 100000 for x in seq_states)))
        numbers.append(macro("MinedMedianFullMs", f"{_st.median(v['warm_ms']['full'] for v in mined['sequences'].values()):.0f}"))
        strata = {"small (<10k states)": "Small", "medium (10k-100k)": "Medium", "large (>=100k)": "Large"}
        for title, key in (("Graph reuse vs. full", "GraphVsFull"), ("Projected vs. graph reuse", "TablesVsGraph")):
            for stratum, tag in strata.items():
                entry = mined["comparisons"][title]["by_size"].get(stratum)
                if entry:
                    numbers.append(macro(f"Mined{key}{tag}", f"{entry['geomean']:.2f}"))
                    numbers.append(macro(f"Mined{key}{tag}Ci", f"{entry['geomean_ci95'][0]:.2f}--{entry['geomean_ci95'][1]:.2f}"))
                    numbers.append(macro(f"Mined{tag}Sequences", entry["sequences"]))
        for title, comparison in mined["comparisons"].items():
            key = "".join(word.capitalize() for word in re.split(r"[^A-Za-z0-9]+", title) if word)
            numbers.append(macro(f"Mined{key}Geo", fmt(comparison["geomean"])))
            numbers.append(macro(f"Mined{key}Faster", comparison["faster"]))
            numbers.append(macro(f"Mined{key}Slower", comparison["slower"]))
            numbers.append(macro(f"Mined{key}Max", fmt(comparison["max"])))
            if comparison.get("geomean_ci95"):
                low, high = comparison["geomean_ci95"]
                numbers.append(macro(f"Mined{key}Ci", f"{fmt(low)}--{fmt(high)}"))
            if comparison["evaluation_geomean"] is not None:
                numbers.append(macro(f"Mined{key}EvalGeo", fmt(comparison["evaluation_geomean"])))
        (OUT / "mined-table.tex").write_text((ROOT / "paper" / "mined-table.tex").read_text())
    corpus_edits = load(RESULTS / "mined" / "edit-classes.json")
    all_edits = load(RESULTS / "mined" / "edit-classes-all.json")
    if corpus_edits and all_edits:
        (OUT / "edits-table.tex").write_text(edits_table(corpus_edits, all_edits))
        from collections import Counter
        numbers.append(macro("EditsCorpus", len(corpus_edits)))
        numbers.append(macro("EditsAll", len(all_edits)))
        numbers.append(macro("EditsAllSequences", len({e["sequence"] for e in all_edits})))
        counts = Counter(e["class"] for e in all_edits)
        numbers.append(macro("EditsAllGuardOnly", counts.get("guard-only edit", 0)))
        numbers.append(macro("EditsAllGuardGroups", sum(1 for e in all_edits if e["edit"]["guard_only"])))
        numbers.append(macro("EditsAllBound", counts.get("bound or constraint edit", 0)))
        numbers.append(macro("EditsAllRevert", counts.get("revert to an earlier revision", 0)))
        numbers.append(macro("EditsAllRename", counts.get("rename only", 0)))
        unchanged = sum(counts.get(c, 0) for c in ("no semantic change to certified objects",
                                                    "invariant-only edit", "revert to an earlier revision"))
        numbers.append(macro("EditsAllNoActionChange", unchanged))
        numbers.append(macro("EditsAllInside", len(all_edits) - counts.get("outside certified fragment", 0)))
        numbers.append(macro("EditsAllOutside", counts.get("outside certified fragment", 0)))
        partial_all = [e for e in all_edits if e["class"] != "outside certified fragment" and e["edit"]["same"] > 0
                       and sum(e["edit"].get(k, 0) for k in ("changed", "guard_only", "restriction", "added", "removed")) > 0]
        numbers.append(macro("EditsAllPartial", len(partial_all)))
        numbers.append(macro("EditsAllRest", len(all_edits) - counts.get("outside certified fragment", 0) - unchanged - len(partial_all)))
        acted = counts.get("action edited", 0) + counts.get("actions added or removed", 0)
        numbers.append(macro("EditsAllOther", len(all_edits) - counts.get("outside certified fragment", 0) - unchanged - acted))
        numbers.append(macro("EditsAllAction", counts.get("action edited", 0) + counts.get("actions added or removed", 0)))
        corpus_counts = Counter(e["class"] for e in corpus_edits)
        numbers.append(macro("EditsCorpusNoChange", corpus_counts.get("no semantic change to certified objects", 0)))
        numbers.append(macro("EditsCorpusAction", corpus_counts.get("action edited", 0)))
        numbers.append(macro("EditsCorpusRevert", corpus_counts.get("revert to an earlier revision", 0)))
        numbers.append(macro("EditsCorpusInvariant", corpus_counts.get("invariant-only edit", 0)))
        numbers.append(macro("EditsCorpusOutside", corpus_counts.get("outside certified fragment", 0)))
    large = {}
    for path in sorted((RESULTS / "large").glob("*.jsonl")):
        large[path.stem] = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    # Repeated runs of one mode (SERVER-47430's retained and fresh child) are reported by the
    # run with the median child time, so the table, the prose and the slides quote one value.
    repeats, large_all = {}, {k: list(v) for k, v in large.items()}
    for workload, rows in large.items():
        groups = {}
        for r in rows:
            if r.get("runner") in ("resident", "cold-child") and "revisions" in r:
                groups.setdefault((r["runner"], r.get("mode"), r.get("tables")), []).append(r)
        slot = {}
        for (runner, *_), members in groups.items():
            if len(members) > 1:
                child = (lambda r, i=1 if runner == "resident" else 0: r["revisions"][i]["total_ms"])
                keep = sorted(members, key=child)[(len(members) - 1) // 2]
                repeats[id(keep)] = len(members)
                slot[id(members[0])] = keep
                slot.update({id(r): None for r in members[1:]})
        large[workload] = [slot.get(id(r), r) for r in rows if slot.get(id(r), r) is not None]
    LARGE_REPEATS.update(repeats)
    if large:
        (OUT / "large-table.tex").write_text(large_table(large))
        for workload, prefix in (("mongo-server47430", "LargeMongo"), ("mongo-server45853", "LargeRaft")):
            rows = large.get(workload, [])
            for r in rows:
                if r["runner"].startswith("stock") and r["revision"] == 0:
                    numbers.append(macro(f"{prefix}ParentStates", thousands(r["states"] or 0)))
                    tag = "TLCOne" if r["runner"] == "stock-tlc-1" else "TLCEight"
                    numbers.append(macro(f"{prefix}{tag}Parent", f"{r['wall_s']:.0f}"))
                if r["runner"].startswith("stock") and r["revision"] == 1:
                    tag = "TLCOne" if r["runner"] == "stock-tlc-1" else "TLCEight"
                    numbers.append(macro(f"{prefix}{tag}Child", f"{r['wall_s']:.0f}"))
                    numbers.append(macro(f"{prefix}States", thousands(r["states"] or 0)))
                if r["runner"] == "cold-child" and "revisions" in r:
                    tag = "".join(w.capitalize() for w in r["mode"].split("_"))
                    child = r["revisions"][0]
                    numbers.append(macro(f"{prefix}Cold{tag}Child", f"{child['total_ms'] / 1000:.0f}"))
                    numbers.append(macro(f"{prefix}Cold{tag}ChildEvals", thousands(child["evaluations"])))
                    numbers.append(macro(f"{prefix}Cold{tag}Rss", f"{(r['rss_bytes'] or 0) / 2**30:.1f}"))
                if r["runner"] == "resident" and "revisions" in r:
                    tag = "".join(w.capitalize() for w in r["mode"].split("_"))
                    child = r["revisions"][1]
                    numbers.append(macro(f"{prefix}{tag}Child", f"{child['total_ms'] / 1000:.1f}"))
                    numbers.append(macro(f"{prefix}{tag}ChildEvals", thousands(child["evaluations"])))
                    numbers.append(macro(f"{prefix}{tag}Rss", f"{(r['rss_bytes'] or 0) / 2**30:.1f}"))
                    numbers.append(macro(f"{prefix}{tag}Parent", f"{r['revisions'][0]['total_ms'] / 1000:.0f}"))
                    numbers.append(macro(f"{prefix}{tag}ParentEvals", thousands(r["revisions"][0]["evaluations"])))
                if r["runner"] == "process-per-revision" and r["revision"] == 1 and "revisions" in r:
                    numbers.append(macro(f"{prefix}CommitChild", f"{r['wall_s']:.1f}"))
                    persist = r["revisions"][0].get("persist") or {}
                    numbers.append(macro(f"{prefix}CommitIo", f"{persist.get('io_ms', 0) / 1000:.1f}"))
    # SERVER-47430 profiles, from the DC_PROFILE / DC_SEQUENCE / DC_INTERNED lines of the runs.
    def dc_lines(name, tag):
        path = RESULTS / "large" / name
        if not path.exists():
            return []
        return [json.loads(line.split(" ", 1)[1]) for line in path.read_text().splitlines()
                if line.startswith(tag + " ")]
    resident_profile = dc_lines("mongo-server47430-interned-resident.log", "DC_PROFILE")
    resident_sequence = dc_lines("mongo-server47430-interned-resident.log", "DC_SEQUENCE")
    cold_profile = dc_lines("mongo-server47430-cold-fresh_projected-interned.log", "DC_PROFILE")
    cold_sequence = dc_lines("mongo-server47430-cold-fresh_projected-interned.log", "DC_SEQUENCE")
    interned = dc_lines("mongo-server47430-interned-resident.log", "DC_INTERNED")
    if len(resident_profile) == 2 and cold_profile and len(resident_sequence) == 2 and cold_sequence:
        child, cold = resident_profile[1], cold_profile[0]
        numbers.append(macro("LargeMongoLookupRetained", f"{child['lookup_ms'] / 1000:.0f}"))
        numbers.append(macro("LargeMongoLookupCold", f"{cold['lookup_ms'] / 1000:.0f}"))
        numbers.append(macro("LargeMongoStoreRetained", f"{child['store_ms'] / 1000:.0f}"))
        numbers.append(macro("LargeMongoStoreCold", f"{cold['store_ms'] / 1000:.0f}"))
        numbers.append(macro("LargeMongoEffectCold", f"{cold['effect_ms'] / 1000:.0f}"))
        numbers.append(macro("LargeMongoEntriesRetained", f"{resident_sequence[1]['entries'] / 1e6:.1f}"))
        numbers.append(macro("LargeMongoEntriesCold", f"{cold_sequence[0]['entries'] / 1e6:.1f}"))
        numbers.append(macro("LargeMongoParentStoreGb", f"{resident_sequence[0]['store_bytes'] / 1e9:.1f}"))
        child_s = resident_sequence[1]["total_ms"] / 1000
        stock = {r["runner"]: r for r in large.get("mongo-server47430", [])
                 if r["runner"].startswith("stock") and r["revision"] == 1}
        if "stock-tlc-1" in stock and "stock-tlc-8" in stock:
            numbers.append(macro("LargeMongoVsTLCOne", f"{stock['stock-tlc-1']['wall_s'] / child_s:.1f}"))
            numbers.append(macro("LargeMongoVsTLCEight", f"{child_s / stock['stock-tlc-8']['wall_s']:.1f}"))
    if interned:
        numbers.append(macro("LargeMongoInternedValues", thousands(interned[-1]["values"])))
    # Warm revisions on which the graph-reuse mode reused the previous graph (repetition 0).
    graph_rows = [json.loads(line) for path in sorted((RESULTS / "mined").glob("timings-*.jsonl"))
                  for line in path.read_text().splitlines() if line.strip()]
    graph_rows = [r for r in graph_rows if r.get("mode") == "graph" and r.get("repeat") == 0]
    if graph_rows:
        numbers.append(macro("MinedGraphReused", sum(1 for r in graph_rows for v in r["revisions"][1:]
                                                     if v.get("reused_graph"))))
    # Per-revision view of the mined corpus: median over the first three repetitions of each
    # revision's time. "No graph" revisions are the warm revisions on which graph reuse did not
    # apply; "partial" revisions keep at least one action group and change, add, remove or
    # guard-edit at least one other (the case per-action tables target).
    timing_rows = [json.loads(line) for path in sorted((RESULTS / "mined").glob("timings-*.jsonl"))
                   for line in path.read_text().splitlines() if line.strip()]
    timing_rows = [r for r in timing_rows if r.get("repeat", 0) < 3]
    if timing_rows:
        import random
        import statistics
        times, evals, reused, edits = {}, {}, {}, {}
        for r in timing_rows:
            for i, v in enumerate(r["revisions"]):
                times.setdefault((r["workload"], r["mode"], i), []).append(v["total_ms"])
                evals[(r["workload"], r["mode"], i)] = v.get("evaluations")
                if r["mode"] == "graph":
                    reused[(r["workload"], i)] = v.get("reused_graph")
                if r["mode"] == "projected":
                    edits[(r["workload"], i)] = v.get("edit") or {}
        med = lambda w, m, i: statistics.median(times[(w, m, i)])
        geo = lambda xs: math.exp(sum(map(math.log, xs)) / len(xs))

        def ci(xs):
            rng = random.Random(480211)
            boots = sorted(geo([rng.choice(xs) for _ in xs]) for _ in range(10000))
            return f"{boots[249]:.2f}--{boots[9749]:.2f}"

        no_graph = [(w, i) for (w, i), flag in reused.items() if i > 0 and flag is False]
        touched = lambda e: sum(e.get(k, 0) for k in ("changed", "guard_only", "restriction", "added", "removed"))
        partial = [(w, i) for (w, i) in no_graph if edits[(w, i)].get("same", 0) > 0 and touched(edits[(w, i)]) > 0]
        numbers.append(macro("MinedGraphApplies", sum(1 for (w, i), f in reused.items() if i > 0 and f)))
        numbers.append(macro("MinedNoGraph", len(no_graph)))
        for tag, subset in (("NoGraph", no_graph), ("Partial", partial)):
            retention = [med(w, "fresh_projected", i) / med(w, "projected", i) for w, i in subset]
            vs_graph = [med(w, "graph", i) / med(w, "projected", i) for w, i in subset]
            numbers.append(macro(f"Mined{tag}RetentionGeo", f"{geo(retention):.2f}"))
            numbers.append(macro(f"Mined{tag}RetentionCi", ci(retention)))
            numbers.append(macro(f"Mined{tag}VsGraphGeo", f"{geo(vs_graph):.2f}"))
            numbers.append(macro(f"Mined{tag}VsGraphCi", ci(vs_graph)))
            numbers.append(macro(f"Mined{tag}RetentionMax", f"{max(retention):.2f}"))
            fresh_evals = sum(evals[(w, "fresh_projected", i)] for w, i in subset)
            kept_evals = sum(evals[(w, "projected", i)] for w, i in subset)
            numbers.append(macro(f"Mined{tag}FreshEvals", thousands(fresh_evals)))
            numbers.append(macro(f"Mined{tag}KeptEvals", thousands(kept_evals)))
        numbers.append(macro("MinedPartial", len(partial)))
        # Sequence-level bootstrap for the partial subset: resample sequences, keep their revisions.
        by_sequence = {}
        for w, i in partial:
            by_sequence.setdefault(w, []).append(med(w, "fresh_projected", i) / med(w, "projected", i))
        groups = list(by_sequence.values())
        rng = random.Random(480211)
        boots = sorted(geo([x for g in (rng.choice(groups) for _ in groups) for x in g]) for _ in range(10000))
        numbers.append(macro("MinedPartialRetentionSeqCi", f"{boots[249]:.2f}--{boots[9749]:.2f}"))
        saved = sorted(med(w, "fresh_projected", i) - med(w, "projected", i) for w, i in partial)
        numbers.append(macro("MinedPartialSavedMaxMs", f"{saved[-1]:,.0f}"))
        numbers.append(macro("MinedPartialSavedMedianMs", f"{statistics.median(saved):,.0f}"))
        # Why graph reuse does not apply on the other revisions, by certificate class.
        classes = {(e["sequence"], e["revision"]): e["class"]
                   for e in json.loads((RESULTS / "mined" / "edit-classes.json").read_text())}
        no_graph_classes = [classes.get((w, i), "") for w, i in no_graph]
        numbers.append(macro("MinedNoGraphOutside", no_graph_classes.count("outside certified fragment")))
        numbers.append(macro("MinedNoGraphRevert", no_graph_classes.count("revert to an earlier revision")))
        numbers.append(macro("MinedNoGraphNoSurvivor", sum(1 for w, i in no_graph
                       if edits[(w, i)].get("same", 0) == 0 and classes.get((w, i)) not in
                       ("outside certified fragment", "revert to an earlier revision"))))
        # The ten sequences with the most states: per-action tables against graph mode.
        largest = sorted(mined["sequences"].items(), key=lambda kv: -kv[1]["max_states"])[:10]
        numbers.append(macro("MinedLargestTablesVsGraph", f"{geo([v['warm_ms']['graph'] / v['warm_ms']['projected'] for _, v in largest]):.2f}"))
        numbers.append(macro("MinedLargestGraphVsFull", f"{geo([v['warm_ms']['full'] / v['warm_ms']['graph'] for _, v in largest]):.2f}"))
        numbers.append(macro("MinedPartialSequences", len({w for w, _ in partial})))
        for name, tag in (("examples/LoopInvariance/MCQuicksort", "Quicksort"),
                          ("examples/MisraReachability/MCParReach", "ParReach")):
            cases = [(w, i) for w, i in partial if w == name]
            if cases:
                w, i = max(cases, key=lambda k: med(k[0], "fresh_projected", k[1]) / med(k[0], "projected", k[1]))
                numbers.append(macro(f"Mined{tag}Retention", f"{med(w, 'fresh_projected', i) / med(w, 'projected', i):.2f}"))
                numbers.append(macro(f"Mined{tag}FreshEvals", thousands(evals[(w, 'fresh_projected', i)])))
                numbers.append(macro(f"Mined{tag}KeptEvals", thousands(evals[(w, 'projected', i)])))
    file_rule = load(RESULTS / "mined" / "file-rule.json")
    if file_rule:
        numbers.append(macro("MinedFileRuleApplies", file_rule["file_rule_applies"]))
    geo = lambda xs: math.exp(sum(map(math.log, xs)) / len(xs))
    # SERVER-47430 repetitions: retained (resident child) and fresh (cold child) re-check times.
    reps = large_all.get("mongo-server47430", [])
    retained = [r["revisions"][1]["total_ms"] / 1000 for r in reps
                if r.get("runner") == "resident" and r.get("tables") == "interned" and len(r.get("revisions", [])) == 2]
    fresh = [r["revisions"][0]["total_ms"] / 1000 for r in reps
             if r.get("runner") == "cold-child" and r.get("mode") == "fresh_projected" and r.get("revisions")]
    if len(retained) > 1 and len(fresh) > 1:
        import statistics as _st
        numbers.append(macro("LargeMongoRuns", min(len(retained), len(fresh))))
        numbers.append(macro("LargeMongoRetainedMedian", f"{_st.median(retained):.0f}"))
        numbers.append(macro("LargeMongoRetainedRange", f"{min(retained):.0f}--{max(retained):.0f}"))
        numbers.append(macro("LargeMongoFreshMedian", f"{_st.median(fresh):.0f}"))
        numbers.append(macro("LargeMongoFreshRange", f"{min(fresh):.0f}--{max(fresh):.0f}"))
        stock = {r["runner"]: r["wall_s"] for r in reps if r["runner"].startswith("stock") and r["revision"] == 1}
        if "stock-tlc-1" in stock and "stock-tlc-8" in stock:
            median = _st.median(retained)
            numbers.append(macro("LargeMongoMedianVsTLCOne", f"{stock['stock-tlc-1'] / median:.1f}"))
            numbers.append(macro("LargeMongoMedianVsTLCEight", f"{median / stock['stock-tlc-8']:.1f}"))
    # Extended study: larger real re-checks at published configurations.
    extended_dir = RESULTS / "extended"
    if (extended_dir / "selection.json").exists():
        import statistics as _st
        selection = json.loads((extended_dir / "selection.json").read_text())
        records = [json.loads(f.read_text()) for f in sorted(extended_dir.glob("*--*.json"))]
        numbers.append(macro("ExtSelected", len(selection["selected"])))
        numbers.append(macro("ExtRun", len(records)))
        numbers.append(macro("ExtRevert", sum(1 for r in records if r["class"] == "revert to an earlier revision")))
        first = [r["repetitions"][0]["full"] for r in records if r["repetitions"]]
        numbers.append(macro("ExtBudget", sum("state budget" in str(x.get("reason", "")) for x in first)))
        numbers.append(macro("ExtTimeout", sum(x["status"] == "timeout" for x in first)))
        numbers.append(macro("ExtDone", sum(1 for r in records if r["repetitions"] and all(v["status"] == "ok" for v in r["repetitions"][0].values()))))
        child = lambda run: run["revisions"][1]["total_ms"]
        for kind, tag in (("graph-eligible", "Graph"), ("partial", "Partial")):
            # A revert needs tables from earlier revisions, which a two-revision case never holds.
            chosen = [r for r in records if r["kind"] == kind and r["class"] != "revert to an earlier revision"]
            done = [r for r in chosen if r["repetitions"] and all(v["status"] == "ok" for v in r["repetitions"][0].values())]
            numbers.append(macro(f"Ext{tag}Selected", len(chosen)))
            numbers.append(macro(f"Ext{tag}Ewd", sum(1 for r in done if "ewd998" in r["sequence"].lower())))
            numbers.append(macro(f"Ext{tag}Done", len(done)))
            numbers.append(macro(f"Ext{tag}Failed", len(chosen) - len(done)))
            if not done:
                continue
            def median_child(record, label):
                return _st.median(child(rep[label]) for rep in record["repetitions"] if rep.get(label, {}).get("status") == "ok")
            states = [r["repetitions"][0]["full"]["revisions"][1]["states"] for r in done]
            numbers.append(macro(f"Ext{tag}MedianStates", thousands(round(_st.median(states)))))
            numbers.append(macro(f"Ext{tag}MaxStates", thousands(max(states))))
            numbers.append(macro(f"Ext{tag}MedianFullS", f"{_st.median(median_child(r, 'full') for r in done) / 1000:.1f}"))
            pairs = {"GraphVsFull": ("full", "graph"), "Retention": ("fresh_projected", "projected"),
                     "TablesVsGraph": ("graph", "projected")}
            for name, (base, cand) in pairs.items():
                ratios = [median_child(r, base) / median_child(r, cand) for r in done]
                numbers.append(macro(f"Ext{tag}{name}Geo", f"{geo(ratios):.2f}"))
                numbers.append(macro(f"Ext{tag}{name}Min", f"{min(ratios):.2f}"))
                numbers.append(macro(f"Ext{tag}{name}Max", f"{max(ratios):.2f}"))
                numbers.append(macro(f"Ext{tag}{name}Faster", sum(x > 1.05 for x in ratios)))
                numbers.append(macro(f"Ext{tag}{name}Slower", sum(x < 0.95 for x in ratios)))
            evals = lambda r, label: r["repetitions"][0][label]["revisions"][1]["evaluations"]
            numbers.append(macro(f"Ext{tag}FreshEvals", thousands(sum(evals(r, "fresh_projected") for r in done))))
            numbers.append(macro(f"Ext{tag}KeptEvals", thousands(sum(evals(r, "projected") for r in done))))
    # Huang: the largest ratio against stock TLC, and the commit-workflow ratio without it.
    mined_summary = load(RESULTS / "mined" / "summary.json")
    if mined_summary:
        sequences = mined_summary["sequences"]
        huang = sequences.get("examples/Huang/Huang", {}).get("warm_ms", {})
        if huang:
            numbers.append(macro("MinedHuangColdVsStock", f"{huang['stock_tlc'] / huang['full_commit']:.2f}"))
            numbers.append(macro("MinedHuangCommitVsStock", f"{huang['stock_tlc'] / huang['projected_commit']:.2f}"))
            ratios = [v["warm_ms"]["stock_tlc"] / v["warm_ms"]["projected_commit"]
                      for k, v in sequences.items() if "Huang" not in k]
            numbers.append(macro("MinedCommitWorkflowVsStockTlcNoHuang",
                                 f"{math.exp(sum(map(math.log, ratios)) / len(ratios)):.2f}"))
    moverange = load(RESULTS / "large" / "moverange-head.json")
    if moverange:
        numbers.append(macro("LargeMoveRangeStates", thousands(moverange["deltacheck_full"]["states"])))
        numbers.append(macro("LargeMoveRangeSeconds", f"{moverange['deltacheck_full']['wall_s']:.0f}"))
        numbers.append(macro("LargeMoveRangeRss", f"{moverange['deltacheck_full']['rss_bytes'] / 2**30:.1f}"))
        numbers.append(macro("LargeMoveRangeTLCOne", f"{moverange['stock_tlc_1']['tlc_reported_s']}"))
        numbers.append(macro("LargeMoveRangeTLCEight", f"{moverange['stock_tlc_8']['tlc_reported_s']}"))
    selection = load(RESULTS / "targeted" / "selection.json")
    if selection:
        runs = [json.loads(f.read_text()) for f in sorted((RESULTS / "targeted").glob("*.json")) if f.name != "selection.json"]
        statuses = [v["status"] for r in runs for v in r["runs"].values()]
        numbers.append(macro("TargetedSelected", len(selection["selected"])))
        numbers.append(macro("TargetedSpecs", len({s["sequence"] for s in selection["selected"]})))
        numbers.append(macro("TargetedTimeouts", statuses.count("timeout")))
        numbers.append(macro("TargetedFailed", statuses.count("failed")))
        numbers.append(macro("TargetedCompleted", statuses.count("ok")))
        reasons = [v.get("reason", "") for r in runs for v in r["runs"].values() if v["status"] == "failed"]
        numbers.append(macro("TargetedOom", sum("OutOfMemoryError" in x for x in reasons)))
        numbers.append(macro("TargetedBudget", sum("state budget" in x for x in reasons)))
    translation = load(RESULTS / "validation" / "translation.json")
    if translation:
        numbers.append(macro("TranslationInputs", translation["inputs"]))
        numbers.append(macro("TranslationChecked", translation["distinct_actions_checked"]))
        numbers.append(macro("TranslationPassed", translation["passed"]))
        numbers.append(macro("TranslationSkipped", sum(translation["skipped_outside_core"].values())))
        for kind, tag in (("whole", "Whole"), ("plan", "Plan"), ("filtered", "Filtered")):
            numbers.append(macro(f"Translation{tag}Checked", translation.get("by_kind", {}).get(kind, {}).get("checked", "??")))
        for mutant, tag in (("drop-read", "DropRead"), ("extra-copy", "ExtraCopy"),
                            ("primed-copy-not-read", "PrimedCopy"), ("ignore-overrides", "IgnoreOverrides"),
                            ("filtered-without-predicate-reads", "FilteredReads")):
            result = load(RESULTS / "validation" / f"translation-{mutant}.json")
            if result:
                numbers.append(macro(f"Translation{tag}Failed", result["failed"]))
                if result.get("keys_changed_by_mutant") is not None:
                    numbers.append(macro(f"Translation{tag}Changed", result["keys_changed_by_mutant"]))
    profile = load(RESULTS / "profile.json")
    if profile:
        (OUT / "profile-table.tex").write_text(profile_table(profile))
    # Keep the first definition of each macro.
    seen, unique = set(), []
    for line in numbers:
        name = re.search(r"newcommand\{\\(\w+)\}", line)[1]
        if name not in seen:
            seen.add(name)
            unique.append(line)
    numbers = unique
    # Any macro the manuscript uses without data yet renders as a visible placeholder.
    defined = {re.search(r"newcommand\{\\(\w+)\}", line)[1] for line in numbers}
    used = set()
    for tex in (ROOT / "paper").rglob("*.tex"):
        if "generated" not in tex.parts:
            used |= set(re.findall(r"\\((?:Mined|Mongo|Tidb|Flash|Mutants|Suite|Edits|Large|Translation|Targeted)\w*)", tex.read_text()))
    missing = sorted(used - defined)
    numbers += [macro(name, r"\textbf{??}") for name in missing]
    for table in ("mutants-table", "history-table", "mined-table", "edits-table", "large-table", "profile-table"):
        if not (OUT / f"{table}.tex").exists():
            (OUT / f"{table}.tex").write_text(r"\textbf{?? table pending data ??}" + "\n")
    # These macros come from inputs that are not archived in the repository (the SERVER-47430
    # profile logs and results/extended/). Without them, keep the archived values rather than
    # silently dropping macros, and say so.
    defined = {line.split("}", 1)[0] for line in numbers}
    previous = OUT / "numbers.tex"
    if previous.exists():
        kept = [line for line in previous.read_text().splitlines(keepends=True)
                if line.startswith(("\\newcommand{\\LargeMongo", "\\newcommand{\\Ext"))
                and line.split("}", 1)[0] not in defined]
        if kept:
            print(f"kept {len(kept)} archived macros whose inputs are absent:",
                  " ".join(line.split("}", 1)[0].removeprefix("\\newcommand{\\") for line in kept), file=sys.stderr)
            numbers += kept
    (OUT / "numbers.tex").write_text("".join(numbers))
    print(f"{len(numbers) - len(missing)} macros, {len(missing)} placeholders: {missing}")


if __name__ == "__main__":
    main()
