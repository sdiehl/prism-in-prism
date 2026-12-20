# prism-in-prism

The Prism compiler written in Prism. The first executable reads one Prism source
file and emits its surface syntax as JSON. It uses the Prism standard library
for lexing, layout, parsing and encoding. Resolution and inference are still
    ahead. The Rust compiler remains the production compiler and test reference.

## Build

Use Prism 0.32.0, its native toolchain and just. The build looks for the
compiler in `PRISM`, then `target/prism-0.32.0`, then `prism` on PATH.

```sh
just build
target/prism-in-prism tests/fixtures/double.pr
```

The executable needs only the source file. A syntax error prints its code and
zero-based byte offset to stderr and exits with status 1.

## Compare

Run `just test` with Python 3. The tests run the executable in an empty
directory with an empty search path, then invoke the Rust reference separately.
They compare the complete JSON values for the fixture and the compiler's own
source, plus the first diagnostic code and offset for two invalid files.
