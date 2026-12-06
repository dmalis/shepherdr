"""A worker's wait on its own reviewer or helper (dmalis/shepherdr#215, "Workers never stall").

`hc wait <t>` ends when the agent is idle, and an agent started with its prompt in its argv (`hc run --bg -- codex …
"<prompt>"`) shows its idle prompt for a moment before it sends that prompt: herdr-core says idle at turn 0, and the
wait ends in a second while the agent goes on to work (hc's help: "Without a launch task, idle still counts as
stopped"). Its worker then read a report that wasn't there. `shepherdr-task wait-for <name>` waits again while hc says
idle at turn 0 and the terminal lives, until its timeout: a turn that ended is turn 1 or more. A reviewer on a startup
screen (trust, sign-in) is never answered: it waits as hc wait does. Only a helper the caller started, and only
herdr-core's documented `hc wait` and `hc get`; the fix itself belongs in herdr-core's wait.

hc wait also ends when someone types into the waiting worker (its schema, terminal.wait: "A message to the caller also
ends it: ended false, reason message, from = sender"), the reviewer still mid-turn (#257, #421, #278). wait-for first
waited on through it (the message is the worker's next input once the wait returns), then a wait was only 90 s long.
dmalis/shepherdr#1144: one wait now blocks up to 9 minutes, so the person's words, an answer or news must end it at
once: it returns with why "message" (exit 3, wait again: nothing it waits on has ended, never read as done) and says
how many came in and from whom. Its pauses (at a startup idle, and in task_wait and ask_wait between two looks) are
themselves an hc wait on the caller's own terminal, which a message ends too; with no terminal of its own it sleeps.

dmalis/shepherdr#562: it never returns in silence. It says on stderr that it waits as it starts (a run in the
background then shows that line, not an empty output that reads as "returned"), and whenever it returns, one plain
line saying why, with an exit code for each (WHY): its turn ended, the time ran out, it is gone, it stopped mid-turn
for someone, or wait-for itself was ended from outside (Ctrl-C, its caller's time limit, a hangup: no wait can
outlive that, so it says so). A check-in of hc's before the time is up, or a failed `hc get` at a startup idle, waits
on instead of passing for a turn that ended."""

import json
import math
import os
import signal
import subprocess
import sys
import time

from .agent_menu import menu_of, note as menu_note  # loaded now: an install may swap the zipapp mid-wait
from .base import Fail, run
from .launch import HELPER  # a worker's own helpers, as it may wait on them (<its key>-review, -helper)
from .reviewer_start import activity, activity_words, first_turn, next_step
from .wait_words import WAIT_S  # #562, #584: a wait (plus its one screen read) that fits a CLI's 2-minute command limit

PAUSE_S = 2  # before waiting again on an agent still at its startup idle, or after a message

# Why wait-for returned, and its exit code for each (1: shepherdr-task refused, 2: a wrong command line, as everywhere).
# Ended from outside: 128 + the signal, as a shell says it (130 Ctrl-C, 143 terminated, 129 hangup).
TURN_ENDED = ("idle", "done")   # a status that says its turn ended (#1144: a message on one is still not done)
WHY = {"done": 0, "timeout": 3, "message": 3, "gone": 4, "stopped": 5, "blocked": 6}
STOPS = ("SIGINT", "SIGTERM", "SIGHUP")


def hc(*args):
    """hc's JSON answer, or None (it failed, or printed none)."""
    r = run(["hc", *args, "--json"])
    try:
        d = json.loads(r.stdout or "")
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def at_startup(res):
    """A wait that ended only on the agent's startup idle: idle, no turn yet, still running. A `hc get` that fails
    can't say its turn ended (#562: that idle at turn 0 once passed for a finished turn): it waits on."""
    if (res or {}).get("status") != "idle" or (res or {}).get("turn") or res.get("exit_code") is not None or res.get("signal"):
        return False
    t = hc("get", res.get("terminal") or "")
    if t and t.get("state") not in (None, "live"):
        # it ended since: the newer state is the answer (gone), never that idle at turn 0 (done)
        res.update({"state": t["state"], **{k: t[k] for k in ("exit_code", "signal") if t.get(k) is not None}})
        return False
    return t is None or not t.get("turn")


