"""Exercise the read-only client against a small projection of a Rust store."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/store"
SNAPSHOT = FIXTURES / "snapshot.json"
NAMES = ["leaf", "caller", "even", "odd", "main", "effectful", "handled", "literals", "primitives"]


def shard(directory, digest):
    return f"{directory}/{digest[:2]}/{digest[2:]}"


def export(reference, work):
    def compile_source(label, text):
        base = work / label
        base.mkdir()
        root = base / "store"
        (base / "Graph.pr").write_text(text)
        env = dict(os.environ, PRISM_STORE="1", PRISM_STORE_PATH=str(root),
                   PRISM_COMPILER_CACHE="0")
        subprocess.run([reference, "Graph.pr", "-o", "graph"], env=env,
                       cwd=base, timeout=180, check=True)
        names = dict(line.split("\t") for line in
                     (root / "index/names").read_text().splitlines()[1:])
        return root, names

    source = (FIXTURES / "Graph.pr").read_text()
    root, names = compile_source("base", source)
    _, renamed = compile_source("rename", source.replace("leaf", "renamed").replace("current", "renamed_cell"))
    _, docs = compile_source("docs", source.replace("fn leaf", "-- | A leaf.\nfn leaf"))
    assert all(names[n] == docs[n] == renamed["renamed" if n == "leaf" else n] for n in NAMES)
    selected = {names[n] for n in NAMES}
    # The class method is a graph dependency with no public name.
    for row in (root / "index/deps").read_text().splitlines()[1:]:
        h, callers = row.split("\t")
        if set(callers.split()) & selected:
            selected.add(h)
    files = {"VERSION": (root / "VERSION").read_bytes()}
    for name in ("names", "deps", "canonical"):
        path = f"index/{name}"
        header, *rows = (root / path).read_text().splitlines()
        keys = {"names": NAMES, "deps": selected, "canonical": ["Eq\tFlag"]}[name]
        kept = [r for r in rows if r.rsplit("\t", 1)[0] in keys]
        files[path] = ("\n".join([header, *kept]) + "\n").encode()
    for h in selected:
        for directory in ("objects", "meta"):
            path = shard(directory, h)
            if (root / path).exists():
                files[path] = (root / path).read_bytes()
    SNAPSHOT.write_text(json.dumps({k: v.hex() if k.startswith("objects/") else v.decode()
                                    for k, v in files.items()}, indent=2, sort_keys=True) + "\n")


def restore(root):
    files = json.loads(SNAPSHOT.read_text())
    for key, value in files.items():
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bytes.fromhex(value) if key.startswith("objects/") else value.encode())
    return files


def exercise(image, root):
    exe = image / "bin/prism"
    files = restore(root)
    names = dict(row.split("\t") for row in files["index/names"].splitlines()[1:])
    deps = dict(row.split("\t") for row in files["index/deps"].splitlines()[1:])

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in root.rglob("*")}

    def query(*args, error=None):
        before = snapshot()
        r = subprocess.run([exe, "store", root, *args, "--json"], capture_output=True,
                           text=True, timeout=15)
        assert before == snapshot(), "store query wrote to the fixture"
        if error:
            assert r.returncode == 1 and error in r.stderr and not r.stdout, r
        else:
            assert not r.returncode, r
            return json.loads(r.stdout)

    for n, h in names.items():
        d = query(n)
        assert d["address"] == h and d["members"][d["target"]] == h
        assert d["dependants"] == deps.get(h, "").split()
        assert d["dependencies"] == sorted(k for k in deps if h in deps[k].split())
        assert not d["missing"]
        for dep in d["dependencies"]:
            assert query(dep)["address"] == dep
        if n in ("even", "odd"):
            assert d["members"] == [names["even"], names["odd"]]
    assert query("Flag", "--class", "Eq") == files["index/canonical"].split()[-1]
    assert query(names["leaf"]) == query("leaf")

    def corrupt(path, data, reason, name="leaf"):
        old = path.read_bytes()
        path.write_bytes(data)
        query(name, error=reason)
        path.write_bytes(old)

    leaf = root / shard("objects", names["leaf"])
    raw = leaf.read_bytes()
    # The fixture starts with the scheme, definition kind and address.
    group = raw.index(names["leaf"].encode()) + len(names["leaf"])
    first = group + 4
    assert raw[first:first + 5] == bytes([0, 0, 0, 11, 0])
    for at, byte, reason in [(0, 127, "scheme"), (group + 1, 1, "bounds"),
                             (first, 99, "unsupported"), (first + 4, 1, "child"),
                             (first + 6, 16, "semantic digest"), (-2, 65, "semantic digest")]:
        broken = bytearray(raw)
        broken[at] = byte
        corrupt(leaf, broken, reason)
    corrupt(leaf, raw[:-1], "truncated")
    corrupt(leaf, raw + b"x", "trailing")
    corrupt(leaf, b"\x80" * 20, "oversized")
    corrupt(root / "VERSION", b"future", "unknown store version")
    corrupt(root / "index/names", b"prism-store-names\tv1\nleaf\t../../x\n", "invalid name")
    corrupt(root / "index/deps", b"prism-store-deps\tv1\n", "reverse edge", "caller")
    corrupt(root / shard("meta", names["leaf"]), b"wrong", "metadata")
    leaf.unlink()
    query("leaf", error="missing cache entry")
    assert query("caller")["missing"] == [names["leaf"]]
    (root / "VERSION").unlink()
    query("leaf", error="incomplete store")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--export", type=Path, help="regenerate from this Rust compiler")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        if args.export:
            export(args.export.resolve(), Path(tmp))
        exercise(args.image.resolve(), Path(tmp) / "frozen")
    print("store identities, edges and read-only checks passed")
