"""Bringing back a schedule stopped with its space (dmalis/shepherdr#563; upstream issue 1636).

Archive and Remove stop a space's schedules (`auto pause --space <id> --all`: `space_paused`, kept apart from the
schedule's own pause). Only Unarchive cleared it, by the old id, so a removed space's schedules could never run again.

- `auto resume <id>` checks the schedule's space against the machine that serves Shepherdr now (space_check), for a
  schedule paused by hand too. Live: it clears `space_paused` and works out its next time; a pause by hand or after a
  provider stopped a run stays, and the answer says so. Archived, removed or unprovable ("Can't check the space"):
  refused with why, nothing saved. Resume starts no run.
- `auto edit <id> --space <id>` moves a schedule stopped with its space to another live space on its own machine (where
  its list is, so where its runs start): checked the same way, still stopped (Resume checks again), its old parent
  dropped. A space named for another machine is refused before its prefix is taken off.
- The check reads another machine, so it runs outside the list's lock. The schedule is read again before the save and
  refused if it changed meanwhile (an edit, a pause, its space stopped again: each such stop leaves a new
  `space_pause_mark`). After a resume, the space is checked once more; if that no longer holds, the schedule is
  stopped again as it was.
- Work from before it stopped never comes back aimed elsewhere: a queued run waiting for another space refuses the
  resume until it is removed, and the reasons a check, a fold or a gap held (schedule_gate) are dropped, so a check
  still running settles to nothing.
"""

import json
import secrets
import shlex

from .base import Fail
from .settings import bare
from . import space_check

HELD = ("checking", "retry", "folded", "spaced")  # schedule_gate's kept reasons
WATCHED = ("space", "space_paused", "space_pause_mark", "paused", "every", "on", "parent")


def mark():
    """A new mark for each time a space's schedules are stopped (auto pause --space --all), even ones stopped already."""
    return secrets.token_hex(6)


def snapshot(a):
    return json.dumps({**{k: a.get(k) for k in WATCHED}, "error": (a.get("last_error") or {}).get("kind")}, sort_keys=True)


def _cmd(s, a, *rest):
    from .automations import auto_ref
    from .launch import own_path
    return " ".join([shlex.quote(own_path()), "auto", *rest[:1], auto_ref(s, a), *rest[1:], "--folder", shlex.quote(s.loc["folder"])])


def own_space(value):
    """--space for a schedule here: a bare id, or one named for this machine ("vm/sp1" in the serving machine's words,
    this machine's own name, or "@<its herdr-core id>"); a space of another machine is refused (its runs start where
    its list is)."""
    v = str(value).strip()
    if "/" not in v:
        return v
    machine, rest = v.split("/", 1)
    if not machine or not rest or "/" in rest:
        raise Fail(f"{v} isn't a space id.")
    me = space_check.whoami()
    if machine in (me["name"], f"@{me['id']}") or space_check.named_here(machine, me["id"]) == me["id"]:
        return rest
    raise Fail(f"{v} is a space of {machine}, which isn't this machine as far as it can tell. A schedule's runs start on "
               "the machine whose list holds it, so its space must be one of this machine's. Nothing was changed.")


def space_words(v, space):
    from .automations import quoted
    return quoted(v["name"]) if v.get("name") else str(space)


def refusal(s, a, v, space, doing):
    """Why a checked space can't take the schedule, and what to do."""
    title = _quoted(a)
    if v["state"] == "unknown":
        return (f"Can't check the space: {v['why']}. {title} stays stopped and nothing was changed; try again once that "
                "machine answers.")
    move = f"move it to a live space ({_cmd(s, a, 'edit', '--space', '<space id>')}), then resume it"
    if v["state"] == "archived":
        return (f"{title} can't {doing}: the space {space_words(v, space)} is archived. Nothing was changed: unarchive "
                f"that space, or {move}.")
    return f"{title} can't {doing}: the space {space} was removed. Nothing was changed: {move}."


def _quoted(a):
    from .automations import quoted
    return quoted(a["title"])


def _find(s, aid):
    a = next((x for x in s.data.get("automations") or [] if x.get("id") == aid), None)
    if not a:
        raise Fail("That schedule was removed meanwhile. Nothing was changed.")
    return a


def _queued_elsewhere(s, a, space):
    for t in s.data.get("tasks") or []:
        if t.get("automation") == a["id"] and t.get("state") == "queued":
            sp = (t.get("queue") or {}).get("space") or t.get("space")
            if bare(sp or "") != bare(space or ""):
                return t, sp
    return None, None


