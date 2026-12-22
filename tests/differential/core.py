"""Run the independent frontend with only sources available, then link its output."""

from copy import deepcopy
import json
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
RUST = ROOT.parent / "prism"
FRONTEND = ROOT / "target/prism-in-prism"


EFFECTS = {
    "Masked": "1\n42", "VisitState": 42,
    "Poly": 42, "Ask": 42, "Abort": 42, "Branches": 21, "Cell": 42, "Choice": 42, "Cleanup": 0,
    "Fresh": 42, "Install": "1\n2\n42", "Once": 42, "Reader": 42,
}
MODULES = {"LibraryFresh": 42, "LibraryWriter": 42, "LibraryState": 42, "RefusalMain": 42}
LINKED = {
    "BigInt": 4611686018427387904, "Scalars": 18446744073709551615, "Storage": 42, "Widen": 42, "Loop": 42,
    "Names": 42, "Instances": 42, "RenderList": '[(1, "a\\n"), (3, "λ")]',
    "Callbacks": 42, "Folds": 42, "Lists": 42, "Layouts": 42, "JsonFields": 42,
    "SyntaxTypes": 42, "EffectMap": "20\n20\n42",
}
CASES = {
    "Guard": "1\n2\n42", "NestedVisit": "1\n4\n5\n48", "Rose": 42,
    "Visit": "10\n30\n42", "LeafVisit": 42,
    **EFFECTS, "Interp": "value 42", "ManyTags": 42,
    "Adder": 42, "Boxed": 42, "Branch": 45, "Capture": 23, "Compose": 42,
    "Arithmetic": 42, "Derived": 22, "Dictionaries": 35, "Instance": 42,
    "Render": "Score { points = 42, live = true }",
    "Manual": 42, "Point": 23, "Products": 42, "Main": 42,
    "Factorial": 720, "Generic": 40, "Identity": 17, "List": 25,
    "Local": 31, "Map": 6, "Maybe": 13, "Result": 110, "Tree": 42,
}


def fixture(name):
    directory = "coremodules" if name == "Main" else "core"
    return ROOT / "fixtures" / directory / f"{name}.pr"


def effect_modules(folder):
    # Exercise the actual compiler module without maintaining a fixture copy.
    copyfile(ROOT / "src/Refusal.pr", folder / "Refusal.pr")
    for name in MODULES:
        path = folder / f"{name}.pr"
        copyfile(ROOT / "fixtures/effects" / path.name, path)
        yield path


def emit(path, empty):
    return subprocess.run([FRONTEND, "core", "--lib", RUST / "lib", path.resolve()],
                          env={"PATH": str(empty)}, cwd=empty, capture_output=True)


