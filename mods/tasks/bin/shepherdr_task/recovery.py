"""`shepherdr-task reconcile`: Shepherdr's task store after the 2026-12-04 incident, and the recovery hold
(docs/recovery.md; the design: the incident folder's shepherdr-fix/reconcile.md).

A spec (JSON, written from the incident's evidence) says what happened; `plan` checks every claim and writes the
changes as concrete operations; `apply` makes them; the person decides each stopped task (`own` or `leave`); `tell`
gives every space's Assistant its rows; `done` (the person's Jobs on) undoes the holds.

- plan(spec) -> plan: read only (but for laying the hold down). It checks:
  - the carved list against the backup's (validates: the same tasks with the same id, title, branch, created and
    space; any other difference only in Shepherdr's bookkeeping, or on a task the spec itself settles). Valid: its
    bookkeeping is taken. Else the backup stays the base, and the carve is only the source of the lost tasks;
  - each "done" task's pull request is merged on GitHub (github_port), or its evidence is given ("why");
  - each recovered branch is on the remote at its commit (`git ls-remote`).
  The installs are their own `shepherdr doctor`'s (install_checks), not this.
- apply(plan): the operations, under the list's own lock, once (a second apply writes nothing); refused when the plan
  has problems or the list changed since it was made. A copy of the list goes to <state>/taken-in/ first. Starts
  nothing: recreated tasks are `todo`, on new ids, with their recovery note; a recovered branch's worktree is made
  (launch.folder_for, marked its own).
- The hold, two ways, so the pre-wipe code honours it too (docs/recovery.md, "Why two holds"):
  - the file <state>/recovery-hold: this code's task starts (launch_gate.task_start and its recheck), the background
    scheduler's rounds, the tick's passes but the Assistants' own, and carry-over of a task's terminal refuse;
  - in every list of the store: every automation paused and every queued or scheduled task back to todo, each
    marked, so `done` puts back exactly what the hold changed.
- decide(plan, id, "own"|"leave"): the person's, per stopped task. "own" confirms its worktree as the task's own for
  the execution boundary (launch.own_mark), only a linked worktree in Shepherdr's worktree folders.
- tell(plan, http): one message to every space's Assistant through the service's own send (cid per plan and space:
  never typed twice), once per plan.
- done(plan): the person's (caller.caller: the developer, never an agent or a call sent on); the plan applied last;
  every stopped task in the list decided; this machine requires the execution boundary and its proof holds (#1029).
  Then the holds are undone, in every list."""

import hashlib
import json
import os
import subprocess
import tempfile
import time

from . import boundary, durable
from .base import HOME, Fail, WHERE, git, now
from .store import Store, TaskState, locate, read_list, store_files, store_path

STATE = WHERE.roots["state"]
HOLD = os.path.join(STATE, "recovery-hold")
TOLD = "recovery-told.json"
WHY = ("Shepherdr is in recovery after the 2026-12-04 incident: nothing starts until the person presses Jobs on "
       "(`shepherdr-task reconcile done`). Nothing ran.")
# Shepherdr's own bookkeeping on a task: a carve may differ from the backup in these alone and still be the base
BOOKKEEPING = {"worktree_kept", "after_merge_key", "heads_up", "gh_checked", "pr_looked", "after_merge_looked",
               "progress", "attention", "seen", "updated"}
SAME = ("id", "title", "branch", "created", "space")


# ---- the hold -----------------------------------------------------------------------------------------------------

def held():
    """The hold's reason while this channel is in recovery, else ""."""
    try:
        with open(HOLD) as f:
            return f.readline().strip() or "in recovery"
    except OSError:
        return ""


def refuse():
    """Fail while held: launch_gate.task_start, the one door every task agent's start goes through."""
    if held():
        raise Fail(WHY)


def lay_hold(paths, reason):
    for p in paths:
        if not os.path.exists(p):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            durable.write(p, reason.strip() + "\n")


def lift_hold(paths):
    for p in dict.fromkeys(p for p in paths if os.path.lexists(p)):   # a path named twice: once
        os.unlink(p)


# ---- what the outside says (stood in for by the tests) -----------------------------------------------------------

def pr_state(repo, number):
    from .github_port import GhCli
    return (GhCli().pr_view(repo, number) or {}).get("state") or ""


