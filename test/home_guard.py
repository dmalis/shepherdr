"""Every test runs on a throwaway home, never the person's (SHEP-147). Each test file imports this first.

On import: HOME is a throwaway folder for the whole run (so `~` in a test, a program it runs, or the shepherdr-task it
starts lands there), and the agent's own terminal and chat (HC_TERMINAL_*, SHEPHERDR_BROWSER_TASK and the rest) are
dropped, so nothing reaches the real herdr-core, the real chat's question hook (~/.local/share/shepherdr-tools/ask/ask-hook.sh)
or its cards. shepherdr-task itself refuses hc and herdr-app on a changed HOME (base.not_real).

Then a Python audit hook fails a test at once, with what it touched, when it opens a file in the real home's Herdr
folders, or starts a program with the real HOME (or none, which falls back to it).

A core never takes a live session's name (dmalis/shepherdr#899): herdr-core's socket is `<XDG_RUNTIME_DIR>/herdr-core/
<session>.sock`, whatever HOME is, so a core a test starts without a runtime folder of its own listens in the real one
and, under `shepherdr` or `shepherdr-insiders`, holds the live session's name after its throwaway HOME is gone. Three
layers: the run's XDG_RUNTIME_DIR is a folder of its own (every program a test starts inherits it); a test that starts
hc or herdr-core for a live session in the real runtime folder fails at once (the audit hook below); and after every
test, a herdr-core that appeared during it, on a live session in the real runtime folder, fails that test and is named
(a grandchild the hook can't see: the installer's, a scheduler's). Nothing here ends a process by its pid: at the run's
end each core still listening in the run's own runtime folder is asked to stop through its own socket (`hc server stop`
with that folder), and one that still answers is reported and fails the run."""
import atexit
import os
import pwd
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _real_home():
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return os.path.expanduser("~")


REAL = os.path.realpath(_real_home())
# The person's Herdr and Shepherdr state: data, settings, the synced question hook, chat cards, agents' own configs.
REAL_DIRS = [os.path.join(REAL, p) for p in (
    ".herdr", ".config/herdr-app", ".config/herdr-core", ".config/shepherdr", ".local/share/herdr", ".local/share/shepherdr-tools",
    ".local/share/shepherdr", ".local/state/herdr-core", ".local/state/shepherdr", ".cache/shepherdr", ".shep-tmp",
    ".claude", ".codex")]
# Every task's temp folder on this machine's disk (task_tmp.SCRATCH, #216): the person's too, though not in the home.
SCRATCH = os.path.realpath("/var/tmp/shepherdr")
# What the person's environment points at its own terminal, chat and agent with.
DROP = ("HC_TERMINAL_SOCKET", "HC_TERMINAL_ID", "HC_SCOPE", "HC_SOCKET", "HC_SESSION", "SHEPHERDR_BROWSER_TASK",
        "SHEPHERDR_ASK_CHAINED", "HERDR_APP_HOME", "HERDR_BROWSER_TASK", "HERDR_BROWSER_SPACE", "HERDR_GUARD_SESSION", "HERDR_ASK_CHAINED", "SHEPHERDR_HOME", "SHEPHERDR_DATA", "SHEPHERDR_TASK_STORE",
        "SHEPHERDR_TASK_SETTINGS", "SHEPHERDR_ANALYTICS_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME",
        "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN")


class RealHome(AssertionError):
    pass


def _inside(path, dirs):
    p = os.path.realpath(path)
    return any(p == d or p.startswith(d + os.sep) for d in dirs)


def touches(path):
    """Whether opening this path reaches the person's real Herdr state (this repo's own files don't count: a worktree
    lives under ~/.local/share/shepherdr)."""
    if not isinstance(path, (str, bytes, os.PathLike)):
        return False
    path = os.fsdecode(path)
    if not os.path.isabs(path):
        path = os.path.join(os.getcwd(), path)
    return _inside(path, REAL_DIRS + [SCRATCH]) and not _inside(path, [os.path.realpath(ROOT)] + OWN)


