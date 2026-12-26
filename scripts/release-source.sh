#!/bin/bash
# Package a working source tree, including the generated stage-zero version.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd -P)
if [[ $# != 1 || -e "$1" ]]; then
    echo "usage: $0 NEW_ARCHIVE.tar.gz" >&2
    exit 2
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/prism-in-prism"
(
    cd "$repo"
    COPYFILE_DISABLE=1 tar --exclude=__pycache__ --exclude='*.pyc' -cf - \
      README.md LICENSE prism-version prism.pr prism.lock justfile vendor/*.bundle \
      vendor/seed.tar.gz src tests fixtures scripts assets benches
) | tar -xf - -C "$work/prism-in-prism"
python3 -B "$work/prism-in-prism/scripts/successor.py" stamp "$work/prism-in-prism/src/Stage0.pr"
COPYFILE_DISABLE=1 tar -czf "$1" -C "$work" prism-in-prism
