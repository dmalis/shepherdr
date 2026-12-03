"""A Feedback row tied to the issue or task that fixes it (dmalis/shepherdr#370).

Nothing tied a kept problem to work already on it, so a problem a task fixed still read as waiting under Found.
`shepherdr-task feedback --key K --fixed-by <#n | owner/name#n | issue URL | task key | none>` ties it: the Assistant's
or a task's own call, never posting anything. A task whose brief names Feedback keys (a line with `--key` or "feedback
key") ties them itself at ready (`at_ready`): to the task, and to its pull request's issue when it names exactly one.

The tie is kept on the problem as `fixed_by`: {task?: {key, title, folder}, issue?: {repo, number, url}, at, by}.
- A tied row leaves Found: the page shows it under Filed with the task or issue that fixes it and its state (Being
  fixed while the task isn't done or the issue is open; Fixed once the task is done or the issue closed), Triage
  doesn't draft or post it (triage_publish.eligible), and the Assistant's --list doesn't offer it.
- Its issue is read on GitHub as a followed one's is (feedback_track: issue_of, followed), so its close and its
  release show on the row as for any filed problem.
- It comes back: a new report once its task is done or its issue closed (the fix didn't hold) unties it (kept in
  `tied_before`) and brings it back under Found, where Triage takes it as usual. A task that was deleted, or archived
  before it was done, holds nothing: the row waits under Found again.
- `--fixed-by` the same target again changes nothing; another target replaces it; `none` unties it (a task that tied
  the wrong row takes its tie back so; an agent's `--undo`, the person's, names it).
- A merged pull request (`#n` or its URL) names the task here that opened it (its `pr`): tied to that task, never read
  as issue #n. A `#n` no task here opened stays an issue, as before.

Reads only the task lists on this machine and, for an issue, its state on GitHub through feedback_track (read only)."""

import os
import re

from .base import Fail, now
from .feedback import feedback_repo, one_line, problems, problems_read

# what the Assistant's Feedback offers setting says of it (assistant_settings)
SETTINGS_WORDS = ("A problem a task or issue already fixes: shepherdr-task feedback --key <key> --fixed-by <#issue or task key> "
                  "takes it out of Found (none unties it); a brief's own \"Feedback keys: <key> …\" line has its task tie "
                  "them at ready")
TASK_KEY = re.compile(r"([A-Za-z]+[0-9]*)-([0-9]+)")
ISSUE_URL = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/issues/(\d+)/?$")
ISSUE_REF = re.compile(r"(?:([A-Za-z0-9-]+/[A-Za-z0-9._-]+)#|#)?(\d+)")
PR_URL = re.compile(r"https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)/pull/(\d+)/?$")
# a brief's Feedback keys: on a line with --key or "feedback key(s)", each 10-hex-digit key (feedback.id_of)
KEY_LINE = re.compile(r"--key\b|feedback[ \t]+keys?\b", re.I)
KEY = re.compile(r"\b[0-9a-f]{10}\b")
ACTIVE = ("todo", "queued", "running", "ready")


# ---- the task lists ---------------------------------------------------------------------------

def tasks_here():
    """{KEY: {key, title, folder, state, archived}} for every task on this machine, read only."""
    from . import store
    out = {}
    try:
        paths = store.store_files()
    except OSError:
        return out
    for path in paths:
        d = store.read_list(path)
        if not store.is_task_list(d):
            continue
        pre = (d.get("prefix") or store.auto_prefix(os.path.basename(d["folder"]))).upper()
        try:   # with those set aside in its archive (store.py, "the archive"): a tie to one is still fixed, not gone
            aside = store.set_aside_tasks(path, d) if d.get("archive") else []
        except Fail:
            aside = []
        for t in d["tasks"] + aside:
            if isinstance(t, dict) and t.get("id") is not None:
                key = f"{pre}-{t['id']}"
                pr = t.get("pr") if isinstance(t.get("pr"), dict) else {}
                out[key] = {"key": key, "title": one_line(t.get("title"), 120), "folder": d["folder"],
                            "state": t.get("state") or "todo", "archived": bool(t.get("archived")),
                            **({"pr": (pr["repo"], pr["number"])} if pr.get("repo") and isinstance(pr.get("number"), int) else {})}
    return out


