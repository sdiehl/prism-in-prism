checkout := "../prism"
compiler := env("PRISM", checkout + "/target/release/prism")
# Released stage zero still emits a separate LLVM module for every recursive group.
backend := env("PRISM_SCC_BACKEND", if env("PRISM", "") == "" { "1" } else { "0" })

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
    if [[ -n "${PRISM_VERSION:-}" && "$stamp" != "prism $PRISM_VERSION" ]]; then
        echo "Expected prism $PRISM_VERSION, got $stamp" >&2
        exit 1
    fi
    printf -- '-- | Version of the compiler used to build this frontend.\npub let compiler_version : String = "%s"\n' "${stamp#prism }" >src/Stage0.pr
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