def remote_head(folder, remote, branch):
    r = subprocess.run(["git", "-C", folder, "ls-remote", remote, f"refs/heads/{branch}"], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, errors="replace", timeout=60)
    return (r.stdout.split() or [""])[0] if r.returncode == 0 else ""


def fetch_branch(folder, remote, branch, sha):
    """The recovered branch as a local branch at its commit, or Fail (apply's first step: nothing written yet). The
    commit is fetched and checked first; the local branch is made only then, and an existing one elsewhere is kept."""
    git = lambda *a: subprocess.run(["git", "-C", folder, *a], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, errors="replace", timeout=300)
    r = git("fetch", "--quiet", "--no-tags", remote, f"refs/heads/{branch}")
    got, have = git("rev-parse", "FETCH_HEAD").stdout.strip(), git("rev-parse", "-q", "--verify", f"refs/heads/{branch}").stdout.strip()
    if r.returncode != 0 or not got.startswith(sha) or have not in ("", got):
        raise Fail(f"Couldn't have {branch} at {sha} from {remote} (fetched {got or r.stderr.strip()}, local "
                   f"{have or 'none'}). Nothing was written.")
    if not have and git("update-ref", f"refs/heads/{branch}", got, "").returncode:
        raise Fail(f"Couldn't make the local branch {branch}. Nothing was written.")


# ---- plan -----------------------------------------------------------------------------------------------------------

def _load(path):
    with open(path) as f:
        return json.load(f)


def validate(backup, carved, settled):
    """Why the carve can't be the base ([] when it can): the same tasks, and other differences only in bookkeeping
    or on a task the spec settles itself."""
    why = []
    if not isinstance(carved, dict) or not isinstance(carved.get("tasks"), list):
        return ["it doesn't parse as a task list"]
    if (carved.get("revision") or 0) <= (backup.get("revision") or 0):
        why.append("its revision isn't newer than the backup's")
    mine = {t.get("id"): t for t in carved["tasks"] if isinstance(t, dict)}
    for t in backup.get("tasks") or []:
        c = mine.get(t["id"])
        if c is None:
            why.append(f"task {t['id']}: missing")
            continue
        why += [f"task {t['id']}: {k} differs" for k in SAME if c.get(k) != t.get(k)]
        if t["id"] in settled:
            continue
        why += [f"task {t['id']}: {k} differs" for k in sorted(set(c) | set(t))
                if k not in SAME and k not in BOOKKEEPING and c.get(k) != t.get(k)]
    return why


def _paths(spec):
    """The spec's paths as a person writes them (~ for the home)."""
    x = os.path.expanduser
    spec = {**spec, "folder": x(spec["folder"]), "holds": [x(h) for h in spec.get("holds") or [HOLD]],
            "channels": [{**c, "task": x(c["task"])} for c in spec.get("channels") or []],
            "recreate": [{**r, **({"brief": x(r["brief"])} if r.get("brief") else {})} for r in spec.get("recreate") or []]}
    return {**spec, **({"carved": x(spec["carved"])} if spec.get("carved") else {})}


def _runnable(d):
    """What the old code would start by itself in list d: (automations not paused, queued or scheduled tasks)."""
    return ([a for a in d.get("automations") or [] if not a.get("paused")],
            [t for t in d.get("tasks") or [] if t.get("state") in (TaskState.QUEUED, TaskState.SCHEDULED)])


def _hold(s, pid):
    """The in-list hold on one open list, each change marked: what would start by itself paused or set back to todo;
    and every task held on its row, a done one too (`stop_hold`, a provider stop's record, which every version's launch
    gate refuses for any start but the person's own Start or Resume, an Assistant's included)."""
    autos, tasks = _runnable(s.data)
    for a in autos:
        a.update(paused=True, recovery_paused=pid)
    for t in tasks:
        t.update(state=TaskState.TODO.value, recovery_unqueued={"plan": pid, "state": t["state"]})
    for t in s.data.get("tasks") or []:
        if not t.get("stop_hold"):
            t["stop_hold"] = {"words": "Held for the 2026-12-04 recovery until Jobs on", "recovery": pid}
    s.dirty = True


def _unhold(s):
    """Jobs on for one open list: every mark of the hold put back (any plan's); the person's own pause stays."""
    for a in s.data.get("automations") or []:
        if a.pop("recovery_paused", None):
            a["paused"] = False
    for t in s.data.get("tasks") or []:
        was = t.pop("recovery_unqueued", None)
        if was and t.get("state") == TaskState.TODO:
            t["state"] = was["state"]
        if (t.get("stop_hold") or {}).get("recovery"):   # the hold's own; a provider's stays
            t.pop("stop_hold")
    s.dirty = True


