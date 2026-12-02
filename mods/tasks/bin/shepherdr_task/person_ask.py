"""Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756; docs/specs/needs-you.md,
"As built: the Assistant's own asks").

A CLI's question tool (Claude Code's AskUserQuestion) holds the Assistant's turn until the person answers: meanwhile its
tasks' questions wait unseen. This is Shepherdr's own card instead, which holds nothing:

- `shepherdr-task alert "<question>" --ask [--choice "<recommended>" --choice ...] [--body "<why>"]`: the space's
  Assistant asks. The question is kept on its space's task list (`person_asks`), its card shows under Needs you
  (web/shared/attention.ts, `ask:<id>`), and the command returns at once. Asked again with the same words (or
  `--ask <id>`), it is the same card with the new words. `alert --ask <id> --settled` withdraws it. A Ready task's
  Accept stays on that task's own card: this card only takes words, so a card read before a change can never merge
  another task.
- `shepherdr-task ask-answer <id> --text=<the answer>`: the person's answer, from Shepherdr's app or their own shell,
  never from an agent's terminal (cli.main refuses one before it goes anywhere). `--rev` binds it to the card as it
  showed: a question asked again since is refused, to be read again. It is saved on the ask first, untold, and only
  then goes to the space's running Assistant as one typed news line, `<shepherdr-news event="answer" ask="<id>">`,
  through classic's hold (sent while the Assistant rests, held while it works). With none running, or the hold
  failing, it stays untold and the scheduler's news pass sends it once one runs (tell_pass); meanwhile its card says
  so.
- Switched off (plugin `person-asks` in plugins_off) nothing new is asked: the Assistant is told to use its question tool.
  One already asked stays open (answered from its card, or withdrawn with --settled) until it is closed.

Nothing here reads a screen, answers an agent's own prompt or types into an agent: the answer goes by herdr-core's own
send to an Assistant that rests (AGENTS.md "Nothing that risks a ban")."""

import os
import re
import secrets

from .durable import SaveError
from .base import Fail, now, plugin_off
from .output import say
from .store import Busy, open_store

KEY = "person_asks"   # the space's task list's field: every ask of its Assistant's, the open ones and those just closed
PLUGIN = "person-asks"   # Settings › Plugins (service/next.ts PLUGINS): off, nothing new is asked this way
AGENT_REFUSED = ("Only the person answers their questions, from Shepherdr's app or their own shell, never from an "
                 "agent's terminal. Nothing was answered.")
OFF = ("Shepherdr's question cards are off (Settings › Plugins), so nothing was asked: ask with your question tool "
       "instead (Claude Code: AskUserQuestion), or end your message with one full question. A question you already "
       "asked on a card stays open until the person answers it there or you withdraw it (--settled).")
Q_MAX = 300
WHY_MAX = 600
ANSWER_MAX = 2000
KEEP_MS = 24 * 3600 * 1000   # an answered or withdrawn ask stays this long (a page that still shows it reads why it went)
LOCK_WAIT = 5   # as asks.py: a busy list fails loudly, never hangs the agent


def words(x):
    return " ".join(str(x or "").split())


def is_open(x):
    return not x.get("answered") and not x.get("withdrawn")


def asks_of(s):
    xs = s.data.get(KEY)
    return xs if isinstance(xs, list) else []


def prune(s, at):
    """Drops the closed asks older than KEEP_MS (the list's own field, saved with the next change)."""
    xs = asks_of(s)
    keep = [x for x in xs if isinstance(x, dict) and (is_open(x) or untold(x) or at - closed_at(x) < KEEP_MS)]
    if len(keep) != len(xs):
        s.data[KEY] = keep
        s.dirty = True


def closed_at(x):
    return (x.get("answered") or {}).get("at") or x.get("withdrawn") or 0


def untold(x):
    """An answer saved whose delivery to an Assistant isn't confirmed yet (deliver). Kept past KEEP_MS: pruned only
    once told."""
    a = x.get("answered") if isinstance(x, dict) else None
    return isinstance(a, dict) and a.get("told") is False


