"""Mine real revision sequences of finite TLA+ safety models from a pinned git history.

For every TLC configuration at the pinned commit, this walks every commit that touched the
spec's directory (following renames), materializes the module and its same-directory
dependencies at that commit, normalizes the configuration to the supported fragment
(INIT/NEXT, invariants, state constraints, no deadlock check), skips byte-identical
inputs, and keeps each revision that the reference traversal finishes within the state
and time budgets. Module bodies are never edited. A configuration is rewritten only to select INIT/NEXT from SPECIFICATION and to
drop temporal properties and symmetry, neither of which changes the configured graph of
a safety check (symmetry only shrinks TLC's search, which DeltaCheck does not use).
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Each source: repository, pinned commit and the subtree whose configurations are mined.
SOURCES = {
    "examples": ("https://github.com/tlaplus/Examples.git",
                 "efba04f0a2b0bafea3959d7564c0a3d4019b1cea", "specifications"),
    "mongo": ("https://github.com/mongodb/mongo.git",
              "4470277840d5a1336b8021b3e485f61f83e844a7", "src/mongo/tla_plus"),
    "ccf": ("https://github.com/microsoft/CCF.git",
            "89bee3fdc520960e6cdb86da9bba839751afceb5", "tla"),
    "tidb": ("https://github.com/pingcap/tla-plus.git",
             "5649f86df14c73b0ab8773dda3802bc1937ace8d", "."),
    "cosmos": ("https://github.com/Azure/azure-cosmos-tla.git",
               "a8357c9c0a8d0ed710c68a64bc3a9ed0dc860a8a", "."),
    "etcd": ("https://github.com/etcd-io/raft.git",
             "ae830f4a15a0bdb5f59bb7988e50663e92cc028f", "tla"),
    "vanlightly-kafka": ("https://github.com/Vanlightly/kafka-tlaplus.git",
                         "823615e8a0962d0160c11d9affb2576c56b7c054", "."),
    "vanlightly-raft": ("https://github.com/Vanlightly/raft-tlaplus.git",
                        "69ad9d6092f1ff32536726e4dd945e306bc1b73d", "."),
    "vanlightly-bookkeeper": ("https://github.com/Vanlightly/bookkeeper-tlaplus.git",
                              "fe199dc717b5723f5308aca74eda6ab3b03917e5", "."),
    "vanlightly-vsr": ("https://github.com/Vanlightly/vsr-tlaplus.git",
                       "7566e8af7bb4f5e323bb5601340c7d8192a1fab8", "."),
    "ceph": ("https://github.com/afonsonf/ceph-consensus-spec.git",
             "9000a6dea1e14b6ef48550e97bdfa0beb6ec2741", "."),
    "fpaxos": ("https://github.com/fpaxos/fpaxos-tlaplus.git",
               "ca5e524b7942c8d5db2cb713e8c9b68ddd049e47", "."),
    "mryndzionek": ("https://github.com/mryndzionek/tlaplus_specs.git",
                    "4984ba698693b169a9ecf797f28ef4c8c3e628ab", "."),
}
STANDARD = {"Naturals", "Integers", "Sequences", "FiniteSets", "TLC", "Bags", "Reals",
            "RealTime", "TLCExt", "Randomization", "Json", "Toolbox", "Apalache"}
TLC_OPERATORS = re.compile(r"\b(Print|PrintT|Assert|JavaTime|TLCGet|TLCSet|Permutations|SortSeq|"
                           r"RandomElement|Any|ToString|TLCEval)\b|:>|@@")
# ACTION_CONSTRAINT changes the explored relation and is rejected. VIEW, like SYMMETRY, makes TLC
# explore a quotient; both are dropped, so DeltaCheck and the stock TLC baseline check the same,
# unreduced graph (a graph that becomes too large is then excluded by the state budget).
# ALIAS (trace rendering) and POSTCONDITION (a check after the run) are dropped.
REJECTED_CFG = re.compile(r"^\s*(ACTION_CONSTRAINTS?)\b", re.M)
SECTION = re.compile(r"^\s*(CONSTANTS?|INIT|NEXT|SPECIFICATION|INVARIANTS?|PROPERTY|PROPERTIES|"
                     r"SYMMETRY|CONSTRAINTS?|ACTION_CONSTRAINTS?|VIEW|ALIAS|POSTCONDITION|"
                     r"CHECK_DEADLOCK)\b(.*)$")


# Modules TLA+ specs commonly import from outside their directory. Their pure TLA+
# definitions are copied into each revision folder, so DeltaCheck and stock TLC both
# evaluate the same source (no Java overrides are loaded on either side).
LIBRARIES = (
    ("community", "https://github.com/tlaplus/CommunityModules.git",
     "debd73dfc00836b85ce6691ca6a1273c4308f68c", "modules"),
    ("tlapm", "https://github.com/tlaplus/tlapm.git",
     "290e5f01c849f285b2ef9d6e119545dec750b76f", "library"),
)
_library_cache = {}
# Large workloads: the compact store and a bigger heap (set from the command line).
COMPACT = False
HEAP = "2g"
NO_RUN = False
_library_lock = __import__("threading").Lock()


def library_module(name):
    """Return a pinned library module's text, or None."""
    with _library_lock:
        return _library_module(name)


