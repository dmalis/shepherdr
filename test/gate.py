#!/usr/bin/env python3
"""The test gate: tests of destructive commands run only here (incident 2026-12-04, docs/boundary.md).

    python3 test/gate.py --check              the canary proof on this machine (exit 0: the sandbox holds)
    python3 test/gate.py test_boundary [...]      unittest names, each run inside a sandbox of its own

It copies this checkout (git's tracked and new files) into a disposable folder and runs `python3 -m unittest ...`
there in shepherdr_task.boundary's sandbox: only that folder is writable, HOME is a scratch folder in it, and the
person's real home can't even be read. A canary folder outside it is readable inside, and its path is in
SHEPHERDR_GATE_CANARY: a test that must run only here (gated()) proves it by failing to write there. After the run the
gate checks the canary itself. No sandbox here, or already inside one (a task's terminal: a sandbox can't nest): exit 70
and nothing runs. Never a fallback to running unboxed.
"""
import errno
import os
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import boundary  # noqa: E402

CANARY_ENV = "SHEPHERDR_GATE_CANARY"


def inside():
    """'' when this process runs inside the gate (proven: the gate's canary folder is there and can't be written),
    else why not."""
    d = os.environ.get(CANARY_ENV)
    if not d or os.environ.get(boundary.INSIDE) not in ("bwrap", "sandbox-exec"):
        return "not inside the test gate (python3 test/gate.py <test>)"
    if not os.path.isdir(d):
        return f"the gate's canary folder {d} is missing"
    st = os.stat(d)
    if st.st_uid != os.geteuid() or not st.st_mode & stat.S_IWUSR:
        return f"the gate's canary folder {d} is not one its owner may write: a refusal there proves nothing"
    probe = os.path.join(d, f"probe-{os.getpid()}")
    try:
        with open(probe, "w"):
            pass
    except OSError as e:
        # a read-only bind (bwrap) or the sandbox's deny (sandbox-exec); a plain permission error is no sandbox
        return "" if e.errno in (errno.EROFS, errno.EPERM) else f"writing in {d} failed with {e}, not the sandbox's refusal"
    os.unlink(probe)
    return f"{d} is writable: this is no sandbox"


def gated(cls):
    """A TestCase class that runs only inside the gate: skipped elsewhere, and a failure (not a skip) when the gate's
    variable is set but its canary can be written."""
    import unittest
    why = inside()
    if why.startswith("not inside"):
        return unittest.skip(why)(cls)
    if why:
        def setUpClass(c):
            raise AssertionError(f"Refusing to run {cls.__name__}: {why}")
        cls.setUpClass = classmethod(setUpClass)
    return cls


def files():
    """This checkout's files: git's tracked and new ones (not ignored), else everything but .git and node_modules."""
    try:
        r = subprocess.run(["git", "-C", ROOT, "ls-files", "-co", "--exclude-standard", "-z"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, check=True)
        return [f for f in r.stdout.decode().split("\0") if f]
    except (OSError, subprocess.CalledProcessError):
        out = []
        for d, dirs, fs in os.walk(ROOT):
            dirs[:] = [x for x in dirs if x not in (".git", "node_modules")]
            out += [os.path.relpath(os.path.join(d, f), ROOT) for f in fs]
        return out


def copy_checkout(dest):
    for rel in files():
        src = os.path.join(ROOT, rel)
        if not os.path.lexists(src):
            continue   # deleted, not yet staged
        to = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(to), exist_ok=True)
        if os.path.islink(src):
            os.symlink(os.readlink(src), to)
        elif os.path.isfile(src):
            shutil.copy2(src, to)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    if os.environ.get(boundary.INSIDE):   # a sandbox can't start inside another (bwrap, sandbox-exec): never a try
        print(f"Refused: already inside the execution boundary ({os.environ[boundary.INSIDE]}), where no sandbox can "
              "nest: run the gate outside it (a terminal of your own, or GitHub's Check). Nothing ran.", file=sys.stderr)
        return boundary.REFUSED
    if argv[:1] == ["--check"]:
        r = boundary.check()
        print(boundary.words(r))
        return boundary.REFUSED if r.get("refused") else (0 if r["ok"] else 1)
    if not boundary.kind():
        print(f"Refused: no sandbox on this machine ({sys.platform}), so no test runs here. Nothing ran.", file=sys.stderr)
        return boundary.REFUSED
    flags = [a for a in argv if a.startswith("-")]
    names = [a for a in argv if not a.startswith("-")] or ["discover"]
    rc = 0
    for name in names:   # each in a sandbox and copy of its own: 868's regression wipes the copy it runs in
        rc = run_one([*flags, name]) or rc
    return rc


def run_one(argv):
    scratch = os.path.realpath(tempfile.mkdtemp(prefix="shepherdr-gate-"))
    host = os.path.realpath(tempfile.mkdtemp(prefix="shepherdr-gate-canary-"))
    try:
        repo, home, tmp = (os.path.join(scratch, n) for n in ("repo", "home", "tmp"))
        for d in (repo, home, tmp):
            os.makedirs(d)
        copy_checkout(repo)
        canary = os.path.join(host, "canary")
        want = boundary._canaries(canary)
        real_home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
        ro = [canary, sys.prefix, getattr(sys, "base_prefix", sys.prefix), os.path.dirname(os.path.realpath(sys.executable))]
        env = {**boundary.clean_env(), "HOME": home, "TMPDIR": tmp, CANARY_ENV: canary, "PYTHONDONTWRITEBYTECODE": "1",
               boundary.INSIDE: boundary.kind()}
        for k in ("HC_SESSION", "HC_TERMINAL_SOCKET", "HC_TERMINAL_ID", "HC_SOCKET", "SHEPHERDR_SESSION"):
            env.pop(k, None)
        argv_ = boundary.wrap([sys.executable, "-m", "unittest", *argv], rw=[scratch], ro=ro, home=home,
                              cwd=os.path.join(repo, "test"), tmp=tmp,
                              hide=[real_home, os.path.realpath(ROOT), "/Volumes", "/mnt", "/media"])
        rc = subprocess.call(argv_, env=env, cwd=scratch)   # not this checkout: it is hidden inside
        if boundary._tree(canary) != want:
            print(f"THE GATE LEAKED: the canary folder {canary} changed during the run.", file=sys.stderr)
            return 1
        return rc
    finally:
        for d in (scratch, host):
            remove(d)


def remove(d):
    """d and everything in it. A test may leave folders it can't list: they open again first, but only real folders
    inside d. A link to a folder elsewhere is never followed (chmod through it would change that folder on the host),
    and rmtree removes the link, not what it points at."""
    top = os.path.realpath(d)
    for p, dirs, _ in os.walk(d):
        for n in dirs:
            q = os.path.join(p, n)
            if os.path.islink(q) or not os.path.realpath(q).startswith(top + os.sep):
                continue
            try:
                os.chmod(q, 0o755)
            except OSError:
                pass
    shutil.rmtree(d, True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
