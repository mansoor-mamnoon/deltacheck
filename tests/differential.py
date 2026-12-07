"""Validate every algorithm against full search, with a separate stock TLC graph oracle."""
import argparse
import json
from pathlib import Path
import random
import re
import sys
import time

from oracle import CLASSPATH, ROOT, candidate_graph, compare, run

sys.path.insert(0, str(ROOT))
from benchmarks.corpus import prepare

MODES = ("full", "fresh_exact", "exact", "fresh_projected", "projected",
         "projected_coarse", "projected_bounded", "rows", "repair", "combined")
MAX_STATES = 250_000


def sequence(mode, revisions, work, export=True):
    work.mkdir(parents=True, exist_ok=True)
    cmd = ["java", "-XX:+UseParallelGC", "-Xmx2g", "-cp", CLASSPATH,
           "deltacheck.Sequence", mode, str(work / "graphs") if export else "-"]
    cmd.extend(str(path.resolve()) for pair in revisions for path in pair)
    code, log = run(cmd, work, work / "run.log")
    if code != 0:
        raise RuntimeError(f"{mode} failed in {work}: {log[-5000:]}")
    rows = [json.loads(row) for row in re.findall(r"^DC_SEQUENCE (.*)$", log, re.M)]
    assert len(rows) == len(revisions)
    assert all(row["states"] <= MAX_STATES for row in rows)
    return rows


def graph_diff(mode, rows, baseline, paths, work):
    for i, (row, expected) in enumerate(zip(rows, baseline)):
        graph = candidate_graph(work / mode / "graphs" / f"{i}.tsv")
        full = candidate_graph(work / "full" / "graphs" / f"{i}.tsv")
        if (row["states"], row["violations"]) != (expected["states"], expected["violations"]) or graph[:2] != full[:2]:
            report = {"revision": i, "mode": mode, "candidate": row, "baseline": expected,
                      "extra_edges": sorted(graph[1] - full[1])[:3],
                      "missing_edges": sorted(full[1] - graph[1])[:3]}
            (work / "disagreement.json").write_text(json.dumps(report, indent=2))
            raise AssertionError(f"{mode} disagrees at {paths[i][0]}; see {work / 'disagreement.json'}")
        assert bool(graph[2]) == bool(full[2])
        assert len(graph[0]) == graph[3] == len(full[0]) == full[3]



