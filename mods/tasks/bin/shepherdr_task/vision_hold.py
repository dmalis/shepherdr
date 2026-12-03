"""Who may change a project's vision file (dmalis/shepherdr#616): a switch the tool enforces, not a rule in prose.

The Project vision plugin's setting "Changes to the vision file": tasks.vision_changes in the settings file,
Everywhere's or a repo's, and a task's own `--set vision_changes=<it>`.
- "accept" (Herdr's default, "Wait for my Accept"): a pull request whose change adds, changes, renames or removes the
  task's vision file never merges on its own, whatever Merge says. It waits as a risky change does (review_risk.py): its
  card says WHY, and the person's Accept merges it.
- "merge" ("Like any other change"): the vision file follows Merge, as any other file does.

Which file: the task's vision file as it was resolved at its start (vision.kept); none resolved, its project's now (layer 17:
a task's own vision value never moves it). The plugin off (Settings › Plugins), or the vision off for the project now:
nothing is held. A pull request's merge only: a merge here in the folder, with no pull request, follows Merge as before.

Bound to the exact head, as the risk hold is: judged on the commit being merged, at ready (policy) and again at the
one merge guard (merge_guard.pr_merge: merge_hold), from its merge base with the base commit GitHub diffs its pull
request against (pr_base), so a later push or a retarget that adds a vision change waits too. That commit is never
fetched with the task list held: the tick fetches it (fetch_owed) and the merge waits meanwhile. The file's path
matches in any letter case; a vision path that is, or passes through, a link holds (LINKED).

The person's Accept is for one exact pair, the head commit and base commit its card showed (vision_held, sent with
the click: offer): right before GitHub's merge call both are read again (merge_hold), and if either differs nothing
merges, the Accept isn't spent on the new pair, and that pair is judged again and shown on the card. A commit whose
change can't be read here holds too.

shepherdr-task can't tell the person's Accept from an agent's: the hold makes the change visible and waits for an Accept.
Merge "ask me first" tasks wait for the person anyway; their card stays as it was."""

import json
import os
import posixpath
import re

from .base import git

KEY, LABEL = "vision_changes", "Vision changes"
DEFAULT = "merge"   # #603: Prototype's, Shepherdr's default since 2026-12-03
VALUES = {"accept": "accept", "wait": "accept", "ask": "accept", "hold": "accept", "wait for my accept": "accept",
          "merge": "merge", "any": "merge", "follow": "merge", "like any other change": "merge"}
LINE = {"accept": "wait for the person's Accept: a pull request that changes {path} never merges on its own, whatever "
                  "Merge says",
        "merge": "like any other change: a change to {path} merges as Merge says"}
ASKS = {"merge": 0, "accept": 1}   # how much each asks of the developer: a task's own value never asks less (mode)
WHY = "Waits for your Accept: it changes the project's vision file"
UNREAD = "Waits for your Accept: Herdr couldn't read whether it changes the project's vision file"
LINKED = ("Waits for your Accept: the project's vision file is a link, or inside one, so Herdr can't read "
          "what its change does to it")
HELD = "Waits for your Accept: a change to the project's vision file holds a merge on its own"   # merge_waits' word
TOLD = " It won't merge on its own: it changes the project's vision file, so the person reads it and merges it from its card."


def value_of(v, loose=False):
    """A settings value as "accept" or "merge" (web/shared/vision.ts visionChangesOf reads the file the same way); None
    for anything else. loose: --set's other spellings too."""
    v = str(v).strip().lower() if isinstance(v, str) else ""
    return VALUES.get(v) if loose else v if v in LINE else None


def mode(s, t=None, space=None):
    """(value, by): tasks.vision_changes in its settings (its repo's, then Everywhere's, a preset's gate below them),
    else DEFAULT; the task's own --set vision_changes only asks more: its accept holds, its merge never loosens the
    settings' accept (layer 17, the gates hold on every path: a change to the vision file waits for the developer's
    own Accept whatever the task's settings say). by: "task", "repo", "machine", "all", a preset's id, or None for
    Herdr's default."""
    own = value_of(((t or {}).get("set") or {}).get(KEY))
    try:
        from .settings import by_layer, settings_for
        space = space or (t or {}).get("space")
        set_here = value_of((settings_for(s, space).get("tasks") or {}).get(KEY))
        # the layer that set it, a value set by hand that equals the default too (Settings keeps its source as well)
        got = (set_here or DEFAULT, by_layer(s, space, "tasks", KEY, set_here, object()) if set_here else None)
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        got = (DEFAULT, None)
    return got if not own or ASKS[got[0]] > ASKS[own] else (own, "task")