def rev_of(x):
    """The card's revision: asked again at, else asked at (what the page shows and sends back with --rev)."""
    return x.get("asked_again") or x.get("at") or 0


def space_of(me):
    return me.get("shepherdr.space") or me.get("shepherdr.coordinator.space") or None


def caller():
    from .asks import caller as labels
    return labels()


def assistant_of(x):
    """Where its answer goes: the space's Assistant running now, or None (it stays untold). Keyed to the space, never
    to the terminal that asked: one that has ended gets nothing."""
    from .launch import coordinator_in
    return coordinator_in(x.get("space"))


def mark_of(x):
    """The held message's mark for this answer's current try (held_marks: held, sent or lost). Made from the answer
    itself, so a list whose save was lost after the hold finds the same message, never holds it twice."""
    a = x["answered"]
    return f"person-ask:{x['id']}:{a.get('at')}:{a.get('tries') or 0}"


def deliver(x):
    """The one claim on an untold answer's delivery, by ask-answer and the news pass alike, each under the list's write
    lock: confirmed (its held message went to an Assistant): told now. On its way (held): nothing, never twice. Lost
    (its Assistant ended before it went, or it waited too long) or never held: held for the space's Assistant running
    now, as a new try. A try is known by its mark, never by the list's word alone: one held by a pass whose list save
    failed after it is found on its way (or sent) by its mark, so it is never held twice. -> (changed, the address it
    was held for now or None)."""
    if not untold(x):
        return False, None
    a = x["answered"]
    changed = False
    try:
        from .held_marks import state
        while True:
            st = state([mark_of(x)]).get(mark_of(x))
            if st == "sent":
                a["told"] = now()
                a.pop("queued", None)
                a.pop("retrying", None)
                return True, None
            if st == "held":
                if not isinstance(a.get("queued"), dict):   # held by a try whose save was lost: on its way, as it is
                    a["queued"] = {"at": now()}
                    a.pop("retrying", None)
                    changed = True
                return changed, None
            if not a.get("queued"):
                break
            # held once and lost: a new try, for whichever Assistant runs there now (its mark looked at first: a try
            # whose save was lost may hold it already)
            a["tries"] = (a.get("tries") or 0) + 1
            a.pop("queued")
            changed = True
        to = assistant_of(x)
        if not to:
            changed = changed or "retrying" in a
            a.pop("retrying", None)   # none runs there: kept until one does, as its card says
            return changed, None
        from .news import hold
        hold(to, answer_line(x, a.get("text") or "", a.get("how") or "words"), how="news", mark=mark_of(x))
        a["queued"] = {"to": to, "at": now()}
        a.pop("retrying", None)
        return True, to
    except Exception:  # noqa: BLE001: kept untold, the next pass tries again; its card says so, never "stopped"
        changed = changed or not a.get("retrying")
        a["retrying"] = a.get("retrying") or now()
        return changed, None


def tell_pass(s):
    """news.news_pass, for each list it reads with a write lock: each untold answer delivered (deliver), the new ones
    held for their space's running Assistant (news_pass's held_pass right after sends them)."""
    for x in asks_of(s):
        if deliver(x)[0]:
            s.dirty = True


def any_untold(d):
    """news_pass's read of a list's raw data: whether it has an answer to tell (it then opens the list to write)."""
    xs = d.get(KEY) if isinstance(d, dict) else None
    return isinstance(xs, list) and any(untold(x) for x in xs)


def esc(text):
    from .asks import esc as e
    return e(text)


def answer_line(x, text, how="words"):
    body = f"The person answered your question “{esc(x.get('q') or '')}”: {esc(text)}"
    return f'<shepherdr-news event="answer" ask="{esc(x["id"])}">{body}</shepherdr-news>'


