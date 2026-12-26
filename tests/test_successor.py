"""The source archive and successor toolchain have no reference checkout."""
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dependencies
import seed
import successor


class Successor(unittest.TestCase):
    def test_no_compiler_needed_for_source(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "Stage0.pr"
            with patch.object(seed.subprocess, "check_output", side_effect=AssertionError):
                successor.stamp(out)
            self.assertIn(f'"{seed.SEED_VERSION}"', out.read_text())

    def test_reject_drift_before_writing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "vendor", root / "vendor")
            for file in ("prism.pr", "prism.lock", "prism-version"):
                shutil.copyfile(ROOT / file, root / file)
            with patch.object(seed, "ROOT", root), patch.object(successor, "ROOT", root):
                for file in ("vendor/seed.tar.gz", "prism.lock", "prism-version"):
                    path = root / file
                    original = path.read_bytes()
                    path.write_bytes(b"changed")
                    with self.assertRaises(ValueError):
                        successor.stamp(root / "Stage0.pr")
                    self.assertFalse((root / "Stage0.pr").exists())
                    path.write_bytes(original)

    def test_no_implicit_reference(self):
        report = dependencies.audit(ROOT)
        self.assertFalse([h for h in report["findings"] if h["category"] == "installed-review"])
        self.assertIn("core-backend", report["recipes"]["bootstrap"]["recipes"])
        self.assertNotIn("stage0", report["recipes"]["successor"]["recipes"])
        self.assertNotIn("cargo", report["recipes"]["successor"]["tools"])


if __name__ == "__main__":
    unittest.main()