# The run's own temp folders, the only other real-home paths a test may open. A task's TMPDIR is its own folder under
# SCRATCH or ~/.shep-tmp (older copies: the cache folder's tmp/; #216), so a run in a task makes its shep-run-*
# folder inside a guarded folder. Kept here: the temp folder the run started from, only when it is one task's folder
# (where its links lead: right inside one of those three, never that folder, another guarded one or the home), and the
# shep-run-* folder the run made (where its links lead), named in RUN_VAR for the programs it starts.
OWN = []
CACHE = os.path.join(".cache", "shepherdr")  # older copies' task_tmp.roots(): the cache root's tmp/<task>
TASK_TMP = ".shep-tmp"  # task_tmp.root() on macOS: ~/.shep-tmp/<task>


def own(shared=None, run=None):
    if shared:
        p = os.path.realpath(shared)
        tasks = [os.path.join(d, "tmp") for d in REAL_DIRS if d.endswith(os.sep + CACHE)]
        tasks += [d for d in REAL_DIRS if d.endswith(os.sep + TASK_TMP)] + [SCRATCH]
        if os.path.dirname(p) in tasks:
            OWN.append(p)
    if run:
        p = os.path.realpath(run)
        if os.path.basename(p).startswith(RUN_PREFIX):
            OWN.append(p)


# The person's installed commands (shepherdr-task's zipapp and the links beside it): a test may read them, never write
# them. One once replaced the real ~/.local/bin/shepherdr-task (SHEP-227), and a copy changed under running shepherdr-tasks
# broke their imports (SHEP-259).
REAL_BIN = [os.path.join(REAL, ".local", "bin")]
_WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def writes_bin(path):
    if not isinstance(path, (str, bytes, os.PathLike)):
        return False
    path = os.fsdecode(path)
    if not os.path.isabs(path):
        path = os.path.join(os.getcwd(), path)
    # the folder itself, not where a link in it leads: ~/.local/bin/shepherdr-task may lead into this repo
    d, base = os.path.split(path)
    return _inside(os.path.join(os.path.realpath(d), base), REAL_BIN) or _inside(d, REAL_BIN)


# ---- a core never takes a live session's name (dmalis/shepherdr#899) ----------------------------------------------
class RealCore(AssertionError):
    pass


from live_sessions import LIVE_SESSIONS  # noqa: E402  (layout.py's list, the one throwaway.py reads too)
CORE_PROGRAMS = ("hc", "herdr-core")
RUNTIME_NAME = re.compile(r"^rt(\d+)-")   # a run's own runtime folder: rt<pid>-<random>, short so a socket fits in it
SOCKET_ROOM = len("/herdr-core/") + 24 + len(".holder.12345678.sock")   # the longest socket name below a runtime folder
SOCKET_MAX = 103   # a unix socket's path on macOS (107 on Linux)


def _own_runtime(path, run=None):
    run = run or os.environ.get(RUN_VAR)
    p = os.path.realpath(path)
    return bool(RUNTIME_NAME.match(os.path.basename(p))) or bool(run and _inside(p, [os.path.realpath(run)]))


def _default_runtime(env):
    """The folder herdr-core puts its sockets in: XDG_RUNTIME_DIR when absolute, else /run/user/<uid> (as
    shepherdr_task/channel_core.py's xdg()). The real one, unless the run set its own (a nested run keeps the real one)."""
    r = env.get("XDG_RUNTIME_DIR")
    if r and os.path.isabs(r) and not _own_runtime(r, env.get(RUN_VAR)):
        return r
    return f"/run/user/{os.getuid()}"



def in_real_runtime(runtime):
    """Whether a core with this XDG_RUNTIME_DIR (None: unset) listens in the real runtime folder."""
    r = runtime if runtime and os.path.isabs(runtime) else f"/run/user/{os.getuid()}"
    return os.path.realpath(r) == os.path.realpath(REAL_RUNTIME)


def _program_is_a_fake(program):
    """A script a test wrote (in the run's folders or the temp folder) answering to hc: it starts no core."""
    try:
        p = os.path.realpath(shutil.which(os.fsdecode(program)) or os.fsdecode(program))
    except (OSError, TypeError, ValueError):
        return False
    roots = [os.path.realpath(d) for d in (os.environ.get(RUN_VAR), tempfile.gettempdir(), SHARED_TMP) if d]
    return _inside(p, roots)