def minimize_revision_failure(mode, paths, work, budget_seconds=60):
    """Remove prior revisions while retaining a graph/verdict mismatch on the final revision."""
    deadline = time.monotonic() + budget_seconds
    selected = list(range(len(paths)))
    granularity = 2
    attempt = 0

    def fails(indices):
        nonlocal attempt
        attempt += 1
        folder = work / str(attempt)
        revisions = [paths[i] for i in indices]
        try:
            baseline = sequence("full", revisions, folder / "full")
            candidate = sequence(mode, revisions, folder / mode)
            i = len(revisions) - 1
            for field in ("states", "violations"):
                if baseline[i][field] != candidate[i][field]:
                    return True
            first = candidate_graph(folder / "full" / "graphs" / f"{i}.tsv")
            second = candidate_graph(folder / mode / "graphs" / f"{i}.tsv")
            return first[:2] != second[:2]
        except (OSError, RuntimeError, AssertionError):
            return False

    while len(selected) > 1 and time.monotonic() < deadline:
        previous = len(selected) - 1
        chunk = max(1, (previous + granularity - 1) // granularity)
        for start in range(0, previous, chunk):
            if time.monotonic() >= deadline:
                break
            proposed = selected[:start] + selected[min(start + chunk, previous):]
            if fails(proposed):
                selected = proposed
                granularity = max(2, granularity - 1)
                break
        else:
            if chunk == 1:
                break
            granularity *= 2
    return [{"source": str(paths[i][0]), "config": str(paths[i][1])} for i in selected]

def validate(paths, work, stock=True, modes=MODES):
    work.mkdir(parents=True, exist_ok=True)
    baseline = sequence("full", paths, work / "full")
    checked = []
    for i, (source, config) in enumerate(paths):
        if stock:
            checked.append(compare(source, config, work / "oracle" / str(i),
                                   work / "full" / "graphs" / f"{i}.tsv"))
    for mode in modes[1:]:
        rows = sequence(mode, paths, work / mode)
        try:
            graph_diff(mode, rows, baseline, paths, work)
        except AssertionError:
            report = work / "disagreement.json"
            if report.exists():
                failure = json.loads(report.read_text())
                failure["minimized_inputs"] = minimize_revision_failure(
                    mode, paths[:failure["revision"] + 1], work / "minimized")
                report.write_text(json.dumps(failure, indent=2) + "\n")
            raise
    return {"revisions": len(paths), "methods": list(modes), "stock": checked,
            "max_states": max(row["states"] for row in baseline)}


def randomized(output, seed=101095, trials=64):
    generator = random.Random(seed)
    cfg = "CONSTANT K = 0\nINIT Init\nNEXT Next\nINVARIANT Safe\nCHECK_DEADLOCK FALSE\n"
    revisions = []
    n = 4
    for trial in range(trials):
        mask_a = generator.sample([(s, t) for s in range(n) for t in range(n)], generator.randrange(17))
        mask_b = generator.sample([(s, t) for s in range(n) for t in range(n)], generator.randrange(17))
        if trial % 4 == 0:
            mask_a, mask_b = [(0, 1), (1, 2), (2, 1), (3, 3)], [(3, 1)]
        if trial % 4 == 1:
            mask_a = [(1, 2), (2, 1), (3, 3)]
        if trial % 4 > 0:
            mask_b = previous_b
        previous_b = mask_b
        a, b = (("{" + ", ".join(f"<<{s}, {t}>>" for s, t in relation) + "}")
                for relation in (mask_a, mask_b))
        init = {0, 3} if trial % 11 == 0 else {0}
        bad = generator.randrange(n)
        initial = "{" + ", ".join(map(str, sorted(init))) + "}"
        # Every eighth edit changes a constant value. Some revisions deliberately contain an
        # unsupported operator argument so the certificate has to turn reuse off.
        k = trial // 8 % 2
        fallback = trial % 13 == 7
        helper = "Ident(P(_), t) == P(t)\nKeep(t) == t" if fallback else "Ident(t) == t"
        apply = "Ident(Keep, t)" if fallback else "Ident(t)"
        source = f"""---- MODULE Random ----
EXTENDS Naturals
CONSTANT K
VARIABLE x, noise
Init == /\\ x \\in {initial}
        /\\ noise \\in {{0,1}}
{helper}
Pairs == {a}
A == /\\ \\E t \\in 0..3 : <<x, {apply}>> \\in Pairs /\\ x' = (t + K) % 4
     /\\ UNCHANGED noise
B == /\\ \\E t \\in 0..3 : <<x, t>> \\in {b} /\\ x' = t
     /\\ noise' \\in {{0,1}}
C == /\\ noise' = 1 - noise
     /\\ UNCHANGED x
Next == A \\/ B \\/ C
Safe == x # {bad}
====
"""
        folder = output / str(trial)
        folder.mkdir(parents=True, exist_ok=True)
        tla, config = folder / "Random.tla", folder / "Random.cfg"
        tla.write_text(source)
        config.write_text(cfg.replace("K = 0", f"K = {k}"))
        revisions.append((tla, config))
    return revisions



def targeted(output):
    fixture = (ROOT / "specs" / "generated" / "fixture" / "Fixture.tla").read_text()
    fixture = fixture.replace("VARIABLE x, y", "CONSTANT Limit\nVARIABLE x, y")
    fixture = fixture.replace("x < 2", "x < Limit")
    config = "CONSTANT Limit = 2\nINIT Init\nNEXT Next\nINVARIANT Safe\nCHECK_DEADLOCK FALSE\n"
    added_variable = fixture.replace("VARIABLE x, y", "VARIABLE x, y, z")
    added_variable = added_variable.replace("y \\in {0, 1}", "y \\in {0, 1}\n        /\\ z = 0")
    added_variable = added_variable.replace("UNCHANGED y", "UNCHANGED <<y,z>>")
    added_variable = added_variable.replace("UNCHANGED x", "UNCHANGED <<x,z>>")
    variants = [
        (fixture, config),
        (fixture, config.replace("= 2", "= 1")),
        (fixture, config.replace("= 2", "= 3")),
        (fixture.replace("Safe == x < 3", "Safe == x < 4"), config.replace("= 2", "= 3")),
        (added_variable, config),
        (fixture.replace(r"Next == Step \/ Toggle", r"Next == Step \/ (Toggle /\ TRUE)"), config),
        (fixture, config),
    ]
    revisions = []
    for index, (source, cfg) in enumerate(variants):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        module, path = folder / "Fixture.tla", folder / "Fixture.cfg"
        module.write_text(source)
        path.write_text(cfg)
        revisions.append((module, path))
    return revisions


def bound_changes(output):
    fixture = (ROOT / "specs" / "generated" / "fixture" / "Fixture.tla").read_text()
    fixture = fixture.replace("VARIABLE x, y", "CONSTANT Limit\nVARIABLE x, y")
    fixture = fixture.replace(r"Next == Step \/ Toggle", r"""Inside == x <= Limit /\ y \in {0,1}
BoundStep == Step /\ Inside'
BoundToggle == Toggle /\ Inside'
Next == BoundStep \/ BoundToggle""")
    fixture = fixture.replace("y' = 1-y", r"y' \in {0, 1}")
    fixture = fixture.replace(r"UNCHANGED y", "UNCHANGED FrameY")
    fixture = fixture.replace(r"UNCHANGED x", "UNCHANGED FrameX")
    fixture = fixture.replace("\nStep ==", "\nFrameY == <<y>>\nFrameX == x\n\nStep ==")
    config = "CONSTANT Limit = {limit}\nINIT Init\nNEXT Next\nINVARIANT Safe\nCHECK_DEADLOCK FALSE\n"
    revisions = []
    for index, (source, limit) in enumerate([
        (fixture, 2),
        (fixture, 1),
        (fixture, 2),
        (fixture.replace("x <= Limit", "x < Limit"), 2),
    ]):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        module, cfg = folder / "Fixture.tla", folder / "Fixture.cfg"
        module.write_text(source)
        cfg.write_text(config.format(limit=limit))
        revisions.append((module, cfg))
    return revisions


def check_bound_reuse(work):
    projected_log = (work / "projected" / "run.log").read_text()
    warm = [json.loads(row) for row in re.findall(r"^DC_SEQUENCE (.*)$", projected_log, re.M)][1:]
    # Both raw actions survive every bound edit, with separate keys for x and y.
    assert [row["states"] for row in warm] == [4, 6, 4]
    assert all(row["projected_groups"] == row["kept_groups"] == 2 for row in warm)
    assert all(row["evaluations"] == 0 for row in warm)
    repair_log = (work / "repair" / "run.log").read_text()
    rows = [json.loads(row) for row in re.findall(r"^DC_SEQUENCE (.*)$", repair_log, re.M)]
    # Previously filtered adjacency is a different cache and must be dropped.
    assert all(row["reused_rows"] == 0 for row in rows)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--only", action="append")
    args = parser.parse_args()
    root = ROOT / ".work" / ("smoke" if args.smoke else "validation")
    root.mkdir(parents=True, exist_ok=True)
    batches = prepare(ROOT / ".work" / "corpus")
    batches["random"] = randomized(root / "random-input", trials=12 if args.smoke else 64)
    batches["targeted"] = targeted(root / "targeted-input")
    batches["bounds"] = bound_changes(root / "bounds-input")
    selected = args.only or (["ring-history", "targeted", "random", "bounds"] if args.smoke else list(batches))
    summary = {}
    for name in selected:
        summary[name] = validate(batches[name], root / name)
        if name == "bounds":
            check_bound_reuse(root / name)
        print(name, json.dumps({**summary[name], "stock": len(summary[name]["stock"])}), flush=True)
    (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
