"""dmalis/shepherdr#730, slice 3a: merges wait while their base branch is red.

- **The hold** (hold(), from merge_guard.pr_merge, the one merge guard every merge goes through: the tick's own merge,
  shepherdr-task merge and accept): while the base branch's newest commit on GitHub has a required check that failed,
  still runs, or isn't reported at all, no task merges. Its row says why (wait_line(): the tick keeps it as the pull
  request's wait; "Waits: main is red since 14:05 (check)"), its card links to the failing run, and it lands by
  itself once the base is green.
- **Missing is never green.** On a base where CI runs (it requires checks, any of its last SEEN commits has any, it
  was seen with some before, or a workflow at its newest commit runs on pushes to it), a newest commit with no check
  reported, or none at all, holds. A previous commit's green never stands in for it, and no time turns "no answer"
  into a yes. Only GitHub skipping a commit's checks on purpose lets the commit before it decide, and only for the
  checks it skipped: [skip ci] or the like in its message (GitHub's own rule: GitHub Actions' runs), or a workflow
  whose push paths-ignore covers every file it changes, read from that workflow at that commit (skipped_push.py: a
  docs-only merge). Every other check the commit before has (another workflow, an outside CI) must report on the
  skipped commit too, else it holds. That walk goes at most WALK commits back. What a skipped commit did report
  itself decides that check (its red or running holds, its green clears an older red of the same check). A check
  GitHub ran and marked skipped or neutral passes; one it cancelled holds as red ("check cancelled"). Checks are told
  apart by kind, app, workflow and name: one is green only when every one of that name is (a check run and a commit
  status, two apps, two workflows' jobs alike), and only a re-run of the same one replaces it. A required check a
  rule takes from one GitHub App is met only by that app's run (required_checks, met()).
- **Fresh reads.** Each merge decision reads the base on GitHub then: one GraphQL read of its newest commits and their
  checks, plus its rules. Only an answer that holds is shared, within one pass of the scheduler (_main_breaks_seen on
  the Store object, never saved): a green one is read again at the next decision, so a red change between two
  decisions is never missed. A merge Herdr makes into the base forgets it (forget()).
- **Out of GitHub's merge queue** (out_of_queue(), from the tick): a pull request Herdr queued is taken out while its
  base holds, and stays merging by itself; a refusal from GitHub shows on its row (unqueue_failed) until GitHub takes it
  out, or says it's out. It happens at the scheduler's next look at that pull request, not at the moment the base
  turns red: GitHub's queue merges on its own checks of the merge group, so it can land an entry before then (only a
  rule on GitHub itself could stop that).
- **Only the person's own Accept passes it** (bypass(), GitHub's admin bypass): their Accept of the very commit being
  merged (merge_gate.cmd_accept's landing_accepted, never set from an agent's terminal) lets the fix land whatever the
  base's state. Nothing else does: not their Merge, not an agent's or reviewer's Accept, not a task Shepherdr added. It
  is kept on the task (red_merge) and shows on its card once merged: "Merged while main was red, on your Accept".
- **The setting** "When main breaks" (`tasks.main_breaks`: hold, the default, or off), its repo's, then Everywhere's.
  Nothing here reverts, opens an incident or starts a task.
"""

import calendar
import re
import time

from .base import now

