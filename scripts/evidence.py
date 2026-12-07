"""Export compact, reproducible evidence from validated graph dumps."""
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from oracle import candidate_graph

RAW = ROOT / "results" / "raw"
COUNTEREXAMPLES = ROOT / "results" / "counterexamples"


def digest(items):
    out = hashlib.sha256()
    for item in sorted(items):
        out.update(json.dumps(item, ensure_ascii=True, separators=(",", ":")).encode("ascii"))
        out.update(b"\n")
    return out.hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def main():
    COUNTEREXAMPLES.mkdir(parents=True, exist_ok=True)
    validate = ROOT / ".work" / "validation"
    summary = json.loads((RAW / "correctness.json").read_text())
    evidence = {}
    for name, checks in summary.items():
        evidence[name] = []
        previous_states, previous_edges = set(), set()
        for revision, stock in enumerate(checks["stock"]):
            file = validate / name / "full" / "graphs" / f"{revision}.tsv"
            states, edges, trace, n = candidate_graph(file)
            assert n == stock["states"] and len(edges) == stock["edges"]
            assert bool(trace) != stock["safe"]
            evidence[name].append({"revision": revision, "stock": stock,
                                   "state_sha256": digest(states), "edge_sha256": digest(edges),
                                   "gained_states": len(states - previous_states),
                                   "lost_states": len(previous_states - states),
                                   "gained_edges": len(edges - previous_edges),
                                   "lost_edges": len(previous_edges - edges)})
            previous_states, previous_edges = states, edges
            if trace and name not in ("random", "targeted"):
                safe_name = f"{name}-r{revision}.json"
                write(COUNTEREXAMPLES / safe_name, {"sequence": name, "revision": revision,
                                                    "states": trace, "steps": len(trace) - 1})
    write(RAW / "graph-digests.json", evidence)
    bounded = {}
    for bound in (2, 3):
        log = (ROOT / ".work" / "bounded" / f"Bound{bound}.log").read_text()
        line = re.search(r"^(\d+) states generated, (\d+) distinct states found, 0 states left on queue\.", log, re.M)
        assert line and "No error has been found" in log
        bounded[str(bound)] = {"states_generated": int(line[1]), "distinct_configurations": int(line[2]),
                               "invariant": "Agreement", "violations": 0}
    write(RAW / "bounded.json", bounded)


if __name__ == "__main__":
    main()
