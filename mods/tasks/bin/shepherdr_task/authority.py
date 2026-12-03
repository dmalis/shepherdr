"""The authority keys' boundary (core rebuild layer 10, part 10b; docs/specs/layers/10-authority-fan-out-and-wakeups.md,
"Part 10b"; communication.md, "An authority switch and a settle share one boundary").

The authority keys (needs_rule.AUTHORITY: Who decides, Merge, Ban risk, When review isn't fully green, Changes to the
vision file, Ask me first for) are what may_settle and the landing gates read. With the switch `settlement` on, every
save of the settings file comes through save(): under the conversation store's write lock first (the lock a settle
holds while it decides), then the file's own lock, it writes the file and the store's copy of the authority keys at
the file's new revision, and commits. So a settle commits wholly before a revocation is saved, or after it under the
new value, never after it under the old one.

- save(next, base): every key but the authority keys as `next` has it (the whole-file writers stay until layer 17); the
  authority keys as the file holds them under the lock, plus the writer's own edits: the keys where `next` differs from
  `base`, the copy it started from. No base (the settings keeper, Triage, analytics): no authority key moves.
- ready(): whether a settle may read the copy now (its revision is the file's and its keys are the file's); a file
  newer than its copy (a crash between the save and the commit, a save made with the switch off, a hand edit) is
  refused, BEING_APPLIED, and caught up so the next settle goes through.
- copy(): the copy, settings-shaped (the authority keys, with the scope settings_for needs: "here", each legacy space's
  folder), for settings.settings_for to resolve per task (10c) as it resolves the file.

Switch off: every writer saves as before (settings_safe.write), and nothing here runs."""

import json
import os
import sys

from . import durable, needs_rule, outbox, settings_safe
from .base import Fail, WHERE

SWITCH = "settlement"
REVISION = "revision"    # the settings file's counter (a mark beside "version": never an entry, never synced)
BEING_APPLIED = "Not settled yet: a setting is being applied. Try again in a moment."
# the authority keys' field in each level's "tasks" (needs_rule.AUTHORITY: "tasks.decides" -> "decides")
FIELDS = tuple(k.split(".", 1)[1] for k in needs_rule.AUTHORITY)
LEVELS = ("machines", "spaces", "repos")   # the sections whose entries each hold a "tasks" of their own, as Everywhere


class NotConfirmed(Fail):
    """The file was saved, but its copy for settles wasn't committed: settles wait (ready) until it is caught up."""


def default_path():
    return os.environ.get("SHEPHERDR_TASK_SETTINGS") or WHERE.path("settings")


def on(path=None):
    """The switch, read from the settings file being written: in Everywhere's plugins_on and not in its plugins_off.
    A file that can't be read leaves it off."""
    try:
        with open(path or default_path()) as f:
            e = json.load(f).get("everywhere") or {}
    except (OSError, ValueError, AttributeError):
        return False
    have, off = e.get("plugins_on"), e.get("plugins_off")
    return isinstance(have, list) and SWITCH in have and not (isinstance(off, list) and SWITCH in off)


# ---- the keys, flat: (level, entry, field) -> value ------------------------------------------------------------------
def keys_of(d):
    """The authority keys a settings file holds, {(section, entry or None, field): value}."""
    out = {}
    if not isinstance(d, dict):
        return out

    def take(sec, entry, layer):
        tasks = layer.get("tasks") if isinstance(layer, dict) else None
        if isinstance(tasks, dict):
            for f in FIELDS:
                if f in tasks:
                    out[(sec, entry, f)] = tasks[f]
    take("everywhere", None, d.get("everywhere"))
    for sec in LEVELS:
        if isinstance(d.get(sec), dict):
            for entry, layer in d[sec].items():
                take(sec, entry, layer)
    return out


