"""Queues: tasks that come after others, and a machine too busy to start more."""

import json
import os
import re
import subprocess
import sys

from .base import beside_store, ENTRY, Fail, guard, HOME, now
from .store import parse_ref, prefixes_in_use, quoted, read_list, set_aside_tasks, store_path
from . import durable, queue_stall  # dmalis/shepherdr#706


# ---- queues ---------------------------------------------------------------------------------

# Another machine's task, as Shepherdr names it: its machine first ("vm-b:SHE-12", or "vm-b/SHE-12").
REMOTE = re.compile(r"(.+?)[:/]([A-Za-z]+[0-9]*-[0-9]+)")
EXT_EVERY = 60000  # how often a queue asks another machine about a task it waits for (ms)


def after_texts(value):
    """--after as given: a list (the flag repeated, #386: each one counts), or one string (a caller's own). The
    non-empty ones; [] for `--after ""` (clears), None when there was no --after."""
    if value is None:
        return None
    return [v for v in ([value] if isinstance(value, str) else value) if (v or "").strip()]


def parse_after(s, value):
    """Every --after (after_texts), each parsed on its own and merged, each task once: (this folder's task ids, other
    tasks)."""
    ids, ext = [], []
    for text in after_texts(value) or []:
        more_ids, more_ext = parse_after_one(s, text)
        ids += [i for i in more_ids if i not in ids]
        ext += [x for x in more_ext if x["ref"] not in {y["ref"] for y in ext}]
    return ids, ext


def parse_after_one(s, text):
    """One --after: (this folder's task numbers, other tasks). Tasks here by title or key ("Add the API route", HAT-3, 3),
    comma-separated (SHEP-322; keys alone may be split by spaces too). Another folder's on this machine by its key
    ("WEB-2"), another machine's with the machine first ("vm-b:HAT-12"): {ref, machine, prefix, id}."""
    ids, ext = [], []
    whole = " ".join(str(text or "").split())
    exact = [t for t in s.data["tasks"] if " ".join(str(t.get("title") or "").split()) == whole]
    if len(exact) == 1 and "," in whole:
        return [exact[0]["id"]], []  # a title that holds a comma is that one task, never split into others
    keyish = re.compile(r"#?[0-9]+|[A-Za-z]+[0-9]*-[0-9]+|.+?[:/][A-Za-z]+[0-9]*-[0-9]+")
    words = [w for w in re.split(r"[,\s]+", text or "") if w.strip()]
    parts = words if all(keyish.fullmatch(w) for w in words) else [p.strip() for p in (text or "").split(",") if p.strip()]
    for part in parts:
        m = REMOTE.fullmatch(part)
        if m and keyish.fullmatch(part):
            pre, n = parse_ref(m.group(2))
            ext.append({"ref": f"{m.group(1)}:{pre}-{n}", "machine": m.group(1), "prefix": pre, "id": n})
            continue
        try:
            pre, n = parse_ref(part)
        except Fail:
            pre = n = None
        if pre and pre != s.prefix and pre in prefixes_in_use():
            ext.append({"ref": f"{pre}-{n}", "machine": None, "prefix": pre, "id": n})
            continue
        ids.append(s.find(part)["id"])
    return ids, ext


def ext_state(x):
    """Another task's state now ("done", "running", ...): None when it isn't there (removed: it
    holds nothing up); raises Fail when its machine or folder can't be asked."""
    ref = f"{x['prefix']}-{x['id']}"
    if not x.get("machine"):
        folder = prefixes_in_use().get(x["prefix"])
        if not folder:
            return None
        path = store_path(folder)[1]
        d = read_list(path)
        if d is None:
            raise Fail(f"Couldn't read {ref}'s list.")
        t = next((t for t in d.get("tasks") or [] if t.get("id") == x["id"]), None)
        if t is None and d.get("archive"):   # set aside in its list's archive (store.py, "the archive"): still there
            t = next((t for t in set_aside_tasks(path, d) if t["id"] == x["id"]), None)
        from .start_after import follow  # dmalis/shepherdr#54: moved to another folder, it is still there
        if not t and follow(x, d):
            return ext_state(x)
        if t and t.get("title"):
            x["title"] = t["title"]  # SHEP-322: what a reason says instead of its key
        what = t and queue_stall.stuck(d.get("tasks") or [], t)
        _stuck(x, what, what and queue_stall.root_of(d.get("tasks") or [], t))
        _unlanded(x, t)
        return t.get("state") if t else None
    args = [sys.executable, ENTRY, "--on", x["machine"], "show", ref, "--json"]
    guard(["hc"])
    try:
        r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise Fail(f"{x['machine']} didn't answer.")
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = None
    if isinstance(d, dict) and d.get("state"):
        if d.get("title"):
            x["title"] = d["title"]
        _stuck(x, queue_stall.stuck_view(d), d.get("stuck_root"))
        _unlanded(x, d)  # its `show --json` is its record (output.view)
        return d["state"]
    err = (d or {}).get("error") if isinstance(d, dict) else None
    if err and ("No task" in err or "isn't a task" in err):
        return None
    last = ((r.stderr or "").strip().splitlines() or [f"Couldn't ask {x['machine']}."])[-1]
    raise Fail(err or re.sub(r"^[\w.]*Fail: ", "", last))


