"""Switches are law (dmalis/shepherdr#617; the design: docs/specs/settings-are-law.md).

How a task's work goes is set by the developer's settings. Two things may change it for one task:

- **Extra review rounds.** `tasks.assistant_rounds` (Settings › Tasks, Everywhere's or a project's, default 0): the
  Assistant may add up to that many rounds to a task on its own (review-more, answer --review-more), only once the
  task's rounds are used, it decides the task's questions, and a review decision blocks it. Each is a grant on the
  task (`round_grants`), shown "added by the Assistant (1 of N)"; one per decision (its wait's id). At the limit the
  round is refused, the wait stays open, and that same decision goes up to the developer at once, the Assistant's
  recommendation first, its card's choices bound to the wait (`acts`).
- **A task override** of Review, Review rounds, Final check, Merge or Who decides (add/edit --set, answer
  --final-check, a schedule's --set), clearing or pinning one too, is the developer's: their own call (no herdr-core
  terminal: their shell, Shepherdr's app), or their confirmation of the exact change an agent asked for (a request
  kept on the task, its card in Needs you: `override --request <id> --yes`). Triage's own rules are attributed to
  them. Brief prose, an agent's quote or a role label alone is no authority. Kept as `overrides[<field>]`.
- **With the switch `settlement` on** (layer 10b part 2, dmalis/shepherdr#920; docs/specs/layers/10-authority-fan-out-
  and-wakeups.md, "Part 10b, part 2"): who calls is caller.caller(), and every path above (add/edit --set, answer
  --final-check, a schedule's --set) asks one rule, authority.may_set, with Proof guarded too. The task's own
  Assistant sets Review, Review rounds, Final check and Proof itself, no card, listed as its own ("set by the
  Assistant" on the Settings line, add's reply and the hand-in), when Who decides in its folder's settings is the
  Assistant, the task hasn't said ready, the same edit moves it nowhere, no review hold of the developer's is open,
  and no rounds are added once review is used up (review-more's allowance takes those). A move checks each such
  value again at the destination (after_move). Off, everything here is as before.

Nothing here reads a screen or types into an agent: it writes the task list (AGENTS.md "Nothing that risks a ban")."""

import secrets

from .base import Fail, now
from . import wait_record, review_records, review_ledger

KEY = "assistant_rounds"
MAX = 3   # the row's choices, None to 3 (web/shared/overrides.ts)
LABEL = "Rounds the Assistant may add"
# #730: When review isn't fully green too. Layer 17 (the gates hold on every path): Proof with the settlement switch off
# too, through the same rule (auto_settles: authority.may_set), so a worker's Proof change is a card, never silent
GUARDED = ("review", "review_rounds", "final_check", "merge", "decides", "review_not_green", "proof")
# the Settings block's label of each (settings.task_settings)
FIELD_OF = {"Review": "review", "Review rounds": "review_rounds", "Final check": "final_check", "Merge": "merge",
            "Approvals": "decides", "When review isn't fully green": "review_not_green", "Proof": "proof"}
NAMES = {"review": "Review", "review_rounds": "Review rounds", "final_check": "Final check", "merge": "Merge",
         "decides": "Approvals", "review_not_green": "When review isn't fully green", "proof": "Proof"}
GUARDED_ON = GUARDED   # 10b part 2 guarded Proof with the switch on only; layer 17: on and off alike
ACTS = {"Add a review round": "review_more", "Turn Final check off for it": "final_check_off",
        "Merge anyway": "land_merge"}   # dmalis/shepherdr#730: the `ask` card's (answer --land merge)


class Capped(Fail):
    """A round refused at the allowance: the decision went up to the developer (its hand-up is saved)."""
    save_store = True


class Stale(Fail):
    """A request that no longer applies, dropped (saved: without it)."""
    save_store = True


class Asked(Fail):
    """A guarded change an agent asked for: nothing else changed; its request for the developer is saved."""
    save_store = True


# ---- the allowance ----------------------------------------------------------------------------------------------

