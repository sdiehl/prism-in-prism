"""Exercise the installed developer commands outside any source checkout."""
import errno
import os
import pty
import select
import signal
import subprocess
import sys
import termios
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).parent / "differential"))
from workflows import CASES, SOURCE, execute, valid


def terminal_session(driver, root, env):
    """Send terminal control characters to the actual foreground group."""
    pid, fd = pty.fork()
    if pid == 0:
        termios.tcsetwinsize(0, (24, 80))
        os.chdir(root)
        os.execve(driver, [str(driver), "repl"], env)

    def until(marker=b"\x1b[?2004hprism> "):
        buf = b""
        end = time.monotonic() + 60
        while marker not in buf:
            if not select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
                raise AssertionError(("prompt timeout", buf))
            chunk = os.read(fd, 4096)
            if not chunk:
                raise AssertionError(("premature EOF", buf))
            buf += chunk
        return buf

    try:
        until()
        os.write(fd, b"let kept = 41\r")
        until()
        os.write(fd, b"let discarded = ")
        until(b"discarded = ")
        os.write(fd, b"\x03")
        until()
        os.write(fd, b"\x03")
        until()
        os.write(fd, b"kept + 1\r")
        assert b"\r\n42\r\n" in until()
        os.write(fd, b'let _ = println("waiting") in read_line()\r')
        until(b"\r\nwaiting\r\n")
        os.write(fd, b"\x03")
        until()
        os.write(fd, b"kept + 2\r")
        assert b"\r\n43\r\n" in until()
        # Recall, replace the last digit and submit. Completion works on
        # the current session without persisting any history in HOME.
        os.write(fd, b"\x1b[A\x7f3\r")
        assert b"\r\n44\r\n" in until()
        os.write(fd, b"ke\t + 4\r")
        assert b"\r\n45\r\n" in until()
        os.write(fd, b":he\t\r")
        assert b"Enter a declaration" in until()
        os.write(fd, b"\x04")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                pid = None
                assert os.waitstatus_to_exitcode(status) == 0
                break
            # Drain the terminal echo while the session leader closes its tty.
            if select.select([fd], [], [], 0.05)[0]:
                try:
                    os.read(fd, 4096)
                except OSError as e:
                    if e.errno != errno.EIO:
                        raise
        else:
            raise AssertionError("Ctrl-D did not close the session")
    finally:
        if pid:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (PermissionError, ProcessLookupError):
                pass
            os.waitpid(pid, os.WNOHANG)
        os.close(fd)


def exercise(image):
    driver = image.resolve() / "bin/prism"
    for case in CASES:
        # Use the installed renderer to prepare the current and stale docs.
        result = execute(driver, case, driver)
        if not valid(case, result):
            raise RuntimeError((case.argv, case.label, result))

    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        scratch = root / "compiler's temporary files"
        scratch.mkdir()
        env = dict(PATH=os.environ["PATH"], HOME=str(root), TMPDIR=str(scratch))

        def invoke(*args, stdin="", status=0):
            p = subprocess.run([driver, *args], cwd=root, env=env, input=stdin,
                               capture_output=True, text=True, timeout=120)
            if p.returncode != status or list(scratch.glob("prism-session.*")):
                raise RuntimeError((args, p.returncode, p.stderr, list(scratch.iterdir())))
            return p

        file = root / "Main.pr"
        file.write_text("fn main() =\n  println(arg(0))\n  eprintln(read_line())\n  exit(7)\n")
        word = "'a b' $(echo expanded) --help"
        p = invoke("run", file, "--", word, stdin="hello\n", status=7)
        if p.stdout != word + "\n" or p.stderr != "hello\n":
            raise RuntimeError(p)
        file.write_text("fn main() = 42\n")
        if "result: 42" not in invoke("report", file).stdout:
            raise RuntimeError("report discarded main's result")
        file.write_text(SOURCE)
        lines = ["import Data.List (reverse)", "reverse([1, 2])",
                 "let x = 21", ":type x", ":type println(x)", "no_such_name", "x + 1", "exit(7)",
                 "x + 2", ":load Main.pr", "twice(21)", ":reload", "twice(22)", ":q"]
        p = invoke("repl", stdin="\n".join(lines) + "\n")
        for line in ("[2, 1]", "Int", "22", "23", "42", "44"):
            if f"prism> {line}\n" not in p.stdout:
                raise RuntimeError(p)
        if "Unit ! {IO" not in p.stdout:
            raise RuntimeError(p)
        if "no_such_name" not in p.stderr or "program exited 7" not in p.stderr:
            raise RuntimeError(p)
        p = invoke("repl", stdin="\n  \t \r\nlet kept = 41\n\nkept + 1")
        assert p.stdout.endswith("prism> prism> 42\nprism> "), p
        assert not p.stderr, p
        assert invoke("repl").stdout == "prism> "
        p = invoke("repl", stdin="read_line()\n" + word + "\n")
        assert p.stdout == f"prism> {word}\nprism> ", p
        terminal_session(driver, root, env)
        assert not list(scratch.glob("prism-session.*"))
    print("Installed developer commands passed")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]))
