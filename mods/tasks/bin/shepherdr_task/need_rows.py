"""Alerts as durable Needs rows (core rebuild layer 7, docs/specs/layers/7-alerts-then-the-outbox.md, part 1).

Three calls over a storage port with two adapters: NeedsFile, the real one (STORE/.need-rows.json, written whole and
confirmed under its own lock, only here), and MemoryNeeds (test/memory_ports.py).

- raise_need(need) records that something needs someone: a new row, or, raised again under the same id, that row with
  the new words and one more in its count. Never a second row for one id, never a row lost to another writer: the read
  and the write are under the lock.
- clear_need(id, how) closes a row: it stays, with its outcome. Only this closes a row: no clock, no terminal ending
  and no task's state does (#642, #663; decision 4 on #774). The one bound is a count (OPEN_MAX), and what it sets
  aside is counted and said (`overflow`). Beside it, settle_held closes a held command (source prompt) once
  Shepherdr sees its effect happen (its service started, an install written), as answered with what showed it.
- open_needs() reads the open rows, newest first, with no lock.

The service reads the file with the machine's task lists (core/tasklists.js) and shows each open row as an alert.
Whether the writers raise rows at all is the `alert-rows` switch (on()); the reader is never switched."""

import copy
import json
import os
import secrets
import sys

from . import durable
from .base import Fail, now, plugin_on, STORE

FILE = ".need-rows.json"
SOURCES = ("alert", "machine", "triage", "prompt")   # prompt: a command the guard held for the developer (layer 11b)
HOWS = ("answered", "settled", "moved-on", "gone", "cleared")
OPEN_MAX = 100      # open rows on one machine; past it the oldest one-off is set aside, counted (overflow)
CLOSED_KEEP = 200   # closed rows kept, newest first: by count, never by age
SWITCH = "alert-rows"
# a need's own fields beside its words: what the reader needs to show it as today's label alert showed it
EXTRA = ("task", "tasks", "terminal", "role", "about", "waits", "restart", "ops", "memory", "command", "space",
         "session", "folder", "cut")   # 11c: a held command's session, folder and whether it was cut


def on():
    """The writers raise rows instead of labels (Settings › Plugins: Alerts as rows, off until switched on)."""
    return plugin_on(SWITCH)


def _empty():
    return {"v": 1, "needs": []}


class NeedsFile:
    """The rows on disk: STORE/.need-rows.json, replaced whole and synced (a confirmed save) under STORE/.need-rows.lock."""

    def __init__(self, folder=None):
        self.folder = folder or STORE

    @property
    def path(self):
        return os.path.join(self.folder, FILE)

    def load(self, strict=False):
        """The file's data as read now (no lock); an empty file's when it is missing. One that can't be read or isn't
        a rows file reads as empty, or, strict (a writer's read), is refused: a write never starts from an empty file
        over saved rows it couldn't read."""
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            return _empty()
        except (OSError, ValueError) as e:
            if strict:
                raise durable.NotSaved(f"Not saved: the alerts file here can't be read ({getattr(e, 'strerror', None) or e}), "
                                       "so nothing was written over it.")
            return _empty()
        if isinstance(d, dict) and isinstance(d.get("needs"), list):
            return d
        if strict:
            raise durable.NotSaved("Not saved: the alerts file here isn't an alerts file, so nothing was written over it.")
        return _empty()

    def edit(self, fn, wait=None):
        """fn(data) under the lock, then the file saved whole and synced -> what fn returned. fn raising, or
        returning None (it changed nothing), saves nothing; a lock not had within `wait` seconds (None: the command's
        turn, kept_writes.turn_wait, at least 30 s) or a save that fails is refused with words (an agent's alert is kept
        past its turn: kept_writes.Missed)."""
        from .kept_writes import Missed, turn_wait
        wait = max(30, turn_wait()) if wait is None else wait
        with durable.Lock(os.path.join(self.folder, ".need-rows.lock"), wait=wait) as lock:
            if not lock.held:
                raise Missed("Not saved: the alerts here are busy, try again in a moment. Nothing was changed.")
            d = self.load(strict=True)
            out = fn(d)
            if out is None:
                return None
            try:
                durable.write_json(self.path, d, sync=True, ensure_ascii=False, separators=(",", ":"))
            except OSError as e:
                raise durable.NotSaved(f"Not saved: the alerts file couldn't be written ({e.strerror or e}).")
            try:
                durable.confirm_dir(self.folder)
            except OSError as e:
                raise durable.NotConfirmed(f"Save not confirmed: the alerts file was written, but its folder couldn't be "
                                           f"synced ({e.strerror or e}); a crash may still lose it.")
            return out


