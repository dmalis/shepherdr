"""Typed asks and answers between a task's worker and its Assistant (Stalls 2d; the design: docs/specs/typed-asks.md).

- `shepherdr-task ask <task> "<question>" [--choice "<an answer>"]...`: the worker's question, with an id. It opens the
  task's reply wait at once under that id (wait_record.open_typed), and its Assistant's `waiting` news carries the id
  and `ask="typed"`.
- `shepherdr-task answer <task> --wait <id> "<the answer>"` | `--settled`: the Assistant's answer to that exact reply wait
  (a typed ask's, or one Shepherdr inferred from a quiet worker). It settles the wait, quiet (wait_record.
  settle_answered), and the worker gets the answer as typed news, `<shepherdr-answer task="…" wait="…">`, through classic's
  hold: sent while its agent rests, held while it works, kept for the task's next agent when none runs.

Nothing here reads a screen or a chat, and nothing types but herdr-core's own send to an agent that rests (AGENTS.md
"Nothing that risks a ban")."""

import secrets

from .base import Fail, now, own_core_check
from .output import say
from .store import Busy, open_store
from .kept_writes import Missed, turn_wait
from . import wait_record
from .wait_record import WAITS_ON_WORDS
from .wait_words import LIMIT  # #1144: the time limit a wait-for command needs

ASK_MAX = 300
# #833 (Feedback 60): a decision's context (its numbers, each option's cost) beside the one-line question, which stays
# the card's title. Its lines are kept on the ask; its Assistant's waiting line has them joined by " / " (one tag).
CONTEXT_MAX = 1500

# The Assistant's settings-note row (assistant_settings.rows), as asking.py's is, so upstream's templates stay as they
# are. It never sends a message of its own (asking.not_alone): a running Assistant learns the command from the waiting
# line itself (news.news_line's hint), its next start from this row.
KEY, LABEL = "answers", "Answering a task's wait"
TEXT = ("a task's waiting news with needs=\"reply\" carries its wait's id (wait=\"…\"). Answer it with `shepherdr-task answer "
        "<task> --wait <id> \"<the answer>\"`, which its worker gets as typed news, or `--settled` when nothing more is "
        "needed; `<hc no-reply/>` alone leaves the wait open: past its deadline it shows as late, still yours to settle. One with "
        "ask=\"typed\" is the worker's own question (shepherdr-task ask): always answer it. Only the person can decide it: "
        "hand it up as before, then answer the wait with their words.")
NOTICE = f"New in Shepherdr: {LABEL}: {TEXT}"


def row():
    """assistant_settings.rows' line: (key, label, text, value, parts). No setting sets it."""
    return (KEY, LABEL, TEXT, "on", [])


def for_running(changed, k):
    """settings_pass, the whole block: this row only to a chat whose agent runs now (asking.for_running's rule)."""
    if not changed or not any(r.get("key") == KEY for r in changed):
        return changed
    from .urgent import running
    return changed if running(k) else ([r for r in changed if r.get("key") != KEY] or None)


def not_alone(changed, k):
    """settings_pass, the rows that changed: this row never sends a message of its own (asking.not_alone's rule)."""
    if not changed or not any(r.get("key") == KEY for r in changed):
        return changed
    from .urgent import running
    rest = [r for r in changed if r.get("key") != KEY]
    return changed if rest and running(k) else rest


def hint(ref, wait):
    """The waiting line's own words for its Assistant (news.news_line): how to answer it, typed."""
    return f' · Answer with shepherdr-task answer {ref} --wait {wait} "<the answer>", or --settled'


def _choices(raw):
    from .hand_up import choices_of
    return choices_of(raw)


def esc(text):
    """One tag end to end (the chat hides it whole): no < or > inside."""
    return str(text).replace("<", "‹").replace(">", "›")


def attr(text):
    return str(text).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def answer_line(ref, wait, text=None):
    """The worker's typed news for an answer: its words, or (text None) a typed ask settled without one."""
    if text is None:
        return (f'<shepherdr-answer task="{attr(ref)}" wait="{attr(wait)}" settled="1">Your Assistant settled this without an '
                f"answer: carry on as you judge best, or ask again with shepherdr-task ask.</shepherdr-answer>")
    return f'<shepherdr-answer task="{attr(ref)}" wait="{attr(wait)}">{esc(text)}</shepherdr-answer>'


