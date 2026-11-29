"""A worker's wait on its own reviewer or helper (dmalis/shepherdr#215, "Workers never stall").

`hc wait <t>` ends when the agent is idle, and an agent started with its prompt in its argv (`hc run --bg -- codex …
"<prompt>"`) shows its idle prompt for a moment before it sends that prompt: herdr-core says idle at turn 0, and the
wait ends in a second while the agent goes on to work (hc's help: "Without a launch task, idle still counts as
stopped"). Its worker then read a report that wasn't there. `herdr-task wait-for <name>` waits again while hc says
idle at turn 0 and the terminal lives, until its timeout: a turn that ended is turn 1 or more. A reviewer on a startup
screen (trust, sign-in) is never answered: it waits as hc wait does. Only a helper the caller started, and only
herdr-core's documented `hc wait` and `hc get`; the fix itself belongs in herdr-core's wait.

hc wait also ends when someone types into the waiting worker (its schema, terminal.wait: "A message to the caller also
ends it: ended false, reason message, from = sender"), the reviewer still mid-turn (#257, #421, #278). That message is
the worker's next input once the wait returns (hc's skill: "it is not output to fetch"), so wait-for waits on through
it and says, when it returns, how many came in and from whom."""

import json
import os
import subprocess
import time

from .base import Fail, run
from .launch import HELPER  # a worker's own helpers, as it may wait on them (<its key>-review, -helper)

PAUSE_S = 2  # before waiting again on an agent still at its startup idle, or after a message


def hc(*args):
    """hc's JSON answer, or None (it failed, or printed none)."""
    r = run(["hc", *args, "--json"])
    try:
        d = json.loads(r.stdout or "")
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def at_startup(res):
    """A wait that ended only on the agent's startup idle: idle, no turn yet, still running."""
    if (res or {}).get("status") != "idle" or (res or {}).get("turn") or res.get("exit_code") is not None or res.get("signal"):
        return False
    t = hc("get", res.get("terminal") or "")
    return bool(t) and t.get("state") == "live" and not t.get("turn")


def a_message(res):
    """A wait that ended only because someone messaged the caller: the agent waited on hasn't stopped."""
    return res.get("reason") == "message" and not res.get("ended")


def sender(addr):
    """Who sent a message: its address and, when hc knows it, its name (from = null: sent from outside a terminal)."""
    t = hc("get", addr) if addr else None
    return {"from": addr, **({"name": t["name"]} if t and t.get("name") else {})}


def wait_for(name, timeout, clock=time.monotonic, sleep=time.sleep):
    """hc wait on name until it really stops, or timeout seconds: hc's last answer, with "startup": how many startup
    idles it waited through, "still_startup" when it was still at one when the time ran out, "messages" (who
    messaged the caller meanwhile) and "still_working" when a message was the last thing before the time ran out."""
    end, seen, messages = clock() + timeout, 0, []

    def out(res, **more):
        # never-stalls 4a: still live, it may wait on its own menu (Codex's rate-limit switch), the person's to answer
        menu = on_menu(name, res)
        got = {**res, "startup": seen, **({"messages": [sender(m) for m in messages]} if messages else {}),
               **({"menu": menu["id"]} if menu else {}), **more}
        said = note(name, got, menu)
        return {**got, "note": said} if said else got
    while True:
        left = max(1, int(end - clock()))
        res = hc("wait", name, "--timeout", str(left))
        if res is None:
            raise Fail(f"hc wait {name} failed: is it a terminal of yours? (hc ls shows them)")
        if a_message(res):
            messages.append(res.get("from"))
            if clock() + PAUSE_S >= end:
                return out(res, still_working=True)
        elif at_startup(res):
            seen += 1
            if clock() + PAUSE_S >= end:
                return out(res, still_startup=True)
        else:
            return out(res)
        sleep(PAUSE_S)


READ_S = 10  # the one screen read after the wait: past it, the screen is unknown and the wait's answer stands


