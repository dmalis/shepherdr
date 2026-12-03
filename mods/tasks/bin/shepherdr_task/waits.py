"""Why a Ready task waits for the person, and when a task with nothing to merge needs no one at all.

A task whose branch has no commits beyond its base (a check that found its bug already fixed, research, an artifact
only) follows the Merge setting like any other: with On its own when checks pass (or an older Right away) it is done at
ready, no card, and its Assistant hears what it found (news.py's "done" line). With Ask me it waits for the person,
and its card says so. A task that worked in the folder itself always waits: its changes aren't apart from the
person's. Every Ready task that waits keeps one line, waits_why, that its card shows: what made it wait, and where that
setting comes from (shepherdr-task show's sources)."""

from .base import git
from .settings import setting_sources

# The Merge setting's names as Settings › Tasks › Merge shows them (web/shared/task-groups.ts, MERGE_CHOICES; "auto" is
# no longer offered, and its row says the older Right away is kept: MERGE_OLD_NOW).
MERGE_NAMES = {"decides": "Your Assistant decides", "ask": "Ask the developer first", "checks": "On its own when checks pass",
               "auto": "Right away"}
# Names a card saved before may still say (renewed() reads them after MERGE_NAMES, so "On its own when checks pass" is
# never taken for the older "On its own"): before dmalis/shepherdr#730 slice 4, and before slice 2 for "auto".
OLD_NAMES = (("ask", "When I mark it as done"), ("checks", "When all checks pass"), ("auto", "On its own"),
             ("ask", "Ask me"))   # dmalis/shepherdr#882: Ask me is Ask the developer first
# Where a Merge value comes from (settings.setting_sources, or "task" for its own --set), as the card says it.
MERGE_FROM = {"task": "This task's Merge (set by its Assistant)", "repo": "Merge in this repo", "space": "Merge in this space",
              "machine": "Merge on this machine", "Everywhere": "Merge Everywhere", "default": "Merge"}


def merge_source(s, t):
    """Where this task's Merge comes from: "task", "repo", "space", "machine", "Everywhere" or "default"."""
    if "merge" in (t.get("set") or {}):
        return "task"
    return setting_sources(s, t.get("space")).get("tasks.merge", "default")


def left_files(wt):
    """New files left in its worktree that git doesn't ignore and nobody committed: closing the task deletes them
    (github.remove_worktree), so a task that left some is never closed on its own."""
    ok, out, _ = git(wt, "status", "--porcelain", "--untracked-files=all")
    return [line[3:] for line in out.splitlines() if line.startswith("?? ")] if ok else []


def closes_alone(t, policy):
    """A task in its own worktree with nothing to merge and nothing left uncommitted, and Merge says no one needs to
    look: done at ready."""
    return (bool(t.get("nothing_to_merge")) and t.get("mode") == "worktree" and not t.get("left_files")
            and policy in ("auto", "checks", "decides"))   # #882: nothing to merge is nothing for the Assistant to decide


def in_folder(t):
    return t.get("mode") != "worktree" or not t.get("worktree")


# Where the Merge rule that holds it comes from, said in a sentence (fork UI 15, dmalis/shepherdr#184): "in this repo,
# tasks merge only when you say so", never the setting's name and value.
MERGE_WHERE = {"repo": "in this repo", "space": "in this space", "machine": "on this machine",
               "Everywhere": "in every space", "default": "by default",
               "Prototype preset": "by the Prototype preset", "Live product preset": "by the Live product preset"}   # layer 17a


def waits_why(s, t, policy, by=None):
    """The one line its card shows on why it waits for the person: what waits on them for this card's own action (a
    merge, a close with nothing to merge, a close that deletes the files it left, a folder's work to mark as done),
    then why, in a sentence (fork UI 15, dmalis/shepherdr#184)."""
    if in_folder(t):
        return "Waits for you to mark it as done: it worked in the folder itself, not on a branch of its own."
    if t.get("nothing_to_merge") and t.get("left_files"):
        # what closing does before the names: the service keeps a line's first 200 characters (service/next.ts)
        names = ", ".join(t["left_files"][:3]) + (" and more" if len(t["left_files"]) > 3 else "")
        return f"Waits for you to close it: closing deletes the new files it left and didn't commit ({names})."
    close = bool(t.get("nothing_to_merge"))
    what = "Waits for you to close it" if close else "Waits for you to merge it"
    if policy != "ask":  # On its own or When all checks pass never hold it for the person: the action alone
        return what + "."
    from .landing import merge_decides
    from .settings import merge_value
    if merge_decides(s, t) and not close:
        # dmalis/shepherdr#882: Your Assistant decides: it waits for its checks, then its Assistant's decision, or the
        # hold it put it on
        from .landing import MERGE_UNBOUND, WAITING_FOR_CHECKS, checks_read, on_hold_line
        return on_hold_line(t) or (MERGE_UNBOUND if checks_read(t, t.get("head")) else WAITING_FOR_CHECKS) + "."
    if merge_value(s, t) == "decides" and not close:
        from .landing import SWITCHED   # handed in under another Merge, then switched: the developer's Accept
        return SWITCHED + "."
    by, verb = by or merge_source(s, t), "finish" if close else "merge"
    rule = (f"this task was set to {verb} only when you say so" if by == "task" else
            f"{MERGE_WHERE.get(by, 'here')}{'' if close else ','} tasks {verb} only when you say so")
    return f"{what}: " + ("it has nothing to merge, and " if close else "") + rule + "."


# The line a Ready card kept before fork UI 15: "Waits for you: Merge in this repo is When I mark it as done.", or
# "Waits for you: it worked in the folder itself…". The tick gives such a card the new line (renewed()).
OLD = "Waits for you: "


def renewed(s, t):
    """A Ready task's saved line in the old words, said again in the new ones, for the same Merge rule and source it
    named; else None."""
    old = t.get("waits_why") or ""
    if not old.startswith(OLD):
        return None
    by = next((k for k, v in MERGE_FROM.items() if old.startswith(f"{OLD}{v} is ")), None)
    policy = next((k for k, v in [*MERGE_NAMES.items(), *OLD_NAMES] if f" is {v}" in old), None)
    if policy is None:
        from .settings import merge_policy
        policy = merge_policy(s, t)
    return waits_why(s, t, policy, by)


def closed_words(s, t, policy):
    """What ready says to the agent of a task closed this way."""
    by = merge_source(s, t)
    return (f"{s.name(t)} is done: nothing to merge (no commits beyond its base), and {MERGE_FROM.get(by, 'Merge')} is "
            f"{MERGE_NAMES.get(policy, policy)}, so it closed without a card. Its summary goes to its Assistant. End your turn.")


def waits_now(s, t):
    """Why a Ready task kept no why line (it said ready before there was one) waits, when that is still true now:
    it works in the folder itself, or Merge is When I mark it as done and nothing else will merge it; else None."""
    from .settings import merge_policy
    if t.get("auto_merge") or t.get("merge_requested") or t.get("attention"):
        return None
    policy = merge_policy(s, t)
    # new files left uncommitted hold it whatever Merge says (closes_alone()): closing deletes them
    held = in_folder(t) or (t.get("nothing_to_merge") and t.get("left_files")) or policy == "ask"
    return waits_why(s, t, policy) if held else None
