<p align="center">
  <img src="assets/prism-in-prism.png" alt="prism-in-prism" width="180" height="180">
</p>

<h1 align="center">prism-in-prism</h1>

<p align="center">A Prism compiler written in Prism.</p>

Rust builds the executable and serves as the reference for differential tests.

## Build

Check out Prism's `v0.34.0` branch at `../prism`. With just and the native
toolchain installed, run

```sh
just build
target/prism-in-prism tests/positive/double.pr
target/prism-in-prism infer src/Lexer.pr
```

The build compiles the sibling checkout in release mode. Its version remains
0.33.0 until the release bump. Set `PRISM` to an explicit compiler binary to
skip that build. The compiler version in surface JSON comes from stage zero.
We compile the entry file directly while package builds fail to read back
the inferred callback row of `Solve.run_tc`.

The default command prints surface JSON. Syntax errors report a code and
zero-based byte offset.

`infer` reads the entry file and its imports from source. Local module paths
start beside the entry file. Pass `infer --lib DIR FILE` to select a library
tree containing `prelude.pr` and `std/`. The default is `../prism/lib`.

The frontend resolves lexical bindings, lowers helpers and pipes, and infers
mutually recursive functions across modules. It prints the entry module's
schemes with implicit row tails. It resolves derived instances against the
defining module's types and checks field constraints for data classes.
Handwritten methods are checked against the class signature with the
instance context in scope.
The separate comparison workbench still accepts Rust-prepared inputs.

`target/prism-in-prism --primitives` lists the built-in names and value
signatures declared in `src/Primitives.pr`. The frontend parses these itself.
The checker installs `fail` separately as an effect operation.

## Inference coverage

```sh
target/prism-in-prism coverage src/Main.pr > target/coverage.tsv
```

`coverage` accepts the same `--lib` option as `infer`. It visits the entry
file, transitive imports and prelude. Each function, constant and instance
method has a byte offset and a checked, rejected or skipped result. Headers
are listed separately. The final tables count direct missing bindings,
reasons and per-module results. A failed dependency can affect many callers.

The command exits 1 on any rejection, skip or module error. A load or parse
failure stops the run before a complete inventory is available. Run it on
`src/CoreWire.pr` too for the Core modules outside Main's import graph.
CI requires both graphs to pass with every body checked.

## Compare

CI runs `just test` against the latest stable GitHub release of
`sdiehl/prism`. It verifies the compiler checksum and version and reads
the library sources from the same tag.

`just test` runs Prism tests and Python 3 comparisons. The executable runs
in an empty directory with an empty search path. The harness invokes Rust
separately to compare the primitive interface, surface trees, syntax
errors, first-order types and effects, and rejection of invalid projects.
