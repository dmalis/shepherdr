"""dmalis/shepherdr#639: a worker's typed ask (`herdr-task ask`, Stalls 2d: fork/specs/typed-asks.md) stays open until
it is answered, and one that still closes unanswered is never silent.

- **Herdr's own notices are no one writing.** Herdr tells a worker some things in plain words, never in a tag: a
  heads-up (its base moved and now conflicts: heads_up.py; a stacked task's base moved: stack.py) and its notices about
  its reviewer or helper (reviewers.py, reviewer_start.py, agent_menu.py). someone_wrote() read them as someone writing,
  so a heads-up closed the task's open ask as moved-on 15 s after it asked. Each builder is marked at its sender
  (@notice): each line it builds ends with Herdr's tag MARK, which goes with it on every way it is delivered, and
  someone_wrote() drops a line that ends with it, alone or in the `<hc from="…">` wrapper hc send puts round a message
  sent from a terminal (a restack an Assistant's command made). Anything else counts, a reply that starts with a
  notice's own words too. Its words are unchanged; the chat hides the tag. Notices already held when this came in are
  marked once by their first words (upgrade()).
- **A close before its answer is told.** An ask that closes unanswered because someone wrote to its agent after it
  asked (wait_record: the person, its Assistant in plain chat, another terminal) or because its worker asked a newer
  question (asks.cmd_ask) leaves a notice on its task (`ask_closed`). Each news pass that writes the task's list, its
  task archived or not, makes sure its Assistant's line is in the outbox (the question as news, even when it was told
  before: a duplicate is cheap, a lost question isn't). The notice stays on the task until the news state says hc
  delivered that line to an Assistant whose agent was in front (sent()): a failed save, a lost or expired outbox line,
  or an Assistant that exited (its line is never put in the six-hour held queue: can_send(), and a send that held it
  is no delivery) only means it is told again later. Its worker gets one Herdr line at its next rest, held as news,
  never into a turn (a newer question's own `ask` says it at once instead). Both lines are tagged <herdr-news>, so
  neither is someone writing. An answer, `--settled`, the task ending, or the person's Stop (which pauses it, to come
  back under the same wait) end it as before, with nothing more said.
"""

import functools
import hashlib
import json
import os
import re

EVENT = "ask-closed"
TOLD = "ask_closed_told"  # news state: "<task key>|<wait id>" -> when an Assistant took its line
KEEP_MS = 14 * 86400000  # an outbox line or told mark this old goes (a notice on its task makes its line again)
WAIT = re.compile(r'<herdr-news [^>]*\bevent="' + EVENT + r'"[^>]*\bwait="([^"]+)"')
WRAP = re.compile(r'^<hc from="[^"\n]*">|</hc>$')  # hc send's wrapper round a message sent from a terminal
WORKER_WHY = {"moved-on": "a message reached you after you asked, which Herdr counts as the chat moving on"}
ASSISTANT_WHY = {"moved-on": "a message reached its worker after it asked", "replaced": "its worker asked a newer question"}


# Ends each line of Herdr's own plain notices, with the hash of that line's words (so words before or after it are not
# Herdr's) and the notice's own id: the chat hides it (core/chat-log.js hides Herdr's own tags), someone_wrote() skips
# the line when the record (RECORD) says it is that notice's delivery
MARK = '<herdr-notice h="{}" n="{}"/>'
MARKED = re.compile(r'^(.*?)\s*<herdr-notice h="([0-9a-f]{12})"(?: n="([0-9a-f]{16})")?/>$')  # (#639's had no id)
# How Herdr's plain notices began before #639 marked them: only for those already in the held queue at the upgrade
LEGACY = re.compile(r"^(?:Heads-up from Herdr: |Herdr: your reviewer \S+ (?:ended in an error|never started|hasn't begun|"
                    r"froze before|has begun now)|Herdr: [^\n]{1,120}? waits on [^\n]{1,60}?'s own )")
