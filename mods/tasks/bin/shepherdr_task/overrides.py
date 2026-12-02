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

Nothing here reads a screen or types into an agent: it writes the task list (AGENTS.md "Nothing that risks a ban")."""

import secrets

from .base import Fail, now
from . import wait_record, review_records, review_ledger

KEY = "assistant_rounds"
MAX = 3   # the row's choices, None to 3 (web/shared/overrides.ts)
LABEL = "Rounds the Assistant may add"
GUARDED = ("review", "review_rounds", "final_check", "merge", "decides", "review_not_green")   # #730: the last one too
# the Settings block's label of each (settings.task_settings)
FIELD_OF = {"Review": "review", "Review rounds": "review_rounds", "Final check": "final_check", "Merge": "merge",
            "Who decides": "decides", "When review isn't fully green": "review_not_green"}
NAMES = {"review": "Review", "review_rounds": "Review rounds", "final_check": "Final check", "merge": "Merge",
         "decides": "Who decides", "review_not_green": "When review isn't fully green"}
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
    guarded = any(SET_KEYS.get(p.split("=", 1)[0].strip().lower()) in GUARDED for p in sets)
    if guarded or other or rest[:1] in (["review-more"], ["override"]):
        return ("A task's Review, Review rounds, Final check, Merge, Who decides or When review isn't fully green, and its "
                "extra rounds, are changed on "
                "the machine that has the task, from your own terminal there (another machine can't tell who asked). "
                "Nothing was sent.")
    return None


# ---- a task override --------------------------------------------------------------------------------------------

def changes(before, after):
    """The guarded fields whose task value an edit changes: set, cleared back to Settings' or written as it is now."""
    b, a = before.get("set") or {}, after.get("set") or {}
    return [f for f in GUARDED if (f in a or f in b) and (a.get(f) != b.get(f) or (f in a and f not in b))]


def trial(s, t, args, space=None):
    """add/edit's --set pairs tried on a copy of task t ({} for a new one). -> (the guarded fields it touches, the
    copy)."""
    import copy
    from .settings import SET_KEYS, set_opts
    t2 = copy.deepcopy(t or {})
    set_opts(t2, args, s, space)
    fields = changes(t or {}, t2)
    # a pin: --set of a value the task already holds, written again, is the person's too
    for pair in getattr(args, "set", None) or []:
        f = SET_KEYS.get(str(pair).split("=", 1)[0].strip().lower())
        if f in GUARDED and f not in fields:
            fields.append(f)
    return [f for f in GUARDED if f in fields], t2


def named(args):
    """The guarded fields add/edit's --set pairs name (by any alias), a pin of the value it holds now too."""
    from .settings import SET_KEYS
    got = {SET_KEYS.get(str(p).split("=", 1)[0].strip().lower()) for p in getattr(args, "set", None) or []}
    return [f for f in GUARDED if f in got]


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


def check_edit(args):
    """edit, before it moves, saves or tells anything: its guarded --set pairs are the person's. -> their authority
    (None: it names none). An agent's: Asked, its requests for the person saved, nothing else changed."""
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
        raise request(s, t, fields or named(args), t2, labels, getattr(args, "why", None))


def after_set(was, t, args, auth, s=None):
    """edit/add, once its --set pairs are on task t (was: its `set` before): who set each guarded one it touched."""
    if not auth:
        return
    fields = [f for f in GUARDED if f in changes({"set": was}, t) or f in named(args)]
    keep(t, fields, auth)
    if s is not None and "decides" in fields:
        decides_now(s, t)


def guard_new(s, t, args):
    """add's guarded --set pairs on new task t, already applied: the person's stay theirs; Triage's merge=ask on its
    fix is its rule; an agent's are taken off and asked of the person on its card. -> words for add's reply."""
    fields = named(args)
    if not fields:
        return ""
    from . import triage_fix
    if triage_fix.adding() and "merge" in fields and (t.get("set") or {}).get("merge") == "ask":
        triage_rule(t, triage_fix.adding())
        fields.remove("merge")
        if not fields:
            return ""
    from .launch import caller_labels
    labels = caller_labels()
    if kind(labels) == "person":
        keep(t, fields, {"by": "person", "how": "direct", "at": now()})
        return ""
    import copy
    t2 = copy.deepcopy(t)
    for f in fields:
        (t.get("set") or {}).pop(f, None)
    if "set" in t and not t["set"]:
        t.pop("set")
    if stricter(s, t, t2, fields):   # dmalis/shepherdr#882: asks more of the developer: kept, as the agent's
        if t2.get("set"):
            t["set"] = t2["set"]
        keep(t, fields, agents(labels))   # a cleared Merge on a new task (Settings' value): nothing to keep
        return ""
    asked = request(s, t, fields, t2, labels, getattr(args, "why", None), new=True)
    return str(asked)


def authority(labels, what):
    """The developer's direct authority for a change, or Fail for an agent."""
    if kind(labels) == "person":
        return {"by": "person", "how": "direct", "at": now()}
    raise Fail(what)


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


