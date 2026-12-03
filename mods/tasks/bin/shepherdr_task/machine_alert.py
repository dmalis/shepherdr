"""A machine's own alerts (dmalis/shepherdr#783): `shepherdr-task alert "<title>" [--body "<text>"]` run from no agent's
terminal (a systemd or cron timer, a disk watch, an update check) raises one in the bell, from this machine, a warning
that never buzzes (service/push.ts agentAlerts: the bell only).

- Each title is its own alert: the same title again updates it (its id kept, so the bell has one row, with the newest
  words); --settled with its title clears it, and its bell row says Resolved.
- They are kept in the task store (.machine-alerts.json) and shown as one core label, shepherdr.machine-alerts, on the
  scheduler's terminal (its own shepherdr.alert, the memory guard's, is left alone). A machine with nothing at work
  starts its scheduler for them; a new scheduler puts the label back (restore).
- It runs as the machine's own user, never root: a root timer calls it via `runuser -u <user> --`.

A tool that still writes shepherdr.alert on the scheduler's terminal itself keeps working; the docs name only this
command."""

import hashlib
import json
import os
import socket

from . import durable
from .base import Fail, now, run, STORE
from .output import say
from .scheduler import SCHEDULER, ensure_scheduler
from .settings import machine_name

LABEL = "shepherdr.machine-alerts"
KEEP = 20   # at most, the newest: a label stays small
ROOT = ("Run it as this machine's user, never root: from a root timer, runuser -u <user> -- ~<user>/.local/bin/shepherdr-task alert "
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


def _file():
    return os.path.join(STORE, ".machine-alerts.json")


def held():
    """The machine alerts kept here, newest first."""
    try:
        with open(_file()) as f:
            v = json.load(f)
    except (OSError, ValueError):
        return []
    return [a for a in v if isinstance(a, dict) and a.get("id") and a.get("title")] if isinstance(v, list) else []


def _keep(alerts):
    os.makedirs(STORE, exist_ok=True)
    durable.write_json(_file(), alerts, ensure_ascii=False)


def _show(alerts):
    """The label on the scheduler's terminal says what is kept. -> whether the core took it."""
    v = json.dumps(alerts, ensure_ascii=False, separators=(",", ":")) if alerts else ""
    return run(["hc", "label", SCHEDULER, f"{LABEL}={v}"]).returncode == 0


def restore():
    """A new scheduler's terminal: the alerts kept here, shown again (automations.cmd_scheduler at its start)."""
    alerts = held()
    if alerts:
        _show(alerts)


def ident(title):
    """One id per machine and title: the same title again is the same alert, another machine's is another."""
    return "m" + hashlib.sha1(f"{socket.gethostname()}\0{title}".encode()).hexdigest()[:12]


def _locked():
    """One change at a time (two timers firing at once)."""
    return durable.Lock(os.path.join(STORE, ".machine-alerts.lock"))


def raise_alert(args, title, body):
    """Sets (or updates) this machine's alert titled `title` in the bell."""
    own_user()
    from . import need_rows
    if need_rows.on():
        # layer 7: a durable row keyed by its title (need_rows), read by the service with this machine's task lists:
        # no scheduler needed to show it, and no label beside it
        was = next((r for r in need_rows.open_needs() if r["id"] == ident(title)), None)
        if was and was.get("body") == body:
            say(args, {**was, "updated": False, "same": True}, "Already in the bell, in these words.")
            return
        row = need_rows.raise_need({"source": "machine", "id": ident(title), "why": title, "body": body, "about": True,
                                    "ops": True, "task": machine_name() or "This computer"})
        say(args, {**row, "title": title, "updated": bool(was)},
            "Updated in the bell (a machine's alert never buzzes)." if was else "Kept in the bell (a machine's alert never buzzes).")
        return
    # the switch off again: its row from when it was on gives way to the label (one writer: the newest words show)
    need_rows.clear_if_kept(ident(title), "moved-on", "Kept as a label again.")
    with _locked():
        alerts = held()
        was = next((a for a in alerts if a["title"] == title), None)
        if was and was.get("body") == body:
            out = ensure_scheduler(quiet=True, want=True)
            if out.get("running"):
                _show(alerts)
            say(args, {**was, "updated": False, "same": True}, "Already in the bell, in these words.")
            return
        alert = {"id": ident(title), "at": now(), "title": title, "body": body, "about": True, "ops": True,
                 "task": machine_name() or "This computer"}
        alerts = [alert] + [a for a in alerts if a["title"] != title]
        alerts = sorted(alerts, key=lambda a: a.get("at") or 0, reverse=True)[:KEEP]
        _keep(alerts)
        # the scheduler's terminal shows it: one is started on a machine with nothing else at work
        out = ensure_scheduler(quiet=True, want=True)
        if not out.get("running"):
            raise Fail(f"Kept, but not in the bell yet: {out.get('note')} It shows once Shepherdr's scheduler runs here.")
        if not _show(alerts) and not out.get("started"):
            raise Fail("Kept, but not in the bell yet: herdr-core didn't take it. It shows once the scheduler starts again.")
    say(args, {**alert, "updated": bool(was)},
        "Updated in the bell (a machine's alert never buzzes)." if was else "Kept in the bell (a machine's alert never buzzes).")


def settle(args, title):
    """--settled "<title>": this machine's alert with that title cleared (its bell row says Resolved); others stay."""
    own_user()
    from . import need_rows
    # layer 7: its row, raised while the switch was on, clears whatever the switch says now
    row = need_rows.clear_if_kept(ident(title), "settled")
    with _locked():
        alerts = held()
        was = next((a for a in alerts if a["title"] == title), None)
        if not was:
            if row:
                say(args, {"settled": True, "id": row["id"], "title": title}, f"Cleared: \"{title}\".")
                return
            say(args, {"settled": False, "title": title}, f"Nothing to clear: no machine alert \"{title}\" in the bell.")
            return
        alerts = [a for a in alerts if a["title"] != title]
        _keep(alerts)
        _show(alerts)
    say(args, {"settled": True, "id": was["id"], "title": title}, f"Cleared: \"{title}\".")