def on_menu(name, res):
    """The agent's own menu its screen shows once the wait ended with it still live (agent_menu.py), else None. One
    read of the visible screen of the terminal the wait answered for (herdr-core's documented `hc read`, no history),
    never a key; a read that fails, is slow or says nothing readable is no menu."""
    res = res or {}
    if res.get("exit_code") is not None or res.get("signal") or res.get("state") not in (None, "live"):
        return None
    from .agent_menu import menu_of
    return menu_of(read_screen(res.get("terminal") or name))


def read_screen(target):
    """The visible screen's text of one terminal (`hc read <t> --lines 0 --json`), bounded to READ_S; None when unknown."""
    try:
        r = run(["hc", "read", target, "--lines", "0", "--json"], timeout=READ_S)
        d = json.loads(r.stdout or "") if r.returncode == 0 else None
    except (subprocess.TimeoutExpired, ValueError, OSError, Fail):
        return None
    return d.get("text") if isinstance(d, dict) else None


def note(name, out, menu=None):
    """What the caller should do next, in words, or None. menu: the agent's own menu on its screen (on_menu)."""
    said = []
    if menu:
        from .agent_menu import note as menu_note
        # its turn ended (it may have given its findings), or it stopped mid-turn on the menu
        said.append(menu_note(name, menu, findings=out.get("status") in ("idle", "done") and not out.get("still_working")))
    if out.get("still_startup"):
        said.append(f"{name} is still at turn 0 after the whole wait: `hc read {name}` to see why (a startup screen is "
                    "the person's to answer: tell them).")
    if out.get("still_working") and not menu:
        said.append(f"{name} is still working after the whole wait: wait for it again.")
    if out.get("messages"):
        n = len(out["messages"])
        who = ", ".join(sorted({m.get("name") or m.get("from") or "outside a terminal" for m in out["messages"]}))
        said.append(f"{n} message{'s' if n > 1 else ''} for you came in while you waited (from {who}): "
                    f"{'they arrive' if n > 1 else 'it arrives'} as your next input; read {'them' if n > 1 else 'it'} first.")
    return " ".join(said) or None


def own_task(me):
    """The task the caller's terminal works on (its herdr.task label), or None."""
    labels = ((hc("get", me) if me else None) or {}).get("labels") or {}
    return labels.get("herdr.task") or None


def mine(me, name, t):
    """None when the caller may wait on terminal t (its hc get), else why not. feedback 551e2f25ac, dmalis/shepherdr#544:
    a reviewer or helper its own task started, whatever its name (<key>-design) and whoever its parent was (a reviewer
    that outlived the worker this one replaced): its labels say a helper's role and the caller's task. Its own child
    started under a helper's name counts too, as before; a terminal labelled for another task never does."""
    from .agents import HELPER_ROLES
    labels = (t or {}).get("labels") or {}
    task = own_task(me)
    helper = labels.get("herdr.role") in HELPER_ROLES
    if labels.get("herdr.task") and labels["herdr.task"] != task:
        return f"{name} isn't yours (another task's): wait-for is for the reviewer or helper your task started."
    if helper and task and labels.get("herdr.task") == task:
        return None
    if t.get("parent") == me and (helper or HELPER.fullmatch(name)):
        return None
    if not helper and not HELPER.fullmatch(name):
        return f"{name} is no reviewer or helper: wait-for is for the reviewer or helper your task started."
    return f"{name} isn't yours (another agent started it): wait-for is for the reviewer or helper you started."


def cmd_wait_for(args):
    me, t = os.environ.get("HC_TERMINAL_ID"), hc("get", args.name) if args.name else None
    if me and t:
        why = mine(me, args.name, t)
        if why:
            raise Fail(why)
    elif ((t or {}).get("labels") or {}).get("herdr.task"):
        # final check: with no terminal of its own the caller has no task, so none of a task's helpers is its
        raise Fail(f"{args.name} is a task's reviewer or helper: wait for it from that task's own terminal.")
    elif not HELPER.fullmatch(args.name or ""):
        raise Fail("wait-for is for a reviewer or helper your task started (<your task's key, lower case>-review or "
                   "-helper, or any other its task's labels say).")
    print(json.dumps(wait_for(args.name, max(1, int(args.timeout)))))
