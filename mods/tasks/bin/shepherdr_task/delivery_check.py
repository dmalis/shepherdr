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
