"""--re and --op new on the commands that change tasks (layer 9d; communication.md G3, edge case 7): what a message made
happen is applied once per operation, whoever runs the command again and however often. The record and its rules are
Delivery's (outbox.operation, outbox.applied); this is the commands' side: who calls, and what they print.

- wrap(command, target_of, fn): the command fn run once per operation of its --re message. Again: the first result,
  nothing done again. A reworded redo after a resend, or one whose result was never recorded: refused with the list of
  what the message did (--op new makes a deliberate another).
- done(args, result): the command's effect is saved: its result recorded at once (add records its new task before an
  add --start's start, so a start that fails never makes the task twice).

Behind the layer's switch, `safe-delivery` (off): off, --re is taken and nothing is recorded (today's behaviour)."""

import contextlib
import io
import json
import sys

from . import durable, outbox
from .base import Fail
from .output import say

COMMANDS = ("add", "start")


class NotRecorded(Fail):
    """Done, but its --re record wasn't saved, under --json: details() is the answer the command had for it (the task
    as saved), which the CLI's refusal carries beside the error, in one JSON object (cli._refused)."""

    def __init__(self, why, said):
        super().__init__(why)
        self.said = said

    def details(self):
        try:
            d = json.loads(self.said)
        except ValueError:
            d = None
        if isinstance(d, dict):
            return {k: v for k, v in d.items() if k != "error"}
        if self.said.strip():
            sys.stderr.write(self.said)   # not one object: kept, on stderr, so stdout stays only JSON
        return {}


def caller_address():
    """Whom runs the command, as the store's addresses say it: an Assistant (assistant:<space>), a task's agent
    (worker:<its task>), else the developer (their own shell)."""
    from .asks import caller
    labels = caller()
    if labels.get("shepherdr.role") == "coordinator":
        return f"assistant:{labels.get('shepherdr.coordinator.space') or labels.get('shepherdr.space') or ''}"
    if labels.get("shepherdr.task"):
        return f"worker:{labels['shepherdr.task']}"
    return "developer"


def _on():
    from .send_gate import on
    return on()


def done(args, result):
    """The operation args runs under has applied its effect: its result (a dict) recorded now. Nothing when args runs
    under none (no --re, or the switch off)."""
    op = getattr(args, "_once", None)
    if not op or getattr(args, "_once_done", False):
        return
    try:
        outbox.applied(op, result)
        args._once_done = True
    except (outbox.Refused, durable.NotSaved) as e:
        raise Fail(f"Done, but its record for --re couldn't be saved ({e}): running it again may do it again; check "
                   "first.") from e


def wrap(command, target_of, fn):
    def run(args):
        re_ = getattr(args, "re", None)
        if not re_ or not _on():
            return fn(args)
        try:
            op = outbox.operation(re_, command, target_of(args), caller=caller_address(),
                                  new=getattr(args, "op", None) == "new")
        except outbox.Refused as e:
            raise Fail(str(e)) from e
        except durable.NotSaved as e:
            raise Fail(f"Nothing was done: its --re record couldn't be saved ({e}). Run it again in a moment.") from e
        if op["again"]:
            r = op["result"] or {}
            say(args, {"again": True, "op": op["op"], **r},
                f"Done already for {re_}: {command} #{op['n']} ({', '.join(str(v) for v in r.values())}). Nothing was "
                "done again; --op new makes another on purpose.")
            return None
        args._once = op["op"]
        # #1169 (docs/specs/cli-output.md): with --json its answer waits for its record, so a record not saved is one
        # JSON answer (the error and the task as saved), never the task and then an error
        held = io.StringIO() if getattr(args, "json", False) else None
        try:
            with contextlib.redirect_stdout(held) if held else contextlib.nullcontext():
                out = fn(args)
        except BaseException:
            if held:
                sys.stdout.write(held.getvalue())   # what it said before it failed, as it would have
            if not getattr(args, "_once_done", False):
                try:
                    outbox.forget(op["op"])   # refused before its effect: nothing was applied
                except (outbox.Refused, durable.NotSaved):
                    pass
            raise
        try:
            done(args, {"target": target_of(args)})
        except Fail as e:
            if held is None:
                raise
            raise NotRecorded(str(e), held.getvalue()) from e
        if held:
            sys.stdout.write(held.getvalue())
        return out
    run.__name__ = getattr(fn, "__name__", command)
    run.__doc__ = fn.__doc__
    return run


def options(c):
    """--re and --op on a command's parser."""
    c.add_argument("--re", help="the message this is for (its id): run again for the same message, it does nothing "
                                "more and says what it did (safe-delivery on)")
    c.add_argument("--op", choices=("new",), help="new: another on purpose, though this message did the same already")
