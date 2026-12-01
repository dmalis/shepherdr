"""A machine's own alert (dmalis/shepherdr#783): `shepherdr-task alert "<title>" [--body "<text>"]` run from no agent's
terminal (a systemd or cron timer, a disk watch, an update check) raises it in the bell, from this machine, the way the
scheduler's own alerts go (tick.memory_guard): the core label shepherdr.alert on the scheduler's terminal. Marked a
machine's warning ("ops"), it never buzzes (service/push.ts agentAlerts: the bell only).

- The same title again updates that alert (its id kept, so the bell has one row, with the newest words).
- `--settled` with its title clears it; another alert there (the memory guard's, another title) is left alone.
- It runs as the machine's own user, never root: a root timer calls it via `runuser -u <user> --`.

The scheduler's terminal holds one alert at a time: a machine alert takes the place of the one before (its bell row
stays). A tool that still writes that label itself keeps working; the docs name only this command."""

import json
import os
import secrets

from .base import Fail, hc_json, now, run, STORE
from .output import say
from .scheduler import SCHEDULER
from .settings import machine_name

LABEL = "shepherdr.alert"
# the label's mark: a machine's own alert, a warning for the bell only (service/push.ts agentAlerts reads it)
OPS = "ops"
ROOT = ("Run it as this machine's user, never root: from a root timer, runuser -u <user> -- shepherdr-task alert "
        "\"<title>\" --body \"<text>\".")


def wanted(args, refs, choices):
    """Whether this alert is the machine's own: no agent's terminal, and nothing that needs one (--task, --wait,
    --choice; --ask is handled before)."""
    return not os.environ.get("HC_TERMINAL_ID") and not refs and not getattr(args, "wait", None) and not choices


def own_user():
    """Only the machine's own user: never root, and never someone whose task list isn't theirs."""
    if os.geteuid() == 0:
        raise Fail(ROOT)
    try:
        owner = os.stat(STORE).st_uid
    except OSError:
        return
    if owner != os.geteuid():
        raise Fail("Run it as the user Shepherdr runs as on this machine: its task list belongs to another user.")


def held():
    """(the scheduler's terminal, the alert its label holds now or None); no terminal: (None, None)."""
    k = hc_json("get", SCHEDULER)
    if not k or k.get("state") != "live":
        return None, None
    try:
        a = json.loads(((k.get("labels") or {}).get(LABEL)) or "null")
    except ValueError:
        a = None
    return k, a if isinstance(a, dict) else None


def ours(a, title):
    """Whether the alert held is this machine alert (the same title, marked a machine's)."""
    return bool(a) and a.get(OPS) is True and a.get("title") == title


def put(alert):
    return run(["hc", "label", SCHEDULER, f"{LABEL}=" + (json.dumps(alert, ensure_ascii=False, separators=(",", ":")) if alert else "")])


def raise_alert(args, title, body):
    """Sets (or updates) this machine's alert titled `title` in the bell."""
    own_user()
    k, a = held()
    if not k:
        raise Fail("Not sent: Shepherdr's scheduler isn't running on this machine, so nothing reaches the bell. "
                   "Start it with shepherdr-task scheduler, then run this again.")
    again = ours(a, title)
    alert = {"id": a["id"] if again else secrets.token_hex(4), "at": now(), "title": title, "body": body,
             "about": True, OPS: True, "task": machine_name() or "This computer"}
    if again and a.get("body") == body:
        say(args, {**a, "updated": False, "same": True}, "Already in the bell, in these words.")
        return
    r = put(alert)
    if r.returncode != 0:
        raise Fail((r.stderr or r.stdout).strip() or "hc label failed")
    say(args, {**alert, "updated": again},
        "Updated in the bell (a machine's alert never buzzes)." if again else "Kept in the bell (a machine's alert never buzzes).")


def settle(args, title):
    """--settled "<title>": this machine's alert with that title cleared; another one there is left alone."""
    own_user()
    k, a = held()
    if not k or not ours(a, title):
        say(args, {"settled": False, "title": title}, f"Nothing to clear: no machine alert \"{title}\" in the bell.")
        return
    r = put(None)
    if r.returncode != 0:
        raise Fail((r.stderr or r.stdout).strip() or "hc label failed")
    say(args, {"settled": True, "id": a["id"], "title": title}, f"Cleared: \"{title}\".")