def watched(s, t):
    """The vision file this task's merges watch (a path inside its project), or None: the plugin off, or the vision
    off for its project now. The one it started with; layer 17 (the gates hold on every path): a task's own --set
    vision, off or another path, never moves it off the file its project's settings name, and a task with none kept
    (started with the plugin off, or before it) watches that file too, judged on its pull request's own diff."""
    from . import vision
    if not vision.on():
        return None
    t = t or {}
    own = (t.get("set") or {}).get(vision.KEY)
    now = vision.path_of(s, {**t, "set": {k: x for k, x in (t.get("set") or {}).items() if k != vision.KEY}})[0]
    if not now:
        return None   # the vision off for its project now: nothing is held, as Settings says
    v = vision.kept(t)
    if v:
        if own is not None and own != "":
            return now   # its own value (now, or kept at its start) is no way around the project's file
        return None if v.get("state") == "off" else v.get("path")
    # no path resolved at its start: the project's file now. Turned down (before layer 17): nothing watched, which let
    # such a task merge a change to the vision file past Wait for my Accept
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


OWED = "owed"            # changes(): its base commit on GitHub isn't here yet
LINK = "link"            # changes(): the vision path is, or passes through, a symlink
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
    # only a merge still waiting for it: a Ready task whose open pull request merges on its own or was asked to, not
    # archived. Any other task's reason (Done, closed here or on GitHub, back at work) is dropped here, before anything
    # is fetched
    waiting = []
    for t in s.data.get("tasks") or []:
        if not t.get("vision_fetch"):
            continue
        pr = t.get("pr") if isinstance(t.get("pr"), dict) else None
        if t.get("state") == "ready" and not t.get("archived") and pr and not pr.get("closed") \
                and not t.get("closed_unmerged") and (t.get("auto_merge") or t.get("merge_asked")):
            waiting.append(t["vision_fetch"])
        else:
            t.pop("vision_fetch")
            s.dirty = True
    owed = sorted({(f["name"], f["oid"]) for f in waiting if f.get("name") and f.get("oid")})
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
    # the path is, or passes through, a link at its base or its head: what its change does can't be read from the
    # path, so it holds (LINKED); one that can't be read all the way holds as unread
    for c in (mb, head):
        linked = _linked(folder, c, rel)
        if linked is None:
            return None
        if linked:
            return LINK
    # a rename is a delete and an add (--no-renames): the file's own path shows either way; a path inside the project,
    # read from its folder, never as a pattern, in any case (a case-insensitive disk takes vision.md for VISION.md)
    ok, out, _ = git(folder, "diff", "--no-renames", "--name-only", mb, head, "--", ":(icase,literal)" + _norm(rel))
    return bool(out.strip()) if ok else None


def _norm(rel):
    return posixpath.normpath(str(rel).replace(os.sep, "/"))


def _linked(folder, commit, rel):
    """Whether rel, or a folder on its way, is a symlink at commit (any letter case): True, False (none is, or the path
    isn't there), or None when it couldn't be read."""
    d = ""
    for name in _norm(rel).split("/"):
        ok, out, _ = git(folder, "ls-tree", "-z", commit, *(["--", d + "/"] if d else []))
        if not ok:
            return None
        here = [e.partition("\t") for e in out.split("\0") if e]
        here = [(meta, path) for meta, _, path in here if posixpath.basename(path).lower() == name.lower()]
        if any(meta.startswith("120000 ") for meta, _ in here):
            return True
        trees = [path for meta, path in here if meta.split(" ")[1:2] == ["tree"]]
        if not trees:
            return False
        d = trees[0]
    return False


def watching(s, t, head):
    """The vision file a merge on its own of head is judged for, or None: nothing watched, or Like any other change.
    Whether it changes the file is read only from the pull request's own diff (changes()), never from history: a
    head, base or folder that can't be read holds."""
    rel = watched(s, t)
    if not rel or not head or mode(s, t)[0] != "accept":
        return None
    return rel


SHA = re.compile(r"[0-9a-f]{40}")


def pr_base(t, call=None):
    """Its pull request on GitHub now: {head, name, oid}, its head commit and its base (a retargeted one's: the commit
    GitHub diffs it against), or None when GitHub couldn't say."""
    from . import github
    pr = t.get("pr") or {}
    if not pr.get("number") or not pr.get("repo"):
        return None
    ok, out, _ = (call or github.gh)("pr", "view", str(pr["number"]), "--repo", pr["repo"], "--json",
                                     "headRefOid,baseRefName,baseRefOid")
    try:
        v = json.loads(out) if ok else None
        head, name, oid = v.get("headRefOid"), v.get("baseRefName"), v.get("baseRefOid")
    except (ValueError, TypeError, AttributeError):
        return None
    if not all(isinstance(x, str) and SHA.fullmatch(x) for x in (head, oid)):
        return None
    # a branch name only to fetch it by (never one an option could be read from)
    ok_name = isinstance(name, str) and name and not name.startswith("-") and not re.search(r"[\s:^~?*\[\\]", name)
    return {"head": head, "name": name if ok_name else None, "oid": oid}