# dmalis/shepherdr#653: a mark counts by this record, never by its look. Every marked line Herdr makes is put in it by
# its id before it goes anywhere, and the first session log that carries it binds it to that delivery (its log and
# when: bind()); a later verbatim copy, in that log or another, is someone writing. {"since": ms, "n": {id: [hash, at
# ms] or [hash, at ms, log, logged ms]}}: since is when this record began (a #639 mark, which has no id, is Herdr's only
# in a line logged before then). Kept as long as a stopped task's held messages (news.TASK_KEEP_MS), at most RECORD_MAX
# ids. An id it doesn't have (dropped, or its write failed) leaves an ask open, as no record at all does: a question
# kept open wrongly is fixed by its answer, one closed wrongly isn't.
RECORD = ".herdr-notices.json"
RECORD_KEEP_MS = 14 * 86400000
RECORD_MAX = 4000


def _hash(words):
    return hashlib.sha1(" ".join(words.split()).encode()).hexdigest()[:12]


def _parts(line):
    """(hash, id or None) of line's MARK when it hashes its words, alone or in hc's wrapper; else None."""
    m = MARKED.match(WRAP.sub("", line.strip()).strip())
    return (m.group(2), m.group(3)) if m and m.group(1).strip() and _hash(m.group(1)) == m.group(2) else None


def _record_path():
    from .base import STORE
    return os.path.join(STORE, RECORD)


_read = [None, None]  # (path, mtime, size) the record was last read at, and what it held


def _record():
    """The record (RECORD), or None when there is none or it can't be read."""
    p = _record_path()
    try:
        st = os.stat(p)
    except OSError:
        return None
    key = (p, st.st_mtime_ns, st.st_size)
    if _read[0] != key:
        try:
            with open(p) as f:
                rec = json.load(f)
            rec = rec if isinstance(rec, dict) and isinstance(rec.get("n"), dict) and isinstance(rec.get("since"), int) \
                else None
        except (OSError, ValueError):
            rec = None
        _read[:] = [key, rec]
    return _read[1]


def _change(edit):
    """Runs edit(ids) on the record's ids under its lock, the old ones dropped, and saves it. False when it can't be
    written (its callers leave the ask open then: _own)."""
    import fcntl
    from .base import now
    p, at = _record_path(), now()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _read[0] = None
            rec = _record() or {"since": at, "n": {}}  # none yet, or unreadable: a new one from now
            ids = {n: v for n, v in rec["n"].items() if isinstance(v, list) and len(v) in (2, 4) and isinstance(v[1], int)}
            if edit(ids) is False:
                return True
            keep = sorted(((v[1], n) for n, v in ids.items()), key=lambda x: x[0])  # (stable: made in the same ms, in order)
            for _, n in keep[:max(0, len(keep) - RECORD_MAX)] + [x for x in keep if x[0] < at - RECORD_KEEP_MS]:
                ids.pop(n, None)
            tmp = f"{p}.{os.getpid()}.tmp"
            with open(tmp, "w") as f:
                json.dump({"since": rec["since"], "n": ids}, f)
            os.replace(tmp, p)
            _read[0] = None
            return True
    except OSError:
        return False


def _keep(made):
    """Puts made ({id: hash}) in the record before they go anywhere. One whose write fails is unknown: it leaves an
    ask open (_own)."""
    from .base import now
    at = now()
    _change(lambda ids: ids.update({n: [h, at] for n, h in made.items()}))


def bind(log, seen):
    """seen: {id: logged ms}, where log (a session log's path) first carries each notice. Each one the record has binds
    to the delivery logged first (its log and when): its own, or one logged earlier than the one it has. Nothing to bind
    writes nothing; a write that fails leaves them unbound (then only a copy in the same log tail is told apart)."""
    rec = _record()
    todo = {n: ms for n, ms in seen.items() if rec and n in rec["n"] and isinstance(rec["n"][n], list)
            and (len(rec["n"][n]) != 4 or rec["n"][n][2:] != [log, ms] and ms < rec["n"][n][3])}
    if not todo:
        return

    def edit(ids):
        moved = False
        for n, ms in todo.items():
            v = ids.get(n)
            if v and (len(v) != 4 or ms < v[3]):
                ids[n] = v[:2] + [log, ms]
                moved = True
        return moved
    _change(edit)


