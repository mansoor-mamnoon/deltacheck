"""Validate every algorithm against full search, with a separate stock TLC graph oracle."""
import argparse
import json
import os
from pathlib import Path
import random
import re
import sys
import time

from oracle import CLASSPATH, ROOT, candidate_graph, compare, run

sys.path.insert(0, str(ROOT))
from benchmarks.corpus import prepare

MODES = ("full", "fresh_exact", "exact", "fresh_projected", "projected",
         "projected_coarse", "projected_bounded", "rows", "repair", "combined", "graph", "auto")
MAX_STATES = int(os.environ.get("DELTACHECK_MAX_STATES", "250000"))
# DELTACHECK_MODES restricts the modes, e.g. for the compact store, which has no rows/repair/combined.
if os.environ.get("DELTACHECK_MODES"):
    MODES = tuple(os.environ["DELTACHECK_MODES"].split(","))


def sequence(mode, revisions, work, export=True):
    work.mkdir(parents=True, exist_ok=True)
    if os.environ.get("DELTACHECK_PROCESS_PER_REVISION"):
        return separate_processes(mode, revisions, work, export)
    cmd = ["java", "-XX:+UseParallelGC", "-Xmx2g", *os.environ.get("DELTACHECK_JAVA_OPTS", "").split(),
           "-cp", CLASSPATH, "deltacheck.Sequence", mode, str(work / "graphs") if export else "-"]
    cmd.extend(str(path.resolve()) for pair in revisions for path in pair)
    code, log = run(cmd, work, work / "run.log")
    if code != 0:
        raise RuntimeError(f"{mode} failed in {work}: {log[-5000:]}")
    rows = [json.loads(row) for row in re.findall(r"^DC_SEQUENCE (.*)$", log, re.M)]
    assert len(rows) == len(revisions)
    assert all(row["states"] <= MAX_STATES for row in rows)
    return rows


def separate_processes(mode, revisions, work, export):
    """Check each revision in its own JVM, sharing an on-disk memo cache, as after each commit."""
    import shutil
    cache = work / "cache"
    rows, log_text = [], []
    for index, pair in enumerate(revisions):
        folder = work / f"process-{index}"
        cmd = ["java", "-XX:+UseParallelGC", "-Xmx2g", *os.environ.get("DELTACHECK_JAVA_OPTS", "").split(),
               f"-Ddeltacheck.cacheDir={cache}", "-cp", CLASSPATH, "deltacheck.Sequence", mode,
               str(folder / "graphs") if export else "-", *(str(p.resolve()) for p in pair)]
        folder.mkdir(parents=True, exist_ok=True)
        code, log = run(cmd, folder, folder / "run.log")
        if code != 0:
            raise RuntimeError(f"{mode} failed in {folder}: {log[-5000:]}")
        found = [json.loads(row) for row in re.findall(r"^DC_SEQUENCE (.*)$", log, re.M)]
        assert len(found) == 1
        found[0]["revision"] = index
        rows.append(found[0])
        log_text.append(log)
        if export:
            (work / "graphs").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / "graphs" / "0.tsv", work / "graphs" / f"{index}.tsv")
    (work / "run.log").write_text("\n".join(log_text))
    return rows


def identical_graph_files(candidate, reference):
    """Compare actual bytes without caching by size or modification time."""
    with candidate.open("rb") as left, reference.open("rb") as right:
        while chunk := left.read(256 * 1024):
            if chunk != right.read(len(chunk)):
                return False
        return not right.read(1)


def graph_diff(mode, rows, baseline, paths, work, stock_checked=False):
    for i, (row, expected) in enumerate(zip(rows, baseline, strict=True)):
        candidate = work / mode / "graphs" / f"{i}.tsv"
        reference = work / "full" / "graphs" / f"{i}.tsv"
        counts_match = (row["states"], row["violations"]) == (expected["states"], expected["violations"])
        # compare() already checked reference labels, uniqueness, edges and trace.
        # If order or representation differs, use the full semantic comparison.
        if stock_checked and counts_match and identical_graph_files(candidate, reference):
            continue
        graph = candidate_graph(candidate)
        full = candidate_graph(reference)
        if not counts_match or graph[:2] != full[:2]:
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

