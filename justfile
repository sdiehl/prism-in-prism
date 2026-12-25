checkout := "../prism"
compiler := env("PRISM", `command -v prism || echo prism`)
backend := env("PRISM_SCC_BACKEND", "1")

# Validate the installed release and all offline inputs.
stage0:
    #!/usr/bin/env bash
    set -euo pipefail
    stamp=$("{{compiler}}" --version)
    if [[ ! "$stamp" =~ ^prism[[:space:]][0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "Invalid Prism version: $stamp" >&2
        exit 1
    fi
    expected=$(cat prism-version)
    if [[ "$stamp" != "prism $expected" ]]; then
        echo "Expected prism $expected, got $stamp" >&2
        exit 1
    fi
    printf -- '-- | Version of the compiler used to build this frontend.\npub let compiler_version : String = "%s"\n' "${stamp#prism }" >src/Stage0.pr
    python3 scripts/seed.py "{{compiler}}"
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
    python3 scripts/store_tags.py --check
    python3 tests/differential/structured.py "{{compiler}}"

# Report code and location gaps separately from the elaboration verdict gate.
diagnostic-audit:
    python3 tests/differential/diagnostic_audit.py

[private]
parity-tools:
    cd "{{checkout}}" && cargo build --locked --release --bin prism --example core-native

# Compare specification witnesses or pass --all for the runnable corpus.
parity *flags: parity-tools
    python3 tests/differential/parity.py "{{checkout}}/target/release/prism" {{flags}}

# Exercise colliding declarations and imports before and after diagnostic pruning.
module-campaign *flags: build parity-tools
    python3 tests/differential/modules.py "{{checkout}}/target/release/prism" {{flags}}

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
native-rebuild stage2 runs="5" opt="0" *args:
    python3 scripts/rebuild.py "{{stage2}}" --runs "{{runs}}" --opt "{{opt}}" {{args}}

# Attribute allocations in the installed native compiler on a frozen input.
bootstrap-sites stage2 *args:
    python3 benches/bootstrap_sites.py "{{stage2}}" {{args}}

# Run every optimizer stage through the Rust verifier and the native bridge.
optimizer-check *flags: build core-backend
    python3 tests/optimizer/check.py {{flags}}

# Compare the Prism emitter with the reference backend on captured programs.
backend-check *flags: stage0
    python3 tests/backend/check.py {{flags}}

# Build an offline toolchain in a new directory. It can be moved as a unit.
[positional-arguments]
standalone prefix="target/standalone": stage0
    PRISM="{{compiler}}" python3 scripts/distribution.py "$1"

# Record cold builds, warm edits, program output and raw LLVM differences.
scoreboard *args: stage0
    PRISM="{{compiler}}" python3 benches/scoreboard.py {{args}}

# Compare execution using the installed image made by just standalone.
[positional-arguments]
diff file:
    python3 scripts/regression.py "{{compiler}}" run "$1" 0

# Print the smallest reproducer found and save its replay record.
[positional-arguments]
reduce file budget="48":
    python3 scripts/regression.py "{{compiler}}" run "$1" "$2"

replay:
    python3 scripts/regression.py "{{compiler}}" replay

sweep:
    python3 scripts/regression.py "{{compiler}}" sweep

routes:
    python3 scripts/regression.py "{{compiler}}" routes

# Use a fresh directory. Keep both raw modules and every observation.
# Pass --alpha for generated multi-module shadowing and capture controls.
matrix output *cases:
    python3 scripts/native_matrix.py "{{compiler}}" "${PRISM_HOST:-target/standalone/bin/prism}" "{{output}}" {{cases}}

llvm-audit output:
    python3 scripts/llvm_audit.py "{{compiler}}" "{{output}}"

# Replay trusted matrix pairs with one runtime and report RC traffic as JSON.
rc-audit output runtime="target/standalone/runtime":
    python3 benches/rc_audit.py "{{output}}" "{{runtime}}"

dogfood:
    python3 scripts/regression.py "{{compiler}}" dogfood

dupes: stage0
    python3 tests/differential/test_dupes.py "{{compiler}}"
    python3 tests/differential/dupes.py "{{compiler}}"

[positional-arguments]
fuzz count="100" seed="1":
    python3 scripts/regression.py "{{compiler}}" generate "$1" "$2"

[positional-arguments]
mutate file budget="12":
    python3 scripts/regression.py "{{compiler}}" mutate "$1" "$2"

[positional-arguments]
campaign seed="1" count="100":
    python3 scripts/regression.py "{{compiler}}" campaign "$1" "$2"

# Rank exact, alpha-equivalent and near matches for manual review.
[positional-arguments]
clones limit="50":
    mkdir -p target
    "{{compiler}}" "{{checkout}}/packages/compiler-clones/src/Main.pr" -o target/compiler-clones
    target/compiler-clones src 12 "$1"

# Show only groups that differ in local binder spelling.
alpha:
    #!/usr/bin/env bash
    set -euo pipefail
    just clones 10000 | awk '/^(alpha|exact|near) / { keep = $1 == "alpha" } keep'

# Check one commit in an exported tree and record the verdict.
candidate *args:
    python3 scripts/candidate.py {{args}}

# Reproduce a frontend allocation finding with four installed queries.
rebuild-evidence baseline image out *args:
    python3 benches/rebuild_evidence.py "{{baseline}}" "{{image}}" "{{out}}" {{args}}
