"""Merged on GitHub means done (dmalis/shepherdr#1120): the one place a task takes its pull request's merge.

Two tasks merged on GitHub at 02:32 stayed unfinished for 11 hours, their records still saying checks were running: their
pull requests were last read at 02:29, then the incident's recovery hold stopped every tick pass until the reconcile
closed them by hand. So:

- note(t, v): the one writer of a merge's facts on a task. merged_at is GitHub's mergedAt (when it merged), merged_seen
  when Shepherdr first saw it: two times, never one for the other. The tick's facts(), the merge call
  (merge_gate._merge_now) and a merged-before ready (after_merge.merged_before) all write through it.
- land(s, t, v, report): a merge seen makes its task Done, whatever its record says (Working, Ready, stopped, failed,
  queued, a stale "checks running"). One hold stays (the Assistant's answer on this task): an agent at work on a
  Working or Ready task keeps it open (tick.merge_held, SHEP-23, #1124); its merge is recorded at once, its row says
  FINISHING instead of unfinished work, and it is Done once that agent rests.
- sweep(s, report): every minute (stretched only as GitHub's budget runs low), and in the scheduler's first round after
  every start, one cheap GraphQL query per repo (GitHub port: merged()) for every not-done task with a pull request, so a
  merge made while Shepherdr was down, or on a task no other pass reads, is found at once.
- held_pass(report): under the recovery hold the task lists are frozen for the reconcile's plan (recovery.apply refuses
  a list whose revision moved), so merges are read and kept in PENDING beside the lists, with when they were seen, and
  land in the first sweep after the hold lifts.
"""

import calendar
import os
import time

from . import durable, ghbudget
from .base import STORE, now
from .store import TaskState

EVERY = 60000                       # each list's merged pull requests asked at most this often (ghbudget stretches it)
FINISHING = "Merged · its agent is finishing"
LOOKED = os.path.join(STORE, ".merged-looked.json")    # {list slug: when its sweep last asked GitHub}
PENDING = os.path.join(STORE, ".merged-on-github.json")  # {list slug: {task id: {pr, v, seen}}}, under the recovery hold
_STARTED = {"fresh": False, "swept": set()}           # the scheduler's start: each list swept in its first round


def restart():
    """The scheduler started: each list's merged pull requests are asked in its first round, whatever LOOKED says."""
    _STARTED["fresh"], _STARTED["swept"] = True, set()


def github_time(at):
    """GitHub's ISO time ("2026-12-04T02:32:45Z") in ms, or None."""
    try:
        return calendar.timegm(time.strptime(str(at).replace(".000", "")[:20], "%Y-%m-%dT%H:%M:%SZ")) * 1000
    except (TypeError, ValueError):
        return None


def note(t, v, seen=None):
    """A merge's facts on task t from GitHub's answer v: its merged head, when GitHub merged it (merged_at) and when
    Shepherdr first saw it (merged_seen, kept from the first time)."""
    if v.get("headRefOid"):
        # dmalis/shepherdr#48: the commit GitHub merged, so a commit made here since is kept and offered
        t["merged_head"], t["merged_head_by"] = v["headRefOid"], "github"
    at = github_time(v.get("mergedAt"))
    if at:
        t["merged_at"] = at
    t.setdefault("merged_seen", seen or now())


def land(s, t, v, report, seen=None):
    """Its pull request merged (v: GitHub's answer): Done, unless an agent at work holds it open (then its merge is
    recorded and said on its row). True once it is Done."""
    from . import tick   # its names, as the tick has them (the tick's merged branch called them there)
    note(t, v, seen)
    s.dirty = True
    if t["state"] in (TaskState.RUNNING, TaskState.READY) and t.get("pr") and tick.merge_held(s, t):
        pr = t["pr"]
        for k in ("checks", "needs_approval"):
            pr.pop(k, None)   # what it waited for on GitHub is over: never "checks running" under a merge
        pr["wait"] = FINISHING
        t.pop("attention", None)
        t.pop("attention_at", None)
        return False
    t["merged"] = True
    if t.get("pr"):
        t["pr"].pop("wait", None)
        t["pr"].pop("checks", None)
    tick.watch_main(s, t, (v.get("mergeCommit") or {}).get("oid"))
    if t.get("merge_queued"):
        # Herdr queued it: its base here catches up and its branch on GitHub goes, as a merge Herdr made itself would
        tick.update_main(s, t)
        tick.drop_branch(s, t)
    tick.finish(s, t)
    report.setdefault("done", []).append(t["id"])
    return True


