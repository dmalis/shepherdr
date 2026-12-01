"""Bringing back a schedule stopped with its space (dmalis/shepherdr#563; upstream issue 1636).

Archive and Remove stop a space's schedules (`auto pause --space <id> --all`: `space_paused`, kept apart from the
schedule's own pause) before they save the space's new state. Only Unarchive cleared it, by the old id, so a removed
space's schedules could never run again.

- `auto resume <id>` checks the schedule's space against the machine that serves Shepherdr now (space_check), for a
  schedule paused by hand too. Live: it clears `space_paused` and works out its next time; a pause by hand or after a
  provider stopped a run stays, and the answer says so. Archived, removed or unprovable ("Can't check the space"):
  refused with why, nothing saved. Resume starts no run.
- `auto edit <id> --space <id>` moves a schedule stopped with its space to another live space on its own machine (where
  its list is, so where its runs start): checked the same way, still stopped (Resume checks again), its old parent
  dropped. A space named for a machine ("vm/sp1") must name this machine in the serving machine's words, in the same
  read as the space's; one of another machine is refused before its prefix is taken off.
- Exact, not timed: a close of the space that isn't saved yet (space_close: the service says when Archive or Remove has
  written its state) holds Resume and a move there, and a close or reopen meanwhile (its count moved), any change to
  the schedule (an edit, a pause, a stop again: each stop leaves a new `space_pause_mark`) or a new serving machine
  refuses the save. The check reads another machine, so it runs outside the list's lock; the save runs under
  space_close's lock too, so a close counted after that save finds the schedule in its new state and stops it.
- A move's new space counts for its whole past (space_check's stopped_at 0, kept until Resume): after a move of the
  serving machine that may have kept an older list, only a space added since is known to be live.
- Work from before it stopped never comes back aimed elsewhere: a queued run waiting for another space refuses the
  resume until it is removed; the reasons a check, a fold or a gap held are dropped; and each recovery gets a new
  `space_back`, so a check asked before it (schedule_gate) can't start a run with its answer.
"""

import json
import secrets
import shlex

from .base import Fail
from .settings import bare
from . import space_check, space_close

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
    """--space for a schedule here -> (its bare id, the machine name it was given with or None). A bare id, or one named
    for this machine ("vm/sp1" in the serving machine's words, or "@<its herdr-core id>"; its own name only when the
    serving machine names no machine so); a space of another machine is refused (its runs start where its list is), and
    so is one whose machine can't be told now. A move checks the name again with the space (space_check's alias)."""
    v = str(value).strip()
    if "/" not in v:
        return v, None
    machine, rest = v.split("/", 1)
    if not machine or not rest or "/" in rest:
        raise Fail(f"{v} isn't a space id.")
    me = space_check.whoami()
    if machine == f"@{me['id']}":
        return rest, None
    try:
        named = space_check.named_here(machine, me["id"])
    except space_check.Unknown as e:
        raise Fail(f"Can't check the space {v}: {e}. Nothing was changed.")
    if named == me["id"] or (named is None and machine == me["name"]):
        return rest, machine
    raise Fail(f"{v} is a space of {machine}, which isn't this machine as far as it can tell. A schedule's runs start on "
               "the machine whose list holds it, so its space must be one of this machine's. Nothing was changed.")


def space_words(v, space):
    from .automations import quoted
    return quoted(v["name"]) if v.get("name") else str(space)


def refusal(s, a, v, space, doing):
    """Why a checked space can't take the schedule, and what to do."""
    title = _quoted(a)
    move = f"move it to a live space ({_cmd(s, a, 'edit', '--space', '<space id>')}), then resume it"
    if v["state"] == "unknown":
        then = ("try again once that machine answers" if not v.get("hint") else move if v["hint"] != "newer" else
                f"move it to a space added since then ({_cmd(s, a, 'edit', '--space', '<space id>')}), then resume it")
        return f"Can't check the space: {v['why']}. {title} stays stopped and nothing was changed; {then}."
    if v["state"] == "archived":
        return (f"{title} can't {doing}: the space {space_words(v, space)} is archived. Nothing was changed: unarchive "
                f"that space, or {move}.")
    return f"{title} can't {doing}: the space {space} was removed. Nothing was changed: {move}."


