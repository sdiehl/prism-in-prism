# prism-in-prism

A Prism compiler written in Prism. Rust builds the executable and serves as
the reference for differential tests.

## Build

Check out Prism's `v0.34.0` branch at `../prism`. With just and the native
toolchain installed, run

```sh
just build
target/prism-in-prism tests/positive/double.pr
target/prism-in-prism infer tests/positive/ask.pr
```

The build compiles the sibling checkout in release mode. Its version remains
0.33.0 until the release bump. Set `PRISM` to an explicit compiler binary to
skip that build. The compiler version in surface JSON comes from stage zero.
We compile the entry file directly while package builds fail to read back
the inferred callback row of `Solve.run_tc`.

The default command prints surface JSON. Syntax errors report a code and
zero-based byte offset. Experimental `infer` reads closed functions and local
effects from source. It prints solver schemes, including implicit row tails.
It cannot yet check imports or the entire compiler. The separate checker
workbench still accepts Rust-prepared inputs.

## Compare

`just test` runs Prism tests and Python 3 comparisons. The executable runs
in an empty directory with an empty search path. The harness invokes Rust
separately to compare surface trees for the compiler sources, syntax errors,
first-order types and effects, and a type error.