def blocked(res):
    """It stopped mid-turn on something it waits on (a prompt, its own menu: the person's to answer), still running:
    it goes on once answered, so the wait goes on too (#562), until its turn ends or the time is up."""
    return res.get("status") == "blocked" and res.get("exit_code") is None and not res.get("signal") \
        and res.get("reason") != "exit"


def checked_in(res):
    """hc's check-in (reason timeout: the terminal still running), which ends its wait, never wait-for's."""
    return res.get("reason") == "timeout" and not res.get("ended")


def a_message(res):
    """A wait that ended only because someone messaged the caller: the agent waited on hasn't stopped."""
    return res.get("reason") == "message" and not res.get("ended")


def pause(seconds, sleep=time.sleep):
    """Pauses up to seconds, which a message to the caller ends at once (#1144): an hc wait on the caller's own terminal
    (its HC_TERMINAL_ID), whose answer says who wrote. Returns {"from": sender} when one came in, else None. With no
    terminal of its own, or an hc wait that fails or answers at once for another reason, it sleeps instead."""
    me = os.environ.get("HC_TERMINAL_ID")
    res = hc("wait", me, "--timeout", str(max(1, math.ceil(seconds)))) if me else None
    if res and a_message(res):
        return {"from": res.get("from")}
    if not res or res.get("reason") != "timeout":
        sleep(seconds)
    return None


def sender(addr):
    """Who sent a message: its address and, when hc knows it, its name (from = null: sent from outside a terminal)."""
    t = hc("get", addr) if addr else None
    return {"from": addr, **({"name": t["name"]} if t and t.get("name") else {})}


def wait_for(name, timeout, clock=time.monotonic, sleep=time.sleep):
    """hc wait on name until it really stops, or timeout seconds: hc's last answer, with "startup": how many startup
    idles it waited through, "still_startup" when it was still at one when the time ran out, "messages" (who
    messaged the caller meanwhile) and "woken" when a message ended the wait before its time was up."""
    end, seen, messages = clock() + timeout, 0, []
    from .base import now
    since = now()

    def out(res, **more):
        # never-stalls 4a: still live, it may wait on its own menu (Codex's rate-limit switch), the person's to answer.
        # #562: its screen is read once, by one deadline: READ_S at most, and never past READ_S after the time is up
        text = screen(name, res, max(0.5, min(READ_S, end + READ_S - clock())))
        menu = menu_of(text)
        # its senders' names within the same deadline; past it, their addresses alone (round 2: four slow lookups
        # made a 90 s wait 124 s long)
        whom = [sender(m) if clock() < end + READ_S else {"from": m} for m in messages]
        got = {**res, "startup": seen, **({"messages": whom} if messages else {}),
               **({"menu": menu["id"]} if menu else {}), **more}
        came = arrived(name, since)   # #833: what came in meanwhile, with sender and text, from the store
        if came:
            got["arrived"] = came
        got["why"] = why(got, menu)
        # layer 6 (#830): before its first turn ended, what its agent word says it does, never "turn 0" alone
        if got["why"] in ("timeout", "blocked") and not got.get("turn") and clock() < end + READ_S:
            first = first_turn(hc("get", res.get("terminal") or name), text)
            if first:
                got["first_turn"] = first
        # feedback a3272533e0: a later turn's timeout says since when it works and its last step, never "still working"
        # alone
        if got["why"] in ("timeout", "message") and got.get("turn") and clock() < end + READ_S:
            act = activity(hc("get", res.get("terminal") or name), text)
            if act:
                got["activity"] = act
        if got["why"] == "blocked" and text:
            got["screen"] = shown(text)   # what it waits on, for the caller to tell the person
        said = note(name, got, menu)
        return {**got, "note": said} if said else got
    while True:
        left = max(1, math.ceil(end - clock()))  # rounded up: never back before the time is up
        res = hc("wait", name, "--timeout", str(left))
        if res is None:
            raise Fail(f"hc wait {name} failed: is it a terminal of yours? (hc ls shows them)")
        if a_message(res):
            # #1144: a wait of minutes ends at once on a message to the caller, never as done: its turn didn't end
            messages.append(res.get("from"))
            if blocked(res):   # round 2: a message while it waits on a prompt or its menu keeps that block
                return out(res, still_blocked=True)
            return out(res, woken=True, **({"still_startup": True} if at_startup(res) else {}))
        elif at_startup(res):
            seen += 1
            still = {"still_startup": True}
        elif blocked(res):
            # a prompt or its own menu goes on once the person answers it (Needs you shows it), so the wait goes on too
            still = {"still_blocked": True}
        elif checked_in(res):
            # hc's own wait ended before ours (a check-in): still working, so wait on until the time is up
            still = {"still_working": True}
        else:
            return out(res)
        # #562: back only once the whole time is up, never a pause before it
        if clock() >= end:
            return out(res, **still)
        if not checked_in(res):  # hc's wait blocks by itself; a startup idle or a prompt answers at once
            woke = pause(min(PAUSE_S, end - clock()), sleep)
            if woke:   # a message came in during the pause: it ends the wait too
                messages.append(woke["from"])
                return out(res, **still, woken=True)
            if clock() >= end:
                return out(res, **still)