def _unsaved(a, space, doing):
    return (f"{_quoted(a)} can't {doing} yet: the space {space} is being archived or removed, and that isn't saved yet. "
            "Nothing was changed: try again in a moment. If it stopped part way, archive that space and unarchive it.")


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
    from . import provider_stop
    stop = provider_stop.words(a)  # dmalis/shepherdr#754: whose stop, since when
    if stop:
        return f"still {stop[0].lower()}{stop[1:]}"
    return "still paused by hand"


def _expired(s, a, now):
    """A one-off whose time has passed: words, else None."""
    from . import automations as au
    from . import provider_stop
    rule = a.get("every") or {}
    if rule.get("kind") == "once" and not a.get("on") and au.next_run(rule, now) is None:
        if provider_stop.of(a) and provider_stop.waiting(s, a):
            return None  # dmalis/shepherdr#754: Resume lets its waiting run go, and it schedules nothing more (spent)
        return (f"{_quoted(a)} was a one-off whose time has passed, so it stays paused: give it a new time "
                f"({_cmd(s, a, 'edit', '--when', shlex.quote('once <day> <time>'))}), then resume it. Nothing was changed.")
    return None


def _checked(s, a, space, doing, closes, **kw):
    """space_check's answer for `space`, or Fail: not live, or a close of it not saved yet (its archive or removal shown
    as soon as the serving machine's list has it)."""
    from . import automations as au
    v = space_check.check(space, au.now(), **kw)
    if v["state"] in ("archived", "removed") or (v["state"] == "unknown" and not closes["open"]):
        raise Fail(refusal(s, a, v, space, doing))
    if closes["open"]:
        raise Fail(_unsaved(a, space, doing))
    return v


