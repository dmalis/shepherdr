"""What a task's agent is told about its hand-in and its suggested replies (dmalis/shepherdr#42). A hand-in either asks
the person something, and then the task really waits on them, or it asks nothing: never a "Decisions for you" list and
reply bubbles under a task that merges on its own. In the brief (launch.closing_line) and, as the session note, again
in every new or compacted session (reactions.agent_note): a compacted session once kept only "Suggested replies are
on" and wrote them as a plain list."""

HANDIN = ("A hand-in asks nothing: your ready summary and the message you end with after it carry no \"Decisions for "
          "you\" list, no question and no suggested replies, since the task then merges or waits for the person's Accept "
          "on its own. Optional follow-ups go in one plain line, \"Later, if you want: …\". When the person must decide "
          "something, ask with your CLI's question tool before ready and wait: the task shows under Needs you until "
          "they answer.")

# dmalis/shepherdr#499: when a reply gets suggested replies at all, the one rule every place says (the templates and the
# built-in worker words, templates.WHEN_PAIRS; the session note, FORM; the Settings line, SETTINGS_ON, in the brief and
# the Assistant's note). "End each reply" once put "Sounds good" bubbles under every status update, which taught the
# person to ignore them all. Gmail's and Slack's smart replies show only on a message that invites an answer.
WHEN = ("only when they save the person a step: your message asks something or offers options, or there is a clear next "
        "action they would likely take; never on a reply that only reports, and never a bare acknowledgement "
        "(\"Sounds good\", \"Ok\", \"Thanks\")")

# The Settings line's words when Suggested replies is on: the brief's (settings.task_settings) and the Assistant's
# (assistant_settings.rows) are the same line.
SETTINGS_ON = ("on (end a reply with one to three replies the person would likely send next, " + WHEN + "; one per "
               "option, up to five, when it asks a question with options; each at most 30 characters, makes sense alone "
               "and names what it is about; shown as bubbles to tap, a tapped one sent as a reply to that message)")

# dmalis/shepherdr#440: the same rule as the brief's (templates/worker.md), never a hand-in. It once said "only when your
# message asks the person something", the brief "always at least one", and agents had to guess; #499 gave both WHEN.
FORM = ("Suggested replies (on in Settings), as your brief says: write them " + WHEN + ". Then end the reply with one to "
        "three `<hc suggest=\"…\"/>` lines, the messages the person would most likely send next (one per option, up to "
        "five, when it asks a question with options), each on a line of its own, last in the reply, at most 30 characters "
        "each. None in a hand-in (as above), in a no-reply, or when a question already has its own cards. Never a "
        "\"Suggested replies:\" heading or a list: that shows as plain text.")

# a task's own agent: its terminal carries the task's label (launch.py)
TASK_LABEL = "shepherdr.task"


def is_task_agent(k):
    labels = (k or {}).get("labels") or {}
    return bool(labels.get(TASK_LABEL)) and labels.get("shepherdr.role") not in ("reviewer", "helper")


def suggestions_on(space=None, d=None):
    """Settings › Agents › Suggested replies for a space: its own, else Everywhere's, else on (as settings.py's line)."""
    from .settings import bare, read_settings
    d = read_settings() if d is None else d
    own = (d.get("spaces") or {}).get(bare(space)) if space else None
    for layer in (own, d.get("everywhere")):
        a = layer.get("agents") if isinstance(layer, dict) else None
        if isinstance(a, dict) and isinstance(a.get("suggestions"), bool):
            return a["suggestions"]
    return True


def session_words(k, on):
    """The session note's words for a task's own agent ("" for any other agent)."""
    if not is_task_agent(k):
        return ""
    from .who_decides import session_words as decides_words  # dmalis/shepherdr#551: after HANDIN, which it overrides
    decides = decides_words(k)
    return HANDIN + (" " + decides if decides else "") + (" " + FORM if on else "")
