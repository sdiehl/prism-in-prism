<p align="center">
  <img src="assets/prism-in-prism.png" alt="prism-in-prism" width="180" height="180">
</p>

<h1 align="center">prism-in-prism</h1>

A [Prism](https://github.com/sdiehl/prism) compiler written in Prism.

## Bootstrap

Requires Clang, ar, just and Python 3.11+ on macOS arm64 or Linux arm64/x86-64.

Build from a self-hosted Prism v0.38.0 installation.

```sh
just successor /path/to/previous target/standalone
```

For a first build, put the published Prism v0.39.0 reference CLI on
`PATH` and run `just standalone` instead.

Use `prism run --record session.trace Main.pr` and `prism exec replay Main.pr session.trace`.
Keep traces private. They contain arguments, environment values and file data.

Run `target/standalone/bin/prism repl` for session history and Tab completion.
Programs using `System.Terminal` link [linenoise](vendor/linenoise/UPSTREAM)
statically. Include [its notice](vendor/linenoise/LICENSE) when distributing them.

## Verify the fixed point

```sh
export PATH="$PWD/target/standalone/bin:$PATH"
prism bootstrap
prism bootstrap --backend native
prism bootstrap --backend native-stack
```

The predecessor builds stage 1. Stage 1 builds stage 2, which rebuilds
the same sources to produce stage 3.

The default LLVM route compares stages 2 and 3 byte for byte at Typed Core,
lowered Core, LLVM IR and the linked executable. The native routes compare object
files and executables. `native` uses linear scan and `native-stack` uses stack slots.
