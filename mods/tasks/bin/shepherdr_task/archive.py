"""The archive: done tasks set aside after a while."""

import os
import re

from .base import hc_json, now
from .settings import settings_for
from .agents import status_word
from .store import locate, read_list, Store, store_files, TaskState, waited_on
from .task_store import set_archived


# ---- archive --------------------------------------------------------------------------------
# Done tasks archive themselves after a while (Shepherdr settings > Tasks > Archive Done after:
# tasks.archive_after, in days; 0 or "off": never). Metadata only: an archived task keeps its
# record, chat and summary, and leaves every list and count (the Tasks panel's Archived row shows
# it, `list --archived` lists it). Its agent at work again (someone wrote to it), or a command that
# puts the task back to work, brings it back; its wait then starts again. Default 3 days (Auto-archive Done tasks).
# A Done task the person unarchived, one an open task waits after, and one whose follow-up is still offered stay
# (kept_back): archive_day() is the one rule, which the list's size warning reads too.

def archive_after_ms(value):
    """Archive Done after as ms; None when off (0, "off", or not a number of days)."""
    m = re.fullmatch(r"\s*(\d+)(\s*days?)?\s*", "" if value is None or value is False else str(value), re.I)
    days = int(m.group(1)) if m else 0
    return days * 86400000 if days > 0 else None


def unarchive(s, t, by=None):
    """Task t back in its list; by "you": the person's unarchive, which keeps a Done task out of the pass for good
    (until they archive it again)."""
    if t.pop("archived", None) is not None:
        t.pop("archived_by", None)
        t["unarchived"] = now()
        if by:
            t["unarchived_by"] = by
        s.dirty = True


def kept_back(t, waited):
    """Whether the pass keeps Done task t out of the archive: the person unarchived it, an open task in its list waits
    after it (waited: store.waited_on), or its follow-up is still offered (dmalis/shepherdr#48)."""
    am = t.get("after_merge") or {}
    offered = am.get("n") and not am.get("on_main") and not am.get("follow_up")
    return bool(t.get("unarchived_by") == "you" or t.get("id") in waited or offered)


def archive_day(t, ms, waited):
    """When the pass archives task t (epoch ms), or None when it doesn't: not Done, archived already, Archive after off
    (ms None) or kept back. The one rule, read by the pass and by the list's size warning (store.Store.bound). A task
    whose agent works then waits for it to stop (the pass's busy check)."""
    if not ms or t.get("state") != TaskState.DONE or t.get("archived") or not t.get("done_at") or kept_back(t, waited):
        return None
    return max(t["done_at"], t.get("unarchived") or 0) + ms


def busy_task_keys():
    """The tasks (shepherdr.task keys) whose agents work or ask now: only those terminals are looked up."""
    keys = set()
    for k in (hc_json("ls") or {}).get("terminals", []):
        if k.get("state") == "live" and status_word(k) in ("working", "blocked"):
            key = ((hc_json("get", k["address"]) or {}).get("labels") or {}).get("shepherdr.task")
            if key:
                keys.add(key)
    return keys


class _Folder:
    """Enough of a Store for settings_for(): its folder."""
    def __init__(self, folder):
        self.loc = {"folder": folder}


def archive_pass(report, folder=None):
    """Archives Done tasks past their folder's Archive Done after, and brings back archived ones
    whose agent works again. A list is only opened (locked, written) when one of its tasks changes."""
    t0, busy = now(), None
    for p in store_files(folder):
        d = read_list(p)
        tasks = (d or {}).get("tasks") or []
        if not d or not os.path.isdir(d.get("folder") or "") or not any(t.get("state") == TaskState.DONE or t.get("archived") for t in tasks):
            continue
        ms = archive_after_ms(settings_for(_Folder(d["folder"]))["tasks"].get("archive_after"))
        slug = os.path.basename(p)[:-5]

        def due(t, waited):
            day = archive_day(t, ms, waited)
            return day is not None and t0 >= day and f"{slug}#{t['id']}" not in busy

        def back(t):
            # archived by hand (shepherdr-task archive, 3.2) stays archived in any state until its agent works again
            return t.get("archived") and ((t.get("state") != TaskState.DONE and t.get("archived_by") != "you") or f"{slug}#{t['id']}" in busy)

        if busy is None:
            busy = busy_task_keys()
        if not any(due(t, waited_on(tasks)) or back(t) for t in tasks):
            continue
        with Store(locate(d["folder"])) as s:
            waited = waited_on(s.data["tasks"])
            for t in s.data["tasks"]:
                if back(t):
                    unarchive(s, t)
                    report.setdefault("unarchived", []).append(s.ref(t))
                elif due(t, waited):
                    set_archived(t, at=t0)
                    report.setdefault("archived", []).append(s.ref(t))
