"""Needs: what a task's agent says about itself (its status line) and what it needs the person for (alert)."""

import argparse
import contextlib
import copy
import json
import os
import re
import secrets
import sys

from .agents import detail, fit, LINE_MAX, live_agents, STATUSES
from .base import Fail, now, own_core_check, run, STORE
from .launch import caller_labels
from .output import minutes, say, view
from .store import Busy, open_store, queue_progress, TaskState
from . import kept_writes
from .kept_writes import Missed, turn_wait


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
        if t["state"] not in (TaskState.RUNNING, TaskState.READY):
            raise Fail(f"{s.name(t)} isn't being worked on ({STATUSES.get(t['state'], t['state'])}); nothing to report.")
        t["progress"] = dict(progress)
        s.dirty = True
        return t

    queued = False
    from . import owner
    try:
        if owner.client():
            # layer 5b: read here without the lock (the view with its new line); the owner saves it, checking again
            with open_store(args, write=False) as s:
                t = put(s)
            from .task_changes import Change
            from .task_store import change
            change(s.ref(t), Change("progress", progress=progress), wait=STATUS_WAIT)
        else:
            # #1130: a status line never waits minutes behind a busy list
            with open_store(args, wait=STATUS_WAIT) as s:
                t = put(s)
    except Busy:
        # #1490: nor is it dropped: kept aside, the list's next holder puts it on its task (Store.take_progress())
        with open_store(args, write=False) as s:
            t = put(s)
            queue_progress(s.path, t["id"], progress)
        queued = True
    # layer 5: its agents read from herdr-core (hc ls, seconds on a busy core) only now, the list let go: read under its
    # lock, every status line held the list past ask's wait (the holder found live, 2026-12-03)
    v = view(s, t, [detail(k) for k in live_agents(s.key(t))])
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
    # Feedback a73edcb2bc: a review round only once the status says the work is done (landing.WORK_DONE)
    nxt = next_words(s, t, done=args.done) if t.get("state") == "running" else None
    if nxt:
        note += f" {nxt}"
    # layer 10d part 6 (Feedback af6bebb92f): a branch that conflicts with its base, said while it works, not at ready
    from .heads_up import status_words
    clash = status_words(s, t)
    if clash:
        note += f" {clash}"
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
    if getattr(args, "setting", None):
        raise Fail("--setting asks the developer to change a project setting on your own question card: add --ask. "
                   "Nothing was sent.")
    if getattr(args, "clear", None) is not None:
        return clear_alert(args)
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
    # layer 5: a kept alert runs again with its id (kept_writes), so it is one alert, never two
    alert_id = getattr(args, "alert_id", None) or secrets.token_hex(4)
    handed, fresh, named, kept, lead, covered = [], [], [], [], None, []
    if refs:
        try:
            handed, fresh, named, kept, lead, covered = hand_up_mark(args, refs, alert_id, title, body, choices)
        except Missed as e:
            e.pins.setdefault("alert_id", alert_id)
            raise
        ref = named[0]
        if handed and not fresh:
            _record_hand_up(lead, title, body, choices, labels, covered)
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
    from . import need_rows
    if need_rows.on():
        # layer 7 (docs/specs/layers/7-alerts-then-the-outbox.md): a durable row, its words whole, beside every other
        # alert; never a label two writers share. The switch moves the writer: no label is written beside it.
        try:
            # a kept alert's row is keyed by its id (kept_writes): raised again after its save, it is the same row
            row = need_rows.raise_need({"source": "alert", "why": title, "body": body if refs else alert["body"],
                                        "terminal": me, "role": labels.get("shepherdr.role"),
                                        **({"id": f"alert:{alert_id}"} if getattr(args, "alert_id", None) else {}),
                                        **{k: alert[k] for k in ("task", "about", "tasks", "waits") if k in alert}})
        except Missed as e:
            e.pins.setdefault("alert_id", alert_id)
            raise
        alert = {**alert, "id": row["id"], "at": row["at"]}
    else:
        r = run(["hc", "label", me, f"{ALERT}={json.dumps(alert, ensure_ascii=False, separators=(',', ':'))}"])
        if r.returncode != 0 and not handed:
            raise Fail((r.stderr or r.stdout).strip() or "hc label failed")
    if handed:
        _record_hand_up(lead, title, body, choices, labels, covered)
        say(args, {**alert, "handed_up": handed},
            f"Handed up: {', '.join(named)} needs the person now (one card, one alert). Its other news stays quiet.")
    else:
        say(args, alert, "Alert sent." if refs or ref or labels.get("shepherdr.role") != "coordinator" else
            "Kept in the bell (an alert about no task never buzzes: name its task with --task to hand it up).")


