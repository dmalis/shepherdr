"""dmalis/shepherdr "One heads-up per main move" (#533): a Working task whose branch now collides with its base hears it
once per collision, naming the base's newest commit, at its agent's next turn end.

SHEP-320's heads-up was typed at once, mid-turn, and marked by the base's newest commit: a later merge that left the
collision as it was (another task's, touching other files) typed the same words again, both naming the older merge.
Now a move only keeps a heads-up on the task (`heads_up`); it is built when its agent rests, from the base fetched
then, and goes through the idle-only news path (news_send, as pr_deliver): never into a turn, never into the held
queue, which can't replace what it holds. Moves meanwhile leave one notice, naming the newest commit. It is marked by
what collides (the files and the base's commits there): a later move that changes neither says nothing new. A task that
rebased meanwhile (no collision left) or left Working (ready and its pull request's news say the rest) is told nothing.

Layer 10d part 6 (Feedback b31508bb21, d298e729b5, af6bebb92f):
- **One word per branch state.** A task told once hears nothing more while its branch stays as it was then (its tip
  kept, `told_tip`): a task its Assistant paused got a new heads-up at every merge, each asking to rebase now. Its
  branch moves (a commit, a rebase) and a collision after that is told anew. An early word told at a tip never
  silences a collision at that tip (`overlap_tip`).
- **An early word:** a base move that still merges cleanly but changed files the branch changes too is told once
  (`overlap`, its own mark), so the rebase happens before the final checks, not at ready.
- **Said on status:** while a collision stands, every `shepherdr-task status` says so (`status_words`), mid-turn too.

Words only, pasted at a turn end like every other news to an agent: nothing here drives the agent's own interface.
"""
import hashlib
import re

from .ask_closed import notice
from .base import git, now
from .github import collision, collision_words, merges_cleanly, overlap
from .ghnews import resting

ERROR, HELD = "error", "held"   # _recorded's answers that keep the heads-up on its task (layer 10d part 4)
OLD_MARK = re.compile(r"^([0-9a-f]{40}):")  # SHEP-320's mark: the base's newest commit, then the files
MOVED, OVERLAPS = "base-moved", "base-overlaps"   # what a word tells: a collision, or (10d part 6) an early overlap
FIELD = {MOVED: "collides", OVERLAPS: "overlaps"}  # the task's field that keeps the mark told of each
TIP = {MOVED: "told_tip", OVERLAPS: "overlap_tip"}  # and the branch's tip it was told at (a collision's silences both)


def mark(c):
    """What a collision is told by: the files and the base's commits there, never the base's newest commit."""
    return ",".join(sha for sha, _ in c["commits"]) + ":" + ",".join(c["files"])


def told(s, t, c, fact=MOVED):
    """Its agent already heard of this collision (or overlap). 10d part 6: or of any, with its branch as it is now (its
    tip when told): a paused task's branch stays put, so it hears one word, not one per merge. A mark from before #533
    (the base's newest commit then, and the files): the same files, and every base commit there was already in that
    commit."""
    if c.get("tip") and c["tip"] in (t.get(TIP[MOVED]), t.get(TIP[fact])):
        return True   # an early word never silences the collision after it; a collision told silences both
    was = t.get(FIELD[fact]) or ""
    if was == mark(c):
        return True
    if fact != MOVED:
        return False
    old = OLD_MARK.match(was)
    return bool(old) and was[41:] == ",".join(c["files"]) and all(
        git(s.loc["folder"], "merge-base", "--is-ancestor", sha, old.group(1))[0] for sha, _ in c["commits"])


@notice  # dmalis/shepherdr#639: Herdr's own words, never someone writing to an open ask
def words(s, t, c):
    newest = c.get("newest") or c["sha"][:7]
    return (f"Heads-up from Herdr: {c['base']} moved on to {newest}, and now conflicts with your branch {t.get('branch')}"
            + (f" ({', '.join(c['by'][:3])} merged)" if c["by"] else "") + f". {collision_words(c, s, t)} Rebase before you "
            "say ready (ready refuses a branch that conflicts with its base).")


