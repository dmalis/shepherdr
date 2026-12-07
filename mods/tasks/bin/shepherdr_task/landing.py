"""A handed-in task lands by the repo's switches, and waits only for what is the person's (dmalis/shepherdr#730, slice 2;
docs/specs/last-mile.md, "Slice 2 as built").

The one policy for whether a handed-in task's merge goes ahead: ready (hand_in.finalize, review_records.refusal),
every merge Herdr asks GitHub for (merge_guard.pr_merge, which _merge_now, the tick and Accept all go through),
Accept's caller guard (merge_gate.cmd_accept) and the merge queue (tick.refuse_queue) all ask it. Its answer is one of:

- **land**: Merge goes ahead as the repo says (on its own, after checks), with its landing record.
- **a targeted fix**: once per run, the deciding Assistant may ask its worker for one fix; no review round runs for it.
- **a visible wait**: for the person (their card: what is theirs, below) or On hold (the Assistant couldn't decide).

The holds that are the person's, whatever the switches, in this order:
1. a reviewer its provider refused, or one skipped on the person's word, or a hand-in without review (#548, #730);
2. Ask me first: a reviewer names one of `tasks.ask_first_for`'s items (or the built-in one, anything that could get an
   agent or provider account banned, while Ban risk is Ask me) on its `Ask me first:` line, or gave no such line; or
   that list is set and no reviewer verdict speaks for the commit. Words the list doesn't hold, and ban risk under My
   Assistant decides, are its Assistant's landing decision; ban risk under Off holds nothing, said so (whose());
3. the vision file (vision_hold.py); 4. missing required proof (proof_hold.py); 5. Merge = Ask me first.

Then the review result: passed lands. Not fully green (the rounds are used and a must-fix is left, or the last fix
after them was never reviewed) goes by `tasks.review_not_green`:
- `decides` (the default): one decision request to the task's Assistant, as its typed wait, at ready (while the task
  still runs): Merge, Merge and file a follow-up, or One targeted fix (then fresh checks and a new decision on the new
  commit; a second fix is never offered: Put it on hold instead). It is bound to the commit and the pull request's base
  branch: a new push or a new base asks again, but a rebase that leaves the task's own changes as they were keeps it
  (carry_rebase, dmalis/shepherdr#832).
- `ask`: the person's card, as before (Add a review round, Move it to a follow-up issue, Merge anyway).
- `merge`: merges anyway, which waives only the review result: every hold above still holds.

Every merge writes its landing record first, on the task and in its pull request's description (its own marked part):
what review covered, what was deferred ("#n", or "filing pending" until GitHub confirms it), who merged.

Tasks started before this (no `landing_v`) finish under their old path: the risk line (review_risk.py), Final check
and the Assistant's extra rounds, as their briefs said. Nothing here starts, reads or types into an agent: it writes the
task list and asks GitHub what the merge path already asks (AGENTS.md "Nothing that risks a ban")."""

import hashlib
import os
import re
import secrets

from .base import Fail, git, now
from .settings import merge_policy, review_limits
from . import review_ledger, review_records, wait_record, proof_hold, vision_hold, review_risk

V = 2

# ---- the switches -----------------------------------------------------------------------------------------------

NOT_GREEN_KEY, NOT_GREEN_LABEL = "review_not_green", "When review isn't fully green"
SHEPHERDR_DECIDES = "decides"   # When review isn't fully green: Shepherdr decides
NOT_GREEN_DEFAULT = SHEPHERDR_DECIDES
NOT_GREEN_VALUES = {"decides": "decides", "shepherdr decides": "decides", "assistant": "decides", "decide": "decides",
                    "ask": "ask", "ask me": "ask", "ask me first": "ask", "person": "ask",
                    "merge": "merge", "merge anyway": "merge", "anyway": "merge"}
NOT_GREEN_WORDS = {
    "decides": "Shepherdr decides: once the rounds are used and a must-fix is left or the last fix wasn't reviewed, your "
               "Assistant decides at ready (merge, merge and file a follow-up, or one targeted fix), never you asking",
    "ask": "ask the person: once the rounds are used and a must-fix is left or the last fix wasn't reviewed, it waits for "
           "them at ready",
    "merge": "merge anyway: once the rounds are used it merges as Merge says, the last fix unreviewed or a must-fix left "
             "(said in its landing record); the holds that are the person's still hold"}
ASK_FIRST_KEY, ASK_FIRST_LABEL = "ask_first_for", "Ask me first for"
BUILT_IN = "anything that could get an agent or provider account banned (AGENTS.md)"
# #1173: what the built-in item names, said in every reviewer's prompt (prompt_words), and the explicit flag it asks for
BUILT_IN_NAMES = ("only a change to how an agent signs in, its tokens, its config files, driving its screens or its plan "
                  "usage; plain application code that does none of these isn't one")
BAN_FLAG = "ban risk: <what in this change does it>"
ITEM_MAX, ITEMS_MAX = 120, 12
# dmalis/shepherdr#730: who decides a reviewer's ban-risk flag (the built-in item): the person (ask, the default) or
# the task's Assistant, as its landing decision (decides). The Assistant's --land hold still puts it On hold for them.
# dmalis/shepherdr#801: or off: the built-in item leaves Ask me first (no reviewer is asked about it, nothing holds or
# is decided for it, the hand-in says nothing of it); the person's own items still hold.
BAN_KEY, BAN_LABEL, BAN_DEFAULT = "ban_risk", "Ban risk", "decides"   # #603: Prototype's
BAN_OLD = "ask"   # what a brief kept before the Ban risk switch existed ran under (ban_risk keeps it)
BAN_VALUES = {"ask": "ask", "ask me": "ask", "person": "ask",
              "decides": "decides", "assistant": "decides", "my assistant decides": "decides", "decide": "decides",
              "off": "off"}
BAN_WORDS = {"ask": "ask the person: a change a reviewer flags as a possible ban risk waits for their Accept",
             "decides": "your Assistant decides: a change a reviewer flags as a possible ban risk goes to the "
                        "Assistant as its landing decision, its reviewer's ban-risk line first; its hold is the "
                        "person's",
             "off": "off: no ban-risk check, reviewers aren't asked about it and nothing waits for it"}
# the built-in item as reviewers write it: "banned" (an account banned) or "ban risk"; a bare "ban" ("ban appeals") is
# no form of it, so it stays the person's
BAN_RE = re.compile(r"\bbanned\b|\bban[- ]risks?\b", re.I)
QUOTES = "\"'`“”‘’«»"


def new(t):
    """Whether task t goes by this policy (started with it), or finishes under its old path."""
    return (t or {}).get("landing_v") == V


def covers(t):
    """Whether task t goes, or will go, by this policy: stamped, or never briefed yet (its first brief stamps it)."""
    return new(t) or not isinstance((t or {}).get("brief_review"), dict) and "brief_final_check" not in (t or {})


def stamp(t, fresh):
    """At its brief (settings.keep_review): a task's first brief takes this policy; a task started before keeps its
    old path until it finishes, whatever brief it gets after."""
    if fresh or new(t):
        t["landing_v"] = V


def not_green_of(v, loose=False):
    v = " ".join(str(v).lower().split()) if isinstance(v, str) else ""
    return NOT_GREEN_VALUES.get(v) if loose else v if v in NOT_GREEN_WORDS else None


def items_of(v):
    """A settings value as its list of short phrases (a list, or one phrase per line or comma); anything else: []."""
    if isinstance(v, str):
        v = [x for line in v.splitlines() for x in line.split(",")]
    if not isinstance(v, list):
        return []
    out = []
    for x in v:
        x = " ".join(str(x).split())[:ITEM_MAX] if isinstance(x, (str, int, float)) and not isinstance(x, bool) else ""
        if x and x.lower() not in (y.lower() for y in out):
            out.append(x)
    return out[:ITEMS_MAX]


def _layered(s, t, space, key, read, default):
    try:
        from .settings import by_layer, settings_for
        space = space or (t or {}).get("space")
        raw = (settings_for(s, space).get("tasks") or {}).get(key)
        v = read(raw)
        if v in (None, []):
            return default, None
        return v, by_layer(s, space, "tasks", key, raw, object())
    except Exception:  # noqa: BLE001: a settings file that can't be read keeps the default
        return default, None


def not_green(s, t=None, space=None):
    """(value, by): the task's own --set review_not_green, else its brief's (kept at ready, so a change later is for
    tasks added later), else tasks.review_not_green (its repo's, then Everywhere's), else NOT_GREEN_DEFAULT."""
    if own := not_green_of(((t or {}).get("set") or {}).get(NOT_GREEN_KEY)):
        return own, "task"
    kept = (t or {}).get("brief_landing") or {}
    if not_green_of(kept.get("not_green")):
        return kept["not_green"], kept.get("not_green_by")
    return _layered(s, t, space, NOT_GREEN_KEY, not_green_of, NOT_GREEN_DEFAULT)


def ban_of(v, loose=False):
    v = " ".join(str(v).lower().split()) if isinstance(v, str) else ""
    return BAN_VALUES.get(v) if loose else v if v in BAN_WORDS else None


def ban_risk(s, t=None, space=None):
    """(value, by): a ban-risk flag's: "ask" (the person, default), "decides" (the Assistant), "off" (nobody, #801).
    Its brief's, else the repo's, else Everywhere's: the person's own Settings only, never a task's --set, so no agent
    can loosen it for itself. A brief kept before this switch existed (no ban_risk in it) keeps Ask me, its value then."""
    kept = (t or {}).get("brief_landing")
    if isinstance(kept, dict):
        return (kept["ban_risk"], kept.get("ban_risk_by")) if ban_of(kept.get("ban_risk")) else (BAN_OLD, None)
    return _layered(s, t, space, BAN_KEY, ban_of, BAN_DEFAULT)


def ask_first(s, t=None, space=None):
    """(items, by): the person's own Ask me first items for this task (its brief's, else its settings'), [] by default.
    The built-in item (BUILT_IN) isn't one of them: every reviewer is asked about it unless Ban risk is off (items_all)."""
    kept = (t or {}).get("brief_landing") or {}
    if isinstance(kept.get("ask_first"), list):
        return items_of(kept["ask_first"]), kept.get("ask_first_by")
    return _layered(s, t, space, ASK_FIRST_KEY, items_of, [])


def keep(s, t, space=None):
    """Its brief's two switches, kept on the task (as keep_review keeps Review): what its brief said holds while it
    runs, a later change is for tasks added later."""
    t.pop("brief_landing", None)
    v, by = not_green(s, t, space)
    items, iby = ask_first(s, t, space)
    ban, bby = ban_risk(s, t, space)
    t["brief_landing"] = {"not_green": v, **({"not_green_by": by} if by else {}), "ask_first": items,
                          **({"ask_first_by": iby} if iby else {}), "ban_risk": ban,
                          **({"ban_risk_by": bby} if bby else {})}


def lines(s, t, space=None):
    """The Settings block's lines: [(label, text, value, by)]. Ban risk off with no items of the person's: no Ask me
    first line, as no reviewer is asked for one."""
    v, by = not_green(s, t, space)
    items, iby = ask_first(s, t, space)
    ban, bby = ban_risk(s, t, space)
    first = "; ".join(items) if ban == "off" else \
        ("; ".join(items) + f"; and always {BUILT_IN}") if items else f"only {BUILT_IN}"
    asked = [(ASK_FIRST_LABEL, f"{first}: each reviewer says which its change touches (its Ask me first line), and one "
                               "it names waits for the person's Accept" + ("; ban risk as Ban risk says" if ban == "decides"
                                                                           else ""), items, iby)] if first else []
    return [(NOT_GREEN_LABEL, NOT_GREEN_WORDS[v], v, by), *asked, (BAN_LABEL, BAN_WORDS[ban], ban, bby)]


def items_all(s, t):
    """What each reviewer is asked about: the built-in item while Ban risk isn't off, then the person's own."""
    return [*([] if ban_risk(s, t)[0] == "off" else [BUILT_IN]), *ask_first(s, t)[0]]


# ---- the reviewer's Ask me first line ---------------------------------------------------------------------------

PROMPT_LINE = "Ask me first:"


def prompt_words(s, t):
    """The reviewer prompt's lines for it (review_records.prompt_for), before its verdict line: "" when it has none to
    ask (Ban risk off, and no items of the person's)."""
    items = items_all(s, t)
    if not items:
        return ""
    listed = "\n".join(f"- {x}: {BUILT_IN_NAMES}; name it as `{BAN_FLAG}`" if x == BUILT_IN else f"- {x}"
                       for x in items)
    return (f"The person wants to see these before they merge, whatever else is fine:\n{listed}\nEnd your answer with "
            f"a line `{PROMPT_LINE} <the items above this change touches, in their words, separated by ;>` or `"
            f"{PROMPT_LINE} none`, then your verdict line. Say none only when it touches none of them. Name an item only "
            "for what this change itself does: never copy this list or a settings line.")


def parse(words, explicit=False):
    """A reviewer's answer -> its Ask me first items ([] for none), or None when it gave no such line. explicit: its
    prompt asked for ban risk's explicit form (EXPLICIT on its launch, #1173): an item that only copies the rule or the
    prompt is none (echo). A round asked before names ban risk in the rule's own words, which still count."""
    found = None
    for line in str(words or "").splitlines():
        x = line.strip().strip("*_`> ").strip()
        if x.lower().startswith(PROMPT_LINE.lower()):
            found = x[len(PROMPT_LINE):].strip().strip("*_` ")
    if found is None:
        return None
    if not found or found.lower().rstrip(".") in ("none", "no", "nothing", "-", "n/a"):
        return []
    items = [y for y in (" ".join(z.split()).strip(" .") for z in found.split(";")) if y]
    return [y for y in items if not (explicit and echo(y))][:ITEMS_MAX]


# #1173: a review launch whose prompt asked for ban risk's explicit form (`ban risk: <what>`), kept on its launch row
EXPLICIT = "ban_flag_form"


def echo(item):
    """#1173 (item 4), for a round asked for the explicit form: an item that is only the rule's or the prompt's own
    words (the rule, "only" before it, a piece of what the prompt says it names) names nothing this change does, so it
    is no flag ("Ask me first: anything that could get an agent or provider account banned" was held as a ban risk).
    Words of its own beside them (`ban risk: it stores the token`, the rule with what the change does) are a flag."""
    x = plain(str(item).replace("(AGENTS.md)", "").replace("(agents.md)", ""))
    rest = x.replace(plain(BUILT_IN.replace("(AGENTS.md)", "")), " ")
    rest = re.sub(r"^\W*(only|just|this|it)?\W*", "", re.sub(r"\W+", " ", rest)).strip()
    return not rest or (len(x) >= 20 and x in plain(BUILT_IN_NAMES))


# ---- the review result at a commit ------------------------------------------------------------------------------

def record_for(s, t, head, carried=None):
    """This run's newest review record that speaks for head (on it, Herdr's restack of it, or one carrying over), or
    None."""
    from .review_ledger import rounds_this_run
    wt = t.get("worktree")
    for r in reversed(rounds_this_run(t)):
        if r.get("head") and review_ledger.speaks(s, t, wt, r["head"], head, carried):
            return r
    return None


def review_on(s, t):
    return bool(review_records.on(t) and review_limits(s, t)[0])


def result(s, t, head, carried=None):
    """What review says of head: "off" (Review off, or rounds Herdr doesn't record), "passed", "must_fix" (the rounds
    are used, a must-fix left on it) or "unreviewed" (a commit after the last round)."""
    if not review_on(s, t):
        return "off"
    if review_records.passed_for(s, t, t.get("worktree"), head, carried):
        return "passed"
    rec = record_for(s, t, head, carried)
    return "must_fix" if rec and rec.get("verdict") == "must_fix" else "unreviewed"


# ---- the holds that are the person's ----------------------------------------------------------------------------

THEIRS = "Waits for you to merge it: one of its reviewers was refused by its provider, so no one judged all of it"
WITHOUT = "Waits for you to merge it: it was handed in without review on your word"
SKIPPED = "Waits for you to merge it: one of its reviewers was skipped on your word, so not every reviewer judged it"
ASKED = "Waits for you to merge it: its reviewer says it touches what you asked to see first"
NO_LINE = ("Waits for you to merge it: its reviewer gave no Ask me first line, which is required, so it counts as "
           "touching what you asked to see first")
NO_VERDICT = ("Waits for you to merge it: you asked to see some changes first, and no reviewer verdict speaks for this "
              "commit")
MERGE_ASK = "Waits for you to merge it: Merge is Ask the developer first"   # dmalis/shepherdr#882: once "Ask me first"
HELD = "Waits for your Accept: what you asked to see first holds a merge on its own"   # merge_gate.merge_waits' word
MOVED = "Waits for your Accept: its pull request is at another commit than the one Shepherdr decided its landing for"
TOLD = " It won't merge on its own: the person reads it and merges it from its card."


def named_this_run(t):
    """Every Ask me first item a reviewer named in this run, on any commit: a later fix (reviewed or not) never clears
    one; only the person's Accept does (the run ends with it)."""
    from .review_ledger import rounds_this_run
    named = []
    for r in rounds_this_run(t):
        # each slot's own list too: a round whose other reviewer gave no line keeps None, and still holds what one named
        for got in [r.get("ask_first")] + [x.get("ask_first") for x in r.get("slots") or [] if isinstance(x, dict)]:
            for x in got if isinstance(got, list) else []:
                if x not in named:
                    named.append(x)
    return named


def person_hold(s, t, head, carried=None):
    """Why a merge of head is the person's (holds 1 and 2 above), or None. Vision, proof and Merge are asked apart."""
    from .review_without import holds as without
    from .review_slots import cli, held, skipped
    rec = record_for(s, t, head, carried)
    if without(t) and not (rec and rec.get("head") == head):
        return WITHOUT + "."
    refused = [a for a, h in held(t).items() if not h.get("waived")]
    if refused and review_on(s, t):
        return f"{THEIRS} ({' and '.join(cli(a) for a in refused)})."
    if gone := skipped(t):
        return f"{SKIPPED} ({' and '.join(cli(a) for a in gone)})."
    if review_on(s, t):
        if rec and "ask_first" in rec and rec["ask_first"] is None:
            return NO_LINE + "."
        named = named_this_run(t)   # an item named on an earlier commit holds until the person's Accept
        if holding(s, t, named):   # one of theirs: it holds for them, with every other item named beside it
            return f"{ASKED}: {'; '.join(x for x in named if x not in dropped(s, t, named))}."
    if ask_first(s, t)[0] and not (rec and rec.get("verdict") in ("clear", "minor", "must_fix") and "ask_first" in rec):
        return NO_VERDICT + "."
    return None


