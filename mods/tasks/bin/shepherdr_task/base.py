"""Shared ground: paths, Fail, the clock, this shepherdr-task's own files, and running programs
(hc, herdr-app, git) only in the real environment."""

import io
import json
import os
import pwd
import re
import socket
import subprocess
import sys
import time
import zipfile
from importlib import import_module


from . import layout
from . import github_ssh

VERSION = "1"
HOME = os.path.expanduser("~")
# GitHub #1117: a herdr-core started by launchd or systemd hands what it runs (hc exec --on from another machine) a bare
# PATH (/usr/bin:/bin), so hc, gh and the agents' CLIs wouldn't be found. When hc isn't on it, their usual folders go
# at the end: the person's own order still wins.
if not __import__("shutil").which("hc"):
    os.environ["PATH"] = os.pathsep.join([p for p in os.environ.get("PATH", "").split(os.pathsep) if p] + [
        d for d in (layout.places()["commands"], "/opt/homebrew/bin", "/usr/local/bin")
        if d not in os.environ.get("PATH", "").split(os.pathsep)])
# Shepherdr's own folders (layout.py): ~/.local/share/shepherdr/tasks once this machine's data moved
# there, else the old ~/.herdr/tasks (the entry moves it first, so a run sees one or the other).
WHERE = layout.Where()
# SHEPHERDR_TASK_STORE: another task list (a test's own), as SHEPHERDR_TASK_SETTINGS for settings.
STORE = os.environ.get("SHEPHERDR_TASK_STORE") or WHERE.path("tasks")
# Where new task worktrees go (a task keeps the one it has; Settings > Tasks > Worktree folder picks another).
WORKTREES = WHERE.worktrees()


def beside_store(kind, name):
    """A shepherdr-task file kept beside the task lists: its own place in Shepherdr's folders, or beside a
    test's own SHEPHERDR_TASK_STORE."""
    if os.environ.get("SHEPHERDR_TASK_STORE"):
        return os.path.join(os.path.dirname(STORE.rstrip("/")), name)
    return WHERE.path(kind)
LEGACY = os.path.join(HOME, ".config", "herdr-app", "data", "tasks")
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh", "tcsh", "csh", "nu", "xonsh", "pwsh", "powershell", "elvish"}
RANK = {"blocked": 4, "done": 3, "working": 2, "idle": 1}
GH = os.environ.get("SHEPHERDR_TASK_GH") or "gh"
# How often tick asks GitHub about a pull request (ms).
PR_EVERY = 60000


class Fail(Exception):
    pass


# Shepherdr's installer (bin/shepherdr) puts this file here while it replaces helpers or templates,
# and removes it once `shepherdr doctor` finds the install whole. Until then nothing copies a helper
# to another machine: not the sync, not a command's self-copy (cli.remote, shepherdr-artifact's,
# shepherdr-secret's install --on), so a half-done or wrong copy never reaches every machine.
# It is in Shepherdr's state folder; an older installer's is at ~/.herdr/sync-hold: either holds.
SYNC_HOLD = os.path.join(WHERE.roots["state"], "sync-hold")
SYNC_HOLDS = (SYNC_HOLD,) if layout.is_root() else (SYNC_HOLD, os.path.join(HOME, ".herdr", "sync-hold"))


def sync_held():
    """Why copies to other machines wait now (the hold's first line), or None. A hold whose install got to its end
    whole (installed.json's "at" is the hold's stamp, and not "whole": false) goes here and now (#1419): older
    installers left it for `shepherdr doctor` to take away. Never while the incident's recovery hold is there
    (recovery.HOLD): its Jobs on lets go of both."""
    for p in SYNC_HOLDS:
        try:
            with open(p) as f:
                line = f.readline().strip()
        except OSError:
            continue
        if _install_done(line) and not os.path.exists(os.path.join(WHERE.roots["state"], "recovery-hold")):
            for q in SYNC_HOLDS:
                try:
                    os.remove(q)
                except OSError:
                    pass
            return None
        return line or "held by Shepherdr's installer"
    return None