def caller():
    """The calling terminal's labels, from one look-up: {} when no terminal of herdr-core's calls (the person's own
    shell). A terminal it can't look up is refused rather than taken for the person's (who asks or answers is by its
    labels)."""
    import os
    from .base import hc_json
    me = os.environ.get("HC_TERMINAL_ID")
    if not me:
        return {}
    k = hc_json("get", me)
    if not k:
        raise Fail("herdr-core didn't say which terminal this is, so nothing was done: run the same command again.")
    return k.get("labels") or {}


def held_back(x):
    """Stalls 2d: a held <shepherdr-answer> whose task the person stopped waits until they carry it on (their Stop: "the
    next message to it carries on", and an answer is no message of theirs). Read from its task list on disk. So does a
    notice about a task (its for_task, dmalis/shepherdr#730: a reviewer's done): held until they carry it on. A review
    wake waits too while its task holds the person's Stop on a Ready task (reviewers.STOP_HOLD, dmalis/shepherdr#741)."""
    key = x.get("for_task") or (x.get("task") if str(x.get("text") or "").startswith("<shepherdr-answer") else None)
    if not key:
        return False
    import os
    from .store import read_list, store_files
    slug, _, tid = str(key).rpartition("#")
    for p in store_files():
        if os.path.basename(p)[:-5] == slug:
            t = next((t for t in (read_list(p) or {}).get("tasks") or [] if str(t.get("id")) == tid), None)
            from .reviewers import STOP_HOLD, WAKE_MARK
            return bool(t and (t.get("stopped_by") == "you"
                               or t.get(STOP_HOLD) and str(x.get("mark") or "").startswith(WAKE_MARK)))
    return False


def worker_of(s, t):
    """The address of the task's own worker that runs now (its latest agent, else its newest running terminal that is
    no reviewer or helper), else None."""
    from .agent_state import workers
    live = [k for k in workers(s, t) if (k.get("labels") or {}).get("shepherdr.role") not in ("reviewer", "helper")]
    last = ((t.get("agents") or [{}])[-1] or {}).get("address")
    mine = [k for k in live if k.get("address") == last]
    return (mine or live or [{}])[-1].get("address")


def rounds_words(s, t):
    """"Review rounds as Shepherdr counts them: 1 of 1 used, none left", or None while Review is off."""
    from .review_ledger import rounds_used
    from .settings import review_limits
    try:
        on, allowed = review_limits(s, t)
    except Exception:  # noqa: BLE001: a count it can't read is never told
        return None
    if not on:
        return None
    used = rounds_used(t)
    left = max(0, allowed - used)
    return (f"Review rounds as Shepherdr counts them: {used} of {allowed} used, "
            + ("none left" if not left else f"{left} left"))