@notice
def early_words(s, t, c):
    """10d part 6: the base changed files the branch changes too, and it still merges cleanly."""
    newest = c.get("newest") or c["sha"][:7]
    files = ", ".join(c["files"][:12]) + (f" and {len(c['files']) - 12} more" if len(c["files"]) > 12 else "")
    return (f"Heads-up from Herdr: {c['base']} moved on to {newest}"
            + (f" ({', '.join(c['by'][:3])} merged)" if c["by"] else "")
            + f", and changed files your branch {t.get('branch')} changes too: {files}. It still merges cleanly. Rebase "
            f"early (git fetch, then git rebase {c['ref']}) so your checks run on what you will ship, not at ready.")


def status_words(s, t):
    """10d part 6 (Feedback af6bebb92f): what `shepherdr-task status` adds while a Working task's branch conflicts
    with its base as last fetched (no fetch: the tick fetches), or None. Git only, nothing written."""
    if t.get("state") != "running" or t.get("mode") != "worktree":
        return None
    try:
        c = collision(s, t)
    except Exception:  # noqa: BLE001: a status never fails on this
        return None
    if not c:
        return None
    return (f"Your branch conflicts with {c['ref']} now ({', '.join(c['files'][:3])}"
            + (" and more" if len(c["files"]) > 3 else "") + "): rebase before your final checks; ready refuses it.")


def heads_up(s, t, report):
    """A move of its base (finish() marked it base_moved) keeps a heads-up for a Working task; once its agent rests, it
    is told if its committed work collides with the base's newest and it wasn't told of that collision (none is started
    for it)."""
    if t.pop("base_moved", None):
        t["heads_up"], s.dirty = {"at": now()}, True
    if not t.get("heads_up"):
        return
    if t["state"] != "running" or t.get("mode") != "worktree":
        if _withdrawn(s, t, report) != ERROR:
            t.pop("heads_up", None)
            s.dirty = True
        return
    k = resting(s, t)
    if not k:
        return  # mid-turn or asking: kept for its turn end
    c = collision(s, t, fetch=True)  # the base fetched at each try, so it names the newest; the branch as it is now
    fact = MOVED
    if not c:
        # clean (it rebased meanwhile): one still owed (held, or a paste that failed) is withdrawn
        if _withdrawn(s, t, report, clean=lambda: merges_cleanly(s, t)) == ERROR:
            return   # kept: its record can't be read now, or git couldn't confirm it clean: the next pass looks again
        o = overlap(s, t)   # 10d part 6: clean, but the base changed its files too: the early word
        if o and not told(s, t, o, OVERLAPS):
            c, fact = o, OVERLAPS
    elif told(s, t, c):
        c = None
    if not c:
        t.pop("heads_up", None)
        s.dirty = True
        return
    from .news import news_send
    text = words(s, t, c) if fact == MOVED else early_words(s, t, c)
    rec = _recorded(s, t, c, k, text, report, fact)
    if rec in (ERROR, HELD):
        return   # kept on the task: its claim can't be read now, or a hold holds its worker (part 4)
    if rec == "told":
        went = True   # its record says it was tried already: never typed again (its label lost meanwhile)
    elif rec:
        mid, to = rec
        claimed = []
        got = news_send(k["address"], text, unheld=text.split("\n"),
                        claim=lambda: _claim(mid, to, k["address"], report, claimed))
        went = got in (True, "restarted")
        _after(mid, to, went, claimed, report)
    else:
        went = news_send(k["address"], text)  # as before (switched off): else kept, tried again at the next tick
    if went:
        t.pop("heads_up", None)
        t[FIELD[fact]], s.dirty = mark(c), True
        if c.get("tip"):
            t[TIP[fact]] = c["tip"]   # 10d part 6: nothing more while its branch stays as it is now
        report.setdefault("collides" if fact == MOVED else "overlaps", []).append(s.ref(t))


