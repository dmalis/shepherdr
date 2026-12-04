"""The outbox: Delivery's record of every message, before its first try (core rebuild layer 7, part 2;
docs/specs/layers/7-alerts-then-the-outbox.md, "Part 2: the outbox"; communication.md, G1 to G3).

The conversation store is SQLite (STORE/.conversations.db), written only here, through Python's sqlite3: one
transaction per change, the rollback journal, numbered migrations by PRAGMA user_version. Its storage port has two
adapters: DbFile, the real file, and MemoryConversations (test/memory_ports.py).

- deliver(id, kind, to, body, re, sender=...) records one envelope, checked by the contract, with a pending mark per
  recipient and one change row, in one transaction. The same id with the same print is the same message (nothing new is
  written); with another print it is refused. No id: one is minted, <machine>.<UUIDv7>, never the same on two machines.
- state(id) reads one message with every recipient's mark.
- mark(id, recipient, state) moves one mark, forward only, after the try it records ("told after the commit").
- changes(after) reads the change log from a cursor; reset when the cursor is outside the kept log.
- backup(dest), restore(src): SQLite's online backup. down(told_file): the rollback's down step for the ask flow.
- settle(id, how, words, by=...) closes a conversation exactly once (layer 9b; communication.md G4), and
  messages_of(scope) is the one read of conversations, with how many it left out. A conversation's state is what its
  messages say, replayed through the contract's own book (protocol.Conversations): no second record of it.

Whether a real flow records here at all is the `outbox` switch (on()); every reader reads it whatever the switch says.
No clock acts on a message: only the change log is bounded, by age and count, and a message never leaves with it."""

import contextlib
import json
from enum import Enum
import os
import re
import socket
import sqlite3
import time
from datetime import datetime, timezone

from . import durable
from .base import Fail, now, plugin_on, STORE
from .protocol import canonical, Contract, print_of
from .protocol_gen import Act, AnswerOutcome, ConversationState, Expect, HeldCause, Kind, Mark, Refusal, RoleScope

FILE = ".conversations.db"
SWITCH = "outbox"
BUSY_MS = 10_000          # a write waits this long for another writer's transaction
LOG_KEEP_ROWS = 100_000   # the change log keeps this many rows, at most
LOG_KEEP_MS = 7 * 24 * 3600_000   # and none older than this (communication.md, "The change log")
MINTED = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}\.[0-9a-f]{12}7[0-9a-f]{3}[89ab][0-9a-f]{15}$")  # protocol/'s minted

# The schema, step by step: each step is applied once, in one transaction with its user_version. A step is never
# changed once shipped; a change is a new step.
MIGRATIONS = (
    """create table messages (
         id text primary key, kind text not null, act text not null, sender text not null, space text,
         re text, made text not null, envelope text not null, print text not null, at integer not null,
         revision integer not null);
       create table marks (
         message text not null references messages(id), recipient text not null, state text not null,
         since integer not null, cause text, evidence text, primary key (message, recipient));
       create table changes (
         seq integer primary key autoincrement, kind text not null, subject text not null, revision integer not null,
         at integer not null);
       create index changes_at on changes(at)""",
    # layer 9d: what a message made happen, one row per operation of a command run with --re (communication.md G3)
    """create table operations (
         op text primary key, message text not null, caller text not null, command text not null, n integer not null,
         target text not null, label text not null, pass integer not null, result text, at integer not null);
       create index operations_message on operations(message)""",
)

FINAL = (Mark.TAKEN, Mark.WITHDRAWN)
# where a mark may move from each state (communication.md, "The marks"): forward only, never back to a state a later
# try already passed, never out of a final one. The same state again is no move.
MOVES = {
    Mark.PENDING: {Mark.HELD, Mark.TYPED, Mark.TAKEN, Mark.FAILED, Mark.UNKNOWN, Mark.WITHDRAWN},
    Mark.HELD: {Mark.TYPED, Mark.TAKEN, Mark.FAILED, Mark.UNKNOWN, Mark.WITHDRAWN},
    Mark.TYPED: {Mark.TAKEN, Mark.UNKNOWN, Mark.FAILED},
    Mark.UNKNOWN: {Mark.TYPED, Mark.TAKEN, Mark.FAILED},
    Mark.FAILED: {Mark.PENDING, Mark.TYPED, Mark.TAKEN, Mark.WITHDRAWN},   # Send again, or the cause ending
    Mark.TAKEN: set(),
    Mark.WITHDRAWN: set(),
}


class Refused(Fail):
    """deliver or mark refused, with the contract's reason (a protocol_gen.Refusal) and words; nothing was written."""

    def __init__(self, reason, words):
        super().__init__(words)
        self.reason = reason


class NotReady(Fail):
    """settle's ready check refused inside its transaction (the authority copy behind the settings file): nothing kept."""


class NotSaved(durable.NotSaved):
    """A write that didn't commit: nothing of it is kept."""


def on():
    """Real flows record their messages here (Settings › Plugins: Messages kept as records, off until switched on)."""
    return plugin_on(SWITCH)


# ---- the storage port -----------------------------------------------------------------------------------------------
def _statements(sql):
    return [s.strip() for s in sql.split(";") if s.strip()]


def migrate(db):
    """Applies each step this store hasn't had, each in its own transaction with its user_version: a step cut half way
    leaves the step before, and runs again whole next time. A store a newer Shepherdr wrote is refused."""
    def newer(have):
        return NotSaved(f"Not saved: the message store here was written by a newer Shepherdr (version {have}), so "
                        "nothing was written to it. Update Shepherdr on this machine.")
    have = db.execute("pragma user_version").fetchone()[0]
    if have > len(MIGRATIONS):
        raise newer(have)
    while have < len(MIGRATIONS):
        db.execute("begin immediate")
        try:
            # read again under the write lock: another process may have applied this step since
            have = db.execute("pragma user_version").fetchone()[0]
            if have > len(MIGRATIONS):
                raise newer(have)
            if have < len(MIGRATIONS):
                for s in _statements(MIGRATIONS[have]):
                    db.execute(s)
                have += 1
                db.execute(f"pragma user_version = {have}")
            db.execute("commit")
        except BaseException:
            db.execute("rollback")
            raise


class DbFile:
    """The real store: STORE/.conversations.db. A read opens it read-only and makes nothing (a missing store reads as
    empty, and a read-only sandbox reads too); a write opens it, migrates it, and runs one transaction."""

    commit_fault = False   # tests: the next commits fail, as a full disk would

    def __init__(self, folder=None):
        self.folder = folder or STORE

    @property
    def path(self):
        return os.path.join(self.folder, FILE)

    @contextlib.contextmanager
    def reading(self):
        if not os.path.exists(self.path):
            yield None
            return
        db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=BUSY_MS / 1000, isolation_level=None)
        try:
            if db.execute("pragma user_version").fetchone()[0] < 1:
                yield None
            else:
                yield db
        finally:
            db.close()

    def transaction(self, fn):
        """fn(db) in one write transaction, committed -> what fn returned. Any failure keeps nothing (NotSaved)."""
        try:
            os.makedirs(self.folder, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=BUSY_MS / 1000, isolation_level=None)
        except (OSError, sqlite3.Error) as e:
            raise NotSaved(f"Not saved: the message store couldn't be opened ({e}). Nothing was written.")
        try:
            db.execute("pragma journal_mode = delete")
            db.execute("pragma synchronous = extra")
            db.execute("pragma foreign_keys = on")
            migrate(db)
            db.execute("begin immediate")
            try:
                out = fn(db)
                if self.commit_fault:
                    raise sqlite3.OperationalError("disk I/O error")
                db.execute("commit")
            except BaseException:
                db.execute("rollback")
                raise
            return out
        except sqlite3.OperationalError as e:
            busy = "locked" in str(e) or "busy" in str(e)
            raise NotSaved("Not saved: the message store is busy, try again in a moment. Nothing was written." if busy
                           else f"Not saved: the message store couldn't be written ({e}). Nothing was written.")
        except sqlite3.Error as e:
            raise NotSaved(f"Not saved: the message store couldn't be written ({e}). Nothing was written.")
        finally:
            db.close()

    def backup_to(self, dest):
        with self.reading() as db:
            if db is None:
                raise Fail("No message store here to back up.")
            _copy(db, dest)

    def restore_from(self, src):
        _copy(sqlite3.connect(f"file:{src}?mode=ro", uri=True), self.path, close_source=True)


