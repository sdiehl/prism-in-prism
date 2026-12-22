<p align="center">
  <img src="assets/prism-in-prism.png" alt="prism-in-prism" width="180" height="180">
</p>

<h1 align="center">prism-in-prism</h1>

A [Prism](https://github.com/sdiehl/prism) compiler written in Prism.
The frontend parses, resolves and typechecks its own source. It emits Typed
Core for a small subset of Prism. The Rust backend builds native executables.

## Build

Check out [Prism](https://github.com/sdiehl/prism) alongside this repository
at `../prism`. With `just` and Prism's native build tools installed, run
these commands from the root of `prism-in-prism`.

```sh
just build
just test
```

By default, both commands build the Rust compiler from `../prism`. To use
an installed compiler, set `export PRISM="$(command -v prism)"` first.
Tests also require Python 3.

Run `just benchmark incremental 1` after building to time a clean build,
a repeat build and three edits in a temporary copy. The benchmark compares
the rebuilt binaries with clean builds.

## Usage

```sh
# Print the syntax tree as JSON
target/prism-in-prism tests/positive/double.pr

# Infer types and effects for the entry module
target/prism-in-prism infer src/Lexer.pr

# Parse a module and its dependencies, then print their type schemes
target/prism-in-prism parse src/Main.pr
target/prism-in-prism schemes src/Main.pr > target/schemes.tsv

# List built-in names and signatures
target/prism-in-prism --primitives

# Check the compiler and its dependencies
target/prism-in-prism coverage src/Main.pr > target/main.tsv
target/prism-in-prism coverage src/CoreWire.pr > target/core.tsv
```

The module commands read the standard library from `../prism/lib`.
Pass `--lib DIR` before the filename to use another library tree.
`coverage` exits with status 1 if any body is skipped or rejected, or
if a module has errors.

## Native compilation

With the development checkout of Prism, run

```sh
just native fixtures/core/Factorial.pr target/factorial
target/factorial  # 720
just native fixtures/coremodules/Main.pr target/modules
target/modules    # 42
just native fixtures/effects/LibraryState.pr target/state
target/state      # 42
target/prism-in-prism core-coverage src/Main.pr > target/elaboration.tsv
just core-test
```

Use `target/prism-in-prism core FILE.pr` to inspect the JSON sent to Rust.
The native subset includes project imports, recursive data types, records,
tuples, guarded matches, polymorphism, closures and class dictionaries.
It also supports local variables, effect operations and full handlers,
including multiple resumptions, cleanup and effect-polymorphic callbacks.
Derived Traverse visits immediate children in field order. The linker
follows imported data layouts and library calls, including list-specialized
folds. Partial handlers, resumable operations with their own type parameters
and derived Plate methods are still unsupported.
Rust verifies the module before optimization and linking.

`core-coverage` reports each project function that elaborates in isolation
and the first reason for each refusal. A callee can still fail separately.
Use `just native` to check the whole program.

## Bootstrap

- **Stage 0** is the Rust compiler. It builds stage 1 and serves as the
  reference for tests.
- **Stage 1** is the compiler in this repository. It can typecheck itself.
  Its Typed Core subset cannot yet compile the frontend itself.
- **Stage 2** will be a native compiler built by stage 1 from the same source.
- **Stage 3** will repeat the build with stage 2. The goal is byte-for-byte
  identical stage 2 and stage 3 binaries on the same target.
