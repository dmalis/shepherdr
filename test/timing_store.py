"""A scratch conversation store for the core rebuild's baseline (docs/specs/communication.md, Build order row 1): the
bridge measurement's database, its one writer and the bridge command's read. Test fixtures only: the real store is
row 5's, and its schema may differ; this one is shaped as the spec says (conversations, envelopes, recipient marks and
a payload-free change log, in one SQLite file, the ordinary rollback journal).

    python3 test/timing_store.py make <db> [--tasks N]        a day's records and a week's change log
    python3 test/timing_store.py write <db> <wake file>         the writer: one commit per line on stdin, then a wake;
                                                                 prints each commit's time (ms since the epoch)
    python3 test/timing_store.py read <db> <after seq> [--as-task]
                                                                 the bridge command: the changed subjects after a
                                                                 cursor, each read once, as JSON on stdout

`--as-task` starts the read the way a fresh shepherdr-task command starts: its whole package imported (from
$TIMING_TASK_BIN when set: the bridge measurement's copy), no bytecode kept (as the installed one runs:
sys.dont_write_bytecode), and
never its first-run setup (layout.ensure, rename.ensure), which only touch the account's own folders."""
import argparse
import json
import os
import random
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASK_BIN = os.path.join(ROOT, "mods", "tasks", "bin")

# A busy day on one machine, from the spec's "What today's traffic showed": 100 tasks, each with about ten
# conversations of three messages (questions, news, review results, settings), every message with one or two
# recipients; the change log a full week of such days (its bound is 7 days or 100,000 rows: the worst a reader meets).
CONVERSATIONS_PER_TASK = 10
MESSAGES_PER_CONVERSATION = 3
LOG_DAYS = 7

SCHEMA = """
CREATE TABLE conversations (id TEXT PRIMARY KEY, task TEXT NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL,
                            opened REAL NOT NULL, closed REAL, revision INTEGER NOT NULL);
CREATE TABLE envelopes (id TEXT PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id), act TEXT NOT NULL,
                        kind TEXT NOT NULL, sender TEXT NOT NULL, recipients TEXT NOT NULL, re TEXT, made REAL NOT NULL,
                        body TEXT NOT NULL, print TEXT NOT NULL);
CREATE INDEX envelopes_by_conversation ON envelopes(conversation);
CREATE TABLE marks (envelope TEXT NOT NULL REFERENCES envelopes(id), recipient TEXT NOT NULL, state TEXT NOT NULL,
                    since REAL NOT NULL, cause TEXT, PRIMARY KEY (envelope, recipient));
CREATE TABLE changes (seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL, revision INTEGER NOT NULL);
"""
SCHEMA_VERSION = 1
KINDS = ("question", "answer", "news", "review-result", "setting")
BODY = ("The review found two things to fix in the settings page: the save button stays grey after an edit, and the "
        "undo line names the wrong key. Both are small; the second one changes what the person reads. ")


def connect(db, readonly=False):
    if readonly:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    else:
        c = sqlite3.connect(db, timeout=5, isolation_level=None)
    c.execute("PRAGMA busy_timeout = 5000")
    return c


def make(db, tasks=100, seed=1):
    """A store of a busy day's records and a week's change log. -> its counts."""
    rnd = random.Random(seed)
    if os.path.exists(db):
        os.remove(db)
    c = connect(db)
    c.executescript(SCHEMA)
    c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    now = time.time()
    c.execute("BEGIN")
    seq = 0
    counts = {"conversations": 0, "envelopes": 0, "marks": 0, "changes": 0}
    for day in range(LOG_DAYS):
        keep = day == LOG_DAYS - 1          # only the newest day's records stay; older days left only their log rows
        for t in range(tasks):
            task = f"proj#{day * tasks + t}"
            for n in range(CONVERSATIONS_PER_TASK):
                conv = f"{task}:c{n}"
                kind = rnd.choice(KINDS)
                for m in range(MESSAGES_PER_CONVERSATION):
                    env = f"{conv}:m{m}"
                    made = now - (LOG_DAYS - day) * 86400 + rnd.random() * 86400
                    to = rnd.sample(["assistant", "worker", "reviewer", "developer"], rnd.choice((1, 2)))
                    if keep:
                        if m == 0:
                            c.execute("INSERT INTO conversations VALUES (?,?,?,?,?,?,?)",
                                      (conv, task, kind, "closed" if rnd.random() < 0.9 else "open", made, None, 1))
                            counts["conversations"] += 1
                        c.execute("INSERT INTO envelopes VALUES (?,?,?,?,?,?,?,?,?,?)",
                                  (env, conv, "opens" if m == 0 else "accepts", kind, "worker", json.dumps(to),
                                   conv if m else None, made, BODY * rnd.choice((1, 2, 4)), f"p{rnd.getrandbits(64):x}"))
                        counts["envelopes"] += 1
                        for r in to:
                            c.execute("INSERT INTO marks VALUES (?,?,?,?,?)", (env, r, "taken", made, None))
                            counts["marks"] += 1
                    # one row for the envelope, one per mark, one for the conversation's revision
                    for subject in (env, *[f"{env}@{r}" for r in to], conv):
                        seq += 1
                        c.execute("INSERT INTO changes VALUES (?,?,?,?)", (seq, "change", subject, 1))
                        counts["changes"] += 1
    c.execute("COMMIT")
    c.close()
    return counts