def _layer(d, sec, entry, make):
    if entry is None:
        if not isinstance(d.get(sec), dict):
            if not make:
                return None
            d[sec] = {}
        return d[sec]
    if not isinstance(d.get(sec), dict):
        if not make:
            return None
        d[sec] = {}
    if not isinstance(d[sec].get(entry), dict):
        if not make:
            return None
        d[sec][entry] = {}
    return d[sec][entry]


def _put(d, key, value, present):
    sec, entry, field = key
    layer = _layer(d, sec, entry, present)
    if layer is None:
        return
    if present:
        if not isinstance(layer.get("tasks"), dict):
            layer["tasks"] = {}
        layer["tasks"][field] = value
        return
    tasks = layer.get("tasks")
    if isinstance(tasks, dict) and field in tasks:
        del tasks[field]
        if not tasks:
            del layer["tasks"]
        if entry is not None and not layer:
            del d[sec][entry]
        if not d[sec]:
            del d[sec]


def edits(base, next):
    """The authority keys the writer changed: {key: (present, value)} where next differs from base."""
    if base is None:
        return {}
    b, n = keys_of(base), keys_of(next)
    out = {}
    for key in set(b) | set(n):
        if key not in n:
            out[key] = (False, None)
        elif key not in b or b[key] != n[key]:
            out[key] = (True, n[key])
    return out


def merged(now, next, base):
    """What save writes: next's other keys, the file's authority keys, then the writer's own edits."""
    out = json.loads(json.dumps(next))
    for key in keys_of(out):
        _put(out, key, None, False)
    for key, value in keys_of(now).items():
        _put(out, key, value, True)
    for key, (present, value) in edits(base, next).items():
        _put(out, key, value, present)
    return out