# ---- whose a reviewer's Ask me first item is ---------------------------------------------------------------------
# An item matches one of the person's own (their words, in quotes or not): theirs. It says ban risk (the built-in
# item): Ban risk says whose (ask: theirs; decides: its Assistant's; off: nobody's, said so). Anything else, the
# reviewer's own words for something the list doesn't hold ("session tokens", from a repo's rules): its Assistant's
# landing decision, in the reviewer's words, never a hold of the person's they never listed ("Fix the uninstall call
# flood" sat 1 h 39 min on one) and never dropped. The Assistant's request names the person's items and Ban risk, so
# it holds for them (--land hold) when the words are one of theirs.

OWN, BAN, UNKNOWN = "own", "ban", "unknown"
PERSON, ASSISTANT = "person", "assistant"


def plain(x):
    """An item as words only: no quotes or markup around or in it, one space, lower case."""
    x = str(x or "").translate({ord(c): " " for c in QUOTES + "*_"})
    return " ".join(x.split()).strip(" .,;:").lower()


def kind_of(s, t, item):
    """OWN (it names one of the person's own items), BAN (it says an account banned or ban risk, BAN_RE, or is
    BUILT_IN itself) or UNKNOWN; None for no words."""
    x = plain(item)
    if not x:
        return None
    # (?<!\w)…(?!\w), not \b: a phrase that starts or ends in punctuation ("ban risk (provider accounts)") still matches
    if any(re.search(r"(?<!\w)" + re.escape(plain(i)) + r"(?!\w)", x) for i in ask_first(s, t)[0] if plain(i)):
        return OWN
    return BAN if x == plain(BUILT_IN) or BAN_RE.search(x) else UNKNOWN


def is_ban(s, t, item):
    """A reviewer's Ask me first item is the built-in ban-risk one, and names none of the person's own items."""
    return kind_of(s, t, item) == BAN


def whose(s, t, item):
    """PERSON, ASSISTANT, or None (a ban-risk item while Ban risk is off: it holds nothing, dropped() says so)."""
    k = kind_of(s, t, item)
    if k == OWN:
        return PERSON
    if k == BAN:
        return {"ask": PERSON, "decides": ASSISTANT}.get(ban_risk(s, t)[0])
    return ASSISTANT if k == UNKNOWN else None


def holding(s, t, named):
    """Of the Ask me first items a reviewer named, those that hold for the person: their own, and ban risk while Ban
    risk is Ask me. person_hold and reviewed's words (review_records.risk_words) both read it."""
    return [x for x in named if whose(s, t, x) == PERSON]


def dropped(s, t, named):
    """Of the items named, those that hold nothing: ban risk while Ban risk is off (dmalis/shepherdr#801). Never
    silent: reviewed's words and the hand-in (ban_said) name them."""
    return [x for x in named if kind_of(s, t, x) and whose(s, t, x) is None]


# ---- what goes to the Assistant (dmalis/shepherdr#730) ------------------------------------------------------------

def ban_flags(s, t):
    """With review on: the items named this run that are the Assistant's to decide (ban risk under My Assistant
    decides, and words the list doesn't hold), when none named holds for the person (one of theirs holds it for them,
    with the rest beside it), else []."""
    if not new(t) or not review_on(s, t):
        return []
    named = named_this_run(t)
    if holding(s, t, named):
        return []
    return [x for x in named if whose(s, t, x) == ASSISTANT]


def unknown_flags(s, t):
    """Of ban_flags, those in the reviewer's own words that the list doesn't hold (not ban risk)."""
    return [x for x in ban_flags(s, t) if kind_of(s, t, x) == UNKNOWN]


def ban_mark(s, t):
    """The newest review round this run whose reviewer flagged what its Assistant decides (its time), else None: a
    decision speaks only for the flags it was shown, so a round that flags again asks again, product files the same or
    not."""
    from .review_ledger import rounds_this_run
    for r in reversed(rounds_this_run(t)):
        for got in [r.get("ask_first")] + [x.get("ask_first") for x in r.get("slots") or [] if isinstance(x, dict)]:
            if isinstance(got, list) and any(whose(s, t, x) == ASSISTANT for x in got):
                return r.get("at") or 0
    return None


def ban_covers(s, t, d):
    """Decision (or request) d was made with this run's newest flag before it."""
    return isinstance(d, dict) and bool(d.get("ban_risk")) and d.get("ban_at") == ban_mark(s, t)


def ban_line(s, t):
    """The reviewer's own Ask me first line that flagged what its Assistant decides this run (the newest), as it wrote
    it, else one made of the items."""
    from .review_ledger import rounds_this_run
    for r in reversed(rounds_this_run(t)):
        for text in [r.get("text")] + [x.get("text") for x in r.get("slots") or [] if isinstance(x, dict)]:
            for line in reversed(str(text or "").splitlines()):
                x = line.strip().strip("*_`> ").strip()
                if x.lower().startswith(PROMPT_LINE.lower()) and any(whose(s, t, i) == ASSISTANT for i in parse(x) or []):
                    return " ".join(x.replace("**", "").split())[:400]
    ban = ban_flags(s, t)
    return f"{PROMPT_LINE} {'; '.join(ban)}" if ban else ""


def flag_words(s, t, head, line):
    """The request's first words for its flags: ban risk alone as before; words the list doesn't hold, in the
    reviewer's own words, with what would make them the person's (their items, Ban risk: Ask me)."""
    if not unknown_flags(s, t):
        return (f"{s.name(t)}: its reviewer flagged a possible ban risk on {head[:7]}: \"{line}\" (Ban risk: My "
                f"Assistant decides). Read it first; {BAN_HOLD_WHEN} (On hold for the person). ")
    own = ask_first(s, t)[0]
    ban = whose(s, t, BUILT_IN)   # ban risk's owner now: PERSON (Ask me), ASSISTANT (decides) or None (Off)
    theirs = ([f"one of the developer's own Ask me first items ({'; '.join(own)})"] if own else []) + \
        (["a possible ban risk (Ban risk: Ask me makes those the developer's)"] if ban == PERSON else [])
    return (f"{s.name(t)}: its reviewer's Ask me first line on {head[:7]} names what the Ask me first list doesn't "
            f"hold, in its own words: \"{line}\". Read it first: " +
            (f"--land hold when it is {' or '.join(theirs)} (On hold for the person); " if theirs else "") +
            (f"{BAN_HOLD_WHEN} (On hold for the person); " if ban == ASSISTANT else "") +
            "otherwise its landing is yours like any other. ")


def ban_open(s, t, head):
    """A flag that goes to the Assistant, and no decision of its to merge (merge or follow-up), shown that flag, speaks
    for head: undecided, held, or decided before the flag was raised."""
    if not head or not ban_flags(s, t):
        return False
    d = decision(s, t, head)
    return not (d and d.get("answer") in LANDS and ban_covers(s, t, d))


def ban_held(s, t, head):
    """The Assistant's --land hold, shown the flag, for head: the On hold line, else None. It holds from its answer on,
    at every merge point, before the worker hands in again."""
    if not head or not ban_flags(s, t):
        return None
    d = decision(s, t, head)
    if d and d.get("answer") == "hold" and ban_covers(s, t, d):
        return "On hold: " + (" ".join(str(d.get("words") or "").split()) or UNDECIDED)
    return None


BAN_HOLD_WHEN = ("--land hold when the change makes Shepherdr touch an agent's sign-in, tokens, config files, screens "
                 "or plan usage")
# ASSISTANT_LANDS starts every wait that is its Assistant's landing decision: the app reads it so (web/shared/applies.ts
# assistantLands): "Waiting on Shepherdr", never the developer's Accept ("Fix the uninstall call flood" read as theirs)
ASSISTANT_LANDS = "Waits for its Assistant's landing decision"
BAN_UNBOUND = (ASSISTANT_LANDS + ": its reviewer's Ask me first line is its Assistant's to decide (a possible ban "
               "risk, or words its list doesn't hold), and no decision of its speaks for this commit")
BAN_LANDED = "landed on the Assistant's decision"


def ban_landed(d):
    """The reviewer's ban-risk line a landing decision d (merge or follow-up) settled, else None."""
    return d["ban_risk"] if isinstance(d, dict) and d.get("ban_risk") and d.get("answer") in LANDS else None


NOTES = ("Ban risk flagged: ", "Ask me first flagged: ", "Ban risk is off: ")   # the hand-in's lines (with_ban_note)


def ban_said(s, t):
    """"Ban risk flagged: <line>; landed on the Assistant's decision." (or "Ask me first flagged: …" for words its list
    doesn't hold) for the commit handed in; with Ban risk off, the ban-risk items named anyway and that nothing waited
    for them (never dropped silently); else ""."""
    if not (t.get("head") and new(t)):
        return ""
    line = ban_landed(decision(s, t, t["head"]))
    if line:
        ban = all(kind_of(s, t, x) == BAN for x in parse(line) or [])
        return f"{NOTES[0] if ban else NOTES[1]}{line}; {BAN_LANDED}."
    off = dropped(s, t, named_this_run(t)) if review_on(s, t) else []
    return f"{NOTES[2]}its reviewer named {'; '.join(off)}, and nothing waited for it." if off else ""


def ban_words(s, t):
    """The hand-in's words when its Assistant decided a ban-risk flag for the commit handed in: "" otherwise."""
    said = ban_said(s, t)
    return " " + said if said else ""


def with_ban_note(s, t, text):
    """ready's details (what the person's card and the Assistant read) with the ban-risk line once: swapped for this
    hand-in's (an earlier hand-in's goes), none when its Assistant decided none."""
    keep = [x for x in str(text or "").split("\n") if not x.startswith(tuple("- " + n for n in NOTES))]
    text = "\n".join(keep).rstrip()
    said = ban_said(s, t)
    return (f"{text}\n- {said}" if text else f"- {said}") if said else (text or None)


# ---- the decision when review isn't fully green -----------------------------------------------------------------

ANSWERS = {"merge": "Merge", "follow_up": "Merge and file a follow-up", "fix": "One targeted fix", "hold": "Put it on hold"}
ANSWER_OF = {"merge": "merge", "follow-up": "follow_up", "follow_up": "follow_up", "fix": "fix", "hold": "hold"}
ASK_CHOICES = ("Add a review round", "Move it to a follow-up issue", "Merge anyway")   # the person's card (`ask`)
FINDINGS_MAX = 1500


def base_of(t):
    return (t.get("pr") or {}).get("base") or t.get("base") or ""


def fixes(t):
    """This run's targeted fixes ([{head, at}]): at most one."""
    since = t.get("started") or 0
    return [f for f in t.get("landing_fixes") or [] if isinstance(f, dict) and (f.get("at") or 0) >= since]


def decision(s, t, head, carried=None):
    """The decision bound to head (or Herdr's restack of it, or a commit it carries over to) and the base it was made
    for, made in this run, or None."""
    d = this_run(t)
    if not d or d.get("base", "") != base_of(t):
        return None   # none this run, or a new base: asked again
    d = carry_rebase(s, t, d, head, carried)
    if d.get("by") == "person" and d.get("head") != head:
        return None   # the developer's own answer (Merge anyway) binds its exact commit: no rebase, restack or carry
    if d.get("point") and d.get("head") == head:
        now_at = point(s, t, head)
        if now_at and now_at != d["point"]:
            return None   # the base's history under it changed: what was decided isn't what merges
    if base_moved(s, t, d.get("base_at"), d.get("head"), replays=d.get("by") != "person"):
        return None   # SD-576: the base moved under it in what the decided change touches: asked again
    # #1037: a fix asked for speaks only for its own commit: any commit after it is the fix (pending_fix), an empty one too,
    # never carried over as a review's same own changes (CARRIES: every answer but a fix)
    if d.get("head") == head if d.get("answer") not in CARRIES else review_ledger.speaks(s, t, t.get("worktree"), d.get("head"), head, carried):
        return d
    # dmalis/shepherdr#730, asked once: an answer binds to the findings it answered, so commits since that add or change
    # only tests or docs keep it; one that changes product code asks again. A fix asked for always gets its own decision.
    return d if d.get("answer") in CARRIES and same_product(s, t, d.get("head"), head, d.get("product")) else None


def carry_rebase(s, t, d, head, carried=None):
    """dmalis/shepherdr#832: the task's head now (head) is its decided commit only rebased (replayed): the decision moves
    to head, bound to the base head now parts from and naming the commit it was made on; its checks are head's own,
    unseen yet. Any edit of its own changed, moved or added, or a commit more, asks again; the person's own answer binds
    only its commit (#923). Stricter than a review's carry-over (review_ledger.carried_over: the same lines, anywhere):
    a decision lands code. -> the decision, moved or as it was."""
    wt, was = t.get("worktree"), d.get("head")
    if head and was and head != was and head == t.get("head") and d.get("by") != "person" and s is not None and wt \
            and os.path.isdir(wt) and d.get("point") and (at := point(s, t, head)) \
            and replayed(wt, d["point"], was, at, head):
        d = t["landing_decision"] = {**d, "head": head, "point": at, "base_at": at, "product": product_blobs(t, head),
                                     "checks_seen": False, "rebased_from": d.get("rebased_from") or was}
        s.dirty = True
    return d


def replayed(wt, base, was, at, head):
    """head is base..was's commits replayed onto at, and nothing else: as many commits, no merges, and its tree is git's
    own merge of that change onto at, where each conflict git left holds only what both sides made of it (kept_both)."""
    ranges = ((base, was), (at, head))
    counts = [git(wt, "rev-list", "--count", f"{a}..{b}") for a, b in ranges]
    if not all(c[0] for c in counts) or any(git(wt, "rev-list", "--merges", f"{a}..{b}")[1] for a, b in ranges) \
            or driven(wt, base, was):
        return False
    if counts[0][1] != counts[1][1]:
        # #1173's review: git rebase drops a commit whose change main already has: fewer commits, and head's tree is
        # each of its commits replayed onto at in turn (replay_tree), with nothing of its own changed
        return int(counts[1][1] or 0) < int(counts[0][1] or 0) and \
            replay_tree(wt, base, was, at) == git(wt, "rev-parse", f"{head}^{{tree}}")[1].strip()
    out = git(wt, "-c", "merge.conflictStyle=diff3", "merge-tree", "--write-tree", "--name-only", "--merge-base", base, at,
              was)[1].split("\n")   # exit 1 on a conflict: its tree is still the first line
    conflicted = set(out[1:out.index("")] if "" in out else out[1:])

    def files(c):
        ok, rows, _ = git(wt, "ls-tree", "-r", "--full-tree", c)
        return dict(r.split("\t", 1)[::-1] for r in rows.split("\n") if "\t" in r) if ok else None
    want, got = (files(out[0]) if re.fullmatch(r"[0-9a-f]{40,64}", out[0]) else None), files(head)
    blob = lambda row: git(wt, "cat-file", "blob", row.split()[2])[1]   # noqa: E731
    return bool(want and got) and want.keys() == got.keys() and all(
        got[p] == want[p] or (p in conflicted and got[p][:6] == want[p][:6] and kept_both(blob(want[p]), blob(got[p])))
        for p in want)


def replay_tree(wt, base, was, onto):
    """The tree git rebase makes of base..was's commits replayed onto `onto` one by one, as each merges with no
    conflict (a commit whose change `onto` already has merges as nothing: rebase drops it). None on a conflict, a
    merge commit, or what can't be read."""
    ok, revs, _ = git(wt, "rev-list", "--reverse", "--no-merges", f"{base}..{was}")
    ok_tree, tree, _ = git(wt, "rev-parse", f"{onto}^{{tree}}")
    if not (ok and ok_tree):
        return None
    tree = tree.strip()
    for c in revs.split():
        ok, out, _ = git(wt, "merge-tree", "--write-tree", "--merge-base", f"{c}^", tree, c)
        if not ok:
            return None   # a conflict (exit 1), or no parent to replay from
        tree = out.split("\n")[0].strip()
    return tree


def driven(wt, base, was):
    """A file base..was changes has a merge driver of its own (.gitattributes `merge`: union, binary, a custom one),
    as its worktree reads them: git's merge of it isn't the change replayed, so nothing carries over it (#832; layer 8
    review: union kept both sides of one replaced line), and can't be read: the same. -> bool."""
    ok, names, _ = git(wt, "diff", "--name-only", "-z", base, was)
    paths = [p for p in names.split("\0") if p] if ok else None
    if not paths:
        return paths is None
    ok, out, _ = git(wt, "check-attr", "-z", "merge", "--", *paths)
    rows = out.split("\0") if ok else []
    return not ok or any(v not in ("unspecified", "") for v in rows[2::3])


def kept_both(merged, resolved):
    """A conflicted file (git's diff3 markers: ours, base, theirs) resolved keeping both sides: the same outside its
    conflicts, and each conflict the lines both sides kept or added, nothing else, each side's in its order."""
    from collections import Counter
    marks = {"<<<<<<<": 0, "|||||||": 1, "=======": 2}   # ours (the base branch now), base, theirs (the decided change)
    got, i, block, side = resolved.split("\n"), 0, None, 0
    for line in merged.split("\n"):
        mark = line[:7] if line[:8].rstrip() == line[:7] else None
        if mark in marks and (block is None) == (mark == "<<<<<<<"):
            block, side = block or ([], [], []), marks[mark]
        elif block is not None and mark == ">>>>>>>":
            ours, base, theirs = (Counter(x) for x in block)
            keep = base + (ours - base) + (theirs - base) - (base - ours) - (base - theirs)
            n = sum(keep.values())
            part = got[i:i + n]
            if Counter(part) != keep or not all(in_order([x for x in s if x in keep], part) for s in (block[0], block[2])):
                return False
            i, block = i + n, None
        elif block is not None:
            block[side].append(line)
        elif i >= len(got) or got[i] != line:
            return False
        else:
            i += 1
    return block is None and i == len(got)


def in_order(xs, ys):
    """xs is a subsequence of ys."""
    it = iter(ys)
    return all(x in it for x in xs)


def base_at(s, t):
    """The base branch's commit now (base_ref): what a merge of the change lands on. None when it can't be read here."""
    wt = t.get("worktree")
    if not (wt and os.path.isdir(wt)):
        return None
    ok, out, _ = git(wt, "rev-parse", "--verify", "--quiet", base_ref(s, t) + "^{commit}")
    return (out.strip() or None) if ok else None


