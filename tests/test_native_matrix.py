"""The structural inventory and the observation gate have different contracts."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from llvm_audit import compare, module
from native_matrix import checked_pair, digest, classify, files, prepare, RUN


class Comparison(unittest.TestCase):
    source = """define i64 @f(i64 %x, i64 %y) {
entry:
  %r = sub i64 %x, %y
  ret i64 %r
}
"""

    def test_renaming_still_differs_raw(self):
        right = self.source.replace("%r", "%result").replace("entry:", "start:")
        self.assertEqual(compare(self.source, right)[0]["differences"], ["raw"])

    def test_helper_calls_in_unshared_definitions_count_once(self):
        right = self.source + """declare void @prism_rc_dec(i64)
define void @helper(i64 %x) {
  call void @prism_rc_dec(i64 %x)
  ret void
}
"""
        left = 'target triple = "aarch64-unknown-linux-gnu"\n' + self.source
        diff, _, _ = compare(left, right)
        self.assertEqual(diff["helper_delta"], {"prism_rc_dec": 1})
        self.assertEqual(diff["changed"], [])
        self.assertNotEqual(diff["inputs"]["rust"]["headers"], diff["inputs"]["prism"]["headers"])
        self.assertEqual(compare(right, left)[0]["helper_delta"], {"prism_rc_dec": -1})

    def test_argument_order(self):
        right = self.source.replace("sub i64 %x, %y", "sub i64 %y, %x")
        self.assertEqual(compare(self.source, right)[0]["changed"], ["f"])

    def test_incomplete(self):
        with self.assertRaises(ValueError):
            module(self.source[:-2])
        with self.assertRaises(ValueError):
            module(self.source * 2)

    def test_rejects_stale_or_failed_llvm(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = {"observations": {"rust-1": {"status": 0}, "prism-1": {"status": 0}},
                   "failures": [], "llvm": {}}
            for side in ("rust", "prism"):
                path = root / f"case.{side}.ll"
                path.write_text(self.source)
                row["llvm"][side] = digest(path.read_bytes())
            receipt = root / "case.json"
            receipt.write_text(json.dumps(row))
            self.assertEqual(checked_pair(root, "case"), row)
            path.write_text(self.source + "; stale")
            with self.assertRaisesRegex(ValueError, "stale"):
                checked_pair(root, "case")
            row["failures"] = ["prism-1"]
            receipt.write_text(json.dumps(row))
            with self.assertRaisesRegex(ValueError, "failed"):
                checked_pair(root, "case")

    def test_filesystem(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepare(RUN / "fs.pr", root)
            self.assertNotIn("/tmp/", (root / "Input.pr").read_text())
            before = files(root)
            (root / "result").write_bytes(b"\0\xff")
            self.assertNotEqual(before, files(root))

    def test_refusal_is_never_an_agreement(self):
        ok = {"status": 0}
        for result in ({"blocked": "E7405"}, {"blocked": "timeout"}, {"status": 1}):
            self.assertEqual(classify({"rust-1": ok, "cells-1": result}), ["cells-1"])
        refused = {"blocked": "E7405"}
        self.assertEqual(classify({"rust-1": refused, "cells-1": refused}), ["rust-1", "cells-1"])
        self.assertEqual(classify({"rust-1": ok, "cells-1": ok}), [])