def _pause_words(a):
    if (a.get("last_error") or {}).get("kind") == "provider":
        return "still paused after the provider stopped a run"
    return "still paused by hand"


def resume(args):
    """auto resume <id>: see the module's words."""
    from . import automations as au
    with au.open_store(args) as s:
        a = au.find_auto(s, args.id)
        aid, before, space, stopped = a["id"], snapshot(a), a.get("space"), bool(a.get("space_paused"))
        rule = a.get("every") or {}
        if rule.get("kind") == "once" and not a.get("on") and au.next_run(rule, au.now()) is None:
            raise Fail(f"{_quoted(a)} was a one-off whose time has passed, so it stays paused: give it a new time "
                       f"({_cmd(s, a, 'edit', '--when', shlex.quote('once <day> <time>'))}), then resume it. Nothing was changed.")
        t, sp = _queued_elsewhere(s, a, space) if stopped else (None, None)
        if t:
            raise Fail(f"Its run {au.quoted(t['title'])} still waits to start in the space {sp}. Nothing was changed: remove "
                       f"that run ({au.own_path()} rm {s.ref(t)} --folder {shlex.quote(s.loc['folder'])}), then resume it.")
    # outside the list's lock: it reads another machine (a stop meanwhile is seen by snapshot below)
    doing = "resume"
    if space:
        v = space_check.check(bare(space), au.now())
        if v["state"] != "live":
            raise Fail(refusal(s, a, v, bare(space), doing))
    with au.open_store(args) as s:
        a = _find(s, aid)
        if snapshot(a) != before:
            raise Fail(f"{_quoted(a)} changed while its space was checked (an edit, a pause, or its space stopped again), so "
                       "nothing was changed: look at it again, then resume it.")
        old = {k: a.get(k) for k in ("space_paused", "space_pause_mark", "next_run", "paused", *HELD)}
        still = None
        if stopped:
            a.pop("space_paused", None)
            a.pop("space_pause_mark", None)
            for k in HELD:
                a.pop(k, None)
            if a.get("paused"):
                still = _pause_words(a)
        if not still:
            a["paused"] = False
        a["next_run"] = au.next_run(a.get("every"), au.now())
        s.dirty = True
        place = f" in the space {space_words(v, bare(space))}" if stopped and space else ""
        msg = (f"{_quoted(a)} is back{place}, but it is {still}: resume it again to run it." if still
               else f"{_quoted(a)} resumed{place}: {au.trigger_words(a)}.")
        after = snapshot(a)
        for x in s.data.get("automations") or []:
            x["trigger"] = au.trigger_words(x)
        view = {**au.auto_view(s, a), "said": msg, **({"still_paused": still} if still else {})}
    if stopped and space:
        again = space_check.check(bare(space), au.now())
        if again["state"] != "live":
            with au.open_store(args) as s:
                a = _find(s, aid)
                if snapshot(a) == after:
                    for k, x in old.items():
                        if x is None:
                            a.pop(k, None)
                        else:
                            a[k] = x
                    s.dirty = True
                words = refusal(s, a, again, bare(space), doing)
            # raised outside the list: a Store left by an error saves nothing
            raise Fail(f"Its space changed while it resumed, so it is stopped again. {words}")
    au.ensure_scheduler(quiet=True)
    au.say(args, view, msg)


class Move:
    """auto edit <id> --space <id> for a schedule stopped with its space: the new space checked first (see the module)."""

    def __init__(self, args):
        from . import automations as au
        self.before = None
        with au.open_store(args) as s:
            a = au.find_auto(s, args.id)
            if not a.get("space_paused") or bare(a.get("space") or "") == args.space:
                return
            before = snapshot(a)
        v = space_check.check(args.space, au.now())  # outside the list's lock, as resume's
        if v["state"] != "live":
            raise Fail(refusal(s, a, v, args.space, "move there"))
        self.before, self.name = before, space_words(v, args.space)

    def check(self, a):
        """Inside the edit's store: still as it was when the space was checked."""
        if self.before and snapshot(a) != self.before:
            raise Fail(f"{_quoted(a)} changed while the space was checked (an edit, a pause, or its space stopped again), "
                       "so nothing was changed: look at it again, then move it.")

    def done(self, s, a, args):
        """After its fields are set: the old space's parent goes, and the words say it is still stopped."""
        if not self.before:
            return ""
        if not args.parent:
            a.pop("parent", None)
        return (f"\nIt moved to the space {self.name} and is still stopped: resume it to run it there "
                f"({_cmd(s, a, 'resume')}).")
