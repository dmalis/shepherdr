"""`shepherdr-task wait-for <another task's key>`: wait until that task lands (layer 10d part 6, Feedback bd96aa3d5b).

An Assistant told a worker to wait for another task's pull request to merge before its rebase ("wait-for <its key>"),
but wait-for took only a reviewer or helper's terminal name, so the worker polled GitHub by hand. Now a task's key
(SHOP-4, as `shepherdr-task show` takes it) waits on that task's own record in its task list on this machine, never on
GitHub (the tick already reads its pull request, so this spends none of the account's GitHub budget):

- **done:** it landed (its pull request merged, or a task with no pull request finished): exit 0, rebase now.
- **gone:** it closed without landing (its pull request closed, or the task was archived or removed): exit 4.
- **timeout:** still open after --timeout seconds: exit 3, wait again (or end your turn).
- **message:** a message to you (the person's words, an answer, news) ended the wait before its time was up (#1144, a
  wait lasts up to 9 minutes): exit 3, wait again. Its pauses are an hc wait on your own terminal (helper_wait.pause).

It names the task by its title in what it says (never its key, SHEP-322). One on another machine isn't read here: it
says so (exit 1). Reads only: it never writes a task list."""

import json
import os
import re
import sys
import time

from .base import Fail

KEY = re.compile(r"[A-Za-z]+[0-9]*-[0-9]+")   # a task's key as store.parse_ref reads one (SHOP-4)
PAUSE_S = 5   # a task list changes at most once a tick: a look every few seconds is plenty
WHY = {"done": 0, "timeout": 3, "message": 3, "gone": 4}
# what wait-for says of the task (its own words, not the contract's), and the task list's state it reads as landed
LANDED, CLOSED, OPEN, UNKNOWN = "landed", "closed", "open", "unknown"
DONE = "done"   # a task list's finished state (store.py)


def say(text):
    try:
        print(text, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


def find(key, folder=None):
    """(its list's folder, the task) for key on this machine -> or None. A key two lists both hold (two folders with
    the same prefix) is refused: name its folder."""
    from .store import auto_prefix, parse_ref, read_list, set_aside_tasks, store_files
    pre, n = parse_ref(key)
    hits = []
    for p in store_files(folder):
        d = read_list(p)
        if not isinstance(d, dict) or not isinstance(d.get("tasks"), list):
            continue
        mine = d.get("prefix") or auto_prefix(os.path.basename(d.get("folder") or ""))
        if pre and pre != mine:
            continue
        # a task set aside in the list's archive (a day-old archived Done one) is still the list's task: read through
        # the store's own reader, never as "gone"
        every = d["tasks"] + (set_aside_tasks(p, d) if d.get("archive") else [])
        hits += [(d.get("folder"), t) for t in every if isinstance(t, dict) and t.get("id") == n]
    if len(hits) > 1:
        raise Fail(f"Two task lists here have {key} ({', '.join(sorted(str(f) for f, _ in hits))}): wait-for it with "
                   "--folder <its folder>.")
    return hits[0] if hits else None


def state_of(t):
    """What wait-for says of task t now: landed, closed (without landing) or open."""
    if t is None or t.get("archived") or t.get("removed"):
        return CLOSED
    if t.get("state") == DONE:
        return CLOSED if t.get("closed_unmerged") else LANDED
    return OPEN


def look(key, folder=None):
    found = find(key, folder)
    if not found:
        return {"task": key, "state": UNKNOWN}
    where, t = found
    pr = (t.get("pr") or {}).get("number") if isinstance(t.get("pr"), dict) else None
    return {"task": key, "title": t.get("title") or "", "folder": where, "state": state_of(t), "status": t.get("state"),
            **({"pr": pr} if pr else {})}


def wait(key, timeout, folder=None, clock=None, sleep=None):
    """Polls the task until it lands or closes, or timeout seconds, or a message to the caller (#1144): its last look,
    with "why" (and "messages", who wrote, when one ended it)."""
    from . import helper_wait
    clock, sleep = clock or time.monotonic, sleep or time.sleep
    end, woke = clock() + timeout, []
    while True:
        got = look(key, folder)
        st = got["state"]
        if st in (UNKNOWN, CLOSED, LANDED):
            return {**got, "why": "done" if st == LANDED else "gone"}
        if woke:
            return {**got, "why": "message", "messages": [helper_wait.sender(m["from"]) for m in woke]}
        if clock() >= end:
            return {**got, "why": "timeout"}
        came = helper_wait.pause(min(PAUSE_S, max(0.1, end - clock())), sleep)
        if came:
            woke.append(came)


def line(got, timeout):
    name = f"\"{got['title']}\"" if got.get("title") else "that task"
    st = got["state"]
    if got.get("why") == "message":
        return (f"wait-for: a message for you ended the wait: {name} hasn't landed yet; it is still "
                f"{got.get('status') or 'open'}. Read your message, then wait again.")
    if st == LANDED:
        return f"wait-for: {name} landed: rebase on its base now."
    if st == CLOSED:
        return f"wait-for: {name} closed without landing: nothing of it reached its base."
    if st == UNKNOWN:
        return ("wait-for: no task list on this machine has that task: check its key (shepherdr-task list), or ask "
                "your Assistant.")
    return (f"wait-for: {name} hasn't landed in {timeout} s; it is still {got.get('status') or 'open'}. Wait again (in "
            "the foreground), or end your turn.")


def cmd_wait_for_task(args, timeout):
    """`shepherdr-task wait-for <task key>`."""
    folder = getattr(args, "folder", None)
    first = look(args.name, folder)
    name = f"\"{first['title']}\"" if first.get("title") else args.name
    say(f"wait-for: waiting until {name} lands (its pull request merges) or closes, at most {timeout} s.")
    got = wait(args.name, timeout, folder)
    print(json.dumps(got), flush=True)
    from .helper_wait import came_in  # #833: what came in meanwhile, and from whom
    more = came_in(got)
    say(f"{line(got, timeout)} {more}" if more else line(got, timeout))
    return WHY[got["why"]]
