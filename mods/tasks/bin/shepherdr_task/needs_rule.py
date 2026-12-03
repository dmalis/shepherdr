"""Needs' rule in Python: one need's facts to its row, level and owner, and who may settle it now (may_settle), from the
one table web/shared/needs-rule.json (its generated copy, needs_rule_gen.py). web/shared/needs.ts and
may-settle.ts read the same file (rule, maySettle); both play web/shared/may-settle.cases.json alike (docs/specs/layers/10-authority-fan-out-and-wakeups.md).

Pure: nothing here reads a settings file or a store. may_settle takes the authority keys as they are at the moment it
is asked (10c's settle passes the conversation store's copy, inside its transaction), so nothing is granted when a need
is raised and a switch changed while it is open holds from then."""

from .effective_settings import row as declared_row
from .needs_rule_gen import DATA as RULE
from .protocol_gen import Position

AUTHORITY = tuple(RULE["authority"])
_ROW1, _UP = RULE["rows"]["1"], RULE["rows"]["2"]["up"]
_DEFAULTS = {k: declared_row(k) for k in AUTHORITY}
_SETTLE = {int(k): v for k, v in RULE["settle"].items() if k.isdigit()}
_BY_SOURCE = {k: v for k, v in RULE["settle"]["sources"].items() if k != "about"}
# the facts' names for the two switches the table reads (needs.ts's RuleFacts)
_FACT = {"ban-risk": ("banRisk", "tasks.ban_risk"), "review-not-green": ("reviewNotGreen", "tasks.review_not_green")}


def _declared(authority, key):
    """The key's value as passed when its declaration knows it, else its default: a garbled value never reads as a
    switch that raises no need."""
    row = _DEFAULTS[key]
    v = (authority or {}).get(key)
    return v if isinstance(v, str) and any(x == v for x, _w in (row.get("values") or []) + (row.get("older") or [])) else row["default"]


def rule(facts):
    """{row, level, owner} by the table, first matching row; None: its switch raises no need at all."""
    hold, up = facts.get("hold"), facts.get("up") in _UP
    person = (facts.get("decides") or _DEFAULTS["tasks.decides"]["default"]) == "person"
    sw = RULE["switches"].get(hold) if hold else None   # a need names a hold only when its source is one
    if sw:
        name, key = _FACT[hold]
        to = sw.get(facts.get(name) or _DEFAULTS[key]["default"])
        if to is None:
            return None
        row = 1 if to == 1 else 2 if up else 3 if to == 3 and person else 4
    else:
        one = hold in _ROW1["holds"] if hold else facts.get("source") in _ROW1["sources"]
        row = 1 if one else 2 if up else 3 if facts.get("decision") and person else 4
    return {"row": row, "level": 1 if row == 4 else 2, "owner": "assistant" if row == 4 else "person"}


def may_settle(need, caller, authority):
    """{may, who, because}: may the caller settle this need now. who: the positions that may; because: why not
    (staff, shepherdr, other-space, developer-only, who-decides), else None. The developer always may; staff and
    Shepherdr never; an Assistant only its own space's (by id, never folder), where the need's row lets it. Moving up
    never changes it: the row the need would have without its up decides."""
    facts = {"source": need.get("source"), "hold": need.get("hold"), "decision": need.get("decision"),
             "decides": _declared(authority, "tasks.decides"), "banRisk": _declared(authority, "tasks.ban_risk"),
             "reviewNotGreen": _declared(authority, "tasks.review_not_green")}
    row = (rule(facts) or {"row": 4})["row"]
    own = _BY_SOURCE.get(need.get("source"))   # a hand-up's card: its kind says who answers it, whatever its row
    who = list(own or _SETTLE[4 if row == 2 else row])
    pos = caller.get("position")
    because = (None if pos == Position.DEVELOPER else "staff" if pos == Position.STAFF else "shepherdr" if pos == Position.SHEPHERDR
               else "other-space" if not caller.get("space") or caller.get("space") != need.get("space")
               else None if Position.ASSISTANT in who else "developer-only" if row == 1 or own else "who-decides")
    return {"may": because is None, "who": who, "because": because}


_WHY = {"developer-only": "it is theirs alone", "who-decides": "Who decides leaves it to them",
        "other-space": "never another space's", "staff": "never a task's own agents", "shepherdr": "Shepherdr only clears it"}


def refusal_words(answer):
    """A refusal in words, naming who may settle it; None when the caller may."""
    if answer["may"]:
        return None
    who = "the developer" if answer["who"] == [Position.DEVELOPER] else "the developer or this space's own Assistant"
    return f"Only {who} may settle this{', ' if answer['because'] == 'other-space' else ': '}{_WHY[answer['because']]}."
