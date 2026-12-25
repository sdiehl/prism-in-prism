"""Compare trusted programs across Core levels and both compilers' effect routes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from regression import PACKAGE, PRISM, executable_corpus

RUN = PRISM / "tests/cases/run"
FILES = {"fs": "prism_fs_case.txt", "fs_bytes": "prism_fs_bytes_case.bin"}
BAD = Path("tests/cases/run/bad_utf8.bin")
TRACE = Path(__file__).resolve().parents[1] / "tests/differential/traces/ResumeOrder.pr"
EXPECTED_EVENTS = b"enter\nleft\nbranch 2\nright\nbranch 1\ncleanup\n"
ROUTES = ("rust", "cells", "prism", "general")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def prepare(path, cwd):
    data = path.read_bytes()
    if path.stem in FILES:
        local = FILES[path.stem].encode()
        absolute = b"/tmp/" + local
        if data.count(absolute) != 1:
            raise ValueError("review filesystem fixture paths")
        data = data.replace(absolute, local)
    if b'"/tmp/' in data:
        raise ValueError("unisolated fixture")
    if path.stem == "read_bad_utf8":
        (cwd / BAD).parent.mkdir(parents=True)
        shutil.copyfile(PRISM / BAD, cwd / BAD)
    (cwd / "Input.pr").write_bytes(data)


def files(cwd):
    return {str(p.relative_to(cwd)): digest(p.read_bytes())
            for p in cwd.rglob("*") if p.is_file() and not p.is_symlink()}


def invoke(cwd, cmd, env):
    result = subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=90)
    if result.returncode:
        detail = result.stderr.decode(errors="replace")
        raise ValueError(f"{cmd} exited {result.returncode}: {detail[-1000:]}")
    return result.stdout


def trial(args, path, level, route, imports=()):
    with TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        prepare(path, cwd)
        for name in imports:
            shutil.copyfile(path.with_name(name), cwd / name)
        env = dict(PATH=os.environ["PATH"], LC_ALL="C", TZ="UTC", HOME=tmp, TMPDIR=tmp,
                   PRISM_COMPILER_CACHE="0")
        flags = ["Input.pr", f"-O{level}", "--backend-opt", "0"]
        collect = level == 1 and route in ("rust", "prism")
        if route in ("rust", "cells"):
            env["PRISM_EFFECT_ROUTE"] = "auto" if route == "rust" else "cells"
            cmd = [args.reference]
        else:
            cmd = [args.host, "build"]
            if route == "general":
                cmd.append("--general")
            if collect:
                cmd.append("--save-temps")
        invoke(cwd, [*cmd, *flags, "-o", "program"], env)
        if collect:
            ir = (invoke(cwd, [args.reference, "dump", "llvm", *flags], env)
                  if route == "rust" else (cwd / "program.ll").read_bytes())
            if b"define " not in ir:
                raise ValueError("empty LLVM module")
            (args.output / f"{path.stem}.{route}.ll").write_bytes(ir)
        before = files(cwd)
        status, out, err = invoke(cwd, [args.observer], env).decode().splitlines()
        after = files(cwd)
        if path == TRACE:
            events = (cwd / "events").read_bytes()
            if events != EXPECTED_EVENTS:
                raise ValueError(f"unexpected event trace {events!r}")
        return dict(events=events.hex() if path == TRACE else None, status=int(status), stdout=out, stderr=err,
                    files={k: after.get(k) for k in before.keys() | after.keys()
                           if before.get(k) != after.get(k)})


def case(args, path, imports=()):
    observations = {}
    for level in args.levels:
        for route in args.routes:
            try:
                observed = trial(args, path, level, route, imports)
            except (ValueError, subprocess.TimeoutExpired, OSError) as e:
                observed = {"blocked": str(e)}
            observations[f"{route}-{level}"] = observed
    failures = classify(observations)
    data = dict(source=digest(path.read_bytes()), observations=observations, failures=failures)
    data["llvm"] = {
        route: digest((args.output / f"{path.stem}.{route}.ll").read_bytes())
        for route in ("rust", "prism") if "status" in observations[f"{route}-1"]
    }
    if imports:
        data["imports"] = {n: digest(path.with_name(n).read_bytes()) for n in imports}
    (args.output / (path.stem + ".json")).write_text(json.dumps(data, sort_keys=True) + "\n")
    print(path.stem, failures or "agree", flush=True)
    return len(failures)


def checked_pair(directory, name):
    """Never measure stale LLVM after a failed or interrupted collection."""
    row = json.loads((directory / f"{name}.json").read_text())
    if row["failures"] or classify(row["observations"]):
        raise ValueError(f"{name}: failed observation")
    for side in ("rust", "prism"):
        if digest((directory / f"{name}.{side}.ll").read_bytes()) != row.get("llvm", {}).get(side):
            raise ValueError(f"{name}: missing or stale {side} LLVM digest")
    return row


def classify(observations):
    baseline = observations["rust-1"]
    return [key for key, value in observations.items()
            if "status" not in value or value != baseline]


LIB = """pub fn inc(x : Int) = x + 1
pub effect Step
  step(Int) : Int
