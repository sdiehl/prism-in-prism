<p align="center">
  <img src="assets/prism-in-prism.png" alt="prism-in-prism" width="180" height="180">
</p>

<h1 align="center">prism-in-prism</h1>

A [Prism](https://github.com/sdiehl/prism) compiler written in Prism.
It rebuilds itself to a native fixed point: stages 2 and 3 agree byte
for byte from Typed Core to the linked executable (macOS arm64, clang
`-O0`). The Rust compiler is stage 0 and remains the reference.

## Build and run

Check out Prism v0.35.0 (Eggnog) at `../prism`. Install Prism’s native
build tools, `just` and Python 3.

```sh
just build
target/prism-in-prism parse src/Main.pr
target/prism-in-prism coverage src/Main.pr
target/prism-in-prism core src/Main.pr > target/main.json

just native fixtures/core/Factorial.pr target/factorial
target/factorial  # 720
```

Set `PRISM` to an installed compiler to skip building stage 0.

## Test and bootstrap

```sh
just fmt-check
just lint        # Check compiler sources
just test        # Unit and differential tests
just schemes     # Compare inferred types with Rust
just core-test   # Compare native outputs
just bootstrap   # Rebuild the frontend in clean directories
just corpus      # Measure the Rust checkout's library and programs
```

After `just build core-backend`, reuse the binaries for focused comparisons.

```sh
just differential order             # Generated call-order cases
just differential Ask Guard         # Named fixtures
just differential ../prism/examples/accum.pr
just differential --cold -j 4       # All cases without cached references
```

Only successful Rust runs with pinned output are cached. The frontend and
native backend run every time. Rebuild after editing compiler sources.

- **Stage 0** is the Rust compiler. It builds stage 1.
- **Stage 1** compiles the frontend sources to Typed Core.
- **Stage 2** is built from that Core and compiles the same sources again.
- **Stage 3** is built from stage 2’s Core.

The bootstrap compares the two Core documents and the stage 2 and 3
executables byte for byte.

## Native compiler

The driver needs the LLVM package of the checkout, LLVM 22 tools and
Clang. It leaves `.core`, `.lowered` and `.ll` files beside the output.

```sh
just native-tools       # Driver, frontend and C runtime
just native-prism fixtures/core/Choice.pr target/choice
just native-check       # Pass tests, ABI drift and the native suite
just native-bootstrap   # Rebuild both executables twice without Rust
just optimizer-check --each --suite
just backend-check --level all
```

| Entry           | Program                                                    |
| --------------- | ---------------------------------------------------------- |
| `src/Main.pr`   | Frontend: checks a program and reports Core in each form   |
| `src/Driver.pr` | Native driver: calls the frontend, emits LLVM and links    |
| `src/Emit.pr`   | Emitter alone, over a capture from the reference compiler  |

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
