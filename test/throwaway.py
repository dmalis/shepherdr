"""What a throwaway Shepherdr starts ends with it, and a throwaway real service in one command (dmalis/shepherdr#530).

- The mark: every process a throwaway starts gets MARK=<the throwaway's own random id> in its environment, and its
  children inherit it, the detached ones too. herdr-task's start leaves `_track` running in a session of its own, and
  it asks `hc get` every 5 s while the worker's terminal lives. Once a test removed its fake hc, that call fell
  through PATH to the real hc, which started a real herdr-core for the test's session: they ran for days. marked()
  finds a throwaway's processes by that id alone, never by a name or a command line (no pkill -f), and end() ends them.
- Service: one throwaway real service (AGENTS.md, "A throwaway real service"): a herdr-core session of its own, the
  service on its own port and data folder, its own task store and settings file, herdr-task and herdr-artifact
  wrappers that run this checkout's copies, and on close every process it started stopped, its folders removed, and
  the core's state folder (~/.local/state/herdr-core/<session>) removed when it made it.

    python3 test/throwaway.py service [--page PORT] [--port PORT] [--tree DIR]

  runs one until Ctrl-C (or SIGTERM), printing its port, token, data folder and how to reach its core.

Python only, no home_guard: the command keeps your real HOME, as the service needs (docs/develop.md). harness.py
imports it, under a test's throwaway HOME."""
import argparse
import os
import pwd
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = "SHEPHERDR_THROWAWAY"
# the sessions that are never a throwaway's: Shepherdr's and the Herdr app's
LIVE_SESSIONS = ("shepherdr", "default")
# a unix socket's path fits in 103 bytes on macOS (107 on Linux); herdr-core's own part of it, for a session of up to
# 24 bytes: "herdr-core/<session>.holder.<8 hex>.sock"
SOCKET_MAX = 103
SESSION_MAX = 24
CORE_ROOM = len("herdr-core/") + SESSION_MAX + len(".holder.12345678.sock")


def new_id():
    return secrets.token_hex(8)


# ---- the mark -------------------------------------------------------------------------------------------------------

def _linux(tag):
    me = os.getpid()
    out = {}
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == me:
            continue
        try:
            # a process's environment as it started; another user's can't be read, a zombie's is empty
            with open(f"/proc/{name}/environ", "rb") as f:
                env = f.read().split(b"\0")
            if tag not in env:
                continue
            with open(f"/proc/{name}/cmdline", "rb") as f:
                out[int(name)] = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
    return out


