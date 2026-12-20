local_stage0 := "target/prism-0.32.0"
compiler := env("PRISM", if path_exists(local_stage0) == "true" { local_stage0 } else { "prism" })

stage0:
    @test "$("{{compiler}}" --version)" = 'prism 0.32.0' || { echo 'Set PRISM to the Prism 0.32.0 executable' >&2; exit 1; }

build: stage0
    mkdir -p target
    PRISM_SCC_BACKEND=0 "{{compiler}}" build -o target/prism-in-prism

test: build
    "{{compiler}}" test --fail-if-no-tests
    python3 tests/differential/compare.py "{{compiler}}"