def _unlanded(x, t):
    """dmalis/shepherdr#745: whether that task ended without merging (queue_stall.unlanded), kept with its state: always
    there once read, so an entry read done before it was kept (queue_stall.unchecked) is read again before it frees."""
    x["unlanded"] = bool(t and queue_stall.unlanded(t))


def _stuck(x, what, root=None):
    """dmalis/shepherdr#706: that task can't start by itself in its own list (queue_stall.stuck), and the task at the
    root of it ({who, what}, queue_stall.root_of): kept with its state."""
    if what:
        x["stuck"] = what
    else:
        x.pop("stuck", None)
    if what and isinstance(root, dict) and root.get("who") is not None and root.get("what"):
        x["root"] = {"who": str(root["who"])[:200], "what": str(root["what"])[:300]}
    else:
        x.pop("root", None)


def refresh_ext(s, task, force=False, budget=None, machines=True):
    """Asks again about the other tasks it waits for: another folder's at once, another machine's
    at most every EXT_EVERY (budget: how many machine calls are left this pass, a [n] list).
    machines=False: another folder's only, a read of its list (dmalis/shepherdr#706: never a call that waits under
    the lock while what it comes after here still holds it)."""
    for x in task.get("after_ext") or []:
        # dmalis/shepherdr#745: one done without merging is asked again (reopened and merged since, it frees)
        if (x.get("state") == "done" and not queue_stall.ext_holds(task, x)) or (x.get("machine") and not machines):
            continue
        if x.get("machine") and not force:
            if now() - (x.get("checked") or 0) < EXT_EVERY or (budget is not None and budget[0] <= 0):
                continue
            if budget is not None:
                budget[0] -= 1
        try:
            st = ext_state(x)
            x.pop("error", None)
            x["state"] = st or "gone"
            x.setdefault("unlanded", False)  # #745: read since (ext_state says when it ended without merging)
        except Fail as e:
            x["error"] = str(e)
        x["checked"] = now()
        s.dirty = True


def waiting_ext(task):
    """The other tasks it waits for that aren't done (a removed one holds nothing up), as refs."""
    return [x["ref"] for x in task.get("after_ext") or [] if x.get("state") not in ("done", "gone")
            or queue_stall.ext_holds(task, x)]  # dmalis/shepherdr#745


def after_refs(s, task):
    """Everything it comes after, as people write it: HAT-3, WEB-2, vm-b:HAT-12."""
    return [f"{s.prefix}-{i}" for i in task.get("after") or []] + [x["ref"] for x in task.get("after_ext") or []]


def add_after(s, task, ids, ext=()):
    """edit --add-after (dmalis/shepherdr#1176): these too, beside what it already comes after (edit --after replaces
    the list, and an Assistant that meant to add one started a task hours early). Only the new ones are checked."""
    have = list(task.get("after") or [])
    refs = {x.get("ref") for x in task.get("after_ext") or [] if isinstance(x, dict)}
    set_after(s, task, have + [i for i in ids if i not in have], [x for x in ext if x["ref"] not in refs],
              kept=[dict(x) for x in task.get("after_ext") or [] if isinstance(x, dict)])


def after_names(s, task):
    """{key: its name in words} of what it comes after: this folder's tasks by id, others by their ref."""
    known = {t["id"]: t for t in s.data["tasks"]}
    out = {i: quoted(known[i].get("title")) if i in known else f"{s.prefix}-{i}" for i in task.get("after") or []}
    for x in task.get("after_ext") or []:
        if isinstance(x, dict) and x.get("ref"):
            out[x["ref"]] = quoted(x["title"]) if x.get("title") else x["ref"]
    return out