def _install_done(line):
    m = re.search(r" install at (\S+?):", line)
    if not m:
        return False
    try:
        with open(os.path.join(SHARE, "installed.json")) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(rec, dict) and rec.get("at") == m.group(1) and rec.get("whole") is not False


# The web app's optional plugins (Settings › Plugins; service/next.ts PLUGINS): one switched off is in Everywhere's
# "plugins_off" in the settings file (or SHEPHERDR_TASK_SETTINGS). shepherdr-task obeys the two that are its own work:
# "schedules" off, the scheduler starts no schedule's run; "screens" off, a worker gets no browser.
# 3.1's add-on names still asked for by callers, as the plugin that took their place.
_PLUGIN_OF = {"browser": "screens"}


def _plugins(key):
    path = os.environ.get("SHEPHERDR_TASK_SETTINGS") or WHERE.path("settings")
    try:
        with open(path) as f:
            names = (json.load(f).get("everywhere") or {}).get(key)
    except (OSError, ValueError, AttributeError):
        return []
    return names if isinstance(names, list) else []


def plugin_off(name, which="plugins_off"):
    """Switched off in Settings › Plugins; which="plugins_on": an off-by-default one (offByDefault) switched on."""
    return _PLUGIN_OF.get(name, name) in _plugins(which)


def plugin_opted_in(name):
    """A plugin off until switched on (service/next.ts PLUGINS' offByDefault) is on: in Everywhere's plugins_on, and not
    switched off again."""
    return name in _plugins("plugins_on") and not plugin_off(name)


addon_off = plugin_off


def plugin_on(name):
    """An opt-in plugin (service/next.ts PLUGINS, offByDefault) switched on: in Everywhere's "plugins_on" and not in its
    "plugins_off". A settings file that can't be read leaves it off."""
    path = os.environ.get("SHEPHERDR_TASK_SETTINGS") or WHERE.path("settings")
    try:
        with open(path) as f:
            e = json.load(f).get("everywhere") or {}
        on, off = e.get("plugins_on"), e.get("plugins_off")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(on, list) and name in on and not (isinstance(off, list) and name in off)


def now():
    return int(time.time() * 1000)


# ---- the agent stops (SHEP-189) ----------------------------------------------------------------------
# Every time an agent goes (Shepherdr ends it, or its terminal is gone while its task is running),
# one line in the log (logs.py): when, what, which terminal, and what Herdr knew then.
def stop_note(kind, task=None, **fields):
    """Logs that an agent went: kind is why. Never raises: logging must not stop the work it records."""
    from . import logs   # here, not at the top: base stays importable beside layout alone (test_flow's clock tree)
    logs.info("agent gone", task=task, cause=kind, **fields)


# ---- Shepherdr's own herdr-core session (3.2) --------------------------------------------------
# Shepherdr's agents, tasks, scheduler and terminals live in a herdr-core named session of their own
# (hc's HC_SESSION), never in the default one the Herdr app shows. So every hc this process runs, and
# every program it starts (an agent's own shepherdr-task and hc calls, the scheduler, hc --on to another
# machine) is in SESSION: the environment says so from here on. A terminal started in a session gets
# HC_SESSION from its core, so an agent calling shepherdr-task or hc from inside lands in the same one.
# SHEPHERDR_SESSION: another name (a test's throwaway core).
SESSION = os.environ.get("SHEPHERDR_SESSION") or "shepherdr"
# The session Shepherdr lived in until 3.2 (the default one, the Herdr app's): only read, and only by what carries
# its data over (carry_over.py, machines.adopt). SHEPHERDR_FROM_SESSION: another name (a test's throwaway core).
OLD_SESSION = os.environ.get("SHEPHERDR_FROM_SESSION") or "default"
# As shepherdr-task was called: None, "", "default" (a shell, the Herdr app's terminal) and SESSION are
# taken into Shepherdr's session; any other is someone else's (a test's), and hc is refused (guard).
CALLER_SESSION = os.environ.get("HC_SESSION")
FOREIGN_SESSION = CALLER_SESSION not in (None, "", "default", SESSION)
# Called from a terminal of another session (the default one): that terminal is nobody in Shepherdr's.
FOREIGN_TERMINAL = False


