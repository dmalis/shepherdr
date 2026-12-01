"""Words the Assistant or the person give a task are never cut silently (dmalis/shepherdr#598), as the service's
service/whole-words.ts keeps them on its cards.

- shown(): a display that must be shorter ends with the marker "(cut; all of it: shepherdr-task show <task>)", naming the
  task that keeps all of it.
- keep(): a typed `answer` and the person's `reply` reach the worker whole; the task keeps the same words, so
  `shepherdr-task show <task> --json` has every one:

    t["said_to"] = [{"at": <ms>, "how": "answer" | "reply", "by": "assistant" | "person", "wait": "<its wait>",
                     "words": "<what its worker was sent>"}, ...]   # the newest KEEP, each whole
"""

from .base import now

KEEP = 20  # messages, never characters: each one stays whole


def shown(text, n, ref=None):
    """text as a display of at most n characters shows it: whole when it fits, else shortened with the marker."""
    text = str(text or "")
    if len(text) <= n:
        return text
    tail = f" (cut; all of it: shepherdr-task show{f' {ref}' if ref else ''})"
    return text[:max(0, n - len(tail))].rstrip() + tail


def keep(t, how, words, by, wait=None, at=None):
    """One more message to the task, whole. Returns whether it changed the task (nothing for empty words)."""
    words = str(words or "")
    if not words.strip():
        return False
    row = {"at": at or now(), "how": how, "by": by, **({"wait": wait} if wait else {}), "words": words}
    t["said_to"] = ([r for r in t.get("said_to") or [] if isinstance(r, dict)] + [row])[-KEEP:]
    return True
