"""Keep the reference compiler outside the executable's runtime environment."""

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

binary = Path("target/prism-in-prism").resolve()


def reference(phase, path):
    return json.loads(subprocess.check_output([sys.argv[1], "dump", phase, path]))


def run(*args):
    with tempfile.TemporaryDirectory() as empty:
        return subprocess.run([binary, *args], cwd=empty, env={"PATH": empty},
                              text=True, capture_output=True)


fixtures = Path("tests")
for path in [*sorted((fixtures / "positive").glob("*.pr")), *sorted(Path("src").glob("*.pr"))]:
    result = run(path.resolve())
    if result.returncode or json.loads(result.stdout) != reference("surface-syntax", path):
        sys.exit(f"{path}: surface syntax mismatch {result.stderr}")
    print(f"{path}: surface syntax matches")

for name, expected in [("lex_error", "E7003"), ("parse_error", "E7100")]:
    path = (fixtures / "negative" / f"{name}.pr.in").resolve()
    first = reference("syntax-diagnostics", path)["diagnostics"][0]
    result = run(path)
    diagnostic = f"{path}: {expected} at byte {first['span'][0]}\n"
    if (first["code"] != expected or result.returncode != 1 or result.stdout
            or result.stderr != diagnostic):
        sys.exit(f"{path}: expected {diagnostic!r}, got {result!r}")
    print(f"{path.name}: rejection matches")

if run().returncode != 1 or run("missing.pr").returncode != 1:
    sys.exit("expected failure for missing argument or file")


# These first-order fixtures have no callback or explicit row parameter.
# Rust hides the fresh latent tail that the solver keeps for instantiation.
def compare_function(file, name):
    path = fixtures / "positive" / file
    types = subprocess.check_output([sys.argv[1], "dump", "types", path], text=True)
    expected, = [line for line in types.splitlines() if line.startswith(name + " : ")]
    result = run("infer", path.resolve())
    actual = re.sub(r" \| r[0-9]+\}$", "}", result.stdout.rstrip("\n")).removesuffix(" ! {}")
    if result.returncode or actual != expected:
        sys.exit(f"{path}: expected {expected!r}, got {result!r}")
    print(f"{path}: first-order type and effects match")


compare_function("double.pr", "double")
compare_function("ask.pr", "read")

bad = fixtures / "negative/type_error.pr.in"
oracle = subprocess.run([sys.argv[1], "check", bad], text=True, capture_output=True)
result = run("infer", bad.resolve())
if (not oracle.returncode or "E1022" not in oracle.stderr or result.returncode != 1
        or result.stdout or "wrong: Solve.Mismatch" not in result.stderr):
    sys.exit(f"{bad}: expected a type mismatch, got {result!r}")
print(f"{bad.name}: type rejection matches")

result = run("infer", Path("src/Main.pr").resolve())
if result.returncode != 1 or result.stdout or "expected closed functions" not in result.stderr:
    sys.exit("inference silently accepted imports")
