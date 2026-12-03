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
same wait id (`resent`): a message sent again is the same message, never acted on twice. Only after that, or when it
can't be sent at all, does the app show the wait as stalled, with its cause. A check only reads; it presses nothing.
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


def step(w, now_found, idle, queued, at):
    """(the wait's check as it is now, whether to send its line again). w: the open wait record (its `check` read);
    idle: its Assistant rests at its prompt; queued: its line still waits in the news outbox. Its `since` stays while it
    finds the same; `resent` stays for the wait's life, so it is sent again once."""
    prev = w.get("check") if isinstance(w.get("check"), dict) else {}
    chk = {"found": now_found, "since": prev["since"] if prev.get("found") == now_found and prev.get("since") else at}
    if prev.get("resent"):
        chk["resent"] = prev["resent"]
    again = (not chk.get("resent") and bool(idle)
             and (now_found == TYPED or (now_found == NOT_TYPED and not queued)))
    if again:
        chk["resent"] = at
    return chk, again
