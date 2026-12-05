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
import os
import secrets
import shlex

from .base import Fail
from .settings import bare
from . import space_check, space_close
from . import provider_stop, schedule_pause, automations as au
from .automations import quoted
from .tick import stop_at_start
from .launch_gate import Refused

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
    stop = provider_stop.words(a)  # dmalis/shepherdr#754: whose stop, since when
    if stop:
        return f"still {stop[0].lower()}{stop[1:]}"
    return "still paused by hand"


def _expired(s, a, now):
    """A one-off whose time has passed: words, else None."""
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
    v = space_check.check(space, au.now(), **kw)
    if v["state"] in ("archived", "removed") or (v["state"] == "unknown" and not closes["open"]):
        raise Fail(refusal(s, a, v, space, doing))
    if closes["open"]:
        raise Fail(_unsaved(a, space, doing))
    return v


def resume(args):
    """auto resume <id>: see the module's words."""
    with au.open_store(args) as s:
        a = au.find_auto(s, args.id)
        aid, before, space, stopped = a["id"], snapshot(a), a.get("space"), bool(a.get("space_paused"))
        pressed = provider_stop.acted_on(a)  # dmalis/shepherdr#754: the stop the person resumed it on, as they saw it
        stop_at_start(s, a)  # its runs' logs read first: a line no list noted renews the id (fail closed), refused below
        if provider_stop.acted_on(a) != pressed:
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
        # dmalis/shepherdr#754: its runs' logs read again after every check of its space, right before the stop is lifted:
        # a line newer than the press, logged at any point while it was checked, holds everything (fail closed)
        stop_at_start(s, a)
        if provider_stop.acted_on(a) not in (None, pressed):
            raise Refused(f"{_quoted(a)} was stopped again while its space was checked ({provider_stop.words(a)}), so "
                          "nothing was changed: look at it again, then resume it.")
        still, missed = None, None
        if stopped:
            missed = a.pop("missed", None)  # dmalis/shepherdr#1119: caught up once below, as a stop lifted by itself is
            for k in ("space_paused", "space_pause_mark", "space_pause_at", "space_pause_by", *HELD):
                a.pop(k, None)
            a["space_back"] = mark()  # a check asked before this comes back with an answer for then (schedule_gate)
            if a.get("paused"):
                still = _pause_words(a)
        lifted = None
        if not still:
            lifted = provider_stop.words(a)  # dmalis/shepherdr#754: the person's Resume lifts its provider's stop
            if lifted and (a.get("every") or {}).get("kind") == "once" and au.next_run(a.get("every"), now) is None:
                a["spent"] = True  # its time passed: it leaves the list once its waiting run starts
            provider_stop.clear(a, now)
            a["paused"] = False
            schedule_pause.unmark(a)  # dmalis/shepherdr#1098
        a["next_run"] = au.next_run(a.get("every"), now)
        if missed and missed.get("whys") and not still:
            catch_up(a, [tuple(w) for w in missed["whys"]], missed.get("since") or now, now)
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
        if not args.parent:
            a.pop("parent", None)
        a.pop("missed", None)  # dmalis/shepherdr#1119: missed in the space it left, never caught up in another
        # its new space counts for its whole past, as the move checked it (space_check's stopped_at)
        a["space_pause_at"] = 0
        return (f"\nIt moved to the space {self.name} and is still stopped: resume it to run it there "
                f"({_cmd(s, a, 'resume')}).")


# ---- by itself: a space live again lifts the stop its schedules took from it (dmalis/shepherdr#1119) ---------------
# Archive or Remove stops a space's schedules, and only Unarchive or Resume brought them back. A space that ends up live
# without either (its close saved but the archive never written, the space restored after a crash) left them stopped
# for good: "Install each merge" ran for nobody for a day. The scheduler's round asks the same check Resume does
# (space_check, no close of it still being saved, the same save under space_close's lock) and lifts the stop itself.
# Kept: the schedule's own pause (the person's, an agent's, Triage's, the recovery hold), its provider's stop, and a stop
# made by hand for the space (`auto pause --space <id> --all` without a close: space_pause_by "hand"), which only
# Unarchive or Resume lifts. What it missed while stopped (`missed`, automations_pass) is run once (`catch_up`), one run
# naming every reason, after Unarchive and Resume too; each lift by itself is a row of its runs (nothing: "lifted").
# Turned down: leaving it to an Assistant's Resume (it stalled a day), or firing once per missed event (a day of merges would be a day of installs).

LOOK_AGAIN_MS = {"archived": 30 * 60_000, "removed": 30 * 60_000}  # an answer that only Unarchive changes
LOOK_AGAIN_DEFAULT_MS = 5 * 60_000  # "Can't check the space", or a close still being saved: asked again this soon
_looked = {}  # bare space id -> (when this scheduler last asked, its answer's state)


def inherited(a):
    """Whether `a` is stopped with its space by Archive or Remove (or by a stop from before who made it was kept), so
    its space being live again lifts it by itself."""
    return bool(a.get("space_paused")) and bool(a.get("space")) and a.get("space_pause_by") != "hand"