def cmd_ask_person(args):
    """alert --ask: the space's Assistant asks the person, without holding its turn."""
    ask_id = words(getattr(args, "ask", None) or "")
    if getattr(args, "task", None) or getattr(args, "wait", None):
        raise Fail("--ask is your own question to the person; --task hands up a task's wait: use one or the other. "
                   "Nothing was asked.")
    me = caller()
    if me.get("shepherdr.role") != "coordinator":
        raise Fail("Only a space's Assistant asks the person this way: a task's worker asks its Assistant with "
                   "shepherdr-task ask, and alert --task hands a task's wait up to the person. Nothing was asked.")
    settled = getattr(args, "settled", False)
    # off stops only new asks: one already asked stays a card until it is answered or withdrawn (--settled)
    if plugin_off(PLUGIN) and not settled:
        raise Fail(OFF)
    space = space_of(me)
    if not space:
        raise Fail("herdr-core didn't say which space this Assistant is in, so nothing was asked: run it again.")
    if settled:
        return withdraw(args, ask_id, space)
    q, why = words(args.title), words(getattr(args, "body", None))
    if not q:
        raise Fail('Say the question: shepherdr-task alert "Ship the dark theme first?" --ask --choice "Yes, dark first" '
                   '--choice "Both at once" (your recommendation first; the choices are optional)')
    if len(q) > Q_MAX:
        raise Fail(f"Keep the question to one line, at most {Q_MAX} characters: the why goes in --body.")
    if len(why) > WHY_MAX:
        raise Fail(f"Keep --body to a line or two, at most {WHY_MAX} characters.")
    from .hand_up import choices_of
    choices = choices_of(getattr(args, "choice", None))
    at = now()
    try:
        with open_store(args, wait=LOCK_WAIT) as s:
            prune(s, at)
            # dmalis/shepherdr#775: a task this card names, by its title or its key, is told as its review was recorded
            from . import review_slots
            said = " ".join([q, why, *choices]).casefold()
            for t in s.data.get("tasks") or []:
                title = words(t.get("title")).casefold()
                named = (len(title) >= 4 and title in said) or re.search(rf"\b{re.escape(s.ref(t).casefold())}\b", said)
                if t.get("state") in ("running", "ready", "merging") and named:
                    wrong = review_slots.told_wrong(t, s.name(t), [q, why], choices)
                    if wrong:
                        raise Fail(wrong.replace("Nothing was sent.", "Nothing was asked."))
            xs = asks_of(s)
            mine = [x for x in xs if isinstance(x, dict) and is_open(x) and x.get("space") == space]
            if ask_id:
                x = next((x for x in mine if x.get("id") == ask_id), None)
                if not x:
                    raise Fail(f"Ask {ask_id} isn't open in this space (answered, withdrawn or never asked): nothing was "
                               "asked. Leave out the id to ask a new question.")
            else:
                x = next((x for x in mine if words(x.get("q")).casefold() == q.casefold()), None)
            again = x is not None
            if not x:
                x = {"id": secrets.token_hex(6), "at": at}
                xs.append(x)
                s.data[KEY] = xs
            x.update({"q": q, "space": space, "by": os.environ.get("HC_TERMINAL_ID") or x.get("by")})
            x.pop("accept", None)   # a card from before: its Accept is the task's own card's now
            for k, v in (("why", why), ("choices", choices)):
                if v:
                    x[k] = v
                else:
                    x.pop(k, None)
            if again:
                # a new revision, always later than the one a page shows (two asks in one millisecond stay two)
                x["asked_again"] = max(at, rev_of(x) + 1)
            s.dirty = True
    except Busy:
        raise Fail("Not saved: busy, try again. The task list was busy, so nothing was asked. Run the same command again.")
    say(args, {"ask": x["id"], "again": again, "q": q, **({"choices": choices} if choices else {})},
        (f'Asked again (ask {x["id"]}): the same card under Needs you has the new words.' if again else
         f'Asked the person (ask {x["id"]}): its card shows under Needs you.') +
        f' This returns now: carry on with your tasks. Their answer comes as a <shepherdr-news event="answer" '
        f'ask="{x["id"]}"> line; withdraw it with shepherdr-task alert --ask {x["id"]} --settled.')