def _revision(d):
    v = d.get(REVISION) if isinstance(d, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _scoped(d):
    """The copy's settings: the authority keys as d holds them, with what settings.settings_for needs to resolve them
    for a task (the file's "here", each legacy space's "folder", in the file's order: repo_own picks the first space on a
    folder), so the copy and the file resolve to the same values."""
    out = {}
    if not isinstance(d, dict):
        return out
    if "here" in d:
        out["here"] = d["here"]
    keys = keys_of(d)

    def preset(layer):   # layer 17a: each level's preset fills the keys it doesn't set, so the copy carries it
        t = layer.get("tasks") if isinstance(layer, dict) else None
        return {"preset": t["preset"]} if isinstance(t, dict) and "preset" in t else {}
    for sec in ("everywhere",) + LEVELS:
        if sec == "everywhere":
            for (s_, _e, f), v in keys.items():
                if s_ == sec:
                    out.setdefault(sec, {}).setdefault("tasks", {})[f] = v
            if preset(d.get("everywhere")):
                out.setdefault(sec, {}).setdefault("tasks", {}).update(preset(d["everywhere"]))
            continue
        if not isinstance(d.get(sec), dict):
            continue
        for entry, layer in d[sec].items():
            if not isinstance(layer, dict):
                continue
            one = {}
            if sec == "spaces" and "folder" in layer:
                one["folder"] = layer["folder"]
            tasks = {**{f: keys[(sec, entry, f)] for f in FIELDS if (sec, entry, f) in keys}, **preset(layer)}
            if tasks:
                one["tasks"] = tasks
            if one:
                out.setdefault(sec, {})[entry] = one
    return out


def _copy_of(d):
    return _revision(d), _scoped(d)


# ---- the boundary ----------------------------------------------------------------------------------------------------
def save(next, base=None, *, path=None, reset=False, allow=(), trusted=False, writer="", storage=None, guard=None):
    """Saves the settings file through the boundary -> its new revision. Refusals as settings_safe.write's
    (SettingsEmptied; trusted and allow as there), nothing written; NotConfirmed when the file was saved but its copy
    wasn't committed. writer: who saves (page, sync, keeper, triage, analytics), for the words only. The file is
    written as the service's confirmed writer writes it (settings_safe.write_whole, confirmed). guard: called with the
    file as it is under the lock, before anything is written; it returns what to save in next's place, or raises to
    refuse (a setting request's Set: cmd_save)."""
    path = path or default_path()
    saved = {}

    def under_lock(_copy):
        with durable.Lock(f"{path}.lock"):
            now = {} if reset else settings_safe.read_strict(path)
            out = merged(now, guard(now) if guard else next, base)
            out[REVISION] = _revision(now) + 1
            # confirmed on disk, through its own temp name (never a fenced one), its history kept apart too
            settings_safe.write_whole(path, out, reset=reset, allow=allow, trusted=trusted, confirmed=True)
            saved["revision"] = out[REVISION]
            return _copy_of(out)
    try:
        outbox.authority_write(under_lock, storage)
    except outbox.NotSaved as e:
        if "revision" not in saved:
            raise
        raise NotConfirmed(f"Saved, but the settings' copy for settles wasn't ({e}): settles wait until it is caught "
                           "up.") from None
    return saved["revision"]


def copy(storage=None):
    """The copy as committed -> {"revision", "settings"} (settings-shaped: _scoped), or None."""
    return outbox.authority_copy(storage)


def _file(path):
    try:
        return settings_safe.read_strict(path)
    except settings_safe.SettingsEmptied:
        return None


def ready(path=None, storage=None, repair=True):
    """None when a settle may read the copy now: its revision and keys are the file's (read without its lock: the file
    is replaced whole). Else BEING_APPLIED, and (repair) the copy is caught up for the next settle."""
    path = path or default_path()
    d = _file(path)
    c = copy(storage)
    if d is not None and c is not None and (c["revision"], c["settings"]) == _copy_of(d):
        return None
    if repair:
        catch_up(path, storage)
    return BEING_APPLIED


def current(c, path=None):
    """Whether the copy c (as a settle read it, inside its own transaction) is the file's now: its revision and keys.
    A save whose copy didn't commit (NotConfirmed) left the file newer: a settle must not read the older copy."""
    d = _file(path or default_path())
    return d is not None and c is not None and (c["revision"], c["settings"]) == _copy_of(d)


def catch_up(path=None, storage=None):
    """Writes the copy from the file, under the store's lock then the file's, when they differ -> the copy's revision,
    or None when the file can't be read now."""
    path = path or default_path()

    def under_lock(have):
        with durable.Lock(f"{path}.lock"):
            d = _file(path)
            if d is None:
                return None
            want = _copy_of(d)
            return None if have is not None and (have["revision"], have["settings"]) == want else want
    out = outbox.authority_write(under_lock, storage)
    return out[0] if out else (copy(storage) or {}).get("revision")


# ---- the service's way in: `shepherdr-task _settings-save` ------------------------------------------------------------
def cmd_save(_args):
    """JSON on stdin ({next, base?, path?, reset?, allow?, writer?, expect?}) -> {"ok": true, "revision"} on stdout, or
    {"ok": false, "error"} and exit 1, nothing written. Run by the service (service/settings-safe.ts) and, for the
    settings sync, on the receiving machine over its machine link. expect (a setting request's Set, #928's follow-up:
    {key, was, repo, space}): the setting's value is checked under the file's lock in the same step as the write, with
    the switch on or off; one changed since is refused, {"ok": false, "stale": true, "error": <the developer's words>}."""
    try:
        req = json.load(sys.stdin)
        if not isinstance(req, dict) or not isinstance(req.get("next"), dict):
            raise ValueError("no settings to save")
        path = req.get("path") or None
        base = req.get("base") if isinstance(req.get("base"), dict) else None
        kw = dict(reset=bool(req.get("reset")), allow=tuple(req.get("allow") or ()), trusted=bool(req.get("trusted")))
        expect = req.get("expect") if isinstance(req.get("expect"), dict) else None
        guard = None
        if expect:
            from .person_ask import expected
            if base is None:
                raise ValueError("a setting request's Set needs the copy it started from (base)")
            check = expected(expect)

            def guard(now):
                # its value as the card asked over, then only its own edits over the file as it is now
                check(now)
                return settings_safe.applied(now, base, req["next"])
        if guard and not on(path):
            settings_safe.write_checked(path or default_path(), guard, **kw)
            rev = None
        else:
            rev = save(req["next"], base, path=path, writer=str(req.get("writer") or "save"), guard=guard, **kw)
        print(json.dumps({"ok": True, "revision": rev}))
        return 0
    except settings_safe.Stale as e:
        print(json.dumps({"ok": False, "stale": True, "error": str(e)}))
    except NotConfirmed as e:
        print(json.dumps({"ok": False, "saved": True, "error": str(e)}))
    except settings_safe.SettingsEmptied as e:
        print(json.dumps({"ok": False, "refused": True, "error": str(e)}))
    except (outbox.NotSaved, Fail, ValueError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}))
    sys.exit(1)


