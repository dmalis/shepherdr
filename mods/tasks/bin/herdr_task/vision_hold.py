"""Who may change a project's vision file (dmalis/shepherdr#616): a switch the tool enforces, not a rule in prose.

The Project vision plugin's setting "Changes to the vision file": tasks.vision_changes in the settings file,
Everywhere's or a repo's, and a task's own `--set vision_changes=<it>`.
- "accept" (Herdr's default, "Wait for my Accept"): a pull request whose change adds, changes, renames or removes the
  task's vision file never merges on its own, whatever Merge says. It waits as a risky change does (review_risk.py): its
  card says WHY, and the person's Accept merges it.
- "merge" ("Like any other change"): the vision file follows Merge, as any other file does.

Which file: the task's vision file as it was resolved at its start (vision.kept); none resolved, nothing watched
(the plugin off then). The plugin off (Settings › Plugins), or the vision off for the project or the task now: nothing is
held. A pull request's merge only: a merge here in the folder, with no pull request, follows Merge as before.

Bound to the exact head, as the risk hold is: judged on the commit being merged, at ready (policy) and again at the
one merge guard (merge_guard.pr_merge: merge_hold), from its merge base with the base commit GitHub diffs its pull
request against (pr_base), so a later push or a retarget that adds a vision change waits too. That commit is never
fetched with the task list held: the tick fetches it (fetch_owed) and the merge waits meanwhile. The person's Accept
merges the commit it accepted, and the push its card showed held while GitHub still shows it (pin), and Herdr's own
restack of them (commands.moved_reviewed), never a later one. A commit whose change can't be read here holds too.

herdr-task can't tell the person's Accept from an agent's: the hold makes the change visible and waits for an Accept.
Merge "ask me first" tasks wait for the person anyway; their card stays as it was."""

import json
import os
import posixpath
import re

from .base import git

KEY, LABEL = "vision_changes", "Vision changes"
DEFAULT = "accept"
VALUES = {"accept": "accept", "wait": "accept", "ask": "accept", "hold": "accept", "wait for my accept": "accept",
          "merge": "merge", "any": "merge", "follow": "merge", "like any other change": "merge"}
LINE = {"accept": "wait for the person's Accept: a pull request that changes {path} never merges on its own, whatever "
                  "Merge says",
        "merge": "like any other change: a change to {path} merges as Merge says"}
WHY = "Waits for your Accept: it changes the project's vision file"
UNREAD = "Waits for your Accept: Herdr couldn't read whether it changes the project's vision file"
HELD = "Waits for your Accept: a change to the project's vision file holds a merge on its own"   # merge_waits' word
TOLD = " It won't merge on its own: it changes the project's vision file, so the person reads it and merges it from its card."


def value_of(v, loose=False):
    """A settings value as "accept" or "merge" (web/shared/vision.ts visionChangesOf reads the file the same way); None
    for anything else. loose: --set's other spellings too."""
    v = str(v).strip().lower() if isinstance(v, str) else ""
    return VALUES.get(v) if loose else v if v in LINE else None


def mode(s, t=None, space=None):
    """(value, by): the task's own --set vision_changes, else tasks.vision_changes in its settings (its repo's, then
    Everywhere's), else DEFAULT. by: "task", "repo", "machine", "all", or None for Herdr's default."""
    own = value_of(((t or {}).get("set") or {}).get(KEY))
    if own:
        return own, "task"
    try:
        from .settings import by_layer, settings_for
        space = space or (t or {}).get("space")
        set_here = value_of((settings_for(s, space).get("tasks") or {}).get(KEY))
        # the layer that set it, a value set by hand that equals the default too (Settings keeps its source as well)
        return set_here or DEFAULT, by_layer(s, space, "tasks", KEY, set_here, object()) if set_here else None
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return DEFAULT, None


def watched(s, t):
    """The vision file this task's merges watch (a path inside its project), or None: the plugin off, or the vision
    off for its project or for it now, or no path resolved at its start. The one it started with."""
    from . import vision
    if not vision.on():
        return None
    now = vision.path_of(s, t)[0]
    if not now:
        return None   # the vision off for its project (or for it) now: nothing is held, as Settings says
    v = vision.kept(t)
    if v:
        return None if v.get("state") == "off" else v.get("path")
    # no path resolved at its start (started with the plugin off, or before it): nothing resolved, nothing watched; the
    # task follows Merge, as the brief's "the path is the one resolved at task start" says
    return None