def cmd_ask(args):
    """A task's worker asks its Assistant, typed: the question and its wait id are kept on the task, its wait opens at
    once, and the answer comes back as a <shepherdr-answer> line with the same id."""
    own_core_check()
    q = " ".join(str(args.question or "").split())
    if not q:
        raise Fail("Say the question: shepherdr-task ask <task> \"Rename the flag or keep it?\" --choice Rename --choice Keep (the choices are optional)")
    if len(q) > ASK_MAX:
        # #833 (Feedback 60): the length it got and how much to cut, and where the detail goes
        raise Fail(f"Your question has {len(q)} characters; a question is one line, at most {ASK_MAX}: cut {len(q) - ASK_MAX} "
                   f"or more, and put the detail (numbers, each option's cost) in --context \"…\" (at most {CONTEXT_MAX} "
                   f"characters), which your Assistant reads under it. Nothing was asked.")
    context = "\n".join(" ".join(ln.split()) for ln in str(getattr(args, "context", None) or "").strip().splitlines()).strip()
    if len(context) > CONTEXT_MAX:
        raise Fail(f"--context is at most {CONTEXT_MAX} characters, and this one has {len(context)}: cut "
                   f"{len(context) - CONTEXT_MAX} or more. Nothing was asked.")
    # layer 5: a kept ask runs again with the wait id it was told (kept_writes), so it is asked once
    ask = {"id": getattr(args, "ask_id", None) or secrets.token_hex(8), "q": q,
           "choices": _choices(getattr(args, "choice", None)), "at": now()}
    if not ask["choices"]:
        ask.pop("choices")
    if context:
        ask["context"] = context
    # dmalis/shepherdr#1121: what the worker waits for, typed: Shepherdr re-checks it and answers this ask once it holds
    until = None
    if getattr(args, "until", None):
        try:
            until = wait_record.parse_until(args.until, by="worker")
        except ValueError as e:
            raise Fail(f"{e}. Nothing was asked.")
    me = caller()
    asked = False
    try:
        with open_store(args, wait=turn_wait()) as s:
            from .settings import settings_for
            t = s.find(args.id)
            name, ref = s.name(t), s.ref(t)
            asked = ask["id"] in ((t.get("ask") or {}).get("id"), ((t.get("ask") or {}).get("prev") or {}).get("id"))
            if me.get("shepherdr.task") != s.key(t):
                raise Fail(f"Ask only for your own task, from its worker's terminal: this one doesn't work on {name}.")
            if me.get("shepherdr.role") in ("reviewer", "helper", "coordinator"):
                raise Fail("Only a task's worker asks this way: a reviewer puts its question in its findings, a helper "
                           "tells its worker, and an Assistant answers with shepherdr-task answer.")
            from .who_decides import ask_from_ready  # dmalis/shepherdr#551: after ready too, when the Assistant decides
            ask_from_ready(s, t)
            if t["state"] != "running":
                if not asked:   # a kept ask asked already (below) is said asked, whatever its task does by now
                    raise Fail(f"{name} isn't being worked on now ({t['state']}): nothing was asked.")
            had = None
            if asked:
                # a kept ask done again after its save (kept_writes: a crash before its record was let go): asked
                # already, never twice
                ask = dict(t["ask"] if (t.get("ask") or {}).get("id") == ask["id"] else t["ask"]["prev"])
            else:
                from . import review_slots  # dmalis/shepherdr#775: a review is told to the Assistant as recorded
                wrong = review_slots.told_wrong(t, name, [q], ask.get("choices") or [])
                if wrong:
                    raise Fail(wrong.replace("Nothing was sent.", "Nothing was asked."))
                told = review_slots.ask_words(t) if review_slots.REVIEW.search(q) else None
                # layer 8 (#832): the rounds as ready counts them, so the Assistant never promises one that isn't there
                left = rounds_words(s, t) if review_slots.REVIEW.search(q) or "round" in q.casefold() else None
                told = "; ".join(x for x in (told, left) if x) or None
                if told:
                    ask["q"] = f"{q} ({told})"
                had = wait_record.open_ask(t)
                if had:
                    from . import ask_closed  # dmalis/shepherdr#639: its Assistant hears the old question closed
                    from .agents import written_since
                    # dmalis/shepherdr#1174: a reply already in its worker's chat answered it (its Assistant's) or
                    # moved it on (anyone else's), as the news pass would find; never closed as unanswered
                    who = None if had.get("hidden") or wait_record.standing(had, t) else \
                        written_since(t, wait_record.shown_since(had), wait=had["id"], who=True)
                    if who:
                        ask_closed.written(t, had, who, ask["at"])
                        # its worker hears "closed without an answer" only when it did (a notice of it, kept)
                        had = had if any(n.get("id") == had["id"] for n in t.get("ask_closed") or []) else None
                    else:
                        # an answer to it by its id goes to the newer one only when that asks exactly the same
                        same = wait_record.same_ask(had, ask)
                        ask_closed.closed(t, had, "replaced", ask["at"], **({"by": ask["id"]} if same else {}))
                wait_record.new_ask(t, ask)
                wait_record.open_typed(t, ask, settings=lambda: settings_for(s, t.get("space")))
                if until:
                    wait_record.waits_on(t["wait"], wait_record.UNTIL_KINDS[until["kind"]], q, ask["at"], until=until)
                s.dirty = True
    except Busy:
        # layer 5: past its turn; an agent's is kept (kept_writes.run) and asked under this same wait id
        raise Missed("Not saved: busy, try again. The task list was busy, so nothing was asked. Run the same command "
                     "again.", pins={"ask_id": ask["id"]}, view={"wait": ask["id"], "task": args.id},
                     kept=f'{args.id}: kept your question (wait {ask["id"]}): the task list was busy for over a minute, '
                          "so it is asked as soon as the list frees, on its own and only once. Nothing to rerun. End "
                          f'your turn now: its answer comes as a <shepherdr-answer wait="{ask["id"]}"> message.')
    # layer 7's outbox (its switch on): the question recorded as a message, after its save; one this can't record now,
    # the news pass records before it tells it (ask_wait.record_ask)
    try:
        from .ask_outbox import record
        record(ask["id"])
    except Exception as e:  # the ask is saved and goes either way
        from .ask_wait import say as tell
        tell(f"Its record in the message store waits for the next pass ({e}).")
    # dmalis/shepherdr#639: the question it replaces closed unanswered: its worker hears it here, at once
    replaced = f' It replaces your open question (wait {had["id"]}), which closed without an answer.' if had else ""
    say(args, {"ask": ask, "wait": ask["id"], "task": ref, **({"replaced": had["id"]} if had else {})},
        f'{name}: asked your Assistant (wait {ask["id"]}): queued, it goes once your Assistant can take it '
        f'(`shepherdr-task wait-for {ask["id"]}` in the foreground says when, and returns the answer; {LIMIT}).{replaced} '
        f'End your turn now: its '
        f'answer comes as a <shepherdr-answer wait="{ask["id"]}"> message.')


