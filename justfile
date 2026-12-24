checkout := "../prism"
compiler := env("PRISM", checkout + "/target/release/prism")
backend := env("PRISM_SCC_BACKEND", "1")

# Build the development checkout unless an explicit stage-zero binary was supplied.
stage0:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -z "${PRISM:-}" ]]; then
        just --justfile "{{checkout}}/justfile" build-release
    fi
    stamp=$("{{compiler}}" --version)
    if [[ ! "$stamp" =~ ^prism[[:space:]][0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "Invalid Prism version: $stamp" >&2
        exit 1
    fi
    expected=${PRISM_VERSION:-$(cat prism-version)}
    if [[ "$stamp" != "prism $expected" ]]; then
        echo "Expected prism $expected, got $stamp" >&2
        exit 1
    fi
    printf -- '-- | Version of the compiler used to build this frontend.\npub let compiler_version : String = "%s"\n' "${stamp#prism }" >src/Stage0.pr
    # Older distributions lack the indexed analysis helpers. Only manage
    # links to our own copies, leaving real source files alone.
    for name in MultiMap Worklist Index; do
        path="src/Data/$name.pr"
        fallback="../../compat/Data/$name.pr"
        if [[ -L "$path" && "$(readlink "$path")" == "$fallback" ]]; then
            unlink "$path"
        fi
        if [[ ! -f "{{checkout}}/lib/std/Data/$name.pr" ]]; then
            mkdir -p src/Data
            ln -s "$fallback" "$path"
        fi
    done
    if [[ -L src/Syntax && "$(readlink src/Syntax)" == ../compat/Syntax ]]; then
        unlink src/Syntax
    fi
    if [[ ! -f "{{checkout}}/lib/std/Syntax/Format.pr" ]]; then
        ln -s ../compat/Syntax src/Syntax
    fi
    echo "Stage 0: {{compiler}} ($stamp)"

build: stage0
    mkdir -p target
    PRISM_SCC_BACKEND={{backend}} "{{compiler}}" src/Main.pr -o target/prism-in-prism

test: build
    "{{compiler}}" test --fail-if-no-tests
    python3 tests/differential/compare.py "{{compiler}}"

fmt-check: stage0
    "{{compiler}}" fmt --check src

# Check compiler sources, including the generated stage-zero version.
lint: stage0
    "{{compiler}}" lint src

# Compare the built frontend with the Rust library from the same checkout.
schemes:
    python3 tests/differential/structured.py "{{compiler}}"

# Run after just build and just schemes. Select rust, stage1, incremental, frontend or all.
benchmark phase="frontend" runs="3":
    PRISM_SCC_BACKEND={{backend}} python3 benches/bootstrap.py "{{phase}}" --runs "{{runs}}"

# Measure the library, examples and program corpus of the checkout, build every
# program both ways, and hold each entry to the table. `--write` rewrites it.
corpus *flags: build core-backend
    python3 tests/differential/corpus.py "{{compiler}}" "{{checkout}}/target/release/examples/core-native" {{flags}}

# A file the reference rejects must not elaborate; the table only shrinks.
rejection *flags: build
    python3 tests/differential/rejection.py "{{compiler}}" {{flags}}

# The native bridge consumes only a verified interchange document.
core-backend:
    cd "{{checkout}}" && cargo build --locked --release --example core-native

native source output: build core-backend
    #!/usr/bin/env bash
    set -euo pipefail
    target/prism-in-prism core "{{source}}" | "{{checkout}}/target/release/examples/core-native" "{{output}}"

core-test: build core-backend
    python3 tests/differential/core.py "{{compiler}}" "{{checkout}}/target/release/examples/core-native"

# Rebuild the frontend twice from its own verified Core.
bootstrap: stage0 core-backend
    #!/usr/bin/env bash
    set -euo pipefail
    cc=$(command -v "${PRISM_CC:-clang}")
    [[ "$cc" = /* ]] || cc="$PWD/$cc"
    env -i PATH=/usr/bin:/bin LC_ALL=C TZ=UTC PRISM_CC="$cc" \
        PRISM_SCC_BACKEND="{{backend}}" /bin/bash scripts/bootstrap.sh \
        "{{compiler}}" "{{checkout}}"

# Reuse built tools. Select fixtures, core, effects, link, order, names or .pr paths.
[positional-arguments]
differential *cases:
    python3 tests/differential/core.py "{{compiler}}" "{{checkout}}/target/release/examples/core-native" --focus "$@"

# Build the Prism driver, the frontend it calls and the C runtime.
native-tools: stage0
    python3 scripts/runtime.py
    python3 scripts/build.py

# Compile with the already-built Prism tools. Keep intermediate files beside output.
native-prism source output:
    PRISM_FRONTEND="$PWD/target/prism-in-prism" target/native/driver build "{{source}}" "{{checkout}}/lib" target/native/runtime-libs "{{output}}" "${PRISM_CC:-clang}" -O2

# Compare the Prism ABI to the reference compiler and run the native suite.
native-check: native-tools
    python3 tests/lowering/check_passes.py
    python3 tests/lowering/abi.py
    python3 tests/lowering/test.py --suite

# Compare every ownership convention on both lowering routes.
ownership-check: native-tools
    python3 benches/test_bootstrap_sites.py
    python3 tests/lowering/check_passes.py
    python3 tests/lowering/test.py --suite --ownership-matrix
    python3 tests/lowering/check_probes.py

# Pass one or more saved .lowered files after native-tools.
ownership-profile +captures:
    python3 benches/ownership.py {{captures}}

# Rebuild the native compiler twice without the Rust Core bridge.
native-bootstrap: native-tools
    python3 scripts/native_bootstrap.py

# Measure clean rebuilds of both tools from a frozen stage-two directory.
native-rebuild stage2 runs="5" opt="0":
    python3 scripts/rebuild.py "{{stage2}}" --runs "{{runs}}" --opt "{{opt}}"

# Attribute allocations in the installed native compiler on a frozen input.
bootstrap-sites stage2 *args:
    python3 benches/bootstrap_sites.py "{{stage2}}" {{args}}

# Run every optimizer stage through the Rust verifier and the native bridge.
optimizer-check *flags: build core-backend
    python3 tests/optimizer/check.py {{flags}}

# Compare the Prism emitter with the reference backend on captured programs.
backend-check *flags:
    python3 tests/backend/check.py {{flags}}

# Build an offline toolchain in a new directory. It can be moved as a unit.
[positional-arguments]
standalone prefix="target/standalone": stage0
    PRISM="{{compiler}}" python3 scripts/distribution.py "$1"