KEY = "main_breaks"
VALUES = ("hold", "off")
DEFAULT = "hold"
WALK = 20   # how far past commits GitHub skipped checks on ([skip ci], a paths-ignore) the hold looks, else it holds
DEPTH = WALK + 1   # the newest commits read with their checks: the newest decides, those before it only past a skip
SEEN = 50   # the newest commits asked only whether they have any check: a CI base is one where any of them has
# GitHub's own ways to skip a push's checks ("Skipping workflow runs"): the only proof a commit has none on purpose
SKIP_CI = re.compile(r"\[(skip ci|ci skip|no ci|skip actions|actions skip)\]|^skip-checks: ?true\s*$", re.I | re.M)
GREEN = {"SUCCESS", "NEUTRAL", "SKIPPED"}
# CANCELLED: GitHub blocks a merge on a cancelled required check too; it holds as red, named so, until it runs again
RED = {"FAILURE", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE", "ERROR", "CANCELLED"}
# every reason this hold gives starts so (waits()): "Waits: main is red since …", "Waits: main's newest commit …"
WAIT = re.compile(r"^Waits: \S+(?: is red since |'s (?:newest commit |checks couldn't))")

QUERY = """query($owner: String!, $name: String!, $ref: String!, $n: Int!) { repository(owner: $owner, name: $name) {
  ref(qualifiedName: $ref) { target { ... on Commit { history(first: $n) { nodes { oid message
    statusCheckRollup { contexts(first: 100) { nodes { __typename
      ... on CheckRun { name status conclusion detailsUrl url startedAt completedAt
        checkSuite { app { slug databaseId } workflowRun { workflow { resourcePath } } } }
      ... on StatusContext { context state targetUrl createdAt } } } } } }
    seen: history(first: %d) { nodes { statusCheckRollup { state } } } } } } } }""" % SEEN


# ---- the setting ---------------------------------------------------------------------------------------------------

def value_of(v):
    v = v.strip().lower() if isinstance(v, str) else ""
    return v if v in VALUES else None


def mode(s, t=None):
    """tasks.main_breaks for this task's folder (its repo's, then Everywhere's), else DEFAULT."""
    try:
        from .settings import settings_for
        return value_of((settings_for(s, (t or {}).get("space")).get("tasks") or {}).get(KEY)) or DEFAULT
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default: the hold
        return DEFAULT


# ---- the base on GitHub --------------------------------------------------------------------------------------------

def place(s, base):
    data = getattr(s, "data", None)
    return data.setdefault(KEY, {}).setdefault(base, {}) if isinstance(data, dict) else {}


def ms_of(iso):
    try:
        return calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")) * 1000 if iso else None
    except (TypeError, ValueError):
        return None


def link_of(n):
    """A check run's link for the person: its job on GitHub, else its permalink on GitHub (an outside CI's own page
    is never the only one), else what it gave."""
    gh_ = [u for u in (n.get("detailsUrl"), n.get("url")) if isinstance(u, str) and u.startswith("https://github.com/")]
    return (gh_ or [n.get("detailsUrl") or n.get("url")])[0]


def wf_of(n):
    """The workflow file a check run came from (".github/workflows/check.yml"), or None (an outside CI's)."""
    path = (((((n.get("checkSuite") or {}).get("workflowRun") or {}).get("workflow") or {}).get("resourcePath")) or "")
    name = path.partition("/actions/workflows/")[2]
    return f".github/workflows/{name}" if name else None


def rows_of(commit):
    """A commit's checks, the newest of each (kind, app, workflow, name): a check run and a commit status of the same
    name, two apps' check runs, or two workflows' jobs of the same name, are each their own, as GitHub requires each to
    pass; only a re-run of the same one replaces it. [{name, state: green / red / running / other, url, at, key, app,
    wf}]."""
    nodes = ((((commit or {}).get("statusCheckRollup") or {}).get("contexts") or {}).get("nodes")) or []
    out = {}
    for n in nodes:
        if not isinstance(n, dict):
            continue
        if n.get("__typename") == "StatusContext":
            name, said = n.get("context"), (n.get("state") or "").upper()
            state = "green" if said == "SUCCESS" else "red" if said in RED else "running"
            app, wf, key = None, None, ("status", None, None, name)
            row = {"name": name, "state": state, "url": n.get("targetUrl"), "at": ms_of(n.get("createdAt")), "from": ms_of(n.get("createdAt"))}
        else:
            name, status, said = n.get("name"), (n.get("status") or "").upper(), (n.get("conclusion") or "").upper()
            state = ("running" if status != "COMPLETED" else "green" if said in GREEN else "red" if said in RED else "other")
            got = (n.get("checkSuite") or {}).get("app") or {}
            app, wf = got.get("slug"), wf_of(n)
            key = ("run", app, wf, name)
            row = {"name": name, "state": state, "url": link_of(n), "at": ms_of(n.get("completedAt")), "from": ms_of(n.get("startedAt"))}
            if state == "red" and said == "CANCELLED":
                row["cancelled"] = True
            if got.get("databaseId"):
                row["app_id"] = got["databaseId"]
        row.update(key=key, app=app, wf=wf)
        if name and (key not in out or (row["from"] or 0) >= (out[key]["from"] or 0)):
            out[key] = row
    return list(out.values())


def verdict(rows, sha, missing=False):
    """One commit's rows as the base's state: red, else missing (a check it must report has no run at all, #913: never
    "still being checked" because another one runs), else running (with the runs, each with its link), else missing (a
    check neither green nor red), else green."""
    out = {"ci": True, "sha": sha}
    failed = [r for r in rows if r["state"] == "red"]
    if failed:
        return {**out, "state": "red", "failed": [{k: r[k] for k in ("name", "url", "at", "cancelled") if k in r} for r in failed]}
    if missing:
        return {**out, "state": "missing"}
    if running := [{k: r[k] for k in ("name", "url") if r.get(k)} for r in rows if r["state"] == "running"]:
        return {**out, "state": "running", "running": running}
    if any(r["state"] != "green" for r in rows):
        return {**out, "state": "missing"}
    return {**out, "state": "green"}


ACTIONS = "github-actions"   # the app [skip ci] stops: GitHub Actions' own runs, never an outside CI's


def judge(commits, required, ci_before=False, seen_ci=False, skipped=None, push_ci=None, ci_off=None):
    """The base's state from its newest commits (newest first, as GitHub's GraphQL gives them) and the checks it
    requires (a set, maybe empty): {"state": green / red / running / missing / none, "sha", "ci", "failed": [{name,
    url, at}]}.
    - The commit that decides is the newest one GitHub didn't skip checks on: by its message ([skip ci]: every GitHub
      Actions workflow) or by a workflow's push paths-ignore (skipped(oid): those workflow files, skipped_push.skips).
      A newer skipped one still holds with what it did report red or running, and must report every check the
      deciding one has that its skip doesn't cover (another workflow, an outside CI), else it holds: a skip stands in
      only for the checks it stopped. Each check is decided by the newest commit that reported it, so a skipped
      commit's own green clears the older red of that same check.
    - On a CI base its required checks must all be reported and green (with none required: every check it has, and
      at least one).
    - No CI (nothing required, no check on any of its last SEEN commits, none seen here before) is none, nothing
      holds, only with proof no workflow runs on pushes to it (push_ci(oid) is False, skipped_push.push_ci): an empty
      history alone is no answer.
    - CI turned off on GitHub (layer 8, #832: ci_off(oid), github.ci_turned_off: Actions off for the repo, no workflow
      listed or active, or none active there runs on pushes to it) is none too, whatever was seen before, while
      nothing is required and the newest commit reports no check at all: what it does report still decides."""
    newest = (commits[0] if commits else {}).get("oid")
    # review round 1: only GitHub Actions is off: a check from anywhere else on the commits read (an outside CI's
    # status or app) must still report
    outside = any(r["app"] != ACTIONS for c in commits for r in rows_of(c))
    if not required and ci_off is not None and commits and not outside and not rows_of(commits[0]) and ci_off(newest):
        return {"state": "none", "ci": False, "off": True, "sha": newest}
    ci = bool(required) or ci_before or seen_ci or any(rows_of(c) for c in commits)
    if not ci and push_ci is not None and push_ci(newest) is not False:
        ci = True   # a workflow there runs on pushes to it (its first run may not be reported yet), or can't be read
    if not ci:
        return {"state": "none", "ci": False, "sha": newest}

    need = {(r, None) if isinstance(r, str) else tuple(r) for r in required or ()}
    names = {n for n, _ in need}

    def mine(c):
        rows = rows_of(c)
        return [r for r in rows if r["name"] in names] if need else rows

    head, passed = None, []
    for c in commits:
        actions = bool(SKIP_CI.search(c.get("message") or ""))
        files = set() if actions or not skipped else set(skipped(c.get("oid")) or ())
        if not actions and not files:
            head = c
            break
        passed.append((c, actions, files))
    if not head:
        return {"state": "missing", "ci": True, "sha": newest}
    # each check, by its newest answer: the newest commit that reported it decides it (what a skipped commit reported
    # anyway counts: its red or running holds, its green clears an older red of that check), and a newer commit that
    # neither reported it nor skipped it holds, a known red still shown first
    chain = passed + [(head, False, set())]
    said = [{r["key"]: r for r in mine(c)} for c, _, _ in chain]
    keys = list(dict.fromkeys(k for d in said for k in d))
    rows, missing = [], False
    for key in keys:
        for (c, actions, files), there in zip(chain, said):
            if key in there:
                rows.append(there[key])
                break
            _, app, wf, _ = key
            if not ((actions and app == ACTIONS) or (wf and wf in files)):
                missing = True   # a check the skip didn't stop, not reported yet
                break
    missing = missing or (any(not met(n, a, rows) for n, a in need) if need else not rows)
    return verdict(rows, head.get("oid"), missing)


def met(name, app, rows):
    """Whether a required check (name, from GitHub App id app, None: any source) is reported in rows: a check run of
    another app never stands in for it; a commit status, whose source GitHub's read doesn't say, does."""
    return any(r["name"] == name and (app is None or r["key"][0] == "status" or r.get("app_id") == app) for r in rows)


def required_checks(repo, base):
    """The checks the base branch requires, as (name, app id or None for any source) pairs (its rulesets'
    integration_id, its branch protection's app_id), named even before GitHub lists them on a commit; None when GitHub
    couldn't say. merge_wait.required_names reads the same two answers, by name only."""
    import json
    from urllib.parse import quote
    from .github import gh

    def load(path):
        ok, out, _ = gh("api", path)
        try:
            return json.loads(out) if ok else None
        except ValueError:
            return None

    def app_of(v):
        return v if isinstance(v, int) and v > 0 else None   # none, or -1: any source

    got, read, b = set(), False, quote(base, safe="")
    rules = load(f"repos/{repo}/rules/branches/{b}")
    if isinstance(rules, list):
        read = True
        for r in rules:
            if isinstance(r, dict) and r.get("type") == "required_status_checks":
                got |= {(c.get("context"), app_of(c.get("integration_id")))
                        for c in (r.get("parameters") or {}).get("required_status_checks") or [] if isinstance(c, dict)}
    found = load(f"repos/{repo}/branches/{b}")
    if isinstance(found, dict):
        read = True
        rsc = (found.get("protection") or {}).get("required_status_checks") or {}
        if rsc.get("enforcement_level") != "off":
            checks = [c for c in rsc.get("checks") or [] if isinstance(c, dict)]
            got |= {(c.get("context"), app_of(c.get("app_id"))) for c in checks}
            got |= {(n, None) for n in rsc.get("contexts") or [] if n not in {c.get("context") for c in checks}}
    got = {(n, a) for n, a in got if n}
    return got if read else None


def read(repo, base):
    """(commits, required, seen_ci) as GitHub says them now, or None when it didn't answer (never green). seen_ci:
    whether any of the base's last SEEN commits has a check."""
    import json
    from .github import gh
    owner, _, name = (repo or "").partition("/")
    if not owner or not name:
        return None
    ok, out, _ = gh("api", "graphql", "-f", f"query={QUERY}", "-f", f"owner={owner}", "-f", f"name={name}",
                    "-f", f"ref=refs/heads/{base}", "-F", f"n={DEPTH}")
    try:
        target = (json.loads(out)["data"]["repository"]["ref"] or {}).get("target") if ok else None
        commits = (target or {})["history"]["nodes"]
    except (ValueError, TypeError, KeyError):
        return None
    if not isinstance(commits, list) or not commits:
        return None
    required = required_checks(repo, base)
    if required is None:
        return None
    seen = ((target or {}).get("seen") or {}).get("nodes") or []
    return commits, set(required), any(isinstance(c, dict) and c.get("statusCheckRollup") for c in seen)


def look(s, repo, base):
    """The base now: judge()'s answer, or {"state": "unknown"}. Read at each decision; only an answer that holds is
    shared, within one pass of the scheduler (this Store), so a green answer never outlives its decision and a red
    change between two decisions is never missed. A merge into the base forgets it (forget())."""
    seen = getattr(s, "_main_breaks_seen", None)
    if seen is None:
        seen = {}
        setattr(s, "_main_breaks_seen", seen)
    if (repo, base) in seen:
        return seen[(repo, base)]
    p = place(s, base)
    try:
        got = read(repo, base)
    except Exception:  # noqa: BLE001: an answer Herdr can't read is no answer: never a crash in the middle of a merge
        got = None
    if got:
        from .github import ci_turned_off
        from .skipped_push import push_ci, skips
        folder, fetched = (getattr(s, "loc", None) or {}).get("folder"), []
        got = judge(*got[:2], ci_before=bool(p.get("ci")), seen_ci=got[2],
                    skipped=lambda oid: skips(folder, base, oid, fetched),
                    push_ci=lambda oid: push_ci(folder, base, oid, fetched),
                    ci_off=lambda oid: ci_turned_off(repo, folder, base, oid, fetched))
    lk = got or {"state": "unknown"}
    if lk.get("ci") and not p.get("ci"):
        p["ci"] = True   # this base runs CI: from now on a commit with no check at all is no answer, never "no CI"
        s.dirty = True
    if lk["state"] == "red":
        # since when: the earliest failure GitHub reported, else when Herdr first saw it; kept while it stays not green
        at = min([f["at"] for f in lk["failed"] if f.get("at")] or [now()])
        if not p.get("red_since"):
            p["red_since"], s.dirty = at, True
        lk["since"] = p["red_since"]
    elif lk["state"] in ("green", "none") and p.pop("red_since", None) is not None:
        s.dirty = True
    if lk["state"] not in ("green", "none"):
        seen[(repo, base)] = lk   # a hold, shared in this pass: it can only make a merge wait, never let one through
    return lk


def forget(s, base):
    """Herdr just merged into base: the next merge decision reads it again (its newest commit is a new one)."""
    seen = getattr(s, "_main_breaks_seen", None) or {}
    for k in [k for k in seen if k[1] == base]:
        del seen[k]


# ---- the hold ------------------------------------------------------------------------------------------------------

def when(ms):
    """A time for the person, in this machine's local time: 14:05 today, "Nov 30 14:05" before."""
    t = time.localtime(ms / 1000)
    today = time.localtime(now() / 1000)
    return time.strftime("%H:%M", t) if t[:3] == today[:3] else f"{time.strftime('%b', t)} {t.tm_mday} {time.strftime('%H:%M', t)}"


def words(base, lk):
    st = (lk or {}).get("state")
    if st == "red":
        names = sorted({f"{f['name']} cancelled" if f.get("cancelled") else f["name"] for f in lk.get("failed") or []})
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        return f"Waits: {base} is red since {when(lk.get('since') or now())} ({shown or 'a check'})"
    if st == "running":
        return f"Waits: {base}'s newest commit is still being checked"
    if st == "missing":
        return f"Waits: {base}'s newest commit has no checks on GitHub yet"
    if st == "unknown":
        return f"Waits: {base}'s checks couldn't be read on GitHub"
    return None


def waits(err):
    """Whether a merge's answer is this hold's: it only waits, and merges by itself once the base is green."""
    return bool(WAIT.match(str(err or "")))


RED_STATE = "red"   # the base's state a red base's own Accept (landing.RED_MAIN) passes, and no other


def bypass(t, head, state=None):
    """Whether task t merges while its base holds (GitHub's admin bypass): only on the person's own Accept of head, the
    commit being merged (landing.accepted: merge_gate.cmd_accept keeps landing_accepted only for an Accept from the
    person, never from an agent's terminal, and drops it when the task is handed in again). Their Merge is no Accept.
    dmalis/shepherdr#934 (layer 8): that Accept alone, whatever the Merge setting: who merges it in the end (merge_by:
    Shepherdr's own retry under On its own) never takes the person's Accept back."""
    from .landing import accepted
    # layer 8 review: a red base's own Accept (--red-main) passes it only while that base is red, never while its CI
    # runs, is missing or can't be read
    return accepted(t, head) or state == RED_STATE and accepted(t, head, red=True)


def _drop(s, t, *keys):
    if "base_wait" in keys:
        end_wait(s, t)
    for k in keys:
        if t.pop(k, None) is not None:
            s.dirty = True


def end_wait(s, t):
    """dmalis/shepherdr#730 slice 4: t's merge no longer waits for its red base: how long it waited goes into
    `red_wait_ms` (landing.end_wait), for its landing record and the daily note."""
    from .landing import WAIT_FROM, end_wait as add
    if add(t, "main_breaks") or WAIT_FROM in t:
        t.pop(WAIT_FROM, None)
        s.dirty = True


def accept_words(base):
    """dmalis/shepherdr#934: what the record offers the person while only its red base holds a task whose own checks pass."""
    return f"Merges while {base} is red, on your Accept: its own checks pass"


def hold(s, t, base=None, head=None, own_green=False):
    """Why task t's merge waits for its base now, or None. Read fresh (once per pass); kept on the task as base_wait
    ({line, base, state, check, url}) for its row and card. Nothing without a task list, a pull request or with the
    setting off. A merge bypass() lets through is kept as red_merge ({by, base, state, check, url, since}): the state
    its base was in at the merge, for its card.
    dmalis/shepherdr#934 (layer 8): own_green, the Merge gate says nothing else holds it and its own checks at head
    pass: the record names the person's Accept, which passes the hold (bypass()): base_wait.accept = {head, words}, the
    commit an Accept lands and the words its card and Needs you show (their own task renders them)."""
    pr = t.get("pr") or {}
    base = base or t.get("base") or "main"
    if s is None or not pr.get("repo") or mode(s, t) == "off":
        if s is not None:
            _drop(s, t, "base_wait", "red_merge")
        return None
    lk = look(s, pr["repo"], base)
    why = words(base, lk)
    if not why:
        _drop(s, t, "base_wait", "red_merge")
        return None
    first = (lk.get("failed") or lk.get("running") or [{}])[0]   # #913: a run that exists carries its link
    kept = {"line": why, "base": base, "state": lk["state"],
            **({"check": first.get("name"), "url": first.get("url")} if first.get("url") or first.get("name") else {}),
            **({"since": lk["since"]} if lk.get("since") else {})}
    if bypass(t, head, lk["state"]):
        rec = {"by": "person", **{k: v for k, v in kept.items() if k != "line"}}
        if t.get("red_merge") != rec:
            t["red_merge"], s.dirty = rec, True
        _drop(s, t, "base_wait")
        return None
    _drop(s, t, "red_merge")
    from .landing import WAIT_FROM
    if not isinstance(t.get(WAIT_FROM), (int, float)):
        t[WAIT_FROM], s.dirty = now(), True   # its wait begins (slice 4: how long it waited, end_wait)
    if own_green and head:
        kept["accept"] = {"head": head, "words": accept_words(base)}
    if t.get("base_wait") != kept:
        t["base_wait"], s.dirty = kept, True
    return why


def wait_line(t):
    """The row's words while its merge waits for its base (the tick keeps them as its pull request's wait)."""
    return (t.get("base_wait") or {}).get("line") if t.get("auto_merge") or t.get("merge_queued") else None


def out_of_queue(s, t, v, report):
    """A pull request Herdr put in GitHub's merge queue while its base holds: out of the queue, so the queue doesn't
    land it there from now on (one it already landed is beyond this). It stays merging by itself (its Accept kept), and its next merge, through the one merge guard, waits until
    the base is green. A refusal shows on its row (unqueue_failed) until GitHub takes it out, or says it's out. True
    when it took it out."""
    if not (t.get("merge_queued") or t.get("unqueue_failed")) or v.get("state") != "OPEN" or not (t.get("pr") or {}).get("repo"):
        return False
    if not hold(s, t, v.get("baseRefName"), v.get("headRefOid")):
        if t.pop("unqueue_failed", None) is not None:
            s.dirty = True
        return False
    from .github import queue_entry, unqueue
    q = queue_entry(t)
    if q and not (q["in"] or q["auto"]):
        # GitHub says it's out of the queue (taken out from elsewhere): merging by itself, held as any merge
        t.pop("unqueue_failed", None)
        t.pop("merge_queued", None)
        t["auto_merge"] = t.get("auto_merge") or "checks"
        s.dirty = True
        return True
    ok, err = unqueue(q) if q else (False, "GitHub didn't say whether it's in the queue")
    if not ok:
        t["unqueue_failed"] = {"at": now(), "why": str(err or "GitHub refused")[:300]}
        s.dirty = True
        report.setdefault("github_error", []).append(f"{s.ref(t)}: couldn't take it out of the merge queue: {err}")
        return False
    t.pop("unqueue_failed", None)
    t.pop("merge_queued", None)
    t["auto_merge"] = t.get("auto_merge") or "checks"
    s.dirty = True
    report.setdefault("unqueued", []).append(s.ref(t))
    return True


UNQUEUE_FAILED = "Couldn’t leave the merge queue"


def queue_line(t):
    """The row's words while a withdrawal GitHub refused stands: that it's still in the queue first (a row cuts its
    line short), then the hold."""
    bw = (t.get("base_wait") or {}).get("line")
    return f"{UNQUEUE_FAILED}. {bw}" if bw and t.get("unqueue_failed") else None