def asks(t):
    """Whether the sweep asks GitHub about this task: not done, with a pull request."""
    pr = t.get("pr") if isinstance(t, dict) else None
    return (t.get("state") != TaskState.DONE and isinstance(pr, dict) and bool(pr.get("repo"))
            and isinstance(pr.get("number"), int))


def open_prs(tasks):
    """{repo: {number: task}} for every task the sweep asks about."""
    out = {}
    for t in tasks:
        if asks(t):
            out.setdefault(t["pr"]["repo"], {})[t["pr"]["number"]] = t
    return out


def ask(prs, forge):
    """{(repo, number): GitHub's merged answer} for prs ({repo: {number: task}}); a repo GitHub didn't answer is left out."""
    found = {}
    for repo, by in prs.items():
        got = forge.merged(repo, list(by))
        for n, v in (got or {}).items():
            found[(repo, n)] = v
    return found


def _due(slug):
    if _STARTED["fresh"] and slug not in _STARTED["swept"]:
        return True
    return now() - ((durable_read(LOOKED) or {}).get(slug) or 0) >= ghbudget.every(EVERY)


def durable_read(path):
    from .store import read_list
    return read_list(path)


def _looked(slug):
    d = durable_read(LOOKED) or {}
    d[slug] = now()
    durable.write_json(LOOKED, d)
    _STARTED["swept"].add(slug)


def sweep(s, report, forge=None):
    """One list's turn: what the recovery hold kept lands first, then, when due, every not-done task's pull request is
    asked whether it merged."""
    kept = durable_read(PENDING) or {}
    pending = kept.pop(s.slug, None)
    if pending:
        for t in s.data["tasks"]:
            got = pending.get(str(t.get("id")))
            if got and t.get("state") != TaskState.DONE and (t.get("pr") or {}).get("number") == got["pr"]:
                land(s, t, got["v"], report, seen=got["seen"])
        durable.write_json(PENDING, kept)
    if not _due(s.slug):
        return
    prs = open_prs(s.data["tasks"])
    _looked(s.slug)
    if not prs:
        return
    if forge is None:
        from .github_port import GhCli
        forge = GhCli()
    for (repo, n), v in ask(prs, forge).items():
        t = prs[repo][n]
        if t.get("state") != TaskState.DONE:
            land(s, t, v, report)


def held_pass(report, forge=None, lists=None):
    """Under the recovery hold: every list read (never written), merges kept in PENDING with when they were seen."""
    from .store import read_list, store_files
    if forge is None:
        from .github_port import GhCli
        forge = GhCli()
    d = durable_read(PENDING) or {}
    for path in (lists if lists is not None else store_files()):
        data = read_list(path) or {}
        slug = os.path.basename(path)[:-5]   # the Store's own slug: its file's name (store.py)
        if not isinstance(data.get("tasks"), list) or not _due(slug):
            continue
        prs = open_prs(data["tasks"])
        _looked(slug)
        kept = d.setdefault(slug, {})
        for (repo, n), v in ask(prs, forge).items():
            t = prs[repo][n]
            kept.setdefault(str(t.get("id")), {"pr": n, "v": v, "seen": now()})
            report.setdefault("merged_held", []).append(f"{slug}#{t.get('id')}")
        if not kept:
            d.pop(slug, None)
    durable.write_json(PENDING, d)