# ---- layer 10d part 3: through the fan-out send, behind `settlement` -------------------------------------------------
def _recorded(s, t, c, k, text, report, fact=MOVED):
    """The collision as one `heads-up` record to its task's worker, naming its task's conversation (recorded first, if
    it started before the switch) -> (its id, the recipient) when a try is owed, "told" when its record says one was
    made, HELD while a hold on its task's conversation holds the worker (the contract's held reach: it waits for the
    hold's own event), ERROR when the store can't be read or written (kept for the next pass: never the old path, which
    would type a claimed try again; part 3's review), or None: switched off. Keyed by what collides (mark()), never
    the base's newest commit, so a move that leaves the same collision is the same record (8j: the newest per fact
    wins; a newer collision supersedes one never tried)."""
    from . import durable, fan_send, outbox, settlement, task_conversation
    from .settings import bare
    if not settlement.on():
        return None
    ref = s.ref(t)
    space = bare(t.get("space")) if t.get("space") else None
    to = task_conversation.worker_of(ref)
    try:
        task_conversation.ensure(ref, t, space)
        got = fan_send.send({"kind": "heads-up", "from": "shepherdr", "scope": {"task": ref},
                             "re": task_conversation.current(ref), "body": text,
                             # the contract's fact is base-moved for both words (an early word is a base move too:
                             # protocol/kinds.json, the newest per fact wins); `fact` here only keys the record's id
                             "payload": {"fact": MOVED, "base": (c["commits"][0][0] if c.get("commits") else c["sha"][:12]),
                                         "files": list(c["files"])}},
                            # the worker by its task's key, as its conversation names it (its terminal's label carries
                            # the task list's own key instead)
                            [{"address": to, "space": space, "task": ref, "terminal": k["address"]}],
                            id=f"heads-up:{ref}:{fact}:{hashlib.sha1(mark(c).encode()).hexdigest()[:12]}")
        held = got["record"] is not None and to in got["owes"] and outbox.holds(task_conversation.current(ref))
    except (Exception, durable.SaveError) as e:  # noqa: BLE001: kept, tried again next pass
        report.setdefault("heads_up_error", str(e)[:200])
        return ERROR
    rec = got["record"]
    if got["refused"] or rec is None or to not in rec["marks"]:
        return None
    if held:
        return HELD
    return (rec["id"], to) if to in got["owes"] else "told"


def _withdrawn(s, t, report, clean=None):
    """10d part 5 (part 4's review): the heads-up its task no longer needs (its collision cleared, or it left Working)
    withdrawn where it is still owed, held by a hold or a paste that failed, so it is never typed after -> the ids
    withdrawn, ERROR when the store can't be read or, with one owed, clean() can't confirm its branch merges cleanly
    (a git read that failed reads as no collision: the review's blocker), kept for the next pass; None: switched off."""
    from . import durable, fan_send, settlement
    if not settlement.on():
        return None
    try:
        owed = any(r["scope"] == {"task": s.ref(t)} for r in fan_send.open_of("heads-up"))
        if owed and clean is not None and not clean():
            return ERROR
        return fan_send.withdraw_open("heads-up", {"task": s.ref(t)}) if owed else []
    except (Exception, durable.SaveError) as e:  # noqa: BLE001
        report.setdefault("heads_up_error", str(e)[:200])
        return ERROR


def _claim(mid, to, terminal, report, claimed):
    """Right before the paste: its try claimed (fan_send.trying), so a pass that dies after it never types it again.
    One the store refused: nothing is pasted."""
    from . import durable, fan_send
    try:
        fan_send.trying(mid, to, terminal)
    except (Exception, durable.SaveError) as e:  # noqa: BLE001
        report.setdefault("heads_up_error", str(e)[:200])
        return False
    claimed.append(mid)
    return True


def _after(mid, to, went, claimed, report):
    """Went: its try kept (typed). Claimed and not sent: failed, owed again (the next tick types it)."""
    from . import durable, fan_send
    try:
        if went:
            fan_send.typed(mid, to)
        elif claimed:
            fan_send.untried(mid, to)
    except (Exception, durable.SaveError) as e:  # noqa: BLE001: left as it was: never typed twice
        report.setdefault("heads_up_error", str(e)[:200])