def base_moved(s, t, was, head, now_at=None, replays=True):
    """SD-576 (dmalis/shepherdr#750): the base branch moved since `was` (its commit when a decision was asked or taken)
    in a way that changes what lands with head: it was rewritten, or a commit since touched a file this change touches
    and head's own change doesn't merge onto it as it is (applies). A move elsewhere in the repo, or one git merges
    with head's change with no conflict, lands the same change, and keeps the decision (#1173: one task was asked again
    at each of 8 merges to main; carry_rebase's rule, before the rebase is made). replays=False: the person's own
    answer (#923), bound to the base it was given on: any move in what it touches asks again. False when `was` is
    unknown (a decision taken before this) or the base can't be read here. now_at: the base's commit as GitHub has it
    at the merge (view_hold); else the remote-tracking ref here, which may be behind."""
    now_at = now_at or base_at(s, t)
    if not (was and head and now_at) or now_at == was:
        return False
    wt = t.get("worktree")
    if not (wt and os.path.isdir(wt)):
        return False
    if not git(wt, "merge-base", "--is-ancestor", was, now_at)[0]:
        return True   # rewritten, or the old commit isn't here: nothing says it lands the same
    ok_moved, moved, _ = git(wt, "diff", "--name-only", was, now_at)
    ok_mine, mine, _ = git(wt, "diff", "--name-only", f"{was}...{head}")
    if not (ok_moved and ok_mine):
        return True
    if not set(moved.split("\n")) & set(mine.split("\n")) - {""}:
        return False
    return not (replays and applies(wt, was, now_at, head))


def applies(wt, was, now_at, head):
    """#1173: head's own change (from where it parts from `was`) merges onto now_at with no conflict, and no file it
    changes has a merge driver of its own (driven): git lands the very edit that was decided, as a clean rebase onto
    now_at would (replayed). -> bool; False when it can't be read."""
    ok, at, _ = git(wt, "merge-base", was, head)
    if not (ok and at.strip()) or driven(wt, at.strip(), head):
        return False
    # exit 1 on a conflict; else its commits one by one, as a rebase replays them (one main already has merges as none)
    return git(wt, "merge-tree", "--write-tree", "--merge-base", at.strip(), now_at, head)[0] or \
        replay_tree(wt, at.strip(), head, now_at) is not None


def base_ref(s, t):
    """The base branch as its remote has it here (remote/base), else its local name."""
    wt = t.get("worktree")
    base = base_of(t) or "main"
    if not (wt and os.path.isdir(wt)):
        return base
    from .github import remote_of
    remote = remote_of(s.loc["folder"]) if getattr(s, "loc", None) else None
    if remote and git(wt, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{base}")[0]:
        return f"{remote}/{base}"
    return base


def point(s, t, head):
    """The commit head parts from its base at (git merge-base): with head and the base branch, the change a decision
    was about. None when it can't be read here."""
    wt = t.get("worktree")
    if not (head and wt and os.path.isdir(wt)):
        return None
    ok, out, _ = git(wt, "merge-base", base_ref(s, t), head)
    return (out.strip() or None) if ok else None


def open_request(t, head, base=None, at=None, s=None):
    """The decision request open for head, the base it was asked for and the commit it parts from (its ask), or
    None: one asked for another base is no longer this commit's, nor one whose base moved under it since (s given)."""
    a = wait_record.open_ask(t)
    if not a or a.get("landing") != head:
        return None
    if base is not None and a.get("landing_base", base) != base:
        return None
    if at and a.get("landing_point") and a["landing_point"] != at:
        return None
    return None if s is not None and base_moved(s, t, a.get("landing_base_at"), head, replays=not a.get("person")) else a


def merge_decides(s, t):
    """dmalis/shepherdr#882: Merge is Your Assistant decides for task t (a task this policy covers). A task handed in
    under another Merge (it is Ready, or done) keeps that hand-in's path: a switch after it never leaves it waiting on
    a decision nothing can ask (it waits for the developer's Accept, as Ask the developer first)."""
    from .settings import merge_value
    return bool(new(t)) and (t.get("state") == "running" or t.get(HANDED) == "decides") and merge_value(s, t) == "decides"


def merge_now(s, t, merge):
    """A Merge value as it acts now (settings.merge_policy, policy()): Your Assistant decides is "checks" once its
    decision to merge it speaks for its head and base (assistant_merges), else "ask": it waits."""
    return merge if merge != "decides" else "checks" if assistant_merges(s, t, t.get("head")) else "ask"


def assistant_merges(s, t, head):
    """Its Assistant decided to merge head (merge or follow-up) in a request Merge: Your Assistant decides asked
    (checks_done, red_request), and the task is that value's (merge_decides). An answer to another request (When review
    isn't fully green, Ban risk) never stands in for it, nor does any answer on a task handed in under another Merge."""
    d = head and merge_decides(s, t) and decision(s, t, head)
    return bool(d and d.get("answer") in LANDS and d.get("merge"))


def merge_asks(s, t, head, carried=None):
    """Merge: Your Assistant decides asks its Assistant about head: something to merge (commits of its own) in a
    worktree, and no hold on it that is the developer's (person_hold: theirs to decide, never asked of the Assistant).
    The holds read later (the vision file, proof) still hold after its answer."""
    from . import merge_gate
    if not head or t.get("mode") != "worktree" or not merge_decides(s, t) or (t.get("start") and merge_gate.in_base(s, t)):
        return False
    return not person_hold(s, t, head, carried)


def merge_undecided(s, t, head):
    """At a merge Herdr makes on its own: Merge is Your Assistant decides now and its Assistant didn't decide to merge
    head (assistant_merges). A task handed in under another Merge is held too, for the developer's Accept: the same
    rule as merge_now, so ready and the merge call never disagree."""
    from .settings import merge_value
    return bool(head and new(t)) and merge_value(s, t) == "decides" and not assistant_merges(s, t, head)


SWITCHED = ("Waits for you to merge it: Merge became Your Assistant decides after it said ready, so this task merges only "
            "when you say so")


# the Merge a task was handed in under (hand_in.cmd_ready): "decides", or none
HANDED = "merge_handed"

# the answers that land a task (merge it), as keep_decision stores them: one set, read everywhere
LANDS = frozenset(("merge", "follow_up"))

MERGE_UNBOUND = (ASSISTANT_LANDS + ": Merge is Your Assistant decides, and no decision of its "
                 "speaks for this commit and its base")


def merge_at_ready(s, t, carried=None):
    """dmalis/shepherdr#882: ready's last check under Merge is Your Assistant decides. Ready takes the task: its
    decision opens once its checks finish (checks_done), never before. Only a targeted fix its Assistant asked for on
    this very commit refuses it (nothing changed yet). -> those words, or None."""
    head = t.get("head")
    if not head or not merge_decides(s, t):
        return None
    a = open_request(t, head, base_of(t), point(s, t, head), s)
    if a and not (decision(s, t, head) or {}).get("wait") == a.get("id"):
        return (f"Your Assistant is deciding {s.name(t)}'s landing on {head[:7]} (wait {a['id']}): " +
                waiting_words(a, "; say ready once it comes"))
    return fix_words(head, d) if (d := pending_fix(s, t, head)) else None


def local_decision(s, t):
    """dmalis/shepherdr#882: Merge is Your Assistant decides on a worktree task with no pull request to read checks from
    (its repo has no GitHub remote; finalize, at its hand-in): its decision opens now, none coming, the same request
    as checks_done's. -> the request, or None."""
    head = t.get("head")
    if t.get("pr") or t.get("attention") or not merge_asks(s, t, head):
        return None
    from .github import github
    if (decision(s, t, head) or {}).get("merge") or open_request(t, head, base_of(t), point(s, t, head), s) or github(s) \
            or not to_decide(s, t, "handed in with no pull request: its Assistant decides its landing"):
        return None
    return request(s, t, head, result(s, t, head), bool(ban_flags(s, t)), has_rounds_left(s, t), merge=True,
                   checks=f"none: it has no pull request on GitHub, so none run on {head[:7]}", checks_word=NONE_COMING)


def local_asked_words(s, t, a):
    """finalize's words to the worker once local_decision opened its request."""
    return f"It has no pull request, so your Assistant decides its landing now (wait {a['id']}): " + waiting_words(a)


DECIDING = "Waiting for Shepherdr's decision"


def waiting_words(a, then=""):
    """The worker's words while its Assistant decides on request a: where the answer comes, and to end its turn."""
    return (f"its answer comes as a <shepherdr-answer wait=\"{a['id']}\"> message. Set your status line to "
            f"\"{DECIDING}\" and end your turn{then}.")


def to_decide(s, t, why):
    """Back to Working while its Assistant decides (agent_state.back_to_work), its status line saying so. -> bool."""
    from .agent_state import back_to_work
    return back_to_work(s, t, why, DECIDING)


def has_rounds_left(s, t):
    """Review rounds are left on t, so a fix goes through a round."""
    review, rounds = review_limits(s, t)
    return bool(review) and review_ledger.rounds_used(t) < rounds


def check_names(rows):
    """The named checks of rows, for a request's words: "Check, Lint"."""
    return ", ".join(sorted({str(r.get("name") or r.get("context") or "a check") for r in rows}))[:300] or "a check"


FIX_NEXT = "Fix it and commit, run your checks, then say ready: no review round runs for it, and Shepherdr decides again"
FIX_ROUND = ("Fix it and commit, run your checks, then ask for a review round as usual (review rounds are left) and say "
             "ready once it is recorded: Shepherdr decides again once its checks finish")


def fix_words(head, d):
    """ready's words while the one targeted fix asked for on head isn't made yet."""
    return (f"Your Assistant asked for one targeted fix on {head[:7]}: {d.get('words') or '(see its answer)'}. " +
            (FIX_ROUND if d.get("round") else FIX_NEXT + " on the new commit") + ".")


# github.checks_state's word once its checks finished -> whether one failed (CheckResult's finished values: a lookup,
# never a raw compare, test_repo.ClosedSets)
CHECKS_FINISHED = {"passed": False, "failed": True}
NONE_COMING = "none"   # the checks word of a decision asked with no checks at all, and none coming
# the states checks_done reads a task in -> whether its decision may open there: Ready opens it; Working only refreshes
# an open request whose checks' result changed
DECIDING_STATES = {"ready": True, "running": False}

WAITING_FOR_CHECKS = "Waiting for checks: its Assistant decides its landing once they finish"


def checks_done(s, t, v, word, missing=None):
    """dmalis/shepherdr#882: the tick's read of a Ready task's pull request (tick.py). Merge is Your Assistant decides,
    its checks finished on the commit handed in (word: github.checks_state's, "passed" or "failed"; or none at all
    and none coming), and no decision speaks for that commit: the decision opens now, to its Assistant, with their
    result (request); a red one is its evidence, and then only one targeted fix or hold is offered (red_request). The
    task is Working while its Assistant decides; its answer goes to its worker, who says ready again. A rerun on the
    same commit that changes their result asks again (a Working task's open request too): a red check that passes
    offers Merge, one that fails takes it away. -> the request, or None (checks still running, a decision or the same
    request already there, or a hold that is the developer's)."""
    ready = DECIDING_STATES.get(t.get("state"))
    if ready is None:
        return None
    # a request for another commit or base than now's is withdrawn, and a new one asked once its checks finish (Working
    # too: the decision was in progress); none while its pull request merges into another branch (#730: a release)
    into = retarget(t, v)
    asks = withdraw_stale(s, t, into) or ready
    if into:
        # a #730 card says where GitHub shows it now, a second retarget too: the Accept is for it
        return base_held(t, into) and None if t.get(SHOWN, into) != into else None
    head = v.get("headRefOid")
    rows = v.get("statusCheckRollup") or []
    none = not word and not rows and not missing
    if not head or head != t.get("head") or not (word in CHECKS_FINISHED or none):
        return None
    from .github import BAD, pr_pending
    if v.get("checks_unknown") or missing or pr_pending(v):
        return None   # settled and read only: checks it can't see are no "none", and one still running isn't finished
    said_word = str(word or NONE_COMING)
    had = open_request(t, head, base_of(t), point(s, t, head), s)   # one asked for another base is asked again
    if not had and not asks:
        return None
    d = decision(s, t, head)
    if had and d and d.get("wait") == had.get("id"):
        had = None   # answered: its decision speaks, whatever its wait still says
    # a rerun on the same commit: an open request asked with another result than now's is asked again (a red check
    # that passed on its rerun offers Merge again; one that failed takes Merge away), never left standing
    if had and had.get("checks_word") == said_word:
        return None
    # an answer to another request (When review isn't fully green) is no answer to this one
    if (not had and (not asks or (d and d.get("merge")))) or not merge_asks(s, t, head):
        return None
    from .github import BAD
    red = CHECKS_FINISHED.get(word)
    names = red and check_names([r for r in rows if (r.get("conclusion") or r.get("state") or "").upper() in BAD])
    if ready and not to_decide(s, t, f"its checks failed: {names}; its Assistant decides" if red else
                               "its checks finished: its Assistant decides its landing"):
        return None
    if red:
        return red_request(s, t, head, names, merged=False)
    said = f"{word} on {head[:7]}" if word else f"none ran on {head[:7]}, and none are coming"
    return request(s, t, head, result(s, t, head), bool(ban_flags(s, t)), has_rounds_left(s, t), merge=True, checks=said,
                   checks_word=said_word)


RETARGETED = "retargeted"   # a request withdrawn because its pull request on GitHub merges into another branch now


def last_closed(t, how):
    """The task's last ask when it closed so (withdraw_stale: withdrawn, RETARGETED), no newer request since; else {}."""
    a = t.get("ask") if isinstance(t.get("ask"), dict) else {}
    return a if (a.get("outcome") or {}).get("how") == how else {}


def retarget(t, v):
    """#730: the branch the pull request read now (v) merges into, when it isn't the one its landing is decided for: a
    release, the developer's Accept (view_hold), never its Assistant's Merge. -> that branch, or None."""
    return into if (into := (v or {}).get("baseRefName")) and into != base_of(t) else None


def to_accept(s, t, into):
    """withdraw_stale's retarget: a task Working only while its Assistant decided (to_decide's, or its ready refused for
    the decision: review_out) is Ready again on the commit it handed in, its card saying #730's hold (base_held): the
    developer's Accept, bound to that branch (merge_gate.cmd_accept: shown), lands it."""
    back = t.get("back") or {}
    if t["state"] == "running" and (t.pop("review_out", None) or back and not back.get("auto")):
        from .agents import detail, fit, live_agents, ready_turns
        t["state"], t["ready_turns"] = "ready", ready_turns([detail(k) for k in live_agents(s.key(t))])
        t.pop("back", None)
        t.pop("progress", None) if (t.get("progress") or {}).get("text") == fit(DECIDING) else None   # to_decide's
    base_held(t, into)


def withdraw_stale(s, t, into=None):
    """dmalis/shepherdr#882: the open decision request no longer speaks for the task's commit and base now (a new commit
    handed in, its base moved, or the base moved under it in what it touches): withdrawn (wait_record.withdraw), never
    left open to answer, and asked again through the route that asked it: Merge's (landing_merge) once the checks
    finish on what it is now, Working too (owed while it is the task's last ask), When review isn't fully green's at
    once (at_ready). into: its pull request on GitHub merges into that branch now (retarget): withdrawn and never asked
    again, its merge the developer's Accept (#730: a release). -> whether Merge's is owed."""
    a, head, base = wait_record.open_ask(t), t.get("head"), base_of(t)
    if wait_record.standing(a) and (into or not (head and (open_request(t, head, base, point(s, t, head), s)
                                                           or open_carried(s, t, head, base)))):
        wait_record.withdraw(t, a, now(), *((RETARGETED, into) if into else ()))
        s.dirty = True
        if into:
            to_accept(s, t, into)
        elif not a.get("landing_merge"):
            at_ready(s, t, head, rounds_left=bool(a.get("landing_rounds_left")))
    return bool(last_closed(t, "withdrawn").get("landing_merge"))


def at_ready(s, t, head, carried=None, rounds_left=False):
    """ready's review check for a task this covers, once the rounds are used and review isn't fully green, or a
    reviewer flagged ban risk with Ban risk: My Assistant decides (rounds_left: only that): None (ready takes it:
    passed, Merge anyway, or a decision for this commit), else the words ready refuses it with (the decision request
    opened, or the fix it was asked for)."""
    if not new(t) or not head:
        return None
    ban = bool(ban_flags(s, t))
    state = "passed" if rounds_left else result(s, t, head, carried)
    mode = not_green(s, t)[0]
    if merge_decides(s, t) and (ban or mode == SHEPHERDR_DECIDES):
        return None   # dmalis/shepherdr#882: its Assistant's decision waits for its checks (checks_done), never before
    if not ban and (state in ("off", "passed") or mode == "merge"):
        return None
    d = decision(s, t, head, carried)
    if ban and d and not ban_covers(s, t, d):
        d = None   # decided before this ban-risk flag was raised: the Assistant hasn't seen it, so it is asked
    if d and d.get("answer") != "fix":
        return None
    d = d or pending_fix(s, t, head)
    if d:   # its fix was asked on this very commit (or only tests or docs since): nothing changed yet
        return fix_words(head, d)
    green = state in ("off", "passed") or mode == "merge"
    if mode == "ask" and not green:
        from . import review_decide
        t["review_out"] = now()
        what = (f"its reviewer's must-fix is left on {head[:7]}" if state == "must_fix" else
                f"its last fix {head[:7]} wasn't reviewed")
        asked = review_decide.wait(s, t, what, choices=ASK_CHOICES, person=True)
        # SD-576: the person's Merge anyway binds to the base it was asked on too (answer() checks it, keep_decision
        # keeps it), from the first ask on: a base that moves under it in what it touches asks again
        asked.setdefault("landing_base", base_of(t))
        if base_now := base_at(s, t):
            asked.setdefault("landing_base_at", base_now)
        return (f"All review rounds are used and {what}, so it waits for the person at ready (When review isn't fully "
                "green: Ask me)." + review_decide.asked_words(asked))
    a = request(s, t, head, state, ban, rounds_left)
    if green:
        return ((f"Your reviewer's Ask me first line on {head[:7]} names what the Ask me first list doesn't hold, so "
                 if unknown_flags(s, t) else
                 f"Your reviewer flagged a possible ban risk on {head[:7]}, and Ban risk is My Assistant decides, so ") +
                f"Shepherdr decides before ready takes it: your Assistant has the decision (wait {a['id']}): merge it, "
                "merge it and file a follow-up, one targeted fix, or hold it for the person. Its answer comes as a "
                "<shepherdr-answer wait=\"" + a["id"] + "\"> message. Set your status line to \"Waiting for "
                "Shepherdr's decision\" and end your turn; don't ask for a round.")
    return (f"All review rounds are used and review isn't fully green on {head[:7]} "
            f"({'a must-fix is left' if state == 'must_fix' else 'your last fix was not reviewed'}), so Shepherdr decides "
            f"before ready takes it: your Assistant has the decision (wait {a['id']}): merge it, merge it and file a "
            "follow-up, or one targeted fix. Its answer comes as a <shepherdr-answer wait=\"" + a["id"] + "\"> message. "
            "Set your status line to \"Waiting for Shepherdr's decision\" and end your turn; don't ask for a round.")


# Its settings leave this landing to the Assistant: said plainly in every request, so it is never turned into a
# question to the developer ("Fix the uninstall call flood" waited 1 h 39 min on "can I merge it?" in chat). Only
# --land hold brings it to them, On hold on its card; `alert --task --wait` on it is refused (alert_refused).
YOURS = ("This decision is yours: its settings leave its landing to you, and the developer's Accept is not needed. "
         "Don't ask them in chat or hand it up with shepherdr-task alert; answer with --land (--land hold puts it On "
         "hold for them when only they can decide).")
ALERT_REFUSED = ("Not handed up: wait {wid} on {ref} is its landing decision, and its settings leave that to you, its "
                 "Assistant; the developer's Accept is not needed. Answer it: shepherdr-task answer {ref} --wait {wid} "
                 "--land merge | follow-up \"<finding>\" | fix \"<the one fix>\" | hold \"<why only they can decide>\" "
                 "(hold puts it On hold on their card). Nothing was sent.")


def alert_refused(t, ref, wait=None):
    """`shepherdr-task alert --task <ref> [--wait <id>]` on a task whose open wait is a landing decision request (its
    settings leave its landing to its Assistant: only a request of request()/red_request() is one): the refusal's
    words, else None. The holds that are the developer's are never such a request (person_hold, the `ask` card), so
    they still go to them."""
    from . import hand_up, wait_record
    w, a = wait_record.open_wait(t), t.get("ask") if isinstance(t.get("ask"), dict) else None
    if not (w and a and a.get("landing") and w.get("id") == a.get("id")
            and not a.get("outcome")):
        return None
    if wait and w["id"] not in hand_up.waits_of(wait):
        return None   # it names another wait: late, as hand_up says
    return ALERT_REFUSED.format(wid=w["id"], ref=ref)


LATE = ("is late: its landing decision (wait {wid}) is yours and still unanswered past its Late after time; the "
        "developer's Accept is not needed. Answer it now: shepherdr-task answer {ref} --wait {wid} --land <merge | "
        "follow-up | fix | hold>")


def late_words(t, ref=None):
    """news' late line (news.late_wait) for a task whose open wait is its landing decision request: it says the
    decision is the Assistant's and how to answer, never "hand it up"; else None (news' own words)."""
    no = alert_refused(t, ref or "")
    if not no:
        return None
    from . import wait_record
    return LATE.format(wid=wait_record.open_wait(t)["id"], ref=ref or "<task>")


def request(s, t, head, state, ban=False, rounds_left=False, merge=False, checks=None, checks_word=None):
    """The one decision request for head, to the task's Assistant as its typed wait (wait_record): its brief, the diff
    by commit, the review result, the proof, the findings, the fixes since and the checks. Opened once per commit; the
    same one while unanswered. ban: a reviewer flagged ban risk (Ban risk: My Assistant decides): its line comes first,
    and hold is offered; an open request that wasn't shown this flag is replaced. rounds_left: review rounds are left,
    so a fix goes through a round, not a targeted fix: merge, follow-up or hold only. merge: Merge is Your Assistant
    decides (dmalis/shepherdr#882), green or not: hold is offered too; checks, checks_word: their result once they
    finished (checks_done), else as Shepherdr last read them."""
    base, at = base_of(t), point(s, t, head)
    a = open_request(t, head, base, at, s) or open_carried(s, t, head, base)
    if a and (not ban or ban_covers(s, t, a)) and (not checks_word or a.get("checks_word") == checks_word):
        return a   # checks_word: asked with their result now (checks_done), else a new request replaces it
    base_now = base_at(s, t)
    from . import review_slots
    last = (review_records.records(t) or [{}])[-1]
    if prev := decided_before(t, head):
        # asked once: what its last answer settled isn't asked again; only what changed since, never the old findings
        findings, diff = "", since_words(s, t, prev, head)
    else:
        findings = findings_words(t, last, head)
        if len(findings) > FINDINGS_MAX:
            findings = findings[:FINDINGS_MAX] + f" (cut; all of them: shepherdr-task show {s.ref(t)})"
        diff = diff_words(s, t, head, last.get("head"))
    checks = checks or checks_words(t, head, no_checks_of(s, t))
    green = state in ("off", "passed") or not_green(s, t)[0] == "merge"
    # dmalis/shepherdr#882: a green task under Your Assistant decides is offered all four, rounds left or not
    one_fix = not fixes(t) and (not rounds_left or (merge and green and not ban))
    choices = ["merge", "follow_up", "fix" if one_fix else "hold"] + (["hold"] if (ban or merge) and one_fix else [])
    wid = secrets.token_hex(8)
    brief = " ".join(str(t.get("prompt") or t.get("title") or "").split())
    if len(brief) > BRIEF_MAX:
        brief = brief[:BRIEF_MAX] + f" (cut; all of it: shepherdr-task show {s.ref(t)})"
    why = (f"the one targeted fix asked for on {str(prev.get('head'))[:7]}: {prev.get('words') or '(see its answer)'}"
           if prev and prev.get("answer") == "fix" else
           f"a commit since its last decision ({ANSWERS.get(prev.get('answer'), prev.get('answer'))} on "
           f"{str(prev.get('head'))[:7]}) changes product code" if prev else
           'a must-fix is left after the last round' if state == 'must_fix' else
           # dmalis/shepherdr#775: a review that never gave a verdict is no review, never a pass
           "no reviewer gave it a verdict, so it wasn't reviewed" if review_slots.none_judged(t) else
           'its last fix after the rounds was never reviewed')
    line = ban_line(s, t) if ban else ""
    # dmalis/shepherdr#730: Ban risk: My Assistant decides: the reviewer's ban-risk line first, and when to hold
    first = flag_words(s, t, head, line) if ban else f"{s.name(t)}: "
    if ban and green:
        middle = f"Asked again: {why}. " if prev else ""
    elif merge and green:
        # dmalis/shepherdr#882: Merge is Your Assistant decides: a green task is asked too, once per commit
        middle = (f"Merge is Your Assistant decides, and "
                  f"{'no checks run on it' if checks_word == NONE_COMING else 'its checks finished'}: its landing on "
                  f"{head[:7]} is yours to decide. " +
                  (f"Asked again: {why}. " if prev else ""))
    else:
        middle = f"{'Review' if ban else 'review'} isn't fully green on {head[:7]} ({why}). "
    told = review_slots.ask_words(t)
    q = (first + middle + (f"{told} " if told else "") + YOURS + " " +
         f"Decide its landing: --land merge (merges as it is), --land follow-up \"<the finding to file>\" (merges, and "
         f"the finding goes to the Feedback page's Found list, filed and started once the person says yes there), " +
         ("--land fix \"<the one fix>\" (its worker fixes it; fresh checks and a new decision, " +
          ("through a review round, since rounds are left)" if rounds_left else "no review round)") if one_fix
          else "--land hold \"<why>\" (On hold for the person: " + ("review rounds are left, so a fix goes through "
                                                                     "one, not a targeted fix" if rounds_left else
                                                                     "it already had its one fix") + ")") +
         f": shepherdr-task answer {s.ref(t)} --wait {wid} --land <it>. Can't decide? --land hold \"<why>\". "
         f"Brief: {brief}. {diff}. Review: {REVIEW_SAID.get(state, state)}. Proof: {proof_words(s, t)}. "
         f"Fixes since: {len(fixes(t))} of 1. Checks: {checks}."
         + (f" {findings}" if findings else ""))
    ask = {**ask_fields(s, t, head, wid, q, choices, base_now),
           "landing_checks": bool(checks_word) or checks_read(t, head),
           **({"checks_word": checks_word} if checks_word else {}),
           **({"ban_risk": line, "ban_at": ban_mark(s, t)} if ban else {}),
           **({"landing_merge": True} if merge else {}), **({"landing_rounds_left": True} if rounds_left else {})}
    return open_landing(s, t, ask)


# a finding's `path:line` (or `path:line-line`), as reviewers cite them: a path with a file extension
LINE_REF = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-][\w.-]*\.\w+):(\d+)(?:-(\d+))?")


