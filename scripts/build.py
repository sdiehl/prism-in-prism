"""Build the frontend and the native driver with the reference compiler."""
from pathlib import Path
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
RUST = ROOT.parent / "prism"
OUT = ROOT / "target/native"
DRIVER = OUT / "driver"
FRONT = ROOT / "target/prism-in-prism"
COMPILER = Path(os.environ.get("PRISM", RUST / "target/release/prism")).resolve()


def stage(src):
    """Lay the LLVM printer of the checkout beside the compiler sources."""
    shutil.copytree(ROOT / "src", src)
    shutil.copytree(RUST / "packages/llvm/src", src, dirs_exist_ok=True)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT) as folder:
        src = Path(folder) / "src"
        stage(src)
        units = [("Driver.pr", DRIVER), ("Main.pr", FRONT)]
        for source, output in units:
            subprocess.run([COMPILER, src / source, "-o", Path(folder) / output.name],
                           cwd=OUT, env={**os.environ, "PRISM_SCC_BACKEND": "1"}, check=True)
        # Keep the previous matching pair intact if either compilation fails.
        for _, output in units:
            (Path(folder) / output.name).replace(output)


if __name__ == "__main__":
    build()