def arrived(name, since):
    """What the conversation store recorded to the worker of the task whose reviewer or helper name is, since then
    (ms): each message with its sender and text. [] when none, or the store can't be read."""
    import re
    from .ask_outbox import arrived as stored
    m = re.match(r"^(.*?)-(?:review|helper)(?:-[\w.-]+)?$", name or "")
    return stored(m.group(1).upper(), since) if m else []


def gone(res):
    return res.get("exit_code") is not None or bool(res.get("signal")) or res.get("reason") == "exit" \
        or res.get("state") not in (None, "live")


def why(got, menu=None):
    """Why the wait returned, a WHY key: done (its turn ended, on its own menu too), timeout (the time ran out, it
    still at work or starting), gone (it exited or was ended), blocked (the time ran out while it waits mid-turn on a
    prompt or its own menu, the person's to answer: it goes on once answered, never "stopped"), message (a message to
    the caller ended the wait before its time was up: nothing waited on has ended, read it and wait again), stopped (it
    stopped mid-turn on its own: an error it reported, a word wait-for doesn't know)."""
    if gone(got):
        return "gone"
    ended = got.get("status") in ("idle", "done")
    if got.get("still_blocked") or (menu and (not ended or got.get("still_working") or got.get("woken"))):
        return "blocked"
    if got.get("woken"):   # a message never ends a wait as done, even on an idle status: wait again confirms it (#1144)
        return "message"
    if got.get("still_working") or got.get("still_startup") or got.get("still_blocked") or got.get("reason") == "timeout":
        return "timeout"
    return "done" if ended else "stopped"


