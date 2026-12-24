#!/bin/bash
# Prepare compiler sources for the matching offline installation. The working
# manifest continues to follow the sibling LLVM package during development.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd -P)
if [[ $# != 1 || -e "$1" ]]; then
    echo "usage: $0 NEW_ARCHIVE.tar.gz" >&2
    exit 2
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/prism-in-prism"
git -C "$repo" archive HEAD | tar -xf - -C "$work/prism-in-prism"
compiler=${PRISM:-"$repo/../prism/target/release/prism"}
if [[ "$compiler" != /* ]]; then compiler=$(pwd)/$compiler; fi
(
    cd "$work/prism-in-prism"
    "$compiler" pkg vendor llvm "$repo/../prism/packages/llvm"
    test -s prism.lock
    test -d vendor
)
COPYFILE_DISABLE=1 tar -czf "$1" -C "$work" prism-in-prism