def _core_call(args):
    """The audit hook's check of a started program (the subprocess.Popen event's args): RealCore when it is hc or
    herdr-core for a live session with no runtime folder of its own."""
    argv = args[1] if len(args) > 1 and args[1] else []
    if not argv or os.path.basename(os.fsdecode(argv[0])) not in CORE_PROGRAMS:
        return
    env = args[3] if len(args) > 3 and args[3] is not None else os.environ
    get = (lambda k: env.get(k) if k in env else env.get(k.encode())) if hasattr(env, "get") else (lambda k: None)
    session = get("HC_SESSION") or "default"
    session = os.fsdecode(session)
    runtime = get("XDG_RUNTIME_DIR")
    runtime = os.fsdecode(runtime) if runtime else None
    if session in LIVE_SESSIONS and in_real_runtime(runtime) and not _program_is_a_fake(argv[0]):
        raise RealCore(f"a test ran {os.fsdecode(argv[0])} for the live session {session} with "
                       f"{'the real' if runtime else 'no'} XDG_RUNTIME_DIR: a core would listen in the real runtime "
                       f"folder under the live session's name. Give it the run's own XDG_RUNTIME_DIR, "
                       f"{os.environ.get('XDG_RUNTIME_DIR')} (test/home_guard.py)")


def pids():
    """Every process id now (None where there is no /proc)."""
    try:
        return {int(n) for n in os.listdir("/proc") if n.isdigit()}
    except OSError:
        return None


def _proc(pid):
    """(comm, environment, command line) of one process, or None when it is gone or isn't ours to read."""
    try:
        with open(f"/proc/{pid}/comm") as f:
            comm = f.read().strip()
        if comm != "herdr-core":
            return None
        with open(f"/proc/{pid}/environ", "rb") as f:
            env = dict(kv.split(b"=", 1) for kv in f.read().split(b"\0") if b"=" in kv)
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().replace(b"\0", b" ").decode(errors="replace").strip()
    except (OSError, ValueError):
        return None
    return comm, {k.decode(errors="replace"): v.decode(errors="replace") for k, v in env.items()}, cmd