def count(v):
    """The setting as the app writes it: a whole number from 0 to MAX; anything else is 0 (web/shared/overrides.ts)."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX else 0


def allowance(s, t):
    """(N, by): the rounds the Assistant may add to task t, its project's effective setting now (a project's own 0
    wins over Everywhere's), and who set it (None: Herdr's default). dmalis/shepherdr#730: retired for a task started
    since (landing.py decides what isn't green), so none: only a task started before reads it."""
    from . import landing
    if landing.new(t):
        return 0, None
    from .settings import by_layer, settings_for
    space = t.get("space")
    n = count((settings_for(s, space).get("tasks") or {}).get(KEY))
    return n, by_layer(s, space, "tasks", KEY, n, None)   # its own 0 too: a project's explicit 0 is its own


def grants(t):
    return [g for g in t.get("round_grants") or [] if isinstance(g, dict)]


def assistant_grants(t):
    return [g for g in grants(t) if g.get("by") == "assistant"]


# ---- who calls --------------------------------------------------------------------------------------------------

def kind(labels):
    """"person" (no herdr-core terminal calls: their own shell, Shepherdr's app), "assistant" (a space's Assistant),
    or "agent" (any other terminal: a worker, a reviewer, a helper, a terminal herdr-core couldn't name)."""
    labels = labels or {}
    if labels.get("shepherdr.role") == "coordinator":
        return "assistant"
    if labels:
        return "agent"
    from .feedback_page import in_agent_terminal
    return "agent" if in_agent_terminal() else "person"


def asker(labels):
    return {"assistant": "the Assistant", "agent": "its worker" if (labels or {}).get("shepherdr.task") else "an agent"}.get(
        kind(labels), "the person")


def refusal(argv):
    """cli.main's check, before anything goes to another machine (--on) or runs as a job (--detach): neither carries
    the caller's terminal, so there a guarded change would pass for the person's. The words, or None."""
    from .feedback_page import in_agent_terminal
    rest = list(argv)
    while rest[:1] == ["--detach"] or (rest[:1] == ["--on"] and len(rest) > 1):
        rest = rest[1:] if rest[0] == "--detach" else rest[2:]
    if len(rest) == len(argv) or not in_agent_terminal():
        return None
    from .settings import SET_KEYS
    opts = rest[:rest.index("--")] if "--" in rest else rest
    # as the other machine's argparse reads them: an option by any prefix it takes (--se, --review-m, --fin=off)
    sets, other = [], False
    for i, a in enumerate(opts):
        name, eq, val = a.partition("=")
        if len(name) < 3 or not name.startswith("--"):
            continue
        if "--set".startswith(name):
            sets.append(val if eq else opts[i + 1] if i + 1 < len(opts) else "")
        elif "--review-more".startswith(name) or "--final-check".startswith(name):
            other = True
    guarded = any(SET_KEYS.get(p.split("=", 1)[0].strip().lower()) in guarded_fields() for p in sets)
    if guarded or other or rest[:1] in (["review-more"], ["override"]):
        return ("A task's Review, Review rounds, Final check, Merge, Who decides, When review isn't fully green or Proof, "
                "and its extra rounds, are changed on "
                "the machine that has the task, from your own terminal there (another machine can't tell who asked); "
                "a request the person said yes to in chat applies there with override <task> --request <id> "
                "--chat-yes <their message id>. Nothing was sent.")
    return None


# ---- a task override --------------------------------------------------------------------------------------------

def changes(before, after, fields=GUARDED):
    """The guarded fields whose task value an edit changes: set, cleared back to Settings' or written as it is now."""
    b, a = before.get("set") or {}, after.get("set") or {}
    return [f for f in fields if (f in a or f in b) and (a.get(f) != b.get(f) or (f in a and f not in b))]


def trial(s, t, args, space=None, fields=GUARDED):
    """add/edit's --set pairs tried on a copy of task t ({} for a new one). -> (the guarded fields it touches, the
    copy)."""
    import copy
    from .settings import SET_KEYS, set_opts
    t2 = copy.deepcopy(t or {})
    set_opts(t2, args, s, space)
    got = changes(t or {}, t2, fields)
    # a pin: --set of a value the task already holds, written again, is the person's too
    for pair in getattr(args, "set", None) or []:
        f = SET_KEYS.get(str(pair).split("=", 1)[0].strip().lower())
        if f in fields and f not in got:
            got.append(f)
    return [f for f in fields if f in got], t2


def named(args, fields=GUARDED):
    """The guarded fields add/edit's --set pairs name (by any alias), a pin of the value it holds now too."""
    from .settings import SET_KEYS
    got = {SET_KEYS.get(str(p).split("=", 1)[0].strip().lower()) for p in getattr(args, "set", None) or []}
    return [f for f in fields if f in got]


def stricter(s, before, after, fields):
    """dmalis/shepherdr#882: the fields an agent's --set may apply without the developer's yes: only Merge, and only
    to a value that asks as much of them or more (settings.MERGE_ASKS), Settings' value when cleared."""
    if fields != ["merge"] or before.get("auto_merge") or before.get("ready_at"):
        return []   # once it said ready, how it merges is decided: a Merge set now is the person's card (confirm: Stale)
    from .settings import MERGE_ASKS, merge_setting
    return fields if MERGE_ASKS[merge_setting(s, after)] >= MERGE_ASKS[merge_setting(s, before)] else []


def agents(labels):
    """An agent's authority for a stricter change (stricter): who, and that it asked more of the developer."""
    return {"by": kind(labels), "how": "stricter", "asked_by": asker(labels), "at": now()}


# ---- 10b part 2: the switch on (authority.may_set on caller()) --------------------------------------------------

def on():
    """The layer's switch, `settlement` (authority.on), read from the settings file now. Off: as before."""
    from . import authority, settings
    return authority.on(settings.SETTINGS)


def guarded_fields():
    return GUARDED_ON if on() else GUARDED


def who_calls():
    """caller.caller(): "developer", "assistant:<project>", "worker:<task>", "reviewer:<task>" or "unplaced"."""
    from .caller import caller
    return caller()


def by_words(who):
    """Who asked, in the words a request and the Settings line use (asker's, from caller())."""
    who = str(who or "")
    return {"assistant": "the Assistant", "worker": "its worker", "reviewer": "its reviewer"}.get(
        who.split(":", 1)[0], "an agent")


BY_ASSISTANT, HOW_OWN = "assistant", "own"
OWN = {"by": BY_ASSISTANT, "how": HOW_OWN}   # the task's own Assistant set it itself (authority.may_set: ASSISTANT)


def own():
    return {**OWN, "at": now()}


def is_own(r):
    """Whether override record r is the task's own Assistant's (own())."""
    return isinstance(r, dict) and all(r.get(k) == v for k, v in OWN.items())


def handed_in():
    from .store import TaskState
    return (TaskState.READY, TaskState.DONE)


def moves(t, args):
    """Whether edit's args move task t to another project (--space) or folder (--move-to) in the same edit."""
    from .settings import bare
    sp = getattr(args, "space", None) if args is not None else None
    return bool(args is not None and getattr(args, "move_to", None)) or (sp is not None and bare(sp) != (t or {}).get("space"))


def developers_hold(t):
    """Whether a review decision of task t waits for the developer now: When review isn't fully green: Ask me's wait
    (review_decide.wait, person), or a review wait handed up to them and not settled. Never cleared by the Assistant."""
    a = wait_record.open_ask(t)
    if not (a and a.get("review")):
        return False
    if a.get("person"):
        return True
    w = wait_record.open_wait(t)
    return bool(w and w.get("id") == a.get("id") and isinstance(w.get("up"), dict) and not w["up"].get("settled"))


def more_rounds(s, t, t2):
    """Whether the change t -> t2 raises task t's Review rounds once its review is used up (its rounds ran out, or a
    review decision is open): those go through review-more's allowance."""
    from .settings import review_limits
    from .review_ledger import rounds_used
    was, then = review_limits(s, t)[1], review_limits(s, t2)[1]
    if not (isinstance(then, int) and isinstance(was, int) and then > was):
        return False
    a = wait_record.open_ask(t)
    used = rounds_used(t)
    return bool((used and used >= was) or (a and a.get("review")) or t.get("review_out"))


def set_facts(s, t, t2, args=None, space=None):
    """authority.may_set's facts for the change task t -> t2, read now from the task's folder's settings."""
    import copy
    from .who_decides import decides
    base = copy.deepcopy(t or {})
    if space:
        base["space"] = space
    folder = {"space": base.get("space")}   # Who decides in its folder's settings: never the task's own value
    return {"decides": decides(s, folder, fresh=True)[0],
            "ready": bool(base.get("ready_at") or base.get("auto_merge") or base.get("state") in handed_in()),
            "moves": moves(t, args), "hold": developers_hold(base), "more_rounds": more_rounds(s, base, t2)}


def verdict(s, t, t2, fields, who, args=None):
    """authority.may_set for this change -> (verdict, why)."""
    from . import authority
    return authority.may_set(fields, (t or {}).get("space") or (t2 or {}).get("space"), who,
                             set_facts(s, t, t2, args, (t2 or {}).get("space") if not (t or {}).get("space") else None))


def not_own_words(why):
    from .authority import NOT_OWN
    return f" (It is the developer's here: {NOT_OWN[why]}.)" if why in NOT_OWN else ""


def allowance_refusal(s, t):
    return Fail(f"{s.name(t)}'s review rounds are used, so a round is added through review-more (or answer "
                "--review-more), as its settings allow, never by an edit of its Review rounds. Nothing was changed.")


def auto_settles(s, t, t2, fields, args=None):
    """#603: Approvals is the one rule, settlement switch on or off. With it off, a guarded change the task's own
    Assistant makes while Approvals in the task's folder is Auto (authority.may_set's ASSISTANT: Review, Review rounds or
    Final check, before ready, not moving it, its review not waiting for the developer, rounds not past their
    allowance) is its own: applied and listed, no card. Anything else stays as before. -> own() or None."""
    from . import authority
    if not fields or any(f not in authority.ASSISTANT_SETS for f in fields):
        return None
    try:
        who = who_calls()
    except Exception:  # noqa: BLE001: who calls can't be told (herdr-core unreachable): the card, as before
        return None
    v, _ = verdict(s, t, t2, fields, who, args)
    return own() if v == authority.ASSISTANT else None


def check_edit_on(args):
    """check_edit with the switch on: the developer's, the task's own Assistant's (authority.may_set), or asked of the
    developer on its card, as before."""
    from . import authority
    fields_named = named(args, GUARDED_ON)
    if not fields_named:
        return None
    who = who_calls()
    if who == authority.DEVELOPER:
        return {"by": "person", "how": "direct", "at": now()}
    from .store import open_store
    with open_store(args) as s:
        t = s.find(args.id)
        fields, t2 = trial(s, t, args, fields=GUARDED_ON)
        v, why = verdict(s, t, t2, fields or fields_named, who, args)
        if v == authority.ASSISTANT:
            return own()
        if v == authority.ALLOWANCE:
            raise allowance_refusal(s, t)
        if fields and stricter(s, t, t2, fields) and not moves(t, args):
            return {"by": "assistant" if who.startswith("assistant:") else "agent", "how": "stricter",
                    "asked_by": by_words(who), "at": now()}
        raise request(s, t, fields or fields_named, t2, None, getattr(args, "why", None), by=by_words(who),
                      why=not_own_words(why))


def check_edit(args):
    """edit, before it moves, saves or tells anything: its guarded --set pairs are the person's. -> their authority
    (None: it names none). An agent's: Asked, its requests for the person saved, nothing else changed."""
    if on():
        return check_edit_on(args)
    if not named(args):
        return None
    from .launch import caller_labels
    labels = caller_labels()
    if kind(labels) == "person":
        return {"by": "person", "how": "direct", "at": now()}
    from .store import open_store
    with open_store(args) as s:
        t = s.find(args.id)
        fields, t2 = trial(s, t, args)
        if fields and stricter(s, t, t2, fields):
            return agents(labels)
        if fields and not moves(t, args) and (mine := auto_settles(s, t, t2, fields, args)):
            return mine   # #603: Approvals Auto, its own Assistant's, no card
        raise request(s, t, fields or named(args), t2, labels, getattr(args, "why", None))


def after_set(was, t, args, auth, s=None):
    """edit/add, once its --set pairs are on task t (was: its `set` before): who set each guarded one it touched."""
    if not auth:
        return
    g = GUARDED_ON if on() else GUARDED
    fields = [f for f in g if f in changes({"set": was}, t, g) or f in named(args, g)]
    keep(t, fields, auth)
    if s is not None and "decides" in fields:
        decides_now(s, t)


def guard_new(s, t, args):
    """add's guarded --set pairs on new task t, already applied: the person's stay theirs; Triage's merge=ask on its
    fix is its rule; with the switch on, the task's own Assistant's (authority.may_set) are kept as its own; an
    agent's are taken off and asked of the person on its card. -> words for add's reply."""
    switch = on()
    fields = named(args, GUARDED_ON if switch else GUARDED)
    if not fields:
        return ""
    from . import triage_fix
    if triage_fix.adding() and "merge" in fields and (t.get("set") or {}).get("merge") == "ask":
        triage_rule(t, triage_fix.adding())
        fields.remove("merge")
        if not fields:
            return ""
    from . import authority
    if switch:
        who, labels = who_calls(), None
        mine = who == authority.DEVELOPER
    else:
        from .launch import caller_labels
        labels = caller_labels()
        who, mine = None, kind(labels) == "person"
    if mine:
        keep(t, fields, {"by": "person", "how": "direct", "at": now()})
        return ""
    import copy
    t2 = copy.deepcopy(t)
    for f in fields:
        (t.get("set") or {}).pop(f, None)
    if "set" in t and not t["set"]:
        t.pop("set")
    why = None
    if switch:
        v, why = verdict(s, t, t2, fields, who)
        if v == authority.ASSISTANT:   # 10b part 2: the task's own Assistant's, kept and listed as its own
            if t2.get("set"):
                t["set"] = t2["set"]
            keep(t, fields, own())
            return ""
    elif auto_settles(s, t, t2, fields):   # #603: Approvals Auto with the switch off, the same rule
        if t2.get("set"):
            t["set"] = t2["set"]
        keep(t, fields, own())
        return ""
    if stricter(s, t, t2, fields):   # dmalis/shepherdr#882: asks more of the developer: kept, as the agent's
        if t2.get("set"):
            t["set"] = t2["set"]
        keep(t, fields, agents(labels) if not switch else {
            "by": "assistant" if who.startswith("assistant:") else "agent", "how": "stricter",
            "asked_by": by_words(who), "at": now()})   # a cleared Merge on a new task (Settings' value): nothing to keep
        return ""
    asked = request(s, t, fields, t2, labels, getattr(args, "why", None), new=True,
                    **({"by": by_words(who), "why": not_own_words(why)} if switch else {}))
    return str(asked)


def authority(labels, what):
    """The developer's direct authority for a change, or Fail for an agent."""
    if kind(labels) == "person":
        return {"by": "person", "how": "direct", "at": now()}
    raise Fail(what)


def final_check_auth(s, t, final, labels, refused):
    """answer --final-check: who may set task t's Final check now -> the authority kept with it, else Fail(refused).
    The developer's; with the switch on, its own Assistant's too when authority.may_set says so."""
    if not on():
        import copy
        t2 = copy.deepcopy(t)
        t2.setdefault("set", {})["final_check"] = final
        if kind(labels) != "person" and (mine := auto_settles(s, t, t2, ["final_check"])):
            return mine   # #603: Approvals Auto, its own Assistant's
        return authority(labels, refused)
    from . import authority as rule
    import copy
    who = who_calls()
    if who == rule.DEVELOPER:
        return {"by": "person", "how": "direct", "at": now()}
    t2 = copy.deepcopy(t)
    t2.setdefault("set", {})["final_check"] = final
    v, why = verdict(s, t, t2, ["final_check"], who)
    if v == rule.ASSISTANT:
        return own()
    raise Fail(refused + not_own_words(why))


def keep(t, fields, auth):
    """Each changed field's override record on task t (gone with its value)."""
    own = t.setdefault("overrides", {})
    for f in fields:
        if f in (t.get("set") or {}):
            own[f] = dict(auth)
        else:
            own.pop(f, None)
    if not own:
        t.pop("overrides", None)


def value_words(field, v):
    if v is None:
        return "its setting's again"
    if isinstance(v, bool):
        return "on" if v else "off"
    if field == "merge":
        return {"decides": "Your Assistant decides", "ask": "Ask the developer first", "checks": "On its own when checks pass",
                "auto": "On its own"}.get(v, str(v))
    if field == "review_not_green":
        return {"decides": "Shepherdr decides", "ask": "Ask me", "merge": "Merge anyway"}.get(v, str(v))
    if field == "decides":
        return {"person": "you", "assistant": "Shepherdr"}.get(v, str(v))
    if field == "review_rounds":
        return f"{v} round{'s' if v != 1 else ''}" if v else "no review"
    return str(v)


def asked_as(labels=None):
    """Review round 1: who is asking now, exactly (caller(): "assistant:<project>", "worker:<task>", ... with the switch
    on; else the terminal's kind and task), so only the agent that made a request takes it back."""
    if on():
        return str(who_calls() or "")
    if labels is None:
        from .launch import caller_labels
        labels = caller_labels()
    return f"{kind(labels)}:{(labels or {}).get('shepherdr.task') or ''}"


def mine(r, me):
    """Whether request r was made by `me` (asked_as()); one from before this kept no asker: never anyone's to take."""
    return bool(me) and r.get("asked_as") == me


def in_force(s, t, fields):
    """{field: the value its Settings line shows for task t now} (settings.task_settings), for the guarded fields;
    Merge's as set (settings.merge_setting: its line reads how a task in the folder itself lands, not the value)."""
    from .settings import merge_setting, task_settings
    try:
        got = {FIELD_OF.get(x.get("label")): x.get("value") for x in task_settings(s, t)}
        got["merge"] = merge_setting(s, t)
    except Exception:  # noqa: BLE001: a line it can't read is never "the same": the request is made as before
        return {}
    return {f: got[f] for f in fields if f in got}


def request(s, t, fields, t2, labels, words=None, new=False, by=None, why=""):
    """An agent's guarded change: kept on task t as one request per field for the developer to confirm (its card),
    nothing else changed. -> Asked (saved: the requests), to raise; new: add's, which adds it without them. by: who
    asked, in words (the switch on: from caller(), else asker(labels)); why: the words saying why it is theirs.
    Layer 8 (#832): a field the change leaves as its Settings line shows it now asks nothing, and an open request for
    it is withdrawn (the agent put it back): never a card for the value already in force, nor a second card."""
    said = " ".join(str(words or "").split())   # kept whole (dmalis/shepherdr#598)
    now_, then = in_force(s, t, fields), in_force(s, t2, fields)
    # only a value the task holds itself (its own --set, its brief's Review, an open request it puts back): one a
    # folder's setting gives stays the developer's to pin, as before
    held = set(t.get("set") or {}) | {r["field"] for r in asks_of(t)} | (
        {"review", "review_rounds"} if isinstance(t.get("brief_review"), dict) else set())
    # a Reset (the field back to its settings') is a change of the task's own record, whatever its line shows
    same = [f for f in fields if f in held and f in (t2.get("set") or {}) and f in now_ and f in then and now_[f] == then[f]]
    me = asked_as(labels)
    if same:
        # only its own open request goes: another agent's (the Assistant's, a worker's) stays the developer's to answer
        gone = [r for r in asks_of(t) if r["field"] in same and mine(r, me)]
        if gone:
            t["override_asks"] = [r for r in asks_of(t) if r not in gone]
            if not t["override_asks"]:
                t.pop("override_asks")
            s.dirty = True
        fields = [f for f in fields if f not in same]
        if not fields:
            what = ", ".join(f"{NAMES[f]} is already {value_words(f, now_[f])}" for f in same)
            took = (f"; withdrew request {', '.join(r['id'] for r in gone)}, which asked to change it" if gone else "")
            return Asked(f"{s.name(t)}: {what} for this task, so there is nothing to ask{took}. Nothing in this edit "
                         "was changed: run the rest of it again without those settings." if not new else
                         f"Its {what}, so there is nothing to ask{took}.")
    asks = [r for r in t.get("override_asks") or [] if isinstance(r, dict) and r.get("field") not in fields]
    made = []
    for f in fields:
        r = {"id": secrets.token_hex(6), "field": f, "value": (t2.get("set") or {}).get(f), "by": by or asker(labels),
             "asked_as": me, "at": now(), **({"words": said} if said else {})}
        asks.append(r)
        made.append(r)
    t["override_asks"] = asks
    s.dirty = True
    what = "; ".join(f"{NAMES[r['field']]} to {value_words(r['field'], r['value'])}" for r in made)
    path = (f" To apply it, {the_one_path(s.ref(t), made[0]['id'])}" + (" (one per request)" if len(made) > 1 else "")
            + ": never a second question about it." + twice(s, t, fields))
    if new:
        return Asked(f"Its {', '.join(NAMES[f] for f in fields)} {'are' if len(fields) > 1 else 'is'} the person's to "
                     f"change, so it follows the settings: its card asks them to change {what} (request "
                     f"{', '.join(r['id'] for r in made)}), and it applies once they confirm.{path}{why}")
    return Asked(f"Only the person changes a task's {', '.join(NAMES[f] for f in fields)}: nothing in this edit was "
                 f"changed. {s.name(t)} now asks them on its card to change {what} "
                 f"(request {', '.join(r['id'] for r in made)}); once they confirm, it applies, and its worker is "
                 f"told.{path} Run the rest of your edit again without those settings.{why}")


def twice(s, t, fields):
    """A question about the same change already open on task t's wait, handed up to the person: the words that point
    at it, so it is taken back and the person answers one card."""
    from . import hand_up
    up = hand_up.up_of(t, None)
    if not (up and any(names_field(f, [up.get("what"), up.get("why"), *(up.get("choices") or [])]) for f in fields)):
        return ""
    return (f" Its question to the person about this (wait {up.get('lead')}) is still open: take it back (shepherdr-task "
            f"alert --task {s.ref(t)} --settled --wait {up.get('lead')}) so they answer one card.")


def asks_of(t):
    return [r for r in t.get("override_asks") or [] if isinstance(r, dict) and r.get("id") and r.get("field") in GUARDED_ON]


# ---- one ask for a setting change ---------------------------------------------------------------------------------
# While a request is open, a question to the developer about the same change (an Assistant's hand-up of the task's
# wait, alert --task; its own card, alert --ask) is never a second card: it is refused, pointing at the request's card
# (one_card). Their yes in chat answers that card too (override --chat-yes: chat_yes.check, as Accept's). Chosen: a
# question is "about" a request when its words name the request's setting (ABOUT, by the words the person reads);
# turned down: merging the question's own card into the request's (two writers of one card) and taking an earlier
# hand-up back on its own (a hand-up's take-back is needs.hand_up_settle's, across lists: the words point at it).

import re as _re

ABOUT = {
    "review_rounds": r"\brounds?\b",
    "review": r"\breview (on|off)\b|\b(turn|switch|set)\w* (its |the )?review (on|off)\b|\bno review\b|\bwithout (a )?review\b",
    "final_check": r"\bfinal[ _-]?check",
    "merge": r"\bmerge\b.*\b(setting|ask me|on its own|when checks pass)\b|\bmerge ?=",
    "decides": r"\bwho decides\b|\bapprovals\b",
    "review_not_green": r"\b(isn't|not) fully green\b",
    "proof": r"\bproof (on|off|needed|setting)\b|\bno proof\b",
}


def names_field(field, texts):
    """Whether these words (a question, its why, its choices) name a task's guarded setting `field`."""
    said = " ".join(" ".join(str(x or "").split()) for x in texts).casefold().replace("’", "'")
    return bool(field in ABOUT and _re.search(ABOUT[field], said))


def about(t, texts):
    """Task t's open requests (asks_of) whose setting these words name: a question about the same change."""
    return [r for r in asks_of(t) if names_field(r["field"], texts)]


def chat_yes_line(ref, rid):
    return f"shepherdr-task override {ref} --request {rid} --chat-yes <their message id>"


def the_one_path(ref, rid):
    """The one path that applies an agent's request: what every refusal of another path names."""
    return (f"ask the person to confirm on its card, or, once they said yes in chat (their Assistant's chat or the "
            f"task's own), run {chat_yes_line(ref, rid)}")


def one_card(s, t, texts, nothing="Nothing was asked."):
    """A question to the developer about task t while its settings request for the same change is open: the words
    pointing at that card (its refusal), else None."""
    rs = about(t, texts)
    if not rs:
        return None
    r = rs[0]
    return (f"{s.name(t)} already asks the person on its settings card to change {NAMES[r['field']]} to "
            f"{value_words(r['field'], r.get('value'))} (request {r['id']}): one question, one place to answer. "
            f"{nothing} To have it apply, {the_one_path(s.ref(t), r['id'])}. A question about something else: ask it "
            "without naming that setting.")


def chat_question(s, t, r):
    """A chat yes to request r on task t (chat_yes.Question): since it was asked, in its Assistant's chat or the task's
    own (its worker's)."""
    from .chat_yes import Question
    return Question(r.get("at") or 0, (f"worker:{s.ref(t)}",), "changed", "the request was made", "--chat-yes")


def confirm(s, t, rid, yes, chat=None):
    """`override <task> --request <id> --yes|--no`, the developer's answer on its card: applies exactly that change,
    or drops it. chat: their yes in chat instead (--chat-yes, checked: chat_yes.check), kept with it. -> (the field,
    its value, the request)."""
    r = next((x for x in asks_of(t) if x["id"] == rid), None)
    if not r:
        raise Fail(f"{s.name(t)} has no such request now (answered already, or replaced by a newer one). Nothing was "
                   "changed.")
    if chat is not None:
        from . import chat_yes
        chat = chat_yes.check(t, chat, question=chat_question(s, t, r))
    t["override_asks"] = [x for x in asks_of(t) if x["id"] != rid]
    if not t["override_asks"]:
        t.pop("override_asks")
    s.dirty = True
    if not yes:
        return r["field"], None, r
    if r["field"] == "merge" and (t.get("auto_merge") or t.get("state") in ("ready", "done")):
        # ready already decided how it merges (auto_merge, its pull request): a Merge set now would show one thing
        # while the earlier one still acts
        raise Stale(f"{s.name(t)} already said ready, so it merges as it was set then: this request no longer applies "
                    "and was dropped. Nothing was changed.")
    from .settings import set_task
    v = r.get("value")
    set_task(t, r["field"], "" if v is None else str(v))
    keep(t, [r["field"]], {"by": "person", "how": "confirmed", "asked_by": r.get("by"), "request": r["id"], "approved": v,
                           "asked_at": r.get("at"), **({"words": r["words"]} if r.get("words") else {}),
                           **({"chat": chat} if chat else {}), "at": now()})
    if r["field"] == "decides":
        decides_now(s, t)
    return r["field"], v, r


def routes(s, t):
    """Who decides a used-up review of task t (review_decide.route): what its brief said, or the person's change since
    (decides_now), the one value its Settings block and its card show too."""
    from .who_decides import decides
    return decides(s, t)[0]


def decides_now(s, t):
    """The person changed task t's Who decides (its own value, or Reset to its settings') after its brief was written:
    from its next decision on it is that, with no new brief. The brief's kept value (who_decides.brief_words) becomes
    it, so routing, its Settings block and its card read one value; what the brief said stays as `was`."""
    kept = t.get("brief_decides")
    if not isinstance(kept, dict):
        if not t.get("agents"):
            return   # no brief yet: its brief takes it when written
        kept = {"was": "unknown"}   # started before Who decides was kept: what its brief said isn't known
    from .who_decides import decides
    v, by = decides(s, t, fresh=True)
    if kept.get("value") == v and kept.get("by") == by:
        return
    t["brief_decides"] = {"value": v, **({"by": by} if by else {}), "changed": now(),
                          "was": kept.get("was") or kept.get("value")}
    s.dirty = True


def describe(t, field):
    """Who set field on task t, in a few words for its Settings line, or None (not its own). Never the agent's quoted
    words: a brief's block is no private view."""
    if field not in (t.get("set") or {}):
        return None
    r = (t.get("overrides") or {}).get(field)
    if not isinstance(r, dict):
        if field == "proof":
            return None   # guarded since 10b part 2 (switch on) and layer 17 (off too); before, its own Proof said no more
        if field == "review_rounds" and t.get("brief_rounds") == (t.get("set") or {}).get(field):
            return "its brief's words, before settings decided"
        if t.get("automation") and field in (t.get("automation_set") or {}):
            return "its schedule's, set before Shepherdr asked the person"
        return "set for this task before Shepherdr asked the person"
    return auth_words(r)


def auth_words(r, private=False, field=None):
    if is_own(r):   # 10b part 2 (#920): plainly, whatever Merge says
        return "set by the Assistant"
    if r.get("how") == "stricter":   # dmalis/shepherdr#882
        return f"set for this task by {r.get('asked_by') or 'an agent'}: it asks more of the developer"
    if r.get("by") == "triage":
        return f"set for this task by Triage: {r.get('rule')}"
    if r.get("by") == "schedule":
        then = auth_words(r["then"]) if isinstance(r.get("then"), dict) else "set before Shepherdr asked the person"
        return f"from its schedule {r.get('title') or ''}".rstrip() + f" ({then.replace(' for this task', '')})"
    if r.get("how") == "confirmed":
        said = f": \"{r['words']}\"" if private and r.get("words") else ""
        req = f", request {r['request']}" if private and r.get("request") else ""
        yes = (f": they said yes to {NAMES[field]} to {value_words(field, r.get('approved'))}"
               if private and field in NAMES and "approved" in r else "")
        chat = r.get("chat") if isinstance(r.get("chat"), dict) else None
        where = "in chat" if chat else "on its card"
        if private and chat and chat.get("words"):
            yes += f", in their words: \"{' '.join(str(chat['words']).split())[:200]}\""
        return (f"set for this task by the person, confirmed {where}{yes} (asked by "
                f"{r.get('asked_by') or 'an agent'}{said}{req})")
    if private and r.get("words"):
        return f"set for this task by the person, in their answer: \"{r['words']}\""
    return "set for this task by the person"


def schedule_sets(a, pairs, s=None):
    """schedule add/edit --set: its guarded pairs (a value, a clear) are the person's; who set each is kept on the
    schedule (`set_by`), for the tasks its runs add. With the switch on (10b part 2), the schedule's own project's
    Assistant sets Review, Review rounds, Final check and Proof itself when Who decides there is the Assistant
    (authority.may_set; s: the schedule's list, for its settings). An agent's: Fail, nothing changed."""
    from .settings import SET_KEYS
    switch = on()
    fields = [f for f in (GUARDED_ON if switch else GUARDED)
              if f in {SET_KEYS.get(str(p).split("=", 1)[0].strip().lower()) for p in pairs or []}]
    if not fields:
        return
    auth = {"by": "person", "how": "direct", "at": now()}
    if switch:
        from . import authority
        who = who_calls()
        if who != authority.DEVELOPER:
            from .who_decides import decides
            space = a.get("space")
            v, why = authority.may_set(fields, space, who, {"decides": decides(s, {"space": space}, fresh=True)[0]
                                                            if s is not None and space else None})
            if v != authority.ASSISTANT:
                raise Fail(f"A schedule's {', '.join(NAMES[f] for f in fields)} {'are' if len(fields) > 1 else 'is'} "
                           "the person's to set: nothing was changed. Add or edit it without those, and the person sets "
                           f"them in Shepherdr (or its tasks follow the settings).{not_own_words(why)}")
            auth = own()
    else:
        from .launch import caller_labels
        if kind(caller_labels()) != "person":
            raise Fail(f"A schedule's {', '.join(NAMES[f] for f in fields)} {'are' if len(fields) > 1 else 'is'} the "
                       "person's to set: nothing was changed. Add or edit it without those, and the person sets them in "
                       "Shepherdr (or its tasks follow the settings).")
    by = a.setdefault("set_by", {})
    for f in fields:
        by[f] = dict(auth)


def from_schedule(t, a):
    """A task a schedule's run added: who set each guarded value it got (Triage's scoring run by its rule, a value set
    before this rule as such)."""
    sets = t.get("set") or {}
    for f in GUARDED_ON:
        if f not in sets or (f == "proof" and f not in (a.get("set_by") or {})):
            continue   # a schedule's Proof is kept only once the switch guarded it (10b part 2)
        then = (a.get("set_by") or {}).get(f)
        if a.get("triage") and f == "review":
            then = {"by": "triage", "rule": "its scoring run reads only, so it has no review"}
        keep(t, [f], {"by": "schedule", "title": a.get("title") or "", "at": now(), **({"then": then} if then else {})})


def triage_rule(t, link=None, why=None):
    """dmalis/shepherdr#235: Triage's own merge=ask on its fix, kept as its rule."""
    link = link or t.get("triage_fix") or {}
    rule = why or ("an outside issue's fix asks you first" if link.get("kind") == "outside"
                   else "Triage › Ask me before merging its fixes")
    keep(t, ["merge"], {"by": "triage", "rule": rule, "at": now()})


# ---- 10b part 2: what the Assistant set, after a move and on the hand-in ------------------------------------------

def setting_words(field, v):
    """"Review off", "Review rounds 3", "Proof on": one of a task's own values, plainly."""
    if field == "review_rounds":
        return f"Review rounds {v}"
    return f"{NAMES.get(field, field)} {v}"


def assistant_set(t):
    """[(field, value)] the task's own Assistant set for it itself (authority.may_set's ASSISTANT), as it holds now."""
    sets, own_ = t.get("set") or {}, t.get("overrides") or {}
    return [(f, sets[f]) for f in GUARDED_ON if f in sets and isinstance(own_.get(f), dict)
            and (is_own(own_[f]) or (own_[f].get("by") == "schedule" and is_own(own_[f].get("then"))))]


def assistant_words(t, short=False):
    """add's and edit's reply (the Start card's settings), and the hand-in: "Review off, set by the Assistant; …"
    (short: "Review off; …", under a heading that says who), with what a move put back to its new folder's settings;
    "" for none."""
    said = [setting_words(f, v) + ("" if short else ", set by the Assistant") for f, v in assistant_set(t)]
    said += [f"{NAMES.get(b.get('field'), b.get('field'))} back to its settings after the move (was "
             f"{b.get('value')}, set by the Assistant: {b.get('why')})" for b in t.get("assistant_set_back") or []
             if isinstance(b, dict)]
    return "; ".join(said)


def after_move(s, t):
    """Task t just moved to another project or folder (edit --space, --move-to; s: its list there): each value its
    Assistant set is checked again against the destination's settings (authority.may_set, as that project's
    Assistant setting it now); one that fails goes back to the destination's setting, kept for the hand-in. -> words
    for the move's reply, "" when nothing went back."""
    from . import authority
    back = []
    for f, v in assistant_set(t):
        ok, why = authority.may_set([f], t.get("space"), f"assistant:{t.get('space')}", set_facts(s, t, t))
        if ok == authority.ASSISTANT:
            continue
        (t.get("set") or {}).pop(f, None)
        (t.get("overrides") or {}).pop(f, None)
        back.append({"field": f, "value": v, "why": authority.NOT_OWN.get(why, why), "at": now()})
    if not back:
        return ""
    if "set" in t and not t["set"]:
        t.pop("set")
    if "overrides" in t and not t["overrides"]:
        t.pop("overrides")
    t["assistant_set_back"] = [b for b in t.get("assistant_set_back") or [] if isinstance(b, dict)
                               and b.get("field") not in {x["field"] for x in back}] + back
    s.dirty = True
    return (" " + "; ".join(f"{NAMES[b['field']]} is back to its settings here ({b['why']}): it was "
                            f"{b['value']}, set by the Assistant" for b in back) + ".")


def with_assistant_note(t, text):
    """ready's details with one line listing what the task's own Assistant set (VISION promise 4): swapped for this
    hand-in's, none when it set nothing."""
    was, said = t.get("assistant_note"), assistant_words(t, short=True)
    if not (was or said):
        return text   # nothing of its own here: the details exactly as written
    body = "\n".join(x for x in str(text or "").split("\n") if x != was).rstrip()   # only its own line goes
    if not said:
        t.pop("assistant_note", None)
        return body or None
    line = t["assistant_note"] = "- Set by the Assistant: " + said
    return f"{body}\n{line}" if body else line


# ---- an extra round ---------------------------------------------------------------------------------------------

def decision(s, t, wait=None):
    """The open review decision a round is for: the wait answered (wait), else the task's open used-up review wait;
    else, when ready's own review check refuses its recorded head, the wait opened now for it (as ready would have).
    -> its id, or None: nothing blocks it (a normal last-fix hand-in). Fail: the wait named is no review decision, or
    a final check is still due (its worker runs it; nothing is decided before it)."""
    if wait:
        if review_wait(t, wait):
            return wait
        raise Fail(f"Wait {wait} on {s.name(t)} isn't its used-up review's decision (shepherdr-task show {s.ref(t)} says "
                   "what it waits on): a round is added only for that. Nothing was added.")
    a = wait_record.open_ask(t)
    if a and a.get("review"):
        return a["id"]
    # its review wait answered just now, open until its worker moves on (answer, then review-more)
    a, w = t.get("ask") if isinstance(t.get("ask"), dict) else {}, wait_record.open_wait(t)
    if a.get("review") and w and w.get("id") == a.get("id"):
        return a["id"]
    if review_records.on(t):
        from .review_decide import final_left
        if review_records.final_check(s, t)[0] and final_left(t):
            raise Fail(f"{s.name(t)}'s Final check is still due: its worker has its last fix checked (reviewed) before "
                       "anything is decided. Nothing was added.")
        wt = t.get("worktree")
        why = review_records.refusal(s, t, wt, review_ledger.review_refusal, review_ledger.carried_over) if t.get("head") else None
        if not why:
            return None
        a = wait_record.open_ask(t)
        if a and a.get("review"):
            return a["id"]
        from .review_decide import wait as open_wait
        t["review_out"] = now()
        return open_wait(s, t, "ready refuses its last commit for its review")["id"]
    if t.get("review_out"):
        w = wait_record.open_wait(t)
        if w and w.get("kind") == "reply" and not wait_record.answered(w):
            return w["id"]
        from .review_decide import wait as open_wait
        return open_wait(s, t, "ready refused it: its review rounds are used")["id"]
    return None


def review_wait(t, wid):
    """Whether wid is task t's used-up review decision (review_decide.wait's ask, open or answered just now)."""
    a = wait_record.open_ask(t)
    if a and a.get("review") and a.get("id") == wid:
        return True
    a, w = t.get("ask") if isinstance(t.get("ask"), dict) else {}, wait_record.open_wait(t)
    return bool(a.get("review") and a.get("id") == wid and w and w.get("id") == wid)


def head_now(t):
    """Task t's newest commit now: its worktree's HEAD (a worker commits without running ready again), else the one
    ready recorded."""
    import os
    from .base import git
    wt = t.get("worktree")
    if wt and os.path.isdir(wt):
        ok, head, _ = git(wt, "rev-parse", "HEAD")
        if ok and head:
            return head
    return t.get("head")


def final_due(s, t):
    """Whether a final check is still due on task t: Final check on, one left (review_decide.final_left), and its
    newest commit now newer than its last review record (a commit after a decision's wait: ready asks for that
    check)."""
    from .review_decide import final_left
    if not (review_records.on(t) and review_records.final_check(s, t)[0] and final_left(t)):
        return False
    recs = review_records.records(t)
    head, last = head_now(t), (recs[-1].get("head") if recs else None)
    return bool(head and last and head != last)


def still_blocks(s, t):
    """Whether review still holds task t's newest commit, as ready's own check reads it now (review_records.refusal),
    run on a copy: a wait it would open or a mark it would make is not kept. A task whose reviews Herdr doesn't record:
    True (nothing to read it by)."""
    import copy
    if not review_records.on(t):
        return True
    t2 = copy.deepcopy(t)
    t2["head"] = head_now(t)
    if not t2["head"]:
        return False
    return bool(review_records.refusal(s, t2, t.get("worktree"), review_ledger.review_refusal, review_ledger.carried_over))


def settle_stale(t, wid):
    """A review wait whose hold is gone, closed as settled by Herdr: answered "settled" (wait_record.settle_answered),
    its hand-up taken back so no card shows it, its ask's outcome kept, the task out of Needs you' review list. A
    review that holds again later opens a new wait (review_decide.wait: this one is answered)."""
    at = now()
    w = wait_record.open_wait(t)
    if w and w.get("id") == wid and not wait_record.answered(w):
        wait_record.settle_answered(w, "settled", at)
        if isinstance(w.get("up"), dict) and not w["up"].get("settled"):
            w["up"]["settled"] = at
    a = t.get("ask") if isinstance(t.get("ask"), dict) else None
    if a and a.get("id") == wid and not a.get("outcome"):
        a["outcome"] = {"how": "settled", "at": at, "by": "herdr"}
    t.pop("review_out", None)


def plan(s, t, labels, wait=None, recommend=None):
    """review-more / answer --review-more, once its own checks passed (all rounds used): who may add this round and
    what it spends. -> the grant to keep. Fail when it may not; Capped (saved: its hand-up) at the allowance."""
    who = kind(labels)
    if who == "person":
        return {"by": "person", "how": "direct", "at": now(), **({"for": wait} if wait else {})}
    if who != "assistant":
        raise Fail("A task's own agent can't add review rounds: say why in your chat and end your turn; your Assistant decides.")
    wid = decision(s, t, wait)
    if not wid:
        raise Fail(f"Nothing about {s.name(t)}'s review waits for a decision: its rounds are used and ready takes its "
                   "last commit (its details say it wasn't reviewed again). Nothing was added.")
    if final_due(s, t):
        raise Fail(f"{s.name(t)}'s Final check is still due: its last commit is newer than its last review, and its "
                   "worker has it checked (reviewed) before anything is decided. Nothing was added.")
    if not still_blocks(s, t):
        # its decision settled since the wait opened (a follow-up issue taken, Final check turned off, a fix that
        # passed): ready takes its commit, so there is nothing to add a round for or to ask; its wait is closed
        settle_stale(t, wid)
        s.dirty = True
        raise Stale(f"{s.name(t)}'s review no longer holds ready, so its review decision (wait {wid}) is closed as "
                    "settled: nothing to add a round for, and nothing went to the person. Nothing was added.")
    if any(g.get("for") == wid for g in grants(t)):
        raise Fail(f"{s.name(t)} already has a round added for this decision (wait {wid}): nothing more was added.")
    from .review_decide import route
    n, _ = allowance(s, t)
    used = len(assistant_grants(t))
    tap = (" If they asked you for it, they add it there with one tap; a follow-up issue stays yours to answer as they "
           "say.")
    gone = Fail(f"{s.name(t)}'s review decision (wait {wid}) is no longer open, so nothing could go to the person and "
                "nothing was added: shepherdr-task show says what it waits on now.")
    if route(s, t) == "person":
        wid = escalate(s, t, wid, n, recommend)
        if not wid:
            raise gone
        raise Capped(f"{s.name(t)}'s questions are the person's (its Who decides), so you add no round to it: the "
                     f"decision is on their card with your recommendation (wait {wid}, still open). Nothing was added."
                     + tap)
    if used >= n:
        wid = escalate(s, t, wid, n, recommend)
        if not wid:
            raise gone
        raise Capped(f"{s.name(t)}: the settings let you add {'no' if n == 0 else f'at most {n}'} review "
                     f"round{'' if n == 1 else 's'} to a task ({used} added), so no round was added. The decision went "
                     f"to the person as one question with your recommendation (wait {wid}, still open): they answer it "
                     "on its card, and the task's worker hears it from there." + tap)
    return {"by": "assistant", "n": used + 1, "of": n, "for": wid, "at": now()}


def keep_grant(t, grant):
    t.setdefault("round_grants", []).append(grant)


def escalate(s, t, wid, n, recommend=None):
    """The same decision handed up to the developer at once, the Assistant's recommendation first (hand_up.mark on
    its open wait, its choices bound to it). -> the wait on the person's card now, or None. An earlier hand-up of that
    wait they took back (a choice that went to Shepherdr's chat) is a new question again: this one is theirs. A wait
    answered already (its answer didn't settle the review, which still holds ready) can take no card answer: the
    decision gets a fresh wait (review_decide.wait), and that one goes up."""
    from . import hand_up
    from .review_decide import CHOICES
    w = wait_record.open_wait(t)
    if w and w.get("id") == wid and wait_record.answered(w):
        from .review_decide import wait as review_wait_
        wid = review_wait_(s, t, "its review still holds ready after its answer")["id"]
        w = wait_record.open_wait(t)
    if w and w.get("id") == wid and isinstance(w.get("up"), dict) and w["up"].get("settled"):
        w.pop("up")
    rec = " ".join(str(recommend or "").split())[:200]
    # the app's words: it names the Assistant Shepherdr (docs/develop.md)
    why = f"Shepherdr recommends: add a review round{': ' + rec if rec else ''}."
    q = ((t.get("ask") or {}).get("q") or "") if isinstance(t.get("ask"), dict) else ""
    if "Its findings:" in q:
        why += " Its findings:" + q.split("Its findings:", 1)[1]
    what = (f"Review is used up and Shepherdr may add no more rounds ({len(assistant_grants(t))} of {n}): add one?"
            if n else "Review is used up: add a review round?")
    handed, _ = hand_up.mark([t], secrets.token_hex(4), what, why=why, choices=CHOICES, wait=wid)
    if not handed:
        return None
    bind_acts(t, wid)
    s.dirty = True
    return wid


def bind_acts(t, wid):
    """Which of a review wait's hand-up choices Herdr does itself, bound to that wait: the card runs them as the
    developer (answer --wait <id> --review-more / --final-check off), never as chat words."""
    w = wait_record.open_wait(t)
    if w and w.get("id") == wid and isinstance(w.get("up"), dict):
        w["up"]["acts"] = {c: a for c, a in ACTS.items() if c in (w["up"].get("choices") or [])}


def show_lines(t):
    """shepherdr-task show's lines (a private view): who set each of the task's own guarded values, the person's yes with
    the agent's words and when, and the changes still waiting for them."""
    import time

    def when(ms):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ms / 1000)) if isinstance(ms, (int, float)) and ms else ""
    out = []
    for f in GUARDED:
        r = (t.get("overrides") or {}).get(f)
        if isinstance(r, dict) and f in (t.get("set") or {}):
            at = when(r.get("at"))
            out.append(f"{NAMES[f]}: {auth_words(r, private=True, field=f)}" + (f", {at}" if at else ""))
    for r in asks_of(t):
        said = f": \"{r['words']}\"" if r.get("words") else ""
        out.append(f"asks the person: {NAMES[r['field']]} to {value_words(r['field'], r.get('value'))} (request "
                   f"{r['id']}, by {r.get('by') or 'an agent'}{said})")
    return out