def _own(line, rec, earlier, where):
    """Whether line is one of Herdr's own notices: its MARK hashes its words and the record (rec, None when it can't be
    read) says it is that notice's delivery: where ((log, logged ms) of the line, None when not from a log) is the one
    it was bound to (bind()), or none is bound yet and no line before it carries it (earlier: the ids seen before it). A
    copy is someone writing. With no record, or an id it doesn't have, a marked line leaves the ask open. A #639 mark (no
    id) is Herdr's only in a line logged before the record began, or with no record at all."""
    p = _parts(line)
    if not p:
        return False
    h, n = p
    if rec is None:
        return n not in earlier if n else True
    if n is None:
        return bool(where) and where[1] < rec["since"]
    if n in earlier:
        return False
    e = rec["n"].get(n)
    if e is None:
        return True  # dropped, or its write failed: unknown, so the ask stays open
    if e[:1] != [h]:
        return False
    return len(e) != 4 or where is None or list(where) == e[2:]


def ids(text):
    """The notice ids of text's marked lines."""
    return {p[1] for p in map(_parts, str(text or "").split("\n")) if p and p[1]}


def first_logged(log, entries, when):
    """The notice ids the session log `log` carries, each with when (ms) the line that first carries it was logged, as
    bind() takes them. entries: the parsed tail of the log (written_since's), when(d) its line's ms; an id the tail's
    own first line carries may have been logged earlier, so the whole log is searched for it."""
    from .agents import from_person
    out = {}
    for d in entries:
        for n in ids(from_person(d)):
            if n not in out:
                out[n] = when(d)
    rec = _record()
    unbound = [n for n in out if rec and isinstance(rec["n"].get(n), list) and len(rec["n"][n]) != 4]
    if unbound and log:
        try:
            with open(log, "rb") as f:
                for raw in f:
                    hit = [n for n in unbound if n.encode() in raw]
                    if not hit:
                        continue
                    try:
                        ms = when(json.loads(raw))
                    except ValueError:
                        continue
                    for n in hit:
                        if ms is not None and (out[n] is None or ms < out[n]):
                            out[n] = ms
                        unbound.remove(n)
                    if not unbound:
                        break
        except OSError:
            pass
    return {n: ms for n, ms in out.items() if ms is not None}