def _record_hand_up(lead, title, body, choices, labels, covered=()):
    """Layer 10d part 4: the card recorded with the sends (settlement.record_hand_up), covering its tasks' questions
    (part 5). A store that can't take it never stops the hand-up: said on stderr, the card stands as before."""
    from . import durable, settlement
    try:
        settlement.record_hand_up(lead, title, body, choices, labels, covered)
    except (Exception, durable.SaveError) as e:  # noqa: BLE001
        print(f"The hand-up wasn't recorded in the message store ({str(e)[:200]}); its card stands.", file=sys.stderr)


def _hand_up_refused(lead):
    """Layer 10d part 4, the review's first blocker: a hand-up asked again by another space's Assistant than the one
    that handed it up is refused before its card changes (settlement.hand_up_refusal). A store that can't be read
    refuses nothing (the record's own write says so after)."""
    from . import durable, settlement
    try:
        return settlement.hand_up_refusal(lead, caller_labels())
    except (Exception, durable.SaveError):  # noqa: BLE001
        return None


def _close_hand_up(lead):
    """Layer 10d part 4: the question's record closed in the store first (settlement.take_back_hand_up), by who takes
    it back, so a refusal or a write that didn't save stops the take-back before its card is touched: Fail, nothing
    changed, and the same command again finishes both (the review's two blockers)."""
    from . import durable, outbox, settlement
    from .caller import DEVELOPER, caller
    labels = caller_labels()
    try:
        # the card, from the service: no agent's terminal (no labels) and 5b's caller, the kernel's evidence, says
        # the developer; an Assistant's own terminal is always that Assistant
        person = not labels and caller() == DEVELOPER
    except Exception:  # noqa: BLE001: can't be told: never the developer
        person = False
    try:
        settlement.take_back_hand_up(lead, labels, by_person=person)
    except outbox.Refused as e:
        raise Fail(f"Not taken back: {e} Its card stays up.") from None
    except (Exception, durable.SaveError) as e:  # noqa: BLE001
        raise Fail(f"Not taken back: the message store didn't save it ({str(e)[:200]}). Nothing was changed: run the "
                   "same command again.") from None


def clear_refusal(rest):
    """An agent's `alert --clear <id>` of a held command's row (prompt:…, a machine's prefix allowed): may_settle's
    words, else None. Read from the id alone, for a clear that goes where the row can't be read first."""
    from .protocol_gen import Need
    from .settlement import clear_refused
    ids = [rest[i + 1] for i, a in enumerate(rest[:-1]) if a == "--clear"] + [a[8:] for a in rest if a.startswith("--clear=")]
    return clear_refused({"source": Need.PROMPT}, True) if any(i.rpartition("/")[2].startswith(f"{Need.PROMPT}:") for i in ids) else None


def clear_alert(args):
    """--clear <id>: the alert with that id is over. Its row closed (kept, with how), and, from the agent's terminal
    that set it as a label (the switch off), that label taken off: a row written while the switch was on still
    clears after it is turned off."""
    from . import need_rows
    rid = str(args.clear or "").strip()
    if not rid:
        raise Fail("Name the alert to clear by its id: shepherdr-task alert --clear <id> (alert --json says its id).")
    was = next((r for r in need_rows.open_needs() if r["id"] == rid), None)
    from .protocol_gen import Need
    if was and was.get("source") == Need.PROMPT:
        # layer 11b: a command the guard held is the developer's alone to settle (Needs' may_settle, row 1)
        from .feedback_page import in_agent_terminal
        from .settlement import clear_refused
        no = clear_refused(was, in_agent_terminal())
        if no:
            raise Fail(f"{no} Nothing was cleared.")
    # its card's I ran it: the developer ran the held command themselves, so it is answered, not left
    ran = bool(getattr(args, "ran", False))
    row = need_rows.clear_need(rid, "answered", "You ran it yourself.") if ran else need_rows.clear_need(rid, "cleared")
    me, label = os.environ.get("HC_TERMINAL_ID"), False
    if me:
        try:
            held = json.loads(caller_labels().get(ALERT) or "null")
        except ValueError:
            held = None
        if isinstance(held, dict) and held.get("id") == rid:
            label = run(["hc", "label", me, f"{ALERT}="]).returncode == 0
    if row or label:
        say(args, {"cleared": True, "id": rid}, f"Cleared: \"{row['why'] if row else held.get('title')}\".")
    else:
        say(args, {"cleared": False, "id": rid}, "Nothing to clear: no open alert here has that id.")


BUSY = "Not saved: busy, try again. The task list is busy right now, so nothing was changed. Try again in a moment."


def task_lists():
    """Every task list here whose folder is still there, read without their locks: what is written is read again in
    its own list's lock."""
    from . import store
    return [d for d in filter(store.is_task_list, map(store.read_list, store.store_files())) if os.path.isdir(d["folder"])]


