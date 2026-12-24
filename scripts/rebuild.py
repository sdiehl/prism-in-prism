"""Measure clean stage-three rebuilds from a native or installed stage2 directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
from statistics import median
import subprocess
from tempfile import mkdtemp
from threading import Event, Thread
from time import monotonic

from frozen_stage import copy_inputs, inputs, packaged, seat
from native_bootstrap import CC, OUT, PHASES, UNITS, compare, environment, link_tools, run_stage

COUNTERS = {"allocated_bytes": "cell bytes allocated", "cells": "cells allocated",
            "rc_inc": "rc increments", "rc_dec": "rc decrements"}


def counters(path):
    lines = path.read_text()
    if lines.count("prism: 0 cells leaked") != 1:
        raise ValueError(f"missing clean leak report in {path}")
    rows = {}
    for key, label in COUNTERS.items():
        matches = re.findall(r"^prism: (\d+) " + label + "$", lines, re.M)
        if len(matches) != 1:
            raise ValueError(f"{path}: expected one {label} counter, found {len(matches)}")
        rows[key] = int(matches[0])
    return rows


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def tree_digest(root):
    if root.is_file():
        return digest(root)
    files = [(str(p.relative_to(root)), str(p.readlink()) if p.is_symlink() else digest(p))
             for p in sorted(root.rglob("*")) if p.is_symlink() or p.is_file()]
    return hashlib.sha256(json.dumps(files).encode()).hexdigest()


def worker_counts(work, name):
    # Config evaluation can invoke the frontend once per package. Keep every
    # process separate so a second invocation cannot overwrite the first.
    logs = sorted(work.glob(f"{name}.worker.*"))
    calls = [{"mode": log.name.split(".")[2], "log": log.name, **counters(log)} for log in logs]
    if len([c for c in calls if c["mode"] == "native"]) != 1:
        raise ValueError(f"expected one native frontend invocation for {name}")
    if (work / "prism.pr").is_file() and not any(c["mode"] == "config" for c in calls):
        raise ValueError("package configuration was not evaluated")
    return calls, {key: sum(c[key] for c in calls) for key in COUNTERS}


def observe(work, name, expected, stop, times):
    # Use the same monotonic clock as wait4 timing. Filesystem timestamps can
    # jump relative to it during sleep. Sample only the next outstanding file.
    for suffix, phase in PHASES[1:3]:
        path = work / (name + suffix)
        while not stop.is_set():
            if path.exists() and path.stat().st_size >= expected["outputs"][phase]["bytes"]:
                times.append(monotonic())
                break
            stop.wait(0.02)


def measure(work, env, cc, opt, name, source, expected, installed):
    env["WORKER_LOG"] = str(work / (name + ".worker"))
    stop = Event()
    times = []
    observer = Thread(target=observe, args=(work, name, expected, stop, times))
    observer.start()
    try:
        start = monotonic()
        record = run_stage(work, name, source, env, cc, opt, installed=installed)
    finally:
        stop.set()
        observer.join()
    compare(expected, record, name)
    # Sub-sample phases share a boundary. Never include output hashing in clang.
    end = start + record["seconds"]
    lowered, ir = [min(t, end) for t in (times + [end, end])[:2]]
    front, emit, link = lowered - start, ir - lowered, end - ir
    calls, worker = worker_counts(work, name)
    record.update(frontend_and_transfer_s=front, emit_and_write_s=emit, clang_s=link,
                  worker=worker, worker_calls=calls, driver=counters(work / (name + ".log")))
    return record


def trial(stage, work, tools, cc, opt, expected):
    work = copy_inputs(stage, work)
    (work / "bin").mkdir()
    for name in UNITS:
        shutil.copy2(stage / name, work / "bin" / name)
    wrapper = work / "bin/profile"
    wrapper.write_text('#!/bin/sh\nset -C\nexec bin/frontend "$@" 2>"$WORKER_LOG.$1.$$"\n')
    wrapper.chmod(0o755)
    env = environment(work, tools)
    env.update(PRISM_FRONTEND=str(wrapper), PRISM_ALLOC_STATS="1", PRISM_RC_STATS="1", PRISM_CHECK_LEAKS="1")
    records = {}
    installed = (stage / "lib/packages").is_dir()
    for name, source in UNITS.items():
        if name == "compiler" and installed:
            source = "src/Compiler.pr"
        records[name] = measure(work, env, cc, opt, name, source, expected[name], installed)
    totals = {key: sum(r[role][key] for r in records.values() for role in ("worker", "driver"))
              for key in COUNTERS}
    for key in ("seconds", "cpu_seconds", "frontend_and_transfer_s", "emit_and_write_s", "clang_s"):
        totals[key] = round(sum(r[key] for r in records.values()), 3)
    totals["max_rss_bytes"] = max(r["max_rss_bytes"] for r in records.values())
    return {"units": records, "total": totals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage2", type=Path)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--opt", choices=["0", "2"], default="0")
    args = parser.parse_args()
    stage = seat(args.stage2)
    cc = shutil.which(CC)
    if args.runs < 1 or not cc:
        parser.error("need a positive run count and a C compiler")
    cc = os.path.abspath(cc)
    opt = "-O" + args.opt
    expected = {name: {"outputs": {phase: {"sha256": digest(stage / (name + suffix)),
                                          "bytes": (stage / (name + suffix)).stat().st_size}
                                   for suffix, phase in PHASES}} for name in UNITS}
    OUT.mkdir(parents=True, exist_ok=True)
    # Without a manifest, a trial under target/ could inherit the live project.
    run = Path(mkdtemp(prefix="rebuild-", dir=OUT if packaged(stage) else None)).resolve()
    root, paths = inputs(stage)
    print(run, flush=True)
    tools = link_tools(run)
    report = {"stage2": str(stage), "host": platform.platform(), "machine": platform.machine(),
              "cc": cc, "version": subprocess.check_output([cc, "--version"], text=True),
              "opt": opt, "expected": expected, "runs": [],
              "inputs": {str(p.relative_to(root)): tree_digest(p) for p in paths}}
    for i in range(args.runs):
        row = trial(stage, run / f"run-{i + 1}", tools, cc, opt, expected)
        report["runs"].append(row)
        report["median"] = {key: median(r["total"][key] for r in report["runs"])
                            for key in row["total"]}
        (run / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print("median", report["median"], flush=True)


if __name__ == "__main__":
    main()