"""


def render(names, twice, capture=False):
    # Reusing x is safe because the closure captures the first let before
    # the second is bound. The negative control changes the reference.
    first, arg, second, payload, resume, result = names
    captured = arg if capture else first
    call = f"{resume}({payload} + 1)"
    if twice:
        call += f" + {resume}({payload} + 2)"
    return f"""import Lib (inc, step, Step)
fn main() =
  let {first} = inc(2)
  let add = \\({arg} : Int) -> {captured} + {arg}
  let {second} = add({first} + 1)
  let answer =
    handle step({second}) with
      step({payload}) resume {resume} => {call}
      return {result} => {result}
  println(answer)
"""


def alpha_campaign(args):
    paths = []
    for mode in ("once", "twice"):
        for spelling, names in (("shadow", ("x", "n", "x", "x", "k", "x")),
                                ("fresh", ("first", "delta", "next", "input", "resume_it", "out")),
                                ("capture", ("x", "n", "x", "x", "k", "x"))):
            path = args.output / f"{mode}_{spelling}.pr"
            path.write_text(render(names, mode == "twice", spelling == "capture"))
            paths.append(path)
    (args.output / "Lib.pr").write_text(LIB)
    with ThreadPoolExecutor(args.jobs) as pool:
        failed = sum(pool.map(lambda path: case(args, path, ("Lib.pr",)), paths))
    if failed:
        raise SystemExit(f"{failed} route or level disagreements")
    for mode in ("once", "twice"):
        def baseline(spelling):
            data = json.loads((args.output / f"{mode}_{spelling}.json").read_text())
            return data["observations"]["rust-1"]
        original = baseline("shadow")
        if original != baseline("fresh") or original["stdout"] == baseline("capture")["stdout"]:
            raise SystemExit(f"{mode}: alpha law or capture control failed")
    print("2 alpha pairs and 2 capture controls agreed on all 12 configurations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("host", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--alpha", action="store_true")
    modes.add_argument("--pairs-only", action="store_true",
                       help="collect the two default-route O1 dumps for LLVM and RC audits")
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    for key in ("reference", "host", "output"):
        setattr(args, key, getattr(args, key).absolute())
    args.levels = (1,) if args.pairs_only else (1, 0, 2)
    args.routes = ("rust", "prism") if args.pairs_only else ROUTES
    args.output.mkdir(parents=True)
    args.observer = args.output / "observe"
    subprocess.run([args.reference, PACKAGE / "tools/Observe.pr", "-o", args.observer], check=True)
    if args.alpha:
        if args.names:
            parser.error("--alpha generates its own cases")
        return alpha_campaign(args)
    paths = [RUN / f"{name}.pr" for name in (*FILES, "read_bad_utf8")] + executable_corpus() + [TRACE]
    if args.names:
        paths = [p for p in paths if p.stem in args.names]
        if set(args.names) != {p.stem for p in paths}:
            parser.error("unknown case")
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda path: case(args, path), paths))
    failed = sum(results)
    total = len(paths) * len(args.routes) * len(args.levels)
    print(f"{len(paths)} programs, {total} trials, {failed} unexpected")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
