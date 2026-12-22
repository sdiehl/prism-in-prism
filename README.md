<p align="center">
  <img src="assets/prism-in-prism.png" alt="prism-in-prism" width="180" height="180">
</p>

<h1 align="center">prism-in-prism</h1>

A [Prism](https://github.com/sdiehl/prism) frontend written in Prism.
It compiles its own source to Typed Core. The Rust backend verifies the
Core and generates native code.

## Build and run

Check out Prism alongside this repository at `../prism`. Install Prism’s
native build tools, `just` and Python 3.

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
```

- **Stage 0** is the Rust compiler. It builds stage 1.
- **Stage 1** compiles the frontend sources to Typed Core.
- **Stage 2** is built from that Core and compiles the same sources again.
- **Stage 3** is built from stage 2’s Core.

The bootstrap compares the two Core documents and the stage 2 and 3
executables byte for byte.
