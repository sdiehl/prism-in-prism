"""Measure how much of the Rust checkout's library and programs the frontend accepts.

Without `--write` the measure is a check: every entry must keep the status and
the reasons the table records for it, and nothing may differ, crash or time out.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
RUST = ROOT.parent / "prism"
FRONTEND = ROOT / "target/prism-in-prism"
TABLE = Path(__file__).with_name("corpus.tsv")
DEADLINE_SECONDS = 60
COLUMNS = ["entry", "sets", "status", "checked", "rejected", "skipped", "errors",
           "elaborated", "refused", "reasons"]
# An entry is excluded when the reference compiler rejects the file on its own,
# unchecked when the frontend cannot type every declaration, refused when it
# types the entry but cannot emit a module the backend accepts. A program whose
# native build prints what the reference build prints is matched, any other
# built program differs. An entry stays elaborated when there is nothing to
# compare: a library module, or a program the reference cannot run unattended.
STATUSES = ["matched", "elaborated", "differs", "refused", "unchecked", "deadline", "crashed",
            "excluded"]
# No table can excuse these.
FAILURES = {"differs", "deadline", "crashed"}
# Reasons that differ only in the name, type or offset they mention count as one.
CLASSES = [
    "unbound name", "missing binding", "missing module", "unknown type or effect",
    "unknown class in deriving", "unknown operation", "unsupported dictionary",
    "unsupported instance", "unsupported Core expression", "unsupported Core operator",
    "Core result mismatch",
]
MODAL = re.compile(r"@ (noescape|once|portable)")
INVALID = "invalid Core in "
CALL = "unsupported Core call to "
TYPE = "unsupported Core type "


def labels(manifest):
    lines = (RUST / "tests" / manifest).read_text().splitlines()
    return [line.split("\t")[0] for line in lines if line and not line.startswith("#")]


def sources(folder):
    return sorted(str(path.relative_to(RUST)) for path in (RUST / folder).rglob("*.pr"))


def classify(reason):
    if "Solve.Mismatch" in reason:
        return "type mismatch"
    if reason.startswith(INVALID):
        return INVALID + reason.split()[4].split("(")[0].removeprefix("Core.")
    if reason.startswith(CALL):
        target = reason.removeprefix(CALL)
        return CALL + ("a module function" if "." in target else "a primitive or method")
    if reason.startswith(TYPE):
        shape = reason.removeprefix(TYPE)
        if MODAL.search(shape):
            return TYPE + "with a modality"
        if shape.startswith("{"):
            return TYPE + "record row"
        return TYPE + ("constructor variable" if re.match(r"a\d+\(", shape) else "other")
    for prefix in CLASSES:
        if reason.startswith(prefix):
            return prefix
    return re.sub(r"\d+", "N", reason)


def run(command, folder, env=None, stdin=None):
    env = env or {"PATH": str(folder), "HOME": str(folder)}
    try:
        done = subprocess.run(command, cwd=folder, env=env, input=stdin, capture_output=True,
                              text=True, errors="replace", timeout=DEADLINE_SECONDS)
    except subprocess.TimeoutExpired:
        return "deadline", "", ""
    return ("crashed" if done.returncode < 0 else done.returncode), done.stdout, done.stderr


def compare(path, tools, folder):
    """Build the entry through both compilers and compare what the programs print."""
    compiler, bridge = tools
    folder.mkdir()
    code, module, err = run([FRONTEND, "core", "--lib", RUST / "lib", path], folder)
    if code != 0:
        return code if isinstance(code, str) else "refused", classify(last_line(err))
    code, _, err = run([bridge, folder / "native"], folder, os.environ, module)
    if code != 0:
        return "refused", "backend rejects the module: " + re.sub(r"\d+", "N", last_line(err))
    if run([compiler, path, "-o", folder / "reference"], folder, os.environ)[0] != 0:
        return "elaborated", "no reference build"
    expected = run([folder / "reference"], folder, stdin="")[:2]
    if expected[0] == "deadline":
        return "elaborated", "reference run exceeds the deadline"
    same = run([folder / "native"], folder, stdin="")[:2] == expected
    return ("matched", None) if same else ("differs", "output differs from the reference")


def last_line(text):
    return text.strip().splitlines()[-1].split(": ", 1)[-1] if text.strip() else "no output"


def measure(entry, tools, folder):
    compiler = tools[0]
    path = RUST / entry
    row = dict.fromkeys(COLUMNS[3:9], 0)
    reasons = Counter()
    names = Counter()
    if run([compiler, "check", path], folder)[0] != 0:
        return {**row, "status": "excluded", "reasons": reasons, "names": names}
    code, out, err = run([FRONTEND, "coverage", "--lib", RUST / "lib", path], folder)
    status = code if isinstance(code, str) else "elaborated"
    details = out.split("\n\n")[0].splitlines()[1:]
    for verdict, reason in (line.split("\t")[3:] for line in details):
        if verdict in {"checked", "rejected", "skipped"}:
            row[verdict] += 1
        if verdict == "error":
            row["errors"] += 1
        if verdict == "skipped" and ": " in reason:
            # The frontend names the syntax it does not type yet before the colon.
            reasons["skipped " + reason.split(": ")[0]] += 1
        elif verdict in {"rejected", "skipped", "error"}:
            reasons[classify(reason)] += 1
            if reason.startswith("unbound name "):
                names[reason.split()[-1]] += 1
    if status == "elaborated" and (code or not details):
        status = "unchecked"
        if not reasons:
            reasons[classify(last_line(err))] += 1
    if status == "elaborated":
        code, out, err = run([FRONTEND, "core-coverage", "--lib", RUST / "lib", path], folder)
        program = False
        for name, verdict, *reason in (line.split("\t") for line in out.splitlines()):
            row[verdict] += 1
            program = program or name.endswith(".main")
            if reason:
                reasons[classify(reason[0])] += 1
        if code != 0:
            status = code if isinstance(code, str) else "refused"
            reasons[classify(last_line(err))] += 1
        elif row["refused"]:
            status = "refused"
        elif program:
            status, reason = compare(path, tools, folder / re.sub(r"\W", "_", entry))
            if reason:
                reasons[reason] += 1
    return {**row, "status": status, "reasons": reasons, "names": names}


def tally(title, counter, limit=None):
    print(f"\n{title}")
    for key, count in counter.most_common(limit):
        print(f"{count:6}  {key}")


def recorded():
    """The status and reasons the table holds for each entry."""
    rows = [dict(zip(COLUMNS, line.split("\t"))) for line in TABLE.read_text().splitlines()[1:]]
    return {row["entry"]: (row["status"], row["reasons"]) for row in rows}


def drift(rows):
    """Every way the measure departs from the table, one line apiece."""
    listed = recorded()
    found = []
    for entry, row in rows.items():
        now = (row["status"], row["reasons"])
        if row["status"] in FAILURES:
            found.append(f"{entry}: {row['status']} ({row['reasons']})")
        elif entry not in listed:
            found.append(f"{entry}: not in the table, measured {now}")
        elif listed[entry] != now:
            found.append(f"{entry}: the table has {listed[entry]}, measured {now}")
    found += [f"{entry}: no longer measured, delete its row" for entry in listed if entry not in rows]
    return found


def main():
    tools = [Path(arg).resolve() for arg in sys.argv[1:3]]
    write = "--write" in sys.argv[3:]
    sets = {"lib": sources("lib"), "examples": sources("examples"),
            "sentinel": labels("sentinel_corpus.txt"), "corpus": labels("cost_manifest.txt")}
    entries = sorted({entry for members in sets.values() for entry in members})
    with TemporaryDirectory() as temp, ThreadPoolExecutor(max((os.cpu_count() or 2) // 2, 1)) as pool:
        rows = dict(zip(entries, pool.map(lambda e: measure(e, tools, Path(temp)), entries)))
        # A program that prints what its host scheduled can differ under the
        # pool's load. A difference counts once it survives a run on its own.
        alone = Path(temp) / "alone"
        alone.mkdir()
        for entry in [e for e, row in rows.items() if row["status"] == "differs"]:
            rows[entry] = measure(entry, tools, alone)
    blocked = Counter(reason for row in rows.values() for reason in row["reasons"])
    lines = ["\t".join(COLUMNS)]
    for entry, row in rows.items():
        row["entry"] = entry
        row["sets"] = ",".join(name for name, members in sets.items() if entry in members)
        row["reasons"] = "; ".join(f"{reason} x{count}"
                                   for reason, count in sorted(row["reasons"].items()))
        lines.append("\t".join(str(row[column]) for column in COLUMNS))
    if write:
        TABLE.write_text("\n".join(lines) + "\n")

    print("set\tentries\t" + "\t".join(STATUSES))
    for name, members in {**sets, "all": entries}.items():
        counts = Counter(rows[entry]["status"] for entry in members)
        print(f"{name}\t{len(members)}\t" + "\t".join(str(counts[status]) for status in STATUSES))
    # Count entries, not occurrences: one library gap repeats in every importer.
    tally("entries blocked, by reason", blocked)
    tally("unbound names, by entries", Counter(n for row in rows.values() for n in row["names"]), 20)
    found = drift(rows)
    if found:
        sys.exit("\n".join(["", *found]))


if __name__ == "__main__":
    main()
