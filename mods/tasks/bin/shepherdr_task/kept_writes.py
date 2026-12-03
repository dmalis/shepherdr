"""An agent's write that waits its turn on a busy task list, and is kept when the list stays busy (layer 5,
docs/specs/layers/5-the-task-store.md, "Waiting its turn"; feedback 773e63ec31, 264a7a4466).

`ask`, `answer` and `alert`, run by an agent from its own terminal (run(): what the CLI registers), wait for their
list's lock up to TURN_WAIT (turn_wait(); durable.Lock backs off with jitter), where they waited 5 s and refused. Still
busy then, the command raises Missed where it used to refuse ("Not saved: busy, try again"): nothing of it is saved,
and the same command again is what those words asked for. run() keeps it instead, and says "kept":

- keep(): the command's name and arguments (its folder resolved), the caller's terminal variables, folder and labels,
  on disk (STORE/.kept/<id>.json, private, its folders confirmed) before the caller hears it was kept; then start()
  runs `shepherdr-task _kept <id>` in its own session, which outlives the caller, with those variables and folder (the
  tick's restart too). A replay whose terminal says other labels now (or can't say) is refused, never run as another
  caller (the person, for one).
- replay(): claims the record (a rename to <id>.<pid>.taking: one process at a time), runs the same command with the
  long wait (REPLAY_WAIT, again until REPLAY_FOR) until it lands or is refused for a reason of its own, then lets the
  record go, each outcome in the log (logs.py). A refusal stays on disk as <id>.refused.json, with its words.
- sweep_pass(): the scheduler's tick starts again each record whose process is gone (never started, a crash, a
  reboot): kept, never lost.
- Done once: a claim is one live process's; a command run again after its save (a crash before its record was let go)
  is one each of them already takes twice, as its refusal's words asked for: ask keeps the wait id it was told
  (pinned in the record) and finds itself asked; an answer or a hand-up finds its wait answered or handed up.

The person and the app (which stops a command at 30 s) wait APP_WAIT and get the old refusal, to try again themselves;
a command another one runs in-process (the landing's take-back) keeps its short wait (SHORT_WAIT), so no caller holds
its own list's lock for a minute. Turned down: the next holder of the list applying the write itself, as a kept status
line is applied (Store.take_progress): an ask or an answer is far more than one field, with checks and sends of its own,
and a second path would copy them."""

import argparse
import contextlib
import importlib
import json
import os
import secrets
import subprocess
import sys
import time

from . import durable
from .base import Fail

TURN_WAIT = 60       # s: an agent's ask, answer or alert waits its turn this long, then is kept
APP_WAIT = 20        # s: the person's or the app's, inside the app's 30 s
SHORT_WAIT = 5       # s: the same commands run in-process by another (their wait before this layer)
REPLAY_WAIT = 300    # s: one try of a kept write
REPLAY_FOR = 3600    # s: its process tries this long, then leaves it for the next tick
SWEEP_AFTER = 10     # s: a record this young may still be claimed by its own process

# name -> (module, function): the commands that wait their turn
COMMANDS = {"ask": ("asks", "cmd_ask"), "answer": ("asks", "cmd_answer"), "alert": ("needs", "cmd_alert")}
ENV = ("HC_", "SHEPHERDR_", "HERDR_")                    # the caller's variables a kept write runs with again ...
ENV_SECRET = ("TOKEN", "SECRET", "PASSWORD", "KEY")     # ... never one that may hold a secret

_turn = [None]   # the wait of the command running now through run() or replay()
_keeps = [False]  # the command running now is kept past its turn (an agent's, or a replay)
LANDED, REFUSED, LEFT = "landed", "refused", "left"   # replay()'s outcomes (LEFT: still busy, for the next tick)


class Missed(Fail):
    """The list stayed busy past the command's turn; nothing of the command was saved. Its words are the old refusal
    (what a caller that doesn't keep says). pins: arguments the command runs again with (ask's wait id); view and
    kept: what the caller is told when it is kept, in place of the generic words."""

    def __init__(self, words, pins=None, view=None, kept=None):
        super().__init__(words)
        self.pins, self.view, self.kept = pins or {}, view or {}, kept