def dropped_after(s, task, was):
    """What an edit --after left out of the list it had (was: after_names before), in words, or ""."""
    gone = [name for k, name in was.items() if k not in after_names(s, task)]
    return ("No longer waits for " + ", ".join(gone) + " (edit --add-after adds one and keeps the rest).") if gone else ""


def set_after(s, task, ids, ext=(), kept=()):
    """Sets the tasks this one comes after, refusing unknown tasks and loops. Other folders' and
    machines' tasks must be there now (asked once here). kept: other tasks' entries it already had, kept unasked."""
    known = {t["id"]: t for t in s.data["tasks"]}
    for i in ids:
        if i == task["id"]:
            raise Fail(f"{s.name(task)} can't come after itself.")
        if i not in known:
            raise Fail(f"No task {s.prefix}-{i} here.")
    # A loop: following "after" from the new ones leads back to this task.
    seen, todo = set(), list(ids)
    while todo:
        i = todo.pop()
        if i == task["id"]:
            raise Fail(f"That makes a loop: {s.name(task)} would end up waiting for itself.")
        if i in seen or i not in known:
            continue
        seen.add(i)
        todo.extend(known[i].get("after") or [])
    checked = list(kept)
    for x in ext:
        x = dict(x)
        try:
            st = ext_state(x)
        except Fail as e:
            raise Fail(f"Couldn't check {x['ref']}: {e}")
        if st is None:
            raise Fail(f"There is no task {x['ref']}" + (f" on {x['machine']}." if x.get("machine") else " on this machine."))
        x.update(state=st, checked=now())
        x.setdefault("unlanded", False)  # #745: read since
        # dmalis/shepherdr#597: since when it waits on that task (the overdue list), kept when set again
        was = [y for y in task.get("after_ext") or [] if isinstance(y, dict)
               and (y.get("ref"), y.get("machine"), y.get("folder")) == (x.get("ref"), x.get("machine"), x.get("folder"))]
        x["since"] = (was[0].get("since") if was else None) or now()
        checked.append(x)
    # dmalis/shepherdr#745: a start past one that ended without merging counts only while that one stays in its list:
    # taken out, then put back, it holds again
    keep = set(ids) | {x.get("ref") for x in checked}
    anyway = [k for k in task.get("after_anyway") or [] if k in keep]
    if anyway:
        task["after_anyway"] = anyway
    else:
        task.pop("after_anyway", None)
    task["after"] = ids
    if checked:
        task["after_ext"] = checked
    else:
        task.pop("after_ext", None)
    s.dirty = True


def waiting_for(s, task):
    """The tasks it comes after that aren't done yet (removed ones don't hold it up)."""
    known = {t["id"]: t for t in s.data["tasks"]}
    # dmalis/shepherdr#745: a done one that ended without merging still holds it, until a start on it goes past
    return [i for i in task.get("after") or [] if i in known and (known[i]["state"] != "done"
                                                                   or queue_stall.held_by(task, known[i], i))]


def queue_reason(s, task, hold=True):
    """Why a start has to wait, in plain words: 'after "Add the API route"', or its machine too busy
    ("vm-a's memory is 92% full", HERD-40); None when it can go. Never a count: any number of tasks
    run at once (3.2). hold=False: only what it comes after (a queued task started again)."""
    refresh_ext(s, task)
    from .queue_stall import reason  # dmalis/shepherdr#706: archived, or after one that can't start: it says so
    stuck = reason(s, task)
    if stuck:
        return stuck
    known = {t["id"]: t for t in s.data["tasks"]}
    # SHEP-322: by title, never by key
    wait = [quoted(known[i].get("title")) for i in waiting_for(s, task)] + [
        quoted(x["title"]) if x.get("title") else "a task on " + x["machine"] if x.get("machine") else "a task in another folder"
        for x in task.get("after_ext") or [] if x.get("state") not in ("done", "gone") or queue_stall.unchecked(task, x)]
    if wait:
        return "after " + ", ".join(wait)
    return machine_hold() if hold else None


# ---- the machine's room (HERD-40) -------------------------------------------------------------
# New tasks wait while this machine's memory, CPU load or disk is over its start limit (Settings
# > Machines, as Shepherdr's). Herdr's tick on another machine passes that machine's name and
# limits (--machine, --hold: the settings live where the window is); they're kept in
# machine-hold.json so a start or the scheduler's tick there use them too, until this machine's
# settings file is saved after them (#768).