def findings_words(t, rec, head):
    """#1173 (item 3): a request's findings, saying the commit their round read; when head is a later commit, each
    `path:line` a finding names whose line a commit since changed is marked with that commit ("[changed since, in
    abc1234]"), so its Assistant sees a fix made after the round without reading git log. "" for none."""
    text = " ".join(str(rec.get("text") or "").split())
    if not text:
        return ""
    was = str(rec.get("head") or "")
    if not was:
        return f"Findings: {text}"
    wt = t.get("worktree")
    if was == head or not (wt and os.path.isdir(wt)):
        return f"Findings (its round on {was[:7]}): {text}"
    ok, names, _ = git(wt, "diff", "--name-only", f"{was}..{head}")
    changed = [n for n in names.splitlines() if n.strip()] if ok else []

    def mark(m):
        name = m[1].removeprefix("./")
        paths = [c for c in changed if c == name or c.endswith("/" + name)]
        by = line_changed_by(wt, was, head, paths[0], int(m[2]), int(m[3] or m[2])) if len(paths) == 1 else None
        return f"{m[0]} [changed since, in {by}]" if by else m[0]
    marked = LINE_REF.sub(mark, text)
    note = "; a line a later commit changed is marked" if marked != text else ""
    return f"Findings (its round on {was[:7]}{note}): {marked}"