def _mint():
    return "n" + secrets.token_hex(6)


def _words(need):
    why = " ".join(str(need.get("why") or "").split())
    if not why:
        raise Fail("A need says why in a line: its `why` is empty.")
    return why, str(need.get("body") or "")


def _set_aside(d, at, new):
    """Past OPEN_MAX open rows: the oldest one-off (no key of its own: an agent's or Triage's alert) closed as
    overflow, and counted in the file, so the reader says how many and why. Never `new`, the row just raised: with no
    other one-off to set aside, the bound is passed rather than a new alert lost."""
    while True:
        rows = [r for r in d["needs"] if not r.get("outcome")]
        if len(rows) <= OPEN_MAX:
            return
        spare = [r for r in rows if not r.get("keyed") and r is not new]
        if not spare:
            return
        oldest = min(spare, key=lambda r: r.get("since") or 0)
        oldest["outcome"] = {"how": "overflow", "at": at}
        o = d.setdefault("overflow", {"count": 0, "since": at})
        o["count"] = int(o.get("count") or 0) + 1
        o["why"] = f"More than {OPEN_MAX} alerts were open here: the oldest were set aside."


def _trim(d):
    closed = sorted((r for r in d["needs"] if r.get("outcome")), key=lambda r: r["outcome"].get("at") or 0, reverse=True)
    keep = {id(r) for r in closed[:CLOSED_KEEP]}
    d["needs"] = [r for r in d["needs"] if not r.get("outcome") or id(r) in keep]


def raise_need(need, storage=None):
    """Records need -> the row as saved. need: source (SOURCES), why (one line), body, and optionally id (the source's
    own key: raised again, that row takes the new words and counts one more), and EXTRA's fields."""
    source = need.get("source")
    if source not in SOURCES:
        raise Fail(f"A need's source is one of {', '.join(SOURCES)}, not {source!r}.")
    why, body = _words(need)
    key = need.get("id")

    def edit(d):
        at = now()
        row = next((r for r in d["needs"] if key and r.get("id") == key and not r.get("outcome")), None)
        if row is None:
            row = {"id": key or _mint(), "source": source, "since": at, "count": 0}
            if key:
                row["keyed"] = True
            d["needs"].append(row)
        row.update(why=why, body=body, at=at, count=int(row.get("count") or 0) + 1)
        for k in EXTRA:
            if need.get(k) not in (None, "", [], False):
                row[k] = copy.deepcopy(need[k])
            else:
                row.pop(k, None)
        _set_aside(d, at, row)
        _trim(d)
        return copy.deepcopy(row)
    return (storage or NeedsFile()).edit(edit)


def clear_need(need_id, how, note="", storage=None):
    """Closes the open row need_id, saying how -> the row as saved, or None when no open row has that id (cleared
    already, or never raised here)."""
    if how not in HOWS:
        raise Fail(f"A need is cleared as one of {', '.join(HOWS)}, not {how!r}.")

    def edit(d):
        row = next((r for r in d["needs"] if r.get("id") == need_id and not r.get("outcome")), None)
        if row is None:
            return None
        row["outcome"] = {"how": how, "at": now(), **({"note": str(note)} if note else {})}
        _trim(d)
        return copy.deepcopy(row)
    return (storage or NeedsFile()).edit(edit)


# ---- a held command whose effect has visibly happened (layer 11b's prompt rows; dmalis/shepherdr#1070) -----------
# A command the guard held for the developer is theirs to run; once what it does has visibly happened, its row closes
# as answered with a note saying what showed it, so the card never stays after they ran it in their own terminal.
# Only Shepherdr's own evidence closes one (settle_held, from the service as it starts); an agent never does (may_settle).
# Turned down: guessing from the developer's shell history (not ours to read), and closing every held row on any
# restart (a held `rm` or `git push` isn't shown done by a service start).
SERVICE_VERBS = {"systemctl": {"start", "stop", "restart", "try-restart", "reload-or-restart", "kill"},
                 "launchctl": {"kickstart", "start", "stop", "bootout", "bootstrap", "kill"}}
INSTALL_VERBS = {"update", "install"}
CLI = "shepherdr"   # the program a held update or install runs (bin/shepherdr), not a sender's name


