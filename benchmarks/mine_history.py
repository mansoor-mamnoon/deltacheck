"""Mine real revision sequences of finite TLA+ safety models from a pinned git history.

For every TLC configuration at the pinned commit whose module is a single-file spec, this
walks the commits that changed the module, normalizes each historical module/configuration
pair to the supported fragment (INIT/NEXT, invariants, no deadlock check), and keeps each
revision that the reference traversal finishes within the state and time budgets. The
module bodies are never edited except for dropping an unused TLC import. A configuration
is rewritten only to select INIT/NEXT from SPECIFICATION and to drop temporal properties
and symmetry, which do not change the configured reachable graph of a safety check.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "https://github.com/tlaplus/Examples.git"
PINNED = "efba04f0a2b0bafea3959d7564c0a3d4019b1cea"
STANDARD = {"Naturals", "Integers", "Sequences", "FiniteSets", "TLC", "Bags", "Reals",
            "RealTime", "TLCExt", "Randomization", "Json", "Toolbox", "Apalache"}
TLC_OPERATORS = re.compile(r"\b(Print|PrintT|Assert|JavaTime|TLCGet|TLCSet|Permutations|SortSeq|"
                           r"RandomElement|Any|ToString|TLCEval)\b|:>|@@")
REJECTED_CFG = re.compile(r"^\s*(CONSTRAINTS?|ACTION_CONSTRAINTS?|VIEW|ALIAS|POSTCONDITION)\b", re.M)
SECTION = re.compile(r"^\s*(CONSTANTS?|INIT|NEXT|SPECIFICATION|INVARIANTS?|PROPERTY|PROPERTIES|"
                     r"SYMMETRY|CONSTRAINTS?|ACTION_CONSTRAINTS?|VIEW|ALIAS|POSTCONDITION|"
                     r"CHECK_DEADLOCK)\b(.*)$")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def checkout(path):
    if not (path / ".git").exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", REPOSITORY, str(path)], check=True)
    if git(path, "rev-parse", "HEAD").decode().strip() != PINNED:
        git(path, "checkout", "--quiet", PINNED)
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


def specification(module, name):
    """Return Init and Next names for `name == Init /\\ [][Next]_vars [/\\ fairness]`."""
    match = re.search(rf"(?ms)^{re.escape(name)}\s*==\s*(.*?)(?=^\S|\Z)", module)
    if not match:
        return None
    body = re.sub(r"\(\*.*?\*\)|\\\*[^\n]*", "", match[1], flags=re.S)
    init = re.match(r"\s*(?:/\\\s*)?(\w+)\s*/\\", body)
    step = re.search(r"\[\]\s*\[\s*(\w+)\s*\]_", body)
    return (init[1], step[1]) if init and step else None


def imports(module):
    extends = re.search(r"(?m)^\s*EXTENDS\s+([\w\s,]+?)\s*$", module)
    return extends, [name.strip() for name in extends[1].split(",")] if extends else []


def strip_unused_tlc(module):
    """Drop a TLC import whose operators the module never uses; TLC is otherwise kept."""
    extends, imported = imports(module)
    if "TLC" in imported and not TLC_OPERATORS.search(module):
        kept = [name for name in imported if name != "TLC"]
        module = module.replace(extends[0], "EXTENDS " + ", ".join(kept) if kept else "", 1)
    return module


def dependencies(repo, commit, directory, module):
    """Same-directory modules reachable through EXTENDS or INSTANCE at one commit."""
    found, pending = {}, [module]
    while pending:
        text = pending.pop()
        names = set(imports(text)[1]) | set(re.findall(r"\bINSTANCE\s+(\w+)", text))
        for name in sorted(names - STANDARD - set(found)):
            try:
                found[name] = strip_unused_tlc(git(repo, "show", f"{commit}:{directory}/{name}.tla").decode())
            except (subprocess.CalledProcessError, UnicodeDecodeError):
                return None
            pending.append(found[name])
    return found


def normalize(module, cfg):
    """Return a supported (module, cfg) pair or a reason for rejection."""
    module = strip_unused_tlc(module)
    if REJECTED_CFG.search(cfg):
        return None, "uses a state constraint, view, alias or postcondition"
    try:
        parts = sections(cfg)
    except ValueError as error:
        return None, str(error)
    out, init, step, invariants = [], None, None, []
    for keyword, text in parts:
        if keyword in ("CONSTANT", "CONSTANTS"):
            if "<-" in text:
                return None, "overrides an operator"
            out.append("CONSTANTS\n" + text)
        elif keyword == "INIT":
            init = text.split()[0] if text.split() else None
        elif keyword == "NEXT":
            step = text.split()[0] if text.split() else None
        elif keyword == "SPECIFICATION":
            selected = specification(module, text.split()[0]) if text.split() else None
            if not selected:
                return None, "specification is not Init /\\ [][Next]_vars"
            init, step = selected
        elif keyword in ("INVARIANT", "INVARIANTS"):
            invariants.extend(text.split())
    if not init or not step:
        return None, "no INIT/NEXT"
    lines = [f"INIT {init}", f"NEXT {step}", *out,
             *(f"INVARIANT {name}" for name in invariants), "CHECK_DEADLOCK FALSE", ""]
    return (module, "\n".join(lines)), None


def reference_run(module_path, cfg_path, budget, timeout):
    """Check one revision with the full-traversal mode; return its state count or None."""
    classpath = f"{ROOT / '.build'}:{ROOT / '.deps' / 'tla2tools.jar'}"
    command = ["java", "-Xmx2g", f"-Ddeltacheck.stateLimit={budget}", "-cp", classpath,
               "deltacheck.Sequence", "full", "-", str(module_path), str(cfg_path)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                cwd=module_path.parent)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    row = re.search(r"^DC_SEQUENCE (.*)$", result.stdout, re.M)
    if result.returncode != 0 or not row:
        lines = (result.stdout + result.stderr).strip().splitlines()
        return None, (lines[-1] if lines else f"exit {result.returncode}")[:200]
    return json.loads(row[1]), None


def mine(repo, output, budget, timeout, min_states):
    configs = sorted(p.relative_to(repo) for p in (repo / "specifications").rglob("*.cfg"))
    manifest, rejected = [], {}
    for cfg in configs:
        module = cfg.with_suffix(".tla")
        if not (repo / module).exists():
            rejected[str(cfg)] = "no module with the configuration's name"
            continue
        commits = git(repo, "log", "--format=%H", "--reverse", PINNED, "--", str(module)).decode().split()
        revisions, reasons = [], {}
        for commit in commits:
            try:
                source = git(repo, "show", f"{commit}:{module}").decode()
                config = git(repo, "show", f"{commit}:{cfg}").decode()
            except (subprocess.CalledProcessError, UnicodeDecodeError):
                reasons[commit] = "configuration absent at this commit"
                continue
            normalized, reason = normalize(source, config)
            if not normalized:
                reasons[commit] = reason
                continue
            extra = dependencies(repo, commit, module.parent, normalized[0])
            if extra is None:
                reasons[commit] = "imports a module missing from the spec directory"
                continue
            folder = output / str(cfg.with_suffix("")).replace("/", "__") / f"{len(revisions):03d}-{commit[:10]}"
            folder.mkdir(parents=True, exist_ok=True)
            module_path, cfg_path = folder / module.name, folder / cfg.name
            module_path.write_text(normalized[0])
            cfg_path.write_text(normalized[1])
            for name, text in extra.items():
                (folder / f"{name}.tla").write_text(text)
            row, reason = reference_run(module_path, cfg_path, budget, timeout)
            if not row or row["states"] < min_states:
                reasons[commit] = reason or f"fewer than {min_states} states"
                for path in folder.iterdir():
                    path.unlink()
                folder.rmdir()
                continue
            revisions.append({"commit": commit, "module": str(module_path.relative_to(output)),
                              "config": str(cfg_path.relative_to(output)),
                              "states": row["states"], "violations": row["violations"],
                              "dependencies": sorted(extra),
                              "module_sha256": sha256(normalized[0].encode()).hexdigest(),
                              "config_sha256": sha256(normalized[1].encode()).hexdigest()})
        entry = {"config": str(cfg), "module": str(module), "commits": len(commits),
                 "revisions": revisions, "skipped": reasons}
        manifest.append(entry)
        print(f"{cfg}: {len(revisions)}/{len(commits)} revisions", flush=True)
    return manifest, rejected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT / ".deps" / "tlaplus-examples")
    parser.add_argument("--output", type=Path, default=ROOT / ".work" / "mined")
    parser.add_argument("--budget", type=int, default=250_000)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--min-states", type=int, default=2)
    args = parser.parse_args()
    if not (ROOT / ".build" / "deltacheck" / "Sequence.class").exists():
        sys.exit("Run scripts/build.sh first")
    repo = checkout(args.repo.resolve())
    output = args.output.resolve()
    manifest, rejected = mine(repo, output, args.budget, args.timeout, args.min_states)
    sequences = [entry for entry in manifest if len(entry["revisions"]) >= 2]
    summary = {"repository": REPOSITORY, "commit": PINNED, "budget": args.budget,
               "timeout_seconds": args.timeout, "configurations": len(manifest) + len(rejected),
               "sequences": len(sequences),
               "revisions": sum(len(entry["revisions"]) for entry in sequences)}
    (output / "manifest.json").write_text(json.dumps(
        {"summary": summary, "sequences": manifest, "rejected": rejected}, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