def hc_config():
    """herdr-core's own settings file (hc --help: ~/.config/herdr-core/config.toml, $XDG_CONFIG_HOME's when set)."""
    x = os.environ.get("XDG_CONFIG_HOME") or ""
    return os.path.join(x if x.startswith("/") else os.path.join(os.path.expanduser("~"), ".config"), "herdr-core", "config.toml")


def pinned_socket(path=None):
    """The one socket herdr-core's config names for every session, or None (layout.pinned_socket, the one reader)."""
    return layout.pinned_socket(path or hc_config())


def core_socket():
    """The socket hc reaches for this session, when it can be told without asking hc (any hc call starts a core that
    isn't running): HC_SOCKET, the one the config pins, else <XDG_RUNTIME_DIR, or Linux's /run/user/<uid>>/herdr-core/
    <HC_SESSION>.sock. None when it can't be told here (macOS without XDG_RUNTIME_DIR)."""
    env = os.environ
    if env.get("HC_SOCKET"):
        return env["HC_SOCKET"]
    pin = pinned_socket()
    if pin:
        return pin
    run_dir = env.get("XDG_RUNTIME_DIR") or ""
    if not run_dir.startswith("/") and sys.platform.startswith("linux") and os.path.isdir(f"/run/user/{os.getuid()}"):
        run_dir = f"/run/user/{os.getuid()}"
    if run_dir.startswith("/"):
        return os.path.join(run_dir, "herdr-core", f"{env.get('HC_SESSION') or 'default'}.sock")
    return None


def core_listening(sock):
    """Whether a core answers on this socket, asked without hc (which would start one): False when the socket is gone,
    or is a leftover file no one listens on."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        s.connect(sock)
        return True
    except OSError:
        return False
    finally:
        s.close()


def session_socket(name):
    """Whether this socket is Shepherdr's own core's: named after its session, or the one socket the config pins (where
    hc with HC_SESSION=<SESSION> lands anyway)."""
    if not name:
        return False
    if os.path.basename(name) == f"{SESSION}.sock":
        return True
    pin = pinned_socket()
    return bool(pin) and os.path.realpath(pin) == os.path.realpath(name)


if not FOREIGN_SESSION:
    os.environ["HC_SESSION"] = SESSION
    if os.environ.get("HC_TERMINAL_SOCKET") and not session_socket(os.environ["HC_TERMINAL_SOCKET"]):
        FOREIGN_TERMINAL = True
        for _k in ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET"):
            os.environ.pop(_k, None)


# ---- the real environment -------------------------------------------------------------------
# With a changed HOME, HERDR_APP_HOME or another herdr-core session than Shepherdr's (a test's),
# herdr-app and hc could still reach the person's real core and overwrite every machine's spaces.
# So shepherdr-task then refuses to run them at all, with why (HERD-55).
GUARDED = {"hc", "herdr-core", "herdr-app"}


def real_home():
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return os.path.expanduser("~")


def _same(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def core_problem():
    """Why the herdr-core this process would reach isn't Shepherdr's own session's, or None: its session and socket."""
    env = os.environ
    if env.get("HC_SESSION") != SESSION:
        return f"HC_SESSION is {env.get('HC_SESSION') or 'not set'}, not Shepherdr's own ({SESSION})"
    sock = env.get("HC_SOCKET")
    if sock and not session_socket(sock) and not (env.get("HC_TERMINAL_SOCKET") and _same(sock, env["HC_TERMINAL_SOCKET"])):
        m = re.fullmatch(r"(.+)\.sock", os.path.basename(sock))
        whose = f', herdr-core session "{m.group(1)}"\'s socket,' if m else ""
        return f"HC_SOCKET is {sock}{whose} not Shepherdr's own ({SESSION}.sock)"
    return None


