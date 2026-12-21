checkout := "../prism"
compiler := env("PRISM", checkout + "/target/release/prism")

# Build the development checkout unless an explicit stage-zero binary was supplied.
stage0:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -z "${PRISM:-}" ]]; then
        just --justfile "{{checkout}}/justfile" build-release
    fi
    stamp=$("{{compiler}}" --version)
    case "$stamp" in
        "prism 0.33.0"|"prism 0.34.0") ;;
        *) echo "Expected the v0.34 development toolchain, got $stamp" >&2; exit 1 ;;
    esac
    printf 'pub let compiler_version : String = "%s"\n' "${stamp#prism }" >src/Stage0.pr
    echo "Stage 0: {{compiler}} ($stamp)"

build: stage0
    mkdir -p target
    PRISM_SCC_BACKEND=0 "{{compiler}}" src/Main.pr -o target/prism-in-prism

test: build
    "{{compiler}}" test --fail-if-no-tests
    python3 tests/differential/compare.py "{{compiler}}"
