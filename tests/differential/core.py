"""Run the independent frontend with only sources available, then link its output."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
RUST = ROOT.parent / "prism"
FRONTEND = ROOT / "target/prism-in-prism"


CASES = {
    "Adder": 42, "Boxed": 42, "Branch": 45, "Capture": 23, "Compose": 42,
    "Factorial": 720, "Generic": 40, "Identity": 17, "List": 25,
    "Local": 31, "Map": 6, "Maybe": 13, "Result": 110, "Tree": 42,
}


def emit(path, empty):
    return subprocess.run([FRONTEND, "core", "--lib", RUST / "lib", path.resolve()],
                          env={"PATH": str(empty)}, cwd=empty, capture_output=True)


def check_frontend():
    with TemporaryDirectory() as tmp:
        empty = Path(tmp)
        paths = sorted((ROOT / "fixtures/core").glob("*.pr"))
        assert {path.stem for path in paths} == CASES.keys()
        for path in paths:
            result = emit(path, empty)
            assert result.returncode == 0, result.stderr
            assert result.stdout == emit(path, empty).stdout, path
            module = json.loads(result.stdout)
            version = 2 if "declarations" in module else 1
            assert module["schema"] == f"prism.typed-core/{version}"
            if path.stem == "Map":
                assert version == 2
                tokens = [t for f in module["functions"] for t in f["tokens"]]
                assert {"Ctor", "Case", "Type", "Lam", "Force", "App"} <= set(tokens)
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
            "fn main() = println(match Some(1) of { Some(x) => x })",
            "fn main() = println(match Some(1) of { Some(x) => x + true, _ => 0 })",
            "fn id(x) = x\nfn main() = println(id(true) + 1)",
            "fn main() = println((\\(x) -> x + 1)(true))",
            "fn main() = println((\\(x) -> missing)(1))",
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
        for name, number in CASES.items():
            expected = f"{number}\n".encode()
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
            check_witnesses(name, json.loads(result.stdout), bridge, folder / "invalid")


def check_witnesses(name, module, bridge, out):
    def reject(candidate, reason=b"verification failed"):
        bad = subprocess.run([bridge, out], input=json.dumps(candidate).encode(),
                             capture_output=True)
        assert bad.returncode and reason in bad.stderr, (name, bad)
        assert not out.exists()

    if name == "Branch":
        wrong = deepcopy(module)
        tokens = wrong["functions"][0]["tokens"]
        tokens[tokens.index("Int")] = "Bool"
        reject(wrong)
        for function in module["functions"]:
            tokens = function["tokens"]
            for index, token in enumerate(tokens):
                if tokens[index - 2:index] == ["Int", "Int"] and type(token) is int:
                    tokens[index] = 1 << 62
        reject(module, b"boxed representation")
    elif name == "Map":
        tokens = module["functions"][-1]["tokens"]
        tokens[tokens.index("Ctor") + 2] += 1
        reject(module)
    elif name == "Identity":
        tokens = module["functions"][-1]["tokens"]
        start = tokens.index("Call")
        assert tokens[start + 3] == "Type"
        tokens[start + 4] = "Int"
        reject(module)
    elif name == "Capture":
        tokens = module["functions"][-1]["tokens"]
        index = tokens.index("Var", tokens.index("Lam"))
        tokens[index + 1] = "missing-local"
        reject(module)


if __name__ == "__main__":
    check_frontend()
    check_native(*sys.argv[1:])
