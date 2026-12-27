"""Check frontend refusals and observable results in a relocated image."""
import os
import platform
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

CASES = Path(__file__).with_name("faults")
REJECTIONS = {"Duplicate": "E5008", "Incomplete": "E5011", "Escape": "E6061", "EscapeInit": "E6061", "Missing": "E3012"}
ANSWERS = {
    "Alternatives": b"5\n",
    "BareNone": b"Some(0)\n",
    "ConcreteOption": b"x\n",
    "DirectOperation": b"ok\n",
    "LocalChr": b"42\n",
    "LocalList": b"42\n",
    "LocalPrint": b"101\n",
    "Finally": b"released\n6\ncaught\nreleased\n-1\n",
    "ResumeCleanup": b"cleanup\ncleanup\n5\n",
    "Mask": b"23\n",
    "Promoted": b"true\n" * 4,
    "Rounding": b"-3\n-4\n-3\n",
    "Shadow": b"42\n7\n",
}


def exercise(image):
    driver = image.resolve() / "bin/prism"
    with TemporaryDirectory() as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("PRISM_")}
        env.update(HOME=tmp, TMPDIR=tmp)

        def run(*command):
            return subprocess.run(command, cwd=tmp, capture_output=True, timeout=90, env=env)

        for name, code in REJECTIONS.items():
            file = Path(tmp) / f"{name}.pr"
            file.write_bytes((CASES / f"{name}.pr.in").read_bytes())
            result = run(driver, "check", file)
            if result.returncode != 1 or code.encode() not in result.stderr:
                raise RuntimeError((file.name, code, result))
        nested = Path(tmp) / "Nested.pr"
        nested.write_text("fn main() = if true then () else main()\n")
        frontend = image.resolve() / "bin/frontend"
        lib = image.resolve() / "lib"
        problem = run(frontend, "core", "--lib", lib, nested)
        if problem.returncode != 1 or b"Nested.pr:1:34" not in problem.stderr:
            raise RuntimeError(problem)
        for name, expected in ANSWERS.items():
            file = Path(tmp) / f"{name}.pr"
            input_path = CASES / file.name
            if not input_path.exists():
                input_path = CASES / "replay" / (file.name + ".in")
            file.write_bytes(input_path.read_bytes())
            oracle = name in ("Mask", "Promoted", "Finally", "ResumeCleanup")
            if oracle:
                report = run(frontend, "observe", "--lib", lib, file)
                lines = b", ".join(expected.splitlines())
                if report.returncode or report.stdout != b"output: [" + lines + b"]\nresult: ()\n":
                    raise RuntimeError((file.name, report))
            for level in ("-O0", "-O2"):
                routes = [[], ["--general"]]
                if (oracle or name == "Rounding") and platform.system() == "Darwin" and platform.machine() == "arm64":
                    routes.append(["--backend", "native"])
                for flags in routes:
                    binary = Path(tmp) / "program"
                    built = run(driver, "build", *flags, file, level, "--backend-opt", "0", "-o", binary)
                    if built.returncode:
                        raise RuntimeError((file.name, level, flags, built))
                    result = run(binary)
                    if result.returncode or result.stderr or result.stdout != expected:
                        raise RuntimeError((file.name, level, flags, result))
    print("Frontend refusals and both native routes passed")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]))
