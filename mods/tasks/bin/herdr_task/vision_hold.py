"""Who may change a project's vision file (dmalis/shepherdr#616): a switch the tool enforces, not a rule in prose.

The Project vision plugin's setting "Changes to the vision file": tasks.vision_changes in the settings file,
Everywhere's or a repo's, and a task's own `--set vision_changes=<it>`.
- "accept" (Herdr's default, "Wait for my Accept"): a pull request whose change adds, changes, renames or removes the
  task's vision file never merges on its own, whatever Merge says. It waits as a risky change does (review_risk.py): its
  card says WHY, and the person's Accept merges it.
- "merge" ("Like any other change"): the vision file follows Merge, as any other file does.

Which file: the task's vision file as it was resolved at its start (vision.kept), else its project's now
(vision.path_of). The plugin off (Settings › Plugins), or the vision off for the project or the task now: nothing is
held. A pull request's merge only: a merge here in the folder, with no pull request, follows Merge as before.

Bound to the exact head, as the risk hold is: judged on the commit being merged, at ready (policy) and again at the
one merge guard (merge_guard.pr_merge: merge_hold), from its merge base with its base branch, so a later push that adds a
vision change waits too. The person's Accept merges the commit it accepted (and Herdr's own restack of it,
commands.moved_reviewed), never a later one. A commit whose change can't be read here holds too.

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
    off for its project or for it. The one it started with, else its project's now."""
    from . import vision
    if not vision.on():
        return None
    now = vision.path_of(s, t)[0]
    if not now:
        return None   # the vision off for its project (or for it) now: nothing is held, as Settings says
    v = vision.kept(t)
    if v:
        return None if v.get("state") == "off" else v.get("path")
    return now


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


def changes(s, t, head, rel, base=None):
    """Whether head's change against its base (GitHub's files changed: from their merge base) adds, changes, renames
    or removes rel. base: its pull request's base on GitHub ({name, oid}: the very commit GitHub diffs against, a
    retargeted one's too), fetched here when this repo doesn't have it yet; None: the task's base branch here. None:
    it couldn't be read here (the commit, or its base, isn't here)."""
    folder = (getattr(s, "loc", None) or {}).get("folder")
    if not folder or not os.path.isdir(folder) or not head:
        return None
    if base:
        oid, name = base.get("oid"), base.get("name")
        if not _have(folder, oid) and name:
            from .github import remote_of
            remote = remote_of(folder)
            git(folder, "fetch", "-q", "--no-tags", remote, f"+refs/heads/{name}:refs/remotes/{remote}/{name}")
        if not _have(folder, oid):
            return None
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


def watching(s, t, head):
    """The vision file a merge on its own of head is judged for, or None: nothing watched, Like any other change, or
    a head the person's Accept covers."""
    rel = watched(s, t)
    if not rel or not head or mode(s, t)[0] != "accept" or head in accepted_heads(t):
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
    else:
        base = pr_base(t, call)
        if not base:
            return f"Couldn't reach pull request #{(t.get('pr') or {}).get('number')} on GitHub."
        why = judge(s, t, head, base)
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
    is accepted too: one GitHub showed after ready (a push Herdr didn't make) merges once ready pushes it, never asked
    for again; the push itself stays upstream's to pin (merge_wait.head_waits)."""
    held = (t.pop("vision_held", None) or {}).get("head")
    heads = [h for h in dict.fromkeys((head or t.get("head"), held)) if isinstance(h, str) and h]
    if heads:
        t["vision_accepted"] = heads


def card_words(t):
    """The card's why while it holds, else None."""
    return (t.get("vision_held") or {}).get("why")
