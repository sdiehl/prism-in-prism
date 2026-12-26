from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "differential"))
from workflows import Case, phases, valid


class WorkflowOracle(unittest.TestCase):
    def test_phase_bodies_are_diagnostic(self):
        reference = b"== llvm ==\nmodule A\n== run ==\n42\n"
        expected = phases(reference)
        self.assertEqual(expected, phases(reference.replace(b"module A", b"module B")))
        self.assertNotEqual(expected, phases(reference.replace(b"module A", b"")))
        self.assertNotEqual(expected, phases(reference.replace(b"42", b"43")))

    def test_report_errors_are_observable(self):
        error = b"== types ==\n[E1022] wrong type\n"
        self.assertNotEqual(phases(error), phases(error.replace(b"1022", b"9999")))

    def test_clean_must_preserve_source_tree(self):
        case = Case("nested", "clean src")
        changed = dict.fromkeys(("target", "target/sub", "target/sub/file"))
        observation = dict(status=0, changes=changed)
        self.assertTrue(valid(case, observation))
        changed["src/target/keep"] = None
        self.assertFalse(valid(case, observation))

    def test_refusal_must_not_modify_input(self):
        case = Case("invalid", "fmt src/Main.pr", fails=True)
        record = dict(status=1, stderr="error", changes={"src/Main.pr": None})
        self.assertFalse(valid(case, record))
