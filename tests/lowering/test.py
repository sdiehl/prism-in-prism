"""End-to-end native comparisons with independent effect lowering."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
import os
import re
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

TESTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TESTS.parent / "scripts"), str(TESTS / "backend"), str(TESTS / "differential"),
                str(TESTS.parent / "benches")]
from build import ROOT, RUST, DRIVER, FRONT, COMPILER, build
from runtime import CC, RUNTIME, libraries
from rc_audit import counters
import abi
import check_passes
import check as backend
import core
import native


def prepare():
    check_passes.check()
    abi.check()
    libraries()
    build()


def candidate(*args):
    p = subprocess.run([DRIVER, *args], capture_output=True, timeout=600, check=True,
                       env={**os.environ, "PRISM_FRONTEND": str(FRONT)})
    return p.stdout


def dump(phase, source, general):
    """One phase of a program, in the optimized or the general step convention."""
    return candidate(phase, *(["--general"] if general else []), "--lib", RUST / "lib", source)


def bodies(name, general):
    data = dump("lowered", core.fixture(name), general)
    return {f["name"]: f["body"] for f in json.loads(data)["core"]["fns"]}


def contains(node, key):
    if isinstance(node, dict):
        return key in node or any(contains(x, key) for x in node.values())
    return isinstance(node, list) and any(contains(x, key) for x in node)


def direct_resume(node):
    if isinstance(node, dict):
        if "Call" in node and node["Call"][0] == "$lower.resume":
            return node["Call"][1][0] != {"Var": "answer"}
        return any(direct_resume(x) for x in node.values())
    return isinstance(node, list) and any(direct_resume(x) for x in node)


def calls(node):
    if isinstance(node, dict):
        if "Call" in node:
            yield node["Call"][0]
        for child in node.values():
            yield from calls(child)
    elif isinstance(node, list):
        for child in node:
            yield from calls(child)


def callback_engagement():
    case = TESTS / "lowering/cases/Callbacks.pr"
    for general in (False, True):
        data = json.loads(dump("lowered", case, general))
        fs = {f["name"]: f["body"] for f in data["core"]["fns"]}
        for name in ("captured_read", "suspended"):
            if "Data.List.map" not in calls(fs[name]):
                raise RuntimeError(f"unsafe callback specialization in {name}")
        changed, = calls(fs["changed"])
        if "changing" not in calls(fs[changed]) or "Return" not in fs["changed"]:
            raise RuntimeError("recursive callback replacement lost its step boundary")
        arities = {f["name"]: len(f["params"]) for f in data["core"]["fns"]}
        for captures, name in enumerate(("closed", "captured", "from_pattern")):
            worker, = calls(fs[name])
            if worker == "Data.List.map" or worker not in calls(fs[worker]):
                raise RuntimeError(f"expected a recursive worker for {name}")
            target, = [n for n in calls(fs[worker]) if n != worker]
            if arities[target] != captures + 1 or arities[worker] != captures + 1:
                raise RuntimeError(f"unexpected capture count for {name}")
            result = fs[target]
            while "Binds" in result:
                result = result["Binds"][-1]
            if ("Prim" in result) == general:
                raise RuntimeError(f"unexpected calling convention for {name}")


def ordering_engagement():
    case = TESTS / "lowering/cases/MapOrder.pr"
    for general in (False, True):
        data = json.loads(dump("lowered", case, general))
        fs = {f["name"]: f["body"] for f in data["core"]["fns"]}
        lookup, = calls(fs["numbers"])
        insert, = calls(fs["insert"])
        if (lookup == "Data.Map.map_lookup" or list(calls(fs["texts"])) != [lookup]
                or lookup not in calls(fs[lookup]) or insert == "Data.Map.map_insert"
                or insert not in calls(fs[insert])):
            raise RuntimeError("missing payload-polymorphic recursive map workers")
        if ("Call" in fs["numbers"]) == general or "Return" not in fs["insert"]:
            raise RuntimeError("lookup or non-tail insert lost its calling convention")
        for name in ("integers", "descending"):
            if "Data.Map.map_lookup" not in calls(fs[name]):
                raise RuntimeError(f"unproved string comparison in {name}")


def engagement():
    ordering_engagement()
    callback_engagement()
    # A disabled optimization must not make differential comparisons vacuous.
    if (not direct_resume(bodies("Reader", False)["with_env"])
            or direct_resume(bodies("Reader", True)["with_env"])):
        raise RuntimeError("expected only the general convention to wrap the tail resume")
    if "Call" not in bodies("Identity", False)["main"]:
        raise RuntimeError("ordinary entry did not use a direct call")
    if "Call" in bodies("Identity", True)["main"]:
        raise RuntimeError("general lowering did not use the step convention")
    if contains(bodies("Choice", False), "RefNew") or not contains(bodies("Choice", True), "RefNew"):
        raise RuntimeError("unexpected abandonment guard for multishot choice")
    if not contains(bodies("Cleanup", False), "RefNew"):
        raise RuntimeError("lost abandonment guard around a finalizer")


def dense_dispatch(ir):
    """Every arity has its own interval, including on the general effect route."""
    tags = set()
    groups = 0
    for body in ir.split(b"define internal i64 @prismap_")[1:]:
        switch = body.split(b"\n}", 1)[0]
        cases = [int(n) for n in re.findall(rb"i64 (\d+), label %closure\.", switch)]
        if not cases:
            continue
        if sorted(cases) != list(range(min(cases), min(cases) + len(cases))):
            raise RuntimeError("non-contiguous closure tags")
        if tags.intersection(cases):
            raise RuntimeError("closure tags overlap across arities")
        tags.update(cases)
        groups += 1
    stores = re.findall(rb"call ptr @prism_alloc_closure[^\n]*\n[^\n]*\n  store i64 (\d+),", ir)
    if groups < 2 or sorted(map(int, stores)) != sorted(tags):
        raise RuntimeError("mixed-arity closure allocations disagree with dispatch")


def compile_ir(source, work, ir):
    if source.name == "DenseDispatch.pr":
        dense_dispatch(ir)
    if source.name == "DeepFresh.pr":
        symbol = b"@prismfn_ZslowerZddrive("
        body = ir.split(b"define i64 " + symbol, 1)[-1].split(b"\n}", 1)[0]
        hops = [line for line in body.splitlines() if symbol in line]
        if not hops or any(b"musttail call" not in line for line in hops):
            raise RuntimeError("effect driver lost guaranteed tail recursion")
    bc = work / "program.bc"
    backend.assemble(ir, bc)
    return bc


def reference_output(path, work, route):
    exe = work / route
    subprocess.run([COMPILER, path, "-o", exe], check=True, capture_output=True,
                   timeout=90, env={**os.environ, "PRISM_EFFECT_ROUTE": route})
    return backend.observe(exe)


def variants(source, work, general, matrix):
    if not matrix:
        yield "default", dump("llvm", source, general)
        return
    # Replay identical post-effect bytes. Only the ownership strategy varies.
    capture = work / "input.lowered"
    capture.write_bytes(dump("lowered", source, general))
    for mode in ("conservative", "borrow", "reuse"):
        p = subprocess.run([DRIVER, "--ownership", mode, "emit", capture],
                           capture_output=True, timeout=300,
                           env={**os.environ, "PRISM_CHECK_LEAKS": "1"})
        if p.returncode or p.stderr != backend.LEAKS:
            raise RuntimeError(f"{mode} emission failed: {p.stderr[-500:]!r}")
        yield mode, p.stdout


def rc_counts(work, path, ir, expected):
    bc = compile_ir(path, work, ir)
    exe = work / "rc"
    backend.link(RUNTIME, bc, exe, "-O0")
    run = subprocess.run([exe], capture_output=True, input=b"", check=True, timeout=10,
                         env={**os.environ, "PRISM_CHECK_LEAKS": "1", "PRISM_RC_STATS": "1"})
    err, counts = counters(run.stderr)
    if err != backend.LEAKS:
        raise RuntimeError(f"{path.name}: {err!r}")
    if expected != (run.stdout, b"", run.returncode):
        raise RuntimeError(f"{path.name}: arithmetic result changed")
    return counts


def rc_engagement(work):
    # Check before Clang can remove operations. The same arithmetic ABI
    # must carry both immediate integers and promoted, shared heap values.
    for name in ("accum", "int_boundary"):
        path = RUST / "tests/cases/run" / f"{name}.pr"
        counts = rc_counts(work, path, dump("llvm", path, False), reference_output(path, work, "auto"))
        if name == "accum" and counts["calls"]:
            raise RuntimeError(f"immediate arithmetic reached runtime RC: {counts}")
        if name == "int_boundary" and not counts["cells"]:
            raise RuntimeError("promoted integers bypassed runtime RC")

    path = TESTS / "lowering/cases/ArithmeticLoans.pr"
    expected = reference_output(path, work, "auto")
    cells = {mode: rc_counts(work, path, ir, expected)["cells"]
             for mode, ir in variants(path, work, False, True)}
    if not all(0 < cells[mode] < cells["conservative"] for mode in ("borrow", "reuse")):
        raise RuntimeError(f"expected fewer heap operations on aliased arithmetic: {cells}")


def ownership_engagement(work):
    # The handler fixture has no pure spine reader. Require an actual RC
    # reduction in a shared-input program, independent of the driver layout.
    cases = TESTS / "lowering/cases"
    reads = dict(variants(cases / "ReadTwice.pr", work, False, True))
    retain = b"call void @prism_rc_inc.word("
    if reads["borrow"].count(retain) >= reads["conservative"].count(retain):
        raise RuntimeError("borrowing did not remove retains on the shared input")
    ir = dict(variants(cases / "BoxedChoice.pr", work, False, True))
    recycle = b"call i64 @prism_reuse_token("
    driver = ir["reuse"].split(b"define i64 @prismfn_ZslowerZddrive(", 1)[1].split(b"\n}", 1)[0]
    if recycle not in driver:
        raise RuntimeError("no saved frame reuses its instruction")
    if recycle in ir["borrow"] or recycle not in ir["reuse"]:
        raise RuntimeError("expected constructor recycling only in reuse mode")


def check(path, runtime, levels, conventions, matrix):
    try:
        with TemporaryDirectory() as folder:
            work = Path(folder)
            expected = reference_output(path, work, "auto")
            fallback = reference_output(path, work, "cells")
            if fallback != expected:
                raise RuntimeError(f"auto {expected!r}, cells {fallback!r}")
            if expected[2]:
                raise RuntimeError(f"reference failed {expected}")
            for general in conventions:
                for mode, ir in variants(path, work, general, matrix):
                    bc = compile_ir(path, work, ir)
                    for level in levels:
                        exe = work / "program"
                        backend.link(runtime, bc, exe, level)
                        result = backend.observe(exe)
                        if result != expected:
                            name = "general" if general else "optimized"
                            raise RuntimeError(f"{mode} {name} {level} expected {expected!r}, got {result!r}")
    except subprocess.CalledProcessError as error:
        return f"FAIL {path.name} {error.stderr[-500:]!r}"
    except Exception as error:
        return f"FAIL {path.name} {error}"
    return f"PASS {path.name}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--suite", action="store_true")
    parser.add_argument("--ownership-matrix", action="store_true",
                        help="compare all ownership conventions on each captured program")
    parser.add_argument("--native", type=Path)
    parser.add_argument("-j", type=int, default=4)
    parser.add_argument("sources", nargs="*", type=Path)
    opts = parser.parse_args()
    if opts.build:
        prepare()
    runtime = RUNTIME
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        paths = [p.resolve() for p in opts.sources]
        if opts.native:
            if len(paths) != 1:
                parser.error("--native requires one source")
            candidate("build", paths[0], RUST / "lib", runtime, opts.native.resolve(), CC, "-O2")
            return
        if not paths:
            paths = [core.fixture(n) for n in core.CASES]
            paths += sorted((TESTS / "lowering/cases").glob("*.pr"))
            if opts.suite:
                paths += [RUST / "tests/cases/run" / f"{name}.pr" for name in (
                    "cleanup_outer_abort", "cleanup_parameter", "cleanup_parameter_once",
                    "deep_effect_recursion", "eff_closure_arg", "eff_eta_thunk",
                    "eff_fn_list", "eff_fuse", "eff_pending_arg",
                    "eff_poly_fn_arg", "eff_poly_handler_install", "eff_row_forward",
                    "eff_row_unwitnessed", "eff_two_handlers", "forward",
                    "handler_arms_answer_apart", "handler_funval", "handler_implicit_return",
                    "handler_partial_forward", "local_mono_multishot", "local_mono_state_rest",
                    "mask", "multishot_thunk_param", "named_handlers",
                    "sequence_with_handler", "shared_answer", "thunk_effect_absorb",
                    "trmc_under_multishot", "var_basic", "var_effects",
                    "var_in_handler", "var_interp", "var_string",
                    "var_under_handlers", "while_state", "with_handler",
                )]
                paths += [ROOT / "fixtures/link" / f"{n}.pr" for n in core.LINKED]
                paths += list(core.effect_modules(work))
                paths += [c.path for c in native.order_cases(work)]
        conventions = [True, False] if opts.suite else [False]
        if opts.ownership_matrix:
            ownership_engagement(work)
            rc_engagement(work)
        if opts.suite:
            engagement()
        passed = 0
        with ThreadPoolExecutor(opts.j) as pool:
            for line in pool.map(lambda p: check(p, runtime, ["-O0", "-O2"], conventions, opts.ownership_matrix), paths):
                print(line, flush=True)
                passed += line.startswith("PASS")
        print(f"{passed}/{len(paths)} matched")
        if passed != len(paths):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