def holders(q):
    """Every task, {ref: folder}, whose own record holds the question q (its lead) unsettled, on every task list. A
    task's own record is what says it holds a question, so a list kept elsewhere that missed it (a busy retry, a save
    that failed, a record from before lists were kept) never leaves it holding the question after a take-back."""
    from . import hand_up
    return {f"{d.get('prefix')}-{x['id']}": d["folder"] for d in task_lists() for x in hand_up.holding(d["tasks"], q)}


def lead_home(q):
    """The question q's home, (ref, folder), on every task list: the task that keeps it taken back (hand_up.py), else
    the one whose own wait is its lead, answered or not. Its list's lock is the question's: a hand-up and a take-back
    meet there, and a hand-up finds it answered there. None: neither (its lead moved on before it was taken back)."""
    return next(((f"{d.get('prefix')}-{t['id']}", d["folder"]) for d in task_lists() for t in d["tasks"]
                 if q in (t.get("taken_back") or ()) or (t.get("wait") or {}).get("id") == q), None)


def in_list(s, folder, ref):
    """ref's list in its lock: s itself when ref is in s's list (its lock is held here already, and a second open would
    wait on it), else its own."""
    return contextlib.nullcontext(s) if folder == s.loc["folder"] else open_store(argparse.Namespace(folder=folder, id=ref), wait=STATUS_WAIT)


def hand_up_mark(args, refs, alert_id, title, body, choices):
    """--task: each named task's open wait handed up as one question (hand_up.py). Every task is found and its wait
    read first, so a name that fits nothing fails before anything is written, and the question's lead is the same
    whatever order its tasks were named in. Then, in its lead's lock, each is written inside its own list's lock (read
    again there: a wait over by then is left out), and the lead's record lists them (one whose list was busy is left
    off, unless it was there already): a take-back, in that same lock, reads who holds the question before them or
    after, never between. A question taken back meanwhile, or whose lead can't be found or moved on: busy, nothing
    written (asked again with a new wait, it is a question of its own). Returns (the waits handed up, the waits not
    handed up before, the tasks' refs, the refs of the tasks whose wait it holds now, the question's lead, and
    [(ref, task, wait)] for each wait handed up now: the questions its record covers, 10d part 5)."""
    from . import hand_up, landing, overrides, review_slots
    wait, seen, where, handed, fresh, missed, kept, covered = getattr(args, "wait", None), [], {}, [], [], [], [], []
    for one in refs:
        with open_store(argparse.Namespace(folder=args.folder, id=one), write=False) as s:
            where[s.ref(t := s.find(one))] = s.loc["folder"]
            # dmalis/shepherdr#775: a card tells its review as recorded, or isn't sent
            if wrong := review_slots.told_wrong(t, s.ref(t), [title, body], choices):
                raise Fail(wrong)
            # One ask for a setting change: a settings request open for the same change is the one card
            if twice := overrides.one_card(s, t, [title, body, *choices], "Nothing was handed up."):
                raise Fail(twice)
            # a landing decision its settings leave to its Assistant is never the developer's question
            if theirs := landing.alert_refused(t, s.ref(t), wait):
                raise Fail(theirs)
            seen += [w for w in [hand_up.handable(t, wait)] if w]
    if not seen:
        return [], [], list(where), [], None, []
    if not (home := lead_home(lead := hand_up.lead_of(seen))):
        raise Fail(BUSY)
    if no := _hand_up_refused(lead):
        raise Fail(no)
    try:
        # layer 5: the question's own list waits its turn (kept_writes.turn_wait); the others, read while it is held, a
        # moment each
        with open_store(argparse.Namespace(folder=home[1], id=home[0]), wait=turn_wait()) as s:
            h = (x := s.find(home[0])).get("wait") or {}
            if lead in (x.get("taken_back") or ()) or h.get("id") != lead or (h.get("up") or {}).get("settled"):
                raise Fail(BUSY)   # taken back or moved on meanwhile: refused, never kept (asked again, it is new)
            had = {**holders(lead), **((h.get("up") or {}).get("tasks") or {})}   # its tasks so far, also one its list missed
            for one, folder in where.items():
                try:
                    with in_list(s, folder, one) as o:
                        got, new = hand_up.mark([x := o.find(one)], alert_id, title, body, choices, wait=wait, lead=lead, where={**had, **where})
                        if got:
                            handed, fresh, kept, o.dirty = handed + got, fresh + new, kept + [one], True
                            covered += [(o.ref(x), copy.deepcopy(x), w) for w in got]
                except Busy:
                    missed.append(one)
            if (h.get("up") or {}).get("lead") == lead:
                h["up"]["tasks"], s.dirty = {r: f for r, f in {**had, **where}.items() if r in had or r not in missed}, True
    except Busy:
        missed = list(where)
    # layer 5: an agent's is kept (kept_writes.run) with the waits it saw pinned, so done again it is the same question
    # on the same waits, never a wait that replaced one meanwhile; those handed up already are asked again (a retry)
    pins = {} if wait else {"wait": sorted(w["id"] for w in seen)}
    if missed and handed and not kept_writes.keeping():
        print(f"{', '.join(missed)}: its task list was busy, so this question doesn't hold it. Hand it up again for it.", file=sys.stderr)
    elif missed:
        raise Missed(BUSY, pins=pins)
    return handed, fresh, list(where), kept, lead, covered