def withdraw(args, ask_id, space):
    if not ask_id:
        raise Fail("Name the ask you withdraw: shepherdr-task alert --ask <its id> --settled. Nothing was withdrawn.")
    try:
        with open_store(args, wait=LOCK_WAIT) as s:
            x = next((x for x in asks_of(s) if isinstance(x, dict) and x.get("id") == ask_id and x.get("space") == space), None)
            if not x:
                raise Fail(f"Ask {ask_id} isn't in this space: nothing was withdrawn.")
            if not is_open(x):
                say(args, {"ask": ask_id, "withdrawn": False}, f"Ask {ask_id} is closed already: its card is gone.")
                return
            x["withdrawn"] = now()
            prune(s, x["withdrawn"])
            s.dirty = True
    except Busy:
        raise Fail("Not saved: busy, try again. The task list was busy, so nothing was withdrawn. Run the same command again.")
    say(args, {"ask": ask_id, "withdrawn": True}, f"Ask {ask_id} withdrawn: its card is gone from Needs you.")


def cmd_ask_answer(args):
    """The person answers one of the Assistant's asks, in words. A Ready task's Accept is never here: it stays on the
    task's own card, so a card read before a change can never merge another task."""
    from .feedback_page import in_agent_terminal
    if in_agent_terminal():   # cli.main refuses one first, before --detach or --on: this is the command's own check
        raise Fail(AGENT_REFUSED)
    ask_id = words(args.ask_id)
    given = getattr(args, "text_opt", None)
    text = words(given if given is not None else getattr(args, "text", None))
    if not text:
        raise Fail("Give the answer's words. Nothing was answered.")
    if len(text) > ANSWER_MAX:
        raise Fail(f"Keep the answer under {ANSWER_MAX} characters. Nothing was answered.")
    rev = getattr(args, "rev", None)

    def find(s):
        return next((y for y in asks_of(s) if isinstance(y, dict) and y.get("id") == ask_id), None)

    at = now()
    try:
        with open_store(args, wait=LOCK_WAIT) as s:
            x = find(s)
            if not x:
                raise Fail("That question isn't here any more: nothing was answered.")
            if not is_open(x):
                raise Fail("That question was " + ("answered" if x.get("answered") else "withdrawn") + " already: "
                           "nothing was sent again.")
            if rev is not None and rev != rev_of(x):
                raise Fail("That card changed since you saw it: it was asked again with new words. Read it again. "
                           "Nothing was answered.")
            # saved pending, keyed to its space, before anything is held: a list that fails to save leaves nothing
            # held, so the same answer again is never held twice; a crash after this leaves it for the news pass
            x["answered"] = {"at": at, "text": text, "how": "words", "told": False}
            prune(s, at)
            s.dirty = True
    except Busy:
        raise Fail("Not saved: busy, try again. The task list was busy, so nothing was answered. Run the same command again.")
    to, retrying = None, False
    try:
        with open_store(args, wait=LOCK_WAIT) as s:
            y = find(s)
            if y:
                changed, to = deliver(y)
                retrying = untold(y) and bool(y["answered"].get("retrying"))
                s.dirty = s.dirty or changed
    except (Exception, SaveError):  # noqa: BLE001: saved already; a try held here is known by its mark, so the news
        retrying = True    # pass never holds it twice (deliver), and it hands over one not held yet
    told = False
    if to:
        from .news import held_pass
        held_pass({}, only={to})   # sent now if the Assistant rests, else once its turn ends (never typed into a turn)
        try:
            with open_store(args, wait=LOCK_WAIT) as s:
                y = find(s)
                if y and deliver(y)[0]:
                    s.dirty = True
                told = bool(y) and not untold(y)
        except (Exception, SaveError):  # noqa: BLE001: the news pass confirms it
            pass
    say(args, {"ask": ask_id, "how": "words", "answer": text, "to": to, "told": told, "retrying": retrying},
        "Answered: its Assistant has it." if told else
        "Answered: Shepherdr gives it to its Assistant as soon as its turn ends." if to else
        "Answered: not delivered yet, Shepherdr is retrying. It stays on the question meanwhile." if retrying else
        "Answered: kept on the question, and sent to that space's Assistant when it runs again.")