def line_changed_by(wt, was, head, path, lo, hi):
    """#1173's review: the first commit of was..head that changed lines lo..hi of path as they were at `was`, followed
    through each commit before it (a line added above moves them down), as its short hash; None when none did or it
    can't be read. Not the file's newest commit: a later edit elsewhere in the file isn't the fix."""
    ok, revs, _ = git(wt, "rev-list", "--reverse", "--no-merges", f"{was}..{head}", "--", path)
    for c in revs.split() if ok else []:
        ok, out, _ = git(wt, "diff", "-U0", f"{c}^", c, "--", path)
        if not ok:
            return None
        shift = 0
        for m in re.finditer(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@", out, re.M):
            start, n, added = int(m[1]), int(m[2] if m[2] is not None else 1), int(m[3] if m[3] is not None else 1)
            if (lo <= start + n - 1 and start <= hi) if n else lo <= start < hi:   # n=0: lines added after start
                return c[:7]
            if (start + n - 1 < lo) if n else start < lo:
                shift += added - n   # wholly above: the cited lines move
        lo, hi = lo + shift, hi + shift
    return None


def ask_fields(s, t, head, wid, q, choices, base_now=None):
    """What every decision request carries (request, red_request): its words and choices, and what binds its answer to
    this commit: the base, the point it parts from, the base's commit (base_moved) and its product files' blobs."""
    at, base_now = point(s, t, head), base_now or base_at(s, t)
    return {"id": wid, "q": q, "choices": [ANSWERS[c] for c in choices], "at": now(), "by": "herdr", "landing": head,
            "landing_base": base_of(t), **({"landing_point": at} if at else {}),
            **({"landing_base_at": base_now} if base_now else {}), "landing_product": product_blobs(t, head),
            "review": "landing"}


def open_landing(s, t, ask):
    """The one way a decision request opens (request, red_request): an open ask it replaces says so, then the typed
    wait to its Assistant (wait_record), its review state out. -> ask."""
    from . import wait_record
    had = wait_record.open_ask(t)
    if had:
        had["outcome"] = {"how": "replaced", "at": ask["at"], "by": ask["id"]}
    wait_record.new_ask(t, ask)
    t.pop(SHOWN, None)   # its Assistant decides again: no #730 card

    def settings():
        from .settings import settings_for
        return settings_for(s, t.get("space"))
    wait_record.open_typed(t, ask, settings=settings)
    t["review_out"] = now()
    s.dirty = True
    return ask


BRIEF_MAX = 1500
# the request's review result (result()), in words
REVIEW_SAID = {"passed": "passed", "off": "off (no review ran)", "must_fix": "a must-fix is left",
               "unreviewed": "its last fix wasn't reviewed"}


def proof_words(s, t):
    """The request's proof: the page ready named (--proof, review_proof.remember) or its hand-in kept, else the one
    its hand-in would find (proof.find_proof: published with --proof for this task), else none yet."""
    p = next((x for x in (t.get("review_proof"), t.get("proof")) if isinstance(x, dict) and x.get("id")), None)
    if not p:
        from .proof import find_proof
        try:
            p = find_proof(s, t)
        except Exception:   # its artifacts unreadable: said as none, never a failed ready
            p = None
    if not p:
        return "none named yet (ready's --proof names it)"
    title = " ".join(str(p.get("title") or "").split())[:120]
    return f"{title} (artifact {p['id']})" if title else f"artifact {p['id']}"


def diff_words(s, t, head, reviewed):
    """The request's diff lines: the whole change against its base (what merges), and, when its last review was at
    another commit, what changed since that review."""
    wt = t.get("worktree")
    here = bool(wt) and os.path.isdir(wt)
    ref = base_ref(s, t)

    def stat(spec):
        if not here:
            return ""
        ok, out, _ = git(wt, "diff", "--shortstat", spec)
        return f" ({' '.join(out.split())})" if ok and out.strip() else ""
    whole = f"{ref}...{head[:12]}"
    out = f"The change: git diff {whole}{stat(f'{ref}...{head}')}"
    if reviewed and reviewed != head:
        out += f"; since its last review: git diff {reviewed[:12]}..{head[:12]}{stat(f'{reviewed}..{head}')}"
    return out


# ---- asked once (dmalis/shepherdr#730, docs/specs/last-mile.md "Asked once") ------------------------------------

CARRIES = ("merge", "follow_up", "hold")   # the answers a tests-or-docs commit keeps; a fix asked for gets its own
TEST_DIRS = {"test", "tests", "__tests__", "testing", "spec"}
DOC_DIRS = {"docs", "doc"}
SPEC_DIRS = {"specs"}   # a specs folder's documents (this repo's docs/specs/*.md); its other files are code
DOC_EXT = (".md", ".mdx", ".rst", ".adoc")


def side_file(path):
    """A path that is tests or docs, never product code: in a test folder, a test file by its name, a document in a
    specs folder (docs/specs/*.md), anything else in a docs folder, or a document at the repo's root. Code in a specs
    folder, docs/specs/build.py too, counts as product code (asked again)."""
    parts = [p for p in str(path or "").split("/") if p]
    if not parts:
        return False
    name, dirs = parts[-1], parts[:-1]
    document = name.lower().endswith(DOC_EXT)
    if any(p in TEST_DIRS for p in dirs) or re.match(r"test_.+\.py$", name) or re.search(r"_test\.\w+$", name) \
            or re.search(r"\.(test|spec)\.\w+$", name):
        return True
    if any(p in SPEC_DIRS for p in dirs):
        return document
    return any(p in DOC_DIRS for p in dirs) or (document and not dirs)


def product_blobs(t, commit):
    """The product files' exact blob hashes at commit, as one sha256 over every (mode, blob, path) that isn't tests or
    docs (side_file): a decision is bound to it. None when unknown."""
    wt = t.get("worktree")
    if not (commit and wt and os.path.isdir(wt)):
        return None
    ok, out, _ = git(wt, "ls-tree", "-r", "-z", "--full-tree", commit)
    if not ok:
        return None
    rows = sorted(r for r in out.split("\0") if r and "\t" in r and not side_file(r.split("\t", 1)[1]))
    return hashlib.sha256("\0".join(rows).encode()).hexdigest()


def same_product(s, t, a, b, a_blobs=None):
    """Commit b's product files are, blob for blob, the ones decided for at a (a_blobs: as kept then, else read at a):
    only tests or docs differ. Any product blob that changed asks again: the same edit moved elsewhere, or a newer base
    that brings product code of its own."""
    if not (a and b and a != b):
        return False
    want = a_blobs or product_blobs(t, a)
    return bool(want) and want == product_blobs(t, b)


def this_run(t):
    """The landing decision made in this run, whatever commit it was for, or None."""
    d = t.get("landing_decision")
    return d if isinstance(d, dict) and (d.get("at") or 0) >= (t.get("started") or 0) else None


def pending_fix(s, t, head):
    """The one targeted fix asked for, not made yet at head (no commit since it was asked), or None. Any commit after
    it is the fix, tests or docs only too (a fix can be a test): ready then asks for its decision, once."""
    d = this_run(t)
    if not d or d.get("answer") != "fix" or d.get("base", "") != base_of(t):
        return None
    return d if d.get("head") == head else None


def open_carried(s, t, head, base):
    """The decision request still open for an earlier commit that head only adds tests or docs to: the same request,
    never a second one. Not Merge's (landing_merge, dmalis/shepherdr#882): it says its commit's checks, so a new commit
    is a new request once its own checks finish."""
    a = wait_record.open_ask(t)
    if not a or not a.get("landing") or a.get("landing_merge") or a["landing"] == head or a.get("landing_base", base) != base:
        return None
    if base_moved(s, t, a.get("landing_base_at"), a["landing"]):
        return None   # SD-576: asked before the base moved in what it touches: a new request
    return a if same_product(s, t, a["landing"], head, a.get("landing_product")) else None


def decided_before(t, head):
    """This run's decision for an earlier commit on this base: a new request shows only what changed since it."""
    d = this_run(t)
    return d if d and d.get("head") and d["head"] != head and d.get("base", "") == base_of(t) else None


def since_words(s, t, d, head):
    """A request after an earlier decision: what changed since that decision's commit, and which product files."""
    wt = t.get("worktree")
    a = str(d.get("head") or "")
    out = f"What changed since that decision: git diff {a[:12]}..{head[:12]}"
    if wt and os.path.isdir(wt):
        ok, stat, _ = git(wt, "diff", "--shortstat", f"{a}..{head}")
        if ok and stat.strip():
            out += f" ({' '.join(stat.split())})"
        ok, names, _ = git(wt, "diff", "--name-only", f"{a}..{head}")
        mine = [n for n in names.splitlines() if n.strip() and not side_file(n)] if ok else []
        if mine:
            out += "; its product files: " + ", ".join(mine[:8]) + (f" and {len(mine) - 8} more" if len(mine) > 8 else "")
    return out


MODE_LEFT = {"decides": "if it isn't fully green then, its landing is yours to decide at ready",
             "ask": "if it isn't fully green then, the person decides at ready",
             "merge": "it then merges as Merge says, green or not"}
# the same, said to its worker (review_records.NO_ROUNDS_LEFT)
WORKER_LEFT = {"decides": "your Assistant decides its landing at ready", "ask": "the person decides its landing at ready",
               "merge": "it merges as Merge says, green or not"}


def review_left(s, t):
    """news.typed_words: what review the task has left, from its own settings, so its Assistant never asks for a round
    or a final check it can't have. "" when it has no review gate. Reads no git."""
    if not (t.get("review_gate") or review_records.on(t)):
        return ""
    on, rounds = review_limits(s, t)
    if not on:
        return " · Review: off"
    used = review_ledger.rounds_used(t)
    left = max(rounds - used, 0)
    words = (f"all {rounds} round{'s' if rounds != 1 else ''} used" if not left else
             f"{left} of {rounds} round{'s' if rounds != 1 else ''} left")
    if new(t) or not review_records.final_check(s, t)[0]:
        words += "; no final check"
    else:
        from .review_decide import FINAL_MAX, finals_used
        words += f"; final checks: {max(FINAL_MAX - finals_used(t), 0)} of {FINAL_MAX} left"
    if new(t):
        words += f"; {MODE_LEFT[not_green(s, t)[0]]}" if not left else ""
    return f" · Review: {words}"


# Feedback a73edcb2bc: the share of the work a status says (--done) from which a review round is its next step
WORK_DONE = 90


def next_words(s, t, head=None, at_ready=False, done=None):
    """`status` and `ready`, before any check: the next step when it is a review round or a landing decision, in a
    line, or None. at_ready: said by ready itself, before its slower checks. done: the percent a status says; below
    WORK_DONE a round isn't the next step yet (it would review part of the work), so status says none. Reads git,
    never GitHub; writes nothing."""
    from . import merge_gate
    wt = t.get("worktree") if t.get("mode") == "worktree" else None
    if not (wt and os.path.isdir(wt) and t.get("review_gate")):
        return None
    on, rounds = review_limits(s, t)
    if not on:
        return None
    if not head:
        ok, out, _ = git(wt, "rev-parse", "HEAD")
        head = out.strip() if ok else ""
    if not head or (t.get("start") and merge_gate.in_base(s, t)):
        return None
    used = review_ledger.rounds_used(t)
    if used < rounds:
        # ready: ready_first says a round due, in ready's own words; mid-work (done): a round would review part of it
        if at_ready or review_records.running(t) or (done is not None and done < WORK_DONE):
            return None   # its reviewer runs: reviewed's own wait says the rest
        if review_ledger.review_refusal(s, {**t, "head": head}, wt):
            return (f"Next: a review round for {head[:7]} ({rounds - used} of {rounds} left): run reviewed, not ready; "
                    "ready refuses it until then.")
        return None
    if not new(t):
        return None
    ban = ban_open(s, t, head)
    mode = not_green(s, t)[0]
    green = result(s, t, head) in ("off", "passed") or mode == "merge"
    merge = green and not ban and merge_asks(s, t, head)   # dmalis/shepherdr#882: Merge is Your Assistant decides
    if green and not ban and not merge:
        return None
    fix = pending_fix(s, t, head)
    if fix:
        return f"Next: the one targeted fix your Assistant asked for: {fix.get('words') or '(see its answer)'}. Then ready."
    if decision(s, t, head):
        return None
    a = open_request(t, head, base_of(t)) or open_carried(s, t, head, base_of(t))
    if a:
        return f"Next: your Assistant's landing decision (wait {a['id']}): end your turn until it answers."
    who = "your Assistant decides" if mode == "decides" or green else "the person decides"
    why = (f"Merge is Your Assistant decides, so it decides {head[:7]}'s landing" if merge else
           f"its reviewer flagged a possible ban risk on {head[:7]} (Ban risk: My Assistant decides)" if green else
           f"{'its review round is' if rounds == 1 else f'all {rounds} review rounds are'} used and review isn't fully "
           f"green on {head[:7]}")
    if at_ready:
        return f"Next: {who} its landing ({why}): ready runs its checks first, then asks. Don't ask for a round."
    return f"Next: say ready, and {who} its landing first: {why}. Don't ask for a round."


def ready_first(s, t, wt, head):
    """cmd_ready, right after it reads HEAD and before its slower checks (fetch, GitHub): a review round still due on
    head refuses it at once, in the same words ready's own check would end with. -> the words, or None."""
    from .review_slots import waived_on
    from .review_without import holds
    if not (review_records.on(t) and t.get("review_gate") and wt and os.path.isdir(wt) and head):
        return None
    if holds(t) or waived_on(s, t, wt, head, review_ledger.carried_over) or review_records.running(t):
        return None
    on, rounds = review_limits(s, t)
    if not on or review_ledger.rounds_used(t) >= rounds:
        return None
    from .review_decide import covers as decided
    if decided(s, t, wt, head, review_ledger.carried_over):
        return None
    return review_records.refusal(s, t, wt, review_ledger.review_refusal, review_ledger.carried_over) if review_ledger.review_refusal(s, t, wt) else None


def checks_read(t, head):
    """Shepherdr has read GitHub's checks, all finished, for head itself."""
    pr = t.get("pr") or {}
    at = (pr.get("checks_at") or {}).get("head") or (t.get("pushed") or {}).get("sha")
    return bool(head) and pr.get("checks") in ("passed", "failed") and at == head


def red_reopen(s, t, head, failed):
    """dmalis/shepherdr#882: a check failed at head on a Ready task its Assistant decided to merge (Merge: Your
    Assistant decides): never a hold for the developer, nor straight to its worker. The decision goes back to the same
    Assistant, the failing checks named: one targeted fix, or hold with why (red_request). failed: the red check rows
    (ghnews.pr_news). -> whether it was reopened."""
    if not head or not merge_decides(s, t):
        return False
    d = decision(s, t, head)
    if not (d and d.get("answer") in LANDS):
        return False
    names = check_names(failed)
    if not to_decide(s, t, f"a check failed after its Assistant decided to merge it: {names}"):
        return False
    t.pop("auto_merge", None)
    t.pop("landing_decision", None)   # its Merge no longer speaks for head: nothing merges it till the new answer
    red_request(s, t, head, names)
    return True


def red_request(s, t, head, names, merged=True):
    """The decision request again, after a red check (red_reopen): its typed wait to the same Assistant, offering the
    one targeted fix while it is unused, and hold."""
    one_fix, left = not fixes(t), has_rounds_left(s, t)
    choices = (["fix"] if one_fix else []) + ["hold"]
    wid = secrets.token_hex(8)
    q = (f"{s.name(t)}: " + (f"a check failed on {head[:7]} after your decision to merge it: {names}. It never merges "
                             "with a red check, so decide again: " if merged else
                             f"its checks finished on {head[:7]}, and some failed: {names}. It never merges with a red "
                             "check, so decide: ") + YOURS + " " +
         ("--land fix \"<the one fix>\" (its worker fixes it; fresh checks and a new decision, " +
          ("through a review round, since rounds are left), " if left else "no review round), ") if one_fix else "") +
         "--land hold \"<why>\" (On hold for the developer, your why on its card): "
         f"shepherdr-task answer {s.ref(t)} --wait {wid} --land <it>." +
         ("" if one_fix else " Its one targeted fix is used already."))
    ask = {**ask_fields(s, t, head, wid, q, choices), "landing_checks": True, "red": names, "checks_word": "failed",
           "landing_merge": True, **({"landing_rounds_left": True} if left else {})}
    return open_landing(s, t, ask)


DECIDED_LINE = "- Landing decided by your Assistant: "


def with_decision_note(s, t, text):
    """dmalis/shepherdr#882: ready's details with its Assistant's landing decision on the commit handed in, and its
    checks then (passed, failed, running or not started), once: an earlier hand-in's line goes."""
    keep = [x for x in str(text or "").split("\n") if not x.startswith(DECIDED_LINE)]
    text = "\n".join(keep).rstrip()
    d = decision(s, t, t.get("head")) if t.get("head") and merge_decides(s, t) else None
    if not d or d.get("by") == "person":
        return text or None
    line = (f"{DECIDED_LINE}{ANSWERS.get(d.get('answer'), d.get('answer'))} on {str(d.get('head'))[:7]}"
            + (f" ({' '.join(str(d['words']).split())[:200]})" if d.get("words") else "") + f"; its checks then: {d.get('checks') or 'not read'}")
    return f"{text}\n{line}" if text else line


def checks_state(t, head):
    """dmalis/shepherdr#882: head's checks as Shepherdr read them when a decision was made: "passed", "failed",
    "running" (its pull request's checks not all finished), or "not started" (no pull request yet)."""
    pr = t.get("pr") or {}
    if checks_read(t, head):
        return pr["checks"]
    return "running" if pr.get("number") or pr.get("url") else "not started"


def checks_words(t, head, none=None):
    """GitHub's checks as Shepherdr last read them, said for the commit they ran on, never assumed green. none: why its
    repo has no GitHub checks at all (github.no_checks), so no merge is promised a wait for checks that never come."""
    pr = t.get("pr") or {}
    word = pr.get("checks")
    at = (pr.get("checks_at") or {}).get("head") or (t.get("pushed") or {}).get("sha")
    if (not pr or not word) and none:
        return (f"none: its repo has no GitHub checks ({none}), so no GitHub check will run; a merge on this decision "
                "waits only for checks another service may post, and is held on any red one")
    if not pr or not word:
        return ("none read yet for this commit: they run once it is handed in, and a merge on this decision waits "
                "for all of them to finish and is held on any red one")
    if at and at != head:
        return f"{word} on an earlier commit ({at[:7]}); none read yet for {head[:7]}"
    return f"{word} on {head[:7]}"


def no_checks_of(s, t):
    """github.no_checks for t's repo while none of its checks were read (else None: what was read is said): its pull
    request's, else its folder's on GitHub (a decision ready opens before its first pull request)."""
    pr = t.get("pr") or {}
    if pr.get("checks"):
        return None
    from .github import github, no_checks
    repo = pr.get("repo") or (github(s) if s is not None else None)
    return no_checks(repo) if repo else None


def answer_refused(s, t, a, args, other, person=True):
    """asks.cmd_answer, before any answer path (words, --settled, --follow-up, --review-more, --final-check, --land):
    a wait that is the person's takes only their own answer, and a landing request only --land. other: the answer is
    one of the older decisions. person: whose it is is read here (False with settlement on: may_settle decides it, as
    the authority keys stand when it is answered, layer 10c). -> the words, or None."""
    if not a or a.get("id") != getattr(args, "wait", None) or a.get("outcome"):
        return None
    from .vision_hold import by_person
    if person and a.get("person") and new(t) and not by_person(args):   # older tasks: their path, as their briefs said
        return (f"Wait {a['id']} on {s.name(t)} is the person's to decide (When review isn't fully green: Ask me): only "
                "their own answer from its card or shell settles it. Nothing was answered.")
    if a.get("landing") and other:
        return (f"Wait {a['id']} on {s.name(t)} is its landing decision: answer it with --land merge, follow-up, fix or "
                "hold, as it offers. Nothing was answered.")
    return None


def keep_decision(s, t, head, base, at_point, how, words, by, wid, checks_seen, base_commit=None, ban=None,
                  ban_at=None, checks_word=None, merge=False, round_left=False):
    # round_left: review rounds were left when it was asked, so a fix it asks for goes through one (fix_words)
    """The decision kept on the task (answer(): only an explicit --land), bound to its commit, base, the point it parts
    from, the base's commit it was asked on (SD-576: base_moved) and its product files' exact blob hashes
    (product_blobs). ban: the reviewer's ban-risk line it settles; ban_at: the round that flagged it (ban_mark)."""
    at = now()
    blobs = product_blobs(t, head)
    t["landing_decision"] = {"head": head, "base": base, "answer": how, "words": words, "by": by, "at": at,
                             "wait": wid, **({"point": at_point} if at_point else {}),
                             **({"base_at": base_commit} if base_commit else {}),
                             **({"product": blobs} if blobs else {}), "checks_seen": bool(checks_seen),
                             "checks": checks_word or checks_state(t, head),
                             **({"ban_risk": ban, "ban_at": ban_at} if ban else {}),
                             **({"merge": True} if merge else {}), **({"round": True} if round_left else {})}
    if how == "fix":
        t.setdefault("landing_fixes", []).append({"head": head, "at": at, "words": words})
    if how == "follow_up":
        # saved first: the intent, before anything is filed (follow_ups_pass files it, and says "#n" only once GitHub
        # confirms it)
        t.setdefault("follow_ups", []).append({"id": secrets.token_hex(4), "finding": words, "state": "intent",
                                               "head": head, "at": at})
    t.pop("review_out", None)
    s.dirty = True


def rebased_only(s, t, a, head, by):
    """answer(), a request asked at head whose base moved since: its worker has rebased it onto that base, and its
    worktree's commit now replays exactly head's own change (replayed: carry_rebase's rule). Then the answer is for head,
    and the worker's next ready carries it to the rebased commit, as a decision made before the rebase would be; never
    refused again and again while the worker waits for it (other spaces' Assistants, 2026-12-03). The person's own
    answer binds only its commit (#923). -> bool."""
    wt, was = t.get("worktree"), a.get("landing_point")
    if by == "person" or not (wt and os.path.isdir(wt) and was and head) or a.get("landing_base", base_of(t)) != base_of(t):
        return False
    ok, now_head, _ = git(wt, "rev-parse", "HEAD")
    at = point(s, t, now_head) if ok and now_head and now_head != head else None
    return bool(at) and not base_moved(s, t, at, now_head) and replayed(wt, was, head, at, now_head)


def answered_again(args, t, name):
    """#883's follow-up: `answer --wait <wid> --land <how>` on a wait answered already, judged by the decision saved on
    it. The same choice: said as a success that sends and decides nothing again (the person's card retries what came
    after it: its hand-up taken back), True. Another choice: Fail naming the one saved, so a stale card never reports
    success. False: no decision of this wait's saved (answered another way, or not yet)."""
    d, how = t.get("landing_decision") if isinstance(t.get("landing_decision"), dict) else {}, getattr(args, "land", None)
    saved, asked = d.get("answer"), ANSWER_OF.get(str(how or "").strip().lower())
    if how is None or d.get("wait") != args.wait or saved not in ANSWERS:
        return False
    if asked != saved:
        raise Fail(f"That wait on {name} is answered already with “{ANSWERS[saved]}”, so “{ANSWERS.get(asked, how)}” wasn’t saved. Nothing was sent again.")
    from .output import say
    say(args, {"wait": args.wait, "how": "answered", "sent": False, "already": True, "land": saved.replace("_", "-")},
        f"{name}: wait {args.wait} is answered already with “{ANSWERS[saved]}”: nothing was sent or decided again.")
    return True


def answer(s, t, wid, how, words, by):
    """`answer --wait <id> --land <how>`: the decision, kept on the task bound to its commit and base. -> the words for
    its worker. Fail (nothing answered) when the wait isn't the decision request, or the answer isn't offered."""
    how = ANSWER_OF.get(str(how or "").strip().lower())
    if not how:
        raise Fail("--land is merge, follow-up, fix or hold. Nothing was answered.")
    a = t.get("ask") if isinstance(t.get("ask"), dict) else None
    if not a or a.get("id") != wid or not (a.get("landing") or a.get("review")):
        raise Fail(f"Wait {wid} on {s.name(t)} isn't a decision about its landing: answer it without --land. Nothing "
                   "was answered.")
    if a.get("person") and by != "person":
        raise Fail(f"Wait {wid} on {s.name(t)} is the person's to decide (When review isn't fully green: Ask me, or Who "
                   "decides: the person): only their own answer from its card lands it. Nothing was answered.")
    if not (head := a.get("landing")):   # the person's card (`ask`): the commit its worktree is at now
        wt = t.get("worktree")
        ok, out, _ = git(wt, "rev-parse", "HEAD") if wt and os.path.isdir(wt) else (False, "", "")
        head = out.strip() if ok else t.get("head")
    if not head:
        raise Fail(f"{s.name(t)}'s worktree isn't here, so Herdr can't say which commit the decision is for. Nothing was "
                   "answered.")
    base, at_point = a.get("landing_base", base_of(t)), a.get("landing_point")
    if (base != base_of(t) or (at_point and a.get("landing") and point(s, t, head) not in (None, at_point)) or
            base_moved(s, t, a.get("landing_base_at"), head, replays=by != "person")) and not rebased_only(s, t, a, head, by):
        raise Fail(f"Wait {wid} on {s.name(t)} was asked for another base than its pull request's now: its worker's "
                   "next ready asks again, with the change as it merges now. Nothing was answered.")
    if a.get("red") and how in LANDS:
        raise Fail(f"A check failed on {s.name(t)} at {str(head)[:7]} ({a['red']}): it can't merge as it is. One targeted "
                   "fix (--land fix \"<the one fix>\"), or put it on hold (--land hold \"<why>\"), as it offers. Nothing "
                   "was answered.")
    # a hold's why keeps its lines: its card's heading is the first, the rest under it (dmalis/shepherdr#730);
    # kept whole, as sent to its worker (dmalis/shepherdr#598)
    words = answer_words(words, how).strip()
    if (how == "fix" and not a.get("person") and a.get("landing") and isinstance(a.get("choices"), list)
            and ANSWERS["fix"] not in a["choices"] and not fixes(t)):
        raise Fail(f"{s.name(t)} has review rounds left: a fix goes through one, not a targeted fix. Merge it, merge it "
                   "with a follow-up, or put it on hold (--land hold \"<why>\"). Nothing was answered.")
    if how == "fix" and fixes(t):
        raise Fail(f"{s.name(t)} already had its one targeted fix: merge it, merge it with a follow-up, or put it on hold "
                   "(--land hold \"<why>\"). Nothing was answered.")
    if how in ("fix", "follow_up", "hold") and not words:
        raise Fail(f"--land {how.replace('_', '-')} takes its words: " +
                   {"fix": "the one fix", "follow_up": "the finding to file", "hold": "why"}[how] + ". Nothing was answered.")
    keep_decision(s, t, head, base, at_point, how, words, by, wid, bool(a.get("landing_checks")),
                  a.get("landing_base_at"), a.get("ban_risk"), a.get("ban_at"), a.get("checks_word"),
                  bool(a.get("landing_merge")), bool(a.get("landing_rounds_left")))
    green = result(s, t, head) in ("off", "passed")
    return {"merge": f"(Shepherdr decided: {s.name(t)} merges as it is" + (
                (", its reviewer's ban-risk flag settled" if all(is_ban(s, t, x) for x in parse(a["ban_risk"]) or [])
                 else ", its reviewer's Ask me first line settled") if green and a.get("ban_risk") else
                "" if green else ", its last fix not reviewed again") + ". Say ready again.)",
            "follow_up": f"(Shepherdr decided: {s.name(t)} merges as it is, and this goes to the Feedback page as a "
                         f"follow-up, filed once the person says yes there: {words}. Say ready again; don't file it "
                         "yourself.)",
            "fix": f"(Shepherdr asked for one targeted fix: {words}." + (f" A check failed on its pull request: {a['red']}."
                                                                          if a.get("red") else "") +
                   " " + (FIX_ROUND if a.get("landing_rounds_left") else FIX_NEXT + " on the new commit") + ".)",
            "hold": f"(Shepherdr put {s.name(t)} on hold for the person: {ended(words)} Say ready again: it hands in and waits "
                    "On hold, its branch and pull request kept.)"}[how]


# ---- ready's policy and the merge guard -------------------------------------------------------------------------

def policy(s, t, merge):
    """The merge policy ready goes by (hand_in.finalize): "ask" where Merge would merge on its own and a hold is the
    person's, or the task is On hold; else Merge's own. Keeps t["landing_held"] ({head, why}) while it holds,
    t["on_hold"] while it is On hold, and t["landing_checked"]: the commit it was decided for (merge_hold)."""
    if not new(t):
        p = proof_hold.policy(s, t, merge)
        if review_risk.policy(s, t, merge) != merge:
            p = "ask"
        if vision_hold.policy(s, t, merge) != merge:
            p = "ask"
        return p
    head = t.get("head")
    for k in ("landing_held", "on_hold"):
        t.pop(k, None)
    # dmalis/shepherdr#882: Your Assistant decides: its decision to merge it (merge or follow-up) merges it once its
    # checks pass; anything else (On hold, no decision: a hold that is the developer's) waits for their Accept
    merge = merge_now(s, t, merge)
    would = merge in ("auto", "checks")
    banned = ban_held(s, t, head)   # its Assistant held a ban-risk flag: On hold (below), never "undecided"
    why = (person_hold(s, t, head) or (BAN_UNBOUND + "." if ban_open(s, t, head) and not banned else None)) if head \
        else None
    p = merge
    if why:
        t["landing_held"] = {"head": head, "why": why}
        p = "ask" if would else merge
    if vision_hold.policy(s, t, merge) != merge:
        p = "ask"
    if proof_hold.policy(s, t, merge) != merge:
        p = "ask"
    if head:
        t["landing_checked"] = head
        d = decision(s, t, head)
        # a ban-risk hold is On hold whatever else holds it too (proof, the vision file): the person sees why
        if not why and d and d.get("answer") == "hold" and (p == merge or banned):
            t["on_hold"] = {"why": d.get("words") or UNDECIDED, "at": now(), "head": head, "next": ON_HOLD_NEXT}
            p = "ask" if would else p
    return p


def rejudge(s, t):
    """A Ready task's hold saved for the person at ready (landing_held) is judged again on each read of its pull
    request (tick.py), never kept as it was: a hold an older rule saved ("Fix the uninstall call flood": words its list
    didn't hold, held for the person) goes to its Assistant as its landing decision, opened now (a request stands in
    Ready: wait_record.standing); once that decision lands it, Merge's own policy is set, so it merges with no worker
    saying ready again. A hold that is still the person's keeps today's words. -> the request opened, else None."""
    held, head = t.get("landing_held"), t.get("head")
    if not (new(t) and DECIDING_STATES.get(t.get("state")) and isinstance(held, dict) and head and held.get("head") == head
            and not t.get("merged") and not accepted(t, head)):
        return None
    if any(f.get("head") == head for f in fixes(t)):
        return None   # its Assistant asked for one fix at this commit: its worker (or the next one) makes it first
    from .settings import merge_policy
    was = held.get("why")
    p = policy(s, t, merge_policy(s, t))
    now_held = t.get("landing_held") or {}
    if now_held.get("why") != was:
        if t.get("waits_why") == was:
            # the card and the app's Merge row read waits_why: today's words, never the old rule's "Waits for you"
            t["waits_why"] = now_held.get("why")
        s.dirty = True
    if not now_held and p in ("auto", "checks") and t.get("pr"):
        t["auto_merge"] = p   # nothing of the person's left, its Assistant's decision (or none needed) lands it
        s.dirty = True
        return None
    if now_held and ban_open(s, t, head) and not open_request(t, head, base_of(t), point(s, t, head), s):
        # it stays Ready, its request standing there (wait_record.standing): the answer lands it on the next read
        # with no worker needed (one may be gone); the news pass tells and retries it as any landing request
        return request(s, t, head, result(s, t, head), True, has_rounds_left(s, t))
    return None


def card_words(t):
    """The card's why while a hold is the person's, else None."""
    return review_risk.card_words(t) if not new(t) else (t.get("landing_held") or {}).get("why")


UNDECIDED = "its Assistant couldn't decide its landing"
ON_HOLD_NEXT = "the person reads it and merges it from its card, or closes it"


def ended(words):
    """words as a sentence: its own closing period kept, one added only when it has none (Feedback 0742d09781: a why
    that ended in its own read 'fixes these three first..' in ready's words and on the hold line)."""
    words = str(words or "").rstrip()
    return words if words.endswith((".", "!", "?")) else words + "."


def on_hold_line(t):
    """"On hold: <why>" while the task is On hold at its commit (agents.ready_wait, core/tasks.js onHoldLine), else
    None, on one line (its why keeps its own lines for its card). Its next step is ON_HOLD_NEXT, said where it is handed in."""
    h = t.get("on_hold")
    if not isinstance(h, dict) or (h.get("head") and t.get("head") and h["head"] != t["head"]):
        return None
    return "On hold: " + (" ".join(str(h.get("why") or "").split()) or UNDECIDED)


def hold_it(t, why):
    """A merge Herdr makes on its own, held: its queued merge dropped, its card saying why. -> HELD."""
    t.pop("auto_merge", None)
    t["waits_why"] = why
    return HELD


def merge_hold(s, t, head, accept=False):
    """At GitHub's merge call itself (merge_guard.pr_merge): -> the wait's words, or None. The person's own Accept merges
    what they accepted (Accept's caller guard keeps an agent's out: refused); every merge Herdr makes on its own is
    held while a hold is the person's or the task is On hold, and at another commit than the one decided for. The
    vision file's hold (vision_hold.merge_hold) is its callers' own next step."""
    if not new(t):
        # a task started before keeps its old review rules (review_risk); Proof asked for and none yet holds it too
        from .review_risk import merge_hold as risk_hold
        r = risk_hold(t, head, accept)
        head = head or t.get("head")
        if r or accept or s is None or accepted(t, head) or not proof_missing(s, t):
            return r
        return hold_it(t, proof_missing(s, t))
    head = head or t.get("head")
    if (accept or accepted(t, head)) and on_hold_line(t) and not hold_seen(t):
        # layer 8 (a go-live hold merged on a Mark as done): an Accept passes its On hold only from the card that showed
        # that hold (accept --on-hold, kept as landing_accepted's "held"); one given before it, never
        return hold_it(t, ended(on_hold_line(t)))
    if accept or accepted(t, head):
        # the person's Accept of this commit (kept by merge_gate.cmd_accept as landing_accepted, so a merge that first
        # waits on its checks, the tick's retry, still merges what they accepted, and nothing else)
        t["landing_checked"] = head
        for k in ("landing_held", "on_hold"):
            t.pop(k, None)
        return None
    if s is not None and accepted(t, head, red=True) and (why := persons(s, t)):
        # layer 8 review: a red base's Accept passes that red base only: the developer's holds now, read live at every
        # retry (Merge changed to Ask the developer first since, On hold, Ask me first, proof), still hold
        return hold_it(t, why.rstrip(".") + ".")
    if t.get("landing_held") or on_hold_line(t):
        return hold_it(t, (t.get("landing_held") or {}).get("why") or ended(on_hold_line(t)))
    checked = t.get("landing_checked")
    if checked and head and head != checked:
        from .review_ledger import moved_reviewed
        if head not in moved_reviewed(t, {checked}):
            return hold_it(t, MOVED + ".")
    if shown(t) != base_of(t):
        # #730, dmalis/shepherdr#882: its card shows a merge into another branch (its Assistant's decision withdrawn for
        # it too): the developer's Accept, never Herdr's own merge, before GitHub is read
        return base_held(t, shown(t))
    if s is not None and head and undecided(s, t, head):
        return ask_again(s, t, head) or hold_it(t, UNBOUND + ".")
    if s is not None and head and merge_undecided(s, t, head):
        return hold_it(t, (MERGE_UNBOUND if merge_decides(s, t) else SWITCHED) + ".")
    if s is not None and head and ban_open(s, t, head):
        # Ban risk: My Assistant decides, and no decision to merge, shown the flag, for head: held from the Assistant's
        # --land hold on (On hold), before its worker hands in again
        return hold_it(t, (ban_held(s, t, head) or BAN_UNBOUND) + ".")
    if s is not None and head and proof_missing(s, t):
        # SD-576 (dmalis/shepherdr#750): Proof asked for and none yet holds every merge Herdr makes on its own, read now
        # (not only ready's flag: a merge before ready, or with its proof line changed since)
        return hold_it(t, proof_missing(s, t))
    return None


def proof_missing(s, t):
    """SD-576 (dmalis/shepherdr#750): Proof asked for (read now) and the task has none yet: the hold's words, or None.
    Every merge point asks it, for a task started before this policy too."""
    return proof_hold.WHY if not t.get("proof") and proof_hold.asked(s, t) else None


def accepted(t, head, into=None, red=False):
    """The person's Accept (merge_gate.cmd_accept's landing_accepted) is of head and the base its pull request has now:
    into, the branch GitHub shows (view_hold), else the one its card shows (shown). A red base's Accept (RED_MAIN) is
    an Accept of that red base only (red: main_breaks.bypass asks), never of a hold it wasn't given for."""
    a = t.get("landing_accepted")
    return bool(head) and isinstance(a, dict) and a.get("head") == head and a.get("base", "") == (into or shown(t)) \
        and (red or a.get("only") != RED_MAIN)


# layer 8 (#832, #934): the Accept a red base offers (main_breaks.hold's base_wait.accept, while only that red base holds
# a task whose own checks pass), kept as landing_accepted's "only": it passes that hold, and every other still holds
RED_MAIN = "main-red"


def red_main_moved(s, t, args):
    """merge_gate.cmd_accept, under each lock it holds: a red base's Accept (accept --red-main <commit>) is recorded
    only for the commit and branch its offer names now (the card's), and only while nothing else holds it for the
    developer (persons(), read now): a click never clears a hold its card didn't show. -> the words, or None."""
    named, w, now = str(getattr(args, "red_main", None) or ""), t.get("base_wait") or {}, card(t)
    offer = str((w.get("accept") or {}).get("head") or "")
    if named and not (len(named) >= 7 and offer.startswith(named) and offer == now["head"] and w["base"] == now["into"]):
        return (f"Its card offered a merge while its base is red for commit {named[:7]}; it is commit {now['head'][:7]} "
                f"into {now['into']} now: nothing accepted. Look at its card again and decide there.")
    # layer 8 review: an app from before the red base's Accept had its kind sends only its card: while that Accept is
    # offered for the card's commit, a hold its red-main card never showed refuses it too
    why = persons(s, t) if named else getattr(args, "card", False) and not getattr(args, "on_hold", None) and offer \
        and offer == now["head"] and held_now(t)
    return (f"Its card offered a merge while its base is red, and it waits for you for another reason now: "
            f"{why.rstrip('.')}. Nothing accepted. Look at its card again and decide there.") if why else None


BASE_MOVED = ("Waits for your Accept: its pull request on GitHub merges into another branch than the one Shepherdr "
              "decided its landing for")


BASE_COMMIT_MOVED = ("Waits for your Accept: its base on GitHub changed in a file this change touches, since its landing "
                     "was decided")


SHOWN = "landing_shown"   # the branch a #730 hold's card shows (base_held): the developer's Accept is for it


def shown(t):
    """The branch the task's card shows its pull request merging into: a #730 hold's (SHOWN), else its base."""
    return t.get(SHOWN) or base_of(t)


CARD = "landing_card"   # the approval record as the app reads it (keep_cards): what a Ready card shows and Accept sends


def card(t):
    """dmalis/shepherdr#882, the one approval record: the commit and the branch a Ready card shows its merge for. Its
    words say them, its Accept sends them back (merge_gate.cmd_accept: refused when they aren't the record's now, kept
    as landing_accepted when they are), and the merge checks GitHub against them right before its call (view_hold,
    github_port.GhCli.merge). -> {head, into}. #923: a vision hold's head when one holds (the pair its card shows:
    a push GitHub showed after ready), so the card and the pair's --head are one commit."""
    return {"head": (t.get("vision_held") or {}).get("head") or t.get("head") or "", "into": shown(t)}


def carded(t):
    """#882: a task whose Accept merges a commit while it can (its pull request, or its branch, whether or not a pull
    request is on record yet): it has an approval record, and an Accept from the app names it."""
    return bool(t.get("head") and (t.get("pr") or t.get("mode") == "worktree" and not t.get("nothing_to_merge"))
                and not t.get("merged") and not t.get("closed_unmerged"))


def keep_cards(tasks):
    """The list's save (store.Store.save): each carded task keeps its record (CARD) for the app, written from card()
    only, never worked out again there (the app shows it on a Ready card); any other has none."""
    for t in tasks or []:
        if isinstance(t, dict):
            t.update({CARD: card(t)}) if carded(t) else t.pop(CARD, None)


def expire(t):
    """#882, #923: the person's Accept (its record) and every merge it asked for (merge_asked; dequeued: back in
    GitHub's queue; merge_queued: its entry there, which the scheduler would queue again; auto_merge: a retry once its
    checks pass; merge_requested: its agent's merge here) end together, never one without the other: whatever comes
    next asks for its own Accept."""
    for k in ("landing_accepted", "merge_asked", "dequeued", "merge_queued", "auto_merge", "merge_requested"):
        t.pop(k, None)
    if isinstance(t.get("base_hold"), dict):
        t["base_hold"].pop("dropped", None)   # layer 8 review: the queue retry a red base set aside (systemic.let_go)


MERGE_ON_ITS_WAY = ("landing_accepted", "merge_asked", "dequeued", "merge_queued", "auto_merge", "merge_requested")


def withdraw(t):
    """Layer 8 (#832): the person's Stop on a Ready task whose merge is on its way. Its Accept and every merge it asked
    for end (expire), and it leaves GitHub's merge queue and auto-merge (github.unqueue) when it is there. Kept as
    merge_withdrawn = {at, confirmed, why?}. -> the words for the person, saying whether GitHub confirmed, or None
    when no merge was on its way."""
    if t.get("merged") or not any(t.get(k) for k in MERGE_ON_ITS_WAY):
        return None
    expire(t)
    t.pop("merge_by", None)
    pr = t.get("pr") or {}
    if not (pr.get("repo") and pr.get("number")):
        t["merge_withdrawn"] = {"at": now(), "confirmed": True}
        return "Its merge is withdrawn: Shepherdr won't merge it."
    # review round 1: the one settling of a queue entry (queue_owed.settle): out of the queue, then off auto-merge
    # (GitHub keeps that on a pull request it takes out of its queue), confirmed only on GitHub's word that both are off;
    # one it didn't confirm stays owed (dequeue_owed), settled by the scheduler (owed_pass) and before any merge
    from . import queue_owed
    try:
        err, took = queue_owed.settle(t, pr["number"], pr["repo"])
    except Exception as e:  # noqa: BLE001: an answer GitHub didn't give is said as such, never a crash in the Stop
        err, took = str(e) or "GitHub didn't answer", False
    if err is None:
        t["merge_withdrawn"] = {"at": now(), "confirmed": True}
        return ("Its merge is withdrawn: GitHub confirmed it left the merge queue and auto-merge." if took else
                "Its merge is withdrawn: Shepherdr won't merge it, and GitHub confirmed it isn't queued there.")
    queue_owed.owe(t, pr["number"], pr["repo"])
    t["merge_withdrawn"] = {"at": now(), "confirmed": False, "why": str(err)[:300]}
    return (f"Shepherdr won't merge it, but GitHub didn't confirm it left the merge queue and auto-merge ({str(err).strip()}):"
            " it may still merge there; Shepherdr keeps taking it out until GitHub confirms.")


def unbound(t, head, into, same=None, s=None):
    """dmalis/shepherdr#923, the one check every merge path makes right before it acts: GitHub's merge, its scheduled
    retries and the queue's (merge_gate._merge_now, before any wait; merge_guard.pr_merge through view_hold), Accept's
    merge here and `merge --rebased` (unbound_here), and ready's hand-in (hand_in.finalize). The person's Accept
    (landing_accepted) binds one head and one destination: head, into are the commit this merge would land and the
    branch it lands in (None: not read, that one not compared). same(a, b): commit b counts as the accepted a (`merge
    --rebased`: a, rebased). Either another: the Accept and every merge it asked for end together (expire), and what
    comes next is that commit's own Merge policy (#882; s: a Merge on its own keeps its own retry), or the developer's
    Accept again. -> the Accept it ended, or None."""
    if not isinstance(a := t.get("landing_accepted"), dict) or (
            not head or a.get("head") == head or same and same(a.get("head"), head)) and (
            into is None or a.get("base", "") == into):
        return None
    expire(t)
    t.pop("merge_by", None) if t.get("merge_by") == "person" else None   # whatever lands next isn't their Accept's
    t.update(auto_merge=own) if s is not None and (own := merge_policy(s, t)) in ("auto", "checks") else None
    return a


def unbound_words(was, head, into):
    """A card's words once unbound() ended the Accept `was`: what it was for, and what it would land now."""
    return (f"Waits for you to merge it: your Accept was for commit {str(was.get('head') or '')[:7]} into "
            f"{was.get('base')}, and it is commit {(head or '')[:7]} into {into} now.")


def unbound_hold(t, head, into, accept=False, s=None, said=None):
    """#923, at GitHub's merge (_merge_now, view_hold): unbound(). Another branch, or the person's own Accept (accept:
    it named this card's pair just now), holds (#730's: merge_gate.merge_waits' HELD, never a failure for its worker),
    its card showing the branch GitHub merges into now; another commit alone is that commit's own landing policy's to
    decide, read next at this same merge (#882: merge_hold), and an older task's, which has none, holds. said: GitHub
    isn't at the commit Herdr pushed (merge_wait.head_waits): its head is compared only once GitHub has shown the
    accepted commit (seen), since a read before that may be the commit before the push. -> HELD, or None."""
    a.update(seen=True) if (a := t.get("landing_accepted")) and head and not said and head == a.get("head") else None
    was = unbound(t, (head := None if said and not (a or {}).get("seen") else head), into, s=s)
    if not was or not accept and new(t) and was.get("base", "") == (into or was.get("base", "")):
        return None
    into, old, at = into or was.get("base") or base_of(t), was.get("base"), str(was.get("head"))
    pair = head and head != at and f": your Accept was for {at[:7]}, and it is at {head[:7]} now" or ""
    again = " Its agent hands it in again at that commit (ready) before it can merge." * bool(pair and head != card(t)["head"])
    return base_held(t, into, old, (f"{BASE_MOVED} ({old}, now {into})" if old != into else MOVED) + pair + "." + again)


def unbound_here(s, t, same=None, tip=None):
    """#923, at a merge here (Accept's fast-forward or its agent asked to merge it, `merge --rebased`): unbound() for its
    branch's tip now (tip: the one its caller read, and lands) into its base, its card saying so. -> the refusal's
    words (nothing merged), or None."""
    from .merge_gate import branch_tip
    if not (was := unbound(t, tip := tip or branch_tip(s, t), into := base_of(t), same)):
        return None
    t["waits_why"] = unbound_words(was, tip, into)
    return f"{s.name(t)} isn't merged: nothing merged here. {t['waits_why']}"


def same_change(folder, a, b, base):
    """#923, `merge --rebased`: commit b is exactly commit a's own commits on branch base, rebased: as many, in order,
    each one's own change replayed onto the one before it (git merge-tree, clean) its rebased copy's tree, every byte
    (binary files too). A commit added on the way (an edit and its revert too), a merge, or a conflict resolved, is
    another change, and asks again; so does a git that can't replay it (before 2.40: merge-tree --merge-base). base: a
    commit (merge_rebased reads its branch once)."""
    from .after_merge import _put
    if not (a and b) or a == b:
        return bool(a and b)
    # (commit, parent) of each tip's commits its base hasn't, oldest first (a merge's row has two parents)
    ours, theirs = ([r.split() for r in git(folder, "rev-list", "--reverse", "--parents", f"{base}..{x}")[1].splitlines()]
                    for x in (a, b))
    return bool(ours) and len(ours) == len(theirs) and all(len(r) == 2 for r in ours + theirs) and all(
        (put := _put(folder, cp, dp, c))[1] and put[0] == git(folder, "rev-parse", f"{d}^{{tree}}")[1]
        for (c, cp), (d, dp) in zip(ours, theirs))


def card_moved(t, args):
    """merge_gate.cmd_accept, under each lock it holds: an Accept sent from a card (--commit, --into; --card: from the
    app, which always names one while its pull request can merge) that isn't the record now (a newer hand-in, or GitHub
    retargeted it since): nothing accepted, the card shown again. None when it is, or when the Accept names no card
    (the person's own shell: the record now). #923: a vision pair's --head is that same commit, never another one the
    Accept would bind instead. -> the words, or None."""
    now, commit, into = card(t), str(getattr(args, "commit", None) or ""), getattr(args, "into", None)
    other = (head := str(getattr(args, "head", None) or "")) and not (len(head) >= 7 and now["head"].startswith(head))
    if not other and (not (commit or into or getattr(args, "card", False) and carded(t)) or (
            len(commit) >= 7 and now["head"].startswith(commit) and into == now["into"])):
        return None
    shown = (f"commit {commit[:7]} into {into}" if commit and into else "no commit and branch") + (
        f", and its Accept named commit {head[:7]}" if other else "")
    return (f"Its card showed {shown}; it is commit {now['head'][:7]} into {now['into']} now: nothing accepted. Look at "
            "its card again and decide there.")


def base_held(t, into, was=None, why=None):
    """#730: a merge into branch `into`, not the one its landing was decided (was: the person's Accept given) for,
    waits for the developer's Accept, its card showing that branch (SHOWN). why: other words (view_hold: its head).
    #923: an Accept for another branch ends here too, with every merge it asked for (the tick's retarget: checks_done)."""
    unbound(t, None, into)
    t.pop("auto_merge", None)
    t[SHOWN], t["waits_why"] = into, why or f"{BASE_MOVED} ({was or base_of(t) or 'main'}, now {into})."
    return HELD


def accept_hold(s, t, v, accept=False):
    """merge_gate.decide, the first thing it does with GitHub's view at the one merge call, before any wait of its
    checks (layer 8, #923: any later read): the person's Accept binds its head and branch (unbound_hold, its commit
    once GitHub has shown the one pushed). One this read ends is over with every merge it asked for, and the commit
    GitHub shows now is its own landing policy's to decide here (merge_hold), its card saying what the Accept was for
    and what it is now (unbound_words). -> the wait's words, or None."""
    a = t.get("landing_accepted")
    if not isinstance(v, dict) or not isinstance(a, dict):
        return None   # #882: an older task's Accept too
    from .merge_wait import head_waits
    at, to = v.get("headRefOid") or t.get("head"), v.get("baseRefName")
    if (held := unbound_hold(t, at, to, accept, s, head_waits(t, v))) or "landing_accepted" in t:
        return held
    if held := merge_hold(s, t, at):
        t["waits_why"] = unbound_words(a, at, to or base_of(t))
    return held


def view_hold(t, v, accept=False, s=None):
    """merge_guard.pr_merge, with the view it merges on (read now): a pull request GitHub shows into another base
    than the one its landing was decided (or the person's Accept given) for is held, and (SD-576) one whose base
    commit on GitHub (baseRefOid) moved under its decision in what it touches. The person's Accept was bound to this
    view first (accept_hold). -> the wait's words, or None."""
    if not isinstance(v, dict):
        return None
    into, to, at = retarget(t, v), v.get("baseRefName"), v.get("headRefOid")
    if new(t) and into and not accepted(t, at or t.get("head"), into):
        return base_held(t, to)
    if not new(t):
        return None
    t.pop(SHOWN, None) if not into else None   # GitHub shows its own base: no #730 card
    d = t.get("landing_decision")
    head, on = v.get("headRefOid") or t.get("head"), v.get("baseRefOid")
    if (s is not None and not accept and isinstance(d, dict) and d.get("answer") in LANDS
            and (d.get("at") or 0) >= (t.get("started") or 0) and d.get("base_at") and on and on != d["base_at"]
            and not accepted(t, head)):
        # this clone's remote-tracking ref may be behind: GitHub's own base commit is what this merge lands on. Not
        # here yet: the tick fetches it (vision_hold.fetch_owed: never at the merge, with the task list held) and the
        # merge tries again; one still missing after its grace can't be told apart from a move, and waits
        from . import vision_hold as vh
        wt = t.get("worktree")
        if wt and os.path.isdir(wt) and not git(wt, "cat-file", "-e", on + "^{commit}")[0]:
            owe = t.get("vision_fetch") or {}
            if owe.get("oid") != on:
                owe = t["vision_fetch"] = {"name": into or base_of(t) or "main", "oid": on, "since": now()}
            if now() - (owe.get("since") or 0) < vh.FETCH_GRACE_MS:
                return vh.fetching(t)
        if base_moved(s, t, d["base_at"], head, on, replays=d.get("by") != "person"):
            return hold_it(t, BASE_COMMIT_MOVED + ".")
    if s is not None and not accept and not accepted(t, head) and assistant_merges(s, t, head):
        why = checks_now_hold(t, v, d)   # dmalis/shepherdr#882: its Assistant's Merge, read again at the merge
        if why:
            t["waits_why"] = why
            return why
    # asked once: a decision kept across a tests-or-docs commit never saw that commit's checks either
    unseen = isinstance(d, dict) and (d.get("checks_seen") is False
                                      or bool(v.get("headRefOid")) and d.get("head") != v.get("headRefOid"))
    if (not accept and unseen and d.get("answer") in LANDS and not accepted(t, v.get("headRefOid"))):
        # decided before its checks were read: its merge waits for every check at its commit to finish (a red one
        # holds it: merge_guard.hold), the optional ones github.merge_checks() leaves out included
        from .github import pr_pending
        if pr_pending({**v, "statusCheckRollup": v.get("all_checks") or v.get("statusCheckRollup") or []}):
            from .merge_guard import RUNNING
            return RUNNING
    return None


# a merge on its Assistant's Merge that waits for its checks to settle: a wait the merge tries again
# (merge_gate.merge_waits), never its worker's to fix; its card says so
CHECKS_WAIT = "Waiting for checks"
CHECKS_UNREAD = CHECKS_WAIT + ": they can't be read on GitHub now, and its Assistant's Merge merges only on checks read green"
CHECKS_RUNNING = CHECKS_WAIT + ": some still run, and its Assistant's Merge merges once they all passed"
CHECKS_UNSETTLED = CHECKS_WAIT + ": none read green yet ({word}), and its Assistant's Merge merges only on checks read green"
CHECKS_NOT_GREEN = "Waits: its checks aren't all green now ({word}), and its Assistant's Merge merges only on checks read green"


def checks_now_hold(t, v, d):
    """dmalis/shepherdr#882: Merge is Your Assistant decides and its Assistant answered Merge: at the merge, its checks
    read now must be complete and green (every row passed, none running, all readable), or none at all when it was
    decided on none coming. Unreadable, running or not yet read green: a wait (CHECKS_WAIT), tried again once they
    settle. Only a red one is a failure: its worker's to fix, and it goes back to its Assistant too
    (ghnews.red_reopen). -> words, or None."""
    from .github import checks_state, pr_pending
    v = {**v, "statusCheckRollup": v.get("all_checks") or v.get("statusCheckRollup") or []}
    if v.get("checks_unknown") or pr_pending(v):
        return (CHECKS_UNREAD if v.get("checks_unknown") else CHECKS_RUNNING) + "."
    word = checks_state(v)
    if CHECKS_FINISHED.get(word) is False:
        return None   # passed
    if not v["statusCheckRollup"] and d.get("checks") == NONE_COMING:
        return None   # decided on none coming, and none came
    # red (a finished word) is a failure; anything else not yet read green is a wait
    return (CHECKS_NOT_GREEN if CHECKS_FINISHED.get(word) else CHECKS_UNSETTLED).format(word=word or "none read") + "."


def ready_answerable(s, t, wid):
    """A Ready task's open decision request for its commit and base (a ready that went through while it was open):
    still answered by its Assistant (asks.cmd_answer), never stranded. -> bool."""
    if not DECIDING_STATES.get(t.get("state")):
        return False
    head = t.get("head")
    a = open_request(t, head, base_of(t), point(s, t, head), s) if head else None
    return bool(a and a.get("id") == wid)


UNBOUND = ("Waits for your Accept: review isn't fully green on this commit, and no landing decision speaks for it and "
           "its base")


def undecided(s, t, head, run=True):
    """At the merge itself, for a task ready took on a landing decision: review isn't fully green on head, yet that
    decision doesn't speak for head and the base it merges into now (a push, or its pull request moved to another base,
    since), or it wasn't to merge."""
    # run: this run's decision only (ready took it on its own rules, rounds left or the person's word: nothing to
    # recheck); current() asks with run=False, for any decision
    if run and not this_run(t) or not_green(s, t)[0] == "merge" or result(s, t, head) in ("off", "passed"):
        return False
    d = decision(s, t, head)
    return not (d and d.get("answer") in LANDS)


def ask_again(s, t, head):
    """Layer 8 (dmalis/shepherdr#832): at a merge Herdr makes on its own, undecided() found that its Assistant's
    decision to land it no longer speaks for head and its base (main moved in what it touches, a rewritten base).
    When Who decides leaves the task's questions to its Assistant and no hold on head is the developer's, it goes back
    to its Assistant, never to the developer: the same request ready opens (request()), for head and its base now, the
    task Working while it decides (to_decide), its queued merge dropped; its worker says ready again on the answer.
    Merge: Your Assistant decides asks through its checks (checks_done), its wait its Assistant's (MERGE_UNBOUND).
    -> the hold's words (a wait), or None: the developer's Accept, as before (UNBOUND)."""
    from .overrides import routes
    from .who_decides import ASSISTANT
    d = this_run(t)
    if not (d and d.get("by") != "person" and d.get("answer") in LANDS) or routes(s, t) != ASSISTANT \
            or not DECIDING_STATES.get(t.get("state")) or ban_flags(s, t) or not_green(s, t)[0] != SHEPHERDR_DECIDES \
            or person_hold(s, t, head):
        return None
    if merge_decides(s, t):
        return hold_it(t, MERGE_UNBOUND + ".")
    if not to_decide(s, t, f"its landing decision no longer speaks for {head[:7]} on {base_of(t) or 'main'}: its "
                           "Assistant decides again"):
        return None
    t.pop("auto_merge", None)
    request(s, t, head, result(s, t, head), rounds_left=has_rounds_left(s, t))
    return HELD


# ---- #274: an agent can't merge around a hold that is the person's ----------------------------------------------

AGENT = "Only the person's own Accept merges it: nothing accepted from an agent's terminal."


def held_now(t):
    """The holds that are the person's as ready and the merge kept them on the task (its card's why, a risk, the vision
    file, proof, On hold), else None."""
    return (card_words(t) or review_risk.card_words(t) or (t.get("vision_held") or {}).get("why")
            or (proof_hold.WHY if t.get("proof_held") else None) or on_hold_line(t))


def persons(s, t):
    """Why task t's merge waits for the person now, or None."""
    from .settings import merge_policy
    if why := held_now(t):
        return why
    a = t.get("ask") if isinstance(t.get("ask"), dict) else None
    if a and a.get("review") and a.get("review") != "landing" and not a.get("outcome") and t.get("state") == "running":
        return "Waits for you: its review decision is yours"
    if t.get("state") == "ready" and t.get("mode") == "worktree" and merge_policy(s, t) == "ask":
        return MERGE_UNBOUND if merge_decides(s, t) else MERGE_ASK
    return live(s, t) if new(t) else proof_missing(s, t)


def live(s, t):
    """The person's holds read now, not from ready's flags: a Merge before ready (or after a push since) meets the
    same holds ready would set. -> the words, or None."""
    from .merge_gate import branch_tip
    from .settings import merge_policy
    if t.get("mode") == "worktree" and merge_policy(s, t) == "ask" and not merge_decides(s, t):
        return MERGE_ASK   # Your Assistant decides: current() reads its decision for the commit
    return current(s, t, branch_tip(s, t) if getattr(s, "loc", None) else t.get("head"))


def current(s, t, head):
    """The holds on head that are the person's, read now (live(), queued_out()): Ask me first and its reviewers, proof
    asked for and none yet, review not fully green with no decision for head and its base. -> the words, or None."""
    if not head:
        return None
    if why := person_hold(s, t, head):
        return why
    if proof_missing(s, t):
        return proof_missing(s, t)
    if undecided(s, t, head, run=False):
        return UNBOUND
    if merge_undecided(s, t, head):
        return MERGE_UNBOUND
    return ban_held(s, t, head) or BAN_UNBOUND if ban_open(s, t, head) else None


def refused(s, t, args, chat=False):
    """merge_gate.cmd_accept, before anything is accepted: an agent's Accept of a task that waits for the person (any of
    the holds above, On hold, Merge = Ask me first) is refused. chat: the developer's own chat yes for it, checked
    (chat_yes.check): theirs, except for its Assistant's own On hold. -> the words, or None."""
    from .vision_hold import by_person
    if stale := hold_moved(t, args) or card_moved(t, args) or red_main_moved(s, t, args):
        return stale
    if chat and on_hold_line(t):
        return f"{on_hold_line(t)}. {CHAT_HOLD}"
    if chat or by_person(args):
        # layer 8: the person passes its Assistant's On hold only from the card that showed it (held_moved binds it)
        return f"{on_hold_line(t)}. {HOLD_UNSEEN}" if on_hold_line(t) and not getattr(args, "on_hold", None) else None
    why = persons(s, t)
    return f"{why.rstrip('.')}. {AGENT}" if why else None


def kept_lines(words):
    """Words with their own line breaks kept (blank lines and runs of spaces dropped): a hold's why, whose first line
    is its card's heading (dmalis/shepherdr#730)."""
    return "\n".join(" ".join(line.split()) for line in str(words or "").splitlines() if line.strip())


def answer_words(words, how):
    """An answer's words as kept: a hold's why with its lines (kept_lines), any other answer on one line. One place for
    shepherdr-task answer and landing.answer, so neither flattens a hold's lines again (dmalis/shepherdr#730)."""
    return kept_lines(words) if str(how or "").strip().lower() == "hold" else " ".join(str(words or "").split())


def hold_mark(t):
    """The On hold it is in now, as one mark (when it was placed, and why), else None."""
    h = t.get("on_hold") if on_hold_line(t) else None
    return [h.get("at"), h.get("why")] if h else None


def hold_seen(t):
    """The person's Accept (landing_accepted) was given from the card that showed the On hold it is in now: its
    "held" is that hold's mark (merge_gate.cmd_accept, from accept --on-hold). -> bool."""
    a = t.get("landing_accepted")
    return isinstance(a, dict) and a.get("held") is not None and a.get("held") == hold_mark(t)


CHAT_HOLD = ("A chat yes doesn't lift its Assistant's own On hold: nothing accepted. Its Assistant lifts the hold, or the "
             "developer merges it anyway from its card.")

HOLD_UNSEEN = ("Its Assistant put it On hold, and this Accept came from a view that didn't show that hold: nothing "
               "accepted. Merge it anyway from its card, which shows the hold, or ask its Assistant to lift it.")


def hold_moved(t, args):
    """held_moved() for an Accept's arguments (--on-hold, --on-hold-at, --card): merge_gate.cmd_accept asks it under
    each lock it holds, the one its Accept is saved under too. -> the words, or None."""
    return held_moved(t, getattr(args, "on_hold", None), getattr(args, "on_hold_at", None), getattr(args, "card", False))


def held_moved(t, shown, placed=None, card=False):
    """dmalis/shepherdr#730: an On hold card's Merge anyway (accept --on-hold <commit>) accepts only the commit its card
    showed held: a newer hand-in, or a hold taken off since, is a new decision. Layer 8 (review): and only the hold it
    showed (--on-hold-at, when it was placed): one replaced since at the same commit is another hold, and the app's
    card (card) always names it. -> the words, or None."""
    if not shown:
        return None
    h = t.get("on_hold") if isinstance(t.get("on_hold"), dict) else {}
    at = str(h.get("head") or "")
    if (placed is not None or card) and str(placed) != str(h.get("at")):
        return (f"{on_hold_line(t) or 'It is not On hold now'}. Its card showed another hold than this one: nothing "
                "accepted. Look at its card again and decide there.")
    if on_hold_line(t) and at and (at.startswith(shown) or shown.startswith(at)) and len(shown) >= 7:
        return None
    return (f"Its card showed it On hold at commit {shown[:7]}, and that has changed since"
            + (f" (it is at {str(t.get('head'))[:7]} now)" if t.get("head") and not str(t["head"]).startswith(shown) else "")
            + ": nothing accepted. Look at its card again and decide there.")


CLOSE_AGENT = "Only the person closes a task that is On hold, from its card: nothing closed from an agent's terminal."


def close_refused(t, args):
    """task_records.cmd_state's done, before anything is closed: an On hold task is the person's to close (its card's Close
    it), never an agent's. -> the words, or None."""
    from .vision_hold import by_person
    if not on_hold_line(t) or t.get("state") != "ready" or by_person(args):
        return None
    return f"{on_hold_line(t)}. {CLOSE_AGENT}"


def queued_out(s, t, v=None):
    """tick.refuse_queue: why a merge-queue entry put in from outside (an agent's gh pr merge, GitHub's button) comes
    out again, or None: On hold, or a hold that is the person's on the commit queued (proof asked for and none yet
    included), read now before ready as after it, never from a flag an older commit left (SD-576), and never after
    the person's own Accept of that commit. Review round 1: Merge = Ask me first too (live() reads it; current() is
    only the holds on the commit), and for a task started before this policy, Proof (its old review rules stay)."""
    if t.get("state") not in ("running", "ready"):
        return None
    head = (v or {}).get("headRefOid") or t.get("head")
    if not head or accepted(t, head) and not (on_hold_line(t) and not hold_seen(t)):
        return None   # layer 8 (review): an Accept given before its On hold (or from a card that didn't show it) passes nothing
    if not new(t):
        return proof_missing(s, t)
    from .settings import merge_policy
    return on_hold_line(t) or current(s, t, head) or (
        MERGE_ASK if merge_policy(s, t) == "ask" and not merge_decides(s, t) else None)


# ---- the landing record -----------------------------------------------------------------------------------------

REC_START, REC_END = "<!-- shepherdr:landing -->", "<!-- /shepherdr:landing -->"
RECORD_WAITS = "Waits: its landing record couldn't be written"   # merge_gate.merge_waits: a wait, never its worker's
REVIEW_WORDS = {"passed": "passed", "unreviewed_fix": "its last fix wasn't re-reviewed; checked by Shepherdr",
                "merged_anyway": "merged anyway: review wasn't fully green", "off": "no review ran (Review off)"}


def review_kind(s, t, head, accept):
    state = result(s, t, head)
    if state in ("off", "passed"):
        return state
    d = decision(s, t, head)
    return "unreviewed_fix" if d and d.get("answer") in LANDS and d.get("by") != "person" and not accept else "merged_anyway"


def deferred(t):
    from .review_decide import moved
    m = moved(t)
    return [{"finding": f.get("finding"), "issue": f.get("issue") if f.get("state") in ("filed", "started") else None,
             "state": f.get("state")} for f in t.get("follow_ups") or [] if isinstance(f, dict)] + (
        [{"finding": "its reviewer's must-fix", "issue": m.get("issue"), "state": "filed"}] if m else [])


def deferred_words(d):
    where = (f"#{str(d['issue']).lstrip('#')}" if d.get("issue") else "filing pending") + \
        (", started" if d.get("state") == "started" else "")
    return f"{d.get('finding') or 'a finding'} ({where})"


BY_WORDS = {"person": "the person", "agent": "an agent's Merge (nothing in it was the person's to decide)",
            "shepherdr": "Shepherdr"}


def text(rec):
    lines = ["## Landing", "", f"- Review: {REVIEW_WORDS.get(rec['review'], rec['review'])}"]
    lines.append("- Deferred: " + ("; ".join(deferred_words(d) for d in rec["deferred"]) if rec.get("deferred")
                                   else "nothing"))
    if rec.get("ban_risk"):
        lines.append(f"- Ban risk flagged: {rec['ban_risk']}; {BAN_LANDED}")
    lines.append("- Merged by: " + BY_WORDS.get(rec.get("by"), "Shepherdr"))
    if rec.get("rebase"):
        # a merge here by its agent: the record speaks for the commit asked, and says what landed once it is done
        lines.append(f"- Commit: {str(rec.get('head') or '')[:7]}, rebased onto {rec.get('base') or 'main'} by its "
                     "agent before it lands" + (f"; landed as {rec['landed'][:7]}" if rec.get("landed") else ""))
    return "\n".join([REC_START, *lines, REC_END])


WAIT_FROM = "base_wait_from"   # when When main breaks' hold on this task began (main_breaks.hold), ms


def _ms(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def holds_on(t):
    """When each hold on task t's red base that is on now began (ms): systemic's (`base_hold`) and When main breaks'
    (`base_wait_from`)."""
    hold = t.get("base_hold") if isinstance(t.get("base_hold"), dict) else {}
    return {k: v for k, v in (("systemic", _ms(hold.get("since"))), ("main_breaks", _ms(t.get(WAIT_FROM)))) if v is not None}


def red_wait(t):
    """How long (ms) task t has waited on its red base branch: its ended holds (`red_wait_ms`) plus the time since the
    earliest hold on now. The two holds can overlap: a stretch counts once."""
    on = holds_on(t).values()
    return int((_ms(t.get("red_wait_ms")) or 0) + (max(0, now() - min(on)) if on else 0))


def end_wait(t, which):
    """Hold `which` ("systemic" or "main_breaks") on task t's red base ends: what of it no other hold still on covers
    is added to `red_wait_ms` (the landing record and the daily note say how long it waited). True when it added."""
    since = holds_on(t).get(which)
    if since is None:
        return False
    other = [v for k, v in holds_on(t).items() if k != which]
    upto = min([now(), *other])   # an older hold still on counts all of it; a newer one counts from when it began
    t["red_wait_ms"] = int((_ms(t.get("red_wait_ms")) or 0) + max(0, upto - since))
    return True


def merged_by(t, accept=False):
    """Who merges: "person" (their own Accept or Merge, as merge_gate.cmd_accept/cmd_merge told the caller apart:
    merge_by), "agent" (an agent's Merge or Accept where nothing was the person's), else "shepherdr" (on its own)."""
    who = t.get("merge_by")
    return who if who in ("person", "agent") else "person" if accept else "shepherdr"


def record(s, t, head, accept=False):
    """The landing record for a merge of head (merged_by), kept on the task (`landings`, one per commit: a retry
    rewrites it) and returned."""
    if not new(t):
        return None
    by = merged_by(t, accept)
    rec = {"head": head, "base": shown(t), "review": review_kind(s, t, head, by == "person"), "deferred": deferred(t),
           "by": by, "at": now()}
    if ban := by != "person" and ban_landed(decision(s, t, head)):
        rec["ban_risk"] = ban   # dmalis/shepherdr#730: Ban risk: My Assistant decides, said with what landed
    if (wait := red_wait(t)) >= 60000:
        rec["red_wait_ms"] = wait   # dmalis/shepherdr#730 slice 4: the daily note says how long it waited on a red main
    t["landings"] = [r for r in t.get("landings") or [] if isinstance(r, dict) and r.get("head") != head] + [rec]
    s.dirty = True
    return rec


def write(s, t, head, accept=False, run=None):
    """Before its pull request's merge: the landing record on the task and in its description (its own marked part,
    every other character kept). -> None, or the wait's words when GitHub didn't take it (the merge waits; tried
    again)."""
    rec = record(s, t, head, accept)
    pr = t.get("pr") or {}
    if not rec or not pr.get("number"):
        return None
    why, changed = _put(rec, pr, run)
    if changed:
        from .merge_guard import edited
        edited(t)
    return why


def _put(rec, pr, run=None):
    """The record into pull request pr's description, its marked part only. -> (None, or the wait's words; whether
    the description changed)."""
    from . import github
    from .github import appended, body_now
    run = run or github.gh
    n, repo = str(pr["number"]), pr["repo"]
    ok, body, err = body_now(n, repo, run)
    if ok:
        want = text(rec)
        a, b = body.find(REC_START), body.find(REC_END)
        new_body = body[:a] + want + body[b + len(REC_END):] if a >= 0 and b > a else appended(body, [want])
        if new_body == body:
            return None, False
        ok, _, err = run("pr", "edit", n, "--repo", repo, "--body", new_body)
        if ok:
            return None, True
    return f"{RECORD_WAITS} to pull request #{n} ({' '.join(str(err or 'gh failed').split())}); tried again.", False


def local_record(s, t, accept=False, exact=False, tip=None):
    """A merge here, with no pull request (Accept's fast-forward, or its agent asked to merge it): the record on the
    task only, for the branch's tip now (what merges), before the merge. accept: the person's own Accept or ask.
    exact: Accept's fast-forward, which merges only the commit it was handed in at (or Herdr's restack of it), an older
    task's too (#923). tip: the commit its caller checked (layer 8: the one it lands), else read now."""
    from .merge_gate import branch_tip
    from .review_ledger import moved_reviewed
    tip = tip or branch_tip(s, t)
    head = t.get("head")
    if exact and head and tip and tip != head and tip not in moved_reviewed(t, {head}):
        raise Fail(f"{s.name(t)} isn't merged: its branch is at {tip[:7]}, not {head[:7]}, the commit it was handed in "
                   "at. Its worker's next ready hands it in again.")
    if not new(t):
        return
    rec = record(s, t, tip, accept=accept)
    t["landing_local"] = tip
    ok, at, _ = git(s.loc["folder"], "rev-parse", "--verify", "--quiet", f"refs/heads/{base_of(t) or 'main'}")
    if rec is not None and ok and at:
        rec["base_at"] = at   # SD-576: where its base was, so landed() finds the rebased commit after it
    s.dirty = True
    if why := saved_first(s, t):
        raise Fail(f"{s.name(t)} isn't merged. {why}")


def rebasing(s, t):
    """Its agent was asked to merge it here (rebase, checks, merge): its record says so, and landed() adds the commit
    that lands."""
    rec = _local(t)
    if rec:
        rec["rebase"] = True
        s.dirty = True


def landed(s, t):
    """`done` after its agent's merge here: the record adds the base branch's commit now, the one that landed."""
    rec = _local(t)
    if not rec or not rec.get("rebase") or not getattr(s, "loc", None):
        return
    folder = s.loc["folder"]
    base = f"refs/heads/{rec.get('base') or 'main'}"
    # SD-576 review round 1: what the base's own log says its fast-forward of this branch made it, first: exact after
    # fixes committed since the rebase or a conflict resolved on the way, which the branch or its rebased copy aren't
    tip = merged_in(s, t, rec.get("base") or "main")
    if not tip:
        ok, tip, _ = git(folder, "rev-parse", "--verify", "--quiet", f"refs/heads/{t.get('branch')}")
        tip = (tip if ok and tip else None) or rebased(folder, rec, base)   # its own commit as merged, never a later one
    if not tip:
        return   # SD-576: never the commit it was handed in at when that isn't what landed
    if git(folder, "merge-base", "--is-ancestor", tip, base)[0]:
        rec["landed"] = tip
        s.dirty = True


def agent_merged(s, t):
    """`done` after its agent's merge here (its record says it rebases): its base's reflog names that merge, though
    its own commits aren't on the base as they were (a conflict resolved on the rebase). Counts as merged."""
    rec = _local(t)
    return bool(rec and rec.get("rebase") and merged_in(s, t, rec.get("base") or "main"))


def merged_in(s, t, base=None):
    """SD-576 (dmalis/shepherdr#750): the commit its base branch here moved to when its agent merged this task's
    branch into it (local_merge_msg's step 3: `git merge --ff-only <branch>` or `git fetch . <branch>:<base>`), read
    from the base's reflog, newest first; None when the reflog names no such merge, or that commit left the base since.
    Its branch may be deleted by then and its commits rebased: the reflog keeps what the merge made the base."""
    br, base = t.get("branch"), base or base_of(t) or "main"
    if not (br and getattr(s, "loc", None)):
        return None
    folder = s.loc["folder"]
    ok, out, _ = git(folder, "reflog", "show", "--max-count=200", "--format=%H%x00%gs", f"refs/heads/{base}", "--")
    # git writes the fetch's own arguments, its flags too ("fetch -q . task/x:main: fast-forward")
    said = re.compile(rf"^(merge {re.escape(br)}|fetch( -\S+)* \. \+?(refs/heads/)?{re.escape(br)}:(refs/heads/)?"
                      rf"{re.escape(base)}): ")
    for line in (out.split("\n") if ok else []):
        sha, _, subject = line.partition("\x00")
        if sha and said.match(subject):
            return sha if git(folder, "merge-base", "--is-ancestor", sha, f"refs/heads/{base}")[0] else None
    return None


def rebased(folder, rec, base):
    """SD-576 (dmalis/shepherdr#750): its branch deleted after its agent's merge (the merge steps clean up before
    `done`): the commit on the base since its record that is its handed-in tip, rebased (the same author, author date
    and subject; a rebase keeps them), else that tip itself when the base holds it (nothing to rebase). None when
    neither is found (squashed or reworded on the way): the record then says no landed commit rather than a wrong one."""
    if not (head := rec.get("head")):
        return None
    fmt = "%an%x00%ae%x00%at%x00%s"
    ok, want, _ = git(folder, "show", "-s", f"--format={fmt}", head)
    if ok and want:
        since = f"{rec['base_at']}..{base}" if rec.get("base_at") else base
        ok, out, _ = git(folder, "log", "--max-count=500", f"--format=%H%x00{fmt}", since)
        for line in (out.split("\n") if ok else []):   # newest first: its rebased tip, never an older copy
            sha, _, rest = line.partition("\x00")
            if rest == want:
                return sha
    return head if git(folder, "merge-base", "--is-ancestor", head, base)[0] else None


def _local(t):
    tip = t.get("landing_local")
    recs = [r for r in t.get("landings") or [] if isinstance(r, dict) and tip and r.get("head") == tip]
    return recs[-1] if new(t) and recs else None


def saved_first(s, t):
    """The task list, with its landing record, saved and confirmed on disk before the merge itself. -> None, or the
    wait's words (nothing merged; tried again)."""
    if not new(t) or not callable(getattr(s, "save", None)):
        return None
    try:
        s.save()
    except Exception as e:  # noqa: BLE001: durable.NotSaved/NotConfirmed, an OSError: the merge waits
        return f"{RECORD_WAITS} to the task list ({' '.join(str(e).split())[:200]}); tried again."
    return None


# ---- follow-ups: intent, filed, started --------------------------------------------------------------------------

def follow_ups_pass(s, t, report=None):
    """The tick, per task: each follow-up moves on only as far as is confirmed. intent -> found (a Found row on the
    Feedback page, the existing issue gate: posted on the person's yes) -> filed (#n, once its post is confirmed on
    GitHub) -> started (once a task for that issue exists). A step that fails stays where it was, said "filing
    pending", and is tried again on the next tick."""
    ups = [f for f in t.get("follow_ups") or [] if isinstance(f, dict) and f.get("state") in ("intent", "found", "filed")]
    if not ups and not t.get("landing_stale"):
        return
    moved = False
    for f in ups:
        try:
            moved |= _advance(s, t, f)
        except Exception as e:  # noqa: BLE001: kept as it was, tried again; said, never lost
            f["err"] = " ".join(str(e).split())[:200]
            s.dirty = True
            if report is not None:
                report.setdefault("follow_up_pending", []).append(s.ref(t))
    if moved or t.get("landing_stale"):   # its record (and description) only once a follow-up moved on
        s.dirty = True
        try:
            refresh(s, t)
        except Exception:  # noqa: BLE001: landing_stale kept, tried again on the next tick
            t["landing_stale"] = True


def _advance(s, t, f):
    from . import feedback as fbm
    if f["state"] == "intent":
        # dmalis/shepherdr#598: the finding whole, in its details (so in the issue draft's body too); a headline
        # longer than Feedback's line ends with the marker naming this task (its follow_ups keep it whole)
        from .whole_words import shown
        finding = " ".join(str(f.get("finding") or "").split())
        line = shown(f"Follow-up from {s.name(t)}: {finding}", fbm.LINE_MAX, s.ref(t))
        # the finding first: a draft's section past feedback.FIELD_MAX is cut there, visibly, after it
        details = (f"{finding}\n\n(A finding its review left when {s.name(t)} merged "
                   f"({str(f.get('head') or '')[:7]}), deferred by Shepherdr's landing decision.)")
        with fbm.problems() as ps:
            key = fbm.find(ps, line)
            p = fbm.add_report(ps, key, {"at": now(), "space": t.get("space"), "line": line, "details": details},
                               kind="miss")
            if not p.get("details"):
                ps[key] = {**p, "details": details}
        f.update(state="found", key=key)
        f.pop("err", None)
        return True
    p = (fbm.problems_read() or {}).get(f.get("key") or "")
    post = (p or {}).get("post") if isinstance(p, dict) else None
    if f["state"] == "found":
        url = issue_url(p, post)
        n = str(url or "").rstrip("/").rsplit("/", 1)[-1]
        if not n.isdigit():
            return False
        f.update(state="filed", issue=int(n), url=url, repo=repo_of_url(url))
        return True
    if f["state"] == "filed":
        from .triage_fix import linked
        for other in s.data.get("tasks") or []:
            # started: Triage's task for that very issue (its repo too) is launched, not only queued or waiting
            x = linked(other, f.get("repo") or None)
            if (x and other is not t and x["issue"] == f.get("issue") and other.get("state") in LAUNCHED
                    and other.get("started")):
                f.update(state="started", task=s.ref(other))
                return True
    return False


LAUNCHED = ("running", "ready", "done")


def issue_url(p, post):
    """The issue a filed report went to (feedback_post.posted's outcome: a new issue, or the one a comment went on),
    never the comment's own link; None while it isn't filed."""
    p = p if isinstance(p, dict) else {}
    if (post or {}).get("state") != "posted" and p.get("state") != "filed":
        return None
    import re
    for url in ((p.get("outcome") or {}).get("url"), (post or {}).get("url"), p.get("url")):
        m = re.match(r"^(https://github\.com/[^/]+/[^/]+/issues/\d+)(?:[/#?].*)?$", str(url or ""))
        if m:
            return m.group(1)
    return None


def repo_of_url(url):
    """owner/name from an issue's GitHub link, or ""."""
    parts = str(url or "").split("://", 1)[-1].split("/")
    return f"{parts[1]}/{parts[2]}" if len(parts) >= 5 and parts[3] == "issues" else ""


def refresh(s, t):
    """A follow-up moved on: the task's last landing record says so, and so does its pull request's description (the
    marked part only), tried again on the next tick while GitHub doesn't take it."""
    recs = [r for r in t.get("landings") or [] if isinstance(r, dict)]
    if not recs:
        t.pop("landing_stale", None)
        return
    recs[-1]["deferred"] = deferred(t)
    s.dirty = True
    pr = t.get("pr") or {}
    if not pr.get("number"):
        t.pop("landing_stale", None)
        return
    t["landing_stale"] = True
    from . import ghbudget
    if ghbudget.held(["pr", "edit"]):
        return
    if _put(recs[-1], pr)[0] is None:
        t.pop("landing_stale", None)