def turn_wait():
    """How long the command running now waits for a busy list's lock."""
    return _turn[0] or SHORT_WAIT


def keeping():
    """Whether the command running now is kept past its turn rather than refused (a partly done write raises Missed)."""
    return _keeps[0]


def agent_terminal():
    return bool(os.environ.get("HC_TERMINAL_ID"))


def command(name):
    module, fn = COMMANDS[name]
    return getattr(importlib.import_module(f"{__package__}.{module}"), fn)


def run(name, args):
    """The command `name` as an agent runs it: its turn waited, and kept past it (the person's: refused, as before)."""
    agent = agent_terminal()
    with _turned(TURN_WAIT if agent else APP_WAIT, agent):
        try:
            return command(name)(args)
        except Missed as e:
            if not agent:
                raise
            missed = e
    from .output import say
    try:
        rid = keep(name, args, missed.pins)
    except OSError as e:
        raise Fail(f"{missed} It couldn't be kept on disk either ({e.strerror or e}).") from None
    words = missed.kept or ("Kept: what it writes was busy for over a minute, so this is kept on disk and done as soon as "
                            "it frees, on its own and only once. Nothing to rerun.")
    say(args, {"queued": True, "kept": rid, **missed.view}, words)
    return 0


@contextlib.contextmanager
def _turned(wait, keeps):
    before = _turn[0], _keeps[0]
    _turn[0], _keeps[0] = wait, keeps
    try:
        yield
    finally:
        _turn[0], _keeps[0] = before


def kept_dir():
    from . import store
    return os.path.join(store.STORE, ".kept")


def _record(rid):
    return os.path.join(kept_dir(), f"{rid}.json")


def _plain(v):
    try:
        json.dumps(v)
        return True
    except (TypeError, ValueError):
        return False


def _labels():
    """The caller's terminal's labels now (asks.caller: refused when herdr-core can't say)."""
    from .asks import caller
    return caller()


def keep(name, args, pins=None):
    """The command on disk, its folders confirmed (OSError when they can't be), then started in its own process ->
    its record's id."""
    rid = secrets.token_hex(8)
    env = {k: v for k, v in os.environ.items() if k.startswith(ENV) and not any(s in k.upper() for s in ENV_SECRET)}
    cwd = os.getcwd()
    given = {k: v for k, v in {**vars(args), **(pins or {})}.items() if _plain(v)}
    if "folder" in given and not given["folder"]:
        given["folder"] = cwd   # the project it was run in, whatever folder its replay starts in
    rec = {"id": rid, "cmd": name, "args": given, "env": env, "cwd": cwd, "labels": _labels(),
           "at": int(time.time() * 1000)}
    d = kept_dir()
    made = not os.path.isdir(d)
    os.makedirs(d, exist_ok=True)
    durable.write(_record(rid), json.dumps(rec), sync=True, private=True)
    durable.confirm_dir(d)
    if made:
        durable.confirm_dir(os.path.dirname(d))   # the new .kept folder's own entry
    start(rid, env, cwd)
    return rid


def start(rid, env=None, cwd=None):
    """`shepherdr-task _kept <rid>` in its own session (it outlives the caller), with the caller's variables and folder;
    what it did goes to the log."""
    from . import logs
    from .base import ENTRY
    run_env = {k: v for k, v in os.environ.items() if not k.startswith(("HC_TERMINAL", "SHEPHERDR_GUARD"))}
    run_env.update(env or {})
    try:
        subprocess.Popen([sys.executable, ENTRY, "_kept", rid], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True, env=run_env,
                         cwd=cwd if cwd and os.path.isdir(cwd) else None)
    except OSError as e:   # the record stays: the next tick starts it
        logs.warn("a kept write waits for the next tick", cause=e, kept=rid)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True
    return True