def resume(args):
    """auto resume <id>: see the module's words."""
    from . import automations as au
    with au.open_store(args) as s:
        a = au.find_auto(s, args.id)
        aid, before, space, stopped = a["id"], snapshot(a), a.get("space"), bool(a.get("space_paused"))
        from . import provider_stop
        from .tick import stop_at_start
        pressed = provider_stop.acted_on(a)  # dmalis/shepherdr#754: the stop the person resumed it on, as they saw it
        stop_at_start(s, a)  # its runs' logs read first: a line no list noted renews the id (fail closed), refused below
        if provider_stop.acted_on(a) != pressed:
            from .launch_gate import Refused  # what it read is kept (save_store): the next Resume is on that stop
            raise Refused(f"{_quoted(a)} was stopped again just now ({provider_stop.words(a)}), so nothing was changed: look "
                          "at it again, then resume it.")
        before = snapshot(a)  # as it is once read
        from .launch_gate import person, point_to_resume
        if provider_stop.of(a) and not person(args):
            raise Fail(f"{provider_stop.words(a)}: only the person's own Resume lifts a provider's stop, so nothing was "
                       "changed. " + point_to_resume(_quoted(a)))
        why = _expired(s, a, au.now())
        if why:
            raise Fail(why)
        t, sp = _queued_elsewhere(s, a, space) if stopped else (None, None)
        if t:
            raise Fail(f"Its run {au.quoted(t['title'])} still waits to start in the space {sp}. Nothing was changed: remove "
                       f"that run ({au.own_path()} rm {s.ref(t)} --folder {shlex.quote(s.loc['folder'])}), then resume it.")
    closes = space_close.of(bare(space)) if stopped and space else None
    # outside the list's lock: it reads another machine (a stop or close meanwhile is seen below)
    if space:
        at = (a.get("space_pause_at") or 0) if stopped else None  # 0: stopped before stops were timed
        v = _checked(s, a, bare(space), "resume", closes or {"open": 0}, stopped_at=at)
    with space_close.held(), au.open_store(args) as s:
        a = _find(s, aid)
        if snapshot(a) != before or (closes is not None and space_close.of(bare(space)) != closes):
            raise Fail(f"{_quoted(a)} changed while its space was checked (an edit, a pause, or its space archived, removed "
                       "or stopped again), so nothing was changed: look at it again, then resume it.")
        if space:
            space_check.still(v["seen"])
        now = au.now()  # the clock its next time is worked out by
        why = _expired(s, a, now)
        if why:
            raise Fail(why)
        from .tick import stop_at_start
        # dmalis/shepherdr#754: its runs' logs read again after every check of its space, right before the stop is lifted:
        # a line newer than the press, logged at any point while it was checked, holds everything (fail closed)
        stop_at_start(s, a)
        if provider_stop.acted_on(a) not in (None, pressed):
            from .launch_gate import Refused  # kept (save_store), as above
            raise Refused(f"{_quoted(a)} was stopped again while its space was checked ({provider_stop.words(a)}), so "
                          "nothing was changed: look at it again, then resume it.")
        still = None
        if stopped:
            for k in ("space_paused", "space_pause_mark", "space_pause_at", *HELD):
                a.pop(k, None)
            a["space_back"] = mark()  # a check asked before this comes back with an answer for then (schedule_gate)
            if a.get("paused"):
                still = _pause_words(a)
        lifted = None
        if not still:
            from . import provider_stop
            lifted = provider_stop.words(a)  # dmalis/shepherdr#754: the person's Resume lifts its provider's stop
            if lifted and (a.get("every") or {}).get("kind") == "once" and au.next_run(a.get("every"), now) is None:
                a["spent"] = True  # its time passed: it leaves the list once its waiting run starts
            provider_stop.clear(a, now)
            a["paused"] = False
        a["next_run"] = au.next_run(a.get("every"), now)
        s.dirty = True
        place = f" in the space {space_words(v, bare(space))}" if stopped and space else ""
        msg = (f"{_quoted(a)} is back{place}, but it is {still}: resume it again to run it." if still
               else f"{_quoted(a)} resumed{place}: {au.trigger_words(a)}."
               + (f" {lifted}: that stop is lifted, so it starts runs again." if lifted else ""))
        for x in s.data.get("automations") or []:
            x["trigger"] = au.trigger_words(x)
        view = {**au.auto_view(s, a), "said": msg, **({"still_paused": still} if still else {})}
    au.ensure_scheduler(quiet=True)
    au.say(args, view, msg)


class Move:
    """auto edit <id> --space <id> for a schedule stopped with its space: the new space checked first (see the module)."""

    def __init__(self, args, alias=None):
        from . import automations as au
        self.before = None
        with au.open_store(args) as s:
            a = au.find_auto(s, args.id)
            if not a.get("space_paused") or bare(a.get("space") or "") == args.space:
                return
            before = snapshot(a)
        closes = space_close.of(args.space)
        # outside the list's lock, as resume's; its whole past counts (0)
        v = _checked(s, a, args.space, "move there", closes, stopped_at=0, alias=alias)
        self.before, self.closes, self.name, self.to, self.seen = before, closes, space_words(v, args.space), args.space, v["seen"]

    def hold(self):
        """Around the edit's store: space_close's lock, through its save (see the module)."""
        import contextlib
        return space_close.held() if self.before else contextlib.nullcontext()

    def check(self, a):
        """Inside the edit's store: the schedule, its new space's closes and the serving machine still as checked."""
        if not self.before:
            return
        if snapshot(a) != self.before or space_close.of(self.to) != self.closes:
            raise Fail(f"{_quoted(a)} changed while the space was checked (an edit, a pause, or a space archived, removed "
                       "or stopped again), so nothing was changed: look at it again, then move it.")
        space_check.still(self.seen)

    def done(self, s, a, args):
        """After its fields are set: the old space's parent goes, and the words say it is still stopped."""
        if not self.before:
            return ""
        from . import automations as au
        if not args.parent:
            a.pop("parent", None)
        # its new space counts for its whole past, as the move checked it (space_check's stopped_at)
        a["space_pause_at"] = 0
        return (f"\nIt moved to the space {self.name} and is still stopped: resume it to run it there "
                f"({_cmd(s, a, 'resume')}).")
