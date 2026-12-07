"""Compare full state labels and edges with a separate TLC traversal."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / ".deps" / "tla2tools.jar"
CLASSPATH = f"{ROOT / '.build'}:{JAR}"
NODE = re.compile(r'^(-?\d+) \[label="((?:[^"\\]|\\.)*)"')
EDGE = re.compile(r"^(-?\d+) -> (-?\d+) ")
TOTAL = re.compile(r"([\d,]+) distinct states found, 0 states left on queue")


def candidate_graph(path):
    labels, edges, trace = {}, set(), []
    for line in path.read_text().splitlines():
        kind, *fields = line.split("\t")
        if kind == "s":
            labels[fields[0]] = base64.b64decode(fields[1]).decode().strip()
        elif kind == "e":
            edges.add(tuple(fields))
        elif kind == "c":
            trace.append(fields[0])
        else:
            raise ValueError(line)
    return set(labels.values()), {(labels[s], labels[t]) for s, t in edges}, [labels[s] for s in trace], len(labels)


def stock_graph(path):
    labels, edges, initial = {}, set(), set()
    for line in path.read_text().splitlines():
        match = NODE.match(line)
        if match:
            node, label = match.groups()
            assert node not in labels
            labels[node] = re.sub(r'\\([n"\\])', lambda m: {"n": "\n"}.get(m[1], m[1]), label).strip()
            if line.endswith("style = filled]"):
                initial.add(node)
        match = EDGE.match(line)
        if match:
            edges.add(match.groups())
    return set(labels.values()), {(labels[s], labels[t]) for s, t in edges}, {labels[s] for s in initial}, len(labels)


def disagreement(actual, expected, what):
    if actual != expected:
        raise AssertionError(f"{what}: extra {list(actual - expected)[:3]!r}; missing {list(expected - actual)[:3]!r}")


def run(command, folder, log):
    with log.open("wb") as out:
        result = subprocess.run(command, cwd=folder, stdout=out, stderr=subprocess.STDOUT, timeout=int(os.environ.get("DELTACHECK_TIMEOUT", "180")))
    return result.returncode, log.read_text()


def compare(source, config, work, candidate=None):
    work.mkdir(parents=True, exist_ok=True)
    for file in source.parent.glob("*.tla"):
        shutil.copyfile(file, work / file.name)
    shutil.copyfile(config, work / "Input.cfg")
    if candidate is None:
        code, output = run(
            ["java", "-Xmx2g", "-cp", CLASSPATH, "deltacheck.Main",
             source.name, "Input.cfg", "candidate.tsv"], work, work / "candidate.log")
        if code:
            raise RuntimeError(output)
        result = re.search(r"^DC_RESULT (.*)$", output, re.M)
        stats = json.loads(result[1])
        candidate = work / "candidate.tsv"
    else:
        stats = None
    stock = ["java", "-Xmx2g", "-cp", str(JAR), "tlc2.TLC", "-workers", "1",
             "-seed", "1234", "-fp", "0", "-checkpoint", "0", "-noGenerateSpecTE"]
    code, output = run(stock + ["-config", "Input.cfg", "-dump", "dot", "oracle.dot", source.stem],
                       work, work / "stock.log")
    if code not in (0, 12):
        raise RuntimeError(output)
    if code == 12:
        assert "violated" in output
        # Stock TLC stops on a violation. An invariant-free replay exports the full graph.
        config_text = (work / "Input.cfg").read_text()
        config_text, removed = re.subn(r"^INVARIANT[S]? +\w+ *$", "", config_text, flags=re.M)
        assert removed, "Oracle replay needs one invariant per single-line declaration"
        (work / "Graph.cfg").write_text(config_text)
        graph_code, output = run(stock + ["-config", "Graph.cfg", "-dump", "dot", "oracle.dot", source.stem],
                                 work, work / "stock-graph.log")
        if graph_code:
            raise RuntimeError(output)
    ours, ours_edges, trace, n = candidate_graph(candidate)
    stock_states, stock_edges, stock_initial, m = stock_graph(work / "oracle.dot")
    count = TOTAL.search(output)
    assert count and n == m == len(ours) == len(stock_states) == int(count[1].replace(",", ""))
    disagreement(ours, stock_states, "reachable states")
    disagreement(ours_edges, stock_edges, "reachable edges")
    assert bool(trace) == (code == 12)
    if stats is not None:
        assert bool(stats["violations"]) == bool(trace)
    if trace:
        assert trace[0] in stock_initial
        assert all(edge in stock_edges for edge in zip(trace, trace[1:]))
    return {"states": n, "edges": len(ours_edges), "safe": code == 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", type=Path)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="oracle-", dir=ROOT / ".work") as directory:
        print(json.dumps(compare(args.module.resolve(), args.config.resolve(), Path(directory))))


if __name__ == "__main__":
    main()