def rounds_words(t):
    """The Review rounds line's note on what was added: " (1 added by the Assistant (1 of 2); 1 added by you)"."""
    more = int(t.get("review_rounds_added") or 0)
    if not more:
        return ""
    gs = grants(t)[-more:]
    parts = [f"added by the Assistant ({g.get('n')} of {g.get('of')})" if g.get("by") == "assistant" else
             "added by the person" for g in gs]
    legacy = more - len(gs)
    if legacy > 0:
        parts.insert(0, f"{legacy} added before Shepherdr kept who added {'it' if legacy == 1 else 'them'}")
    return f" ({'; '.join(parts)})"


# ---- the Assistant's settings note ------------------------------------------------------------------------------

def row(cfg):
    """assistant_settings.rows' line: (key, label, text, value, parts)."""
    n = count((cfg.get("tasks") or {}).get(KEY))
    other = ("A task's Review, rounds, Final check, Proof, Merge or Approvals change only on the person's yes: run "
             "add/edit --set as they asked, confirmed on its card")
    from .who_decides import ASSISTANT, DEFAULT, value_of
    if on() or (value_of((cfg.get("tasks") or {}).get("decides")) or DEFAULT) == ASSISTANT:
        # 10b part 2 (#920), and #603: Approvals Auto, the settlement switch on or off. Short: the note's room
        other = ("You set a task's Review, rounds, Final check and Proof yourself "
                 "(add/edit --set) under Auto, before ready: no card, listed as yours. Merge, Approvals and "
                 "When review isn't fully green stay the person's: edit --set as asked, confirmed on its card")
    if n:
        # dmalis/shepherdr#730: an older setting, kept only for tasks started before the landing switches (allowance)
        text = ("only for a task started before When review isn't fully green (an older setting, kept for those): "
                f"you may add up to {n} more review round{'s' if n > 1 else ''} to it yourself (review-more or answer "
                "--review-more, one per decision), only once its rounds are used, you decide its questions and a "
                "review decision blocks it: for those rounds this replaces \"add a round only when the person asks\". "
                f"Past them the decision goes to the person as one question with your recommendation. {other}")
    else:
        text = f"none. {other}"   # short: the note's room (the used-up review's own request says where it goes)
    return ("extra_rounds", LABEL, text, str(n), [("tasks", KEY)])