def cmd_answer(args):
    """The Assistant answers a task's reply wait by its id: the words go to its worker as typed news, or --settled
    says nothing more is needed. Either way the wait is settled, quiet, and never handed up after."""
    # dmalis/shepherdr#730: a hold's why keeps its lines (its card's heading is the first); other words are one line
    from .landing import answer_words
    text = answer_words(args.text, getattr(args, "land", None)) if args.text else ""
    settled = bool(getattr(args, "settled", False))
    follow = getattr(args, "follow_up", None)   # dmalis/shepherdr#558: a must-fix moved to a follow-up issue
    # dmalis/shepherdr#580: the decision and its answer in one command, the answer first
    more, final = bool(getattr(args, "review_more", False)), getattr(args, "final_check", None)
    if not args.wait:
        raise Fail("Name the wait you answer: shepherdr-task answer <task> --wait <its id> \"<the answer>\" (or --settled).")
    land = getattr(args, "land", None)   # dmalis/shepherdr#730: the decision about a landing (landing.py)
    if sum((follow is not None, more, final is not None, land is not None)) > 1:
        raise Fail("Give one decision: --review-more, --follow-up, --final-check or --land, with your words. Nothing was "
                   "answered.")
    if final is not None and final not in ("on", "off"):
        raise Fail(f"--final-check is on or off, not {final!r}. Nothing was answered.")
    decided = follow is not None or more or final is not None or land is not None
    if decided and settled:
        raise Fail(f"--{'follow-up' if follow is not None else 'review-more' if more else 'land' if land else 'final-check'} is an answer of "
                   "its own: give it alone or with your words, not with --settled.")
    # Tasks grouped by who's up: whose step it waits on now, with words saying what (wait_record.waits_on)
    on = getattr(args, "waits_on", None)
    # dmalis/shepherdr#1121: what it waits for, typed, which Shepherdr re-checks and wakes its worker on
    until = None
    if getattr(args, "until", None):
        try:
            until = wait_record.parse_until(args.until, by="assistant")
        except ValueError as e:
            raise Fail(f"{e}. Nothing was answered.")
        whose = wait_record.UNTIL_KINDS[until["kind"]]
        if on is not None and on != whose:
            raise Fail(f"--until {until['kind']}:… waits on {whose}, not {on}: give --waits-on {whose} or leave it out. "
                       "Nothing was answered.")
        on = whose
        text = text or wait_record.until_words(until)
    if on is not None and (decided or not text):
        raise Fail(f"--waits-on {on} goes alone, with words saying what it waits on: answer <task> --wait <id> "
                   f"--waits-on {on} \"<what>\". Nothing was answered.")
    if on is None and bool(text) == settled and not decided:
        raise Fail("Give the answer's words, or --settled when nothing more is needed (not both).")
    # dmalis/shepherdr#1174: a parked wait (--waits-on, with or without --settled) is settled, and its worker is sent
    # nothing: its words say whose step it waits on and what, kept on the wait. Sent to its worker, they made it answer
    # back, a new wait each time, and `--until task:<key>`'s "task <key> done" read as if that task were done. Its
    # worker rests until the condition holds (wait_until wakes it) or someone writes to it. Turned down: sending words
    # that ask it to stay quiet, which an agent still answers.
    parked = on is not None
    settled = settled or parked
    me = caller()
    try:
        with open_store(args, wait=turn_wait()) as s:
            t = s.find(args.id)
            name, ref, key = s.name(t), s.ref(t), s.key(t)
            # dmalis/shepherdr#1174: an answer that raced its task's newer wait asking the same question answers that one
            raced = wait_record.successor(t, args.wait) if t.get("state") == "running" and not decided else None
            if raced:
                carried, args.wait = args.wait, raced["id"]
            else:
                carried = None
            # a task's own agents (any task's worker, reviewer or helper) never answer: the Assistant does, or the person
            if me.get("shepherdr.role") != "coordinator" and (me.get("shepherdr.task") or me.get("shepherdr.role") in ("reviewer", "helper")):
                raise Fail(f"Only {name}'s Assistant answers its waits: ask yours with shepherdr-task ask instead.")
            # #883's follow-up: a landing answer again (a retry, or a stale card) is judged by the choice saved on this
            # wait, before whether it could take a new one (Ready, stopped): the same is a success that sends and
            # decides nothing again, another is refused naming the one saved
            from .landing import answered_again
            if answered_again(args, t, name):
                return
            hidden = wait_record.open_ask(t)
            # feedback 5e26511521: a crash or a usage limit (not the person's Stop) leaves its typed ask answerable: the
            # answer is kept for the task's next agent
            crashed = t.get("stopped_by") not in (None, "you") and hidden and hidden["id"] == args.wait
            # dmalis/shepherdr#882: a Ready task's open decision request for its commit and base is still answered
            from .landing import ready_answerable
            deciding = land is not None and ready_answerable(s, t, args.wait)
            # "One wait, one since": a Ready task's open wait (failing checks, a conflict) is open, late and its
            # Assistant's as wait_record keeps it, so --settled by its id closes it: never told "over" while it pings
            ow = wait_record.open_wait(t)
            from .store import TaskState
            ready_open = settled and t.get("state") == TaskState.READY and bool(ow) and ow["id"] == args.wait
            if (t.get("state") != "running" and not deciding and not ready_open) or t.get("stopped_by") and not crashed:
                raise Fail(f"{name} isn't being worked on now ({'stopped' if t.get('stopped_by') else t.get('state')}): "
                           f"its wait is over, nothing sent.")
            w = wait_record.open_wait(t)
            a = t.get("ask") if isinstance(t.get("ask"), dict) else None
            from .landing import answer_refused
            from . import settlement
            settling = settlement.on()
            # dmalis/shepherdr#730: whose, and how; with settlement on, whose is may_settle's, asked by settle below
            no = answer_refused(s, t, a, args, land is None, person=not settling)
            if no:
                raise Fail(no)
            at = now()
            how = "settled" if settled else "answered"
            # dmalis/shepherdr#591: saved with the answer, and on its held entry: only what this save commits goes
            token = secrets.token_hex(8)
            on_hidden = bool(hidden and hidden["id"] == args.wait and (not w or w["id"] != args.wait))
            if not on_hidden:
                if not w or w["id"] != args.wait:
                    raise Fail(f"That wait on {name} is over or was replaced: nothing sent. shepherdr-task show {ref} says "
                               f"what it waits on now.")
                # "One wait, one since": failing checks or a conflict takes --settled (the Assistant has it in hand:
                # quiet, never late); words for it go nowhere, so they are refused
                if w.get("kind") != "reply" and not (settled and w.get("kind") == "attention"):
                    fix = "shepherdr-task fix" if w.get("kind") == "attention" else "a restart (shepherdr-task resume)"
                    raise Fail(f"{name} doesn't wait on a reply but on {w.get('kind')}: nothing sent. That takes {fix}.")
                if wait_record.answered(w) and on is not None:
                    # an answered wait may still say whose step it waits on now: recorded, nothing sent again
                    wait_record.waits_on(w, on, text, until=until)
                    s.dirty = True
                    say(args, {"wait": args.wait, "waits_on": on, "sent": False},
                        f"{name}: wait {args.wait} now waits on {WAITS_ON_WORDS[on]}. It was answered already: "
                        "nothing was sent again.")
                    return
                if wait_record.answered(w):
                    raise Fail(f"That wait on {name} is answered already: nothing sent again.")
            if settling:
                # layer 10c: whether the caller may settle it, from the store's copy as it stands, before the answer
                # does anything (its decision kept, its words staged); settle decides again below, last
                from .vision_hold import by_person
                person = by_person(args)
                settlement.check(s, t, args.wait, me, person)
                said = ("Land: " + str(land) if land is not None else "Follow-up" if follow is not None else
                        "Review more" if more else f"Final check: {final}" if final is not None else "")
                said = " ".join(x for x in (said, text) if x)
            notice, want = None, (None, None)
            # dmalis/shepherdr#617: the decision (a round's grant, or the cap's hand-up; Final check the person's) is
            # checked and kept before the wait is answered: a refusal leaves it open and answerable
            if more or final is not None:
                from .answer_first import decide
                said, notice, want = decide(s, t, more, final, me, args.wait, text)
                text = f"{text} {said}".strip()
            if land is not None:
                # dmalis/shepherdr#730: kept bound to its commit and base before the wait is answered (a refusal
                # leaves it open and answerable)
                from .landing import answer as land_answer
                from .vision_hold import by_person   # the person: their card or shell, never an agent's terminal
                text = land_answer(s, t, args.wait, land, text,
                                   "assistant" if me.get("shepherdr.role") == "coordinator" else
                                   "person" if by_person(args) else "agent")
            if on_hidden and on is not None:
                raise Fail(f"Wait {args.wait} on {name} is a question another wait covers now: --waits-on says whose "
                           "step the task's own wait is. Nothing was answered.")
            if on_hidden:
                # feedback 5e26511521: its worker's typed ask, open while another wait (a conflict, failing checks)
                # holds the task's wait record: answered by its own id, that other wait left as it is
                if follow is not None:
                    from .review_decide import follow_up
                    text = follow_up(s, t, follow, text, "assistant" if me.get("shepherdr.role") == "coordinator" else "person")
                hidden["outcome"] = {"how": how, "at": at, "token": token}
                hidden.pop("hidden", None)
                typed = True
            else:
                if follow is not None:
                    # dmalis/shepherdr#558: the deciding side moves the must-fix to a follow-up: ready takes this commit
                    from .review_decide import follow_up
                    text = follow_up(s, t, follow, text, "assistant" if me.get("shepherdr.role") == "coordinator" else "person")
                wait_record.settle_answered(w, how, at, token)
                if on is not None:
                    wait_record.waits_on(w, on, text, at, until=until)
                typed = bool(a and a.get("id") == w["id"] and w.get("typed"))
            if typed and not a.get("outcome"):
                a["outcome"] = {"how": how, "at": at, "token": token}
            line = answer_line(ref, args.wait, None if settled else text) if (typed or not settled) and not parked else None
            if line and not settled:
                from .whole_words import keep   # dmalis/shepherdr#598: the task keeps the words its worker gets, whole
                keep(t, "answer", text, "assistant" if me.get("shepherdr.role") == "coordinator" else "person", args.wait, at)
            to = kept = None
            if line:
                # a crash or a usage limit: never sent to the stopped agent, kept for the one the person starts
                to = None if crashed else worker_of(s, t)
                # handed to classic's hold before the list is saved (R1), keyed to the task: sent below or by the next
                # round while its agent rests, and kept for the task's next agent if this one ends first (take_kept)
                addr = to or (None if crashed else ((t.get("agents") or [{}])[-1] or {}).get("address")) or f"task:{key}"
                from .news import held_messages
                from .answer_first import stage
                with held_messages() as held:
                    # dmalis/shepherdr#580: one held entry, so one message that goes or waits whole: the answer, then
                    # what waited for this wait (review-more's or edit's notice) and its own decision's notice. It goes
                    # only once this save holds its token (answer_first.unsaved); a rerun after a crash before the save
                    # (R2), the same words or others, holds one entry, the one it saves (dmalis/shepherdr#591)
                    stage(held, addr, key, args.wait, line, notice, token)
                kept = not to
            s.dirty = True
            worker = None if crashed or line else worker_of(s, t)
            by = f"assistant:{t.get('space') or ''}" if me.get("shepherdr.role") == "coordinator" else "developer"
            if settling:
                # layer 10c: settle decides, last, once every check above passed: asking may_settle in its own
                # transaction on the store's copy. A refusal leaves today's record unsaved and its staged words unsent
                # (answer_first: they go only once this save holds their token); the same command again after a
                # failed save of this list is settle's first result, and finishes it
                settlement.answer(s, t, args.wait, how, said, me, person)
    except Busy:
        # layer 5: past its turn; an agent's is kept (kept_writes.run): run again, a wait answered already is said so
        raise Missed("Not saved: busy, try again. The task list was busy, so nothing was answered. Run the same command "
                     "again.", view={"wait": args.wait, "task": args.id},
                     kept=f"{args.id}: kept your answer to wait {args.wait}: the task list was busy for over a minute, so "
                          "it is saved and sent as soon as the list frees, on its own and only once. Nothing to rerun.")
    from .answer_first import read_back
    read_back(lambda: open_store(args, wait=turn_wait()), args.id, want)
    # layer 9b: settle computes beside this path (safe-delivery on), every difference logged; with settlement on
    # (layer 10c) settle decided above, so there is nothing to shadow
    if not settling:
        from .settle_shadow import answered as shadow
        shadow(ref, args.wait, how, None if settled else text, by)
    # layer 9d: its Assistant answered by the ask's id, so its question reached it (evidence 3, cited: outbox.confirm);
    # the person's own answer from their shell is no evidence the Assistant had it
    if me.get("shepherdr.role") == "coordinator":
        from .ask_outbox import cited
        cited(ref, args.wait)
    over = (f" Wait {carried} was replaced by this one, which asks the same: the answer went to it." if carried else "")
    if parked:
        resumes = (f"its worker is woken once {wait_record.until_words(until)}" if until else
                   "a message to its worker, or an answer with words, resumes it")
        say(args, {"wait": args.wait, "how": how, "waits_on": on, "sent": False, **({"carried": carried} if carried else {})},
            f"{name}: wait {args.wait} now waits on {WAITS_ON_WORDS[on]}: settled and quiet, and nothing was sent to its "
            f"agent ({resumes}).{over}")
        return
    if not line:
        if worker:  # dmalis/shepherdr#580: what waited for this wait (review-more's notice) goes now
            from .news import held_pass
            held_pass({}, only={worker})
        say(args, {"wait": args.wait, "how": how, "sent": False, **({"carried": carried} if carried else {})},
            f"{name}: wait {args.wait} settled. It stays with Shepherdr, quiet, until its agent moves on; nothing was sent.{over}")
        return
    if kept:
        say(args, {"wait": args.wait, "how": how, "kept": True},
            f"{name}: wait {args.wait} {how}. No agent runs for it now: the answer is kept for its next one.")
        return
    from .news import held_pass, held_messages
    report = {}
    held_pass(report, only={to})
    with held_messages() as held:
        waiting = any(str(x.get("text") or "").startswith(line) for x in held.get(to) or [])
    say(args, {"wait": args.wait, "how": how, "to": to, "sent": not waiting, **({"held": True} if waiting else {}),
               **({"carried": carried} if carried else {})},
        f"{name}: wait {args.wait} {how}; " + ("held for its agent until its turn ends." if waiting else "sent to its agent.") + over)
