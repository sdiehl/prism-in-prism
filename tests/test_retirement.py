from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "differential"))
import retirement as cli


class Comparison(unittest.TestCase):
    def test_command_groups(self):
        self.assertEqual(cli.plan("patch apply")[0], "semantic graph")
        self.assertEqual(cli.plan("pkg check-world")[0], "packages")
        self.assertEqual(cli.plan("")[0], "unclassified")
        self.assertEqual(cli.plan("unseen")[0], "unclassified")

    def test_require_output(self):
        record = dict(command=cli.observation(subprocess.CompletedProcess([], 0, b"", b""),
                                              Path("/tmp/sample")), artifact=False)
        for label in ("known-code", "formatted"):
            self.assertFalse(cli.meaningful(label, record))

    def test_option_contract(self):
        self.assertEqual(cli.options("  -o, --out <FILE>  Set output\n"),
                         {"--out": "-o, --out <FILE>  Set output"})

    def test_reject_crash_or_stale_output(self):
        record = dict(command=dict(status=-11, stderr="signal"), artifact=False)
        self.assertFalse(cli.meaningful("invalid", record))
        record["command"]["status"] = 1
        self.assertTrue(cli.meaningful("invalid", record))
        record["artifact"] = True
        self.assertFalse(cli.meaningful("invalid", record))

    def test_require_execution(self):
        record = dict(command=dict(status=0), artifact=True)
        self.assertFalse(cli.meaningful("executable", record))
        record["run"] = cli.observation(subprocess.CompletedProcess([], 0, b"42\n", b""),
                                        Path("/tmp/sample"))
        self.assertTrue(cli.meaningful("executable", record))
        record["run"]["status"] = 1
        self.assertFalse(cli.meaningful("executable", record))


if __name__ == "__main__":
    unittest.main()