# ---- `shepherdr-task override`: the developer's answer to a request -------------------------------------------------

def withdraw(args):
    """Layer 8 (#832): `override <task> --request <id> --withdraw`, the agent that asked takes its request back (from
    its own terminal too: a withdrawal only takes a card away, it changes no setting). Its card closes."""
    from .store import open_store
    from .output import say, view
    with open_store(args) as s:
        t = s.find(args.id)
        r = next((x for x in asks_of(t) if x["id"] == args.request), None)
        if not r:
            raise Fail(f"{s.name(t)} has no such request now (answered already, withdrawn, or replaced by a newer one). "
                       "Nothing was changed.")
        if not mine(r, asked_as()):
            raise Fail(f"Request {r['id']} was made by {r.get('by') or 'another agent'}: only the agent that asked takes it "
                       "back, and the developer answers it on its card. Nothing was changed.")
        t["override_asks"] = [x for x in asks_of(t) if x["id"] != args.request]
        if not t["override_asks"]:
            t.pop("override_asks")
        s.dirty = True
        out = view(s, t)
    say(args, {**out, "field": r["field"], "withdrawn": True},
        f"{s.name(t)}: request {r['id']} ({NAMES[r['field']]} to {value_words(r['field'], r.get('value'))}) withdrawn: "
        "its card is gone and the settings stay.")