def validate(paths, work, stock=True, modes=None):
    modes = modes or MODES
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
            graph_diff(mode, rows, baseline, paths, work, stock_checked=stock)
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
    fixture = fixture.replace(r"Next == Step \/ Toggle", r"""Inside == x + y <= Limit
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
        (fixture.replace("x + y <= Limit", "x + y < Limit"), 2),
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
    assert [row["states"] for row in warm] == [3, 5, 3]
    assert all(row["projected_groups"] == row["kept_groups"] == 2 for row in warm)
    assert all(row["evaluations"] == 0 for row in warm)
    if not (work / "repair" / "run.log").exists():
        return  # repair is not among the modes being validated (e.g. the compact store)
    repair_log = (work / "repair" / "run.log").read_text()
    rows = [json.loads(row) for row in re.findall(r"^DC_SEQUENCE (.*)$", repair_log, re.M)]
    # Previously filtered adjacency is a different cache and must be dropped.
    assert all(row["reused_rows"] == 0 for row in rows)

WITNESS = r"""---- MODULE Witness ----
EXTENDS Naturals
CONSTANT N
VARIABLE x, y, z

Init == /\ x = [i \in 1..N |-> 0]
        /\ y = 0
        /\ z = 0

Ok(i, v) == GUARDHELPER
Bump(i, v) == /\ x' = [x EXCEPT ![i] = EFFECT]
              /\ y' \in {y, (y + 1) % 3}
              /\ UNCHANGED z
Step == \E i \in 1..N, v \in 0..2 : GUARD /\ Bump(i, v)
Tick == /\ z' = 1 - z
        /\ UNCHANGED <<x, y>>
\* Same keys, guard and operators; the inline effects differ only in a literal.
Shift == \E i \in 1..N : /\ x[i] > 0
                         /\ x' = [x EXCEPT ![i] = SHIFT]
                         /\ UNCHANGED <<y, z>>
Clear == \E i \in 1..N : /\ x[i] > 0
                         /\ x' = [x EXCEPT ![i] = 0]
                         /\ UNCHANGED <<y, z>>
Inside == y + z <= LIMIT
BoundStep == Step /\ Inside'
Next == STEP \/ Tick \/ Shift \/ Clear
Safe == SAFE
====
"""


def witness_revisions(output):
    """Guard-only, effect, helper, bound and fallback edits for split quantified actions."""
    base = {"GUARDHELPER": "x[i] < v", "EFFECT": "v", "GUARD": "Ok(i, v)",
            "STEP": "Step", "LIMIT": "3", "SAFE": "x[1] + x[2] < 5", "SHIFT": "1"}
    edits = [
        {},
        {"GUARDHELPER": "x[i] # v"},                              # helper-only guard edit
        {"GUARD": r"Ok(i, v) /\ z = 0"},                          # guard reads an effect-copied slot
        {"GUARD": "FALSE"},                                       # every witness disabled
        {"GUARD": "TRUE"},                                        # every witness enabled
        {"GUARD": "Ok(i, v)", "EFFECT": "(v + x[i]) % 3"},       # effect edit must invalidate
        {"GUARD": r"Ok(i, v) /\ y < 2"},                          # guard reads nondeterministic slot
        {"STEP": "BoundStep", "LIMIT": "2"},             # target predicate around witnesses
        {"STEP": "BoundStep", "LIMIT": "3"},             # bound relaxation
        {"GUARD": r"(\E w \in {v} : Ok(i, w))", "SAFE": "x[1] < 2"},  # nested guard quantifier, violation
        {"SHIFT": "2"},                                           # inline literal edit must invalidate
        {"GUARD": "Ok(i, v)", "EFFECT": "v", "SHIFT": "1"},  # restore the base revision
    ]
    revisions, current = [], dict(base)
    for index, edit in enumerate(edits):
        current.update(edit)
        source = WITNESS
        for key, value in current.items():
            source = source.replace(key, value)
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        module, cfg = folder / "Witness.tla", folder / "Witness.cfg"
        module.write_text(source)
        cfg.write_text("CONSTANT N = 2\nINIT Init\nNEXT Next\nINVARIANT Safe\nCHECK_DEADLOCK FALSE\n")
        revisions.append((module, cfg))
    return revisions


BASE = r"""---- MODULE Base ----
EXTENDS Naturals
CONSTANT N
VARIABLE x, y
Init == x = 0 /\ y = 0
Inc == \E i \in 1..N : x < BOUND /\ x' = x + i /\ UNCHANGED y
Flip == y' = FLIP /\ UNCHANGED x
Next == Inc \/ Flip
====
"""
WRAPPER = r"""---- MODULE MCBase ----
EXTENDS Base
LocalFlip == y' = FLIP /\ UNCHANGED x
LocalNext == Inc \/ LocalFlip
Safe == SAFE
====
"""


def module_revisions(output):
    """Edits in an extended module, in the wrapper, and definitions moving between them."""
    steps = [
        ({"BOUND": "3", "FLIP": "1 - y"}, {"FLIP": "1 - y", "SAFE": "x < 10"}, "Next"),
        ({"BOUND": "4", "FLIP": "1 - y"}, {"FLIP": "1 - y", "SAFE": "x < 10"}, "Next"),   # extended edit
        ({"BOUND": "4", "FLIP": "1 - y"}, {"FLIP": "1 - y", "SAFE": "x < 5"}, "Next"),    # wrapper edit
        ({"BOUND": "4", "FLIP": "1 - y"}, {"FLIP": "1 - y", "SAFE": "x < 5"}, "LocalNext"),  # same text, other module
        ({"BOUND": "4", "FLIP": "y"}, {"FLIP": "1 - y", "SAFE": "x < 5"}, "LocalNext"),   # unused extended edit
        ({"BOUND": "4", "FLIP": "y"}, {"FLIP": "y", "SAFE": "x < 5"}, "LocalNext"),       # wrapper effect edit
        ({"BOUND": "3", "FLIP": "1 - y"}, {"FLIP": "1 - y", "SAFE": "x < 10"}, "Next"),   # revert
    ]
    revisions = []
    for index, (base, wrapper, step) in enumerate(steps):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        texts = []
        for template, values in ((BASE, base), (WRAPPER, wrapper)):
            for key, value in values.items():
                template = template.replace(key, value)
            texts.append(template)
        (folder / "Base.tla").write_text(texts[0])
        module, cfg = folder / "MCBase.tla", folder / "MCBase.cfg"
        module.write_text(texts[1])
        cfg.write_text(f"CONSTANT N = 2\nINIT Init\nNEXT {step}\nINVARIANT Safe\nCHECK_DEADLOCK FALSE\n")
        revisions.append((module, cfg))
    return revisions


CONSTRAINED = r"""---- MODULE Bounded ----
EXTENDS Naturals
VARIABLE x, y
Init == x \in {0, 5} /\ y = 0
Up == x' = x + STEP /\ UNCHANGED y
Side == \E d \in {1, 2} : y < 3 /\ y' = y + d /\ UNCHANGED x
Next == Up \/ Side
Bound == x + y <= LIMIT
Safe == SAFE
====
"""


def constraint_revisions(output):
    """TLC CONSTRAINT edits: shrink, relax, initial states outside it, removal, violations."""
    steps = [
        ({"LIMIT": "4", "STEP": "1", "SAFE": "x < 9"}, True),
        ({"LIMIT": "3", "STEP": "1", "SAFE": "x < 9"}, True),    # shrink
        ({"LIMIT": "6", "STEP": "1", "SAFE": "x < 9"}, True),    # relax; admits the second root
        ({"LIMIT": "6", "STEP": "2", "SAFE": "x < 9"}, True),    # action edit under the constraint
        ({"LIMIT": "6", "STEP": "2", "SAFE": "x < 6"}, True),    # violation inside the constraint
        ({"LIMIT": "6", "STEP": "2", "SAFE": "x < 6"}, False),   # constraint removed would diverge
        ({"LIMIT": "4", "STEP": "1", "SAFE": "x < 9"}, True),    # revert
    ]
    revisions = []
    for index, (values, constrained) in enumerate(steps):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        source = CONSTRAINED
        for key, value in values.items():
            source = source.replace(key, value)
        if not constrained:
            # Without a constraint the model is infinite, so bound x in the action itself.
            source = source.replace("Up == x' = x", "Up == x < 8 /\\ x' = x")
        module, cfg = folder / "Bounded.tla", folder / "Bounded.cfg"
        module.write_text(source)
        cfg.write_text("INIT Init\nNEXT Next\nINVARIANT Safe\n"
                       + ("CONSTRAINT Bound\n" if constrained else "") + "CHECK_DEADLOCK FALSE\n")
        revisions.append((module, cfg))
    return revisions


KEYS = r"""---- MODULE Keys ----
EXTENDS Naturals
VARIABLE a
Init == a = 0
\* Identical effect text, witnesses bound in opposite orders: key positions differ.
First == \E i \in 1..2, v \in 0..2 : v = 2 /\ a' = v * 10 + i
Second == \E v \in 0..2, i \in 1..2 : GUARD /\ a' = v * 10 + i
Next == First \/ Second
Safe == a < 30
====
"""


def key_revisions(output):
    """Two plans whose effects are textually equal but bind key positions differently."""
    revisions = []
    for index, guard in enumerate(["v < 2", "v < 2", "v < 3", "v < 2"]):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        module, cfg = folder / "Keys.tla", folder / "Keys.cfg"
        module.write_text(KEYS.replace("GUARD", guard))
        cfg.write_text("INIT Init\nNEXT Next\nINVARIANT Safe\nCHECK_DEADLOCK FALSE\n")
        revisions.append((module, cfg))
    return revisions


# CigaretteSmokers from the pinned tlaplus/Examples history (MIT licence), comments removed.
# Upstream commit 92cf6dd1d1 only named the ASSUME, which shifts TLC's intern indices.
INTERNING = r"""---- MODULE CigaretteSmokers ----
EXTENDS Integers, FiniteSets
CONSTANT Ingredients, Offers
VARIABLE smokers, dealer
ASSUME PREFIX
       /\ Offers \subseteq (SUBSET Ingredients)
       /\ \A n \in Offers : Cardinality(n) = Cardinality(Ingredients) - 1
TypeOK == /\ smokers \in [Ingredients -> [smoking: BOOLEAN]]
          /\ dealer  \in Offers \/ dealer = {}
ChooseOne(S, P(_)) == CHOOSE x \in S : P(x) /\ \A y \in S : P(y) => y = x
Init == /\ smokers = [r \in Ingredients |-> [smoking |-> FALSE]]
        /\ dealer \in Offers
startSmoking == /\ dealer /= {}
                /\ smokers' = [r \in Ingredients |-> [smoking |-> {r} \cup dealer = Ingredients]]
                /\ dealer' = {}
stopSmoking == /\ dealer = {}
               /\ LET r == ChooseOne(Ingredients, LAMBDA x : smokers[x].smoking)
                  IN smokers' = [smokers EXCEPT ![r].smoking = FALSE]
               /\ dealer' \in Offers
Next == startSmoking \/ stopSmoking
AtMostOne == Cardinality({r \in Ingredients : smokers[r].smoking}) <= 1
====
"""


def interning_revisions(output):
    """Persisted tables across revisions that intern identifiers in a different order.

    Naming the ASSUME interns a new identifier before the record field, so TLC's intern
    indices differ between the JVMs that write and read a persisted table. stopSmoking is
    never certified (LAMBDA), so it is evaluated on states restored from startSmoking's
    persisted rows, as are both invariants (run with DELTACHECK_PROCESS_PER_REVISION=1)."""
    revisions = []
    for index, prefix in enumerate(["", "OffersAssumption ==", "", "OffersAssumption =="]):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        module, cfg = folder / "CigaretteSmokers.tla", folder / "CigaretteSmokers.cfg"
        module.write_text(INTERNING.replace("PREFIX", prefix))
        cfg.write_text("INIT Init\nNEXT Next\nCONSTANTS\n  Ingredients = {matches, paper, tobacco}\n"
                       "  Offers = {{matches, paper}, {matches, tobacco}, {paper, tobacco}}\n"
                       "INVARIANT TypeOK\nINVARIANT AtMostOne\nCHECK_DEADLOCK FALSE\n")
        revisions.append((module, cfg))
    return revisions


USES_TLC = r"""---- MODULE UsesTLC ----
EXTENDS Naturals, TLC
VARIABLE f, n
Init == f = (1 :> 0) @@ (2 :> 0) /\ n = 0
\* Pure TLC operators: certified.
Set == \E i \in 1..2 : f[i] < LIMIT /\ f' = (i :> f[i] + 1) @@ f /\ UNCHANGED n
\* Assert is not certified, so this group must fall back to native evaluation.
Count == n < 3 /\ Assert(n >= 0, "negative") /\ n' = n + STEP /\ UNCHANGED f
Next == Set \/ Count
Safe == f[1] + f[2] + n < 9
====
"""


def tlc_revisions(output):
    """Pure TLC operators are certified; Assert forces a per-group fallback."""
    revisions = []
    for index, (limit, step) in enumerate([("2", "1"), ("3", "1"), ("3", "2"), ("2", "1")]):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        module, cfg = folder / "UsesTLC.tla", folder / "UsesTLC.cfg"
        module.write_text(USES_TLC.replace("LIMIT", limit).replace("STEP", step))
        cfg.write_text("INIT Init\nNEXT Next\nINVARIANT Safe\nCHECK_DEADLOCK FALSE\n")
        revisions.append((module, cfg))
    return revisions


CONFIGURED = """---- MODULE Configured ----
EXTENDS Naturals, Bags
CONSTANT Procs, Limit
VARIABLE x, y
Inner == INSTANCE Helper WITH v <- y
Default == 7
Init == x = [p \\in Procs |-> 0] /\\ y = 0
\\* Quantified disjuncts of Next, a tab-indented action and a non-ASCII comment.
Step(p) == /\\ x[p] < Limit
\tSTEPBODY
Bump == /\\ y < Default \\* défaut
        /\\ y' = y + 1 /\\ UNCHANGED x
Via == Inner!Double < 4 /\\ y' = Inner!Double /\\ UNCHANGED x
Next == (\\E p \\in Procs : Step(p)) \\/ Bump \\/ Via
Safe == BagCardinality(SetToBag({y})) = 1
====
"""
HELPER = """---- MODULE Helper ----
EXTENDS Naturals
CONSTANT v
Double == v + HELPERADD
====
"""
MC_CONFIGURED = """---- MODULE MCConfigured ----
EXTENDS Configured
MCLimit == LIMITDEF
====
"""


def configuration_revisions(output):
    """Overrides by definition and by value, quantified disjuncts, an INSTANCE, tabs and Unicode."""
    steps = [
        ({}, "2", "2", "/\\ x' = [x EXCEPT ![p] = x[p] + 1] /\\ UNCHANGED y", "1"),
        ({}, "3", "2", "/\\ x' = [x EXCEPT ![p] = x[p] + 1] /\\ UNCHANGED y", "1"),  # override target edit
        ({"Default": "2"}, "3", "2", "/\\ x' = [x EXCEPT ![p] = x[p] + 1] /\\ UNCHANGED y", "1"),  # value override
        ({"Default": "3"}, "3", "2", "/\\ x' = [x EXCEPT ![p] = x[p] + 1] /\\ UNCHANGED y", "1"),  # changed value
        ({"Default": "3"}, "3", "2", "/\\ x' = [x EXCEPT ![p] = 2] /\\ UNCHANGED y", "1"),  # tab-line effect edit
        ({"Default": "3"}, "3", "2", "/\\ x' = [x EXCEPT ![p] = 2] /\\ UNCHANGED y", "0"),  # instance module edit
        ({}, "2", "2", "/\\ x' = [x EXCEPT ![p] = x[p] + 1] /\\ UNCHANGED y", "1"),  # revert
    ]
    revisions = []
    for index, (values, limit, procs, body, add) in enumerate(steps):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "Configured.tla").write_text(CONFIGURED.replace("STEPBODY", body), encoding="utf-8")
        (folder / "Helper.tla").write_text(HELPER.replace("HELPERADD", add))
        module, cfg = folder / "MCConfigured.tla", folder / "MCConfigured.cfg"
        module.write_text(MC_CONFIGURED.replace("LIMITDEF", limit))
        assigned = "".join(f"  {name} = {value}\n" for name, value in values.items())
        cfg.write_text("INIT Init\nNEXT Next\nCONSTANTS\n  Procs = {p1, p2}\n  Limit <- MCLimit\n" + assigned
                       + "INVARIANT Safe\nCHECK_DEADLOCK FALSE\n")
        revisions.append((module, cfg))
    return revisions


PRIMED = r"""---- MODULE Primed ----
EXTENDS Naturals
VARIABLE x, y, z, w
Init == x = 0 /\ y \in {0, 1, 2} /\ z = 0 /\ w \in {0, 1}
Frame == <<y, z>>
\* x' reads the source y only through the copy of y.
CopyVia == /\ UNCHANGED Frame
           /\ x' = y' + OFFSET
           /\ UNCHANGED w
\* A chain through an assigned variable: w' is computed from z, x' from w'.
Chain == /\ z' = (z + 1) % 2
         /\ w' = z'
         /\ UNCHANGED y
         /\ x' = w' + y'
\* A planned action whose effect reads a copied variable through its prime.
Planned == \E i \in {0, 1} : /\ i # w
                             /\ UNCHANGED <<y, z, w>>
                             /\ x' = (y' + i) % 4
