"""Shard native test modules and check the successor reports every declared case."""
import argparse
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

DECLARATION = re.compile(r"^[ \t]*(?:pub\s+)?test\s+fn\s+([^\s(]+)", re.MULTILINE)


def inventory():
    for root in (Path("src"), Path("tests")):
        for path in sorted(root.rglob("*.pr")):
            cases = DECLARATION.findall(path.read_text())
            if cases:
                yield path, Counter(cases)


def run(driver, shard, total):
    if not 1 <= shard <= total:
        raise ValueError("expected a one-based shard within the matrix")
    modules = list(inventory())[shard - 1::total]
    if not modules:
        raise ValueError("empty test shard")
    failed = []
    for path, expected in modules:
        print(f"::group::{path}", flush=True)
        result = subprocess.run([driver, "test", path, "--backend-opt", "0"],
                                stdout=subprocess.PIPE, text=True)
        print(result.stdout, end="")
        prefix = f"ok {path} "
        actual = Counter(line[len(prefix):] for line in result.stdout.splitlines()
                         if line.startswith(prefix))
        if result.returncode or actual != expected:
            print(f"{path}: exit {result.returncode}, missing {expected - actual}, "
                  f"unexpected {actual - expected}", file=sys.stderr)
            failed.append(path)
        print("::endgroup::", flush=True)
    if failed:
        raise SystemExit("Failed modules: " + ", ".join(map(str, failed)))
    print(f"Passed {sum(sum(c.values()) for _, c in modules)} tests in {len(modules)} modules")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("driver", type=Path)
    parser.add_argument("shard", type=int)
    parser.add_argument("total", type=int)
    args = parser.parse_args()
    run(args.driver.resolve(strict=True), args.shard, args.total)
