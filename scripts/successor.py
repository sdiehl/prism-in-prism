"""Build an installed toolchain from a trusted predecessor and pinned offline inputs."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from build import ROOT
from native_bootstrap import link_tools, environment
from runtime import CC, libraries
import seed


def source_version():
    # The lock pins library identity, not the version printed by the compiler.
    version = (ROOT / "prism-version").read_text().strip()
    if version != seed.SEED_VERSION:
        raise ValueError(f"expected offline seed {seed.SEED_VERSION}, got {version}")
    seed.packages()
    seed.checked(ROOT / "vendor/seed.tar.gz", seed.SEED)
    return version


def stamp(path):
    version = source_version()
    path.write_text("-- | Version of the compiler used to build this frontend.\n"
                    f'pub let compiler_version : String = "{version}"\n')
    return version


def assemble(previous, prefix):
    if prefix.exists():
        raise ValueError(f"choose a new installation directory: {prefix}")
    for tool in ("prism", "compiler", "frontend"):
        if not (previous / "bin" / tool).is_file():
            raise ValueError(f"missing predecessor tool {tool}")
    cc = shutil.which(CC)
    if not cc:
        raise ValueError(f"missing compiler {CC}")
    prefix.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=prefix.parent) as tmp:
        work = Path(tmp)
        project = work / "project"
        shutil.copytree(ROOT / "src", project / "src")
        for name in ("prism.pr", "prism.lock"):
            shutil.copyfile(ROOT / name, project / name)
        shutil.copytree(ROOT / "vendor", project / "vendor")
        version = stamp(project / "src/Stage0.pr")
        image = work / "image"
        tools = image / "bin"
        tools.mkdir(parents=True)
        shutil.copy2(ROOT / "scripts/prism", tools / "prism")
        seed.sources("lib", image / "lib")
        seed.packages(image / "lib/packages")
        shutil.copyfile(project / "src/Stage0.pr", image / "lib/packages/Stage0.pr")
        libraries(image / "runtime")
        # Never inherit a development worker, library, or runtime override.
        env = environment(work, link_tools(work))
        env.pop("PRISM_FRONTEND")
        env["PRISM_CC"] = str(Path(cc).absolute())
        expected = f"prism {version}\n".encode()

        def check_version(driver):
            if subprocess.check_output([driver, "--version"], cwd=project, env=env) != expected:
                raise ValueError(f"expected prism {version} from {driver}")

        driver = previous / "bin/prism"
        check_version(driver)
        for unit, name in (("Main", "frontend"), ("Compiler", "compiler")):
            subprocess.run([driver, "build", f"src/{unit}.pr", "--opt", "2",
                            "--backend-opt", "0", "-o", tools / name],
                           cwd=project, env=env, check=True)
        check_version(tools / "prism")
        subprocess.run([tools / "prism", "check", "--no-cache", "src/Stage0.pr"],
                       cwd=project, env=env, check=True)
        image.rename(prefix)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    source = sub.add_parser("stamp")
    source.add_argument("path", type=Path)
    build = sub.add_parser("build")
    build.add_argument("previous", type=Path)
    build.add_argument("prefix", type=Path)
    options = parser.parse_args()
    if options.action == "stamp":
        stamp(options.path)
    else:
        assemble(options.previous.resolve(strict=True), options.prefix.resolve())
