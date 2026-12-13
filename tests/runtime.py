"""Regression checks for storage boundaries and the no-export traversal."""
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from oracle import CLASSPATH, ROOT, candidate_graph

FIXTURE = ROOT / "specs/generated/fixture/Fixture.tla"


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def sequence(self, modules, *, graph="-", mode="auto", error=None, **flags):
        cmd = ["java", "-Xmx256m", *(f"-Ddeltacheck.{k}={v}" for k, v in flags.items()),
               "-cp", CLASSPATH, "deltacheck.Sequence", mode, graph,
               *(p for module in modules for p in (module, FIXTURE.with_suffix(".cfg")))]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rows = [json.loads(r) for r in re.findall("^DC_SEQUENCE (.*)$", result.stdout, re.M)]
        self.assertEqual(len(rows), len(modules))
        return rows

    def test_state_limit(self):
        self.assertEqual(self.sequence([FIXTURE], compact=True, stateLimit=6)[0]["states"], 6)
        for limit in [1, 5]:
            self.sequence([FIXTURE], compact=True, stateLimit=limit,
                          error=f"Reached state budget of {limit}")

    def test_dictionary_exhaustion(self):
        # Fill every unsigned 16-bit ID, spill one value to serialization, then
        # find both packed and serialized duplicates after index and chunk growth.
        module = self.root / FIXTURE.name
        module.write_text("""---- MODULE Fixture ----
EXTENDS Naturals
VARIABLE x
Init == x = 0
Next == x' = (x+1) % 65537 \/ x' = x
Safe == x <= 65536
====
""")
        row, = self.sequence([module], mode="full", compact=True, storeDir=self.root / "mapped")
        self.assertEqual((row["states"], row["edges"], row["violations"]), (65537, 131074, 0))

    def test_equal_representations(self):
        # Equal sets can print differently, even inside tuples. Keep the first
        # state's spelling but deduplicate its alternative across the spill boundary.
        module = self.root / FIXTURE.name
        module.write_text(r"""---- MODULE Fixture ----
EXTENDS Naturals, TLC
VARIABLE a, b, c
Init == a = <<1..2>> /\ b = <<{1, 2}>> /\ c = 0
Step == UNCHANGED <<a,b>> /\ c' = IF ToString(a) = ToString(b) THEN 1 ELSE 2
Alias == a' = b /\ UNCHANGED <<b,c>>
Next == Step \/ Alias
Safe == c # 1
====
""")
        for limit in (0, 1, 3, 65536):
            row, = self.sequence([module], compact=True, packedValues=limit, internedTables=True)
            self.assertEqual((row["states"], row["violations"]), (2, 0))

        module.write_text(r"""---- MODULE Fixture ----
EXTENDS Naturals
VARIABLE a
Init == a = 1..2
Next == a' = {1,2}
Safe == 1 \in a
====
""")
        for limit in (1, 2):
            row, = self.sequence([module], compact=True, packedValues=limit)
            self.assertEqual((row["states"], row["edges"]), (1, 1))

    def test_million_state_grid(self):
        # Cartesian product of two independent cycles. Only (1023,1023)
        # violates the revised invariant, at distance 2046 from (0,0).
        module = self.root / FIXTURE.name
        module.write_text(r"""---- MODULE Fixture ----
EXTENDS Naturals
VARIABLE x, y
Init == x = 0 /\ y = 0
IncX == x' = (x+1) % 1024 /\ UNCHANGED y
IncY == y' = (y+1) % 1024 /\ UNCHANGED x
Next == IncX \/ IncY
Safe == x+y <= 2046
====
""")
        changed = self.root / "changed" / FIXTURE.name
        changed.parent.mkdir()
        changed.write_text(module.read_text().replace("<= 2046", "< 2046"))
        first, second = self.sequence([module, changed], compact=True, workers=6,
                                      stateLimit=1024**2, internedTables=True)
        self.assertEqual((first["states"], first["edges"], first["violations"]), (1024**2, 2*1024**2, 0))
        self.assertEqual((second["states"], second["violations"], second["trace_length"]), (1024**2, 1, 2047))
        self.assertTrue(second["reused_graph"])
        self.assertEqual(second["evaluations"], 0)

    def test_mixed_storage(self):
        for limit in (0, 2, 65536):
            graphs = self.root / str(limit)
            self.sequence([FIXTURE], compact=True, packedValues=limit, graph=graphs)
            graph = candidate_graph(graphs / "0.tsv")
            if limit == 0:
                reference = graph
            self.assertEqual(graph, reference)

    def test_ordered_parallel_expansion(self):
        module = self.root / FIXTURE.name
        module.write_text(r"""---- MODULE Fixture ----
EXTENDS Naturals, TLC
VARIABLE x, y
Init == x \in 0..255 /\ y = 0
Step == x' \in {x, (x+1) % 256} /\ y' = (y+1) % 32
Next == Step
Safe == y < 30
====
""")
        serial = self.root / "serial"
        self.sequence([module], graph=serial, compact=True, mode="full")
        changed = self.root / "changed" / FIXTURE.name
        changed.parent.mkdir()
        changed.write_text(module.read_text().replace("y < 30", "y < 31"))
        for interned in [False, True]:
            output = self.root / "parallel"
            row, recheck = self.sequence([module, changed], graph=output, compact=True, workers=4,
                                         internedTables=interned, storeDir=self.root / "mapped")
            self.assertTrue(recheck["reused_graph"])
            self.assertEqual((recheck["evaluations"], recheck["violations"], recheck["trace_length"]),
                             (0, 256, 32))
            self.assertGreater(recheck["parallel_batches"], 0)
            self.assertEqual((row["states"], row["edges"], row["violations"]), (8192, 16384, 512))
            self.assertGreater(row["parallel_batches"], 0)
            self.assertEqual((output / "0.tsv").read_bytes(), (serial / "0.tsv").read_bytes())
        module.write_text(module.read_text().replace("Step == ", 'Step == Assert(TRUE, "test") /\\ '))
        row, = self.sequence([module], compact=True, workers=4)
        self.assertEqual((row["workers"], row["parallel_batches"]), (1, 0))

    def test_higher_order_fresh_evaluation(self):
        module = self.root / FIXTURE.name
        source = r"""---- MODULE Fixture ----
EXTENDS Naturals, TLC
VARIABLE x, y
Init == x \in 0..127 /\ y = 0
Apply(F(_), v) == F(v)
Advance(v) == (v+1) % 64
Step == UNCHANGED x /\ y' = Apply(Advance, y)
Next == Step
Safe == y < 64
====
"""
        for effect in (False, True):
            module.write_text(source.replace("(v+1) % 64",
                              'IF Assert(TRUE, "test") THEN (v+1) % 64 ELSE v') if effect else source)
            row, = self.sequence([module], compact=True, workers=4)
            self.assertEqual((row["states"], row["edges"], row["violations"]), (8192, 8192, 0))
            self.assertEqual((row["certified_groups"], row["hits"], row["evaluations"]), (0, 0, 8192))
            self.assertEqual(row["parallel_batches"] > 0, not effect)

    def test_recheck_trace(self):
        changed = self.root / FIXTURE.name
        changed.write_text(FIXTURE.read_text().replace("Safe == x < 3", "Safe == x < 2"))
        graphs = self.root / "graphs"
        for options in [{}, dict(compact=True, storeDir=self.root / "mapped", graph=graphs)]:
            for mode in ["auto", "graph"]:
                rows = self.sequence([FIXTURE, changed, FIXTURE], mode=mode, **options)
                self.assertEqual([r["reused_graph"] for r in rows], [False, True, True])
                self.assertEqual([r["violations"] for r in rows], [0, 2, 0])
                self.assertEqual([r["trace_length"] for r in rows], [0, 3, 0])
                if options:
                    exported = [candidate_graph(graphs / f"{i}.tsv") for i in range(3)]
                    self.assertEqual([len(g[2]) for g in exported], [0, 3, 0])
                    self.assertEqual(exported[0][:2], exported[1][:2])
                    self.assertEqual(exported[0], exported[2])


if __name__ == "__main__":
    unittest.main()