def cmd_override(args):
    """The developer confirms (--yes) or declines (--no) a request an agent made to change one of a task's guarded
    settings: Shepherdr's app runs it from the task's card. Refused from any herdr-core terminal."""
    from .feedback_page import in_agent_terminal
    from .store import open_store
    from .output import say, view
    if getattr(args, "withdraw", False):
        return withdraw(args)
    chat = getattr(args, "chat_yes", None)
    if chat is not None:
        # the developer's yes in chat: their Assistant names it, and Shepherdr checks it is theirs (chat_yes.check)
        if args.no:
            raise Fail("--chat-yes is the person's yes in chat: it never declines. Their no is on its card. Nothing was "
                       "changed.")
        args.yes = True
    elif in_agent_terminal():
        raise Fail(f"Only the person answers a task's settings request: {the_one_path(args.id, args.request)}. Nothing "
                   "was changed.")
    if bool(args.yes) == bool(args.no):
        raise Fail("override takes --request <id> and --yes, --no or --chat-yes <message id>.")
    from .answer_first import review_settings, settings_note
    with open_store(args) as s:
        t = s.find(args.id)
        before = review_settings(s, t, [f"{f}=" for f in GUARDED]) if t.get("state") == "running" else None
        field, v, r = confirm(s, t, args.request, bool(args.yes), chat=chat)
        said, address = settings_note(s, t, before) if args.yes else ("", None)
        out = view(s, t)
    if address:
        from .news import held_pass
        held_pass({}, only={address})
    how = "as the person said yes in chat" if chat is not None else "as you confirmed"
    say(args, {**out, "field": field, "value": v, "applied": bool(args.yes)},
        (f"{s.name(t)}: {NAMES[field]} is now {value_words(field, v)} for this task, {how}.{said}" if args.yes
         else f"{s.name(t)}: {NAMES[field]} stays as its settings say."))