def _others(p, fn):
    """fn(open list) on every other task list in the store, each under its own lock."""
    for path in store_files():
        d = read_list(path) or {}
        if os.path.realpath(path) != os.path.realpath(p["list"]) and os.path.isdir(d.get("folder") or ""):
            with Store(locate(d["folder"])) as o:
                fn(o)


def _copy(taken, s):
    """A copy of open list s, on disk (synced) before it changes."""
    with open(s.path) as f:
        durable.write(os.path.join(taken, os.path.basename(s.path)), f.read())
    durable.confirm(os.path.join(taken, os.path.basename(s.path)), HOME)   # with every folder to it; raises: no apply


def plan(spec):
    spec = _paths(spec)
    folder = os.path.realpath(spec["folder"])
    loc = locate(folder)
    path = store_path(loc["folder"])[1]
    backup = read_list(path) or {}
    problems, ops = [], []
    settled = {d["id"] for d in spec.get("done") or []} | set(spec.get("stopped") or [])
    carved, base_why = None, ["no carved list"]
    if spec.get("carved"):
        try:
            carved = _load(spec["carved"])
            base_why = validate(backup, carved, settled)
        except (OSError, ValueError) as e:
            base_why = [f"it can't be read ({e})"]
    base = "backup" if base_why else "carved"
    cby = {t.get("id"): t for t in (carved or {}).get("tasks") or [] if isinstance(t, dict)}
    by = {t["id"]: t for t in backup.get("tasks") or []}
    if base == "carved":
        for n, t in by.items():
            moved = {k: cby[n][k] for k in BOOKKEEPING if k in cby[n] and cby[n].get(k) != t.get(k)}
            if moved and n not in settled:
                ops.append({"op": "bookkeeping", "id": n, "set": moved})
    for d in spec.get("done") or []:
        state = pr_state(spec["repo"], d["pr"]) if d.get("pr") else ("MERGED" if d.get("why") else "")
        if not d.get("pr") and not d.get("why"):
            problems.append(f"task {d['id']}: done without a pull request needs its evidence (\"why\")")
        elif state != "MERGED":
            problems.append(f"task {d['id']}: #{d['pr']} isn't merged on GitHub ({state or 'no answer'})")
        elif d["id"] in by:
            ops.append({"op": "merged", "id": d["id"], "pr": d.get("pr"), "why": d.get("why")})
    for n in [n for n in dict.fromkeys(spec.get("carry") or []) if n not in by]:   # one the backup has is there already
        if n in cby:
            ops.append({"op": "carry", "id": n, "record": cby[n]})
        else:
            problems.append(f"task {n}: not in the carved list, so it can't be carried")
    ids = [o["id"] for o in ops if o["op"] == "carry"]
    ops.append({"op": "next", "at_least": max([(carved or {}).get("next") or 1, *(n + 1 for n in ids)])})
    for r in spec.get("recreate") or []:
        old = cby.get(r["from"]) or by.get(r["from"])
        if not old:
            problems.append(f"task {r['from']}: no record to recreate it from")
            continue
        brief = old.get("prompt") or ""
        if r.get("brief"):
            with open(r["brief"]) as f:
                brief = f.read()
        op = {"op": "recreate", "from": r["from"], "title": r.get("title") or old.get("title"),
              "key": f"{r['from']}:{r.get('title') or old.get('title')}",
              "prompt": f"Recovery note (incident 2026-12-04): {r['note']}\n\n{brief}", "space": old.get("space"),
              "base": r.get("base") or old.get("base") or "main", "sources": r.get("sources") or []}
        if r.get("branch"):
            head = remote_head(folder, spec.get("remote") or "origin", r["branch"])
            if not head.startswith(r["sha"]):
                problems.append(f"task {r['from']}: {r['branch']} is at {head or 'nothing'} on the remote, "
                                f"not {r['sha']}")
                continue
            op.update(branch=r["branch"], sha=r["sha"])
        ops.append(op)
    for n in spec.get("stopped") or []:
        if n in by:
            ops.append({"op": "stopped", "id": n, "worktree": by[n].get("worktree")})
    # the old code's own hold, in every task list of this channel (its scheduler starts a queued task in any of them)
    lists = [d for d in map(read_list, store_files()) if d and os.path.isdir(d.get("folder") or "")]   # as it skips
    ops.append({"op": "held", "lists": len(lists), "runnable": sum(len(x) for d in lists for x in _runnable(d))})
    out = {"version": 1, "made": now(), "spec": spec, "folder": folder, "list": path,
           "revision": backup.get("revision"), "base": base, "base_why": base_why, "ops": ops, "problems": problems}
    out["id"] = hashlib.sha256(json.dumps([spec, backup.get("revision"), ops], sort_keys=True).encode()).hexdigest()[:12]
    lay_hold(spec["holds"], "incident 2026-12-04: recovery")
    return out