def _library_module(name):
    if name in _library_cache:
        return _library_cache[name]
    text = None
    for folder, repository, pinned, subtree in LIBRARIES:
        clone = checkout(ROOT / ".deps" / "history" / folder, repository, pinned)
        try:
            text = git(clone, "show", f"{pinned}:{subtree}/{name}.tla").decode()
            break
        except subprocess.CalledProcessError:
            continue
    _library_cache[name] = text
    return text


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def checkout(path, repository, pinned):
    """A blobless, checkout-free clone: history is complete, file bytes are fetched on demand."""
    if not (path / ".git").exists() and not (path / "HEAD").exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", "--filter=blob:none", "--no-checkout",
                        repository, str(path)], check=True)
    git(path, "cat-file", "-e", f"{pinned}^{{commit}}")
    return path


def sections(cfg):
    """Split a configuration into (keyword, tokens) sections, dropping comments."""
    result, current = [], None
    for line in cfg.splitlines():
        line = re.sub(r"\\\*.*$", "", line)
        if not line.strip():
            continue
        match = SECTION.match(line)
        if match:
            current = [match[1], []]
            result.append(current)
            rest = match[2]
        elif current is None:
            raise ValueError("Configuration text before the first section")
        else:
            rest = line
        current[1].append(rest)
    return [(keyword, "\n".join(lines)) for keyword, lines in result]


def specification(texts, name, depth=0):
    """Return Init and Next names for `name == Init /\\ [][Next]_vars [/\\ fairness]`, searching
    every module text and following an indirection such as `Spec == SafeSpec /\\ Liveness`."""
    for module in texts:
        match = re.search(rf"(?ms)^{re.escape(name)}\s*==\s*(.*?)(?=^\S|\Z)", uncommented(module))
        if not match:
            continue
        body = match[1]
        init = re.match(r"\s*(?:/\\\s*)?(\w+)\s*/\\", body)
        step = re.search(r"\[\]\s*\[\s*(\w+)\s*\]_", body)
        if init and step:
            return init[1], step[1]
        if init and depth < 3:
            return specification(texts, init[1], depth + 1)
    return None


def uncommented(module):
    """Module text with comments replaced by spaces, preserving every offset and newline.
    Block comments nest in TLA+."""
    out, depth, i = list(module), 0, 0
    while i < len(module):
        if module.startswith("(*", i):
            out[i] = out[i + 1] = " "
            depth, i = depth + 1, i + 2
        elif depth and module.startswith("*)", i):
            out[i] = out[i + 1] = " "
            depth, i = depth - 1, i + 2
        elif depth:
            if module[i] != "\n":
                out[i] = " "
            i += 1
        elif module.startswith("\\*", i):
            while i < len(module) and module[i] != "\n":
                out[i] = " "
                i += 1
        else:
            i += 1
    return "".join(out)


def imports(module):
    extends = re.search(r"(?m)^\s*EXTENDS\s+([\w\s,]+?)\s*$", uncommented(module))
    names = [name.strip() for name in extends[1].split(",")] if extends else []
    return extends, [name for name in names if name]


def strip_unused_tlc(module):
    """Drop a TLC import whose operators the module never uses; TLC is otherwise kept."""
    extends, imported = imports(module)
    if "TLC" in imported and not TLC_OPERATORS.search(uncommented(module)):
        kept = [name for name in imported if name != "TLC"]
        start, end = extends.span(1)
        replacement = ", ".join(kept)
        module = (module[:start] + replacement + module[end:]) if kept else (
            module[:extends.start()] + module[extends.end():])
    return module


def dependencies(repo, commit, directory, module):
    """Same-directory modules reachable through EXTENDS or INSTANCE at one commit."""
    found, pending = {}, [module]
    while pending:
        text = pending.pop()
        names = set(imports(text)[1]) | set(re.findall(r"\bINSTANCE\s+(\w+)", uncommented(text)))
        for name in sorted(names - STANDARD - set(found)):
            try:
                found[name] = git(repo, "show", f"{commit}:{directory}/{name}.tla").decode()
            except (subprocess.CalledProcessError, UnicodeDecodeError):
                text = library_module(name)
                if text is None:
                    return None
                found[name] = text
            pending.append(found[name])
    return found