def line(name, got, timeout, secs):
    """The one plain line wait-for ends with: why it returned, and what to do next."""
    n, after = got.get("turn") or 0, f"after {round(secs)} s"
    w = got.get("why")
    first = None if got.get("menu") else got.get("first_turn")
    if first and (w == "timeout" or first["state"] == "start-screen"):
        step = next_step(first["state"], name)
        if w == "blocked":
            said = (f"blocked: {name} {first['words']}. {step} (The screen is in the answer's \"screen\".)")
        else:
            over = "" if first["state"] in ("start-screen", "stopped") else "Nothing ended: "
            said = f"timeout: the {timeout} s ran out and {name} {first['words']}. {over}{step}"
    elif w == "done":
        said = f"done: {name}'s turn ended (turn {n}) {after}. Its answer is in its terminal (`hc read {name} --lines 400`)."
    elif w == "timeout":
        doing = ("is still starting (turn 0)" if got.get("still_startup")
                 else f"is still working{activity_words(got.get('activity'), n)}")
        said = f"timeout: the {timeout} s ran out and {name} {doing}. Nothing ended: wait for it again."
    elif w == "message":
        idle = got.get("status") in TURN_ENDED and not got.get("still_startup")
        doing = ("is still starting (turn 0)" if got.get("still_startup")
                 else "may have just ended its turn (only waiting again says)" if idle
                 else f"is still working{activity_words(got.get('activity'), n)}")
        said = (f"message: a message for you ended the wait {after}: {name} {doing}. Nothing ended: read your message, "
                "then wait for it again.")
    elif w == "blocked":
        on = "its own menu" if got.get("menu") else "a prompt"
        last = (got.get("screen") or "").split("\n")[-1].strip()
        said = (f"blocked: {name} waits mid-turn on {on}, the person's to answer: tell them (the screen is in the "
                f"answer's \"screen\"{f', ending “{last[:80]}”' if last else ''}). It goes on once answered: then wait "
                "for it again.")
    elif w == "gone":
        how = (f"exit code {got['exit_code']}" if got.get("exit_code") is not None else
               f"signal {got['signal']}" if got.get("signal") else got.get("state") or "it ended")
        said = f"gone: {name} has ended ({how}) {after}: no answer will come from it now."
    else:
        said = (f"stopped: {name} stopped mid-turn {after}, saying \"{got.get('status') or 'nothing'}\": `hc read {name}` "
                "shows why.")
    if got.get("menu") and w != "blocked":
        said += " Now it waits on its own menu, the person's to answer: read the note."
    more = came_in(got)
    return f"wait-for: {said}{f' {more}' if more else ''}"


SHOWN_WORDS = 400  # a message's words in the line; all of them are in the JSON's "arrived"
# the store's marks that say a message went into the caller's terminal (outbox.Mark: typed, taken); any other is waiting
REACHED = {"typed": True, "taken": True}


def came_in(got):
    """#833 (Feedback 57): what came in for the caller while it waited, in words, or None. The words the store recorded
    (got["arrived"]), each with its sender; the rest hc only named (got["messages"], hc wait's `from`): hc says it typed
    them into the caller's input, which some agents never showed (b6d0009aef, 04a23bf77c, ee4c73911b), so no promise
    they arrive: where to read them instead, its sender's screen (a person's own message has none)."""
    stored = [m for m in got.get("arrived") or [] if isinstance(m, dict)]
    out = []
    for m in stored:
        words = " ".join(str(m.get("body") or (m.get("payload") or {}).get("words") or "").split())
        cut = f"{words[:SHOWN_WORDS]}… (all of it in the JSON's \"arrived\")" if len(words) > SHOWN_WORDS else words
        # review round 1: one the store still holds for the caller (its mark not typed or taken) never reads as arrived
        state = m.get("state")
        yet = "" if REACHED.get(state, not state) else f", not typed into your terminal yet ({state})"
        out.append(f"From {m.get('from') or 'someone'}{yet}: “{cut}”.")
    # review round 1: never paired with the store's rows (nothing ties a herdr-core event to one), so each is said
    unseen = got.get("messages") or []
    if unseen:
        n = len(unseen)
        whom = []
        for m in unseen:
            addr = m.get("from")
            whom.append(f"from the person (typed into your terminal: no screen of theirs to read)" if not addr else
                        f"from {m.get('name') or addr} (`hc read {addr} --lines 60` shows what it sent)")
        out.append(f"{n} message{'s' if n > 1 else ''} for you came in while you waited, and wait-for can't see "
                   f"{'their' if n > 1 else 'its'} words: {'; '.join(whom)}. herdr-core typed {'them' if n > 1 else 'it'} into your input; if "
                   f"{'they don' if n > 1 else 'it doesn'}'t show as your next message, read {'them' if n > 1 else 'it'} "
                   "there, or ask the sender to send again.")
    return " ".join(out) or None


