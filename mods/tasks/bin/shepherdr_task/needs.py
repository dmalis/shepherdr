"""Needs: what a task's agent says about itself (its status line) and what it needs the person for (alert)."""

import argparse
import json
import os
import re
import secrets
import sys

from .agents import detail, fit, LINE_MAX, live_agents, STATUSES
from .base import Fail, now, own_core_check, run, STORE
from .launch import caller_labels
from .output import minutes, say, view
from .store import Busy, open_store, queue_progress, read_list, store_files


def parse_left(text):
    """Time left as an agent writes it: 5m, 90s, 1h, 1h30m, 2 (minutes); in ms."""
    t = str(text).strip().lower().replace(" ", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        return int(float(t) * 60000)
    parts = re.findall(r"(\d+(?:\.\d+)?)(h|hr|hrs|hours?|m|min|mins|minutes?|s|sec|secs|seconds?)", t)
    if not parts or "".join(a + b for a, b in parts) != t:
        raise Fail(f"--left takes a time like 5m, 90s or 1h30m, not \"{text}\".")
    return int(sum(float(n) * {"h": 3600000, "m": 60000, "s": 1000}[u[0]] for n, u in parts))


STATUS_WAIT = 5


def cmd_status(args):
    """A task agent says what it's doing, how far along it is and the time left, at the start, at
    each natural step and at least every 5 minutes (as Shepherdr's `shepherdr status`). Herdr guesses nothing: it shows
    what the agent said and counts the minutes down while it works."""
    own_core_check()
    text = " ".join(str(args.text or "").split())
    if not text:
        raise Fail("Say what you're doing: shepherdr-task status <id> \"Fixing the two failing tests\" --done 40 --left 5m")
    if args.done is not None and not 0 <= args.done <= 100:
        raise Fail("--done is a percent of the whole task, 0 to 100, never a count of steps.")
    left = parse_left(args.left) if args.left else None
    shown = fit(text)
    # set: when it was said ("at" moves on while it waits, for the minutes left).
    said = now()
    progress = {"text": shown, "at": said, "set": said, **({"done": args.done} if args.done is not None else {}),
                **({"left": left} if left is not None else {})}

    def put(s):
        t = s.find(args.id)
        if t["state"] not in ("running", "ready"):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}); nothing to report.")
        t["progress"] = dict(progress)
        s.dirty = True
        return t, view(s, t, [detail(k) for k in live_agents(s.key(t))])

    queued = False
    try:
        # #1130: a status line never waits minutes behind a busy list
        with open_store(args, wait=STATUS_WAIT) as s:
            t, v = put(s)
    except Busy:
        # #1490: nor is it dropped: kept aside, the list's next holder puts it on its task (Store.take_progress())
        with open_store(args, write=False) as s:
            t, v = put(s)
            queue_progress(s.path, t["id"], progress)
        queued = True
    note = f" Cut to {LINE_MAX} characters: \"{shown}\". Keep it shorter next time." if shown != text else ""
    if queued:
        # dmalis/shepherdr#474: said as kept, never as busy, so it is never run again by hand
        note += " Kept: it shows on the task once the task list is free, within a minute. Nothing to rerun."
    # Every status gives the time left, a rough guess beats none (SHEP-13): one without it asks for it.
    if left is None:
        note += " Add --left with your best guess of the time left (like 20m) to every status."
    # dmalis/shepherdr#730, asked once: the next step said up front when it is a review round or a landing decision,
    # read after the list is let go (git only, nothing written)
    from .landing import next_words
    nxt = next_words(s, t) if t.get("state") == "running" else None
    if nxt:
        note += f" {nxt}"
    say(args, {**v, "cut": shown != text, **({"queued": True} if queued else {}), **({"next": nxt} if nxt else {})},
        f"{s.name(t)}: {shown}"
        + (f" · {args.done}%" if args.done is not None else "")
        + (f" · ~{minutes(round(left / 60000))} left" if left is not None else "") + "." + note)


ALERT = "shepherdr.alert"