Next == CopyVia \/ Chain \/ Planned
Safe == x < 9
====
"""


def primed_revisions(output):
    """Dependencies that reach the source state only through primed copied variables."""
    revisions = []
    for index, offset in enumerate(["0", "0", "1", "0"]):
        folder = output / str(index)
        folder.mkdir(parents=True, exist_ok=True)
        module, cfg = folder / "Primed.tla", folder / "Primed.cfg"
        module.write_text(PRIMED.replace("OFFSET", offset))
        cfg.write_text("INIT Init\nNEXT Next\nINVARIANT Safe\nCHECK_DEADLOCK FALSE\n")
        revisions.append((module, cfg))
    return revisions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--only", action="append")
    parser.add_argument("--work", type=Path, help="Directory for generated inputs and logs")
    args = parser.parse_args()
    root = (args.work or ROOT / ".work" / ("smoke" if args.smoke else "validation")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    batches = prepare(ROOT / ".work" / "corpus")
    batches["random"] = randomized(root / "random-input", trials=12 if args.smoke else 64)
    batches["targeted"] = targeted(root / "targeted-input")
    batches["bounds"] = bound_changes(root / "bounds-input")
    batches["witnesses"] = witness_revisions(root / "witnesses-input")
    batches["modules"] = module_revisions(root / "modules-input")
    batches["constraints"] = constraint_revisions(root / "constraints-input")
    batches["keys"] = key_revisions(root / "keys-input")
    batches["tlc"] = tlc_revisions(root / "tlc-input")
    batches["configuration"] = configuration_revisions(root / "configuration-input")
    batches["primed"] = primed_revisions(root / "primed-input")
    batches["interning"] = interning_revisions(root / "interning-input")
    selected = args.only or (["ring-history", "targeted", "random", "bounds", "witnesses", "modules", "constraints", "keys", "tlc", "configuration", "primed", "interning"] if args.smoke else list(batches))
    summary = {}
    for name in selected:
        summary[name] = validate(batches[name], root / name)
        if name == "bounds":
            check_bound_reuse(root / name)
        print(name, json.dumps({**summary[name], "stock": len(summary[name]["stock"])}), flush=True)
    (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