def _questions(args, refs):
    """The question each of refs holds now (its hand-up's lead, else its open wait), read without a lock."""
    from . import hand_up
    qs = set()
    for r in refs:
        try:
            with open_store(argparse.Namespace(folder=args.folder, id=r), write=False) as s:
                t = s.find(r)
        except Fail:
            continue
        q = ((hand_up.up_of(t, None, settled=True) or {}).get("lead")) or (t.get("wait") or {}).get("id")
        if q:
            qs.add(q)
    return qs


def hand_up_settle(args, refs):
    """--task … --settled [--wait <id>]: the hand-up taken back; the wait is Shepherdr's again (hand_up.py). With
    --wait only that question (named by its lead or a wait's own id; without, the one on the task's open wait): a newer
    one on the task stays handed up. A task the question was never handed up on, by its own record or any other task's,
    is left alone: no wait is marked that wasn't handed up. It is taken back in its lead's lock: there the question is
    first kept taken back on the lead's task (saved at once, never removed: a hand-up of it again is refused, whatever
    its lead's wait is by then), then every task whose own record holds it (holders) and every task its lead's record
    lists is taken back in its own list's lock: the other lists first, the named task after them, the lead last. A busy
    list on the way stops before the named task and the lead, so its card keeps its Retry (landing-answer.tsx); asked
    again, it finishes the tasks still open. A question whose lead moved on before: in the named task's lock, kept
    taken back there. Says the tasks taken back, and each question with its own."""
    from . import hand_up
    wait, done, asked, at = getattr(args, "wait", None), [], {}, refs[0]
    try:
        for at in refs:
            with open_store(argparse.Namespace(folder=args.folder, id=at), write=False) as s:
                mine, up = {s.ref(t := s.find(at)): s.loc["folder"]}, hand_up.up_of(t, hand_up.waits_of(wait), settled=True)
            q = (up or {}).get("lead") or (t.get("wait") or {}).get("id")
            if not up and (q not in (hand_up.waits_of(wait) or {q}) or not (holders(q) or q in (t.get("taken_back") or ()))):   # no question on it: left alone
                continue
            if q not in asked:
                _close_hand_up(q)   # the store first: refused or not saved, nothing below is written
            home, asked[q] = lead_home(q) or next(iter(mine.items())), asked.get(q, [])   # none: the named task's list
            with open_store(argparse.Namespace(folder=home[1], id=home[0]), wait=turn_wait()) as s:
                if q not in (lead := s.find(home[0])).setdefault("taken_back", []):
                    lead["taken_back"].append(q)
                    s.save()
                group = {**((hand_up.up_of(lead, {q}, settled=True) or {}).get("tasks") or {}), **holders(q), **mine, home[0]: home[1]}
                for r, f in sorted(((r, f) for r, f in group.items() if f == home[1] or os.path.isdir(f)),
                                   key=lambda m: (m[1] == home[1], m[0] == home[0], m[0] in mine)):
                    at = r
                    with in_list(s, f, r) as o:
                        if hand_up.settle([x for x in o.data["tasks"] if o.ref(x) == r], wait=q):
                            done, asked[q], o.dirty = done + [r], asked[q] + [r], True
    except Busy:
        # dmalis/shepherdr#599: only this task's change is refused; the ones before it are saved. Layer 5: an agent's is
        # kept, its questions pinned as they are now, so done again it takes back these, never one asked meanwhile
        pins = {"wait": sorted(_questions(args, refs))} if not wait and kept_writes.keeping() else {}
        raise Missed(pins=pins, words=f"Not saved: busy, try again. {at}'s task list is busy right now, so {at} wasn't taken back"
                   + (f"; {', '.join(done)} {'was' if len(done) == 1 else 'were'} taken back already" if done else "")
                   + ". Try again in a moment.")
    say(args, {"settled": done, "questions": asked}, f"Taken back: {', '.join(done)}." if done else
        f"Taken back already: {', '.join(refs)}." if asked else f"Nothing handed up on {', '.join(refs)}.")
