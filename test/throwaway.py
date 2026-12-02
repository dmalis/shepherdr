"""What a throwaway Shepherdr starts ends with it, and a throwaway real service in one command (dmalis/shepherdr#530).

- The mark: every process a throwaway starts gets MARK=<the throwaway's own random id> in its environment, and its
  children inherit it, the detached ones too. shepherdr-task's start leaves `_track` running in a session of its own, and
  it asks `hc get` every 5 s while the worker's terminal lives. Once a test removed its fake hc, that call fell
  through PATH to the real hc, which started a real herdr-core for the test's session: they ran for days. marked()
  finds a throwaway's processes by that id alone, never by a name or a command line (no pkill -f), and end() ends them.
- Service: one throwaway real service (AGENTS.md, "A throwaway real service"): a herdr-core session of its own, the
  service on its own port and data folder, its own task store and settings file, shepherdr-task and shepherdr-artifact
  wrappers that run this checkout's copies, and on close every process it started stopped, its folders removed, and
  the core's state folder (~/.local/state/herdr-core/<session>) removed when it made it.

    python3 test/throwaway.py service [--page PORT] [--port PORT] [--tree DIR]

  runs one until Ctrl-C (or SIGTERM), printing its port, token, data folder and how to reach its core.

Python only, no home_guard: the command keeps your real HOME, as the service needs (docs/develop.md). harness.py
imports it, under a test's throwaway HOME."""
import argparse
import json
import os
import pwd
import re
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
# the sessions that are never a throwaway's: Shepherdr's, each channel's and the Herdr app's, as layout.py names them
# (the list home_guard.py reads too: test_repo.py)
def _live_sessions():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_layout_sessions", os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mods", "tasks", "bin", "shepherdr_task", "layout.py"))
    layout = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(layout)
    return tuple(layout.STABLE_SESSIONS) + tuple(c["session"] for c in layout.CHANNELS.values())


LIVE_SESSIONS = _live_sessions()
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


def parse_ps(text, tag, me=None):
    """ps -axwwE's lines (macOS: each process's environment after its command, only this user's own) -> {pid: its
    words} of those whose environment carries `tag`. The words are the command's, then its environment's."""
    out, t = {}, tag.decode() if isinstance(tag, bytes) else tag
    for line in text.splitlines():
        pid, _, rest = line.strip().partition(" ")
        words = rest.split()
        if pid.isdigit() and int(pid) != me and t in words:
            out[int(pid)] = words
    return out


