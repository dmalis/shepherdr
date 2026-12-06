"""Waits wake when they clear (dmalis/shepherdr#1121; VISION promise 1: work only agents or Shepherdr can move moves by
itself).

A wait's condition (`on.until`, wait_record.py: Shepherdr at or after a commit installed, another task done, another
project's answer to a request) is re-checked by every news pass, so the matching event (the install writing its record,
the task's list saying done, the answer arriving) is seen within one tick, and its deadline makes a late ping that names
what the check found (news.late_wait). When it holds, the waiting agent is woken once, with what changed: a
<shepherdr-answer> under the wait's own id, held through answer_first's gate so it goes only once the task list holds
the clearing (a lost save never sends it twice, a rerun never sends it again). An unanswered wait (a worker's `ask
--until`) is answered by it, as `shepherdr-task answer` would.

Reads only: installed.json and git for an install, the task lists for a task, the answers record for a request. It
presses nothing and starts no agent (held_pass delivers, as every answer)."""

import json
import os
import re
import secrets
import subprocess

from . import wait_record
from .base import SHARE, now

RECHECK_MS = 5 * 60_000   # how often an unchanged check is written back (`checked`): the record shows it was looked at
ANSWERS = "until-answers.json"   # request answers this machine received (tell-assistant --answers), by request id


class Facts:
    """What one news pass reads, each source once."""

    def __init__(self):
        self._installed, self._tasks, self._answers = None, {}, None

    def installed(self):
        """(build commit, source checkout) of Shepherdr's install here, from its record; (None, None) unknown."""
        if self._installed is None:
            self._installed = installed_build()
        return self._installed

    def task(self, key):
        if key not in self._tasks:
            from .task_wait import look
            try:
                self._tasks[key] = look(key)
            except Exception:  # two lists with that key, a list that can't be read: unknown, looked at again next pass
                self._tasks[key] = {"task": key, "state": "unknown"}
        return self._tasks[key]

    def answers(self):
        if self._answers is None:
            self._answers = read_answers()
        return self._answers


def installed_build(path=None):
    rec = {}
    try:
        with open(path or os.path.join(SHARE, "installed.json")) as f:
            rec = json.load(f) or {}
    except (OSError, ValueError):
        pass
    build = str(rec.get("build") or "") if isinstance(rec, dict) else ""
    return (build or None, (rec.get("source") if isinstance(rec, dict) else None) or None)


def at_or_after(commit, build, source):
    """Whether build holds commit: True, False, or None when it can't be told (no build recorded, no checkout)."""
    if not build:
        return None
    if build.startswith(commit) or commit.startswith(build):
        return True
    if not source or not os.path.isdir(source):
        return None
    try:
        rc = subprocess.run(["git", "-C", source, "merge-base", "--is-ancestor", commit, build],
                            capture_output=True, timeout=20).returncode
    except (OSError, subprocess.SubprocessError):
        return None
    return True if rc == 0 else False if rc == 1 else None


def answers_path():
    from .base import STORE
    return os.path.join(STORE, ANSWERS)


def read_answers():
    try:
        with open(answers_path()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def answered(rid, by, words, at=None):
    """`tell-assistant --answers <id>`, here or on the machine it reached (_receive): that request is answered, the
    matching event a waiting task's condition reads."""
    from . import durable
    d = read_answers()
    d[str(rid)] = {"at": at or now(), "by": str(by or ""), "words": " ".join(str(words or "").split())[:300]}
    keep = sorted(d.items(), key=lambda kv: (kv[1] or {}).get("at") or 0)[-500:]   # the newest 500 are plenty
    os.makedirs(os.path.dirname(answers_path()), exist_ok=True)
    durable.write_json(answers_path(), dict(keep))


REQUEST_ID = re.compile(r"[\w.-]{1,64}")
MARK = re.compile(r"\(Answers request ([\w.-]{1,64})\) ")


def marked(rid, text):
    """tell-assistant --answers: the message, saying which request it answers (received() reads it where it lands)."""
    return f"(Answers request {rid}) {text}"


def received(text):
    """A message that landed here answers a request: recorded (answered), so a task waiting on it wakes."""
    m = MARK.match(str(text or ""))
    if m:
        answered(m.group(1), "", str(text)[m.end():])


def check(u, facts):
    """(held: True | False | None for unknown, what the check found, in a few words)."""
    return CHECKS[u["kind"]](u, facts)


def check_install(u, facts):
    build, source = facts.installed()
    held = at_or_after(u["ref"], build, source)
    if held is None:
        return None, "the installed build can't be told" + (f" (installed: {build[:12]})" if build else "")
    return held, (f"Shepherdr {build[:12]} is installed, at or after {u['ref'][:12]}" if held
                  else f"installed is {build[:12]}, still before {u['ref'][:12]}")


# what task_wait.look's state means for a wait on that task: (held, its words); open is still waiting
TASK_STATES = {"landed": (True, "{name} is done"),
               "closed": (True, "{name} closed without landing: what it was waited for never came"),
               "unknown": (None, "no task list here has {key}")}


def check_task(u, facts):
    got = facts.task(u["ref"])
    name = f"\"{got['title']}\"" if got.get("title") else u["ref"]
    held, words = TASK_STATES.get(got.get("state"), (False, "{name} is still {status}"))
    return held, words.format(name=name, key=u["ref"], status=got.get("status") or "open")


def check_request(u, facts):
    space, _, rid = u["ref"].rpartition("/")
    a = facts.answers().get(rid)
    if isinstance(a, dict):
        return True, f"project {space} answered request {rid}" + (f": {a['words']}" if a.get("words") else "")
    return False, f"project {space} hasn't answered request {rid} yet"


CHECKS = {"install": check_install, "task": check_task, "request": check_request}


def owner_words(u):
    """Whose step the condition is, for a line."""
    return {"install": "Shepherdr's install", "task": f"task {u['ref']}",
            "request": f"project {u['ref'].rpartition('/')[0]}"}[u["kind"]]


def step(s, t, facts, at=None):
    """The news pass, for task t in store s (inside its lock): its open wait's condition checked; once it holds, the
    waiting agent woken (wake). Returns whether the record changed."""
    w = wait_record.open_wait(t)
    u = wait_record.open_until(w)
    if not u or t.get("state") != "running":
        return False
    at = now() if at is None else at
    held, seen = check(u, facts)
    if held:
        wake(s, t, w, seen, at)
        return True
    changed = u.get("seen") != seen
    if changed or at - (u.get("checked") or 0) >= RECHECK_MS:
        u["seen"], u["checked"] = seen, at
        return True
    return False


def wake_line(ref, w, seen):
    from .asks import answer_line
    words = wait_record.until_words(w["on"]["until"])
    return answer_line(ref, w["id"], f"What you waited for happened: {words}. Shepherdr checked: {seen}. Carry on "
                                     "with the work that waited for it.")


def wake(s, t, w, seen, at):
    """The condition held: kept as cleared, its wait answered when it wasn't (a worker's own ask --until), and one held
    answer for its worker, gated on this save (answer_first.stage_wake)."""
    token = secrets.token_hex(8)
    wait_record.clear_until(w, at, seen, token)
    wait_record.until_answers(t, w, at, token)
    key = s.key(t)
    addr = ((t.get("agents") or [{}])[-1] or {}).get("address") or f"task:{key}"
    from .answer_first import stage_wake
    from .news import held_messages
    with held_messages() as held:
        stage_wake(held, addr, key, w["id"], wake_line(s.ref(t), w, seen), token)
    s.dirty = True
