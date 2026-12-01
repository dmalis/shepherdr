"""An alert's words are never cut silently (dmalis/shepherdr#598).

`shepherdr-task alert "<title>" --body "<why>" [--task <task>] [--choice "<a>"]` used to cut its title to 120 characters
and its body to 300 on the label every Herdr window reads, and say nothing. Now:
- the title is one line: over TITLE_MAX it is refused, before anything is sent;
- a choice over hand_up.CHOICE_MAX is refused the same way (hand_up.choices_of);
- with --task the hand-up's card keeps the body whole (hand_up.mark), so the label is a display only: a longer body is
  shortened there, ending with the marker that says where all of it is;
- without --task the label is the only place the body lives: over LABEL_MAX it is refused.
"""

from .base import Fail

TITLE_MAX = 120   # one line on a toast and a card
LABEL_MAX = 300   # what a toast shows (inbox.js and service/push.ts fit it again)
BODY_MAX = 4000   # a hand-up's card: a line or two of why, never a document


def refusal(title, body, choices, refs):
    """Why this alert can't go as written, or None. Nothing is sent or written when it can't."""
    if len(title) > TITLE_MAX:
        return (f"An alert's title is one line: at most {TITLE_MAX} characters, and this one has {len(title)}. "
                "Put the rest in --body. Nothing was sent.")
    if len(body) > BODY_MAX:
        return (f"An alert's body is a line or two of why: at most {BODY_MAX} characters, and this one has {len(body)}. "
                "Nothing was sent.")
    if not refs and len(body) > LABEL_MAX:
        return (f"An alert about no task keeps its words only in its toast: at most {LABEL_MAX} characters, and this "
                f"body has {len(body)}. Shorten it, say the rest in the chat, or hand up the task's wait with --task "
                "(its card keeps all of it). Nothing was sent.")
    from .hand_up import choices_of
    try:
        choices_of(choices)
    except Fail as e:
        return str(e)
    return None


def label_body(body, ref):
    """The body as the label shows it. ref: the task whose card keeps all of it (a hand-up), else None (refusal() kept
    such a body within LABEL_MAX)."""
    if len(body) <= LABEL_MAX or not ref:
        return body
    tail = f" (cut; all of it: shepherdr-task show {ref})"
    return body[:max(0, LABEL_MAX - len(tail))].rstrip() + tail