# Beside the task lists, not among them: the Tasks panel reads and watches every file there.
HOLD_FILE = beside_store("machine-hold", "machine-hold.json")
_hold = {}


def set_hold(machine=None, limits=None):
    """This process's machine name and limits, as Herdr's tick sent them (kept for later runs,
    written only when they change)."""
    _hold.clear()
    _hold.update({"machine": machine, "limits": limits})
    try:
        with open(HOLD_FILE) as f:
            if json.load(f) == {"machine": machine, "limits": limits}:
                os.utime(HOLD_FILE)  # still current: newer than a settings file it agrees with
                return
    except (OSError, ValueError):
        pass
    try:
        os.makedirs(os.path.dirname(HOLD_FILE), exist_ok=True)
        durable.write_json(HOLD_FILE, {"machine": machine, "limits": limits})
    except OSError:
        pass


# What fills a disk that holds new tasks (SHEP-275): its biggest folders, found by du in the background
# (`shepherdr-task _disk-top`, never in a tick or a start) and kept here a while; the hold says them once known.
DISK_TOP = os.path.join(os.path.dirname(HOLD_FILE), "disk-top.json")
DISK_TOP_MS = 30 * 60000      # how long what was found stands
DISK_TOP_RETRY_MS = 10 * 60000  # a look that never wrote back (du slow, killed) is tried again after this


def disk_top(path):
    """What fills `path`'s disk, in a few words, as last found (None until then); starts a fresh look in
    the background when there's none or it's old."""
    try:
        with open(DISK_TOP) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    mine = d.get("path") == path
    if not (mine and now() - (d.get("at") or 0) < DISK_TOP_MS) and now() - (d.get("started") or 0) >= DISK_TOP_RETRY_MS:
        write_disk_top({**(d if mine else {}), "path": path, "started": now()})
        try:
            subprocess.Popen([sys.executable, ENTRY, "_disk-top", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass
    return d.get("words") if mine else None


def write_disk_top(d):
    try:
        os.makedirs(os.path.dirname(DISK_TOP), exist_ok=True)
        durable.write_json(DISK_TOP, d)
    except OSError:
        pass


def cmd_disk_top(args):
    """Background: finds what fills a disk (machine.biggest) and keeps it for disk_top()."""
    from .machine import biggest, biggest_words
    top = biggest(args.path)
    write_disk_top({"path": args.path, "at": now(), "started": now(), "words": biggest_words(top) if top else None})
    return 0


def machine_hold():
    """Why new tasks wait on this machine now ("vm-a's memory is 92% full"), or None. Sampled once per
    run; anything that fails to read leaves the queue alone."""
    if "reason" in _hold:
        return _hold["reason"]
    try:
        from .machine import hold_reason, sample
        from . import settings
        from .settings import machine_limits, machine_name
        if "limits" not in _hold:
            try:
                with open(HOLD_FILE) as f:
                    _hold.update(json.load(f))
                # Settings saved since a tick kept its limits win (#768): Settings > Machines apply
                # at once, never shadowed by an old --hold.
                if os.path.getmtime(settings.SETTINGS) > os.path.getmtime(HOLD_FILE):
                    _hold["limits"] = None
            except (OSError, ValueError):
                _hold.setdefault("machine", None)
                _hold.setdefault("limits", None)
        limits = _hold.get("limits") if _hold.get("limits") is not None else machine_limits(_hold.get("machine"))
        h = sample()
        why = hold_reason(h, limits)
        if why and why.startswith("disk"):
            # dmalis/shepherdr#216: task temp folders nothing needs go first (a safe sweep, rate-limited), then a new look
            from .task_tmp import pressed
            if pressed():
                h = sample()
                why = hold_reason(h, limits)
        if why and why.startswith("disk") and "file slots" not in why:
            # SHEP-275: what fills it, once a look in the background found out.
            disks = h.get("disks") or []
            full = next((x for x in disks if x.get("fullest")), None) or max(disks, key=lambda x: x["pct"], default=None)
            top = disk_top(HOME if full["path"] == "home" else full["path"]) if full else None
            if top:
                why += f" (biggest: {top})"
        name = _hold.get("machine") or machine_name()
        reason = (f"{name}'s {why}" if name else f"This computer's {why}") if why else None
    except Exception:
        reason = None
    _hold["reason"] = reason
    return reason
