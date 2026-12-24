"""Assemble a relocatable, offline Prism toolchain using the stage-zero compiler."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import COMPILER, ROOT, RUST
from runtime import libraries


def assemble(prefix):
    if prefix.exists():
        raise SystemExit(f"choose a new installation directory: {prefix}")
    prefix.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=prefix.parent) as tmp:
        work = Path(tmp)
        src = ROOT / "src"
        image = work / "image"
        tools = image / "bin"
        tools.mkdir(parents=True)
        shutil.copy2(ROOT / "scripts/prism", tools / "prism")
        shutil.copytree(RUST / "lib", image / "lib")
        shutil.copytree(RUST / "packages/llvm/src", image / "lib/packages")
        shutil.copy2(src / "Stage0.pr", image / "lib/packages")
        for name in ("MultiMap", "Worklist", "Index"):
            adapter = src / "Data" / f"{name}.pr"
            if adapter.exists() and not (image / "lib/std/Data" / adapter.name).exists():
                dest = image / "lib/packages/Data"
                dest.mkdir(exist_ok=True)
                shutil.copy2(adapter, dest)
        if not (image / "lib/std/Syntax/Format.pr").exists():
            shutil.copytree(src / "Syntax", image / "lib/packages/Syntax")
        libraries(image / "runtime")
        env = dict(os.environ, PRISM_SCC_BACKEND="1")
        for entry, name in (("Main", "frontend"), ("Compiler", "compiler")):
            subprocess.run([COMPILER, src / f"{entry}.pr", "-o", work / name],
                           cwd=work, env=env, check=True)
            (work / name).rename(tools / name)
        image.rename(prefix)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    args = parser.parse_args()
    assemble(args.prefix.resolve())
