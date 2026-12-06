"""#965: a worker's typed ask past its Late after: did it reach its Assistant? (VISION promises 1 and 2.)

The developer saw three tasks "Waiting for Shepherdr's decision" for up to an hour while each space's Assistant sat
idle at its prompt. The news pass (news.py) now checks, once a typed ask's wait is late and not handed up, what became of
its line, and keeps what it found on the wait record (`check`), which the app reads to say why the wait stalled:

- no-assistant: no live Assistant to type it into (its space names none here);
- developer-typing: its Assistant's message box holds words someone typed and didn't send: Shepherdr never types over
  them (news.typing), so every message to it waits behind them;
- typed: it went in, and no answer came;
- not-typed: it never went in.

An idle Assistant that has it, or lost it (never typed and no longer queued), gets it once more, the same line under the
same wait id: a message sent again is the same message, never acted on twice. `retry` is when that line was queued,
`resent` when it was typed in (ask_wait.retold, its own record, written as it goes in: a save lost after it never sends
it twice). A retry lost before it went in (the outbox's save failed, a held queue dropped it) is queued again; once one
went in, never again. Once a retry is queued, or when it can't be sent at all, the app shows the wait as stalled, with
its cause. A check only reads; it presses nothing.
The kept fields are web/shared/types.ts DeliveryCheck's."""

NO_ASSISTANT, DEVELOPER_TYPING, TYPED, NOT_TYPED = "no-assistant", "developer-typing", "typed", "not-typed"
TYPING = ("input", "chat")  # news.typing's answers that mean someone's own unsent words sit in its box


def found(to, k, typing_why, told_at):
    """What became of the line: to, the Assistant's address (None: none found); k, its hc get; typing_why, what
    news.typing said of it; told_at, when its line went in (ask_wait.told_at), else None."""
    if not to or not k or k.get("state") != "live":
        return NO_ASSISTANT
    if typing_why in TYPING:
        return DEVELOPER_TYPING
    return TYPED if told_at else NOT_TYPED


def step(w, now_found, idle, queued, at, retold=None, every=None):
    """(the wait's check as it is now, whether to send its line again). w: the open wait record (its `check` read);
    idle: its Assistant rests at its prompt; queued: a line of its question still waits in the news outbox; retold: when
    its newest retry was typed in (ask_wait.retold_at), else None. every (ms): a landing decision request, its
    Assistant's to answer and nobody else's (#1116): sent again under the same id each `every` after its last retry
    went in, for as long as its Assistant rests with it unanswered; else one retry per wait. Its `since` stays while it
    finds the same."""
    prev = w.get("check") if isinstance(w.get("check"), dict) else {}
    chk = {"found": now_found, "since": prev["since"] if prev.get("found") == now_found and prev.get("since") else at}
    if prev.get("retry"):
        chk["retry"] = prev["retry"]
    if retold:
        chk["resent"] = retold
    due = not retold or bool(every) and at - retold >= every
    # a landing request with no Assistant to type it into is queued under its id all the same: it waits in the outbox
    # (held, no agent) and goes to the next Assistant of its space, never dropped while nobody is there to answer
    sendable = bool(idle) and now_found in (TYPED, NOT_TYPED) or bool(every) and now_found == NO_ASSISTANT
    again = due and not queued and sendable
    if again:
        chk["retry"] = at
    return chk, again


# dmalis/shepherdr#1121: any late wait's ping, not only a typed ask's. The stall sweep saw late pings land on
# Assistants that then did nothing (6 or more across 4 tasks), each told once and never looked at again. The ping's
# owner is the Assistant it went to; once it went (no longer queued) and the wait is still late a Late after later,
# with that Assistant resting at its prompt or no longer running, the same line goes once more under the same mark
# (`late-wait:<id>:<gen>`), and the wait keeps what was found (`late`): {"mark", "told", "owner", "since", "retry"}.
# Turned down: a ping every Late after (the generic repeats the sweep counted), or none (the wait stays where it was).
OWNER_WORKING, OWNER_IDLE, OWNER_GONE, OWNER_TYPING = "working", "idle", "gone", "developer-typing"
RESENT = (" (sent again, once: its first late notice went {ago} ago and its Assistant {owner} since; this is the same "
          "wait)")


def owner_of(k, typing_why, resting):
    """The late ping's owner as found now: k its Assistant's hc get (None: none); typing_why news.typing's; resting:
    it rests at its prompt."""
    if not k or k.get("state") != "live":
        return OWNER_GONE
    if typing_why in TYPING:
        return OWNER_TYPING
    return OWNER_IDLE if resting else OWNER_WORKING


def late_told(w, mark, at):
    """Its late line was queued now: kept on the wait, once per mark. Returns whether it changed."""
    rec = w.get("late") if isinstance(w.get("late"), dict) else {}
    if rec.get("mark") == mark:
        return False
    w["late"] = {"mark": mark, "told": at}
    return True


def late_step(w, mark, owner, queued, at, after_ms):
    """(changed, again): whether the wait's `late` record changed, and whether to send its late line once more now."""
    rec = w.get("late") if isinstance(w.get("late"), dict) else None
    if not rec or rec.get("mark") != mark:
        return late_told(w, mark, at), False   # a record from before this (or lost): counted from now
    changed = False
    if rec.get("owner") != owner:
        rec["owner"], rec["since"] = owner, at
        changed = True
    again = (not rec.get("retry") and not queued and owner in (OWNER_IDLE, OWNER_GONE)
             and at - (rec.get("told") or at) >= max(after_ms, 60_000))
    if again:
        rec["retry"] = at
        changed = True
    return changed, again