# dmalis/shepherdr#479: a test's throwaway Shepherdr (test/harness.py) runs shepherdr-task for real with a throwaway HOME.
# THROWAWAY=1 lifts the HOME refusal for hc and herdr-core only, and only while every core hc can reach from here is a
# throwaway one: herdr-core's runtime folder (XDG_RUNTIME_DIR, where each session's socket is) is the test's own, not
# the account's, so any session named from here, the old one carry_over.py reads included, lands on a core in it;
# HC_SOCKET and HC_TERMINAL_SOCKET, when set, are in it too; herdr-core's config pins no one socket; HERDR_APP_HOME is
# unset or a folder inside that runtime folder (own_app_home); SHEPHERDR_SESSION is a throwaway name. herdr-app stays
# refused (guard).
THROWAWAY = "SHEPHERDR_TASK_THROWAWAY"
# dmalis/shepherdr#848: Insiders' session is live too, for both channels' guards
LIVE_SESSIONS = layout.STABLE_SESSIONS + tuple(c["session"] for c in layout.CHANNELS.values())


def _inside(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def private_runtime():
    """XDG_RUNTIME_DIR when it is a folder of a test's own, else None: set, a folder, and neither the account's
    runtime folder (/run/user/<uid>, where the live sessions' sockets are) nor inside or around it."""
    run = os.environ.get("XDG_RUNTIME_DIR") or ""
    if not run.startswith("/") or not os.path.isdir(run):
        return None
    account = f"/run/user/{os.getuid()}"
    return None if _inside(run, account) or _inside(account, run) else run


def throwaway_problem():
    """Why THROWAWAY=1 can't count here, or None."""
    env = os.environ
    if SESSION in LIVE_SESSIONS:
        return f"SHEPHERDR_SESSION names the live session {SESSION}, not a throwaway one"
    run = private_runtime()
    if not run:
        return (f"XDG_RUNTIME_DIR ({env.get('XDG_RUNTIME_DIR') or 'not set'}) isn't a folder of the test's own, so hc "
                "could reach the live herdr-core")
    for k in ("HC_SOCKET", "HC_TERMINAL_SOCKET"):
        if env.get(k) and not _inside(env[k], run):
            return f"{k} is {env[k]}, outside the throwaway runtime folder {run}"
    if pinned_socket():
        return f"herdr-core's config ({hc_config()}) pins one socket for every session"
    app = env.get("HERDR_APP_HOME")
    if app and not own_app_home(app, run):
        return f"HERDR_APP_HOME is {app}, not a folder inside the throwaway runtime folder {run}"
    return None


def own_app_home(app, run):
    """Whether HERDR_APP_HOME is a throwaway's own Herdr app home (Feedback 1014d6bb46: test/throwaway.py's service
    gives its agents one, for their chat asks and attachments, and its Assistant couldn't add a task there): strictly
    inside the test's own runtime folder, resolved (a symlink out of it is out), never the account's real app folder,
    and never in a runtime folder that holds it."""
    real_app = os.path.realpath(os.path.join(real_home(), ".config", "herdr-app"))
    a, r = os.path.realpath(app), os.path.realpath(run)
    return a != r and _inside(a, r) and a != real_app and not _inside(real_app, r)


def home_problem():
    """Why HOME or HERDR_APP_HOME isn't the account's own, or None."""
    env, home = os.environ, real_home()
    if env.get("HOME") and not _same(env["HOME"], home):
        return f"HOME is {env['HOME']}, not {home}"
    app = env.get("HERDR_APP_HOME")
    # the app home layout.py resolves for this channel is its own (dmalis/shepherdr#848: Insiders' is under its root)
    own = layout.places(home)["app_home"] if layout.is_root() else os.path.join(home, ".config", "herdr-app")
    if app and not _same(app, own):
        return f"HERDR_APP_HOME is {app}"
    return None


def not_real():
    """Why this environment isn't the account's own, or None when it is, or when it is a test's throwaway one
    (THROWAWAY; for hc and herdr-core only: guard keeps refusing herdr-app)."""
    if os.environ.get(THROWAWAY) == "1":
        why = throwaway_problem()
        return f"{THROWAWAY}=1, but {why}" if why else core_problem() or channel_core_problem()
    return home_problem() or core_problem() or channel_core_problem()


def channel_core_problem():
    """Under a channel's root: why its herdr-core calls could reach another core than its own (channel_core.problem)."""
    if not layout.is_root():
        return None
    from . import channel_core
    return channel_core.problem(layout.root())


def refusal(name, why):
    """The guard's words: what is wrong, which side (a task's terminal: its machine's core; else this shell), the fix."""
    if why.startswith("HC_SOCKET") and os.environ.get("SHEPHERDR_GUARD_SESSION"):
        # #1507: a task's own terminal, given its socket by the core that started it: the machine is wrong, not the agent
        return (f"refusing to run {name}: {why}. This task's terminal was started by a herdr-core that isn't Shepherdr's "
                f"own session on this machine, so the machine needs a fix, not you: on the main machine run "
                f"`shepherdr-task machines sync` (it says what is wrong here and how to fix it), or `shepherdr doctor` here. "
                "Say so in your chat and stop.")
    if why.startswith(("HC_SOCKET", "HC_SESSION")):
        return (f"refusing to run {name}: {why}. This shell's environment is wrong: unset HC_SOCKET, and leave HC_SESSION unset "
                f"or {SESSION} (a test names its throwaway session with SHEPHERDR_SESSION too): another session's core "
                "isn't Shepherdr's, and a changed one can reach the real core and wipe its spaces.")
    return (f"refusing to run {name}: {why}. Run shepherdr-task with the real HOME, HERDR_APP_HOME, "
            f"and HC_SESSION unset or {SESSION} (SHEPHERDR_SESSION names another): changed ones can reach "
            "the real core and wipe its spaces.")


def guard(args):
    """Refuses herdr-app and hc outside the real environment (see not_real)."""
    name = os.path.basename(args[0])
    why = not_real() if name in GUARDED else None
    if not why and name == "herdr-app" and os.environ.get(THROWAWAY) == "1":
        why = home_problem()   # the throwaway switch is for hc and herdr-core only
    if why:
        raise Fail(refusal(name, why))


def own_core_check():
    """The one check a task agent's own commands (status, ready, feedback, reviewed) make first (#1507): each refuses alike
    when this process would reach another session's herdr-core, even one that never runs hc itself."""
    why = core_problem()
    if why:
        raise Fail(refusal("shepherdr-task", why))


def run(args, cwd=None, check=False, env=None, stdin=None, new_session=False, timeout=None):
    guard(args)
    r = subprocess.run(args, cwd=cwd, env=env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                       start_new_session=new_session, timeout=timeout)
    if check and r.returncode != 0:
        raise Fail((r.stderr or r.stdout).strip() or f"{args[0]} failed")
    return r


# lsof's path, or None. macOS keeps it in /usr/sbin, which herdr-core's PATH can lack (#948): the one way to name it here.
lsof_path = lambda: __import__("shutil").which("lsof") or __import__("shutil").which("/usr/sbin/lsof")


# git never asks anyone for a password (#1260): a fetch or push to an HTTPS remote with no
# credential helper fails at once instead of waiting for a username nobody will type, which held
# every shepherdr-task call for that folder.
GIT_QUIET = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
NO_SIGN_IN = ("terminal prompts disabled", "could not read username", "could not read password")


def git(cwd, *args, env=None):
    # dmalis/shepherdr#376: a network one runs with no terminal, so ssh can't ask a question nobody answers ("Are you
    # sure you want to continue connecting?" held ready); it fails at once instead.
    detach = {"new_session": True} if args[:1] and args[0] in github_ssh.NET else {}

    def attempt(extra):
        r = run(["git", "-C", cwd, *extra, *args], env={**os.environ, **GIT_QUIET, **(env or {})}, stdin=subprocess.DEVNULL, **detach)
        return r.returncode == 0, r.stdout.strip(), r.stderr.strip()

    # A GitHub remote over SSH that this machine's SSH can't reach goes over HTTPS
    ok, out, err = github_ssh.network(cwd, args, attempt)
    if not ok and any(s in err.lower() for s in NO_SIGN_IN):
        err = f"git can't sign in to the remote: set up a credential helper or SSH key for it. ({err})"
    return ok, out, err


# Claude Code keeps reporting "working" after its turn ended while background work of its own still runs, its message
# only that work ("1 shell still running", "2 shells still running"). That is no turn: its task is at rest, a message
# goes straight in. The same rule is Shepherdr's core/send.js BG_ONLY.
BG_ONLY = re.compile(r"^\d+ [a-z][a-z-]*(?:(?:, | and )\d+ [a-z][a-z-]*)* still running\.?$", re.I)


def at_rest(st):
    """An hc status (hc get's object) as it really is: "working" that is only background work becomes "done", what
    still runs kept as "bg" and no longer as its message. Any other status unchanged."""
    if not isinstance(st, dict) or st.get("state") != "working" or not BG_ONLY.match(str(st.get("msg") or "").strip()):
        return st
    out = {k: v for k, v in st.items() if k != "msg"}
    out.update(state="done", bg=str(st.get("msg")).strip())
    return out


def rest_record(k):
    """An hc record with its status as it really is (at_rest)."""
    return dict(k, status=at_rest(k["status"])) if isinstance(k, dict) and isinstance(k.get("status"), dict) else k


def _rest_list(d):
    """hc ls's terminals with their status as it really is: hc ls says only "working", so a working Claude Code is
    read in full (hc get) for its message; at rest, its row says "done"."""
    for i, k in enumerate((d or {}).get("terminals") or [] if isinstance(d, dict) else []):
        st = k.get("status")
        if (st.get("state") if isinstance(st, dict) else st) != "working" or "claude" not in str(k.get("agent") or "claude"):
            continue
        if isinstance(st, dict) and st.get("msg") is not None:
            d["terminals"][i] = rest_record(k)
            continue
        full = rest_record(_hc_raw("get", k["address"]) or {})
        now = full.get("status")
        if isinstance(now, dict) and now.get("state") == "done" and now.get("bg"):
            d["terminals"][i] = dict(k, status="done" if isinstance(st, str) else now)
    return d


_hc_limit = []  # seconds each hc read may take while hc_bounded() is open (else no limit)


class hc_bounded:
    """dmalis/shepherdr#591: each hc read in this block (hc_json) gives up after `seconds`, read as no answer: for a
    caller that holds a lock all held delivery waits on (delivery.cmd_stop)."""

    def __init__(self, seconds):
        self.seconds = seconds

    def __enter__(self):
        _hc_limit.append(self.seconds)

    def __exit__(self, *_):
        _hc_limit.pop()


def _hc_raw(*args, hc="hc"):
    try:
        r = run([hc, *args, "--json"], timeout=_hc_limit[-1] if _hc_limit else None)
    except FileNotFoundError:   # an hc named by its path that is gone (a test's fake one)
        return None
    except subprocess.TimeoutExpired:  # hc_bounded's limit
        return None
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def later(module, name, folder=False):
    """The pass `name` of `module` as (report, where), imported when it runs (a file that needs this one is not loaded first)."""
    def run(report, where=None):
        fn = getattr(import_module(f".{module}", __package__), name)
        fn(report, where) if folder else fn(report)
    return run


def log_tail(log, chars, skip=("$ ",)):
    """The end (`chars` characters) of the non-blank lines of a command's log, without the lines that start with `skip`
    (the command's own first line). The one reader of what a background command (after_accept, self_update, channel_run)
    keeps on its task."""
    try:
        with open(log, "rb") as f:
            f.seek(max(0, os.path.getsize(log) - 4 * chars))
            text = f.read().decode(errors="replace")
    except OSError:
        text = ""
    return "\n".join(x.rstrip() for x in text.splitlines() if x.strip() and not x.startswith(skip))[-chars:]


def json_dict(path):
    """A state file's JSON object: {} when it is missing, unreadable, not JSON or not an object. The one reader of
    the modules' own state files (daily_note, switch_offer, reviewers, triage_gh, triage_public, ghbudget, held_marks,
    takeover), each once a copy of it."""
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def hc_forgot(address):
    """Whether herdr-core answers that it has no terminal `address` at all (its not_found: removed, or forgotten long
    after it ended). False when hc couldn't be asked or said anything else: an unreadable record is never gone
    (dmalis/shepherdr#1172)."""
    try:
        r = run(["hc", "get", address, "--json"], timeout=_hc_limit[-1] if _hc_limit else None)
    except (FileNotFoundError, subprocess.TimeoutExpired, Fail):   # not asked (Fail: the guard refused hc here)
        return False
    if r.returncode == 0:
        return False
    try:
        e = json.loads(r.stdout or r.stderr or "null")
    except ValueError:
        return False
    return isinstance(e, dict) and isinstance(e.get("error"), dict) and e["error"].get("kind") == "not_found"


def hc_json(*args, hc="hc"):
    """hc's answer as JSON, None when it fails. A terminal's status as it really is (at_rest): background work alone
    is no turn. hc: the one to run (a path found once, for a long-lived watcher: _track)."""
    d = _hc_raw(*args) if hc == "hc" else _hc_raw(*args, hc=hc)
    if args[:1] == ("get",):
        return rest_record(d)
    if args[:1] == ("ls",):
        return _rest_list(d)
    return d
# the Herdr app home this channel's agents write their questions to (layout.py: HERDR_APP_HOME, or the channel's own)
APP_HOME = layout.places()["app_home"]
# Where a machine that only runs tasks keeps the chat's question-card hook (hooks/ask-hook.sh
# and ask-end.py), synced there beside shepherdr-task (machines.manifest; launch.ask_hook runs it).
ASK_HOME = os.path.join(".local", "share", "shepherdr-tools", "ask")
# ---- this shepherdr-task ------------------------------------------------------------------------
# shepherdr-task is a thin entry beside this package; on another machine it is one zipapp holding
# both (remote installs it as ~/.local/bin/shepherdr-task). ENTRY is what runs it again (agents' own
# commands, _track, the scheduler); bundle() is all of it as that one file.
PACKAGE = os.path.dirname(os.path.realpath(__file__))
_OUTER = os.path.dirname(PACKAGE)
ENTRY = _OUTER if os.path.isfile(_OUTER) else os.path.join(_OUTER, "shepherdr-task")
# The entry the scheduler is started as and re-execs into: under a channel's root, this release's entry by its path
# through `current` (layout.through_current), so it follows the next release; anywhere else ENTRY itself.
LIVE_ENTRY = layout.through_current(ENTRY)


def _share():
    """Shepherdr's own install folder (bin/shepherdr's SHARE: service/, hooks/, templates/, installed.json), found
    from where this shepherdr-task lives: <SHARE>/mods/tasks/bin/shepherdr_task, so in a checkout it is the repo. A lone
    copy (the zipapp a sync left in ~/.local/bin) has none beside it: ~/.local/share/shepherdr, should one be there.
    SHEPHERDR_SHARE: another folder (a test's own)."""
    if os.environ.get("SHEPHERDR_SHARE"):
        return os.environ["SHEPHERDR_SHARE"]
    parts = _OUTER.split(os.sep)
    if os.path.isdir(_OUTER) and parts[-3:] == ["mods", "tasks", "bin"]:
        return os.sep.join(parts[:-3]) or os.sep
    return layout.places()["install"]


SHARE = _share()


def bundle(path=None):
    """This shepherdr-task as one runnable file (a zipapp), the same bytes for the same code. path: another entry's
    (LIVE_ENTRY: what `current` names now), its package beside it."""
    path, package = (path, os.path.join(os.path.dirname(path), "shepherdr_task")) if path and path != ENTRY else (ENTRY, PACKAGE)
    if zipfile.is_zipfile(path):
        with open(path, "rb") as f:
            return f.read()
    with open(path, "rb") as f:
        entry = f.read()
    buf = io.BytesIO()
    buf.write(b"#!/usr/bin/env python3\n")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("__main__.py", (1980, 1, 1, 0, 0, 0)), entry, zipfile.ZIP_DEFLATED)
        for name in sorted(os.listdir(package)):
            if name.endswith(".py"):
                with open(os.path.join(package, name), "rb") as f:
                    z.writestr(zipfile.ZipInfo(f"shepherdr_task/{name}", (1980, 1, 1, 0, 0, 0)), f.read(), zipfile.ZIP_DEFLATED)
    return buf.getvalue()
