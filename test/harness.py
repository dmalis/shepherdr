"""The test harness: one supported way to run Shepherdr's real commands in a test, never near the live ones
(docs/develop.md, "The test harness"; dmalis/shepherdr#479, #410, #330, #276).

Import it after home_guard (which gives the run its throwaway HOME and TMPDIR). It has:

- Throwaway: one throwaway Shepherdr for a test. Its own task store, settings file, data folder, temp and runtime
  folders, a session name of its own, and a PATH whose hc, gh, claude, codex and shepherdr-task are stand-ins: herdr-core's
  CLI (test/flow/hc, which logs every call and every message an agent would get), GitHub's (test/flow/gh), agents that
  only say a version, and this checkout's shepherdr-task. shepherdr-task runs for real in it, add, start, status, ready and
  the rest, with SHEPHERDR_TASK_THROWAWAY=1 (base.not_real): nothing is patched. real_core=True puts a real throwaway
  herdr-core behind hc instead, its session named on every call.
- short_dir: a folder whose path is short enough for a unix socket (a macOS TMPDIR, or a task's, can be too long).
- as_person: the person's own terminal for code that tells an agent's terminal apart (bin/shepherdr's guard_refuses),
  so a test that fakes the real home isn't refused in a task's terminal and passes the same in CI.
- unguarded: a PATH without Shepherdr's guard folders.
- Service (test/throwaway.py): a throwaway real service and its core, ended and removed when it closes.

Everything a throwaway starts ends with it, on success, failure or interrupt (#530): each process it starts carries
its own mark (throwaway.MARK), shepherdr-task's detached ones too, and close() ends them, then stops a real core while its
runtime folder still exists. A throwaway a test never closed is closed when the run ends, and SIGTERM ends the run as
Ctrl-C does, so that still happens.

Never ask a throwaway core `hc server status` to see whether it stopped: herdr-core starts a stopped core for it
(#276). Throwaway.running() looks at its socket instead."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import atexit
import contextlib
import itertools
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

import throwaway
from throwaway import CORE_ROOM, LIVE_SESSIONS, SESSION_MAX, SOCKET_MAX, Service, free_port, socket_up, unguarded  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLOW = os.path.join(ROOT, "test", "flow")
# the marks Shepherdr puts on an agent's terminal (shepherdr_task/guard.py)
AGENT_MARKS = ("SHEPHERDR_GUARD_SESSION", "SHEPHERDR_GUARD_LIVE", "SHEPHERDR_GUARD_ASKED")
# every start limit a machine has (shepherdr_task/machine.py HOLD): a harness turns them all off, so a busy host (a 4-core
# CI runner) never queues a start and a test depends on the code, not the machine
START_LIMITS = ("start_load", "start_memory", "start_disk")

_made = []
# the throwaways not closed yet (a test that never closed its own, or an interrupt): closed when the run ends
_open = []
# each throwaway's own session name, even two with the same name's first letter
_count = itertools.count(1)


@atexit.register
def _remove_made():
    # runs before home_guard's end of run (registered later), so its check of the shared temp folder sees none of these
    for d in _made:
        shutil.rmtree(d, ignore_errors=True)


@atexit.register
def _close_open():
    # runs first (registered last): a core is stopped while its runtime folder (in _made) is still there
    for th in list(_open):
        try:
            th.close()
        except Exception as e:  # noqa: BLE001: said, and the next one still closed
            sys.stderr.write(f"\nA throwaway didn't close: {e}\n")


def _interrupted(signum, frame):
    raise KeyboardInterrupt(f"signal {signum}")


# SIGTERM ends a run as Ctrl-C does: with blocks close and _close_open runs (its default ends Python at once, so a
# test's throwaways kept running)
if threading.current_thread() is threading.main_thread() and signal.getsignal(signal.SIGTERM) == signal.SIG_DFL:
    signal.signal(signal.SIGTERM, _interrupted)


def short_dir(prefix="sh", room=CORE_ROOM + 1):
    """A new folder short enough to hold unix sockets `room` bytes below it (#330): under the temp folder the run
    started with (a task's own TMPDIR, which a reviewer's sandbox may write) when it fits, else today's TMPDIR, else
    /tmp. Removed when the run ends; remove it sooner yourself when you can."""
    for d in (home_guard.SHARED_TMP, tempfile.gettempdir(), "/tmp"):
        # the path's bytes, as the OS counts them: "<d>/<prefix><8 random>/" then the room
        if d and os.path.isabs(d) and len(os.fsencode(d)) + 1 + len(os.fsencode(prefix)) + 8 + room <= SOCKET_MAX:
            break
    p = tempfile.mkdtemp(prefix=prefix, dir=d)
    _made.append(p)
    return p


@contextlib.contextmanager
def as_person():
    """The person's own terminal: none of the marks Shepherdr puts on an agent's (SHEPHERDR_GUARD_*), only inside."""
    with mock.patch.dict(os.environ):
        for k in AGENT_MARKS:
            os.environ.pop(k, None)
        yield


class Throwaway:
    """One throwaway Shepherdr (see the module's words). Use it as a context manager, or call close().

    tree: the checkout whose shepherdr-task runs (this one by default). name: a short word, the start of its folders' and
    session's names. real_core: a real herdr-core behind hc, on a session of its own. settings: the settings file's
    "everywhere" part (Settings' keys; by default the start limits off and task worktrees under its own folder)."""

    AGENTS = ("claude", "codex")

    def __init__(self, tree=ROOT, name="t", real_core=False, settings=None, session=None):
        self.tree, self.name, self.real_core = tree, name, real_core
        self.closed = False
        # its own mark, on every process it starts (close() ends them)
        self.token = throwaway.new_id()
        # never one of the live ones: shepherdr-task refuses hc then (base.not_real)
        self.session = session or f"th{os.getpid()}{name[0]}{next(_count)}"
        assert self.session not in LIVE_SESSIONS, self.session
        assert len(os.fsencode(self.session)) <= SESSION_MAX, f"{self.session}: its socket wouldn't fit (SESSION_MAX)"
        # short: a throwaway core's socket may live under it
        self.root = tempfile.mkdtemp(prefix=f"th{name[0]}-")
        d = lambda *p: os.path.join(self.root, *p)  # noqa: E731
        self.bin, self.hcdir, self.store, self.data, self.tmp = d("bin"), d("hc"), d("store"), d("data"), d("tmp")
        self.settings, self.mark = d("settings.json"), d("agent-started")
        for p in (self.bin, self.hcdir, self.store, self.data, self.tmp, d("state"), d("config")):
            os.makedirs(p)
        # the run's own sockets (the service's one-copy lock, a throwaway core's): short and private
        self.run_dir = short_dir(f"thr{name[0]}-")
        self.port = free_port()
        self.gh_remote = None
        _open.append(self)
        self._stand_ins()
        self.write_settings(settings or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- setting up ----------------------------------------------------------------------------------------------

    def _stand_ins(self):
        for name in ("gh",) if self.real_core else ("hc", "gh"):
            shutil.copy(os.path.join(FLOW, name), os.path.join(self.bin, name))
            os.chmod(os.path.join(self.bin, name), 0o755)
        shutil.copy(os.path.join(FLOW, "whole.py"), self.bin)  # the stand-ins read and write their files whole with it
        # shepherdr-task for the service and for anything shepherdr-task runs again by name: this tree's
        self._script("shepherdr-task", f'exec "{sys.executable}" "{FLOW}/ht.py" "{self.tree}" "$@"')
        if self.before_rename():   # its own code calls the task CLI by the older name
            self._script("herdr-task", f'exec "{sys.executable}" "{FLOW}/ht.py" "{self.tree}" "$@"')  # old name on purpose
        # an agent: shepherdr-task's own looks at it get a version; in a real core's terminal it leaves a mark (so a test
        # knows this stand-in started, never an installed CLI) and only waits
        for agent in self.AGENTS:
            self._script(agent, f'[ -t 0 ] && {{ echo "$0" > "{self.mark}"; exec sleep 600; }}\necho 1.0.0')

    def before_rename(self):
        """Whether this tree is from before 3.2.27, when Shepherdr's own names said herdr- (rename.py)."""
        return not os.path.isdir(os.path.join(self.tree, "mods", "tasks", "bin", "shepherdr_task"))

    def _script(self, name, body):
        p = os.path.join(self.bin, name)
        with open(p, "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(p, 0o755)
        return p

    def worktrees(self):
        """Where this throwaway Shepherdr's task worktrees go: inside it, never the real worktrees folder."""
        return os.path.join(self.root, "worktrees")

    def write_settings(self, everywhere):
        """The settings file (SHEPHERDR_TASK_SETTINGS): {"everywhere": ...}, `everywhere` merged section by section over the
        harness's own (the start limits off, worktrees inside it). The worktree folder always stays inside."""
        out = {"machine": dict.fromkeys(START_LIMITS), "tasks": {}}
        for k, v in everywhere.items():
            out[k] = {**out[k], **v} if isinstance(out.get(k), dict) and isinstance(v, dict) else v
        out["tasks"] = {**(out["tasks"] if isinstance(out["tasks"], dict) else {}), "worktree_root": self.worktrees()}
        with open(self.settings, "w") as f:
            json.dump({"everywhere": out}, f)

    def env(self, **more):
        """Every variable that points Shepherdr at this throwaway one, its stand-ins first on PATH (a guard folder
        already on PATH stays there, a seatbelt)."""
        e = {"HOME": os.environ["HOME"], "PATH": f"{self.bin}:{os.environ.get('PATH', '/usr/bin:/bin')}",
             "LANG": "C.UTF-8", "TERM": "dumb", "TMPDIR": self.tmp, "TMP": self.tmp, "TEMP": self.tmp,
             "SHEPHERDR_SESSION": self.session, "HC_SESSION": self.session, "SHEPHERDR_NO_MIGRATE": "1",
             "SHEPHERDR_TASK_THROWAWAY": "1",
             "SHEPHERDR_TASK_STORE": self.store, "SHEPHERDR_TASK_SETTINGS": self.settings, "SHEPHERDR_TASK_GH": os.path.join(self.bin, "gh"),
             "SHEPHERDR_DATA": self.data, "SHEPHERDR_PORT": str(self.port), "SHEPHERDR_WEB": "off", "SHEPHERDR_JOBS": "off",
             "FLOW_HC_DIR": self.hcdir, "FLOW_GH_DIR": self.hcdir,
             "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_NAME": "Test",
             "GIT_COMMITTER_EMAIL": "test@example.invalid", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
             # the run's own state, config and runtime folders (a throwaway core's too): never the live session's.
             # shepherdr-task's throwaway switch needs the runtime folder: every session hc names lands in it
             "XDG_STATE_HOME": os.path.join(self.root, "state"), "XDG_CONFIG_HOME": os.path.join(self.root, "config"),
             "XDG_RUNTIME_DIR": self.run_dir,
             # its mark: every process started with this env, and theirs, are its own (close() ends them)
             throwaway.MARK: self.token}
        if self.gh_remote:
            e["FLOW_GH_REMOTE"] = self.gh_remote
        e = {**e, **more}
        if self.before_rename():   # its code reads each SHEPHERDR_<X> that 3.2.27 renamed by its older name
            e.update({"HERDR" + k[len("SHEPHERDR"):]: v for k, v in e.items() if k.startswith("SHEPHERDR_")})  # old name on purpose
        return e

    def repo(self, name=None, github=False):
        """A scratch git repo with one commit on main, named uniquely (a task's worktree folder is named after it).
        github: its origin reads as github.com/flow/shop (tasks then get worktrees and pull requests), and pushes go to
        a bare repo here, which the fake gh merges into."""
        path = os.path.join(self.root, name or f"shop-{os.getpid()}")
        os.makedirs(path)
        git = lambda *a, cwd=path: subprocess.run(["git", *a], cwd=cwd, env=self.env(), check=True, capture_output=True)  # noqa: E731
        git("init", "-q", "-b", "main")
        with open(os.path.join(path, "README"), "w") as f:
            f.write("a scratch repo\n")
        git("add", "-A")
        git("commit", "-q", "-m", "First")
        if github:
            self.gh_remote = os.path.join(self.root, "remote.git")
            git("init", "-q", "--bare", "-b", "main", self.gh_remote, cwd=self.root)
            git("remote", "add", "origin", "https://github.com/flow/shop.git")
            git("config", f"url.{self.gh_remote}.insteadOf", "https://github.com/flow/shop.git")
            git("push", "-q", "-u", "origin", "main")
        return path

    def terminal(self, address, **record):
        """A live terminal on the fake core (an Assistant: labels={"shepherdr.role": "coordinator", ...})."""
        path = os.path.join(self.hcdir, "state.json")
        try:
            with open(path) as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {"next": 1, "terminals": {}}
        state["terminals"][address] = {
            "address": address, "name": address, "state": "live", "status": {"state": "idle"}, "turn": 1, "status_ms": 0,
            "created_ms": 0, "cols": 80, "rows": 24, "cwd": self.root, "argv": ["claude"], "parent": None, "labels": {},
            **record}
        tmp = f"{path}.{os.getpid()}.tmp"  # whole at once: the fake core reads it meanwhile (#585)
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.replace(tmp, path)
        return address

    def add_assistant(self, space="sp1", address="a1", cwd=None):
        """A space's Assistant on the fake core: a live, idle coordinator terminal."""
        return self.terminal(address, name="assistant", cwd=cwd or self.root,
                             labels={"shepherdr.role": "coordinator", "shepherdr.coordinator.space": space})

    # ---- running -------------------------------------------------------------------------------------------------

    def ht(self, *args, cwd=None, terminal=None, timeout=120):
        """This tree's shepherdr-task, for real, in this throwaway Shepherdr. terminal: called from that terminal (an
        Assistant's or a worker's, HC_TERMINAL_ID). -> {"code", "out", "err"}"""
        env = self.env(**({"HC_TERMINAL_ID": terminal} if terminal else {}))
        p = subprocess.run([sys.executable, os.path.join(FLOW, "ht.py"), self.tree, *args], cwd=cwd or self.root, env=env,
                           capture_output=True, text=True, timeout=timeout)
        return {"code": p.returncode, "out": p.stdout, "err": p.stderr}

    def hc(self, *args, timeout=60):
        """hc on this throwaway session, named on the call (the fake one, or real_core's)."""
        return subprocess.run(["hc", *args], env=self.env(), capture_output=True, text=True, timeout=timeout)

    def _jsonl(self, name):
        """The fake core's log, its whole lines parsed: a last line without its newline is still being written, left
        for the next read (test/flow/whole.py's lines())."""
        try:
            with open(os.path.join(self.hcdir, name)) as f:
                return [json.loads(line) for line in f if line.endswith("\n") and line.strip()]
        except OSError:
            return []

    def calls(self):
        """Every call the fake hc was given: [{"argv": [...], ...}]."""
        return self._jsonl("calls.jsonl")

    def sends(self):
        """Every message an agent would have received from the fake hc: an `hc send` ({"to", "text"}) or a terminal
        started for it (`hc run`: its argv, labels and parent)."""
        return self._jsonl("sends.jsonl")

    def terminals(self):
        """The fake core's terminals now: {address: record}."""
        try:
            with open(os.path.join(self.hcdir, "state.json")) as f:
                return json.load(f).get("terminals", {})
        except (OSError, ValueError):
            return {}

    def tasks(self):
        """Every task in the store's lists."""
        out = []
        for name in sorted(os.listdir(self.store)):
            if name.endswith(".json") and not name.startswith("."):
                with open(os.path.join(self.store, name)) as f:
                    d = json.load(f)
                out += d.get("tasks", []) if isinstance(d, dict) else []
        return out

    def socket(self):
        """real_core: where the throwaway core listens."""
        return os.path.join(self.run_dir, "herdr-core", f"{self.session}.sock")

    def running(self):
        """real_core: whether the throwaway core runs, by its socket. Never `hc server status`: that starts it (#276)."""
        return socket_up(self.socket())

    def marked(self):
        """{pid: argv} of every process it started that still runs (its mark; throwaway.marked)."""
        return throwaway.marked(self.token)

    def close(self):
        """Ends every process it started, stops a real throwaway core, then removes every folder, in that order (#530):
        shepherdr-task's detached ones first (`_track` asks hc every 5 s: with the fake hc gone, the real one would start a
        core for this session, and a real core stopped would start again), then the core while its runtime folder is
        there, then, as the last resort, whatever still carries its mark. A core that won't stop raises, and its
        folders stay (its socket with them) so the failure can be seen."""
        if self.closed:
            return
        stuck = None
        try:
            throwaway.end(self.token, keep=throwaway.is_core)
            if self.real_core:
                # only the throwaway session, named on the call
                stuck = throwaway.stop_core(self.hc, self.running, wait=5)
        finally:
            # last resort, whatever went wrong above
            left = throwaway.end(self.token)
        if stuck:
            raise RuntimeError(f"the throwaway core {self.session} didn't stop ({stuck}; {len(left)} of its processes "
                               f"ended); its socket: {self.socket()}")
        self.closed = True
        if self in _open:
            _open.remove(self)
        shutil.rmtree(self.root, True)
        shutil.rmtree(self.run_dir, True)