def opened(tasks, repo, n):
    """The task here that opened pull request repo#n (Feedback 70f62a5fba: a fix found by its pull request), else None.
    GitHub numbers a repo's issues and pull requests from one count, so #n names one or the other, never both."""
    return next((t for t in tasks.values() if t.get("pr") == (repo, n)), None)


# ---- what a tie names ---------------------------------------------------------------------------

def issue_of_ref(value, d=None):
    """#n, n, owner/name#n or an issue's URL -> {repo, number, url} (the feedback repo by default), else None."""
    v = str(value or "").strip()
    m = ISSUE_URL.fullmatch(v)
    repo, n = (m.group(1), m.group(2)) if m else (None, None)
    if not m:
        m = ISSUE_REF.fullmatch(v)
        if not m:
            return None
        repo, n = m.group(1) or feedback_repo(d), m.group(2)
    n = int(n)
    if n < 1:
        return None
    return {"repo": repo, "number": n, "url": f"https://github.com/{repo}/issues/{n}"}


def target(value, tasks=None, d=None):
    """What --fixed-by names: {task: {...}} or {issue: {...}}; None for `none`. Refused when it names nothing here."""
    v = str(value or "").strip()
    if v.lower() == "none":
        return None
    m = TASK_KEY.fullmatch(v)
    if m:
        key = f"{m.group(1).upper()}-{int(m.group(2))}"
        t = (tasks_here() if tasks is None else tasks).get(key)
        if not t:
            raise Fail(f"No task {v} on this machine: name a task by its key (shepherdr-task list shows them), or an issue as #n.")
        return {"task": {k: t[k] for k in ("key", "title", "folder")}}
    m = PR_URL.fullmatch(v)
    if m:   # a pull request's URL: only ever the task that opened it
        repo, n = m.group(1), int(m.group(2))
        t = opened(tasks_here() if tasks is None else tasks, repo, n)
        if not t:
            raise Fail(f"No task here opened pull request #{n} ({repo}): name its task by its key, or the issue it fixed as #n.")
        return {"task": {k: t[k] for k in ("key", "title", "folder")}}
    i = issue_of_ref(v, d)
    if not i:
        raise Fail("--fixed-by is an issue (#n, owner/name#n or its URL), a pull request a task here opened (#n or its "
                   "URL), a task's key, or none.")
    tasks = tasks_here() if tasks is None else tasks
    t = opened(tasks, i["repo"], i["number"])
    if t:   # #n is that task's pull request, so no issue: tied to the task, whose state says how far its fix is
        return {"task": {k: t[k] for k in ("key", "title", "folder")}}
    return {"issue": i}


def same(a, b):
    """Two ties on the same task and issue."""
    pick = lambda x: (((x or {}).get("task") or {}).get("key"), ((x or {}).get("issue") or {}).get("url"))
    return pick(a) == pick(b)


# ---- its state now ------------------------------------------------------------------------------

def tie_url(p):
    """The issue a tie names, its URL, else None."""
    f = p.get("fixed_by") if isinstance(p, dict) else None
    u = ((f or {}).get("issue") or {}).get("url") if isinstance(f, dict) else None
    return u if isinstance(u, str) and ISSUE_URL.fullmatch(u) else None


def issue_closed(p):
    """Its tied issue, as GitHub showed it last: closed (any reason)."""
    o = p.get("outcome") or {}
    return bool(tie_url(p)) and o.get("url") == tie_url(p) and o.get("state") == "closed"


def state(p, tasks=None):
    """A tie's state: fixing (its task isn't done), open (its issue is open or not read yet), done (its task is done or its
    issue closed), gone (its task was deleted, or archived before it was done); None when it isn't tied."""
    f = p.get("fixed_by") if isinstance(p, dict) else None
    if not isinstance(f, dict) or not (f.get("task") or f.get("issue")):
        return None
    if issue_closed(p):
        return "done"
    k = (f.get("task") or {}).get("key")
    if not k:
        return "open"
    t = (tasks_here() if tasks is None else tasks).get(k)
    if not t:
        return "gone"
    if t["state"] == "done":
        return "done"
    return "gone" if t["archived"] else "fixing"