class Ended(Exception):
    """wait-for itself was ended from outside (STOPS)."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


def say(text):
    """One line on stderr; a caller that went away (a hangup) can't stop the exit code."""
    try:
        print(text, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


READ_S = 10  # the one screen read after the wait: past it, the screen is unknown and the wait's answer stands


def screen(name, res, timeout=READ_S):
    """The visible screen of the terminal the wait answered for, once the wait ended with it still live, else None:
    one read (herdr-core's documented `hc read`, no history), never a key; a read that fails or is slow is None. Its
    own menu (agent_menu.menu_of) is read off it."""
    res = res or {}
    if res.get("exit_code") is not None or res.get("signal") or res.get("state") not in (None, "live"):
        return None
    return read_screen(res.get("terminal") or name, timeout)


SHOWN_LINES = 30


def shown(text):
    """The screen's last SHOWN_LINES lines that say something, for the caller to see what it waits on."""
    lines = [ln.rstrip() for ln in (text or "").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines[-SHOWN_LINES:])


def read_screen(target, timeout=READ_S, history=0):
    """The visible screen's text of one terminal (`hc read <t> --lines 0 --json`), and history lines above it,
    bounded to timeout s (READ_S at most); None when unknown."""
    try:
        r = run(["hc", "read", target, "--lines", str(history), "--json"], timeout=min(READ_S, timeout))
        d = json.loads(r.stdout or "") if r.returncode == 0 else None
    except (subprocess.TimeoutExpired, ValueError, OSError, Fail):
        return None
    return d.get("text") if isinstance(d, dict) else None


def menu_shown(target):
    """The agent's own menu terminal target shows open now (agent_menu.menu_of), else None; False when its screen
    can't be read. Read with agent_menu.HISTORY lines above the screen (layer 6c): in a short pane a menu's heading
    scrolls off the visible rows, and a send must still never answer it."""
    from .agent_menu import HISTORY
    text = read_screen(target, history=HISTORY)
    return False if text is None else menu_of(text)


def note(name, out, menu=None):
    """What the caller should do next, in words, or None. menu: the agent's own menu on its screen (menu_of)."""
    said = []
    if menu:
        # its turn ended (it may have given its findings), or it stopped mid-turn on the menu
        said.append(menu_note(name, menu, findings=out.get("status") in ("idle", "done") and not out.get("still_working")))
    first = None if menu else out.get("first_turn")
    if out.get("woken") and out.get("why") == "message" and not menu:
        idle = out.get("status") in TURN_ENDED and not out.get("still_startup")
        doing = ("still starting (turn 0)" if out.get("still_startup")
                 else "idle, maybe done (only waiting again says)" if idle
                 else f"still working{activity_words(out.get('activity'), out.get('turn') or 0)}")
        said.append(f"{name} is {doing}: a message ended the wait, not a confirmed end. Read it, then wait for it again.")
    elif first:
        step = next_step(first["state"], name)
        dot = ". " if step.startswith("`") else ": "
        said.append(f"{name} {first['words']}{dot}{step}")
    elif out.get("still_startup"):
        said.append(f"{name} is still at turn 0 after the whole wait: `hc read {name}` to see why (a startup screen is "
                    "the person's to answer: tell them).")
    if out.get("still_working") and not menu and not first:
        said.append(f"{name} is still working{activity_words(out.get('activity'), out.get('turn') or 0)} after the whole "
                    "wait: wait for it again.")
    more = came_in(out)  # #833 (Feedback 57): their words, or where to read them; never "arrives as your next input"
    if more:
        said.append(more)
    return " ".join(said) or None


def own_task(me):
    """The task the caller's terminal works on (its shepherdr.task label), or None."""
    labels = ((hc("get", me) if me else None) or {}).get("labels") or {}
    return labels.get("shepherdr.task") or None


def mine(me, name, t):
    """None when the caller may wait on terminal t (its hc get), else why not. feedback 551e2f25ac, dmalis/shepherdr#544:
    a reviewer or helper its own task started, whatever its name (<key>-design) and whoever its parent was (a reviewer
    that outlived the worker this one replaced): its labels say a helper's role and the caller's task. Its own child
    started under a helper's name counts too, as before; a terminal labelled for another task never does."""
    from .agents import HELPER_ROLES
    labels = (t or {}).get("labels") or {}
    task = own_task(me)
    helper = labels.get("shepherdr.role") in HELPER_ROLES
    if labels.get("shepherdr.task") and labels["shepherdr.task"] != task:
        return f"{name} isn't yours (another task's): wait-for is for the reviewer or helper your task started."
    if helper and task and labels.get("shepherdr.task") == task:
        return None
    if t.get("parent") == me and (helper or HELPER.fullmatch(name)):
        return None
    if not helper and not HELPER.fullmatch(name):
        return f"{name} is no reviewer or helper: wait-for is for the reviewer or helper your task started."
    return f"{name} isn't yours (another agent started it): wait-for is for the reviewer or helper you started."


def refusal(name):
    """Why the caller (its HC_TERMINAL_ID) may not wait on name with wait-for, or None when it may. wait-for's own
    check, and the guard's (`shepherdr-task _may-wait`, #584): it names wait-for only to a caller that may run it."""
    me, t = os.environ.get("HC_TERMINAL_ID"), hc("get", name) if name else None
    if me and t:
        return mine(me, name, t)
    if ((t or {}).get("labels") or {}).get("shepherdr.task"):
        # final check: with no terminal of its own the caller has no task, so none of a task's helpers is its
        return f"{name} is a task's reviewer or helper: wait for it from that task's own terminal."
    if not HELPER.fullmatch(name or ""):
        return ("wait-for is for a reviewer or helper your task started (<your task's key, lower case>-review or "
                "-helper, or any other its task's labels say).")
    return None


def cmd_wait_for(args):
    timeout, start = max(1, int(args.timeout)), time.monotonic()
    from .ask_wait import ASK_ID, cmd_wait_for_ask
    if ASK_ID.fullmatch(args.name or ""):  # its own typed ask's id: queued, delivered, then its answer (ask_wait.py)
        return cmd_wait_for_ask(args, timeout)
    from .task_wait import KEY, cmd_wait_for_task
    if KEY.fullmatch(args.name or "") and not HELPER.fullmatch(args.name):  # another task's key: until it lands (10d part 6)
        return cmd_wait_for_task(args, timeout)

    def ended(signum, _frame):
        raise Ended(signum)

    def stops(handler):
        for s in STOPS:
            signal.signal(getattr(signal, s), handler)
    before = {s: signal.getsignal(getattr(signal, s)) for s in STOPS}
    stops(ended)   # from its first hc call on: a stop during the lookup says so too (#562)
    try:
        why = refusal(args.name)
        if why:
            raise Fail(why)
        # #562: a run in the background shows this, never an empty output that reads as "it returned"
        say(f"wait-for: waiting until {args.name}'s turn ends, at most {timeout} s. This is not its answer: wait-for says "
            "why when it returns.")
        got = wait_for(args.name, timeout)
        print(json.dumps(got), flush=True)
        stops(signal.SIG_IGN)   # its answer is out: its last line too
        say(line(args.name, got, timeout, time.monotonic() - start))
        return WHY[got["why"]]
    except Ended as e:
        stops(signal.SIG_IGN)
        say(f"wait-for: ended from outside ({signal.Signals(e.signum).name}) after {round(time.monotonic() - start)} s, "
            f"before {args.name}'s turn ended: it may still be working, so wait for it again (in the foreground, with "
            f"a time limit past {timeout} s).")
        return 128 + e.signum
    finally:
        for s, handler in before.items():   # every line is out: a stop now ends it as it would have
            if handler is not None:
                signal.signal(getattr(signal, s), handler)
