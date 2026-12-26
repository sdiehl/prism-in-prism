"""Check that the native backend reproduces the compiler byte for byte.

The working tree is copied first and everything is built from the copy, so
edits made while the check runs cannot make two generations disagree. The
stage-zero compiler assembles a toolchain from the copy. That toolchain builds
both tools through the native backend, the result builds them again, and the
objects and executables of the two generations must be identical.
"""

import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
TOOLS = (("Main", "frontend"), ("Compiler", "compiler"))
SKIPPED = shutil.ignore_patterns(".git", "target", "__pycache__")
DIGEST_WIDTH = 16


def toolchain(tree, prefix):
    """Assemble the first toolchain from the copied tree with stage zero."""
    subprocess.run([sys.executable, tree / "scripts/distribution.py", prefix],
                   cwd=tree, check=True)


def generation(prefix, tree, out):
    """Build both tools natively and keep each object beside its executable."""
    out.mkdir()
    for entry, name in TOOLS:
        subprocess.run([prefix / "bin/prism", "build", "--backend", "native",
                        "--save-temps", f"src/{entry}.pr", "-o", out / name],
                       cwd=tree, check=True)


def successor(prefix, built, target):
    """Copy a toolchain and replace its tools with freshly built ones."""
    shutil.copytree(prefix, target)
    for _, name in TOOLS:
        shutil.copy2(built / name, target / "bin" / name)


def check(work):
    tree = work / "tree"
    shutil.copytree(ROOT, tree, ignore=SKIPPED)
    toolchain(tree, work / "stage1")
    generation(work / "stage1", tree, work / "first")
    successor(work / "stage1", work / "first", work / "stage2")
    generation(work / "stage2", tree, work / "second")
    same = True
    for _, name in TOOLS:
        for artifact in (f"{name}.o", name):
            first = (work / "first" / artifact).read_bytes()
            second = (work / "second" / artifact).read_bytes()
            verdict = "identical" if first == second else "DIFFERENT"
            same = same and first == second
            print(f"{artifact}: {verdict} "
                  f"{hashlib.sha256(first).hexdigest()[:DIGEST_WIDTH]} "
                  f"{hashlib.sha256(second).hexdigest()[:DIGEST_WIDTH]}")
    return same


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=Path,
                        help="a new directory to leave the copy and both generations in")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        print("skipped: the native route targets arm64 macOS only")
        return 0
    if "PRISM" not in os.environ:
        raise SystemExit("set PRISM to the stage-zero compiler")
    if args.keep:
        work = args.keep.resolve()
        work.mkdir(parents=True)
        same = check(work)
    else:
        with TemporaryDirectory() as tmp:
            same = check(Path(tmp))
    print("fixed point" if same else "the generations differ")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
