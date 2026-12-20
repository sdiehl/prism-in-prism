"""Keep the reference compiler outside the executable's runtime environment."""

import json
from pathlib import Path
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
for path in [fixtures / "positive/double.pr", *sorted(Path("src").glob("*.pr"))]:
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