def _ps(tag):
    # macOS: ps -E adds each process's environment after its command (only this user's own)
    try:
        r = subprocess.run(["ps", "-axwwE", "-o", "pid=", "-o", "command="], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return {}
    out, me, t = {}, os.getpid(), tag.decode()
    for line in r.stdout.splitlines():
        pid, _, rest = line.strip().partition(" ")
        if pid.isdigit() and int(pid) != me and f" {t}" in f" {rest} ":
            out[int(pid)] = rest.split(" ")[:2]
    return out


def marked(token):
    """{pid: argv} of every process whose environment carries MARK=token: what that throwaway started, and theirs."""
    tag = f"{MARK}={token}".encode()
    return _linux(tag) if os.path.isdir("/proc/self") else _ps(tag)


def is_core(argv):
    """A herdr-core server or its holder (hc's own `serve` and `hold`), not a client call."""
    return bool(argv) and os.path.basename(argv[0]) in ("herdr-core", "hc") and argv[1:2] in (["serve"], ["hold"])


def end(token, keep=lambda argv: False, grace=3.0):
    """Ends every process with this throwaway's mark (but those `keep` keeps): TERM, then KILL after `grace` seconds.
    -> the argv of each that was still running."""
    found = {p: a for p, a in marked(token).items() if not keep(a)}
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in found:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        until = time.time() + grace
        while time.time() < until and set(found) & set(marked(token)):
            time.sleep(0.05)
        if not set(found) & set(marked(token)):
            break
    return list(found.values())


# ---- folders and sockets --------------------------------------------------------------------------------------------

def short_dir(prefix, room=CORE_ROOM + 1, under=()):
    """A new folder short enough to hold unix sockets `room` bytes below it: under the first of `under`, the temp
    folder or /tmp that fits."""
    for d in (*under, tempfile.gettempdir(), "/tmp"):
        if d and os.path.isabs(d) and len(os.fsencode(d)) + 1 + len(os.fsencode(prefix)) + 8 + room <= SOCKET_MAX:
            break
    return tempfile.mkdtemp(prefix=prefix, dir=d)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def socket_up(path):
    """Whether something answers on this unix socket, without starting anything."""
    if not os.path.exists(path):
        return False
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        s.connect(path)
        return True
    except OSError:
        return False
    finally:
        s.close()


def real_home():
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return os.path.expanduser("~")


def unguarded(path):
    """PATH without any of Shepherdr's guard folders (the terminal a test runs in may be a guarded one)."""
    return ":".join(d for d in path.split(":") if not d.rstrip("/").endswith(os.path.join(".guard", "bin")))


def stop_group(p, grace=10):
    """Ends a process started with start_new_session, and everything in its process group."""
    if p is None:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except OSError:
            pass
        try:
            p.wait(grace)
            break
        except subprocess.TimeoutExpired:
            continue


# ---- a throwaway real service ---------------------------------------------------------------------------------------

class Service:
    """One throwaway real service and its herdr-core session (the module's words). A context manager; close() ends it.

    tree: the checkout it runs (this one). page: also a page in front of it on 127.0.0.1:<page> (web/demo/live.ts).
    jobs: the service's background work (the scheduler's rounds); off in a test.

    With the account's own HOME (the command), its core lives in the account's runtime folder, as AGENTS.md's other
    recipes expect (`HC_SESSION=<session> hc ...`). Under a test's throwaway HOME, the core gets a runtime folder of
    its own and herdr-task its throwaway switch (HERDR_TASK_THROWAWAY), so nothing it does can reach a live core."""

    def __init__(self, tree=ROOT, port=None, page=None, jobs=True, session=None):
        self.tree, self.page_port, self.jobs = tree, page, jobs
        self.token = new_id()
        self.session = session or f"ts{os.getpid()}{secrets.token_hex(2)}"
        assert self.session not in LIVE_SESSIONS and len(self.session) <= SESSION_MAX, self.session
        self.root = short_dir("shep-svc-")
        d = lambda *p: os.path.join(self.root, *p)  # noqa: E731
        self.bin, self.data, self.store, self.settings = d("bin"), d("data"), d("store"), d("settings.json")
        for p in (self.bin, self.data, self.store):
            os.makedirs(p)
        with open(self.settings, "w") as f:
            f.write("{}\n")
        self.home = os.environ.get("HOME") or real_home()
        self.own_home = os.path.realpath(self.home) == os.path.realpath(real_home())
        # a test's HOME: a runtime folder of its own, which herdr-task's throwaway switch needs (base.throwaway_problem)
        self.run_dir = None if self.own_home else short_dir("shep-svr-")
        self.runtime = self.run_dir or os.environ.get("XDG_RUNTIME_DIR") or ""
        self.state = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(self.home, ".local", "state"),
                                  "herdr-core", self.session)
        # only a state folder it makes is its own to remove
        self.state_was = os.path.exists(self.state)
        self.port = port or free_port()
        self.service = self.live = None
        self.closed = False
        self._wrappers()

    def _wrappers(self):
        for name, path in (("herdr-task", "mods/tasks/bin/herdr-task"), ("herdr-artifact", "mods/artifacts/bin/herdr-artifact")):
            p = os.path.join(self.bin, name)
            with open(p, "w") as f:
                f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(self.tree, path)}" "$@"\n')
            os.chmod(p, 0o755)

    def env(self, **more):
        """A clean environment (as `env -i`: no agent's CLAUDE_CODE_* or terminal marks reach its core's agents), this
        service's variables, the wrappers first on PATH, and the mark."""
        keep = {k: os.environ[k] for k in ("USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "TMPDIR") if k in os.environ}
        e = {**keep, "HOME": self.home, "TERM": os.environ.get("TERM") or "xterm-256color",
             "PATH": f"{self.bin}:{unguarded(os.environ.get('PATH', '/usr/bin:/bin'))}",
             "SHEPHERDR_SESSION": self.session, "HC_SESSION": self.session, "SHEPHERDR_PORT": str(self.port),
             "SHEPHERDR_WEB": "off", "SHEPHERDR_DATA": self.data, "HERDR_TASK_STORE": self.store,
             "HERDR_TASK_SETTINGS": self.settings, "SHEPHERDR_NO_MIGRATE": "1", MARK: self.token}
        if self.runtime:
            e["XDG_RUNTIME_DIR"] = self.runtime
        for k in ("XDG_STATE_HOME", "XDG_CONFIG_HOME"):
            if os.environ.get(k):
                e[k] = os.environ[k]
        if self.run_dir:
            e["HERDR_TASK_THROWAWAY"] = "1"
        if not self.jobs:
            e["SHEPHERDR_JOBS"] = "off"
        return {**e, **more}

    def socket(self):
        return os.path.join(self.runtime, "herdr-core", f"{self.session}.sock")

    def hc(self, *args, timeout=60):
        """hc on this throwaway session, named on the call."""
        return subprocess.run(["hc", *args], env=self.env(), capture_output=True, text=True, timeout=timeout)

    def __enter__(self):
        try:
            return self.start()
        except BaseException:
            self.close()
            raise

    def __exit__(self, *exc):
        self.close()

    def start(self, wait=60):
        r = self.hc("server", "start")
        if r.returncode != 0 or not socket_up(self.socket()):
            raise RuntimeError(f"the throwaway core {self.session} didn't start: {(r.stderr or r.stdout).strip()[-300:]}")
        self.log = open(os.path.join(self.root, "service.log"), "w")
        self.service = subprocess.Popen(["bun", "service/main.ts"], cwd=self.tree, env=self.env(), stdout=self.log,
                                        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        until = time.time() + wait
        while time.time() < until:
            if self.service.poll() is not None:
                raise RuntimeError(f"the throwaway service ended: {self.service_log()}")
            if os.path.exists(self.token_file()) and self.get("/api/state", quiet=True) is not None:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError(f"the throwaway service never answered: {self.service_log()}")
        if self.page_port:
            self.live = subprocess.Popen(["bun", "web/demo/live.ts", str(self.port), self.token_file(), str(self.page_port)],
                                         cwd=self.tree, env=self.env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, start_new_session=True)
        return self

    def token_file(self):
        return os.path.join(self.data, "token")

    def service_log(self):
        try:
            with open(os.path.join(self.root, "service.log")) as f:
                return f.read()[-3000:]
        except OSError:
            return ""

    def get(self, path, quiet=False):
        """GET on the service's API, as a page does: -> the body, or None when it doesn't answer (quiet)."""
        try:
            with open(self.token_file()) as f:
                token = f.read().strip()
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                         headers={"Authorization": f"Bearer {token}", "x-shepherdr": "1"})
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.read().decode()
        except (OSError, ValueError):
            if quiet:
                return None
            raise

    def close(self):
        """Ends everything it started, then removes its folders. A core that won't stop raises (after its processes
        are ended), and the folders stay for a look."""
        if self.closed:
            return
        self.closed = True
        stop_group(self.live)
        stop_group(self.service)
        if getattr(self, "log", None):
            self.log.close()
        # the rest first (herdr-task's detached ones), so nothing asks hc again and starts the core anew
        end(self.token, keep=is_core)
        stuck = None
        if socket_up(self.socket()):
            r = self.hc("server", "stop")
            for _ in range(100):
                if not socket_up(self.socket()):
                    break
                time.sleep(0.1)
            else:
                stuck = f"hc server stop: exit {r.returncode}, {(r.stderr or r.stdout).strip()[-200:]}"
        # last resort: what still carries its mark (a core that didn't stop, an agent in one of its terminals)
        left = end(self.token)
        if stuck:
            raise RuntimeError(f"the throwaway core {self.session} didn't stop ({stuck}); ended {len(left)} of its "
                               f"processes; its folders stay: {self.root}")
        shutil.rmtree(self.root, True)
        if self.run_dir:
            shutil.rmtree(self.run_dir, True)
        if not self.state_was:
            shutil.rmtree(self.state, True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="throwaway.py", description="A throwaway real service, ended and removed on Ctrl-C.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("service", help="a throwaway real service on a herdr-core session of its own")
    s.add_argument("--port", type=int, help="the service's port (a free one by default)")
    s.add_argument("--page", type=int, help="also a page in front of it on 127.0.0.1:PAGE (web/demo/live.ts)")
    s.add_argument("--tree", default=ROOT, help="the checkout to run (this one)")
    a = p.parse_args(argv)

    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    svc = Service(tree=os.path.abspath(a.tree), port=a.port, page=a.page)
    try:
        with svc:
            run = f"XDG_RUNTIME_DIR={svc.runtime} " if svc.run_dir else ""
            print(f"A throwaway service on 127.0.0.1:{svc.port}, its core's session {svc.session}.\n"
                  f"  token:  {svc.token_file()}\n  data:   {svc.data}\n  store:  {svc.store}\n"
                  f"  hc:     {run}HC_SESSION={svc.session} hc ls\n"
                  + (f"  page:   http://127.0.0.1:{a.page}\n" if a.page else "")
                  + "Ctrl-C ends it and removes it all.", flush=True)
            while svc.service.poll() is None:
                time.sleep(1)
            print(f"The service ended on its own:\n{svc.service_log()}", file=sys.stderr)
            return 1
    except KeyboardInterrupt:
        print("Ended; its folders and its core's state are gone.", flush=True)
        return 0


if __name__ == "__main__":
    sys.exit(main())
