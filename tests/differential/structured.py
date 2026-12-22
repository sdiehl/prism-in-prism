"""Compare independent source inference with the checked Rust declarations."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from accounting import inventory

ROOT = Path(__file__).resolve().parents[2]
RUST = ROOT.parent / "prism"
BINARY = ROOT / "target/prism-in-prism"
ORACLE = ROOT / "target/scheme-oracle"


def build_oracle():
    # Cargo supplies the actual artifact paths, including target overrides.
    output = subprocess.check_output(
        ["cargo", "build", "--locked", "--lib", "--no-default-features", "--release",
         "--message-format=json"], cwd=RUST, text=True)
    artifacts = [json.loads(line) for line in output.splitlines()]
    files = [Path(f) for a in artifacts if a["reason"] == "compiler-artifact"
             for f in a["filenames"]]
    deps = sorted({f.parent for f in files})
    library, = [f for f in files if f.name == "libprism.rlib"]
    subprocess.run(["rustc", "--edition=2021", "-O", "--extern", f"prism={library}",
                    *(f"-Ldependency={d}" for d in deps),
                    Path(__file__).resolve().with_name("schemes.rs"), "-o", ORACLE],
                   cwd=RUST, check=True)


def compare(path):
    lib = RUST / "lib"
    with TemporaryDirectory() as empty:
        packets = subprocess.check_output(
            [BINARY, "schemes", "--lib", lib, path.resolve()], cwd=empty,
            env={"PATH": empty}, text=True)

    def reference(phase, source):
        return json.loads(subprocess.check_output([sys.argv[1], "dump", phase, source]))

    expected = Counter()
    inventory(path, lib, reference, expected)
    actual = Counter(line.partition("\t")[0] for line in packets.splitlines())
    if expected != actual:
        sys.exit(f"{path}: missing {expected - actual}, unexpected {actual - expected}")
    subprocess.run([ORACLE, path], input=packets, text=True, check=True)
    return dict(line.split("\t") for line in packets.splitlines())


def check_comparator():
    path = Path("fixtures/modules/Schemes.pr")
    records = compare(path)

    def test(name, packet, agrees):
        line = f"{name}\t{json.dumps(packet)}\n"
        result = subprocess.run([ORACLE, path], input=line, capture_output=True, text=True)
        if result.returncode != int(not agrees) or (not agrees and name not in result.stderr):
            raise AssertionError(result)

    name = "Schemes.same_first"
    packet = json.loads(records[name])
    packet[0].reverse()
    test(name, packet, True)
    body, goal = packet[2]["Tuple"]
    # Move the exact same predicate to a different quantified variable.
    goal["Con"][1][0] = body["Fun"][0][-1]
    test(name, packet, False)
    name = "Schemes.separate"
    packet = json.loads(records[name])
    function = packet[2]["Tuple"][0]["Fun"]
    # Keep both callback rows, but forward the other callback's tail.
    function[2] = function[0][1]["Fun"][2]
    test(name, packet, False)


def check_diagnostics():
    for path in Path("tests/negative").glob("*type_error.pr.in"):
        expected = subprocess.check_output([ORACLE, path, "--diagnostic"], text=True).strip()
        with TemporaryDirectory() as empty:
            result = subprocess.run([BINARY, "infer", "--lib", RUST / "lib", path.resolve()],
                                    cwd=empty, env={"PATH": empty}, text=True, capture_output=True)
        if result.returncode != 1 or result.stdout or not result.stderr.rstrip().endswith(expected):
            sys.exit(f"{path}: expected {expected!r}, got {result!r}")
        print(f"{path}: {expected}")


if __name__ == "__main__":
    build_oracle()
    check_comparator()
    check_diagnostics()
    for entry in ["src/CoreWire.pr", "src/Main.pr"]:
        compare(Path(entry))