def marked(text):
    """text with each of its lines marked as Herdr's own (MARK), each with an id of its own put in the record first."""
    from .base import now
    lines, made = str(text).split("\n"), {}
    for i, x in enumerate(lines):
        if x.strip() and not _parts(x):
            n = "%08x%s" % (now() // 1000 & 0xFFFFFFFF, os.urandom(4).hex())
            made[n] = _hash(x)
            lines[i] = f"{x} {MARK.format(made[n], n)}"
    if made:
        _keep(made)
    return "\n".join(lines)


def notice(build):
    """Marks a builder of one of Herdr's plain notices to an agent: each line it builds ends with MARK, which goes with
    the notice on every way it is delivered (hc send, the held queue, a stopped task's kept messages), so it is never
    lost. Its words are unchanged."""
    @functools.wraps(build)
    def built(*a, **kw):
        text = build(*a, **kw)
        return marked(text) if text else text
    return built


def _flag(name=".herdr-notices-marked-2"):
    """The upgrade's done flag: #653's own (#639's, ".herdr-notices-marked", may sit beside a queue it never saved)."""
    from .base import STORE
    return os.path.join(STORE, name)


def _queued_by_herdr(x):
    """#653: what shows a held entry is one of Herdr's notices, apart from its words: held as news (news_send's own
    path: hc send's notices to a worker, a person's or an Assistant's reply, are held as "send"), not from a page (its
    mark), and the whole entry begins as Herdr's did (another Assistant's message held as news is in its own tag)."""
    return (x.get("how") == "news" and not x.get("mark") and isinstance(x.get("text"), str)
            and bool(LEGACY.match(x["text"].lstrip())))


def upgrade(held):
    """Once, the first time the held queue (news.HELD) is opened after #653 came in, in held (in memory): an entry
    Herdr queued (_queued_by_herdr) gets the MARK on its lines that begin as Herdr's notices did before #639 (LEGACY).
    A #639 mark (no id) gets an id of its own when a #639 builder made it (held after #639's upgrade ran: its flag's
    time, or with none) or its entry is Herdr's; else (#639's upgrade marked a reply held then by its words) it goes, the
    words someone wrote. True while it is still to do: the caller saves held, then upgraded() records it done (never
    before that save, so a failed save leaves it to do; done again, it changes nothing: a line it marked has its id). A
    notice held as "send" before #639 (a restack, a reviewer notice) has no such evidence and stays unmarked: its
    delivery reads as someone writing, as before #639. A closed question's line to an Assistant held before (unheld())
    goes, in the same save."""
    if os.path.exists(_flag()):
        return False
    try:
        old = os.path.getmtime(_flag(".herdr-notices-marked")) * 1000
    except OSError:
        old = None
    for items in held.values() if isinstance(held, dict) else []:
        for x in items if isinstance(items, list) else []:
            if not isinstance(x, dict) or not isinstance(x.get("text"), str):
                continue
            herdr, built = _queued_by_herdr(x), old is None or (x.get("at") or 0) > old
            lines = []
            for y in x["text"].split("\n"):
                p = _parts(y)
                if p and p[1] is None:
                    words = MARKED.match(y.strip()).group(1)  # (a held line: never in hc's wrapper)
                    y = marked(words) if built or herdr else words
                elif not p and herdr and LEGACY.match(y.strip()):
                    y = marked(y)
                lines.append(y)
            x["text"] = "\n".join(lines)
    unheld(held)
    return True


MARK_639 = '<herdr-notice h="{}"/>'  # #639's mark, before each notice had its id


def upgraded():
    """upgrade() is done: the held queue it marked is saved. A flag that can't be written leaves it to do again."""
    try:
        with open(_flag(), "w"):
            pass
    except OSError:
        pass


def unheld(held):
    """dmalis/shepherdr#646: a closed question's line to an Assistant held before #653 (its restart had failed), while
    the outbox kept it too, goes: only the outbox tells it (its notice stays on its task until an Assistant takes it).
    Its worker's own line (held for its task) stays."""
    for addr, items in list(held.items()) if isinstance(held, dict) else []:
        if not isinstance(items, list):
            continue
        hit = [x for x in items if isinstance(x, dict) and not x.get("task") and isinstance(x.get("text"), str)
               and WAIT.search(x["text"])]
        for x in hit:
            x["text"] = "\n".join(y for y in x["text"].split("\n") if not WAIT.search(y))
        items[:] = [x for x in items if x not in hit or x["text"].strip()]
        if hit and not items:
            held.pop(addr)


def herdr_own(text, earlier=(), where=None):
    """text without the lines Herdr built as its own plain notices (_own()): what is left is someone writing. earlier:
    the notice ids seen before text (an earlier line of the same log): one of them again is a copy, someone writing.
    where: (its log, when it was logged), when text is a line of a session log."""
    rec, seen, out = _record(), set(earlier), []
    for x in str(text or "").split("\n"):
        if not _own(x, rec, seen, where):
            out.append(x)
        p = _parts(x)
        if p and p[1]:
            seen.add(p[1])
    return "\n".join(out)


def closed(t, a, how, at, **more):
    """Task t's ask `a` closes unanswered (how: moved-on, replaced): its outcome, and a notice kept on the task until an
    Assistant took its line (tell(), sent())."""
    a["outcome"] = {"how": how, "at": at, **more}
    t.setdefault("ask_closed", []).append({"id": a["id"], "q": str(a.get("q") or ""), "how": how, "at": at})


def _attr(x):
    return str(x).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def _esc(x):
    return str(x).replace("<", "‹").replace(">", "›")


def _q(n):
    return " ".join(str(n.get("q") or "").split())


def worker_line(ref, n):
    """What its worker is told of notice n: its question closed, and why."""
    text = (f"Your question to your Assistant closed without an answer: {WORKER_WHY.get(n['how'], n['how'])}. The question "
            f"was: {_q(n)} If you still need its answer, ask again with herdr-task ask; else carry on.")
    return f'<herdr-news task="{_attr(ref)}" event="{EVENT}" wait="{_attr(n["id"])}">{_esc(text)}</herdr-news>'


def assistant_line(s, t, n):
    """What its Assistant is told of notice n: the question, and that it closed without an answer."""
    text = (f"{s.name(t)}'s question closed without an answer ({ASSISTANT_WHY.get(n['how'], n['how'])}): {_q(n)} · "
            + ("Its newer question comes as its own line." if n["how"] == "replaced" else
               "Its worker was told; if it still needs an answer, send it to its worker, or it asks again."))
    return f'<herdr-news task="{_attr(s.ref(t))}" event="{EVENT}" wait="{_attr(n["id"])}">{_esc(text)}</herdr-news>'


def _wait(x):
    """The wait an outbox line tells of, when it is an ask-closed line (its tag may carry urgent's mark too)."""
    m = WAIT.match(x.get("text") or "") if x.get("event") == EVENT else None
    return m.group(1) if m else None


def tell(s, t, live, outbox, state, entry):
    """The news pass, on a list it writes, for task t, archived or not: a notice an Assistant took (state's TOLD) leaves
    the task; for each other one its worker's line is held once for its agent's next rest (live: its running agents;
    none, kept for the agent that restarts the task), and its Assistant's line is queued unless the outbox has one for
    that wait already. entry: the outbox fields news_pass gives a line of this task (key, space, folder, status, urgent)."""
    from .base import now
    key, told = entry["key"], state.setdefault(TOLD, {})
    notes = [n for n in t.get("ask_closed") or [] if isinstance(n, dict) and n.get("id")]
    ids = {n["id"] for n in notes}
    for m in [m for m in told if m.split("|", 1)[0] == key and m.split("|", 1)[1] not in ids]:
        told.pop(m)  # its notice is gone from the task: the mark did its work
    left = [n for n in notes if f"{key}|{n['id']}" not in told]
    if left != (t.get("ask_closed") or []):
        if left:
            t["ask_closed"] = left
        else:
            t.pop("ask_closed", None)
        s.dirty = True
    queued = {_wait(x) for x in outbox if x.get("key") == key}
    for n in left:
        if n.get("how") == "moved-on" and not n.get("worker"):
            from .news import hold
            hold(live[-1]["address"] if live else f"task:{s.key(t)}", worker_line(s.ref(t), n), "news", task=s.key(t))
            n["worker"] = True
            s.dirty = True
        if n["id"] not in queued:
            outbox.append({**entry, "event": EVENT, "stall": None, "text": assistant_line(s, t, n), "at": now()})


def can_send(x, k):
    """Whether outbox line x goes in this batch to the Assistant terminal k (its hc get): an ask-closed line waits while
    no agent is in front there, never into the six-hour held queue a plain shell's news goes to (news_send)."""
    from .agents import front
    return x.get("event") != EVENT or front(k) != "shell"


def never_held(batch):
    """batch's ask-closed lines: when news_send finds a shell in front after all, they never go to the held queue
    (news.not_typed); only its outbox keeps them (dmalis/shepherdr#646: never both, so never told twice)."""
    return [x for x in batch if x.get("event") == EVENT]


def sent(state, batch, got, now):
    """news_send took batch (got: what it returned): only when it reached the agent itself (True: hc delivered it;
    "restarted": its Assistant started again with it as its first message, #653) are its ask-closed lines marked told
    (TOLD), so the next pass drops their notices; else ("held": a shell found in front meanwhile, its restart failed)
    they stay in the outbox (never_held) and are told once later."""
    told = state.setdefault(TOLD, {})
    for x in batch if got is True or got == "restarted" else []:
        if _wait(x):
            told[f"{x['key']}|{_wait(x)}"] = now
    for m in [m for m, at in told.items() if now - at >= KEEP_MS]:
        told.pop(m)


def kept(x, now, keep_ms):
    """An outbox line still worth sending (news_pass): an ask-closed line until KEEP_MS, every other one keep_ms."""
    return now - x["at"] < (KEEP_MS if x.get("event") == EVENT else keep_ms)