def lift_pass(report):
    """The scheduler's round, before the folders: each space some schedules took a stop from, checked as Resume checks
    it (at most once per LOOK_AGAIN_MS); live, their stop is lifted (see above). One space's failure never stops the
    rest."""
    from . import logs
    found = {}
    for p in au.store_files():
        d = au.read_list(p)
        if not d or not os.path.isdir(d.get("folder") or ""):
            continue
        for a in d.get("automations") or []:
            if inherited(a):
                found.setdefault(bare(a["space"]), []).append((d["folder"], a.get("id"), snapshot(a), a.get("space_pause_at") or 0))
    for space in [k for k in _looked if k not in found]:
        _looked.pop(space)
    for space, rows in found.items():
        try:
            _lift_space(space, rows, report)
        except Exception as e:  # SaveError too: the next look tries again
            logs.error("a space's schedules couldn't be lifted", cause=e, space=space)


def _lift_space(space, rows, report):
    now = au.now()
    last = _looked.get(space)
    if last and now - last[0] < LOOK_AGAIN_MS.get(last[1], LOOK_AGAIN_DEFAULT_MS):
        return
    closes = space_close.of(space)
    _looked[space] = (now, "closing" if closes["open"] else "unknown")
    if closes["open"]:
        return  # Archive or Remove still under way: a check could read the space live before its state is written
    # outside every list's lock: it reads another machine. Its whole stop counts (the earliest), as Resume's does
    v = space_check.check(space, now, stopped_at=min(at for *_, at in rows))
    _looked[space] = (now, v["state"])
    if v["state"] != "live":
        return
    with space_close.held():
        if space_close.of(space) != closes:
            return  # closed or reopened meanwhile: asked again next look
        try:
            space_check.still(v["seen"])
        except Fail:
            return
        for folder in dict.fromkeys(f for f, *_ in rows):
            want = {aid: snap for f, aid, snap, _ in rows if f == folder}
            with au.Store(au.locate(folder)) as s:
                for a in s.data.get("automations") or []:
                    # changed since it was read (an edit, a pause, stopped again): its next look decides
                    if a.get("id") in want and snapshot(a) == want[a["id"]] and inherited(a):
                        lift(s, a, space_words(v, space), au.now(), report)
    _looked.pop(space, None)


def catch_up(a, whys, since, now):
    """After a stop from its space is lifted (by itself or Unarchive): its next round runs what it missed, with what that
    round hears, as one run (automations_pass). Its own pause or its provider's stop holds it still: then nothing is
    kept, and its Resume runs it at its next time. -> that hold (schedule_pause.cause), or None."""
    from .schedule_gate import kept
    held = schedule_pause.cause(a)
    if held:
        return held
    a["catch_up"] = {"since": since, "whys": []}
    kept(a["catch_up"], whys)
    rule = a.get("every") or {}
    if whys and rule.get("kind") == "once" and au.next_run(rule, now) is None:
        a["spent"] = True  # its time passed while stopped: it leaves the list once its catch-up run is done
    return None


def lift(s, a, name, now, report):
    """Its space is live again: the stop it took from the space goes, and what it missed meanwhile waits for one run."""
    from . import logs
    missed = a.pop("missed", None) or {}
    whys = [tuple(w) for w in missed.get("whys") or []]
    for k in HELD:  # what a check, a fold or a gap held from before its stop: the same space, so it catches up too
        x = a.pop(k, None)
        whys += [tuple(w) for w in (x or {}).get("whys") or []] if isinstance(x, dict) else []
    stopped_at = a.get("space_pause_at") or None
    for k in ("space_paused", "space_pause_mark", "space_pause_at", "space_pause_by"):
        a.pop(k, None)
    a["space_back"] = mark()  # a check asked before this comes back with an answer for then (schedule_gate)
    rule = a.get("every") or {}
    if rule and rule.get("kind") != "once":
        a["next_run"] = au.next_run(rule, now)
    held = catch_up(a, whys, missed.get("since") or stopped_at or now, now)
    n = len((a.get("catch_up") or {}).get("whys") or [])
    said = (f"Its space {name} is live again, so the stop it took from it was lifted by itself"
            + (f"; it is still {held['words'][0].lower()}{held['words'][1:]}" if held else
               f"; one run catches up on what it missed ({n} reason{'' if n == 1 else 's'})" if n else ""))
    a["runs"] = (a.get("runs") or [])[-(au.RUNS_KEPT - 1):] + [{"at": now, "why": "its space is live again",
                                                                 "nothing": "lifted", "said": said}]
    a["resumed"] = {"at": now, "by": "space"}
    s.dirty = True
    report.setdefault("lifted", []).append({"folder": s.loc["folder"], "automation": au.auto_ref(s, a), "said": said})
    logs.info("a schedule's space is live again: its stop lifted", folder=s.loc["folder"], schedule=a.get("id"),
              missed=n, still=bool(held))
