"""Hold every code generator to the same observations on the core fixtures.

Each fixture is built once per route by an installed toolchain and run with no
input. The routes must agree on the exit code and on both output streams. A
route is a name and the flags that select it, so a new code generator joins
the comparison by adding one entry.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures/core"
HOST = ROOT / "target/standalone/bin/prism"
# The first route is the reference the others are compared with.
ROUTES = {"llvm": [], "native": ["--backend", "native"]}
BUILD_SECONDS = 300
RUN_SECONDS = 60
WORKERS = 4
TAIL = 400


def observe(host, source, route, flags, work):
    """Build one fixture on one route and return what running it shows."""
    binary = work / f"{source.stem}.{route}"
    built = subprocess.run([host, "build", *flags, source, "-o", binary], cwd=work,
                           capture_output=True, text=True, errors="replace",
                           timeout=BUILD_SECONDS)
    if built.returncode != 0:
        return "build failed", (built.stdout + built.stderr)[-TAIL:]
    ran = subprocess.run([binary], cwd=work, stdin=subprocess.DEVNULL,
                         capture_output=True, timeout=RUN_SECONDS)
    return "ran", (ran.returncode, ran.stdout, ran.stderr)


def compare(host, source, work):
    """Return the complaints about one fixture, none when the routes agree."""
    seen = {}
    for route, flags in ROUTES.items():
        try:
            seen[route] = observe(host, source, route, flags, work)
        except subprocess.TimeoutExpired as late:
            seen[route] = ("timed out", str(late.cmd[0]))
    reference, *others = ROUTES
    problems = [f"{source.name}: {route} {state}: {detail}"
                for route, (state, detail) in seen.items() if state != "ran"]
    if problems:
        return problems
    return [f"{source.name}: {route} differs from {reference}: "
            f"{seen[route][1]!r} against {seen[reference][1]!r}"[:TAIL]
            for route in others if seen[route] != seen[reference]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path, nargs="?", default=HOST,
                        help="installed prism, as made by just standalone")
    parser.add_argument("cases", nargs="*", help="fixture names, all when omitted")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        print("skipped: the native route targets arm64 macOS only")
        return 0
    host = args.host.resolve()
    if not host.is_file():
        raise SystemExit(f"no toolchain at {host}: run just standalone")
    sources = sorted(FIXTURES.glob("*.pr"))
    if args.cases:
        wanted = set(args.cases)
        missing = wanted - {source.stem for source in sources}
        if missing:
            raise SystemExit(f"unknown fixtures: {', '.join(sorted(missing))}")
        sources = [source for source in sources if source.stem in wanted]
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(WORKERS) as pool:
        work = Path(tmp)
        results = list(pool.map(lambda source: compare(host, source, work), sources))
    problems = [problem for result in results for problem in result]
    for problem in problems:
        print(problem, file=sys.stderr)
    agreed = sum(not result for result in results)
    print(f"{agreed} of {len(sources)} fixtures agree across {', '.join(ROUTES)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