# ---- who may set a task's Review, rounds and proof (10b, part 2; dmalis/shepherdr#920) ------------------------------
# What a task's own Assistant may set for it itself (Review, with its Final check; Review rounds; Proof). Merge, Who
# decides and When review isn't fully green stay the developer's (#882's stricter Merge exception: overrides.stricter).
ASSISTANT_SETS = ("review", "review_rounds", "final_check", "proof")
DEVELOPER, ASSISTANT, CARD, ALLOWANCE = "developer", "assistant", "card", "allowance"
# why it isn't the Assistant's own, in words (may_set's second value)
NOT_OWN = {
    "staff": "a task's worker, reviewer or helper asks for it",
    "other": "only the task's own project's Assistant sets it",
    "field": "Merge, Who decides and When review isn't fully green are the developer's",
    "decides": "Who decides is the developer in its project's settings",
    "ready": "it already said ready",
    "moves": "the same edit moves it to another project or folder",
    "hold": "its review waits for the developer (When review isn't fully green: Ask me)",
    "allowance": "its review rounds are used: an extra round goes through review-more, as its settings allow",
}


def may_set(fields, space, who, facts):
    """Whether `who` (caller.caller()'s answer: "developer", "assistant:<project>", "worker:<task>", ...) may set the
    guarded `fields` of a task in project `space` itself -> (verdict, why). The rule from data only, nothing read here;
    the facts (overrides.set_facts reads them, from the task's folder's settings at that moment): decides (Who decides
    there: "assistant" or "person"), ready (the task said ready), moves (the same edit moves it to another project or
    folder), hold (its review waits for the developer: When review isn't fully green: Ask me), more_rounds (the edit
    raises its Review rounds once they are used).

    - DEVELOPER: theirs, always. ASSISTANT: the task's own Assistant sets it, listed as its own (no card).
    - CARD: asked of the developer, as before (a request on the task's card; #882's stricter Merge stays apart).
    - ALLOWANCE: rounds once review is used up go through review-more's allowance (overrides.plan), never an edit."""
    if who == DEVELOPER:
        return DEVELOPER, None
    if not str(who or "").startswith("assistant:"):
        return CARD, "staff"
    if not space or who.split(":", 1)[1].split("/")[-1] != str(space).split("/")[-1]:
        return CARD, "other"   # by project id, never by folder: a project sharing the folder is another project
    if not fields or any(f not in ASSISTANT_SETS for f in fields):
        return CARD, "field"
    from .who_decides import ASSISTANT as DECIDES_ASSISTANT
    if facts.get("decides") != DECIDES_ASSISTANT:
        return CARD, "decides"
    for k in ("ready", "moves", "hold"):
        if facts.get(k):
            return CARD, k
    if "review_rounds" in fields and facts.get("more_rounds"):
        return ALLOWANCE, "allowance"
    return ASSISTANT, None