def holds(p, tasks=None):
    """Whether a tie keeps the row out of Found (and out of Triage and the Assistant's offers)."""
    return state(p, tasks) not in (None, "gone")


def with_state(rows):
    """--list --all: each tied row with its tie's state now, and its task's title as it is now."""
    tasks = None
    out = []
    for r in rows:
        f = r.get("fixed_by")
        if isinstance(f, dict) and (f.get("task") or f.get("issue")):
            tasks = tasks_here() if tasks is None else tasks
            f = {**f, "state": state(r, tasks)}
            t = tasks.get((f.get("task") or {}).get("key"))
            if t:  # its title now, and whether it is done (its issue may close before it, or it before its issue)
                f["task"] = {**f["task"], "title": t["title"], "done": t["state"] == "done"}
            r = {**r, "fixed_by": f}
        out.append(r)
    return out


# ---- tying ---------------------------------------------------------------------------------------

def refusal(p):
    """Why this problem can't be tied, else None: filed or followed already has its own issue; the person said no."""
    post = p.get("post") or {}
    if p.get("state") in ("filed", "filing") or p.get("url") or p.get("decision") in ("following", "approved") \
            or post.get("state") in ("posted", "posting", "unsure"):
        return "filed", "It's filed or followed on GitHub already: it shows under Filed with its own issue."
    if p.get("state") == "declined" or p.get("decision") == "declined":
        return "declined", "The person said no to this one: nothing to tie."
    return None


def put(ps, key, want, by):
    """The tie on one problem, under the lock: (changed, why, words)."""
    p = ps.get(key)
    if not isinstance(p, dict):
        raise Fail(f"No problem {key} kept here: shepherdr-task feedback --list --all shows each one's key.")
    had = p.get("fixed_by") if isinstance(p.get("fixed_by"), dict) else None
    if want is None:
        if not had:
            return False, "untied", "It isn't tied to anything: nothing changed."
        rest = {k: v for k, v in p.items() if k != "fixed_by"}
        ps[key] = put_back(rest, had)
        return True, "untied", "Untied: it waits under Found again."
    no = refusal(p)
    if no:
        return False, no[0], no[1]
    if had and same(had, want):
        return False, "same", "Already tied to that: nothing changed."
    rest = put_back({k: v for k, v in p.items() if k != "fixed_by"}, had) if had else p
    tie = {**want, "at": now(), "by": by}
    url = (want.get("issue") or {}).get("url")
    o = rest.get("outcome") or {}
    aside = {k: rest[k] for k in ("outcome", "shipped", "track_error") if k in rest} if url and o.get("url") != url else {}
    if aside:
        # an earlier round's read of another issue (it came back), or its failed read: set aside, so its fix or its
        # error isn't this one's
        tie["aside"] = aside
        rest = {k: v for k, v in rest.items() if k not in aside}
    ps[key] = {**rest, "fixed_by": tie}
    return True, "tied", "Tied: it leaves Found and shows under Filed with what fixes it."


def put_back(p, had):
    """Untied: what a tie set aside comes back."""
    aside = (had or {}).get("aside") if isinstance((had or {}).get("aside"), dict) else {}
    u = tie_url({"fixed_by": had})
    if aside and u == (p.get("outcome") or {}).get("url"):
        p = {k: v for k, v in p.items() if k not in ("outcome", "shipped", "track_error")}
    elif u:
        # while tied, its issue is the one read: a failed read was that issue's, never the next one's (review round 3)
        p = {k: v for k, v in p.items() if k != "track_error"}
    return {**p, **aside}


