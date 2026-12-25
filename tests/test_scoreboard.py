"""Do not turn a missing build or matching stdout into a parity pass."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benches"))
from scoreboard import MINIMUM, summary


def record(seconds, size):
    row = {key: {"seconds": seconds} for key in MINIMUM}
    row["run"].update(exit=0, stdout="42", stderr="")
    return dict(row, size=size, rss=size, llvm="same")


class Scoreboard(unittest.TestCase):
    def test_ratios(self):
        pairs = [{"rust": record(1, 10), "prism": record(s, 20)} for s in (2, 3, 10)]
        pairs.append({"rust": record(1, 10), "prism": {"error": "missing"}})
        result = summary(pairs, None)
        self.assertEqual(result["blocked"], 1)
        rows = result["metrics"]
        self.assertAlmostEqual(rows["clean"]["ratio"], 1/3)
        self.assertTrue(rows["clean"]["within"])
        self.assertFalse(rows["private"]["within"])
        self.assertTrue(rows["rss"]["within"])
        self.assertFalse(rows["size"]["within"])

    def test_differences(self):
        pair = {"rust": record(1, 1), "prism": record(1, 1)}
        pair["prism"]["llvm"] = "other"
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for i, tool in enumerate(pair):
                path = folder / ("0-" + tool)
                path.mkdir()
                (path / "llvm.out").write_text("define i64 @main() {\nret i64 %d\n}\n" % i)
            row = summary([pair], folder)
            self.assertTrue(row["execution"])
            self.assertFalse(row["llvm"])
            self.assertEqual(row["first_function"]["name"], "main")
            pair["prism"]["run"]["stderr"] = "error"
            self.assertFalse(summary([pair], folder)["execution"])
