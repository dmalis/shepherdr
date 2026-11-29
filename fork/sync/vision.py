"""VISION.md's edit gate (FORK.md, "Rules": "VISION.md changes only on the person's yes"): a pull request that adds,
changes or removes VISION.md carries a line in its description that starts `The person's yes:` and quotes their words.
The fork check runs it beside `Part of #n`, on the same base. CI can't see the yes itself: the rule and the task's
`merge=ask` hold that; this only makes a vision edit without one fail where everyone sees it."""
import re

from .issues import changed_paths, prose

FILE = "VISION.md"
LINE = "The person's yes:"
# the line, as a list item or in bold too; a curly apostrophe counts (phones type one); their words must follow it
YES = re.compile(r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?The person[’']s yes:[^\n]*\w", re.M | re.I)


def has_yes(body):
    """Whether the description has the line with words after it, outside code (an example isn't the yes)."""
    return bool(YES.search(prose(body)))


def yes_missing(repo, base, head, body):
    """True when the branch changes VISION.md and its description has no `The person's yes:` line; None when the diff
    can't be read."""
    paths = changed_paths(repo, base, head)
    if paths is None:
        return None
    return FILE in paths and not has_yes(body)
