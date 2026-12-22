"""Run the independent frontend with only sources available, then link its output."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
RUST = ROOT.parent / "prism"
FRONTEND = ROOT / "target/prism-in-prism"


def emit(path, empty):
    return subprocess.run([FRONTEND, "core", "--lib", RUST / "lib", path.resolve()],
                          env={"PATH": str(empty)}, cwd=empty, capture_output=True)


def check_frontend():
    with TemporaryDirectory() as tmp:
        empty = Path(tmp)
        for path in sorted((ROOT / "fixtures/core").glob("*.pr")):
            result = emit(path, empty)
            assert result.returncode == 0, result.stderr
            assert result.stdout == emit(path, empty).stdout, path
            module = json.loads(result.stdout)
            assert module["schema"] == "prism.typed-core/1"
            for function in module["functions"]:
                lo, hi = function["span"]
                assert 0 <= lo < hi <= path.stat().st_size
                assert function["tokens"][0].encode() in path.read_bytes()[lo:hi]
        for source in [
            "fn main() = println(missing)",
            "fn main() = println(1 + true)",
            "fn main() = println(4611686018427387904)",
            "fn main() = println(1 / 2)",
            "fn main() = println(true)",
            "fn id(x) = x\nfn main() = println(id(1))",
            "fn main(x : Int) = println(x)",
        ]:
            path = empty / "Reject.pr"
            path.write_text(source + "\n")
            bad = emit(path, empty)
            assert bad.returncode == 1 and not bad.stdout and bad.stderr, (source, bad)
    print("Core emission is deterministic and rejects unsupported input")


def check_native(compiler, bridge):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        empty = folder / "empty"
        empty.mkdir()
        for name, expected in [("Branch", b"45\n"), ("Factorial", b"720\n")]:
            path = ROOT / "fixtures/core" / f"{name}.pr"
            result = emit(path, empty)
            assert result.returncode == 0, result.stderr
            candidate, reference = folder / "candidate", folder / "reference"
            subprocess.run([bridge, candidate], input=result.stdout, check=True)
            subprocess.run([compiler, path, "-o", reference], check=True)
            for binary in [reference, candidate]:
                run = subprocess.run([binary], capture_output=True, timeout=10, check=True)
                assert (run.stdout, run.stderr) == (expected, b""), (name, run)
            print(f"{name}: native outputs match")
            # Keep the token stream well formed but falsify a parameter witness.
            module = json.loads(result.stdout)
            tokens = module["functions"][0]["tokens"]
            tokens[tokens.index("Int")] = "Bool"
            out = folder / "invalid"
            bad = subprocess.run([bridge, out], input=json.dumps(module).encode(),
                                 capture_output=True)
            assert bad.returncode and b"verification failed" in bad.stderr, bad
            assert not out.exists()

            # A valid Int witness does not make a boxed literal an immediate.
            module = json.loads(result.stdout)
            for function in module["functions"]:
                tokens = function["tokens"]
                for index, token in enumerate(tokens):
                    if tokens[index - 2:index] == ["Int", "Int"] and type(token) is int:
                        tokens[index] = 1 << 62
            bad = subprocess.run([bridge, out], input=json.dumps(module).encode(),
                                 capture_output=True)
            assert bad.returncode and b"boxed representation" in bad.stderr, bad
            assert not out.exists()


if __name__ == "__main__":
    check_frontend()
    check_native(*sys.argv[1:])
