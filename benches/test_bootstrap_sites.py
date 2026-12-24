"""Fast checks for the installed-driver allocation census."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bootstrap_sites import instrument, summarize

IR = """define i64 @first() {
  %a = call ptr @prism_alloc(i64 3)
  %b = call ptr @prism_reuse_alloc(i64 %token, i64 2)
}
define i64 @second() {
  %c = call ptr @prism_alloc_closure(i64 1)
}
"""
COUNTERS = """prism: 12 cells allocated
prism: 5 cells reused
"""


class Census(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "plain.ll"
        self.output = Path(tmp.name) / "observed.ll"
        self.source.write_text(IR)
        self.sites = instrument(self.source, self.output)

    def test_stable_identity_and_tokens(self):
        first = self.output.read_bytes()
        self.assertEqual(self.sites, instrument(self.source, self.output))
        self.assertEqual(first, self.output.read_bytes())
        self.assertEqual(self.source.read_text(), IR)
        self.assertEqual([(s["function"], s["ordinal"]) for s in self.sites],
                         [("first", 0), ("first", 1), ("second", 0)])
        self.assertIn(b"@prism_observe_cell(i64 1, i64 %token)", first)

    def test_fresh_and_reuse(self):
        totals = summarize(self.sites, ["4 0", "7 5", "0 0"], COUNTERS)
        self.assertEqual(totals, dict(fresh=6, reused=5, misses=2,
                                      unattributed_fresh=6, unattributed_reused=0))
        self.assertEqual(self.sites[-1]["calls"], 0)

    def test_reject_invalid_counts(self):
        for rows in [[], ["1 0", "1 0"], ["1 0"] * 4, ["1 1", "1 0", "1 0"],
                     ["0 0", "1 2", "0 0"], ["13 0", "1 0", "1 0"]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                summarize([s.copy() for s in self.sites], rows, COUNTERS)

    def test_reject_drift(self):
        for ir in ["", IR.replace("i64 3", "i64 %n"), IR.replace("i64 %token, ", "")]:
            self.source.write_text(ir)
            with self.assertRaises(ValueError):
                instrument(self.source, self.output)


if __name__ == "__main__":
    unittest.main()