def pair(head, base):
    """The pair an Accept is for: a head commit and the base commit GitHub diffs it against."""
    return {"head": head, "base": (base or {}).get("oid") if isinstance(base, dict) else base}


def card_pair(head, base):
    """The pair the person's card showed, as its Accept sends it, or None."""
    ok = all(isinstance(x, str) and SHA.fullmatch(x) for x in (head, base))
    return {"head": head, "base": base} if ok else None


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
    return (LINKED if got == LINK else WHY if got else UNREAD) + "."


# ---- ready, the merge guard and Accept ---------------------------------------------------------------------------

def policy(s, t, merge):
    """The merge policy ready goes by: "ask" where Merge would merge on its own ("auto", "checks") and its head changes
    the vision file; else Merge's own. A merge the person already asked for (merge_asked, dequeued: an earlier Accept)
    is held too at a pair their Accept wasn't for. Keeps t["vision_held"] ({head, base, why}) while it holds."""
    would = merge in ("auto", "checks") or t.get("merge_asked") or t.get("dequeued")
    # a pull request's only: a merge here in the folder, with no pull request, follows Merge as before. Judged against
    # its base on GitHub; GitHub not saying it, nothing said here: the merge guard judges the merge itself (merge_hold)
    why, at = None, None
    if would and t.get("pr") and watching(s, t, t.get("head")):
        base = pr_base(t)
        at = pair(t.get("head"), base) if base else None
        why = judge(s, t, t.get("head"), base) if base and at != t.get("vision_for") else None
        if why and why.startswith("Couldn't reach"):
            why = None   # not here yet: the merge guard judges the merge itself, once it is
    if not why:
        t.pop("vision_held", None)
        return merge
    t["vision_held"] = {**at, "why": why}
    return "ask" if merge in ("auto", "checks") else merge


MOVED = "Waits for your Accept: its pull request is at another commit than the one its card showed"


def park(t, at, why):
    """Parked for the person (merge_gate.merge_waits): the card shows the pair this hold is for, and why."""
    t.pop("auto_merge", None)
    t.pop("vision_for", None)   # an Accept for another pair is never spent on this one
    t["vision_held"] = {**at, "why": why}
    t["waits_why"] = why
    return HELD


def merge_hold(s, t, head, accept=False, call=None):
    """Right before GitHub's merge call (merge_guard.pr_merge), and on a head pushed after ready (merge_gate._merge_now):
    the pull request's head and base are read again from GitHub, and a merge of head goes on only for the very pair
    the person's Accept was for (vision_for), or for a pair whose change leaves the vision file alone. Any other pair:
    nothing merges, it is judged again and its card shows it (its vision change, or MOVED where an Accept was for
    another pair). GitHub not saying, or its base not fetched here yet: tried again (merge_guard.checks_wait), nothing
    parked. s: its settings now; None: ready's word. accept: the Accept is already recorded (asked). -> the wait's
    words, or None."""
    if s is None:
        held = t.get("vision_held") or {}
        return park(t, pair(head, held.get("base")), held["why"]) if held.get("why") else None
    if not watching(s, t, head):
        t.pop("vision_fetch", None)   # nothing waits on its base any more
        t.pop("vision_held", None)
        return None
    now = pr_base(t, call)
    if not now:
        return f"Couldn't reach pull request #{(t.get('pr') or {}).get('number')} on GitHub."
    at = pair(now.get("head") or head, now)
    want = t.get("vision_for")
    if want == "now" and accept and at["head"] == head:
        want = t["vision_for"] = at   # Merge "ask me first": the person's Accept reaching its merge is for this pair
    if want == at and at["head"] == head:
        t.pop("vision_held", None)
        t.pop("vision_fetch", None)
        return None   # the very pair the person accepted
    why = judge(s, t, at["head"], now)
    if why and why.startswith("Couldn't reach"):
        return why   # its base commit is fetched first (fetch_owed): tried again; the hold and the Accept kept as they were
    if not why and isinstance(want, dict):
        why = MOVED + "."   # an Accept for another pair: nothing merges on it
    if not why and want in ("now", "checked") and at["head"] == head:
        t["vision_for"] = at   # a retry: an earlier Accept is bound only once this pair's diff was checked
    if not why:
        t.pop("vision_held", None)
        return None   # (a head GitHub moved off: --match-head-commit refuses the merge itself)
    return park(t, at, why)