def show(p):
    rows = {k: [o for o in p["ops"] if o["op"] == k] for k in {o["op"] for o in p["ops"]}}
    line = lambda label, items: f"{label:<13} {items}" if items else None
    out = [f"Recovery · plan {p['id']} · store base: {p['base']}" + (
        "" if p["base"] == "carved" else f" (the carve isn't: {'; '.join(p['base_why'][:3])})")]
    out += [x for x in (
        line("Done", " · ".join(f"{o['id']} " + (f"#{o['pr']}" if o["pr"] else f"({o['why']})")
                                for o in rows.get("merged", []))),
        line("Carried", " · ".join(str(o["id"]) for o in rows.get("carry", []))),
        line("Bookkeeping", f"{len(rows.get('bookkeeping', []))} tasks, from the carve" if rows.get("bookkeeping") else ""),
    ) if x]
    for o in rows.get("recreate", []):
        out.append(f"{'Recreated':<13} ← {o['from']} {o['title']}   " +
                   (f"branch {o['branch']} at {o['sha']}" if o.get("branch") else f"new, from {o['base']}"))
    for o in rows.get("stopped", []):
        out.append(f"{'Stopped':<13} {o['id']}   {o.get('worktree') or 'no worktree'}   "
                   f"`shepherdr-task reconcile own <plan.json> {o['id']}` or `… leave <plan.json> {o['id']}`")
    for o in rows.get("held", []):
        out.append(f"{'Held':<13} {o['runnable']} automations and queued or scheduled tasks, in {o['lists']} lists; "
                   "the recovery hold is on")
    out += [f"{'Problem':<13} {w}" for w in p["problems"]]
    return "\n".join(out)


# ---- apply ----------------------------------------------------------------------------------------------------------

def _mark(s):
    return (s.data.get("recovery_applied") or [])


def apply(p):
    from . import launch
    if p["problems"]:
        raise Fail("The plan has problems, so nothing was written:\n  " + "\n  ".join(p["problems"]))
    spec = p["spec"]
    with Store(locate(p["folder"])) as s:
        if p["id"] in _mark(s):
            return "This plan was applied already: nothing was written."
        if s.data.get("revision") != p["revision"]:
            raise Fail(f"The task list changed since the plan was made (revision {p['revision']}, now "
                       f"{s.data.get('revision')}): make the plan again. Nothing was written.")
        for o in p["ops"]:   # first, so a branch that can't be had leaves the list as it was
            if o["op"] == "recreate" and o.get("branch"):
                fetch_branch(p["folder"], spec.get("remote") or "origin", o["branch"], o["sha"])
        os.makedirs(os.path.join(STATE, "taken-in"), exist_ok=True)   # each attempt a folder of its own
        taken = tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-") + p["id"] + "-", dir=os.path.join(STATE, "taken-in"))
        _others(p, lambda o: (_copy(taken, o), _hold(o, p["id"])))   # first: a second apply after a crash holds them again
        _copy(taken, s)
        by = {t["id"]: t for t in s.data.get("tasks") or []}
        autos = {a.get("id"): a for a in s.data.get("automations") or []}
        mark, left = {"plan": p["id"], "at": now()}, []
        def merged(o, t):
            if t:
                t.update(state=TaskState.DONE.value, done_at=t.get("done_at") or now(),
                         recovery_done={**mark, "pr": o["pr"], "why": o.get("why")})

        def recreate(o, t):
            if any((x.get("recovery") or {}).get("key") == o["key"] for x in s.data["tasks"]):
                return   # an earlier plan recreated it already (its key, whatever its title is now)
            n = s.new(o["title"], o["prompt"], "worktree")
            n.update(space=o["space"], base=o["base"], recovery={**mark, "from": o["from"], "key": o["key"],
                                                                 "sources": o["sources"]})
            if o.get("branch"):   # its worktree made now, from the fetched branch, marked its own (nothing started)
                n.update(branch=o["branch"], branch_set=True)
                wt = launch.folder_for(s, n)
                if not (git(wt, "rev-parse", "HEAD")[1].startswith(o["sha"])
                        and git(wt, "symbolic-ref", "--short", "HEAD")[1] == o["branch"]):
                    raise Fail(f"{wt} isn't {o['branch']} at {o['sha']}: nothing was written.")
                if not n.get("worktree_own"):   # a checkout already there (an earlier try's, or anyone's): the person's
                    n["recovery_stopped"] = mark   # `own` confirms it, as for a stopped task (launch.own_mark)
                    left.append(f"Task {n['id']} ({wt}) waits for your `reconcile own|leave <plan.json> {n['id']}`.")

        how = {"bookkeeping": lambda o, t: t and t.update(o["set"]),
               "merged": merged,
               "carry": lambda o, t: t or s.data["tasks"].append(by.setdefault(o["id"], dict(o["record"]))),
               "next": lambda o, t: s.data.update(next=max(s.data.get("next") or 1, o["at_least"],
                                                           *(x["id"] + 1 for x in s.data["tasks"]))),
               "recreate": recreate,
               "stopped": lambda o, t: t and t.update(recovery_stopped=mark),
               "held": lambda o, t: _hold(s, p["id"])}
        for o in p["ops"]:
            how[o["op"]](o, by.get(o.get("id")))
        s.data["recovery_applied"] = [*_mark(s), p["id"]]
        s.dirty = True
    lay_hold(_paths(spec)["holds"], "incident 2026-12-04: recovery")
    return "\n".join([f"Applied plan {p['id']}: {len(p['ops'])} changes. Nothing was started.", *left])