def cmd_alert(args):
    """An agent tells the person something that can't wait (as Shepherdr's `shepherdr alert`): a
    toast and a sound in every Herdr window. Never asks permission. A task's agent (or an alert
    --task names) always reaches the person; any other stays in the bell (dmalis/shepherdr "Needs
    you 6b"). It sets the core label shepherdr.alert on the caller's own terminal, which every Herdr
    client sees at once, here or on another machine; Herdr shows each new one once (inbox.js).
    --task hands the task's open wait up to the person (hand_up.py): written on its wait record,
    so its card, its count and its one alert last as long as the wait does."""
    if getattr(args, "ask", None) is not None:
        from .person_ask import cmd_ask_person  # dmalis/shepherdr#756: the Assistant's own question card
        return cmd_ask_person(args)
    refs = [str(r).strip() for r in (args.task or []) if str(r or "").strip()]
    choices = getattr(args, "choice", None) or []
    from . import machine_alert   # dmalis/shepherdr#783: from no agent's terminal (a timer), the machine's own alert
    machine = machine_alert.wanted(args, refs, choices)
    if machine and getattr(args, "settled", False) and " ".join(str(args.title or "").split()):
        return machine_alert.settle(args, " ".join(str(args.title or "").split()))
    if (getattr(args, "wait", None) or choices or getattr(args, "settled", False)) and not refs:
        raise Fail("Name the task it's about: shepherdr-task alert \"<the ask>\" --task <task> [--choice \"<an answer>\"]")
    if getattr(args, "settled", False):
        return hand_up_settle(args, refs)
    title, body = " ".join(str(args.title or "").split()), " ".join(str(args.body or "").split())
    if not title:
        raise Fail("Say what can't wait: shepherdr-task alert \"Deploy is down\" --body \"Checks fail on main since 12:40\"")
    from .alert_words import refusal, label_body   # dmalis/shepherdr#598: refused before anything is sent, never cut
    no = refusal(title, body, choices, refs)
    if no:
        raise Fail(no)
    if machine:
        return machine_alert.raise_alert(args, title, body)
    me = os.environ.get("HC_TERMINAL_ID")
    if not me:
        raise Fail("Run it from an agent's own terminal (there's no HC_TERMINAL_ID here).")
    labels = caller_labels()
    ref = None
    alert_id = secrets.token_hex(4)
    handed, fresh, named, kept = [], [], [], []
    if refs:
        handed, fresh, named, kept = hand_up_mark(args, refs, alert_id, title, body, choices)
        ref = named[0]
        if handed and not fresh:
            # asked again (a retry): its card has the new words, and nothing new reaches the person or the bell
            say(args, {"sent": False, "again": True, "handed_up": handed}, f"Already handed up: {', '.join(named)}. Its card says it in these words now.")
            return
        if not handed:
            # late: the wait it answers is over (the task moved on, or asks something new): nothing to hand up
            say(args, {"sent": False, "late": True, "task": ref},
                f"Not sent: that wait on {ref} is over (it moved on or asks something new). Look at it again: "
                f"shepherdr-task show {ref}.")
            return
    elif labels.get("shepherdr.task"):
        # Its own task: "<slug>#<n>" -> HERD-44, from that list's prefix.
        slug, _, n = labels["shepherdr.task"].rpartition("#")
        try:
            with open(os.path.join(STORE, f"{slug}.json")) as f:
                pre = json.load(f).get("prefix")
        except (OSError, ValueError):
            pre = None
        ref = f"{pre}-{n}" if pre else None
    # The label holds what a toast shows (inbox.js cuts it again to fit).
    # dmalis/shepherdr#598: a shortened label names a task whose card keeps all of it (one whose wait was handed up)
    alert = {"id": alert_id, "at": now(), "title": title, "body": label_body(body, kept[0] if kept else None),
             **({"task": ref} if ref else {}), **({"about": True} if refs else {}),
             # a hand-up: its waits say it (their one action and alert), so the service lets this label go quiet
             **({"tasks": named} if len(named) > 1 else {}), **({"waits": handed} if handed else {})}
    r = run(["hc", "label", me, f"{ALERT}={json.dumps(alert, ensure_ascii=False, separators=(',', ':'))}"])
    if r.returncode != 0 and not handed:
        raise Fail((r.stderr or r.stdout).strip() or "hc label failed")
    if handed:
        say(args, {**alert, "handed_up": handed},
            f"Handed up: {', '.join(named)} needs the person now (one card, one alert). Its other news stays quiet.")
    else:
        say(args, alert, "Alert sent." if refs or ref or labels.get("shepherdr.role") != "coordinator" else
            "Kept in the bell (an alert about no task never buzzes: name its task with --task to hand it up).")