def _argv(command):
    import shlex
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def held_effect(command, unit="shepherdr.service"):
    """What a held command does that Shepherdr can see happen -> "service" (stops, starts or restarts Shepherdr's own
    service: `unit` under systemd, its launchd agent dev.<unit> on a Mac), "install" (`shepherdr update|install`, an
    install.sh), or None."""
    words = _argv(str(command or ""))
    base = [os.path.basename(w) for w in words]
    bare = unit[:-len(".service")] if unit.endswith(".service") else unit
    names = {unit, bare, f"dev.{unit}", f"dev.{unit}.plist"}
    for prog, verbs in SERVICE_VERBS.items():
        if prog in base and verbs & set(words) and any(w.rpartition("/")[2] in names for w in words):
            return "service"
    for i, b in enumerate(base):
        if b == "install.sh" or (b == CLI and i + 1 < len(words) and words[i + 1] in INSTALL_VERBS):
            return "install"
    return None


def _clock(ms):
    import time
    return time.strftime("%H:%M", time.localtime(ms / 1000))


def settle_held(started=None, installed=None, unit="shepherdr.service", storage=None):
    """Closes each open held command (source prompt) whose effect has visibly happened since it was raised, as
    answered with a note saying what showed it -> the rows closed. started: when Shepherdr's service started (ms): a
    held stop, start or restart of it raised before then. installed: {"at": ms, "version"?}, when this machine's install
    record was last written: a held update or install raised before then. A row raised after its evidence stays."""
    from .protocol_gen import Need

    def edit(d):
        at, out = now(), []
        for r in d["needs"]:
            if r.get("outcome") or r.get("source") != Need.PROMPT:
                continue
            kind, since = held_effect(r.get("command") or "", unit), r.get("since") or 0
            if kind == "service" and started and since < started:
                note = f"Shepherdr's service started at {_clock(started)}, after this was held."
            elif kind == "install" and installed and installed.get("at") and since < installed["at"]:
                v = installed.get("version")
                note = f"Shepherdr{f' {v}' if v else ''} was installed at {_clock(installed['at'])}, after this was held."
            else:
                continue
            r["outcome"] = {"how": "answered", "at": at, "note": note}
            out.append(copy.deepcopy(r))
        if not out:
            return None
        _trim(d)
        return out
    return (storage or NeedsFile()).edit(edit) or []


def installed_record():
    """This machine's install record's time (the file's own) and version -> {"at", "version"?}, or None."""
    try:
        from .layout import places
        p = os.path.join(places()["install"], "installed.json")
        at = int(os.stat(p).st_mtime * 1000)
    except Exception:   # noqa: BLE001  (no install here, a checkout: nothing to show)
        return None
    try:
        with open(p, encoding="utf-8") as f:
            v = json.load(f).get("version")
    except (OSError, ValueError, AttributeError):
        v = None
    return {"at": at, **({"version": str(v)} if v else {})}


def cmd_held_done(args):
    """`shepherdr-task _held-done --started <ms>`: the service, as it starts, closes the held commands its start (and
    this machine's install record) shows done (settle_held) -> their count as JSON. Never from an agent's terminal: what
    closes a held command is the developer's or Shepherdr's own evidence, never an agent's word."""
    from .feedback_page import in_agent_terminal
    if in_agent_terminal():
        sys.stderr.write("Only Shepherdr's service closes held commands this way. Nothing was closed.\n")
        return 1
    started = min(int(args.started or 0), now()) or None   # a start in the future shows nothing
    if not kept():
        print(json.dumps({"closed": 0}))
        return 0
    try:
        from .layout import places
        unit = places()["unit"]
    except Exception:   # noqa: BLE001
        unit = "shepherdr.service"
    rows = settle_held(started, installed_record(), unit)
    print(json.dumps({"closed": len(rows), "ids": [r["id"] for r in rows]}))
    return 0


def kept():
    """Whether this machine keeps any rows (a clear path asks first, so it writes no file where none was ever raised)."""
    return os.path.exists(NeedsFile().path)


def clear_if_kept(need_id, how, note=""):
    """clear_need where rows are kept here, whatever the switch says now (a row raised while it was on still clears
    after it is turned off) -> the row, or None."""
    return clear_need(need_id, how, note) if kept() else None


def open_needs(storage=None):
    """Every open row, newest first, as read now (no lock)."""
    rows = [r for r in (storage or NeedsFile()).load()["needs"] if isinstance(r, dict) and r.get("id") and not r.get("outcome")]
    return sorted(rows, key=lambda r: r.get("at") or 0, reverse=True)


def overflow(storage=None):
    """How many rows the bound set aside, since when and why, or None."""
    o = (storage or NeedsFile()).load().get("overflow")
    return o if isinstance(o, dict) and o.get("count") else None