def line(s, t, space=None):
    """(label, text, value, by) of the Settings block's line, beside its Vision line (vision.line), or None while
    nothing is watched."""
    rel = watched(s, t)
    if not rel:
        return None
    v, by = mode(s, t, space)
    return LABEL, LINE[v].format(path=rel), v, by


# ---- the change at a commit --------------------------------------------------------------------------------------

def _newest_base(folder, refs, head):
    """The newest merge base of head with any of refs that exist here (origin/<base> and <base>: one may be behind)."""
    bases = []
    for ref in refs:
        ok, mb, _ = git(folder, "merge-base", ref, head)
        if ok and mb.strip():
            bases.append(mb.strip())
    best = None
    for b in bases:
        if best is None or (b != best and git(folder, "merge-base", "--is-ancestor", best, b)[0]):
            best = b
    return best


def _have(folder, sha):
    return bool(sha) and git(folder, "cat-file", "-e", f"{sha}^{{commit}}")[0]


OWED = "owed"            # changes(): its base commit on GitHub isn't here yet
FETCH_GRACE_MS = 10 * 60000   # how long a merge waits for that commit to be fetched before it parks as unread
FETCH_TIMEOUT_S = 60


def fetching(t):
    pr = (t.get("pr") or {}).get("number")
    return f"Couldn't reach the base commit of pull request #{pr} here yet: Herdr fetches it and tries again."