def normalize(module, cfg, dependencies=()):
    """Return a supported (module, cfg) pair or a reason for rejection.

    SPECIFICATION may name a definition in the root or in any imported module. Module text
    is kept byte-for-byte; the checker certifies only TLC's pure operators."""
    if REJECTED_CFG.search(cfg):
        return None, "uses a state constraint, view, alias or postcondition"
    try:
        parts = sections(cfg)
    except ValueError as error:
        return None, str(error)
    out, init, step, invariants, constraints = [], None, None, [], []
    for keyword, text in parts:
        if keyword in ("CONSTANT", "CONSTANTS"):
            out.append("CONSTANTS\n" + text)
        elif keyword in ("CONSTRAINT", "CONSTRAINTS"):
            constraints.extend(text.split())
        elif keyword == "INIT":
            init = text.split()[0] if text.split() else None
        elif keyword == "NEXT":
            step = text.split()[0] if text.split() else None
        elif keyword == "SPECIFICATION":
            selected = specification([module, *dependencies], text.split()[0]) if text.split() else None
            if not selected:
                return None, "specification is not Init /\\ [][Next]_vars"
            init, step = selected
        elif keyword in ("INVARIANT", "INVARIANTS"):
            invariants.extend(text.split())
    if not init or not step:
        return None, "no INIT/NEXT"
    lines = [f"INIT {init}", f"NEXT {step}", *out,
             *(f"INVARIANT {name}" for name in invariants),
             *(f"CONSTRAINT {name}" for name in constraints), "CHECK_DEADLOCK FALSE", ""]
    return (module, "\n".join(lines)), None


def reference_run(module_path, cfg_path, budget, timeout):
    """Check one revision with the full-traversal mode; return its state count or None."""
    classpath = f"{ROOT / '.build'}:{ROOT / '.deps' / 'tla2tools.jar'}"
    extra = ["-Ddeltacheck.compact=true"] if COMPACT else []
    command = ["java", f"-Xmx{HEAP}", *extra, f"-Ddeltacheck.stateLimit={budget}", "-cp", classpath,
               "deltacheck.Sequence", "full", "-", str(module_path), str(cfg_path)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                cwd=module_path.parent)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    row = re.search(r"^DC_SEQUENCE (.*)$", result.stdout, re.M)
    if result.returncode != 0 or not row:
        lines = (result.stdout + result.stderr).strip().splitlines()
        informative = [line for line in lines if re.search(r"Exception|Error|error", line)]
        return None, ((informative or lines or [f"exit {result.returncode}"])[0]).strip()[:200]
    return json.loads(row[1]), None


def mine_config(repo, pinned, cfg, output, budget, timeout, min_states, replay=None):
    """Mine one configuration. With replay (commit -> archived revision row), accept exactly
    the archived revisions without a reference run, and require byte-identical inputs."""
    module = cfg.with_suffix(".tla")
    # A spec evolves in every module of its directory, not only in the module named
    # after the configuration. Follow the configuration across renames to learn the
    # directory's historical locations, then take every commit touching any of them.
    log = git(repo, "log", "--follow", "--name-only", "--format=@%H", pinned, "--", str(cfg)).decode()
    directories = []
    for block in log.split("@")[1:]:
        _, *names = block.split()
        if names and Path(names[-1]).parent not in directories:
            directories.append(Path(names[-1]).parent)
    commits = git(repo, "rev-list", "--reverse", "--topo-order", pinned, "--",
                  *map(str, directories)).decode().split()
    history = []
    for commit in commits:
        for directory in directories:
            present = subprocess.run(["git", "-C", str(repo), "cat-file", "-e",
                                      f"{commit}:{directory / module.name}"], capture_output=True)
            if present.returncode == 0:
                history.append((commit, directory / module.name))
                break
    revisions, reasons = [], {}
    for commit, path in history:
        try:
            source = git(repo, "show", f"{commit}:{path}").decode()
            config = git(repo, "show", f"{commit}:{path.parent / cfg.name}").decode()
        except (subprocess.CalledProcessError, UnicodeDecodeError):
            reasons[commit] = "configuration absent at this commit"
            continue
        extra = dependencies(repo, commit, path.parent, source)
        if extra is None:
            reasons[commit] = "imports a module found neither in the spec directory nor in the pinned libraries"
            continue
        normalized, reason = normalize(source, config, extra.values())
        if not normalized:
            reasons[commit] = reason
            continue
        fingerprint = sha256(json.dumps([normalized, sorted(extra.items())]).encode()).hexdigest()
        if revisions and revisions[-1]["fingerprint"] == fingerprint:
            reasons[commit] = "unchanged inputs"
            continue
        if replay is not None and commit not in replay:
            reasons[commit] = "not in the replayed manifest"
            continue
        folder = output / str(cfg.with_suffix("")).replace("/", "__").lstrip("._") / f"{len(revisions):03d}-{commit[:10]}"
        folder.mkdir(parents=True, exist_ok=True)
        module_path, cfg_path = folder / module.name, folder / cfg.name
        module_path.write_text(normalized[0])
        cfg_path.write_text(normalized[1])
        for name, text in extra.items():
            (folder / f"{name}.tla").write_text(text)
        if replay is not None:
            archived = replay[commit]
            if (archived["fingerprint"], archived["module_sha256"], archived["config_sha256"]) != (
                    fingerprint, sha256(normalized[0].encode()).hexdigest(),
                    sha256(normalized[1].encode()).hexdigest()):
                raise RuntimeError(f"{cfg} at {commit}: inputs differ from the replayed manifest")
            row, reason = {"states": archived["states"], "violations": archived["violations"]}, None
        else:
            row, reason = ({"states": -1, "violations": -1}, None) if NO_RUN else reference_run(
            module_path, cfg_path, budget, timeout)
        if not row or (row["states"] < min_states and not NO_RUN):
            reasons[commit] = reason or f"fewer than {min_states} states"
            for path in folder.iterdir():
                path.unlink()
            folder.rmdir()
            continue
        revisions.append({"commit": commit, "module": str(module_path.relative_to(output)),
                          "config": str(cfg_path.relative_to(output)),
                          "states": row["states"], "violations": row["violations"],
                          "dependencies": sorted(extra), "fingerprint": fingerprint,
                          "module_sha256": sha256(normalized[0].encode()).hexdigest(),
                          "config_sha256": sha256(normalized[1].encode()).hexdigest()})
    print(f"{cfg}: {len(revisions)}/{len(commits)} revisions", flush=True)
    return {"config": str(cfg), "module": str(module), "commits": len(commits),
            "revisions": revisions, "skipped": reasons}


