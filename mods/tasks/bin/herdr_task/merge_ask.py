"""Who merges a task that waits for the person (dmalis/shepherdr#274).

- **An agent's accept or merge** (the Assistant, a worker, anything in a herdr-core terminal, told apart by its process
  family: caller.py) on a task that waits for the person is refused, and turned into a request on the task's card:
  "Merge <task>? Shepherdr asked." with Merge (the person's own Accept) and Not now. A task waits for the person when
  it has something to merge and doesn't merge by its own Merge setting: "ask me first", or held for a risky change, a
  vision-file change or missing proof (each takes auto_merge away at ready). Merges by the task's Merge setting, and an
  accept of a task with nothing to merge (the person's call: agents may mark those done), are unchanged.
- **The receipt:** who merged a task, by which way, when and which commit, kept on it once it merges (`receipt`), shown
  on its card and in herdr-task show. The way is the app (Shepherdr's service ran it: --via app), the person's own
  terminal (no herdr-core terminal), the Assistant or another agent, its Merge setting (the tick, ready), or GitHub (it
  merged there with no ask from Shepherdr).

Nothing here reads a screen or types into an agent: it writes the task list (AGENTS.md "Nothing that risks a ban")."""

import secrets

from .base import now


def by_person(args):
    from .vision_hold import by_person as person
    return person(args)


def who(args):
    """(by, via) of this accept or merge: ("person", "app" | "terminal"), ("assistant", "chat") or ("agent", "agent")."""
    if by_person(args):
        return "person", "app" if getattr(args, "via", None) == "app" else "terminal"
    from .launch import caller_labels
    from .overrides import kind
    try:
        k = kind(caller_labels())
    except Exception:
        k = "agent"
    return ("assistant" if k == "assistant" else "agent"), "chat" if k == "assistant" else "agent"


def waits(s, t):
    """Whether task t waits for the person's Accept to merge: something to merge, and no merge of its own."""
    if t.get("mode") != "worktree" or not t.get("worktree") or t.get("nothing_to_merge"):
        return False
    if t.get("state") == "ready":
        # set to merge by itself, but stopped on something (its checks never started, a failed merge, a conflict): an
        # Accept now would merge past it, the person's call (the tick keeps auto_merge while it waits)
        return not t.get("auto_merge") or bool(t.get("attention"))
    from .settings import merge_policy
    return merge_policy(s, t) not in ("auto", "checks")


def guard(s, t, args, how):
    """commands.cmd_accept and cmd_merge, before anything merges: an agent's call on a task that waits for the person
    becomes its card's request (saved), returned as overrides.Asked to raise; one on a task not Ready yet a plain Fail
    (no request it can't act on); else None. how: "accept" or "merge"."""
    if by_person(args):
        t.pop("merge_ask", None)
        return None
    if not waits(s, t):
        return None
    from .base import Fail
    if t.get("state") != "ready":
        # not handed in yet: no request the person can't act on; its Ready card is where they merge it
        return Fail(f"{s.name(t)} waits for the person to merge it, and it isn't Ready: nothing was merged. Hand it in "
                    "with `herdr-task ready`; the person merges it from its Ready card.")
    from .launch import caller_labels
    from .overrides import Asked, asker
    try:
        labels = caller_labels()
    except Exception:
        labels = {}
    # --by-agent from Shepherdr's service (an agent's call through the app's API) has no terminal to name
    by = asker(labels) if asker(labels) != "the person" else "an agent"
    t["merge_ask"] = {"id": secrets.token_hex(6), "by": by, "how": how, "at": now()}
    s.dirty = True
    return Asked(f"{s.name(t)} waits for the person to merge it: nothing was merged. Its card now asks them \"Merge it? "
                 "Shepherdr asked.\", and it merges when they say yes. Don't ask again; tell them it's on its card.")


def answer(s, t, rid, yes):
    """overrides.cmd_override for a merge request's Not now (--no): dropped, nothing merged. -> words, or None when rid
    isn't its merge request."""
    from .base import Fail
    r = t.get("merge_ask")
    if not isinstance(r, dict) or r.get("id") != rid:
        return None
    if yes:
        raise Fail(f"{s.name(t)}: say yes to a merge with its Accept (Mark as done), not here. Nothing was changed.")
    t.pop("merge_ask", None)
    s.dirty = True
    return f"{s.name(t)}: not merged now; it stays in Ready for your Accept."


def asked_by(t, args):
    """What cmd_accept and cmd_merge keep for the receipt before the merge starts (it may finish later, in the tick)."""
    by, via = who(args)
    t["merge_by"] = {"by": by, "via": via, "at": now()}
    t.pop("merge_ask", None)


def outside(t):
    """An accept that found the work already merged (on GitHub, or already in its base): not the asker's merge."""
    t["merge_by"] = {"by": "github", "via": "github", "at": now()}


def record(t):
    """github.finish, on a merged task, after the commit that landed is known (after_merge.note_merged): the receipt,
    once. Who asked (merge_by), else its Merge setting (auto_merge), else GitHub; the commit merged, else its head."""
    if t.get("receipt"):
        return
    asked = t.pop("merge_by", None)
    if isinstance(asked, dict) and asked.get("by"):
        by, via = asked["by"], asked.get("via") or "terminal"
    elif t.get("auto_merge"):
        by, via = "setting", "setting"
    else:
        by, via = "github", "github"
    commit = t.get("merged_head") or t.get("head") or None
    t["receipt"] = {"by": by, "via": via, "at": now(), **({"commit": str(commit)[:40]} if commit else {})}
    t.pop("merge_ask", None)


def words(r):
    """The receipt in herdr-task show's words."""
    if not isinstance(r, dict):
        return ""
    who_ = {("person", "app"): "you, in the app", ("person", "terminal"): "you, from your terminal",
            ("assistant", "chat"): "the Assistant", ("agent", "agent"): "an agent",
            ("setting", "setting"): "its Merge setting", ("github", "github"): "GitHub, outside Shepherdr"}
    return f"Merged by {who_.get((r.get('by'), r.get('via')), 'unknown')}" + \
        (f" at {r['commit'][:7]}" if r.get("commit") else "")
