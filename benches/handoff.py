"""Compare the two worker responses and isolate transfer using a frozen reply."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic


def measure(path, env, *cmd):
    start = monotonic()
    with path.open("wb") as out, path.with_suffix(".log").open("wb") as log:
        with subprocess.Popen(cmd, env=env, stdout=out, stderr=log) as child:
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
    elapsed = monotonic() - start
    stderr = path.with_suffix(".log").read_text()
    if child.returncode or "prism: 0 cells leaked\n" not in stderr:
        raise RuntimeError(f"{cmd} failed: {stderr[-700:]}")
    with path.open("rb") as out:
        digest = hashlib.file_digest(out, "sha256").hexdigest()
    return dict(seconds=elapsed, cpu=usage.ru_utime + usage.ru_stime,
                rss_bytes=usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024),
                allocated_bytes=int(re.search(r"prism: (\d+) cell bytes allocated", stderr)[1]),
                output_bytes=path.stat().st_size, sha256=digest)


def trial(prefix, source, work):
    frontend = prefix / "bin/frontend"
    cli = prefix / "bin/prism"
    env = dict(os.environ, PRISM_HOME=str(prefix), PRISM_FRONTEND=str(frontend),
               PRISM_LIB=str(prefix / "lib"), PRISM_CHECK_LEAKS="1", PRISM_ALLOC_STATS="1")
    results = {}
    for kind in ("native", "lowered"):
        results[kind] = measure(work / kind, env, frontend, kind, "--lib", prefix / "lib", source)
    if (work / "native").read_bytes().partition(b"\n")[2] != (work / "lowered").read_bytes():
        raise RuntimeError("lowered artifact changed")
    replay = work / "replay"
    replay.write_text('#!/bin/sh\nexec cat "$REPLY_FILE"\n')
    replay.chmod(0o755)
    frozen = dict(env, PRISM_FRONTEND=str(replay), REPLY_FILE=str(work / "lowered"))
    results["replay_copy"] = measure(work / "copy", frozen, cli, "dump", "lowered", source)
    if results["replay_copy"]["sha256"] != results["lowered"]["sha256"]:
        raise RuntimeError("transfer changed the document")
    results["replay_emit"] = measure(work / "ir", frozen, cli, "dump", "llvm", source)
    results["full_emit"] = measure(work / "full", env, cli, "dump", "llvm", source)
    if results["replay_emit"]["sha256"] != results["full_emit"]["sha256"]:
        raise RuntimeError("LLVM mismatch")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        print(json.dumps(trial(args.prefix.resolve(), args.source.resolve(), Path(tmp)), indent=2))