def mine(repo, pinned, subtree, output, budget, timeout, min_states, workers, replay=None):
    listed = git(repo, "ls-tree", "-r", "--name-only", pinned, "--", subtree).decode().split("\n")
    configs = sorted(Path(name) for name in listed if name.endswith(".cfg"))
    rejected = {str(cfg): "no module with the configuration's name"
                for cfg in configs if str(cfg.with_suffix(".tla")) not in listed}
    accepted = [cfg for cfg in configs if str(cfg) not in rejected]
    rows = None
    if replay is not None:
        rows = {entry["config"]: {r["commit"]: r for r in entry["revisions"]} for entry in replay["sequences"]}
        accepted = [cfg for cfg in accepted if str(cfg) in rows]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        manifest = list(pool.map(lambda cfg: mine_config(repo, pinned, cfg, output, budget, timeout,
                                                         min_states, rows and rows[str(cfg)]), accepted))
    return manifest, rejected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=sorted(SOURCES), default="examples")
    parser.add_argument("--repo", type=Path, help="Existing clone (default: .deps/history/<source>)")
    parser.add_argument("--output", type=Path, help="Default: .work/mined/<source>")
    parser.add_argument("--budget", type=int, default=250_000)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--min-states", type=int, default=2)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--compact", action="store_true", help="Use the compact exact state store")
    parser.add_argument("--heap", default="2g", help="JVM heap for each reference run")
    parser.add_argument("--no-run", action="store_true",
                        help="Materialize every normalized revision without checking it (for edit classification)")
    parser.add_argument("--replay", type=Path,
                        help="Archived manifest: materialize exactly its revisions, skipping reference "
                             "runs (whose time limit makes acceptance machine-dependent)")
    args = parser.parse_args()
    if not (ROOT / ".build" / "deltacheck" / "Sequence.class").exists():
        sys.exit("Run scripts/build.sh first")
    global COMPACT, HEAP, NO_RUN
    COMPACT, HEAP, NO_RUN = args.compact, args.heap, args.no_run
    repository, pinned, subtree = SOURCES[args.source]
    repo = checkout((args.repo or ROOT / ".deps" / "history" / args.source).resolve(), repository, pinned)
    output = (args.output or ROOT / ".work" / "mined" / args.source).resolve()
    replay = json.loads(args.replay.read_text()) if args.replay else None
    manifest, rejected = mine(repo, pinned, subtree, output, args.budget, args.timeout, args.min_states,
                              args.workers, replay)
    if replay is not None:
        rejected = replay["rejected"]
        args.budget, args.timeout = replay["summary"]["budget"], replay["summary"]["timeout_seconds"]
    sequences = [entry for entry in manifest if len(entry["revisions"]) >= 2]
    summary = {"source": args.source, "repository": repository, "commit": pinned, "subtree": subtree,
               "budget": args.budget,
               "timeout_seconds": args.timeout, "configurations": len(manifest) + len(rejected),
               "sequences": len(sequences),
               "revisions": sum(len(entry["revisions"]) for entry in sequences)}
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(
        {"summary": summary, "sequences": manifest, "rejected": rejected}, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
