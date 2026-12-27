"""The push gate must fail if the successor silently omits a test."""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import successor_tests as suite


class SuccessorTests(unittest.TestCase):
    def test_partition_covers_source_and_integration_tests_once(self):
        paths = [path for path, _ in suite.inventory()]
        self.assertEqual({path.parts[0] for path in paths}, {"src", "tests"})
        seen = []

        def driver(argv, **kwargs):
            path = argv[2]
            seen.append(path)
            names = suite.DECLARATION.findall(path.read_text())
            return subprocess.CompletedProcess(argv, 0, "".join(f"ok {path} {n}\n" for n in names))

        with patch.object(suite.subprocess, "run", driver), redirect_stdout(StringIO()):
            for shard in range(1, 7):
                suite.run("prism", shard, 6)
        self.assertCountEqual(paths, seen)

    def test_incomplete_duplicate_and_failed_runs_are_refused(self):
        cases = [(Path("a.pr"), Counter(["first", "second"]))]
        with patch.object(suite, "inventory", return_value=cases), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            for status, names in [(0, ["first"]), (0, ["first", "first"]), (1, ["first", "second"])]:
                output = "".join(f"ok a.pr {name}\n" for name in names)
                with patch.object(suite.subprocess, "run", return_value=subprocess.CompletedProcess([], status, output)):
                    with self.assertRaises(SystemExit):
                        suite.run("prism", 1, 1)
            with self.assertRaises(ValueError):
                suite.run("prism", 2, 2)
