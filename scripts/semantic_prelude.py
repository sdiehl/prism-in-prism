"""Render the pinned ambient namespace. Pass the stdout of semantic_prelude.rs on stdin."""
import hashlib
import json
import sys
from pathlib import Path

rows = sys.stdin.read().splitlines()
assert rows and not any(row.startswith("def main\t") for row in rows)
quoted = json.dumps("\n".join(sorted(rows)), ensure_ascii=False).replace("{", "\\{").replace("}", "\\}")
Path("src/Semantic/Prelude.pr").write_text(
    "-- | Implicit namespace and checked signatures from the pinned library.\n"
    "-- Regenerate with scripts/semantic_prelude.rs and scripts/semantic_prelude.py.\n"
    f"pub let implicit_rows =\n  {quoted}\n"
)

lib = Path(sys.argv[1])
modules = "Char Foldable List Map Maybe Monad Result Set String".split()
inputs = [("Data." + m, lib / "std/Data" / (m + ".pr")) for m in modules]
inputs.append(("prelude", lib / "prelude.pr"))
manifest = "".join(k + ":" + hashlib.sha256(p.read_bytes()).hexdigest() for k, p in inputs)
pin = hashlib.sha256(manifest.encode()).hexdigest()
Path("src/Semantic/Pin.pr").write_text(
    "-- | Pin the prelude and its transitive source modules together.\n"
    f'pub let library_pin =\n  "{pin}"\n'
)