def check_frontend():
    with TemporaryDirectory() as tmp:
        empty = Path(tmp)
        paths = sorted((ROOT / "fixtures/core").glob("*.pr"))
        paths.append(fixture("Main"))
        assert {path.stem for path in paths} == CASES.keys()
        for path in paths:
            result = emit(path, empty)
            assert result.returncode == 0, result.stderr
            assert result.stdout == emit(path, empty).stdout, path
            module = json.loads(result.stdout)
            version = 3 if path.stem in EFFECTS else 2 if "declarations" in module else 1
            assert module["schema"] == f"prism.typed-core/{version}"
            if version == 3:
                tokens = {t for f in module["functions"] for t in f["tokens"]}
                assert {"Do", "Handle"} <= tokens, path
            if path.stem == "Poly":
                functions = {f["tokens"][0]: f["tokens"] for f in module["functions"]}
                assert all("Row" in functions[n] for n in ("apply", "again", "main"))
            if path.stem == "ManyTags":
                methods = {f["tokens"][0]: f["tokens"] for f in module["functions"]}
                for method, patterns in [("Eq", 60), ("Ord", 90)]:
                    tokens = methods[f"$derive.{method}.Many"]
                    assert tokens.count("Ctor") == patterns
                    assert tokens.count("Wild") == 30
            if path.stem == "Map":
                assert version == 2
                tokens = [t for f in module["functions"] for t in f["tokens"]]
                assert {"Ctor", "Case", "Type", "Lam", "Force", "App"} <= set(tokens)
            for function in module["functions"]:
                lo, hi = function["span"]
                name = function["tokens"][0]
                owner = path
                if path.stem == "Main" and "." in name:
                    owner = path.with_name(name.partition(".")[0] + ".pr")
                assert 0 <= lo < hi <= owner.stat().st_size
                source = owner.read_bytes()[lo:hi]
                if name.startswith("$derive."):
                    assert b"deriving" in source
                else:
                    assert name.split(".")[-1].encode() in source
            if path.stem == "Main":
                names = {f["tokens"][0] for f in module["functions"]}
                assert {"RightSide.Pair", "LeftSide.Pair"} <= set(module["declarations"])
                assert {"RightSide.helper", "LeftSide.helper"} <= names
            if path.stem == "Dictionaries":
                tokens = module["functions"][0]["tokens"]
                assert "Force" in tokens and "App" in tokens
            report = subprocess.run(
                [FRONTEND, "core-coverage", "--lib", RUST / "lib", path],
                env={"PATH": str(empty)}, cwd=empty, capture_output=True, text=True, check=True,
            )
            rows = [line.split("\t") for line in report.stdout.splitlines()]
            assert rows and all(row[1] == "elaborated" for row in rows), (path, rows)
            if path.stem == "Main":
                assert len(rows) == 5
        for path in effect_modules(empty):
            result = emit(path, empty)
            assert result.returncode == 0, (path, result.stderr)
            assert json.loads(result.stdout)["schema"] == "prism.typed-core/3"
        for name in LINKED:
            path = ROOT / "fixtures/link" / f"{name}.pr"
            result = emit(path, empty)
            assert result.returncode == 0, (path, result.stderr)
            module = json.loads(result.stdout)
            names = {f["tokens"][0] for f in module["functions"]}
            if name == "Widen":
                # The pure lambda must use the effectful callback ABI even
                # when optimization can inline the consumer in this fixture.
                tokens = next(f["tokens"] for f in module["functions"]
                              if f["tokens"][0] == "test_callback")
                lam = tokens.index("Lam")
                assert tokens[lam - 5:lam] == ["Extend", "Ask", 0, "Empty", "Empty"]
            if name == "Instances":
                assert {"$derive.Eq.Option", "$derive.Eq.List", "$prelude.$instance.eqPair.eq",
                        "$prelude.$instance.ordTriple.cmp"} <= names
                assert "$derive.Show.Option" not in names
            if name == "Names":
                assert {"Data.Name.$instance.eqBinder.eq", "Data.Name.$instance.eqName.eq",
                        "Data.Name.$instance.ordBinder.cmp", "Data.Name.$instance.ordName.cmp"} <= names
            if name == "SyntaxTypes":
                assert {"Syntax.Ast.Ty", "Syntax.Ast.CField", "Syntax.Ast.Row"} <= set(module["declarations"])
                assert "Syntax.Ast.Expr" not in module["declarations"]
            if name == "Layouts":
                assert {"Syntax.Ast.Sp", "Syntax.Source.Span"} <= set(module["declarations"])
                assert "Syntax.Source.span_len" in names
            if name == "EffectMap":
                assert "Data.List.map" in names
            if name == "Folds":
                assert {"Data.List.foldl", "Data.Foldable.any", "Data.Foldable.length"} <= names
            if name == "Lists":
                assert {"Data.List.map", "Data.List.filter", "Data.List.foldl"} <= names
            report = subprocess.check_output(
                [FRONTEND, "core-coverage", "--lib", RUST / "lib", path], text=True,
            )
            assert all("\telaborated" in row for row in report.splitlines()), report
            pairs = {"Layouts", "JsonFields", "SyntaxTypes", "EffectMap", "Instances", "Names", "Loop"}
            expected = 3 if name == "Widen" else 2 if name in pairs else 1
            assert len(report.splitlines()) == expected, report
        path = empty / "Unsupported.pr"
        path.write_text("type Tree = Tip | Fork(Tree, Tree) deriving (Plate)\nfn main() = println(1)\n")
        bad = emit(path, empty)
        assert bad.returncode and not bad.stdout and b"unsupported derive Plate" in bad.stderr, bad
        # The linked Foldable implementation is specialized for List.
        path = empty / "NonList.pr"
        path.write_text("import Data.Foldable (length)\nfn main() = println(length(Some(1)))\n")
        bad = emit(path, empty)
        assert bad.returncode and not bad.stdout and b"inconsistent function instantiation" in bad.stderr
        partial = empty / "Partial.pr"
        partial.write_text("fn ok() = 1\nfn bad() = 1i64\n")
        report = subprocess.check_output(
            [FRONTEND, "core-coverage", "--lib", RUST / "lib", partial], text=True,
        )
        assert "Partial.ok\telaborated" in report and "Partial.bad\trefused\t" in report, report
        for source in [
            "type Token = Token(Int)\n"
            "instance left : Eq(Token)\n  fn eq(x, y) = true\n"
            "instance right : Eq(Token)\n  fn eq(x, y) = false\n"
            "fn main() = println(if Token(1) == Token(2) then 42 else 0)",
            "type Opaque = Opaque\nfn main() = println(if [Opaque] == [Opaque] then 1 else 0)",
            "fn main() = println(missing)",
            "fn main() = println(1 + true)",
            "fn main() = println((1, 2))",
            "fn main() = println(show(1) + 2)",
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
        modules = {p.stem: p for p in effect_modules(folder)}
        modules.update({n: ROOT / "fixtures/link" / f"{n}.pr" for n in LINKED})
        for name, value in {**CASES, **MODULES, **LINKED}.items():
            expected = f"{value}\n".encode()
            path = modules.get(name, fixture(name))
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
    elif name == "Poly":
        tokens = next(f["tokens"] for f in module["functions"] if f["tokens"][0] == "again")
        i = tokens.index("Row", tokens.index("Call"))
        assert tokens[i + 1] == "Var"
        tokens[i + 2] = "unbound-row"
        reject(module)
    elif name == "Ask":
        declaration = module["declarations"]
        declaration[declaration.index("Int")] = "Bool"
        reject(module)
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
