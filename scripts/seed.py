"""Offline stage-zero inputs from the release named in prism-version."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
# git archive refs/tags/v0.38.0 lib runtime LICENSE | gzip -n
SEED_VERSION = "0.38.0"
SEED = "9f1256994cc2cfa447b58ace125de2b3008c143fe70a1afef0ed6262d7bd212c"
BUNDLES = {
    "compiler-explain": "e7405528399b89e633d7c10fedac72c3b21ec827a15680c96b1bb7b4303f5f96",
    "llvm": "32828c16974f2e0a26f75736dc71a873e06105af0698566aae4256f8ec0cf848"
}
LOCK = "cf19982b3a9e366a8caf3471895bb3181de949218c53bb5863c1c2d9e0584f61"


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