def hand_up_mark(args, refs, alert_id, title, body, choices):
    """--task: each named task's open wait handed up as one question (hand_up.py). Every task is found and its wait
    read first, so a name that fits nothing fails before anything is written, and the question's lead is the same
    whatever order its tasks were named in. Then each is written inside its list's lock (read again there: a wait over
    by then is left out). Returns (the waits handed up, the waits not handed up before, the tasks' refs, the refs of
    the tasks whose wait it holds now)."""
    from . import hand_up
    wait = getattr(args, "wait", None)
    seen, named = [], []
    for one in refs:
        try:
            with open_store(argparse.Namespace(folder=args.folder, id=one), write=False, wait=STATUS_WAIT) as s:
                t = s.find(one)
                named.append(s.ref(t))
                from . import review_slots  # dmalis/shepherdr#775: a card tells its review as recorded, or isn't sent
                wrong = review_slots.told_wrong(t, s.ref(t), [title, body], choices)
                if wrong:
                    raise Fail(wrong)
                w = hand_up.handable(t, wait)
                if w:
                    seen.append(w)
        except Busy:
            raise Fail("Not saved: busy, try again. The task list is busy right now, so nothing was changed. Try again in a moment.")
    if not seen:
        return [], [], named, []
    lead = hand_up.lead_of(seen)
    handed, fresh, missed, kept = [], [], [], []
    for one, ref in zip(refs, named):
        try:
            with open_store(argparse.Namespace(folder=args.folder, id=one), wait=STATUS_WAIT) as s:
                got, new = hand_up.mark([s.find(one)], alert_id, title, body, choices, wait=wait, lead=lead)
                if got:
                    handed += got
                    fresh += new
                    kept.append(ref)
                    s.dirty = True
        except Busy:
            missed.append(ref)
    if missed and handed:
        print(f"{', '.join(missed)}: its task list was busy, so this question doesn't hold it. Hand it up again for it.", file=sys.stderr)
    elif missed:
        raise Fail("Not saved: busy, try again. The task list is busy right now, so nothing was changed. Try again in a moment.")
    return handed, fresh, named, kept


def hand_up_settle(args, refs):
    """--task … --settled [--wait <id>]: the hand-up taken back; the wait is Shepherdr's again (hand_up.py). With
    --wait only that wait: a newer question on the task stays handed up. #883's follow-up: with --wait, also every task
    whose own record holds that question (hand_up.holding), in the named task's list and in any other (alert without
    --folder hands up across lists), each in its list's lock: one question is taken back whole, never only on the
    tasks a caller read off a screen (Needs you lists a task under its own prompt instead)."""
    from . import hand_up
    wait, done, named = getattr(args, "wait", None), [], []
    # the other lists holding it, read first; each is read again in its lock (one settled already holds nothing then).
    # Every other task first, the question's own wait (its lead) last: a list busy on the way leaves its card up, with
    # its Retry (landing-answer.tsx), never a question taken back only behind another task's prompt. The last pass
    # opens only a list a fresh read still finds holding it: one already done is never locked again
    lists, own = {p: d["folder"] for p, d in ((p, read_list(p)) for p in (store_files() if wait else [])) if d and hand_up.holding(d.get("tasks") or [], wait)}, hand_up.waits_of(wait) or set()
    for one, folder, first, p in [(None, f, True, p) for p, f in lists.items()] + [(r, args.folder, False, None) for r in refs] + [(None, f, False, p) for p, f in lists.items()]:
        if p and not first and not hand_up.holding((read_list(p) or {}).get("tasks") or [], wait):
            continue
        try:
            with open_store(argparse.Namespace(folder=folder, id=one), wait=STATUS_WAIT) as s:
                t = s.find(one) if one else None
                named += [s.ref(t)] if t else []
                for x in [*([t] if t else []), *hand_up.holding(s.data.get("tasks") or [], wait)]:
                    if not (first and x["wait"]["id"] in own) and s.ref(x) not in done and hand_up.settle([x], wait=wait):
                        done.append(s.ref(x))
                        s.dirty = True
        except Busy:
            # dmalis/shepherdr#599: only this task's change is refused; the ones before it are saved
            raise Fail(f"Not saved: busy, try again. {one or 'Another'}'s task list is busy right now, so {one or 'a task there'} wasn't taken back"
                       + (f"; {', '.join(done)} {'was' if len(done) == 1 else 'were'} taken back already" if done else "")
                       + ". Try again in a moment.")
    say(args, {"settled": done}, f"Taken back: {', '.join(done)}." if done else f"Nothing handed up on {', '.join(named)}.")
