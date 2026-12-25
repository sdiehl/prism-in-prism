"""Build just the C libraries, without invoking Cargo or the Rust compiler."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import OUT
import seed

RUNTIME = OUT / "runtime-libs"
CC = os.environ.get("PRISM_CC", "clang")


def libraries(dest=RUNTIME):
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        root = work / "runtime"
        seed.sources("runtime", root)

        def archive(name, units, flags):
            def compile_unit(source):
                obj = work / (source.stem + ".o")
                subprocess.run([CC, "-O2", "-ffp-contract=off", *flags,
                                "-c", source, "-o", obj], check=True)
                return obj

            with ThreadPoolExecutor(4) as pool:
                objects = list(pool.map(compile_unit, sorted(units)))
            lib = work / name
            subprocess.run([shutil.which("llvm-ar") or "ar", "rcs", lib, *objects], check=True)
            lib.replace(dest / name)

        archive("libprism_rt.a", root.glob("prism_*.c"), ["-I", root])
        archive("libprism_libm.a", (root / "libm").glob("*.c"),
                ["-include", root / "prism_libm_rename.h"])


if __name__ == "__main__":
    libraries()