def tie_call(args):
    """--fixed-by: True once said, else None."""
    from .output import say
    value = getattr(args, "fixed_by", None)
    if value is None:
        return None
    if not args.key:
        raise Fail("Which problem? --key <its key> --fixed-by <#issue | task key | none>.")
    from .launch import is_coordinator
    from .feedback import me
    k = me()[1]
    by = "chat" if k and is_coordinator(k) else "task" if k else "command"
    want = target(value)
    with problems() as ps:
        changed, why, words = put(ps, args.key, want, by)
    if changed and want and want.get("issue"):
        try:  # its issue's state now, read only; the hourly read does it otherwise
            from .feedback_track import track
            track(args.key)
        except Exception:
            pass
    say(args, {"key": args.key, "changed": changed, "why": why, **({"fixed_by": want} if want else {})}, words)
    return True


# ---- a new report -----------------------------------------------------------------------------

def reported_again(p, tasks=None):
    """A new report of a tied problem: once its task is done or its issue closed, the fix didn't hold: untied (kept in
    `tied_before`) and back under Found for Triage, as any problem that came back; a tie still being fixed stays."""
    st = state(p, tasks)
    if st not in ("done", "gone"):
        return p
    f = p["fixed_by"]
    before = [x for x in p.get("tied_before") or [] if isinstance(x, dict)]
    out = put_back({k: v for k, v in p.items() if k != "fixed_by"}, f)
    if st == "gone":
        return {**out, "tied_before": before + [{**f, "ended": "gone"}]}
    url = tie_url(p)
    back = p.get("back") if isinstance(p.get("back"), dict) else {"at": now(), "why": "reported", **({"issue": url} if url else {})}
    return {**out, "state": "found", "tied_before": before + [{**f, "ended": "reported"}], "back": back}


# ---- at ready ---------------------------------------------------------------------------------

def brief_keys(prompt):
    """The Feedback keys a brief names: on its lines with --key or "feedback key(s)"."""
    out = []
    for line in str(prompt or "").splitlines():
        if KEY_LINE.search(line):
            out += [k for k in KEY.findall(line) if k not in out]
    return out


def pr_issues(t, gh):
    """The issues its pull request's description names on GitHub (a pull request ready adopted may name one its task
    record doesn't): read only. None when GitHub couldn't be read: not known, which is not "none"."""
    pr = t.get("pr") or {}
    if not gh or not pr.get("number") or not pr.get("repo"):
        return set()
    ok, body, _ = gh("pr", "view", str(pr["number"]), "--repo", pr["repo"], "--json", "body", "-q", ".body")
    from .issue_link import named_in
    return named_in(body) if ok else None


def at_ready(s, t, repo=None, gh=None, merged=False):
    """Ready, once its hand-in went through, ties the Feedback keys its brief names to its task, and to its pull
    request's issue when it names exactly one (the task's, else its description's on GitHub; merged: a pull request
    already merged, whose description ready never confirmed, is read first). Keys not kept here, rows filed, said no to
    or tied to other work are left as they are. -> the keys tied."""
    keys = brief_keys(t.get("prompt"))
    if not keys:
        return []
    ps = problems_read()
    keys = [k for k in keys if isinstance(ps.get(k), dict)]
    if not keys:
        return []
    from .issue_link import issues_of
    pr = t.get("pr") or {}
    issues, unknown = ([], False) if merged and gh and pr.get("number") and pr.get("repo") else (issues_of(t, repo), False)
    if not issues:
        read = pr_issues(t, gh)
        unknown = read is None
        issues = sorted(read or ())
        repo = (t.get("pr") or {}).get("repo") or repo  # a description's #n is in its pull request's repo
    want = {"task": {"key": s.ref(t), "title": one_line(t.get("title"), 120), "folder": s.loc["folder"]}}
    if len(issues) == 1 and repo:
        n = next(iter(issues))
        want["issue"] = {"repo": repo, "number": n, "url": f"https://github.com/{repo}/issues/{n}"}
    tied = []
    with problems() as ps:
        for k in keys:
            had = (ps.get(k) or {}).get("fixed_by")
            if isinstance(had, dict) and not same(had, want) and ((had.get("task") or {}).get("key") != want["task"]["key"]):
                continue  # tied to other work: the Assistant's call stands
            if unknown and isinstance(had, dict) and had.get("issue"):
                continue  # GitHub couldn't be read: the issue an earlier read confirmed stays
            if put(ps, k, want, "ready")[0]:
                tied.append(k)
    return tied
