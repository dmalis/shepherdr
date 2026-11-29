"""dmalis/shepherdr "One heads-up per main move" (#533): a Working task whose branch now collides with its base hears it
once per collision, naming the base's newest commit, at its agent's next turn end.

SHEP-320's heads-up was typed at once, mid-turn, and marked by the base's newest commit: a later merge that left the
collision as it was (another task's, touching other files) typed the same words again, both naming the older merge.
Now a move only marks the task (`heads_up`, kept on it); the notice is built and sent when its agent rests, from the
base as it is then, so moves meanwhile leave one notice naming the newest commit. It is marked by what collides (the
files and the base's commits there): a later move that changes neither says nothing new. A task that rebased meanwhile
(no collision left) or left Working (ready and its pull request's news say the rest) is told nothing.

Words only, typed at a turn end like every other news to an agent: nothing here drives the agent's own interface.
"""
from .base import now
from .github import collision, collision_words
from .ghnews import resting


def mark(c):
    """What a collision is told by: the files and the base's commits there, never the base's newest commit."""
    return ",".join(sha for sha, _ in c["commits"]) + ":" + ",".join(c["files"])


def words(s, t, c):
    newest = c.get("newest") or c["sha"][:7]
    return (f"Heads-up from Herdr: {c['base']} moved on to {newest}, and now conflicts with your branch {t.get('branch')}"
            + (f" ({', '.join(c['by'][:3])} merged)" if c["by"] else "") + f". {collision_words(c, s, t)} Rebase before you "
            "say ready (ready refuses a branch that conflicts with its base).")


def heads_up(s, t, report):
    """A move of its base (finish() marked it base_moved) keeps a heads-up for a Working task whose committed work now
    collides with the base's newest; it is said once its agent rests (none is started for it)."""
    moved = t.pop("base_moved", None)
    if moved:
        s.dirty = True
    if t["state"] != "running" or t.get("mode") != "worktree":
        if t.pop("heads_up", None):
            s.dirty = True
        return
    if moved:
        c = collision(s, t, fetch=True)
        if c and mark(c) != t.get("collides"):
            t["heads_up"], s.dirty = now(), True
        elif t.pop("heads_up", None):
            s.dirty = True
    if not t.get("heads_up"):
        return
    k = resting(s, t)
    if not k:
        return  # mid-turn or asking: kept for its turn end
    c = collision(s, t)  # the base as last fetched, the branch as it is now
    if not c or mark(c) == t.get("collides"):
        t.pop("heads_up", None)  # rebased meanwhile, or already told
        s.dirty = True
        return
    from .news import send_or_hold
    if send_or_hold(k["address"], words(s, t, c)) in ("sent", "held"):  # else kept: tried again at the next tick
        t.pop("heads_up", None)
        t["collides"], s.dirty = mark(c), True
        report.setdefault("collides", []).append(s.ref(t))