def fetch_owed(s):
    """Each base commit a merge waits for (vision_fetch, owed by judge()), fetched by its branch name from the repo's
    remote with the task list's lock let go (github.released, as the tick's prefetch asks GitHub), each fetch at most
    FETCH_TIMEOUT_S: nothing else here waits on a slow remote. The next merge attempt reads GitHub's base again and
    judges with it (judge())."""
    import subprocess
    from .base import GIT_QUIET, run
    from .github import released, remote_of
    folder = (getattr(s, "loc", None) or {}).get("folder")
    if not folder or not os.path.isdir(folder):
        return
    # only a merge still waiting for it: a Ready task whose merge goes on its own or was asked for, not archived
    owed = sorted({(f["name"], f["oid"]) for t in s.data.get("tasks") or []
                   if t.get("state") == "ready" and not t.get("archived") and t.get("pr")
                   and (t.get("auto_merge") or t.get("merge_asked"))
                   for f in [t.get("vision_fetch") or {}] if f.get("name") and f.get("oid")})
    owed = [(name, oid) for name, oid in owed if not _have(folder, oid)][:3]
    if not owed:
        return
    remote = remote_of(folder)
    with released(s):   # never inside a loop over the tasks: only the names gathered above
        for name, _ in owed:
            try:
                run(["git", "-C", folder, "fetch", "-q", "--no-tags", remote,
                     f"+refs/heads/{name}:refs/remotes/{remote}/{name}"], env={**os.environ, **GIT_QUIET},
                    stdin=subprocess.DEVNULL, new_session=True, timeout=FETCH_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                pass


def changes(s, t, head, rel, base=None):
    """Whether head's change against its base (GitHub's files changed: from their merge base) adds, changes, renames
    or removes rel. base: its pull request's base on GitHub ({name, oid}: the very commit GitHub diffs against, a
    retargeted one's too), fetched here when this repo doesn't have it yet; None: the task's base branch here. None:
    it couldn't be read here (the commit, or its base, isn't here)."""
    folder = (getattr(s, "loc", None) or {}).get("folder")
    if not folder or not os.path.isdir(folder) or not head:
        return None
    if base:
        oid = base.get("oid")
        if not _have(folder, oid):
            return OWED   # never fetched here, with the task list held (merge_wait.merges_here): fetch_owed() does
        ok, mb, _ = git(folder, "merge-base", oid, head)
        mb = mb.strip() if ok else None
    else:
        name = t.get("base") or "main"
        mb = _newest_base(folder, (f"origin/{name}", name), head)
    if not mb:
        return None
    # a rename is a delete and an add (--no-renames): the file's own path shows either way; a path inside the project,
    # read from its folder, never as a pattern
    spec = ":(literal)" + posixpath.normpath(str(rel).replace(os.sep, "/"))
    ok, out, _ = git(folder, "diff", "--no-renames", "--name-only", mb, head, "--", spec)
    return bool(out.strip()) if ok else None


def accepted_heads(t):
    """The commits the person's Accept covers: the one accepted, and Herdr's own restacks of it."""
    a = t.get("vision_accepted")
    a = {a} if isinstance(a, str) else {x for x in a if isinstance(x, str)} if isinstance(a, list) else set()
    if not a:
        return set()
    from .commands import moved_reviewed
    return a | moved_reviewed(t, a)


def ever_touched(s, head, rel):
    """False when no commit head reaches ever added, changed or removed rel: then no base's diff has it either (GitHub's
    is from a merge base, an ancestor of head), and GitHub isn't asked. Every parent of a merge is followed
    (--full-history: a merge that left out a file its base had still counts), and the file must be absent from head
    itself. True otherwise: also a head that isn't here (it can't be read) or anything that can't be read."""
    folder = (getattr(s, "loc", None) or {}).get("folder")
    if not _have(folder, head):
        return True
    spec = ":(literal)" + posixpath.normpath(str(rel).replace(os.sep, "/"))
    ok, out, _ = git(folder, "log", "-1", "--full-history", "--format=%H", head, "--", spec)
    if not ok or out.strip():
        return True
    ok, out, _ = git(folder, "ls-tree", "--name-only", head, "--", spec[len(":(literal)"):])
    return not ok or bool(out.strip())


def watching(s, t, head):
    """The vision file a merge on its own of head is judged for, or None: nothing watched (also a project whose folder
    isn't on this machine, or whose head's history never had the file), Like any other change, or a head the person's
    Accept covers."""
    rel = watched(s, t)
    folder = (getattr(s, "loc", None) or {}).get("folder")
    if not rel or not head or not folder or not os.path.isdir(folder):
        return None
    if mode(s, t)[0] != "accept" or head in accepted_heads(t) or not ever_touched(s, head, rel):
        return None
    return rel


def pr_base(t, call=None):
    """Its pull request's base on GitHub now, {name, oid} (a retargeted one's: the commit GitHub diffs it against), or
    None when GitHub couldn't say."""
    from . import github
    pr = t.get("pr") or {}
    if not pr.get("number") or not pr.get("repo"):
        return None
    ok, out, _ = (call or github.gh)("pr", "view", str(pr["number"]), "--repo", pr["repo"], "--json",
                                     "baseRefName,baseRefOid")
    try:
        v = json.loads(out) if ok else None
        name, oid = v.get("baseRefName"), v.get("baseRefOid")
    except (ValueError, TypeError, AttributeError):
        return None
    if not isinstance(oid, str) or not re.fullmatch(r"[0-9a-f]{40}", oid):
        return None
    # a branch name only to fetch it by (never one an option could be read from)
    ok_name = isinstance(name, str) and name and not name.startswith("-") and not re.search(r"[\s:^~?*\[\\]", name)
    return {"name": name if ok_name else None, "oid": oid}


def judge(s, t, head, base=None):
    """Why a merge on its own of head waits for the person's Accept, or None. base: its pull request's on GitHub."""
    rel = watching(s, t, head)
    if not rel:
        return None
    got = changes(s, t, head, rel, base)
    if got == OWED:
        # its base commit isn't here yet: fetched on the tick's next pass (fetch_owed), and tried again meanwhile; one
        # still missing after FETCH_GRACE_MS parks as unread, so it never waits unseen
        from .base import now
        owe = t.get("vision_fetch") or {}
        if owe.get("oid") != base.get("oid"):
            owe = t["vision_fetch"] = {"name": base.get("name"), "oid": base.get("oid"), "since": now()}
        if now() - (owe.get("since") or 0) < FETCH_GRACE_MS:
            return fetching(t)
        got = None
    t.pop("vision_fetch", None)
    if got is False:
        return None
    return (WHY if got else UNREAD) + "."


# ---- ready, the merge guard and Accept ---------------------------------------------------------------------------

def policy(s, t, merge):
    """The merge policy ready goes by: "ask" where Merge would merge on its own ("auto", "checks") and its head changes
    the vision file; else Merge's own. A merge the person already asked for (merge_asked, dequeued: an earlier Accept)
    is held too at a head their Accept didn't cover. Keeps t["vision_held"] ({head, why}) while it holds."""
    would = merge in ("auto", "checks") or t.get("merge_asked") or t.get("dequeued")
    # a pull request's only: a merge here in the folder, with no pull request, follows Merge as before. Judged against
    # its base on GitHub; GitHub not saying it, nothing said here: the merge guard judges the merge itself (merge_hold)
    why = None
    if would and t.get("pr") and watching(s, t, t.get("head")):
        base = pr_base(t)
        why = judge(s, t, t.get("head"), base) if base else None
        if why and why.startswith("Couldn't reach"):
            why = None   # not here yet: the merge guard judges the merge itself, once it is
    if not why:
        t.pop("vision_held", None)
        return merge
    t["vision_held"] = {"head": t["head"], "why": why}
    return "ask" if merge in ("auto", "checks") else merge


def merge_hold(s, t, head, accept=False, call=None):
    """At GitHub's merge call itself (merge_guard.pr_merge), and on a head pushed after ready (commands._merge_now): a
    merge Herdr makes on its own of a head whose change touches the vision file waits for the person, judged at that
    very head against its pull request's base on GitHub now (s: its settings now; None: ready's word). GitHub not
    saying that base: try again later (merge_guard.checks_wait), nothing parked. The person's own Accept merges what
    they accepted. -> the wait's words, or None."""
    if accept:
        accepted(t, head)
        return None
    if s is None:
        why = (t.get("vision_held") or {}).get("why")
    elif not watching(s, t, head):
        why = None
        t.pop("vision_fetch", None)   # nothing waits on its base any more
    else:
        base = pr_base(t, call)
        if not base:
            return f"Couldn't reach pull request #{(t.get('pr') or {}).get('number')} on GitHub."
        why = judge(s, t, head, base)
        if why and why.startswith("Couldn't reach"):
            return why   # its base commit is fetched first (fetch_owed): tried again, nothing parked
    if not why:
        t.pop("vision_held", None)
        return None
    t.pop("auto_merge", None)   # parked, an explicit wait (commands.merge_waits): its card says why
    t["vision_held"] = {"head": head, "why": why}
    t["waits_why"] = why
    return HELD


def accepted(t, head=None):
    """The person's Accept (commands._merge_now with accept, before anything can wait; and the merge call itself): the
    commit they accepted merges, checks pending or not, and nothing later on its word. The commit its card showed held
    is accepted too: one GitHub showed after ready (a push Herdr didn't make) is what the person read on the card, so
    it merges while GitHub still shows it (pin())."""
    held = (t.pop("vision_held", None) or {}).get("head")
    t.pop("vision_fetch", None)
    was = t.get("vision_accepted")
    was = [was] if isinstance(was, str) else was if isinstance(was, list) else []
    heads = [h for h in dict.fromkeys((*was, head or t.get("head"), held)) if isinstance(h, str) and h]
    if heads:
        t["vision_accepted"] = heads
    if isinstance(held, str) and held and held != (t.get("pushed") or {}).get("sha"):
        t["vision_pin"] = held


MOVED = "Waits for your Accept: its pull request is at another commit than the one its card showed"


def asked(t):
    """The person's Accept (commands._merge_now, before anything can wait). Nothing held: the commit it was given for
    is accepted at once, as before. A commit its card showed held: accepted only once GitHub is seen still at it
    (settle), never another one on its word."""
    held = (t.get("vision_held") or {}).get("head")
    t.pop("vision_fetch", None)
    if held:
        t["vision_asked"] = held
    else:
        accepted(t)


def settle(s, t, v):
    """An Accept asked for a held commit (asked), once GitHub's view (v) is read: GitHub still at it, it is accepted
    and its merge pinned to it (pin). At another commit, nothing is accepted: that commit is judged again and parked
    for the person, the card saying why (a new vision change, or MOVED). -> the wait's words, or None."""
    want = t.pop("vision_asked", None)
    if not want:
        return None
    head = (v or {}).get("headRefOid")
    if v and v.get("state") == "MERGED":
        return None
    if head == want:
        accepted(t, want)
        return None
    t.pop("vision_held", None)
    held = merge_hold(s, t, head) if head else None
    if held and held != HELD:
        return held   # GitHub didn't say its base yet, or it is fetched first: tried again, nothing accepted
    if not held:
        t.pop("auto_merge", None)
        t["vision_held"] = {"head": head, "why": MOVED + "."}
        t["waits_why"] = MOVED + "."
    return HELD


def pin(t, v, accept=False):
    """The commit an Accept of a held push binds the merge to (commands._merge_now: in place of the commit Herdr pushed,
    merge_wait.pinned), or None. Only the very commit the card showed held, and only while GitHub still shows it (v);
    every other merge keeps upstream's pin to the commit pushed (merge_wait.head_waits). Its retries, checks still
    pending at the Accept, go by it too: the risk the person took is bound to it as well (review_risk.accepted)."""
    p, head = t.get("vision_pin"), (v or {}).get("headRefOid")
    if not p or head != p:
        return None
    if accept:
        from . import review_risk
        review_risk.accepted(t, p)
    return p


def card_words(t):
    """The card's why while it holds, else None."""
    return (t.get("vision_held") or {}).get("why")
