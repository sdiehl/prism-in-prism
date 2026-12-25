"""Compare installed check results and whole-program Core across edits."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def exercise(image, directory):
    exe = image / "bin/prism"
    cache = directory / "checks"
    env = dict(os.environ, PRISM_CHECK_CACHE=str(cache), PRISM_HOME=str(image))
    env.pop("PRISM_FRONTEND", None)

    def run(*args):
        return subprocess.run([exe, *args, "Main.pr"], cwd=directory, env=env,
                              capture_output=True, timeout=120)

    def check(reason=None, *, fails=False):
        warm = run("check", "--stats")
        cold = run("check", "--no-cache")
        assert (warm.returncode, warm.stdout) == (cold.returncode, cold.stdout), (warm, cold)
        assert bool(cold.returncode) == fails, cold
        if fails:
            assert warm.stderr == cold.stderr, (warm, cold)
        else:
            assert reason.encode() in warm.stderr, warm.stderr

    def why(decision, path, stop=None):
        before = {p.name: p.read_bytes() for p in cache.glob("*")}
        result = run("why-rebuild", "--json")
        assert result.returncode == 0, result
        data = json.loads(result.stdout)
        assert data["schema"] == "prism.why-rebuild/1"
        assert data["evidence"]["schema"] == "prism.evidence/1"
        assert data["decision"] == decision and data["path"] == path, data
        assert data["stopped_at"] == stop, data
        assert (data["previous"] == data["current"]) == (decision == "hit")
        assert before == {p.name: p.read_bytes() for p in cache.glob("*")}

    def core():
        result = run("dump", "core")
        assert result.returncode == 0 and result.stdout, result
        return result.stdout

    leaf = directory / "Leaf.pr"
    middle = directory / "Middle.pr"
    main = directory / "Main.pr"
    main.write_text("import Middle (value)\nfn main() = value() + 1\n")
    middle.write_text("import Leaf (answer)\npub fn value() = answer()\n")
    original = "fn private_value() = 42\npub fn answer() = private_value()\n"
    leaf.write_text(original)
    check("full cold")
    why("hit", [])
    first = core()
    check("hit")
    edited = original.replace("42", "43")
    leaf.write_text(edited)
    why("unchanged interfaces Leaf", ["Leaf", "Middle", "Main"], "Leaf")
    check("unchanged interfaces Leaf")
    second = core()
    assert first != second
    check("hit")
    for bad in ["true + 1", "true", "undefined_name"]:
        leaf.write_text(original.replace("42", bad))
        check(fails=True)
    leaf.unlink()
    check(fails=True)
    leaf.write_text(edited)
    check("hit")
    assert core() == second
    leaf.write_text(original.replace("answer()", "answer() : Int"))
    why("full environment changed", ["Leaf", "Middle", "Main"])
    check("environment changed")
    leaf.write_text(original)
    check("environment changed")
    assert core() == first
    main.write_text("import Middle (value)\nfn main() = value()\n")
    check("unchanged interfaces Main")
    leaf.write_text(original.replace("42", "true"))
    check("full interface changed Leaf")
    check("hit")
    receipt, = cache.iterdir()
    receipt.write_bytes(b"\xff")
    check("full cold")
    receipt.write_text("damaged")
    check("full cold")
    main.write_text("import Data.Graph (graph_from_edges)\nfn main() = graph_from_edges([(1, 2)])\n")
    check("environment changed")
    check("hit")
    (directory / "Data").mkdir()
    shadow = directory / "Data/Graph.pr"
    shadow.write_text("pub fn graph_from_edges() = false\n")
    check(fails=True)
    shadow.unlink()
    check("hit")
    main.write_text("fn main() = let map = 3 in map\n")
    cold = run("check", "--no-cache")
    assert cold.returncode == 0 and b"`map` shadows global" in cold.stderr, cold
    for _ in range(2):
        cached = run("check")
        assert cached.returncode == 0 and cached.stderr == cold.stderr, cached
    quiet = run("check", "--no-warn-shadowing")
    assert quiet.returncode == 0 and not quiet.stderr, quiet
    assert json.loads(run("check", "--json").stdout) == []
    main.write_text("fn main() = let fresh_name = 3 in fresh_name\n")
    clean = run("check")
    assert clean.returncode == 0 and not clean.stderr, clean


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(sys.argv[1]).resolve(), Path(tmp))
    print("incremental checks agree with clean checks")
