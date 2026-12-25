"""Installed diagnostics use byte spans from the files the checker read."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def exercise(image, work):
    env = dict(os.environ, PRISM_HOME=str(image), HOME=str(work), PRISM_CC="/usr/bin/false")
    for key in ("PRISM_CHECK_CACHE", "PRISM_LIB", "PRISM_FRONTEND"):
        env.pop(key, None)

    def run(*args):
        return subprocess.run([image / "bin/prism", *args, "Main.pr"], cwd=work, env=env,
                              text=True, capture_output=True, timeout=120)

    def failure(command):
        result = run(command, "--json")
        assert result.returncode == 1 and not result.stderr, result
        diagnostic, = json.loads(result.stdout)
        assert diagnostic["schema"] == "prism.diagnostic/1"
        return diagnostic

    leaf = work / "Leaf.pr"
    main = work / "Main.pr"
    leaf.write_text("pub fn get_value() = true\n")
    main.write_text("import Leaf (get_value)\nfn main() : Int = get_value()\n")
    mismatch = failure("check")
    assert mismatch == {
        "schema": "prism.diagnostic/1", "code": "E1022",
        "message": 'Main.main: Solve.Mismatch("Bool", "Int")',
        "primary": {"file": "Main.pr", "line": 2, "column": 19, "start": 42, "end": 53},
        "secondary": {"file": "./Leaf.pr", "line": 1, "column": 5, "start": 4, "end": 25},
    }, mismatch
    terminal = run("check")
    assert terminal.returncode == 1 and "at Main.pr:2:19" in terminal.stderr
    assert "defined at ./Leaf.pr:1:5" in terminal.stderr
    main.write_text("import Leaf (get_value)\nfn main() = get_value() + 1\n")
    overloaded = failure("check")
    assert overloaded["code"] == "E3012" and overloaded["secondary"] == mismatch["secondary"]
    span = overloaded["primary"]
    assert main.read_bytes()[span["start"]:span["end"]] == b"get_value() + 1"
    leaf.write_text("-- λ\npub fn get_value() = unknown_name\n")
    scope = failure("check")
    span = scope["primary"]
    assert scope["code"] == "E2000" and span["file"] == "./Leaf.pr", scope
    assert leaf.read_bytes()[span["start"]:span["end"]] == b"unknown_name"
    for literal in ("9223372036854775808i64", "-9223372036854775809i64", "18446744073709551616u64"):
        main.write_text(f"fn main() = println({literal})\n")
        err = failure("check")
        span = err["primary"]
        assert err["code"] == "E1005", err
        assert main.read_bytes()[span["start"]:span["end"]] == literal.encode(), err
    main.write_text("fn main() = println((-9223372036854775808i64, 18446744073709551615u64))\n")
    assert json.loads(run("check", "--json").stdout) == []
    main.write_text("fn main() = 42\n")
    assert json.loads(run("check", "--json").stdout) == []
    link = failure("build")
    assert link == {"schema": "prism.diagnostic/1", "code": "E7400",
                    "message": "/usr/bin/false Proc.Exited(1)",
                    "primary": None, "secondary": None}, link
    assert not (work / "a.out").exists()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(sys.argv[1]).resolve(), Path(tmp))
    print("diagnostic snapshots passed")