def request(s, t, fields, t2, labels, words=None, new=False):
    """An agent's guarded change: kept on task t as one request per field for the developer to confirm (its card),
    nothing else changed. -> Asked (saved: the requests), to raise; new: add's, which adds it without them."""
    said = " ".join(str(words or "").split())   # kept whole (dmalis/shepherdr#598)
    asks = [r for r in t.get("override_asks") or [] if isinstance(r, dict) and r.get("field") not in fields]
    made = []
    for f in fields:
        r = {"id": secrets.token_hex(6), "field": f, "value": (t2.get("set") or {}).get(f), "by": asker(labels),
             "at": now(), **({"words": said} if said else {})}
        asks.append(r)
        made.append(r)
    t["override_asks"] = asks
    s.dirty = True
    what = "; ".join(f"{NAMES[r['field']]} to {value_words(r['field'], r['value'])}" for r in made)
    if new:
        return Asked(f"Its {', '.join(NAMES[f] for f in fields)} {'are' if len(fields) > 1 else 'is'} the person's to "
                     f"change, so it follows the settings: its card asks them to change {what} (request "
                     f"{', '.join(r['id'] for r in made)}), and it applies once they confirm.")
    return Asked(f"Only the person changes a task's {', '.join(NAMES[f] for f in fields)}: nothing in this edit was "
                 f"changed. {s.name(t)} now asks them on its card to change {what} "
                 f"(request {', '.join(r['id'] for r in made)}); once they confirm, it applies, and its worker is "
                 "told. Run the rest of your edit again without those settings.")


def asks_of(t):
    return [r for r in t.get("override_asks") or [] if isinstance(r, dict) and r.get("id") and r.get("field") in GUARDED]


def confirm(s, t, rid, yes):
    """`override <task> --request <id> --yes|--no`, the developer's answer on its card: applies exactly that change,
    or drops it. -> (the field, its value, the request)."""
    r = next((x for x in asks_of(t) if x["id"] == rid), None)
    if not r:
        raise Fail(f"{s.name(t)} has no such request now (answered already, or replaced by a newer one). Nothing was "
                   "changed.")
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
                           "asked_at": r.get("at"), **({"words": r["words"]} if r.get("words") else {}), "at": now()})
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
        if field == "review_rounds" and t.get("brief_rounds") == (t.get("set") or {}).get(field):
            return "its brief's words, before settings decided"
        if t.get("automation") and field in (t.get("automation_set") or {}):
            return "its schedule's, set before Shepherdr asked the person"
        return "set for this task before Shepherdr asked the person"
    return auth_words(r)


def auth_words(r, private=False, field=None):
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
        return (f"set for this task by the person, confirmed on its card{yes} (asked by "
                f"{r.get('asked_by') or 'an agent'}{said}{req})")
    if private and r.get("words"):
        return f"set for this task by the person, in their answer: \"{r['words']}\""
    return "set for this task by the person"


def schedule_sets(a, pairs):
    """schedule add/edit --set: its guarded pairs (a value, a clear) are the person's; who set each is kept on the
    schedule (`set_by`), for the tasks its runs add. An agent's: Fail, nothing changed."""
    from .settings import SET_KEYS
    fields = [f for f in GUARDED if f in {SET_KEYS.get(str(p).split("=", 1)[0].strip().lower()) for p in pairs or []}]
    if not fields:
        return
    from .launch import caller_labels
    if kind(caller_labels()) != "person":
        raise Fail(f"A schedule's {', '.join(NAMES[f] for f in fields)} {'are' if len(fields) > 1 else 'is'} the "
                   "person's to set: nothing was changed. Add or edit it without those, and the person sets them in "
                   "Shepherdr (or its tasks follow the settings).")
    by = a.setdefault("set_by", {})
    for f in fields:
        by[f] = {"by": "person", "how": "direct", "at": now()}


def from_schedule(t, a):
    """A task a schedule's run added: who set each guarded value it got (Triage's scoring run by its rule, a value set
    before this rule as such)."""
    sets = t.get("set") or {}
    for f in GUARDED:
        if f not in sets:
            continue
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
    other = ("Any change of a task's Review, Review rounds, Final check, Merge or Who decides (add/edit --set, answer "
             "--final-check) is the person's: run edit --set as they asked and Herdr asks them to confirm it on the "
             "task's card (it applies once they do); without that the settings decide")
    if n:
        # dmalis/shepherdr#730: an older setting, kept only for tasks started before the landing switches (allowance)
        text = ("only for a task started before When review isn't fully green (an older setting, kept for those): "
                f"you may add up to {n} more review round{'s' if n > 1 else ''} to it yourself (review-more or answer "
                "--review-more, one per decision), only once its rounds are used, you decide its questions and a "
                "review decision blocks it: for those rounds this replaces \"add a round only when the person asks\". "
                f"Past them the decision goes to the person as one question with your recommendation. {other}")
    else:
        text = ("none: a task's extra review rounds are the person's (its used-up review goes to them as one question, "
                f"with your recommendation, when you ask for one). {other}")
    return ("extra_rounds", LABEL, text, str(n), [("tasks", KEY)])


# ---- `shepherdr-task override`: the developer's answer to a request -------------------------------------------------

def cmd_override(args):
    """The developer confirms (--yes) or declines (--no) a request an agent made to change one of a task's guarded
    settings: Shepherdr's app runs it from the task's card. Refused from any herdr-core terminal."""
    from .feedback_page import in_agent_terminal
    from .store import open_store
    from .output import say, view
    if in_agent_terminal():
        raise Fail("Only the person answers a task's settings request, on its card in Shepherdr's app. Nothing was changed.")
    if bool(args.yes) == bool(args.no):
        raise Fail("override takes --request <id> and --yes or --no.")
    from .answer_first import review_settings, settings_note
    with open_store(args) as s:
        t = s.find(args.id)
        before = review_settings(s, t, [f"{f}=" for f in GUARDED]) if t.get("state") == "running" else None
        field, v, r = confirm(s, t, args.request, bool(args.yes))
        said, address = settings_note(s, t, before) if args.yes else ("", None)
        out = view(s, t)
    if address:
        from .news import held_pass
        held_pass({}, only={address})
    say(args, {**out, "field": field, "value": v, "applied": bool(args.yes)},
        (f"{s.name(t)}: {NAMES[field]} is now {value_words(field, v)} for this task, as you confirmed.{said}" if args.yes
         else f"{s.name(t)}: {NAMES[field]} stays as its settings say."))