def last_seq(db):
    c = connect(db, readonly=True)
    try:
        return c.execute("SELECT COALESCE(MAX(seq), 0) FROM changes").fetchone()[0]
    finally:
        c.close()


def commit(c, n):
    """The writer's one change: a new answer in an open conversation, its recipient's mark and the conversation's new
    revision, with their change-log rows, in one transaction (G6). -> the conversation's id."""
    open_ = c.execute("SELECT COUNT(*) FROM conversations WHERE state = 'open'").fetchone()[0]
    conv = c.execute("SELECT id FROM conversations WHERE state = 'open' ORDER BY id LIMIT 1 OFFSET ?",
                     (n % min(open_, 50),)).fetchone()[0]
    env = f"{conv}:bridge{n}:{time.time_ns()}"
    now = time.time()
    c.execute("BEGIN IMMEDIATE")
    c.execute("INSERT INTO envelopes VALUES (?,?,?,?,?,?,?,?,?,?)",
              (env, conv, "closes", "answer", "developer", '["worker"]', conv, now, f"Answer {n}", f"p{n}"))
    c.execute("INSERT INTO marks VALUES (?,?,?,?,?)", (env, "worker", "pending", now, None))
    c.execute("UPDATE conversations SET revision = revision + 1 WHERE id = ?", (conv,))
    rev = c.execute("SELECT revision FROM conversations WHERE id = ?", (conv,)).fetchone()[0]
    for subject, kind in ((env, "envelope"), (f"{env}@worker", "mark"), (conv, "conversation")):
        c.execute("INSERT INTO changes (kind, subject, revision) VALUES (?,?,?)", (kind, subject, rev))
    c.execute("COMMIT")
    return conv


def wake(path):
    """The local wake: the file's time moves (start_after.py's wake file does the same for the scheduler)."""
    with open(path, "a"):
        pass
    os.utime(path, None)


def read(c, after):
    """The bridge's read: every log row after the cursor, each changed conversation read once, as it is now.
    -> {"seq": the new cursor, "conversations": [{id, state, revision, envelopes: [{id, act, kind, body, marks}]}]}."""
    rows = c.execute("SELECT seq, kind, subject FROM changes WHERE seq > ? ORDER BY seq", (after,)).fetchall()
    seq = rows[-1][0] if rows else after
    convs = []
    for subject in dict.fromkeys(s for _, k, s in rows if k == "conversation"):
        row = c.execute("SELECT id, state, revision FROM conversations WHERE id = ?", (subject,)).fetchone()
        if not row:
            continue
        envs = []
        for e in c.execute("SELECT id, act, kind, body FROM envelopes WHERE conversation = ? ORDER BY made", (subject,)):
            marks = [{"recipient": r, "state": s} for r, s in
                     c.execute("SELECT recipient, state FROM marks WHERE envelope = ?", (e[0],))]
            envs.append({"id": e[0], "act": e[1], "kind": e[2], "body": e[3], "marks": marks})
        convs.append({"id": row[0], "state": row[1], "revision": row[2], "envelopes": envs})
    return {"seq": seq, "conversations": convs}


def as_task():
    """What a fresh shepherdr-task process pays before its command runs: the package, compiled from source, with the
    modules its entry point (mods/tasks/bin/shepherdr-task) loads first. Their checks (layout.ensure, rename.ensure)
    are not run: they look at the person's own Shepherdr data, a stat or two when it is already moved."""
    sys.dont_write_bytecode = True
    sys.path.insert(0, os.environ.get("TIMING_TASK_BIN") or TASK_BIN)
    import shepherdr_task.layout  # noqa: F401
    import shepherdr_task.rename  # noqa: F401
    import shepherdr_task.cli  # noqa: F401


def main(argv=None):
    p = argparse.ArgumentParser(prog="timing_store.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("db")
    m.add_argument("--tasks", type=int, default=100)
    w = sub.add_parser("write")
    w.add_argument("db")
    w.add_argument("wake")
    r = sub.add_parser("read")
    r.add_argument("db")
    r.add_argument("after", type=int)
    r.add_argument("--as-task", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "make":
        print(json.dumps(make(a.db, a.tasks)))
    elif a.cmd == "write":
        c = connect(a.db)
        for n, _ in enumerate(sys.stdin):
            commit(c, n)
            t = time.time() * 1000
            wake(a.wake)
            print(json.dumps({"n": n, "committed": t}), flush=True)
    else:
        if a.as_task:
            as_task()
        c = connect(a.db, readonly=True)
        json.dump(read(c, a.after), sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
