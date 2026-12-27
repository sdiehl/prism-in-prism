"""Build just the C libraries, without invoking Cargo or the Rust compiler."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import OUT, ROOT
import seed

RUNTIME = OUT / "runtime-libs"
CC = os.environ.get("PRISM_CC", "clang")


def libraries(dest=RUNTIME, *, source=None):
    shim = None
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        root = work / "runtime"
        if source is None:
            seed.sources("runtime", root)
        else:
            shutil.copytree(source, root)
            shim = seed.adapt_runtime(root)

        def archive(name, units, flags, shared=()):
            def compile_unit(source):
                obj = work / (source.stem + ".o")
                subprocess.run([CC, "-O2", "-ffp-contract=off", *flags,
                                "-c", source, "-o", obj], check=True)
                return obj

            with ThreadPoolExecutor(4) as pool:
                objects = list(pool.map(compile_unit, sorted(units)))
            lib = work / name
            subprocess.run([shutil.which("llvm-ar") or "ar", "rcs", lib, *objects, *shared], check=True)
            lib.replace(dest / name)
            return objects

        shutil.copyfile(ROOT / "src/Runtime/prism_mobile.c", root / "prism_mobile.c")
        editor = seed.editor_sources()
        units = [*root.glob("prism_*.c"), ROOT / "src/Runtime/prism_terminal.c",
                 editor / "linenoise.c"]
        objects = archive("libprism_rt.a", units, ["-I", root, "-I", editor])
        # A separate link surface keeps unsupported capabilities unresolved.
        # New host units require an explicit review before joining this list.
        replay = dest / "replay"
        replay.mkdir(exist_ok=True)
        shared = {"prism_" + name for name in (
            "arena", "array", "buffer", "effect", "int", "kont", "libm",
            "mem", "simd", "sort", "string", "tbuf")}
        archive("replay.a", [ROOT / "src/Runtime/replay.c", root / "prism_float.c"],
                ["-I", root, "-Dprism_print_float=live_print_float"],
                [obj for obj in objects if obj.stem in shared])
        (dest / "replay.a").replace(replay / "libprism_rt.a")
        shutil.copyfile(editor / "LICENSE", dest / "LICENSE.linenoise")
        archive("libprism_libm.a", (root / "libm").glob("*.c"),
                ["-include", root / "prism_libm_rename.h"])
        shutil.copyfile(dest / "libprism_libm.a", replay / "libprism_libm.a")
    (dest / seed.WASM_RUNTIME).write_bytes(seed.wasm_runtime())
    for loader in (ROOT / "src/Runtime/wasm").glob("*.mjs"):
        shutil.copy2(loader, dest)
    return shim


def install_tools(image, source, env):
    """Install the POSIX store adapter and build the REPL with the new compiler."""
    lock = Path(source).parent / "prism.lock"
    shutil.copyfile(lock if lock.exists() else ROOT / "prism.lock", image / "lib/compiler.lock")
    subprocess.run([CC, "-Os", ROOT / "src/Runtime/store_host.c",
                    "-o", image / "bin/store-host"], check=True)
    terminal = ROOT / "terminal"
    shutil.copytree(terminal / "System", image / "lib/packages/System", dirs_exist_ok=True)
    with TemporaryDirectory(dir=image.parent) as tmp:
        project = Path(tmp)
        shutil.copytree(source, project / "src")
        shutil.copyfile(terminal / "Interactive.pr", project / "src/Interactive.pr")
        # Keep the temporary sources out of any enclosing development package.
        shutil.copyfile(terminal / "prism.pr", project / "prism.pr")
        tools = image / "bin"
        clean = {k: v for k, v in env.items() if k not in
                 ("PRISM_FRONTEND", "PRISM_HOME", "PRISM_LIB", "PRISM_RUNTIME")}
        subprocess.run([tools / "prism", "build", "src/Interactive.pr",
                        "--backend-opt", "z", "-o", tools / "repl"],
                       cwd=project, env=clean, check=True)


if __name__ == "__main__":
    libraries()
