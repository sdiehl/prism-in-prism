<p align="center">
  <img src="assets/prism-in-prism.png" alt="prism-in-prism" width="180" height="180">
</p>

<h1 align="center">prism-in-prism</h1>

A [Prism](https://github.com/sdiehl/prism) compiler written in Prism.
It rebuilds itself to a native fixed point: stages 2 and 3 agree byte
for byte from Typed Core to the linked executable (macOS arm64, clang
`-O0`).

## Run

Needs Prism v0.36.0 checked out at `../prism` with its native build
tools, plus `just` and Python 3. Set `PRISM` to an installed compiler to
skip building stage 0.

```sh
just standalone                 # Relocatable toolchain in target/standalone
export PATH="$PWD/target/standalone/bin:$PATH"

prism build fixtures/core/Factorial.pr -o target/factorial
target/factorial                             # 720
prism check                                  # Defaults to src/Main.pr
prism test                                   # Every test fn under src and tests
prism bootstrap                              # Compare stages 2 and 3
prism dump llvm fixtures/core/Factorial.pr   # Also dump core, dump lowered
```

`scripts/release-source.sh ARCHIVE` packages the sources, lockfile and
pinned LLVM bundle for an offline build.

## Stages

- **Stage 0** is the Rust compiler. It builds stage 1.
- **Stage 1** compiles the compiler sources to Typed Core.
- **Stage 2** is built from that Core and compiles the same sources again.
- **Stage 3** is built from the Core of stage 2.

`prism bootstrap` compares stages 2 and 3 at Typed Core, lowered Core,
LLVM and executable bytes.

## Checks

```sh
just fmt-check
just lint
just test                 # Unit and differential tests
just build core-backend   # Builds what the next line reuses
just differential         # Compare with the reference, all or named cases
just native-check         # Backend passes, ABI drift and the native suite
```

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
