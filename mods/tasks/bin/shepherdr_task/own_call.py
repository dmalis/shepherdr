"""Assistant keeps its own calls: the one-line note to a space's Assistant that a question it asked the developer in
chat is its own call (a landing its settings let land, a retry, a restart within the recovery hold, an optional check).

The service reads the ask and Needs decides whose it is (web/shared/needs.ts whoseCall); the service then runs
`shepherdr-task own-call` once per ask, and this holds one news line for the space's running Assistant, delivered by
news.held_pass like every other news line (the one Delivery path). Keyed per ask (its chat and turn): a key told once
is never told again, across restarts, for KEEP_MS.
"""
import os

from . import durable
from .base import Fail, STORE, now
from .launch import coordinator_in

TOLD = os.path.join(STORE, ".own-calls.json")  # {key: at}
KEEP_MS = 7 * 86400000

ABOUT = {
    "landing": "its settings land it, or leave the landing to you",
    "retry": "running it again is yours under Approvals",
    "restart": "restarting it is yours under Approvals, and no recovery hold is on",
    "optional-check": "an optional check is yours: run it, or skip it and say so on the hand-in",
}


def esc(text):
    from .asks import esc as e
    return e(text)


def line(about, words):
    why = ABOUT.get(about, "your settings give you this one")
    return (f'<shepherdr-news event="own-call" about="{esc(about)}">You asked the developer “{esc(words)}”, but it is your '
            f"own call: {why}. Settle it yourself, without asking them, and tell them in one line what you did."
            "</shepherdr-news>")


def tell(space, key, about, words, hold=None):
    """Holds the note for `space`'s running Assistant once per key. -> "held", "told already" or "no assistant" (not
    kept: the service asks again for the same ask only after it restarts)."""
    told = _read()
    told = {k: v for k, v in (told or {}).items() if isinstance(v, (int, float)) and now() - v < KEEP_MS}
    if key in told:
        return "told already"
    to = coordinator_in(space)
    if not to:
        return "no assistant"
    if hold is None:
        from .news import hold
    hold(to, line(about, words), how="news", mark=f"own-call:{key}")
    told[key] = now()
    durable.write_json(TOLD, told)
    return "held"


def _read():
    import json
    try:
        with open(TOLD) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def cmd_own_call(args):
    from .output import say
    if args.about not in ABOUT:
        raise Fail(f"--about is one of {', '.join(ABOUT)}. Nothing was told.")
    r = tell(args.space, args.key, args.about, " ".join(str(args.words).split())[:300])
    say(args, {"result": r}, {"held": "Held for the space's Assistant.", "told already": "Told already.",
                              "no assistant": "No Assistant runs in that space: nothing was told."}[r])