# ---- the person's decisions, tell, done ---------------------------------------------------------------------------

def _person(what):
    from .caller import DEVELOPER, caller
    if caller() != DEVELOPER:   # an agent's, a call sent over --on or as a job, or one whose ancestry can't be read
        raise Fail(f"{what} is the person's, in a terminal of their own outside Shepherdr (ssh, a plain terminal) "
                   "on the machine itself, never an agent's. Nothing was done.")


def decide(p, task_id, how):
    _person("A recovered task's decision")
    from . import launch
    with Store(locate(p["folder"])) as s:
        t = s.find(str(task_id))
        if not t.get("recovery_stopped"):
            raise Fail(f"Task {task_id} isn't one the recovery left for you to decide.")
        if how == "own":
            wt = t.get("worktree") or ""
            why = launch.workspace_problem(wt) if wt and os.path.isdir(wt) else "it has no worktree here"
            why = why or (locate(wt)["common"] != locate(p["folder"])["common"] and "it is a checkout of another repository")
            if why:
                raise Fail(f"Task {task_id}'s worktree can't be confirmed as its own: {why}. Nothing was done.")
            own = launch.own_mark(wt)
            if not own:
                raise Fail(f"Couldn't mark {wt} as task {task_id}'s own. Nothing was done.")
            t["worktree_own"] = own
        t["recovery_decision"] = how
        s.dirty = True
    return f"Task {task_id}: {how}."


def message(p, rows, everything):
    lines = [f"Shepherdr was restored after the 2026-12-04 incident (plan {p['id']}, store base: {p['base']}).",
             "Before anything else, " + ("the whole recovery list:" if everything else "what changed in your space:"),
             *([f"- {r}" for r in rows] or ["- none of your tasks changed"]),
             "Nothing starts until the person presses Jobs on (`shepherdr-task reconcile done`). Until then, go "
                 "through these rows with the person: confirm each recreated task's brief, and ask about each stopped "
                 "task (own its worktree, or leave it). Change no files outside your space. Once Jobs on is pressed, "
                 "carry on with your tasks as before."]
    return "\n".join(lines)