def _copy(source, dest, close_source=False):
    """source's database into dest whole, through a temp file beside dest (SQLite's online backup), synced, then
    renamed over dest: a reader sees the old store or the new one, never half of one."""
    tmp = f"{dest}.{os.getpid()}.tmp"
    try:
        out = sqlite3.connect(tmp)
        try:
            source.backup(out)
        finally:
            out.close()
        fd = os.open(tmp, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        durable.move(tmp, dest)
        durable.confirm_dir(os.path.dirname(os.path.abspath(dest)))
    except (OSError, sqlite3.Error) as e:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise NotSaved(f"Not saved: the message store's copy couldn't be written ({e}).")
    finally:
        if close_source:
            source.close()


# ---- ids, spaces, envelopes -----------------------------------------------------------------------------------------
_contract = None


def contract():
    global _contract
    if _contract is None:
        _contract = Contract.load()
    return _contract


def machine():
    """This machine's name, as ids carry it: Herdr's name for it, else its host name."""
    from .settings import machine_name
    name = machine_name() or socket.gethostname() or "machine"
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", name.split(".")[0]).strip("-_")[:63]
    return name or "machine"


def uuid7():
    """A UUIDv7 in 32 hex digits (RFC 9562): the time in milliseconds, then random bits (Python's uuid.uuid7 is 3.14's;
    the zipapp runs on 3.8 and up)."""
    b = bytearray(int(time.time() * 1000).to_bytes(6, "big") + os.urandom(10))
    b[6] = (b[6] & 0x0F) | 0x70
    b[8] = (b[8] & 0x3F) | 0x80
    return b.hex()


def mint():
    return f"{machine()}.{uuid7()}"


def iso(ms):
    """A time in ms as the envelope's `made` (RFC 3339, UTC)."""
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _space(parties, tasks):
    """The space deliver stamps: the space of the first task-scoped party (the recipients, then the sender) its task
    store knows, else the first project-scoped recipient's project, else the sender's. None: no party has one."""
    from . import task_store
    for p in parties:
        if p.scope == RoleScope.TASK and p.home:
            try:
                t = task_store.find(p.home, storage=tasks)
            except Fail:
                t = None
            if t and t.get("space"):
                return str(t["space"])
    for p in parties:
        if p.scope == RoleScope.PROJECT and p.home:
            return p.home
    return None


# ---- the record -----------------------------------------------------------------------------------------------------
def _record(db, mid):
    row = db.execute("select envelope, print, at, revision from messages where id = ?", (mid,)).fetchone()
    if row is None:
        return None
    marks = {}
    for to, state, since, cause, evidence in db.execute(
            "select recipient, state, since, cause, evidence from marks where message = ? order by rowid", (mid,)):
        marks[to] = {"state": state, "since": since, **({"cause": cause} if cause else {}),
                     **({"evidence": json.loads(evidence)} if evidence else {})}
    return {"id": mid, "envelope": json.loads(row[0]), "print": row[1], "at": row[2], "revision": row[3], "marks": marks}


def _log(db, kind, subject, revision, at):
    db.execute("insert into changes (kind, subject, revision, at) values (?, ?, ?, ?)", (kind, subject, revision, at))
    db.execute("delete from changes where at < ?", (at - LOG_KEEP_MS,))
    last = db.execute("select max(seq) from changes").fetchone()[0] or 0
    db.execute("delete from changes where seq <= ?", (last - LOG_KEEP_ROWS,))


def _after_insert():
    """Nothing: a test's place to stop a process inside deliver's transaction, before its commit."""


def _wake():
    from .start_after import wake
    wake()


def deliver(id, kind, to, body="", re=None, *, sender, payload=None, made=None, refs=None, supersedes=None,
            storage=None, tasks=None):
    """Records one message before its first try -> its record (state()'s shape). sender: the caller check's answer,
    never a field of the message. id None: minted (a retry passes the returned id back). made: when it was made (its
    record's own time, so a retry is the same bytes); now by default. tasks: the task store's storage, where a
    task's address finds its space. Refused (Refused) before any row is written when the contract refuses it, or when
    the id is known with another print; NotSaved when the write didn't commit."""
    c = contract()
    book = c.conversations()
    mid = id or mint()
    m = {"v": c.registry["version"], "id": mid, "act": c.kinds[kind]["act"] if kind in c.kinds else "inform",
         "kind": kind, "to": list(to), "made": made or iso(now())}
    for k, v in (("re", re), ("supersedes", supersedes), ("body", body), ("refs", refs), ("payload", payload)):
        if v not in (None, ""):
            m[k] = v
    if m["act"] in (Act.RESOLVE, Act.WITHDRAW):
        raise Refused(Refusal.WRONG_TARGET, f"Not sent: a {kind} closes a conversation, and only settle() closes one "
                      "(exactly once). Nothing was recorded.")
    checked, bad = book.refusal(m, sender)
    if bad:
        reason = Refusal(bad.refused) if bad.refused else Refusal.INVALID
        limit = "".join(f" {x['field']} is {x['got']} long, at most {x['limit']}." for x in bad.limit or [])
        raise Refused(reason, f"Not sent: the message was refused ({reason}).{limit} Nothing was recorded.")
    space = _space([book.party(a) for a in checked["to"]] + [book.party(sender)], tasks)
    if space:
        checked["space"] = space
    printed = print_of(checked)

    def write(db):
        had = db.execute("select print from messages where id = ?", (mid,)).fetchone()
        if had:
            if had[0] != printed:
                raise Refused(Refusal.SAME_ID_OTHER_PRINT, f"Not sent: a message {mid} with other words is recorded "
                              "already. A retry is the same message; a new one needs a new id. Nothing was changed.")
            return _record(db, mid), False
        names = [x for x in (checked.get("re"), checked.get("supersedes"),
                             *((checked.get("payload") or {}).get("covers") or [])) if x]
        if (checked.get("payload") or {}).get("covers") or any(_known(db, x) for x in names):
            # what it names is recorded: the conversation checks (a hand-up's covered questions still open, what it
            # supersedes still open), on the store's copy under this write's lock (the hand-up's must-keeps 1 and 5)
            ans = _book(db, names)[0].take(_rooted(checked, {x for x in names if _known(db, x)}), sender)
            if ans.refused:
                raise Refused(Refusal(ans.refused), f"Not sent: {mid} was refused ({ans.refused}): what it names is "
                              "settled, replaced or not recorded (a question settled once is never handed up again).")
        at = now()
        _insert(db, checked, sender, space, printed, at)
        _after_insert()
        return _record(db, mid), True
    rec, new = (storage or DbFile()).transaction(write)
    if new:
        _wake()
    return rec


def _insert(db, m, sender, space, printed, at):
    db.execute("insert into messages (id, kind, act, sender, space, re, made, envelope, print, at, revision) "
               "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
               (m["id"], m["kind"], m["act"], sender, space, m.get("re"), m["made"], canonical(m), printed, at))
    for r in m["to"]:
        db.execute("insert into marks (message, recipient, state, since) values (?, ?, ?, ?)",
                   (m["id"], r, Mark.PENDING.value, at))
    _log(db, "message", m["id"], 1, at)


def state(id, storage=None):
    """One message with every recipient's mark, as read now (no lock), else None."""
    with (storage or DbFile()).reading() as db:
        return _record(db, id) if db is not None else None


def mark(id, recipient, to_state, cause=None, evidence=None, storage=None):
    """Moves one recipient's mark -> the record as saved. Forward only (MOVES): a move back, out of a final state, of a
    message or recipient it doesn't know, or a held mark without its cause, is refused. The same state again changes
    nothing, and a held mark keeps its since when it is held again for the same cause. Never to typed or taken (layer
    9d): a try is recorded by typed(), and taken only by confirm() on evidence.judge's verdict."""
    to_state = Mark(to_state)
    if to_state in (Mark.TYPED, Mark.TAKEN):
        raise Refused(Refusal.INVALID, f"A mark moves to {to_state.value} only through "
                      f"{'typed(), which keeps each try' if to_state == Mark.TYPED else 'confirm(), on evidence'}. "
                      "Nothing was changed.")
    cause = HeldCause(cause).value if cause else None
    if (to_state == Mark.HELD) != bool(cause):
        raise Refused(Refusal.INVALID, "A held mark says why (its cause), and only a held one does. Nothing was changed.")
    return _move(id, recipient, lambda was, was_cause, ev: (to_state, cause, evidence or None), storage)


def _move(id, recipient, step, storage):
    """One mark moved in one transaction: step(state, cause, evidence) as recorded -> (state, cause, evidence) to
    write, or None to leave it. Its since moves only with its state or cause. -> the record as saved."""
    def write(db):
        row = db.execute("select state, since, cause, evidence from marks where message = ? and recipient = ?",
                         (id, recipient)).fetchone()
        if row is None:
            raise Refused(Refusal.WRONG_TARGET, f"No message {id} to {recipient} is recorded here. Nothing was changed.")
        was, was_cause, ev = Mark(row[0]), row[2] or None, json.loads(row[3]) if row[3] else None
        got = step(was, was_cause, ev or {})
        if got is None:
            return _record(db, id), False
        to_state, cause, evidence = got
        if (was, was_cause) == (to_state, cause) and (evidence is None or evidence == ev):
            return _record(db, id), False
        if was != to_state and to_state not in MOVES[was]:
            raise Refused(Refusal.CLOSED, f"{id} to {recipient} is {was.value} already: it never goes back to "
                          f"{to_state.value}. Nothing was changed.")
        at = now()
        db.execute("update marks set state = ?, since = ?, cause = ?, evidence = ? where message = ? and recipient = ?",
                   (to_state.value, row[1] if (was, was_cause) == (to_state, cause) else at, cause,
                    json.dumps(evidence, sort_keys=True) if evidence else None, id, recipient))
        db.execute("update messages set revision = revision + 1 where id = ?", (id,))
        rev = db.execute("select revision from messages where id = ?", (id,)).fetchone()[0]
        _log(db, "mark", id, rev, at)
        return _record(db, id), True
    rec, moved = (storage or DbFile()).transaction(write)
    if moved:
        _wake()
    return rec


# ---- the marks through evidence (layer 9d; communication.md "The marks", G3) -----------------------------------------
def seen_of(mark_state):
    """What a sender sees of a mark: delivered, not-delivered, not-yet-confirmed or withdrawn (the contract's seen)."""
    return contract().seen(mark_state).value


def typed(id, recipient, *, log=None, started=False, to=None, storage=None):
    """One try went into the recipient's terminal -> the record. The mark turns typed (Not yet confirmed: a try is no
    delivery) and keeps this try beside the earlier unresolved ones, each with the log it was typed under ({session,
    file, size}, or None), when, and whether herdr-core's answer to this very try said it started a turn. to: the
    terminal it went to. A final mark is left as it is."""
    def step(was, cause, ev):
        if was in FINAL:
            return None
        kept = {k: v for k, v in ev.items() if k != "why"}
        try_ = {"log": log, "started": bool(started), "at": now()}
        return Mark.TYPED, None, {**kept, "tries": [*(ev.get("tries") or []), try_],
                                  **({"to": to} if to else {})}
    return _move(id, recipient, step, storage)


def confirm(id, recipient, seen, storage=None):
    """Delivery's one check of one recipient's mark against evidence -> (the record, evidence.judge's verdict). seen is
    what was read at the check, judge's `now`: {"log": the log read now, or None; "rested"; "cited"}. Taken only on the
    verdict's evidence (turn-started, in-log, cited), kept with it; else the mark stays as it is, with the verdict's
    cause (`why`) on it. The verdict's `retype` is the only leave to type it again on its own. Taken already: the same
    again, nothing written."""
    from .evidence import judge
    rec = state(id, storage)
    if rec is None or recipient not in rec["marks"]:
        raise Refused(Refusal.WRONG_TARGET, f"No message {id} to {recipient} is recorded here. Nothing was changed.")
    bare, out = rec["envelope"]["kind"] == Kind.CHAT.value, {}   # the developer's chat is typed bare, with no id

    def step(was, cause, ev):
        if was in FINAL:
            out["v"] = {"taken": was == Mark.TAKEN, "by": ev.get("by"), "retype": False, "why": None}
            return None
        v = out["v"] = judge({"bare": bare, "tries": ev.get("tries") or []}, seen)
        kept = {k: x for k, x in ev.items() if k != "why"}
        if v["taken"]:
            return Mark.TAKEN, None, {**kept, "by": str(v["by"])}
        return was, cause, {**kept, **({"why": str(v["why"])} if v["why"] else {})}
    rec = _move(id, recipient, step, storage)
    v = out["v"]
    return rec, {**v, "by": str(v["by"]) if v["by"] else None, "why": str(v["why"]) if v["why"] else None}


# ---- what a message made happen, applied once (layer 9d; communication.md G3, edge case 7) --------------------------
def _target(target):
    """A command's natural key, normalised: case and spacing (an add's title "Fix  Login" is "fix login")."""
    return " ".join(str(target).split()).casefold()


def _pass(db, re, caller):
    """The pass a command with --re belongs to: the number of tries of that message typed to its caller (1 when the
    store doesn't record the message, or none was typed yet: then rule 2 never applies)."""
    row = db.execute("select evidence from marks where message = ? and recipient = ?", (re, caller)).fetchone()
    tries = (json.loads(row[0]) or {}).get("tries") if row and row[0] else None
    return max(1, len(tries or []))


def _did(rows):
    return "; ".join(f"{c} #{n} {label}" + (f" ({', '.join(str(v) for v in json.loads(r).values())})" if r else
                                            " (its result wasn't recorded)") for _, c, n, label, r in rows)


def operation(re, command, target, *, caller, new=False, storage=None):
    """One operation of a command run with --re <message id> (add, start, close, merge, accept, ask, answer), found or
    begun -> {"op": "<message id>:<command>:<n>", "n", "again": True with the first "result" when this message did it
    already, False when it is new and the caller applies it, then records its result with applied()}. What a message
    did is the message's, whoever runs it again; caller: the address of whom runs it, whose tries of the message make
    its pass. new: --op new, a deliberate another.

    In this order (communication.md G3, "How a command finds its operation"):
    1. The same command and target (normalised) from any pass: that operation, never applied again. One begun whose
       result was never recorded (a crash between its effect and its record) may have been applied: refused.
    2. A target new to this message, while an earlier pass already made this pass's k-th with another: the agent may
       be redoing it in other words: refused, with the list of what the message already did.
    3. Else a new operation with the next number. --op new skips 1 and 2."""
    if not re or not str(command):
        raise Refused(Refusal.INVALID, "An operation names its message (--re) and its command. Nothing was changed.")
    key = _target(target)

    def write(db):
        rows = db.execute("select op, command, n, label, result, target, pass from operations where message = ? "
                          "order by at, n", (re,)).fetchall()
        mine = [r for r in rows if r[1] == command]
        now_pass = _pass(db, re, caller)
        said = lambda: _did([(r[0], r[1], r[2], r[3], r[4]) for r in rows])
        if not new:
            same = next((r for r in mine if r[5] == key), None)
            if same and same[4] is None:
                raise Refused(Refusal.SAME_ID_OTHER_PRINT, f"Not done: {command} #{same[2]} for {re} began and its result "
                              f"wasn't recorded, so it may have been applied. Check it first; run it again with --op new "
                              f"only if you truly want another. This message did: {said()}. Nothing was changed.")
            if same:
                return {"op": same[0], "n": same[2], "again": True, "result": json.loads(same[4])}
            k = 1 + sum(1 for r in mine if r[6] == now_pass)
            earlier = [r for r in mine if r[6] < now_pass]
            by_pass = {}
            for r in earlier:
                by_pass.setdefault(r[6], []).append(r)
            if any(len(made) >= k for made in by_pass.values()):
                raise Refused(Refusal.SAME_ID_OTHER_PRINT, f"Not done: {re} was typed to you again, and an earlier pass "
                              f"already made a {command} #{k} with another target. This message did: {said()}. If you "
                              f"truly want another, run it again with --op new. Nothing was changed.")
        n = 1 + max((r[2] for r in mine), default=0)
        op = f"{re}:{command}:{n}"
        db.execute("insert into operations (op, message, caller, command, n, target, label, pass, result, at) values "
                   "(?, ?, ?, ?, ?, ?, ?, ?, null, ?)", (op, re, caller, command, n, key, " ".join(str(target).split()),
                                                          now_pass, now()))
        return {"op": op, "n": n, "again": False, "result": None}
    return (storage or DbFile()).transaction(write)


def applied(op, result, storage=None):
    """The operation's effect is applied: its result recorded (a dict), returned to whoever runs it again."""
    def write(db):
        if db.execute("select 1 from operations where op = ?", (op,)).fetchone() is None:
            raise Refused(Refusal.WRONG_TARGET, f"No operation {op} is recorded here. Nothing was changed.")
        db.execute("update operations set result = ? where op = ?", (json.dumps(result, sort_keys=True), op))
    (storage or DbFile()).transaction(write)


def forget(op, storage=None):
    """An operation begun and refused before its effect (the command failed its own checks): gone, so running it again
    is no redo. One whose result is recorded stays."""
    (storage or DbFile()).transaction(lambda db: db.execute("delete from operations where op = ? and result is null",
                                                            (op,)))


def operations_of(re, storage=None):
    """What a message made happen, in order: [{"op", "caller", "command", "n", "target", "result"}] (result None: begun,
    not recorded)."""
    with (storage or DbFile()).reading() as db:
        if db is None or db.execute("pragma user_version").fetchone()[0] < 2:
            return []
        return [{"op": o, "caller": c, "command": m, "n": n, "target": label, "result": json.loads(r) if r else None}
                for o, c, m, n, label, r in db.execute(
                    "select op, caller, command, n, label, result from operations where message = ? order by at, n", (re,))]


# ---- settlement (layer 9b) ------------------------------------------------------------------------------------------
class How(str, Enum):
    """How a conversation closes (settle's how; communication.md, "The interface")."""
    ANSWERED = "answered"                  # with a pick, words or parts
    NO_ANSWER_NEEDED = "no-answer-needed"  # the asker is told
    WITHDRAWN = "withdrawn"                # taken back by whom its kind lets; a hand-up's take-back
    MOVED_ON = "moved-on"                  # its sender moved past it (a newer question replaced it)
    TAKEN_BACK = "taken-back"              # Shepherdr's own: a hand-up whose every question was settled on its own
    SUPERSEDED = "superseded"              # a newer opener of the same kind replaced it (read only)

    def __str__(self):
        return self.value


# the closing message's id says how it closed: one natural key per conversation, so a retry is the same message
_CLOSER = {How.ANSWERED: "answer", How.NO_ANSWER_NEEDED: "answer", How.WITHDRAWN: "withdrawal",
           How.MOVED_ON: "moved-on", How.TAKEN_BACK: "taken-back"}
_BY = {"developer": "the developer's card", "shepherdr": "Shepherdr"}


def _known(db, mid):
    return db.execute("select 1 from messages where id = ?", (mid,)).fetchone() is not None


def _family(db, start):
    """{id: (rowid, envelope, at)} of every recorded message a conversation's state depends on: from each id in start,
    what it names (its re, what it supersedes, the questions it covers) and what names it, to the end."""
    out, todo = {}, [x for x in start if x]
    while todo:
        mid = todo.pop()
        if mid in out:
            continue
        row = db.execute("select rowid, envelope, at from messages where id = ?", (mid,)).fetchone()
        if row is None:
            continue
        env = json.loads(row[1])
        out[mid] = (row[0], env, row[2])
        todo += [x for x in (env.get("re"), env.get("supersedes"), *((env.get("payload") or {}).get("covers") or []))
                 if x and x not in out]
        for cid, cenv in db.execute("select id, envelope from messages where instr(envelope, ?) > 0", (json.dumps(mid),)):
            c = json.loads(cenv)
            if cid not in out and (c.get("re") == mid or c.get("supersedes") == mid
                                   or mid in ((c.get("payload") or {}).get("covers") or [])):
                todo.append(cid)
    return out


def _rooted(m, known):
    """m as the book replays it: a parent it names that wasn't recorded before it (a task whose conversation was
    recorded only later, layer 10d's task_conversation.ensure, or not at all) left out, so it is an opener of its own,
    as it was when it was recorded."""
    m = dict(m)
    for k in ("re", "supersedes"):
        if m.get(k) and m[k] not in known:
            m.pop(k)
    return m


def _book(db, start, may_settle=None):
    """The contract's book of start's family, replayed in recorded order -> (book, family, closer: {conversation id:
    the id of the message that ended it}). Replayed as recorded, whoever may settle now: may_settle (Needs' answer,
    10c wires it) is asked only of what is taken next."""
    fam = _family(db, start)
    book = contract().conversations()
    closer, before = {}, set()
    for mid, (_rowid, env, _at) in sorted(fam.items(), key=lambda kv: kv[1][0]):
        ans = book.take(_rooted(env, before), env["from"])
        before.add(mid)
        for cid, st in ans.state.items():
            if cid != mid and st not in contract().live and cid not in closer:
                closer[cid] = mid
    if may_settle:
        book.may_settle = may_settle
    return book, fam, closer


def _how(closing, cid):
    """How the conversation cid closed, by the message that closed it."""
    if closing.get("supersedes") == cid:
        return How.SUPERSEDED
    if closing["kind"] == Kind.ANSWER:
        return How((closing.get("payload") or {}).get("outcome") or How.ANSWERED)
    return {"moved-on": How.MOVED_ON, "taken-back": How.TAKEN_BACK}.get(closing["id"].split(":", 1)[0], How.WITHDRAWN)


def _said(closing, opener):
    """What won, in words: a pick by its label, words, or how it closed."""
    p = closing.get("payload") or {}
    labels = {o["id"]: o["label"] for o in (opener.get("payload") or {}).get("options") or []}
    if p.get("pick"):
        return labels.get(p["pick"], p["pick"]) + (f" ({p['words']})" if p.get("words") else "")
    return p.get("words") or p.get("reason") or str(_how(closing, opener["id"]))


def _closing(book, opener, how, words, by, pick, parts, made):
    """The messages settle takes, in order: one answer or withdrawal to everyone the conversation concerns; on a
    hand-up's take-back, first an answer to each covered question still open, with the same words."""
    cid = opener["id"]
    asker = opener["from"]
    space = opener.get("space")

    def msg(mid, kind, to, payload, re_):
        m = {"v": contract().registry["version"], "id": mid, "act": contract().kinds[kind]["act"], "kind": kind,
             "from": by, "to": list(dict.fromkeys(to)), "re": re_, "made": made, "payload": payload}
        return {**m, **({"space": space} if space else {})}
    covered = [q for q in (opener.get("payload") or {}).get("covers") or []
               if q in book.convs and book.convs[q]["state"] in contract().live]
    if how in (How.ANSWERED, How.NO_ANSWER_NEEDED):
        p = {"outcome": AnswerOutcome(how.value).value, **({"pick": pick} if pick else {}),
             **({"words": words} if words else {}), **({"parts": parts} if parts else {})}
        to = [asker] + [book.convs[q]["message"]["from"] for q in covered]
        return [msg(f"answer:{cid}", Kind.ANSWER.value, to, p, cid)]
    out = []
    if how == How.WITHDRAWN and covered:
        for q in covered:   # the take-back: each covered question answered with its words, in the same write
            out.append(msg(f"answer:{q}", Kind.ANSWER.value, [book.convs[q]["message"]["from"]],
                           {"outcome": AnswerOutcome.ANSWERED.value, "words": words or "Taken back by the Assistant"}, q))
    reason = words or ("moved on" if how == How.MOVED_ON else "taken back")
    out.append(msg(f"{_CLOSER[how]}:{cid}", Kind.WITHDRAWAL.value, opener["to"], {"reason": reason}, cid))
    return out


def settle(id, how, words="", *, by, pick=None, parts=None, may_settle=None, ready=None, storage=None):
    """Closes the conversation id exactly once -> it, as messages_of shows it. how: How (answered, no-answer-needed,
    withdrawn, moved-on). by: the caller check's answer, never a field of the message. may_settle(conversation id,
    caller, copy) -> bool: Needs' answer (layer 10's rule, settlement.py), asked inside this transaction with copy, the
    authority keys' copy as committed now (authority_copy, on this write's connection: a revocation saved before it
    holds, one saved after waits for this commit); every caller the contract lets, without it. ready(copy) -> None, or
    words: asked first in the same transaction; words raise NotReady and nothing is written.
    - The same closing again (one sender, pick, words and parts) returns the first result, however late; another is
      Refused (closed), naming what won and who gave it. Anything the contract refuses is Refused before a write.
    - One write: the closing message to everyone the conversation concerns (its asker; on a hand-up each covered
      question's asker), a pending mark each; on a hand-up every covered question still open closes in it; a take-back
      (withdrawn on a hand-up) answers each one first; a question's settle that leaves a hand-up nothing open takes that
      hand-up back. NotSaved when it didn't commit: nothing of it is kept."""
    how = How(how)
    if how in (How.TAKEN_BACK, How.SUPERSEDED):   # Shepherdr's own
        raise Refused(Refusal.INVALID, f"settle takes answered, no-answer-needed, withdrawn or moved-on, not {how}.")

    def write(db):
        asked = None
        copy = authority_copy(db=db) if may_settle or ready else None
        no = ready(copy) if ready else None
        if no:
            raise NotReady(no)
        if may_settle:
            asked = lambda conversation, caller: may_settle(conversation, caller, copy)   # noqa: E731
        book, fam, closer = _book(db, [id], asked)
        if id not in fam or id not in book.convs:
            raise Refused(Refusal.UNKNOWN_CONVERSATION, f"No question or request {id} is recorded here: nothing was "
                          "settled.")
        opener = dict(book.convs[id]["message"], space=fam[id][1].get("space"))
        msgs = _closing(book, opener, how, str(words or ""), by, pick, parts, iso(now()))
        if book.convs[id]["state"] not in contract().live:
            won = fam.get(closer.get(id), (0, {}, 0))[1]
            # the same closing (one sender, kind and payload; made and the print aside): the first result
            if won and all(canonical(won.get(k)) == canonical(msgs[-1].get(k)) for k in ("id", "kind", "from", "payload")):
                return None   # the first result, read below
            who = _BY.get(won.get("from"), won.get("from") or "someone")
            raise Refused(Refusal.CLOSED, f"Not settled: {id} was already settled by {who}: "
                          f"{_said(won, opener) if won else book.convs[id]['state']}. Nothing was changed.")
        taken = []
        for m in msgs:
            ans = book.take(m, by)
            if ans.refused or ans.expect != Expect.ACCEPTED:
                why = ans.refused or Refusal.INVALID
                raise Refused(Refusal(why), f"Not settled: {id} can't be settled this way ({why}). Nothing was changed.")
            taken.append(m)
        if how in (How.ANSWERED, How.NO_ANSWER_NEEDED) and book.convs[id]["kind"] == Kind.QUESTION:
            # a hand-up left with nothing open by this settle is taken back in the same write
            for hid, h in list(book.convs.items()):
                covers = (h["message"].get("payload") or {}).get("covers") or []
                if h["kind"] == Kind.HAND_UP and id in covers and h["state"] in contract().live and all(
                        book.convs[q]["state"] not in contract().live for q in covers if q in book.convs):
                    back = {**_closing(book, dict(h["message"], space=fam.get(hid, (0, {}, 0))[1].get("space")),
                                       How.WITHDRAWN, "Every question it covers is settled", h["message"]["from"],
                                       None, None, msgs[-1]["made"])[-1]}
                    back["id"] = f"{_CLOSER[How.TAKEN_BACK]}:{hid}"
                    ans = book.take(back, back["from"])
                    if not ans.refused:
                        taken.append(back)
        at = now()
        for m in taken:
            _insert(db, m, m["from"], m.get("space"), print_of(m), at)
        _after_insert()
        return taken
    taken = (storage or DbFile()).transaction(write)
    if taken:
        _wake()
    got = messages_of(None, only=[id], storage=storage)["conversations"]
    return got[0] if got else None


def take_back(id, words, by=None, storage=None):
    """A hand-up taken back with its questions given back (layer 10d parts 4 and 5): one withdrawal, and every question
    it covers stays open for whoever may settle it, as today's `alert --settled` gives each wait back to the Assistant
    to answer. by None: Shepherdr's own close of a hand-up the developer answered on its card (their pick went to its
    Assistant's chat as their words), `taken-back:<id>` from its own sender, as settle takes one back when every
    question it covers is settled; by its Assistant: its own `withdrawal:<id>`, which the contract lets only that
    conversation's Assistant make. -> the conversation as messages_of shows it. Closed already: as it is, nothing
    written. Anything but a hand-up, or a sender the contract refuses: Refused, nothing written. Turned down: settle's
    withdrawn, which answers each covered question with the take-back's words and would then refuse the Assistant's
    own answer to it."""
    def write(db):
        book, fam, _closer = _book(db, [id])
        conv = book.convs.get(id)
        if conv is None or conv["kind"] != Kind.HAND_UP:
            raise Refused(Refusal.WRONG_TARGET, f"Only a recorded hand-up is taken back on its card, not {id}. Nothing "
                          "was changed.")
        if conv["state"] not in contract().live:
            return []
        h = conv["message"]
        back = _closing(book, dict(h, space=fam[id][1].get("space")), How.WITHDRAWN, str(words or ""), by or h["from"],
                        None, None, iso(now()))[-1]
        if by is None:
            back["id"] = f"{_CLOSER[How.TAKEN_BACK]}:{id}"
        ans = book.take(back, back["from"])
        if ans.refused or ans.expect != Expect.ACCEPTED:
            why = ans.refused or Refusal.INVALID
            raise Refused(Refusal(why), f"Not taken back: {id} ({why}). Nothing was changed.")
        _insert(db, back, back["from"], back.get("space"), print_of(back), now())
        _after_insert()
        return [back]
    taken = (storage or DbFile()).transaction(write)
    if taken:
        _wake()
    got = messages_of(None, only=[id], storage=storage)["conversations"]
    return got[0] if got else None


_TASK = re.compile(r"^task:([A-Za-z0-9][A-Za-z0-9-]*)$")


def _view(env, at, marks, c):
    return {**{k: env[k] for k in ("id", "kind", "act", "from", "to", "made") if k in env},
            **{k: env[k] for k in ("re", "supersedes", "body", "payload", "refs", "space") if env.get(k) not in (None, "")},
            "at": at, "marks": {to: {**m, "seen": c.seen(m["state"]).value} for to, m in marks.items()}}


def _answer_of(closing, fam):
    """What a closing answer said: {"pick", "label" (the pick's words, from the choices it was one of), "words",
    "parts"}, only what it has; None for a closing that answers nothing."""
    if closing.get("kind") != Kind.ANSWER:
        return None
    p = closing.get("payload") or {}
    opener = fam.get(closing.get("re"), (0, {}, 0))[1]
    labels = {o["id"]: o["label"] for o in (opener.get("payload") or {}).get("options") or []}
    out = {k: p[k] for k in ("pick", "words", "parts") if p.get(k)}
    if p.get("pick") in labels:
        out["label"] = labels[p["pick"]]
    return out or None


def messages_of(scope=None, *, since=None, limit=100, only=None, storage=None):
    """The one read of conversations -> {"conversations": [...], "left_out": how many past limit weren't returned}.
    scope: "task:<key>", "space:<id>" or None (everywhere). Each conversation once, newest activity first: {"id", "kind",
    "state", "space", "closed" ({how, by, with, at}, once it ended), "messages": in order, each with every recipient's
    mark, since, cause and seen}. since (ms): only conversations with a message recorded then or after. only: these
    conversation ids alone. A message that opens nothing and answers nothing recorded is a conversation of its own."""
    with (storage or DbFile()).reading() as db:
        if db is None:
            return {"conversations": [], "left_out": 0}
        if only is not None:
            ids = [x for x in only if _known(db, x)]
        elif scope is None:
            ids = [r[0] for r in db.execute("select id from messages")]
        elif scope.startswith("space:"):
            ids = [r[0] for r in db.execute("select id from messages where space = ?", (scope[6:],))]
        elif _TASK.match(scope):
            ref = _TASK.match(scope).group(1)
            ids = [r[0] for r in db.execute(
                "select id from messages where sender glob ? or re = ? or id in "
                "(select message from marks where recipient glob ?)", (f"*:{ref}", scope, f"*:{ref}"))]
        else:
            raise Fail(f"messages_of takes task:<key>, space:<id> or nothing, not {scope!r}.")
        book, fam, closer = _book(db, ids)

        def conv_of(mid, seen=()):
            env = fam[mid][1]
            if mid in book.convs:
                return mid
            up = env.get("re")
            return conv_of(up, seen + (mid,)) if up in fam and up not in seen else mid
        wanted = {conv_of(x) for x in ids if x in fam}
        if scope is not None and only is None:   # a hand-up covering one of these questions is theirs too
            wanted |= {h for h, c in book.convs.items() if c["kind"] == Kind.HAND_UP and wanted & set(
                (c["message"].get("payload") or {}).get("covers") or [])}
        groups = {}
        for mid in sorted(fam, key=lambda x: fam[x][0]):
            cid = conv_of(mid)
            if cid in wanted:
                groups.setdefault(cid, []).append(mid)
        out = []
        for cid, mids in groups.items():
            msgs = [_view(fam[m][1], fam[m][2], _record(db, m)["marks"], contract()) for m in mids]
            if since is not None and max(m["at"] for m in msgs) < since:
                continue
            conv = book.convs.get(cid)
            env = fam[cid][1]
            c = {"id": cid, "kind": env["kind"], "state": str(conv["state"]) if conv else None,
                 **({"space": env["space"]} if env.get("space") else {}), "messages": msgs,
                 "last": max(fam[m][0] for m in mids)}
            if cid in closer:
                won = fam[closer[cid]]
                c["closed"] = {"how": str(_how(won[1], cid)), "by": won[1]["from"], "with": closer[cid], "at": won[2]}
                said = _answer_of(won[1], fam)
                if said:   # what won, read on this conversation too (a hand-up's card closes its covered questions)
                    c["closed"]["answer"] = said
            out.append(c)
    out.sort(key=lambda c: -c.pop("last"))
    # (12d: and how many in each space, when any: a space's chat says only its own, #634)
    by = _by_space(out[limit:])
    return {"conversations": out[:limit], "left_out": max(0, len(out) - limit), **({"left_out_by_space": by} if by else {})}


def _by_space(convs):
    """how many conversations in each space ("" for none)"""
    by = {}
    for c in convs:
        by[c.get("space", "")] = by.get(c.get("space", ""), 0) + 1
    return by

PAGE_LIMIT = 200   # the page's read: the newest conversations, and how many it left out (messages_of's own count)


def page_read(after=0, limit=PAGE_LIMIT, storage=None):
    """The page's read of the store (layer 12b; the service runs `shepherdr-task messages --json --after <seq>` on each
    machine) -> {"seq": the change log's cursor now, "conversations", "left_out"} as messages_of gives them, or
    {"seq", "same": True} when nothing moved since `after` (a cursor outside the kept log reads everything again).
    Past the limit only settled history is left out: a conversation with a mark still waiting always comes. When any
    is left out, "left_out_by_space" says how many in each space (12d)."""
    moved = changes(after, storage)
    if after and not moved["rows"] and not moved["reset"]:
        return {"seq": moved["seq"], "same": True}
    got = messages_of(None, limit=limit, storage=storage)
    if got["left_out"]:
        # what still waits on someone (a mark not yet taken nor withdrawn) is never pushed out by newer ones: only
        # settled history is left out past the limit
        with (storage or DbFile()).reading() as db:
            waiting = [r[0] for r in db.execute("select distinct message from marks where state not in (?, ?)",
                                                (Mark.TAKEN.value, Mark.WITHDRAWN.value))] if db else []
        shown = {c["id"] for c in got["conversations"]}
        more = [c for c in messages_of(None, limit=len(waiting) + 1, only=waiting, storage=storage)["conversations"]
                if c["id"] not in shown]
        by = {k: n - _by_space(more).get(k, 0) for k, n in got.get("left_out_by_space", {}).items()}
        by = {k: n for k, n in by.items() if n > 0}
        got = {"conversations": got["conversations"] + more, "left_out": max(0, got["left_out"] - len(more)),
               **({"left_out_by_space": by} if by else {})}
    return {"seq": moved["seq"], **got}


def cmd_messages(args):
    print(json.dumps(page_read(max(0, int(args.after or 0))), ensure_ascii=False, separators=(",", ":")))


def latest(id, storage=None):
    """The message that stands for id now: id itself, or the newest that supersedes it, followed to the end (layer 10d:
    a question carried to another space's Assistant, reconcile.py). Every reader of a question by its natural key
    (wait-for, its receipts, settle) reads through this, so a carry never reads as gone."""
    with (storage or DbFile()).reading() as db:
        seen = [id]
        q = "select id, envelope from messages where instr(envelope, ?) > 0 order by rowid"
        while db is not None and (nxt := next((cid for cid, env in db.execute(q, (json.dumps(seen[-1]),))
                                               if cid not in seen and json.loads(env).get("supersedes") == seen[-1]), None)):
            seen.append(nxt)
        return seen[-1]


def of_kind(kind, storage=None):
    """[(id, envelope, {recipient: mark state})] of every message of this kind, in recorded order (layer 10d: the
    fan-out send's read of what is still owed, fan_send.open_of)."""
    with (storage or DbFile()).reading() as db:
        if db is None:
            return []
        marks = {}
        for mid, to, st in db.execute("select k.message, k.recipient, k.state from marks k join messages m "
                                      "on m.id = k.message where m.kind = ? order by k.rowid", (str(kind),)):
            marks.setdefault(mid, {})[to] = st
        return [(mid, json.loads(env), marks.get(mid, {})) for mid, env in
                db.execute("select id, envelope from messages where kind = ? order by rowid", (str(kind),))]


def held(cause, kind=None, storage=None):
    """[(message id, recipient, mark)] of every mark held for this cause (of this kind's messages), oldest first."""
    with (storage or DbFile()).reading() as db:
        if db is None:
            return []
        q = ("select k.message, k.recipient, k.since, k.evidence from marks k join messages m on m.id = k.message "
             "where k.state = ? and k.cause = ?" + (" and m.kind = ?" if kind else "") + " order by k.since")
        args = (Mark.HELD.value, HeldCause(cause).value) + ((str(kind),) if kind else ())
        return [(mid, to, {"state": Mark.HELD.value, "since": since, "cause": HeldCause(cause).value,
                           **({"evidence": json.loads(ev)} if ev else {})}) for mid, to, since, ev in db.execute(q, args)]


def holds(cid, storage=None):
    """The holds that still hold conversation cid's recipients, by id, oldest first (layer 10d part 4): each hold
    direct not yet ended by its resume, while cid is live (a hold ends with its task). The contract's held reach: a
    wake message to them waits for the hold's own event."""
    with (storage or DbFile()).reading() as db:
        if db is None:
            return []
        book = _book(db, [cid])[0]
    conv = book.convs.get(cid)
    return [h["id"] for h in conv["holds"]] if conv and conv["state"] in contract().live else []


def changes(after=0, storage=None):
    """The change log after `after` -> {"rows": [{seq, kind, subject, revision, at}], "seq": the cursor to read from
    next, "reset": the cursor is outside the kept log (older than its oldest row, or past its end, as after a restore):
    read the records again, then from "seq"}."""
    with (storage or DbFile()).reading() as db:
        if db is None:
            return {"rows": [], "seq": 0, "reset": after > 0}
        first, last = db.execute("select min(seq), max(seq) from changes").fetchone()
        top = db.execute("select seq from sqlite_sequence where name = 'changes'").fetchone()
        top = top[0] if top else 0
        rows = [{"seq": s, "kind": k, "subject": sub, "revision": r, "at": at} for s, k, sub, r, at in db.execute(
            "select seq, kind, subject, revision, at from changes where seq > ? order by seq", (after,))]
        reset = after > top or (first is not None and after < first - 1)
        return {"rows": rows, "seq": last or top, "reset": reset}


# ---- the authority copy (layer 10, part 10b; authority.py is its one caller) ----------------------------------------
# The authority keys as the settings file held them at its revision: one row, written in the same transaction as a
# settle would read it, so a revocation and a settle share the store's write lock (communication.md, "An authority
# switch and a settle share one boundary"). Made by its first write, not a numbered migration: a store an older
# Shepherdr opens keeps its user_version and stays writable there after a rollback (it never reads this table).
# Turned down: migration 2, which an older Shepherdr refuses as "written by a newer Shepherdr".
AUTHORITY_TABLE = ("create table if not exists authority (id integer primary key check (id = 1), "
                   "revision integer not null, keys text not null, at integer not null)")


def _authority_row(db):
    if db is None or not db.execute("select 1 from sqlite_master where name = 'authority'").fetchone():
        return None
    row = db.execute("select revision, keys from authority where id = 1").fetchone()
    return {"revision": row[0], "settings": json.loads(row[1])} if row else None


def authority_copy(storage=None, db=None):
    """The copy as committed -> {"revision", "settings"} or None (none written yet). db: inside a caller's own write
    transaction (a settle's, 10c), read on that connection."""
    if db is not None:
        return _authority_row(db)
    with (storage or DbFile()).reading() as rd:
        return _authority_row(rd)


def authority_write(fn, storage=None):
    """fn(copy) under the store's write lock -> (revision, settings) to keep as the copy, or None to keep it as it is;
    committed in one transaction with its change row. -> what fn returned. NotSaved when the commit failed."""
    def write(db):
        db.execute(AUTHORITY_TABLE)
        out = fn(_authority_row(db))
        if out is not None:
            revision, settings = out
            at = now()
            db.execute("insert into authority (id, revision, keys, at) values (1, ?, ?, ?) on conflict (id) do update "
                       "set revision = excluded.revision, keys = excluded.keys, at = excluded.at",
                       (revision, json.dumps(settings, separators=(",", ":")), at))   # its order kept: settings_for reads it
            _log(db, "authority", "settings", revision, at)
        return out
    return (storage or DbFile()).transaction(write)


# ---- a project's conversations carried to another channel's store (channels phase 2 part 3, project_move.py) --------
# Three calls, each one transaction: carry_out reads every message of the spaces' conversations with their marks and
# operations, as recorded; carry_in writes them into another store (the same message again is the same message: its
# row and marks take the carried ones, never a second copy; the same id with other words is refused); carry_drop
# removes them from this store, once nothing about them changed since carry_out read them (else Changed: read again).
_COLS = {"messages": ("id", "kind", "act", "sender", "space", "re", "made", "envelope", "print", "at", "revision"),
         "marks": ("message", "recipient", "state", "since", "cause", "evidence"),
         "operations": ("op", "message", "caller", "command", "n", "target", "label", "pass", "result", "at")}


class Changed(Fail):
    """A carried conversation changed (a mark moved, a message joined it) between its carry and its removal."""


def _carry_rows(db, ids):
    """The rows of these messages, by table; a table an older store lacks (operations, migration 2) reads as none."""
    if db is None:
        return {t: [] for t in _COLS}
    want = json.dumps(sorted(ids))
    key = {"messages": "id", "marks": "message", "operations": "message"}
    have = {r[0] for r in db.execute("select name from sqlite_master where type = 'table'")}
    return {t: [list(r) for r in db.execute(f"select {', '.join(cols)} from {t} where {key[t]} in "
                                            "(select value from json_each(?)) order by rowid", (want,))] if t in have else []
            for t, cols in _COLS.items()}


class _Pinned:
    """A storage whose reads are one connection already open: carry_out's reads in one snapshot."""

    def __init__(self, db):
        self.db = db

    @contextlib.contextmanager
    def reading(self):
        yield self.db


def _spans(db, ids):
    """The carried hand-ups that also cover a question not carried (another project's): splitting one between two
    stores would take it from the other's conversations."""
    out = []
    for mid, env in db.execute("select id, envelope from messages where kind = ? and id in (select value from "
                               "json_each(?)) order by rowid", (Kind.HAND_UP.value, json.dumps(sorted(ids)))):
        if any(c not in ids for c in (json.loads(env).get("payload") or {}).get("covers") or []):
            out.append(mid)
    return out


def _beside(db, ids, spaces):
    """The messages not carried that name the spaces or answer a carried one (none at carry_out's read: one since is
    news the carry would leave behind)."""
    return [r[0] for r in db.execute(
        "select id from messages where id not in (select value from json_each(?)) and (space in "
        "(select value from json_each(?)) or re in (select value from json_each(?))) order by id",
        (json.dumps(sorted(ids)), json.dumps(sorted(spaces)), json.dumps(sorted(ids))))] if db is not None else []


def carry_out(spaces, storage=None):
    """Every message of these spaces' conversations (messages_of's, replies and hand-ups with them), with its marks and
    operations as recorded, all read in one snapshot (a message recorded meanwhile is either in it or news to
    carry_drop) -> {"ids": [...], "spaces": [...], "beside": [...], "spans": [hand-ups that also cover a question not
    carried: the carry is refused while any], "messages", "marks", "operations"}."""
    with (storage or DbFile()).reading() as db:
        if db is None:
            return {"ids": [], "spaces": sorted(spaces), "beside": [], "spans": [], **_carry_rows(None, ())}
        db.execute("begin")
        try:
            ids = set()
            for s in spaces:
                for c in messages_of(f"space:{s}", limit=1 << 30, storage=_Pinned(db))["conversations"]:
                    ids |= {m["id"] for m in c["messages"]}
            return {"ids": sorted(ids), "spaces": sorted(spaces), "beside": _beside(db, ids, spaces),
                    "spans": _spans(db, ids), **_carry_rows(db, ids)}
        finally:
            db.execute("rollback")


def carry_in(rows, storage=None):
    """carry_out's rows written into this store in one transaction -> how many messages were new here. A message here
    already with the same print takes the carried row and marks (a carry run again); with another print it is refused,
    nothing written. Each is logged as a change, so a page's cursor reads them."""
    if not rows["ids"]:
        return 0

    def write(db):
        at, new = now(), 0
        for r in rows["messages"]:
            m = dict(zip(_COLS["messages"], r))
            had = db.execute("select print from messages where id = ?", (m["id"],)).fetchone()
            if had and had[0] != m["print"]:
                raise Refused(Refusal.SAME_ID_OTHER_PRINT, f"Not carried: a message {m['id']} with other words is "
                              "recorded there already. Nothing was written.")
            if had:
                db.execute(f"update messages set {', '.join(c + ' = ?' for c in _COLS['messages'][1:])} where id = ?",
                           (*r[1:], m["id"]))
            else:
                db.execute(f"insert into messages ({', '.join(_COLS['messages'])}) values "
                           f"({', '.join('?' * len(r))})", r)
                new += 1
        for t in ("marks", "operations"):
            for r in rows[t]:
                db.execute(f"insert or replace into {t} ({', '.join(_COLS[t])}) values ({', '.join('?' * len(r))})", r)
        for r in rows["messages"]:
            _log(db, "message", r[0], r[_COLS["messages"].index("revision")], at)
        return new
    return (storage or DbFile()).transaction(write)


def carry_drop(rows, storage=None):
    """The carried messages removed from this store, with their marks and operations, in one transaction -> how many.
    Refused (Changed), nothing removed, when any changed since carry_out read them or a message about them or their
    spaces was recorded since: carry them again first."""
    if not rows["ids"]:
        return 0

    def write(db):
        now_rows = _carry_rows(db, rows["ids"])
        if _beside(db, rows["ids"], rows["spaces"]) != rows["beside"] or any(now_rows[t] != rows[t] for t in _COLS):
            raise Changed("the conversations changed while the move carried them")
        want = json.dumps(rows["ids"])
        for t, key in (("operations", "message"), ("marks", "message"), ("messages", "id")):
            db.execute(f"delete from {t} where {key} in (select value from json_each(?))", (want,))
        at = now()
        for s in rows["spaces"]:
            _log(db, "moved", s, 0, at)
        return len(rows["ids"])
    return (storage or DbFile()).transaction(write)


def backup(dest, storage=None):
    """A copy of the store at dest, whole (SQLite's online backup), taken while writers carry on."""
    (storage or DbFile()).backup_to(dest)


def restore(src, storage=None):
    """The store replaced whole by the copy at src. Readers whose cursor is past its log read `reset`."""
    (storage or DbFile()).restore_from(src)


def down(told_file, storage=None):
    """The rollback's down step to the tag before the outbox, whose wait-for reads only .asks-told.json: each typed ask's
    question marked typed or taken goes into its `told` map, one held while its Assistant starts into `pending`; merged
    with what is there, never removing, and the same when run again. The store stays beside it, unread there."""
    told, pending = {}, {}
    with (storage or DbFile()).reading() as db:
        if db is not None:
            for mid, since, state_, cause, ev in db.execute(
                    "select k.message, k.since, k.state, k.cause, k.evidence from marks k join messages m on "
                    "m.id = k.message where m.kind = ? and m.id like 'question:%'", (Kind.QUESTION.value,)):
                ask = mid.rsplit(":", 1)[1]
                if state_ in (Mark.TYPED.value, Mark.TAKEN.value):
                    told[ask] = since
                elif state_ == Mark.HELD.value and cause == HeldCause.STARTING.value:
                    pending[ask] = {**(json.loads(ev) if ev else {}), "at": since}
    with durable.Lock(told_file + ".lock"):
        try:
            with open(told_file) as f:
                rec = json.load(f)
        except FileNotFoundError:
            rec = {}
        rec = rec if isinstance(rec, dict) else {}
        for part, add in (("told", told), ("pending", pending)):
            have = rec.get(part) if isinstance(rec.get(part), dict) else {}
            for k, v in add.items():
                have.setdefault(k, v)
            rec[part] = have
        rec["pending"] = {k: v for k, v in rec["pending"].items() if k not in rec["told"]}
        durable.write_json(told_file, rec, sync=True)
    return {"told": len(told), "pending": len(pending)}
