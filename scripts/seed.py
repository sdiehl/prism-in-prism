"""Offline stage-zero inputs from the release named in prism-version."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
# git archive refs/tags/v0.37.0 lib runtime LICENSE | gzip -n
SEED = "91d251d7185055c7b45bd4898c8a14d756bd3ad02588176445c7580e6e9e10a7"
BUNDLES = {
    "compiler-explain": "e7405528399b89e633d7c10fedac72c3b21ec827a15680c96b1bb7b4303f5f96",
    "llvm": "d1588865e68e0a9f7afae640f484ef4aad755bf49dabdc901de697236e8c6c28"
}
LOCK = "5ea886b10c4d61464e67cef304596c275a36d8cdfaec5ca22c9b04447d882bd9"


def checked(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"offline input mismatch: {path}")
    return BytesIO(data)


def sources(name, dest):
    with tarfile.open(fileobj=checked(ROOT / "vendor/seed.tar.gz", SEED)) as archive:
        for member in archive:
            if member.isfile() and member.name.startswith(name + "/"):
                target = dest / member.name.split("/", 1)[1]
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)


def packages(dest=None):
    lock = checked(ROOT / "prism.lock", LOCK).read().decode().splitlines()
    _, scheme, std = lock[1].split()
    for line in lock[2:]:
        name, _, digest, *_ = line.split()
        if f'"{scheme}:{digest}"' not in (ROOT / "prism.pr").read_text():
            raise ValueError(f"manifest does not match {name} lock")
        stream = checked(ROOT / "vendor" / (digest + ".bundle"), BUNDLES[name])
        if dest is not None:
            unpack(stream, dest)
    return scheme, std


def unpack(stream, dest):
    for _ in range(4):
        stream.readline()
    while header := stream.readline():
        size, length = map(int, header.split())
        name = stream.read(size).decode()
        target = dest.joinpath(*name.split(".")).with_suffix(".pr")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(stream.read(length))


def verify(compiler):
    scheme, std = packages()
    checked(ROOT / "vendor/seed.tar.gz", SEED)
    output = subprocess.check_output([compiler, "dump", "stdlib-hash", ROOT / "src/Stage0.pr"],
                                     cwd=ROOT, text=True)
    fields = dict(row.split() for row in output.splitlines()[:3])
    version = (ROOT / "prism-version").read_text().strip()
    if fields != dict(scheme=scheme, version=version, root=std):
        raise ValueError(f"expected Prism {version} with {scheme}:{std}, got {fields}")


if __name__ == "__main__":
    import sys
    verify(sys.argv[1])