def _ps(tag):
    try:
        r = subprocess.run(["ps", "-axwwE", "-o", "pid=", "-o", "command="], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return {}
    return parse_ps(r.stdout, tag, os.getpid())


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
    left = set(found)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in left:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        until = time.time() + grace
        while time.time() < until and left & set(marked(token)):
            time.sleep(0.05)
        # only those that still carry the mark get KILL: a pid that ended meanwhile may be someone else's by now
        left &= set(marked(token))
        if not left:
            break
    return list(found.values())


def pinned_socket(config):
    """The one socket herdr-core's config names for every session (a top-level `socket = "…"`), or None: then every
    session, a throwaway one too, would reach the core there (shepherdr_task/base.py pinned_socket)."""
    try:
        with open(config) as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for ln in lines:
        ln = ln.strip()
        if ln.startswith("["):
            return None
        m = _PIN.match(ln)
        if m:
            return os.path.expanduser(m.group(1))
    return None


_PIN = re.compile(r"""^(?:socket|"socket"|'socket')\s*=\s*["']([^"']+)["']""")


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
    jobs: the service's background work (the scheduler's rounds), off by default: service/jobs.ts runs the installed
    shepherdr-task for them, not this checkout's.

    It keeps HOME (the account's, from the command; a test's throwaway one in a test) but nothing else of yours: its
    core is in a runtime folder of its own (`XDG_RUNTIME_DIR=<it> HC_SESSION=<session> hc ...` reaches it), with
    shepherdr-task's throwaway switch (SHEPHERDR_TASK_THROWAWAY); Shepherdr's own folders (settings, artifacts, the service's
    state) are under its root (SHEPHERDR_HOME), so a page's Delete never reaches your artifacts; and the service runs
    the wrappers (SHEPHERDR_HERDR_TASK, SHEPHERDR_HERDR_ARTIFACT). A herdr-core config that pins one socket for every
    session would put even a throwaway session on the live core: then it refuses to start."""

    def __init__(self, tree=ROOT, port=None, page=None, jobs=False, session=None):
        self.tree, self.page_port, self.jobs = tree, page, jobs
        self.token = new_id()
        self.session = session or f"ts{os.getpid()}{secrets.token_hex(2)}"
        assert self.session not in LIVE_SESSIONS and len(self.session) <= SESSION_MAX, self.session
        self.home = os.environ.get("HOME") or real_home()
        config = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(self.home, ".config"), "herdr-core", "config.toml")
        pin = pinned_socket(config)
        if pin:
            raise RuntimeError(f"herdr-core's config ({config}) pins one socket for every session ({pin}): a throwaway "
                               "session would reach the core there, so no throwaway service here")
        # SHEPHERDR_HOME alone moves every folder (layout.py Where.on_new), but a rollback sends them all back to ~/.herdr
        if os.path.lexists(os.path.join(self.home, ".herdr", ".layout-rollback")):
            raise RuntimeError("Shepherdr's layout is rolled back here (~/.herdr/.layout-rollback): its helpers would "
                               "use your own folders, so no throwaway service here")
        self.root = short_dir("shep-svc-")
        d = lambda *p: os.path.join(self.root, *p)  # noqa: E731
        self.bin, self.data, self.store, self.settings = d("bin"), d("data"), d("store"), d("settings.json")
        # Shepherdr's folders
        self.shep = d("shepherdr")
        for p in (self.bin, self.data, self.store, self.shep):
            os.makedirs(p)
        with open(self.settings, "w") as f:
            f.write("{}\n")
        # its core's sockets: a short folder of its own (shepherdr-task's throwaway switch needs one: base.throwaway_problem)
        self.run_dir = short_dir("shep-svr-")
        # Herdr's app home (the service's chat files: attachments, first messages, asks), inside the runtime folder:
        # the only app home of its own the switch lets its agents' shepherdr-task run hc with (base.own_app_home)
        self.app = os.path.join(self.run_dir, "herdr-app")
        os.makedirs(self.app)
        self.state = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(self.home, ".local", "state"),
                                  "herdr-core", self.session)
        # only a state folder it makes is its own to remove
        self.state_was = os.path.exists(self.state)
        self.port = port or free_port()
        self.service = self.live = self.log = None
        self.closed = False
        self._wrappers()

    def _wrappers(self):
        for name, path in (("shepherdr-task", "mods/tasks/bin/shepherdr-task"), ("shepherdr-artifact", "mods/artifacts/bin/shepherdr-artifact")):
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
             "SHEPHERDR_WEB": "off", "SHEPHERDR_DATA": self.data, "SHEPHERDR_TASK_STORE": self.store,
             "SHEPHERDR_TASK_SETTINGS": self.settings, "SHEPHERDR_NO_MIGRATE": "1", "SHEPHERDR_HOME": self.shep,
             "SHEPHERDR_HERDR_TASK": os.path.join(self.bin, "shepherdr-task"),
             "SHEPHERDR_HERDR_ARTIFACT": os.path.join(self.bin, "shepherdr-artifact"), "HERDR_APP_HOME": self.app,
             "XDG_RUNTIME_DIR": self.run_dir, "SHEPHERDR_TASK_THROWAWAY": "1", MARK: self.token}
        for k in ("XDG_STATE_HOME", "XDG_CONFIG_HOME"):
            if os.environ.get(k):
                e[k] = os.environ[k]
        if not self.jobs:
            e["SHEPHERDR_JOBS"] = "off"
        return {**e, **more}

    def socket(self):
        return os.path.join(self.run_dir, "herdr-core", f"{self.session}.sock")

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

    def own_folders(self):
        """None when its tree's service and helpers keep every folder under its root, else what doesn't. A checkout
        older than dmalis/shepherdr#530 reads SHEPHERDR_HOME only with a LAYOUT file there and falls back to ~/.herdr:
        its page would list and delete your real artifacts."""
        probe = ("import { isMigrated } from './core/paths.js';"
                 "console.log(isMigrated('', false, { SHEPHERDR_HOME: process.env.SHEPHERDR_HOME }))")
        r = subprocess.run(["bun", "-e", probe], cwd=self.tree, env=self.env(), capture_output=True, text=True, timeout=60)
        if r.stdout.strip() != "true":
            return f"its service keeps your own folders ({(r.stdout + r.stderr).strip()[-200:]})"
        a = subprocess.run([os.path.join(self.bin, "shepherdr-artifact"), "where"], cwd=self.root, env=self.env(),
                           capture_output=True, text=True, timeout=60)
        try:
            store = json.loads(a.stdout)["store"]
        except (ValueError, KeyError, TypeError):
            return f"its shepherdr-artifact didn't say where ({(a.stdout + a.stderr).strip()[-200:]})"
        if not store.startswith(self.shep + "/"):
            return f"its shepherdr-artifact keeps artifacts in {store}"
        return None

    def start(self, wait=60):
        why = self.own_folders()
        if why:
            raise RuntimeError(f"{self.tree} isn't safe to run as a throwaway: {why}. Run this checkout instead "
                               "(a before-shot swaps in the other build's web/dist).")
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
            if self._listens(self.page_port):
                raise RuntimeError(f"127.0.0.1:{self.page_port} is taken: pick another --page")
            log = os.path.join(self.root, "page.log")
            with open(log, "w") as out:
                # the page's proxy is the harness's own (this checkout's): a fresh install ships no web/demo
                self.live = subprocess.Popen(["bun", "web/demo/live.ts", str(self.port), self.token_file(), str(self.page_port)],
                                             cwd=ROOT, env=self.env(), stdin=subprocess.DEVNULL, stdout=out,
                                             stderr=subprocess.STDOUT, start_new_session=True)
            until = time.time() + 20
            while not self._listens(self.page_port):
                if self.live.poll() is not None or time.time() > until:
                    with open(log) as f:
                        raise RuntimeError(f"the page on 127.0.0.1:{self.page_port} didn't start: {f.read()[-1500:]}")
                time.sleep(0.2)
        return self

    @staticmethod
    def _listens(port):
        with socket.socket() as s:
            s.settimeout(1)
            return s.connect_ex(("127.0.0.1", port)) == 0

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
        stuck = None
        try:
            stop_group(self.live)
            stop_group(self.service)
            if self.log:
                self.log.close()
            # the rest first (shepherdr-task's detached ones), so nothing asks hc again and starts the core anew
            end(self.token, keep=is_core)
            stuck = stop_core(self.hc, lambda: socket_up(self.socket()))
        finally:
            # last resort, whatever went wrong above: what still carries its mark (a core that didn't stop, an agent
            # in one of its terminals)
            left = end(self.token)
        if stuck:
            raise RuntimeError(f"the throwaway core {self.session} didn't stop ({stuck}); ended {len(left)} of its "
                               f"processes; its folders stay: {self.root}")
        shutil.rmtree(self.root, True)
        shutil.rmtree(self.run_dir, True)
        if not self.state_was:
            shutil.rmtree(self.state, True)
        self.closed = True


def stop_core(hc, running, wait=10):
    """`hc server stop` on a throwaway session (hc names it), while its runtime folder is there, then a wait until its
    socket is gone. -> None once stopped (or never running), else why not."""
    if not running():
        return None
    try:
        r = hc("server", "stop", timeout=30)
        said = f"exit {r.returncode}, {(r.stderr or r.stdout).strip()[-200:]}"
    except subprocess.TimeoutExpired:
        said = "no answer in 30 s"
    for _ in range(int(wait * 10)):
        if not running():
            return None
        time.sleep(0.1)
    return f"hc server stop: {said}"


def main(argv=None):
    p = argparse.ArgumentParser(prog="throwaway.py", description="A throwaway real service, ended and removed on Ctrl-C.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("service", help="a throwaway real service on a herdr-core session of its own")
    s.add_argument("--port", type=int, help="the service's port (a free one by default)")
    s.add_argument("--page", type=int, help="also a page in front of it on 127.0.0.1:PAGE (web/demo/live.ts)")
    s.add_argument("--tree", default=ROOT, help="the checkout to run (this one)")
    s.add_argument("--jobs", action="store_true",
                   help="the service's background work too (its scheduler runs the installed shepherdr-task)")
    a = p.parse_args(argv)

    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        svc = Service(tree=os.path.abspath(a.tree), port=a.port, page=a.page, jobs=a.jobs)
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    try:
        with svc:
            print(f"A throwaway service on 127.0.0.1:{svc.port}, its core's session {svc.session}.\n"
                  f"  token:  {svc.token_file()}\n  data:   {svc.data}\n  store:  {svc.store}\n"
                  f"  hc:     XDG_RUNTIME_DIR={svc.run_dir} HC_SESSION={svc.session} hc ls\n"
                  + (f"  page:   http://127.0.0.1:{a.page}\n" if a.page else "")
                  + "Ctrl-C ends it and removes it all.", flush=True)
            while svc.service.poll() is None:
                time.sleep(1)
            print(f"The service ended on its own:\n{svc.service_log()}", file=sys.stderr)
            return 1
    except KeyboardInterrupt:
        print("Ended; its folders and its core's state are gone.", flush=True)
        return 0
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