def tell(p, http, home="home"):
    """Every space's Assistant, once per plan: its own rows (the plan's folder's space), the home space the whole
    list. -> the spaces told now."""
    told_path = os.path.join(STATE, TOLD)
    told = read_list(told_path) or {}
    done_ = set(told.get(p["id"]) or [])
    every = show(p).splitlines()[1:]
    doc = http("GET", "/api/state") or {}
    spaces = (doc.get("value") or {}).get("spaces") or []   # the service's document: {version, value}
    now_told = []
    for sp in spaces:
        sp = {**sp, "id": f"{sp['machine']}/{sp['id']}" if sp.get("machine") else sp["id"]}   # as the app names it
        if sp["id"] in done_:
            continue
        mine = os.path.realpath(sp.get("folder") or "") == p["folder"]
        rows = every if (mine or sp["id"] == home) else []
        body = {"type": "send", "chat": "p:" + sp["id"].replace("/", ":"), "text": message(p, rows, sp["id"] == home),
                "cid": f"recovery-{p['id']}-{sp['id']}"[:80]}
        try:
            r = http("POST", "/api/action", body) or {}
        except Exception as e:   # the service refused it (an HTTP error) or isn't there
            r = {"error": str(e)}
        if not r.get("ok"):
            raise Fail(f"The service didn't take the message for {sp['id']}: {r}. Told so far: {now_told}; run tell again.")
        now_told.append(sp["id"])
        done_.add(sp["id"])
        told[p["id"]] = sorted(done_)
        os.makedirs(STATE, exist_ok=True)
        durable.write(told_path, json.dumps(told))
    return now_told


def service_http(port, token):
    """The local service's API (as the web app calls it)."""
    import urllib.request

    def http(method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {token}", "x-shepherdr": "1",
                                              "content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"{}")
    return http


def _holds(task):
    """Whether a channel's own shepherdr-task requires the execution boundary and its proof holds there (code from
    before #1029 has no `boundary` command: no)."""
    try:
        r = subprocess.run([task, "boundary", "--json"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                           errors="replace", timeout=180)
        got = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return got.get("ok") is True and (got.get("policy") or {}).get("boundary") == "required"


def done(p):
    _person("Jobs on")
    from . import launch
    from .settings import machine_option
    with Store(locate(p["folder"]), write=False) as s:
        by = {t["id"]: t for t in s.data.get("tasks") or []}
        last = (_mark(s) or [None])[-1]
    if p["problems"] or last != p["id"]:
        raise Fail("Jobs stay off: Jobs on is for the plan applied last, without problems (" + (
            "; ".join(p["problems"]) or f"the list's last applied plan is {last}") + ").")
    left = [n for n, t in by.items() if t.get("recovery_stopped") and not t.get("recovery_decision")]
    if left:
        raise Fail("Jobs stay off: still to decide (own or leave): " + ", ".join(map(str, left)) + ".")
    pol = boundary.policy(machine_option)
    try:
        if pol["boundary"] != "required":
            raise Fail("it isn't required here")
        launch.boundary_proof(pol, launch.boundary_runner(pol))
        bad = [c["name"] for c in _paths(p["spec"])["channels"] if not _holds(c["task"])]
        if bad or not p["spec"].get("channels"):
            raise Fail(f"the running code of {', '.join(bad) or 'no channel named'} doesn't (a release with #1029 and "
                       "reconcile first: allow-stable for Stable)")
    except Fail as e:
        raise Fail("Jobs stay off: this machine must require the execution boundary and every channel's running code "
                   f"must hold it (`shepherdr-task boundary`): {e}")
    with Store(locate(p["folder"])) as s:
        _unhold(s)
    _others(p, _unhold)
    lift_hold(_paths(p["spec"])["holds"])
    return "Jobs on: the hold is lifted, and what it paused or took out of the queue is back."


# ---- the command ----------------------------------------------------------------------------------------------------

def cmd_reconcile(args):
    from .output import say
    if args.action == "plan":
        p = plan(_load(args.file))
        out = args.out or "plan.json"
        durable.write(out, json.dumps(p, indent=1))
        say(args, p, show(p) + f"\n(written to {out})")
        return 0 if not p["problems"] else 1
    p = _load(args.file)

    def applied():
        if not args.yes:
            raise Fail("apply writes the task list: give --yes once the plan reads right (`reconcile show`).")
        _person("Applying the recovery")
        return {"ok": True}, apply(p)

    def told():
        with open(args.token) as f:
            token = f.read().strip()
        return {"told": tell(p, service_http(args.port, token), args.home)}, "Told."
    actions = {"show": lambda: (p, show(p)), "apply": applied, "tell": told,
               **{k: (lambda k=k: ({"ok": True}, decide(p, int(args.task), k))) for k in ("own", "leave")},
               "done": lambda: ({"ok": True}, done(p))}
    say(args, *actions[args.action]())
    return 0
