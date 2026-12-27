"""Move an offline installation between two real images and recover the old one."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import shutil
import subprocess
import sys


def exercise(previous, successor, work):
    tools = work / "tools"
    tools.mkdir()
    for name in ("clang", "ld", "as", "xcrun", "dsymutil", "ar", "llvm-ar"):
        if path := shutil.which(name):
            (tools / name).symlink_to(path)
    env = dict(HOME=str(work), TMPDIR=str(work), PATH=str(tools), LC_ALL="C", TZ="UTC")
    active = work / "current"
    old, new = work / "previous", work / "successor"
    for src, dest in ((previous, old), (successor, new)):
        shutil.copytree(src, dest)
    source = work / "Main.pr"
    source.write_text("fn main() = println(42)\n")

    def promote(image):
        link = work / ".candidate"
        link.symlink_to(image.name)
        link.replace(active)

    def run(*args, fail=False):
        result = subprocess.run([active / "bin/prism", *args], env=env, cwd=work,
                                capture_output=True, timeout=180)
        if not (0 < result.returncode < 126 if fail else result.returncode == 0):
            raise AssertionError((args, result.returncode, result.stderr[-500:]))
        return result.stdout

    def smoke(image):
        promote(image)
        assert active.resolve() == image
        assert run("--version") == subprocess.check_output([image / "bin/prism", "--version"], env=env)
        exe = work / "probe"
        exe.unlink(missing_ok=True)
        run("build", source.name, "-o", exe.name)
        assert subprocess.check_output([exe], cwd=work, env=env) == b"42\n"
        return hashlib.sha256((image / "bin/compiler").read_bytes()).hexdigest()

    original = smoke(old)
    current = smoke(new)
    report = json.loads(run("bootstrap", "check", source.name, "--against", old, "--json"))
    assert report["ok"] and "matching inferred declarations" in report["checked"]
    frontend = new / "bin/frontend"
    backup = frontend.with_suffix(".backup")
    frontend.rename(backup)
    run("check", "--no-cache", source.name, fail=True)
    assert smoke(old) == original
    backup.rename(frontend)
    assert smoke(new) == current
    print("offline install, upgrade, interrupted image recovery and rollback passed")


if __name__ == "__main__":
    with TemporaryDirectory() as scratch:
        exercise(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(scratch).resolve())