def _parent(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def _ours(pid, env):
    """Whether this run started the process: a child of it (however deep), or one whose HOME, TMPDIR or run mark is in
    the run's own folder (a core detaches from what started it). Another run's, beside this one, is never ours."""
    run = os.environ.get(RUN_VAR)
    if run:
        mine = [os.path.realpath(run)]
        if any(env.get(k) and _inside(env[k], mine) for k in ("HOME", "TMPDIR", RUN_VAR)):
            return True
    me, p = os.getpid(), pid
    for _ in range(64):
        p = _parent(p)
        if p == me:
            return True
        if p <= 1:
            break
    return False


def leaked_cores(before):
    """The herdr-core processes this run started since `before` (pids()) on a live session in the real runtime folder,
    from a throwaway HOME: [{pid, session, home, command}]. The live ones (the real HOME) and another run's are not
    this test's."""
    now = pids()
    if before is None or now is None:
        return []
    out = []
    for pid in sorted(now - before):
        got = _proc(pid)
        if not got:
            continue
        _, env, cmd = got
        session = env.get("HC_SESSION") or "default"
        home = env.get("HOME", "")
        if session in LIVE_SESSIONS and in_real_runtime(env.get("XDG_RUNTIME_DIR")) \
                and os.path.realpath(home or "/nonexistent") != REAL and _ours(pid, env):
            out.append({"pid": pid, "session": session, "home": home, "command": cmd})
    return out


STOP_WAIT = 10.0   # seconds a core gets to go after its `server stop`


def run_sockets(runtime):
    """The sockets in the run's own runtime folder: ([(path, session)], [paths that are not what they seem]).
    A socket counts only when it is itself in <runtime>/herdr-core, with no link on the way (its realpath is its own
    path): a link, which could lead to a live core's socket, is never followed, only reported. session is None for
    a holder's socket (it goes with its core)."""
    top = os.path.realpath(runtime)
    d = os.path.join(runtime, "herdr-core")
    if not os.path.lexists(d):
        return [], []
    if os.path.realpath(d) != os.path.join(top, "herdr-core"):
        return [], [d]
    socks, odd = [], []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return [], [d]
    for n in names:
        if not n.endswith(".sock"):
            continue
        p = os.path.join(d, n)
        if os.path.realpath(p) != os.path.join(top, "herdr-core", n):
            odd.append(p)
        else:
            socks.append((p, None if ".holder." in n else n[:-len(".sock")]))
    return socks, odd


def present(path):
    """Whether the socket may still be answering: false only when it is plainly gone (no such file, or nothing
    listens: connection refused). A timeout or any other error can't tell, so it counts as there."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        s.connect(path)
        return True
    except (FileNotFoundError, ConnectionRefusedError):
        return False
    except OSError:
        return True
    finally:
        s.close()


def hold_socket(path, session, runtime, link):
    """A name for the socket at path that a link put at path later can't redirect: a hard link to the socket itself,
    in a folder only this run writes (dmalis/shepherdr#899), the same on Linux and macOS. It is made without following
    a link, and kept only if it is a socket and path still passes run_sockets' check as the very same file; else
    OSError, and nothing is held. -> link."""
    os.link(path, link, follow_symlinks=False)
    try:
        held = os.lstat(link)
        if not stat.S_ISSOCK(held.st_mode) or (path, session) not in run_sockets(runtime)[0] \
                or not os.path.samestat(held, os.lstat(path)):
            raise OSError("no longer the socket that was checked")
    except BaseException:
        os.unlink(link)
        raise
    return link


def stop_run_cores(runtime):
    """At the run's end: each core that still listens in this run's own runtime folder is asked to stop through its own
    socket and given STOP_WAIT seconds to go. `hc server stop` runs with nothing but PATH, the session, that runtime
    folder, a HOME and XDG_CONFIG_HOME that are empty folders inside it (so no config of the person's is read), and
    HC_SOCKET set to a hard link to the socket it checked (hold_socket), so neither a config nor a link swapped in at
    the socket's path afterwards can send it to another core. Nothing is looked up or signalled by pid, no link is
    followed, and a socket outside the run's folder can't be reached this way, so a live core never is.
    -> (the sockets it asked, the leftovers: those still there, or links and unreadable folders, what the stop said
    about each, also for one that was gone by the end)."""
    if not runtime or in_real_runtime(runtime):
        return [], [], {}
    socks, odd = run_sockets(runtime)
    asked, said = [], {}
    hc = shutil.which("hc")
    for n, (path, session) in enumerate(socks):
        try:
            if not session or not present(path):
                continue
            asked.append(path)
            if not hc:
                said[path] = "no hc on PATH to ask it"
                continue
            home = tempfile.mkdtemp(prefix="h", dir=runtime)
            try:
                link = hold_socket(path, session, runtime, os.path.join(home, f"s{n}.sock"))
            except OSError as e:
                said[path] = f"{e}: not followed"
                continue
            env = {"PATH": os.environ.get("PATH", ""), "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
                   "XDG_RUNTIME_DIR": runtime, "HC_SESSION": session, "HC_SOCKET": link}
            r = subprocess.run([hc, "server", "stop"], env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30, text=True)
            if r.returncode:
                said[path] = (r.stdout or f"hc server stop exited {r.returncode}").strip()[:300]
        except (OSError, subprocess.SubprocessError) as e:
            said[path] = f"hc server stop failed: {e}"
    deadline = time.time() + STOP_WAIT
    while time.time() < deadline and any(present(p) for p, _ in run_sockets(runtime)[0]):
        time.sleep(0.1)
    socks, odd = run_sockets(runtime)
    for p in odd:
        said.setdefault(p, "a link or an unreadable folder, not followed")
    return asked, [p for p, _ in socks if present(p)] + odd, said


def _guarded_run(run):
    def guarded(self, result=None):
        before = pids()
        out = run(self, result)
        found = leaked_cores(before)
        if found:
            names = "; ".join(f"pid {c['pid']} (HOME {c['home'] or 'none'})" for c in found)
            err = RealCore(f"{self.id()} started a herdr-core on the live session {found[0]['session']} in the real "
                           f"runtime folder {REAL_RUNTIME}: {names}. It would hold that session's name after the test "
                           "(dmalis/shepherdr#899). It is still running (nothing here stops a process by its pid): stop it, "
                           "and give what started it the run's own XDG_RUNTIME_DIR "
                           f"({os.environ.get('XDG_RUNTIME_DIR')}) (test/home_guard.py)")
            (result if result is not None else out).addError(self, (RealCore, err, None))
        return out
    guarded.__wrapped__ = run
    return guarded


if not hasattr(unittest.TestCase.run, "__wrapped__"):
    unittest.TestCase.run = _guarded_run(unittest.TestCase.run)


def short_runtime(run):
    """A folder of its own for sockets, short enough for a unix socket in it: beside the run's folder in the temp
    folder the run started with (a task's own, which a sandbox may write), else the temp folder, else /tmp, as
    harness.short_dir does. Removed with the run (runtime_cleanup). Never the real one: a run that finds no room still
    gets a folder inside its own, too long for a socket, so a core there fails loudly."""
    prefix = f"rt{os.getpid()}-"   # the pid: a killed run's folder is found and removed by the next run
    for d in (SHARED_TMP, tempfile.gettempdir(), "/tmp"):
        if d and os.path.isabs(d) and len(os.fsencode(d)) + 1 + len(prefix) + 8 + SOCKET_ROOM <= SOCKET_MAX:
            try:
                return tempfile.mkdtemp(prefix=prefix, dir=d)
            except OSError:
                continue
    p = os.path.join(run, "rt")
    os.mkdir(p, 0o700)
    return p


# ---- the run's own temp folder (dmalis/shepherdr#216) ------------------------------------------------------------
# Like pytest's basetemp or Bazel's TEST_TMPDIR: one folder per run (shep-run-<pid>-*), removed at its end, and one a
# killed run left (its process gone, untouched an hour) removed when the next run starts. Then the shared temp folder
# is checked: a shep-* entry the run added there (a test that wrote past TMPDIR) fails it, by name. When another run
# shared the temp folder meanwhile (a live shep-run-*, or an older checkout's run, which made OLD_RUN_FOLDERS there),
# whose entry it is can't be told: the check only warns. test/preload.ts does the same for the Bun tests.
RUN_PREFIX = "shep-run-"
RUN_VAR = "SHEPHERDR_TEST_RUN"  # set in a run: a program it starts that imports this again keeps the run's folders
# what only a run's own setup made in the shared temp folder before #216: an older checkout's run is live beside this one
OLD_RUN_FOLDERS = ("shep-test-home-", "shep-data-", "shep-app-", "shep-hc-")
STALE_RUN_S = 3600
TEMP_VARS = ("TMPDIR", "TMP", "TEMP")
_RUN_NAME = re.compile(r"^shep-run-(\d+)-")


def shep_entries(folder):
    """The shep-* names in a temp folder, runs' own folders (shep-run-*) left out."""
    try:
        return {n for n in os.listdir(folder) if n.startswith("shep-") and not n.startswith(RUN_PREFIX)}
    except OSError:
        return set()


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # someone else's: alive
        return True
    return True


def _touched(p):
    """When a run's folder last changed: its tmp/ changes with every folder a test makes there."""
    return max((os.stat(x).st_mtime for x in (p, os.path.join(p, "tmp")) if os.path.exists(x)), default=0)


def other_runs(folder, me):
    """The other runs whose folders are in `folder` and whose process still runs (or, unnamed, changed lately)."""
    out = []
    try:
        names = [n for n in os.listdir(folder) if n.startswith(RUN_PREFIX)]
    except OSError:
        return out
    for n in names:
        m = _RUN_NAME.match(n)
        pid = int(m.group(1)) if m else None
        if pid == me:
            continue
        try:
            live = _alive(pid) if pid else time.time() - _touched(os.path.join(folder, n)) < STALE_RUN_S
        except OSError:
            continue
        if live:
            out.append(n)
    return out


def clean_stale_runs(folder, me):
    """Removes the folders of runs that were killed before their end: their process is gone and they haven't changed
    for STALE_RUN_S (a live run in another pid namespace, a sandbox's, still changes)."""
    gone = []
    try:
        names = [n for n in os.listdir(folder) if n.startswith(RUN_PREFIX) or RUNTIME_NAME.match(n)]
    except OSError:
        return gone
    for n in names:
        p = os.path.join(folder, n)
        m = _RUN_NAME.match(n) or RUNTIME_NAME.match(n)
        pid = int(m.group(1)) if m else None
        try:
            if pid == me or (pid and _alive(pid)) or time.time() - _touched(p) < STALE_RUN_S or os.path.islink(p):
                continue
        except OSError:
            continue
        shutil.rmtree(p, ignore_errors=True)
        gone.append(n)
    return gone


# The temp folder the run started with (a task's own, short), before TMPDIR moved into the run's: a test whose sockets
# need a short path makes its folder there and removes it itself (test_flow.py run_root). None in a program a run started.
SHARED_TMP = None


def start_run(own_home=True):
    """Makes this run's folder (TMPDIR inside it, and HOME when own_home) and removes it when the run ends."""
    global SHARED_TMP
    shared = SHARED_TMP = tempfile.gettempdir()
    me = os.getpid()
    own(shared=shared)
    clean_stale_runs(shared, me)
    before = shep_entries(shared)
    shared_with = bool(other_runs(shared, me))
    run = tempfile.mkdtemp(prefix=f"{RUN_PREFIX}{me}-")
    own(run=run)
    home, tmp = os.path.join(run, "home"), os.path.join(run, "tmp")
    os.mkdir(home, 0o700)
    os.mkdir(tmp, 0o700)
    # dmalis/shepherdr#899: a folder of its own for every core a test (or a program it starts) starts, never the real one
    rt = short_runtime(run)
    os.environ["XDG_RUNTIME_DIR"] = rt
    if own_home:
        os.environ["HOME"] = home
    for v in TEMP_VARS:
        os.environ[v] = tmp
    os.environ[RUN_VAR] = run
    # dmalis/shepherdr#599: a saved task list's folders are confirmed up to this run's own folder, never the guarded
    # temp folder above it
    os.environ["SHEPHERDR_TASK_SYNC_TOP"] = run
    tempfile.tempdir = None  # gettempdir() reads TMPDIR again
    atexit.register(end_run, run, shared, before, me, shared_with=shared_with, runtime=rt)
    return run


def end_run(run, shared, before, pid, exit=os._exit, shared_with=False, runtime=None):
    """At the run's end (only in the process that made it): its folder goes, then a shep-* entry it left in the
    shared temp folder fails the run, or only warns when another run shared that folder meanwhile."""
    if os.getpid() != pid:
        return None
    if runtime:   # the run's runtime folder (short_runtime): its cores are stopped before either folder goes
        asked, still, said = stop_run_cores(runtime)
        if asked or still:
            told = lambda ps: "; ".join(f"{p} ({said[p]})" for p in ps if said.get(p))
            if still:
                what = "still there after its stop: " + "; ".join(p + (f" ({said[p]})" if said.get(p) else "") for p in still)
            else:
                what = "stopped at the run" + chr(39) + "s end"
            if told([p for p in said if p not in still]):   # a stop's own words (a guard's refusal) stay, gone socket or not
                what += f"; its stop said: {told([p for p in said if p not in still])}"
            sys.stderr.write(f"\nA test left herdr-core running in the run's runtime folder ({', '.join(asked + still)}): "
                             f"{what}. Stop what a test starts when it ends (test/home_guard.py).\n")
            sys.stderr.flush()
    shutil.rmtree(run, ignore_errors=True)
    if runtime:
        shutil.rmtree(runtime, ignore_errors=True)
    left = sorted(shep_entries(shared) - before)
    if runtime and still:
        exit(1)   # a core that would not stop fails the run
        return left
    if not left:
        return left
    shared_with = shared_with or bool(other_runs(shared, pid)) or any(n.startswith(OLD_RUN_FOLDERS) for n in left)
    sys.stdout.flush()
    names = f"{', '.join(left[:10])}{' …' if len(left) > 10 else ''}"
    if shared_with:
        sys.stderr.write(f"\nNew in {shared} during this test run, with another run beside it, so maybe not this "
                         f"run's: {names} (test/home_guard.py).\n")
        sys.stderr.flush()
        return left
    sys.stderr.write(f"\nThis test run left {len(left)} folder(s) in {shared}: {names}. Make them under the run's "
                     "own TMPDIR, or remove them when the test ends (test/home_guard.py).\n")
    sys.stderr.flush()
    exit(1)
    return left


# Feedback 66b22543d2: our variables were HERDR_<x> before 3.2.27 (Herdr's own keep theirs: shepherdr_task/rename.py).
OLD_ON_PURPOSE = "SHEPHERDR_TEST_OLD_NAMES"
_OLD_VAR = re.compile(r"^HERDR_(?!APP_HOME$|RELEASES_URL$)([A-Z][A-Z0-9_]*)$")


def _old_name(env):
    """An old name of ours set in env without its new one beside it -> (old, new), else None. A test of an older
    install's terminal sets one on purpose, and says so: OLD_ON_PURPOSE in the same env."""
    names = {os.fsdecode(k) for k in env.keys()} if hasattr(env, "keys") else set()
    if OLD_ON_PURPOSE in names:
        return None
    for k in sorted(names):
        m = _OLD_VAR.match(k)
        if m and "SHEPHERDR_" + m.group(1) not in names:
            return k, "SHEPHERDR_" + m.group(1)
    return None


def _audit(event, args):
    if event == "open":
        if touches(args[0]):
            raise RealHome(f"a test opened {args[0]} in the real home: use a throwaway folder (test/home_guard.py)")
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        if flags & _WRITES and writes_bin(args[0]):
            raise RealHome(f"a test wrote {args[0]}, the person's installed command: use a throwaway folder "
                           "(test/home_guard.py)")
    elif event in ("os.rename", "os.remove", "os.symlink", "os.chmod", "os.truncate", "os.link", "os.unlink"):
        # a link's or a hard link's target (its first argument) is only read
        for p in (args[1:2] if event in ("os.symlink", "os.link") else args[:2]):
            if writes_bin(p):
                raise RealHome(f"a test changed {p}, the person's installed command ({event}): use a throwaway folder "
                               "(test/home_guard.py)")
    elif event == "subprocess.Popen":
        _core_call(args)
        env = args[3] if len(args) > 3 and args[3] is not None else os.environ
        old = _old_name(env)
        if old:
            raise RealHome(f"a test ran {args[1]!r} with {old[0]} set: {old[0]} is the old name of {old[1]}, and it reads only "
                           f"{old[1]}, so it falls back to the real default. Set {old[1]} (test/home_guard.py)")
        home = env.get("HOME") if hasattr(env, "get") else None
        if home is None:
            home = env.get(b"HOME") if hasattr(env, "get") else None
        if not home or os.path.realpath(os.fsdecode(home)) == REAL:
            raise RealHome(f"a test ran {args[1]!r} with {'the real' if home else 'no'} HOME: give it a throwaway "
                           "HOME (test/home_guard.py)")


# the runtime folder herdr-core would use without the run's own (read before start_run sets it)
REAL_RUNTIME = _default_runtime(os.environ)
for k in DROP:
    os.environ.pop(k, None)
if not os.environ.get(RUN_VAR):
    # dmalis/shepherdr#216: the run's temp folder (TMPDIR, TMP, TEMP), and its throwaway HOME unless the caller gave
    # one, in one folder of its own, removed when the run ends, so the many folders its tests make never pile up in
    # the shared temp folder (they once filled a tmpfs's inodes). The programs a test starts inherit both.
    start_run(own_home=os.path.realpath(os.environ.get("HOME") or REAL) == REAL)
else:
    own(run=os.environ[RUN_VAR])
# git commits in throwaway repos need a name; the real ~/.gitconfig is out of reach now
for k, v in (("GIT_AUTHOR_NAME", "Test"), ("GIT_AUTHOR_EMAIL", "test@example.invalid"),
             ("GIT_COMMITTER_NAME", "Test"), ("GIT_COMMITTER_EMAIL", "test@example.invalid")):
    os.environ.setdefault(k, v)
sys.addaudithook(_audit)