def _claims(rid):
    """[(path, pid)] of rid's claims on disk."""
    try:
        names = os.listdir(kept_dir())
    except OSError:
        return []
    out = []
    for n in names:
        parts = n.split(".")
        if len(parts) == 3 and parts[0] == rid and parts[2] == "taking" and parts[1].isdigit():
            out.append((os.path.join(kept_dir(), n), int(parts[1])))
    return out


def claim(rid):
    """The record as this process's own (renamed to <rid>.<pid>.taking) -> its path; None when it is gone (done) or
    another live process has it. A claim whose process is gone is taken over."""
    mine = os.path.join(kept_dir(), f"{rid}.{os.getpid()}.taking")
    for src in [_record(rid)] + [p for p, pid in _claims(rid) if pid != os.getpid() and not _alive(pid)]:
        try:
            os.rename(src, mine)
            return mine
        except OSError:
            continue
    return None


def replay(rid):
    """The kept write done: claimed, run again with the long wait until it lands or is refused for its own reason,
    then let go -> LANDED, REFUSED, LEFT (still busy: for the next tick) or None (not this process's to do)."""
    from . import logs
    path = claim(rid)
    if not path:
        return None
    try:
        with open(path) as f:
            rec = json.load(f)
        fn, args = command(rec["cmd"]), argparse.Namespace(**rec["args"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        _refused(rid, path, {}, f"its record can't be read ({e})")
        return REFUSED
    try:
        same = _labels() == (rec.get("labels") or {})
    except Fail:
        same = False
    if not same:
        _refused(rid, path, rec, "its caller's terminal is gone or says other labels now, so it isn't done as another")
        return REFUSED
    until = time.monotonic() + REPLAY_FOR
    with _turned(REPLAY_WAIT, True):
        while True:
            try:
                fn(args)
                break
            except Missed:
                if time.monotonic() < until:
                    time.sleep(1)   # each try waited its turn already; this only keeps a quick refusal from spinning
                    continue
                durable.move(path, _record(rid))   # given back whole: the next tick starts it again
                logs.warn("a kept write's list is still busy: the next tick tries again", kept=rid, cmd=rec["cmd"])
                return LEFT
            except (Fail, durable.SaveError) as e:
                _refused(rid, path, rec, str(e))
                return REFUSED
    os.remove(path)
    logs.info("a kept write landed", kept=rid, cmd=rec["cmd"], task=rec["args"].get("id"))
    return LANDED


def _refused(rid, path, rec, why):
    """Kept on disk with its words, never dropped unseen; said in the log."""
    from . import logs
    logs.error("a kept write was refused", cause=why, kept=rid, cmd=rec.get("cmd"), task=(rec.get("args") or {}).get("id"))
    try:
        durable.write(os.path.join(kept_dir(), f"{rid}.refused.json"), json.dumps({**rec, "refused": why}), private=True)
        os.remove(path)
    except OSError:
        pass


def sweep_pass(report, folder=None):
    """The tick's pass: each kept write whose process is gone (never started, a crash, a reboot) started again."""
    try:
        names = os.listdir(kept_dir())
    except OSError:
        return
    now_s = time.time()
    for n in sorted(names):
        parts, p = n.split("."), os.path.join(kept_dir(), n)
        if len(parts) == 2 and parts[1] == "json":
            try:
                young = now_s - os.stat(p).st_mtime < SWEEP_AFTER
            except OSError:
                continue
            rid = parts[0] if not young or _started_long_ago(p) else None
        elif len(parts) == 3 and parts[2] == "taking" and parts[1].isdigit() and not _alive(int(parts[1])):
            rid = parts[0]
        else:
            rid = None
        if rid:
            rec = _read(rid, p)
            start(rid, rec.get("env"), rec.get("cwd"))
            report.setdefault("kept_writes", []).append(rid)


def _read(rid, p):
    try:
        with open(p) as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        return {}


def _started_long_ago(p):
    try:
        with open(p) as f:
            return time.time() * 1000 - (json.load(f).get("at") or 0) >= SWEEP_AFTER * 1000
    except (OSError, ValueError, AttributeError):
        return True
