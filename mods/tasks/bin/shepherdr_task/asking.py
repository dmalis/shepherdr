"""Asking the person (dmalis/shepherdr, "Shepherdr's asks in Needs you"): a space's Shepherdr that waits on the person
asks with its CLI's question tool, a card that shows under Needs you and can be answered from anywhere, never only in
plain chat words, which can go unseen.

Delivered as one row of Shepherdr's settings note (assistant_settings.rows), as urgent.py's is, so upstream's
templates/assistant.md stays as it is. No setting sets it. The service also shows a plain-words ask under Needs you
(web/shared/plain-ask.ts) for one that slips through."""

# The settings note's row, for every Shepherdr chat
KEY, LABEL = "asking", "Asking the person"
TEXT = ("when you wait on the person for a decision or an answer, ask on a card that shows under Needs you and can be "
        "answered from anywhere, never only in plain chat words: reply bubbles don't replace it. While any task is open, "
        "use Shepherdr's card: shepherdr-task alert \"<the question>\" --ask --choice \"<your recommendation>\" --choice "
        "\"<another>\" (up to four, --body for why; --accept <task> when it is a Ready task's Accept). It returns at once, "
        "so you keep answering your tasks, and the person's answer comes as a <shepherdr-news event=\"answer\"> line. "
        "Keep your question tool (Claude Code: AskUserQuestion) only when nothing else runs: it holds your turn until "
        "they answer, and your tasks' questions wait meanwhile. A Codex Assistant always uses Shepherdr's card. This "
        "holds for optional choices too, such as what to work on next once everything is done: name the choice on the "
        "card, your recommendation first.")
NOTICE = f"New in Shepherdr: {LABEL}: {TEXT}"


def row():
    """assistant_settings.rows' line: (key, label, text, value, parts). No setting sets it."""
    return (KEY, LABEL, TEXT, "on", [])


def for_running(changed, k):
    """settings_pass, the whole block (it goes anyway): this row only to a chat whose agent is running now, never to one
    a shell is in front of (its next start's settings note has the row). The other rows as they are; None when nothing
    is left."""
    if not changed or not any(r.get("key") == KEY for r in changed):
        return changed
    from .urgent import running
    if running(k):
        return changed
    return [r for r in changed if r.get("key") != KEY] or None


def not_alone(changed, k):
    """settings_pass, the rows that changed: this row goes to a chat whose agent is running now, alone too
    (dmalis/shepherdr#756: a running Assistant learns the card the moment its words change, not at its next start), and
    never to one a shell is in front of, so it can never reach or start again a chat that is stopped (its next start's
    settings note has the row). There it is just noted ([] when it was alone: labelled, nothing sent). changed may be
    None already (urgent.for_running)."""
    if not changed or not any(r.get("key") == KEY for r in changed):
        return changed
    from .urgent import running
    if running(k):
        return changed
    return [r for r in changed if r.get("key") != KEY]
