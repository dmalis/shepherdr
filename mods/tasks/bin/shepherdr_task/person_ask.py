"""Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756; fork/specs/needs-you.md,
"As built: the Assistant's own asks").

A CLI's question tool (Claude Code's AskUserQuestion) holds the Assistant's turn until the person answers: meanwhile its
tasks' questions wait unseen. This is Shepherdr's own card instead, which holds nothing:

- `shepherdr-task alert "<question>" --ask [--choice "<recommended>" --choice ...] [--body "<why>"] [--accept <task>]`:
  the space's Assistant asks. The question is kept on its space's task list (`person_asks`), its card shows under Needs
  you (web/shared/attention.ts, `ask:<id>`), and the command returns at once. Asked again with the same words (or
  `--ask <id>`), it is the same card with the new words. `--accept <task>` makes the card's button that Ready task's own
  Accept. `alert --ask <id> --settled` withdraws it.
- `shepherdr-task ask-answer <id> "<the answer>"` | `--accept`: the person's answer, from Shepherdr's app or their own
  shell, never from an agent's terminal. It is kept on the ask, and goes to the space's Assistant as one typed news
  line, `<shepherdr-news event="answer" ask="<id>">`, through classic's hold (sent while the Assistant rests, held while
  it works). `--accept` runs the task's own Accept first, as the person's (commands.cmd_accept).

Nothing here reads a screen, answers an agent's own prompt or types into an agent: the answer goes by herdr-core's own
send to an Assistant that rests (AGENTS.md "Nothing that risks a ban")."""

import argparse
import contextlib
import io
import json
import os
import secrets

from .base import Fail, now
from .output import say
from .store import Busy, open_store

KEY = "person_asks"   # the space's task list's field: every ask of its Assistant's, the open ones and those just closed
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
    keep = [x for x in xs if isinstance(x, dict) and (is_open(x) or at - closed_at(x) < KEEP_MS)]
    if len(keep) != len(xs):
        s.data[KEY] = keep
        s.dirty = True


def closed_at(x):
    return (x.get("answered") or {}).get("at") or x.get("withdrawn") or 0


def space_of(me):
    return me.get("shepherdr.space") or me.get("shepherdr.coordinator.space") or None


def caller():
    from .asks import caller as labels
    return labels()


def assistant_of(x):
    """Where its answer goes: the space's Assistant running now, else the one that asked (held for it, or its chat
    started again with it: news.held_pass)."""
    from .launch import coordinator_in
    return coordinator_in(x.get("space")) or x.get("by")


def esc(text):
    from .asks import esc as e
    return e(text)


def answer_line(x, text, how):
    q = esc(x.get("q") or "")
    said = esc(text)
    if how == "accept":
        body = f"The person tapped Accept on your question “{q}”: {said}"
    else:
        body = f"The person answered your question “{q}”: {said}"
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
    space = space_of(me)
    if not space:
        raise Fail("herdr-core didn't say which space this Assistant is in, so nothing was asked: run it again.")
    if getattr(args, "settled", False):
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
    accept_ref = words(getattr(args, "accept", None) or "")
    at = now()
    try:
        with open_store(args, wait=LOCK_WAIT) as s:
            accept = None
            if accept_ref:
                t = s.find(accept_ref)
                if t.get("state") != "ready":
                    raise Fail(f"{s.name(t)} isn't Ready ({t.get('state')}): only a Ready task waits on the person's "
                               "Accept. Nothing was asked.")
                accept = {"task": s.key(t), "ref": s.ref(t), "name": t.get("title") or s.ref(t)}
            prune(s, at)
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
            for k, v in (("why", why), ("choices", choices), ("accept", accept)):
                if v:
                    x[k] = v
                else:
                    x.pop(k, None)
            if again:
                x["asked_again"] = at
            s.dirty = True
    except Busy:
        raise Fail("Not saved: busy, try again. The task list was busy, so nothing was asked. Run the same command again.")
    say(args, {"ask": x["id"], "again": again, "q": q, **({"choices": choices} if choices else {}),
               **({"accept": accept["ref"]} if accept else {})},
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


def accept_now(args, ref):
    """The task's own Accept, as the person's (their app or shell: cmd_accept tells it by the caller, vision_hold.
    by_person), its output read here so this command says one thing. Its refusal raises as it would."""
    from .commands import cmd_accept
    a = argparse.Namespace(folder=getattr(args, "folder", None), id=ref, json=True, head=None, base=None, by_agent=False,
                           space=None)
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out):
        try:
            cmd_accept(a)
        except SystemExit as e:
            code = e.code or 0
        except Fail as e:
            raise Fail(f"Not accepted: {e} The question stays open.")
    data = {}
    for raw in reversed(out.getvalue().strip().splitlines()):
        try:
            data = json.loads(raw)
            break
        except ValueError:
            continue
    if code or data.get("error"):
        raise Fail(f"Not accepted: {data.get('error') or 'shepherdr-task accept failed'}. The question stays open.")
    return data


def cmd_ask_answer(args):
    """The person answers one of the Assistant's asks: their words, or (--accept) the task's own Accept."""
    from .feedback_page import in_agent_terminal
    if in_agent_terminal():
        raise Fail("Only the person answers their questions, from Shepherdr's app or their own shell, never from an "
                   "agent's terminal. Nothing was answered.")
    ask_id = words(args.ask_id)
    text = words(getattr(args, "text", None))
    accepting = bool(getattr(args, "accept", False))
    if accepting == bool(text):
        raise Fail("Give the answer's words, or --accept on an Accept card (not both). Nothing was answered.")
    if len(text) > ANSWER_MAX:
        raise Fail(f"Keep the answer under {ANSWER_MAX} characters. Nothing was answered.")
    with open_store(args, write=False, wait=LOCK_WAIT) as s:
        x = next((x for x in asks_of(s) if isinstance(x, dict) and x.get("id") == ask_id), None)
    if not x:
        raise Fail("That question isn't here any more: nothing was answered.")
    if not is_open(x):
        raise Fail("That question was " + ("answered" if x.get("answered") else "withdrawn") + " already: nothing was sent again.")
    how = "words"
    if accepting:
        if not x.get("accept"):
            raise Fail("That question has no Accept: answer it in words. Nothing was answered.")
        done = accept_now(args, x["accept"]["ref"])
        how = "accept"
        text = done.get("accepted") and f"{x['accept']['name']} accepted ({done['accepted']})" or f"{x['accept']['name']} accepted"
    at = now()
    try:
        with open_store(args, wait=LOCK_WAIT) as s:
            x = next((y for y in asks_of(s) if isinstance(y, dict) and y.get("id") == ask_id), None)
            if not x or not is_open(x):
                raise Fail("That question closed meanwhile: nothing was sent.")
            x["answered"] = {"at": at, "text": text, "how": how}
            prune(s, at)
            s.dirty = True
    except Busy:
        raise Fail("Not saved: busy, try again. The task list was busy, so nothing was answered. Run the same command again.")
    line = answer_line(x, text, how)
    to = assistant_of(x)
    if to:
        from .news import hold, held_pass
        hold(to, line, how="news")   # held while the Assistant works, sent once it rests (never typed into a turn)
        held_pass({}, only={to})
    say(args, {"ask": ask_id, "how": how, "answer": text, "to": to},
        "Answered: Shepherdr gets it now, or as soon as its turn ends." if to else
        "Answered: kept on the question (no Assistant runs in that space now).")
