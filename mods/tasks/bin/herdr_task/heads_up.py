"""dmalis/shepherdr "One heads-up per main move" (#533): a Working task whose branch now collides with its base hears it
once per collision, naming the base's newest commit, at its agent's next turn end.

SHEP-320's heads-up was typed at once, mid-turn, and marked by the base's newest commit: a later merge that left the
collision as it was (another task's, touching other files) typed the same words again, both naming the older merge.
Now a move only keeps a heads-up on the task (`heads_up`); it is built when its agent rests, from the base fetched
then, and goes through the idle-only news path (news_send, as pr_deliver): never into a turn, never into the held
queue, which can't replace what it holds. Moves meanwhile leave one notice, naming the newest commit. It is marked by
what collides (the files and the base's commits there): a later move that changes neither says nothing new. A task that
rebased meanwhile (no collision left) or left Working (ready and its pull request's news say the rest) is told nothing.

Words only, pasted at a turn end like every other news to an agent: nothing here drives the agent's own interface.
"""
import re

from .ask_closed import notice
from .base import git, now
from .github import collision, collision_words
from .ghnews import resting

OLD_MARK = re.compile(r"^([0-9a-f]{40}):")  # SHEP-320's mark: the base's newest commit, then the files


def mark(c):
    """What a collision is told by: the files and the base's commits there, never the base's newest commit."""
    return ",".join(sha for sha, _ in c["commits"]) + ":" + ",".join(c["files"])


def told(s, t, c):
    """Its agent already heard of this collision. A mark from before #533 (the base's newest commit then, and the
    files): the same files, and every base commit there was already in that commit."""
    was = t.get("collides") or ""
    if was == mark(c):
        return True
    old = OLD_MARK.match(was)
    return bool(old) and was[41:] == ",".join(c["files"]) and all(
        git(s.loc["folder"], "merge-base", "--is-ancestor", sha, old.group(1))[0] for sha, _ in c["commits"])


@notice  # dmalis/shepherdr#639: Herdr's own words, never someone writing to an open ask
def words(s, t, c):
    newest = c.get("newest") or c["sha"][:7]
    return (f"Heads-up from Herdr: {c['base']} moved on to {newest}, and now conflicts with your branch {t.get('branch')}"
            + (f" ({', '.join(c['by'][:3])} merged)" if c["by"] else "") + f". {collision_words(c, s, t)} Rebase before you "
            "say ready (ready refuses a branch that conflicts with its base).")


def heads_up(s, t, report):
    """A move of its base (finish() marked it base_moved) keeps a heads-up for a Working task; once its agent rests, it
    is told if its committed work collides with the base's newest and it wasn't told of that collision (none is started
    for it)."""
    if t.pop("base_moved", None):
        t["heads_up"], s.dirty = {"at": now()}, True
    if not t.get("heads_up"):
        return
    if t["state"] != "running" or t.get("mode") != "worktree":
        t.pop("heads_up", None)
        s.dirty = True
        return
    k = resting(s, t)
    if not k:
        return  # mid-turn or asking: kept for its turn end
    c = collision(s, t, fetch=True)  # the base fetched at each try, so it names the newest; the branch as it is now
    if not c or told(s, t, c):
        t.pop("heads_up", None)  # clean (it rebased meanwhile), or already told
        s.dirty = True
        return
    from .news import news_send
    if news_send(k["address"], words(s, t, c)):  # else kept: tried again at the next tick
        t.pop("heads_up", None)
        t["collides"], s.dirty = mark(c), True
        report.setdefault("collides", []).append(s.ref(t))
