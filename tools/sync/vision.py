"""VISION.md's edit gate (AGENTS.md, "Rules": "VISION.md changes only on the person's yes"): a pull request that adds,
changes or removes VISION.md carries a line in its description that starts `The person's yes:` and quotes their words.
The fork check runs it beside `Part of #n`, on the same base. The line is only an audit note an agent can write: the
yes itself is the person accepting the pull request (the setting Changes to the vision file, kept at Wait for my
Accept here, holds its merge for it: shepherdr_task/vision_hold.py, dmalis/shepherdr#616). This only makes a vision edit
without the note fail where everyone sees it."""
import re

from .issues import changed_paths, prose

FILE = "VISION.md"
LINE = "The person's yes:"
# exactly that prefix at a line's start, then their words; no list item, bold or indent (review: those passed)
YES = re.compile(r"^" + re.escape(LINE) + r"[^\n]*\w", re.M)
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)


def hidden(m):
    """A comment's stand-in: its line breaks, then a space, so the text after it never starts a line."""
    return "\n" * m.group(0).count("\n") + " "


def has_yes(body):
    """Whether the description has the line with words after it where a reader sees it: outside code (an example
    isn't the yes, nor a comment opener shown in one) and outside HTML comments (GitHub hides those)."""
    return bool(YES.search(COMMENT.sub(hidden, prose(body))))


def yes_missing(repo, base, head, body):
    """True when the branch changes VISION.md and its description has no `The person's yes:` line; None when the diff
    can't be read."""
    paths = changed_paths(repo, base, head)
    if paths is None:
        return None
    return FILE in paths and not has_yes(body)