def by_person(args=None):
    """The caller is the person (their own shell, Shepherdr's app), as dmalis/shepherdr#617 tells their calls apart
    (overrides.kind): never an agent's terminal, nor an agent's accept sent to another machine or as a job
    (--by-agent, cli.main)."""
    if getattr(args, "by_agent", False):
        return False
    from .launch import caller_labels
    from .overrides import kind
    return kind(caller_labels()) == "person"


AGENT = "Only the person's own Accept merges a change to the project's vision file: nothing accepted from an agent's terminal."


def refused(s, t, args):
    """merge_gate.cmd_accept, before anything is accepted: an Accept of a pull request that changes the vision file, held
    or not, in any Merge mode, is the person's own, and a vision hold's only for the pair its card shows now (--head
    and --base, as every Accept of theirs sends them). -> the words, or None. An agent's Accept let through (nothing
    changes the file now) is marked (vision_agent), so its merge binds no pair unchecked (asked, merge_hold)."""
    person = by_person(args)
    t.pop("vision_agent", None)
    held = t.get("vision_held")
    if not held or not watching(s, t, held.get("head")):
        if person or not t.get("pr") or not watching(s, t, t.get("head") or "-"):
            return None
        now = pr_base(t)
        head = (now or {}).get("head") or t.get("head")
        if not head or not watching(s, t, head):
            return None
        why = judge(s, t, head, now) if now else f"Couldn't reach pull request #{(t.get('pr') or {}).get('number')} on GitHub."
        if why:
            return f"{why} {AGENT}"
        t["vision_agent"] = True
        return None
    if not person:
        return f"{held.get('why') or WHY + '.'} {AGENT}"
    if card_pair(getattr(args, "head", None), getattr(args, "base", None)) != pair(held.get("head"), held.get("base")):
        h, b = str(held.get("head") or "")[:7], str(held.get("base") or "")[:7]
        return (f"It waits for the Accept of the pair its card shows now, commit {h} against base {b} "
                f"(--head {held.get('head')} --base {held.get('base')}): nothing accepted.")
    return None


def offer(t, head=None, base=None):
    """The pair the person's card showed, sent with their Accept (merge_gate.cmd_accept, before the merge): asked() takes
    it."""
    at = card_pair(head, base)
    if at:
        t["vision_card"] = at
    else:
        t.pop("vision_card", None)


def asked(s, t):
    """The person's Accept (merge_gate._merge_now, before anything can wait): it is for one exact pair, the one its card
    sent (offer()) when that is the pair held now; without it, or for another pair, nothing is accepted. Nothing held:
    Merge "ask me first" accepts the pair GitHub shows at its merge, once that pair's diff is checked (merge_hold); a
    merge on its own accepts nothing here, so a vision change GitHub shows later holds and its card shows it."""
    card = t.pop("vision_card", None)
    agent = t.pop("vision_agent", False)
    held = t.get("vision_held")
    if held:
        if card and card == pair(held.get("head"), held.get("base")):
            t["vision_for"] = card
        else:
            t.pop("vision_for", None)
        return
    try:
        from .settings import merge_policy
        own = merge_policy(s, t) in ("auto", "checks")
    except Exception:  # noqa: BLE001: unread, as a merge on its own: nothing accepted
        own = True
    if own:
        t.pop("vision_for", None)
    else:
        t["vision_for"] = "checked" if agent else "now"   # an agent's: bound only once its pair's diff is checked


def settle(s, t, v):
    """An Accept for a pair (vision_for), once GitHub's view (v) is read: GitHub at another head, nothing merges and
    nothing reaches its worker; that head is judged again with its base (merge_hold) and parked for the person, its
    card showing it, or tried again while its base is fetched. -> the wait's words, or None."""
    want = t.get("vision_for")
    if not isinstance(want, dict) or not v or v.get("state") in ("MERGED", "CLOSED"):
        return None
    head = v.get("headRefOid")
    if not head or head == want.get("head"):
        return None   # its base is read again at the merge itself (merge_guard.pr_merge: merge_hold)
    return merge_hold(s, t, head)


def pin(t, v, accept=False):
    """The commit an Accept's pair binds the merge to (merge_gate._merge_now: in place of the commit Herdr pushed,
    merge_wait.pinned), or None: its head, only while GitHub still shows it (v); every other merge keeps upstream's
    pin to the commit pushed (merge_wait.head_waits). Its base is checked at the merge itself (merge_hold). Its
    retries, checks still pending at the Accept, go by it too: the risk the person took is bound to it as well
    (review_risk.accepted)."""
    want = t.get("vision_for")
    p, head = (want.get("head") if isinstance(want, dict) else None), (v or {}).get("headRefOid")
    if not p or head != p:
        return None
    if accept:
        from . import review_risk
        review_risk.accepted(t, p)
    return p


def card_words(t):
    """The card's why while it holds, else None."""
    return (t.get("vision_held") or {}).get("why")
