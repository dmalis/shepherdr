"""Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756; fork/specs/needs-you.md,
"As built: the Assistant's own asks").

A CLI's question tool (Claude Code's AskUserQuestion) holds the Assistant's turn until the person answers: meanwhile its
tasks' questions wait unseen. This is Shepherdr's own card instead, which holds nothing:

- `shepherdr-task alert "<question>" --ask [--choice "<recommended>" --choice ...] [--body "<why>"] [--accept <task>]`:
  the space's Assistant asks. The question is kept on its space's task list (`person_asks`), its card shows under Needs
  you (web/shared/attention.ts, `ask:<id>`), and the command returns at once. Asked again with the same words (or
  `--ask <id>`), it is the same card with the new words. `--accept <task>` makes the card's button that Ready task's own
  Accept. `alert --ask <id> --settled` withdraws it.
- `shepherdr-task ask-answer <id> --text=<the answer>` | `--accept`: the person's answer, from Shepherdr's app or their
  own shell, never from an agent's terminal (cli.main refuses one before it goes anywhere). `--rev` (and `--task` for an
  Accept) bind it to the card as it showed: a question asked again since is refused, to be read again. It is kept on
  the ask, untold, and goes to the space's running Assistant as one typed news line, `<shepherdr-news event="answer"
  ask="<id>">`, through classic's hold (sent while the Assistant rests, held while it works). With none running, or
  the hold failing, it stays untold and the scheduler's news pass sends it once one runs (tell_pass); meanwhile its
  card says so. `--accept` runs the task's own Accept first, as the person's (commands.cmd_accept), with the vision
  pair the card showed (--head, --base).
- Switched off (plugin `person-asks` in plugins_off) nothing is asked: the Assistant is told to use its question tool.

Nothing here reads a screen, answers an agent's own prompt or types into an agent: the answer goes by herdr-core's own
send to an Assistant that rests (AGENTS.md "Nothing that risks a ban")."""

import argparse
import contextlib
import io
import json
import os
import secrets

from .base import Fail, now, plugin_off
from .output import say
from .store import Busy, open_store

KEY = "person_asks"   # the space's task list's field: every ask of its Assistant's, the open ones and those just closed
PLUGIN = "person-asks"   # Settings › Plugins (web/plugins.json): off, no card shows, so nothing is asked this way
AGENT_REFUSED = ("Only the person answers their questions, from Shepherdr's app or their own shell, never from an "
                 "agent's terminal. Nothing was answered.")
OFF = ("Shepherdr's question cards are off (Settings › Plugins), so nothing was asked: ask with your question tool "
       "instead (Claude Code: AskUserQuestion), or end your message with one full question.")
BEING_ACCEPTED = ("The person tapped this card's Accept and it is running now: its answer line comes when it is done, "
                  "then ask again if you still need to.")
Q_MAX = 300
WHY_MAX = 600
ANSWER_MAX = 2000
KEEP_MS = 24 * 3600 * 1000   # an answered or withdrawn ask stays this long (a page that still shows it reads why it went)
LOCK_WAIT = 5   # as asks.py: a busy list fails loudly, never hangs the agent
CLAIM_MS = 15 * 60000   # a task's Accept (its checks, its merge) takes far less: a claim left past this was a crash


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


def accepting(x, at=None):
    """An Accept a tap claimed and is running now (cmd_ask_answer): the card can't change or be tapped again meanwhile.
    One left past CLAIM_MS was never finished (a crash): no claim."""
    c = x.get("accepting") if isinstance(x, dict) else None
    return isinstance(c, dict) and (at or now()) - (c.get("at") or 0) < CLAIM_MS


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
    now, as a new try. -> (changed, the address it was held for now or None)."""
    if not untold(x):
        return False, None
    a = x["answered"]
    try:
        from .held_marks import state
        st = state([mark_of(x)]).get(mark_of(x))
        if st == "sent":
            a["told"] = now()
            a.pop("queued", None)
            return True, None
        if st == "held":
            return False, None
        changed = False
        if a.get("queued"):   # held once and lost: a new try, for whichever Assistant runs there now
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
        changed = not a.get("retrying")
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
    if plugin_off(PLUGIN):
        raise Fail(OFF)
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
            if again and accepting(x, at):
                raise Fail(BEING_ACCEPTED + " Nothing was asked.")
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
            if accepting(x):
                raise Fail(BEING_ACCEPTED + " Nothing was withdrawn.")
            x["withdrawn"] = now()
            prune(s, x["withdrawn"])
            s.dirty = True
    except Busy:
        raise Fail("Not saved: busy, try again. The task list was busy, so nothing was withdrawn. Run the same command again.")
    say(args, {"ask": ask_id, "withdrawn": True}, f"Ask {ask_id} withdrawn: its card is gone from Needs you.")


def accept_now(args, ref):
    """The task's own Accept, as the person's (their app or shell: cmd_accept tells it by the caller, vision_hold.
    by_person), with the vision pair the card showed (--head, --base, as the task's own card sends them), its output
    read here so this command says one thing. Its refusal raises as it would."""
    from .commands import cmd_accept
    a = argparse.Namespace(folder=getattr(args, "folder", None), id=ref, json=True, head=getattr(args, "head", None),
                           base=getattr(args, "base", None), by_agent=False, space=None)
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
    if in_agent_terminal():   # cli.main refuses one first, before --detach or --on: this is the command's own check
        raise Fail(AGENT_REFUSED)
    ask_id = words(args.ask_id)
    given = getattr(args, "text_opt", None)
    text = words(given if given is not None else getattr(args, "text", None))
    is_accept = bool(getattr(args, "accept", False))
    if is_accept == bool(text):
        raise Fail("Give the answer's words, or --accept on an Accept card (not both). Nothing was answered.")
    if len(text) > ANSWER_MAX:
        raise Fail(f"Keep the answer under {ANSWER_MAX} characters. Nothing was answered.")
    rev, task = getattr(args, "rev", None), words(getattr(args, "accept_task", None) or "")
    if is_accept and (rev is None or not task):
        # an Accept merges a task: only for the card exactly as it showed (its revision) and the task it named
        raise Fail("An Accept goes with the card's revision and task as it showed (--rev, --task): open the card again "
                   "and tap it there. Nothing was accepted.")

    def check(x):
        """The ask as the card showed it: still open, not asked again since, no Accept running on it, and an Accept
        still for that task."""
        if not x:
            raise Fail("That question isn't here any more: nothing was answered.")
        if not is_open(x):
            raise Fail("That question was " + ("answered" if x.get("answered") else "withdrawn") + " already: nothing "
                       "was sent again.")
        if accepting(x):
            raise Fail("That card's Accept is running already: nothing was sent twice.")
        if rev is not None and rev != rev_of(x):
            raise Fail("That card changed since you saw it: it was asked again with new words. Read it again. Nothing "
                       "was answered.")
        if is_accept:
            acc = x.get("accept")
            if not acc:
                raise Fail("That question has no Accept: answer it in words. Nothing was answered.")
            if task not in (acc.get("ref"), acc.get("task")):
                raise Fail(f"That card changed since you saw it: its Accept is for {acc.get('name') or acc.get('ref')} "
                           "now, not the task it showed. Read it again. Nothing was accepted.")
        return x

    def find(s):
        return next((y for y in asks_of(s) if isinstance(y, dict) and y.get("id") == ask_id), None)

    how, claim = "words", None
    if is_accept:
        # checked and claimed under one write lock, before the Accept runs: a re-ask, a withdraw or a second tap
        # meanwhile is refused (cmd_ask_person, withdraw, check), so the Accept is always for the card as it showed
        claim = {"at": now(), "rev": rev, "task": task}
        try:
            with open_store(args, wait=LOCK_WAIT) as s:
                x = check(find(s))
                x["accepting"] = claim
                s.dirty = True
        except Busy:
            raise Fail("Not saved: busy, try again. The task list was busy, so nothing was accepted. Tap it again.")
        try:
            done = accept_now(args, x["accept"]["ref"])
        except BaseException:
            release(args, find, claim)
            raise
        how = "accept"
        text = done.get("accepted") and f"{x['accept']['name']} accepted ({done['accepted']})" or f"{x['accept']['name']} accepted"
    at = now()
    try:
        with open_store(args, wait=LOCK_WAIT) as s:
            x = find(s)
            if claim and x and (x.get("accepting") or {}).get("at") == claim["at"]:
                x.pop("accepting")   # ours: its Accept ran, its answer is saved now
            else:
                check(x)
            # saved pending, keyed to its space, before any hold: a crash or a failed hold after this leaves it for
            # the news pass, never lost; it stays pending until its delivery is confirmed (deliver)
            x["answered"] = {"at": at, "text": text, "how": how, "told": False}
            prune(s, at)
            _, to = deliver(x)
            retrying = bool(x["answered"].get("retrying"))
            s.dirty = True
    except Busy:
        if claim:
            raise Fail(f"Accepted, but the task list was busy, so the answer isn't saved: tell its Assistant yourself. "
                       f"{text}.")
        raise Fail("Not saved: busy, try again. The task list was busy, so nothing was answered. Run the same command again.")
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
        except Busy:
            pass   # the news pass confirms it
    say(args, {"ask": ask_id, "how": how, "answer": text, "to": to, "told": told, "retrying": retrying},
        "Answered: its Assistant has it." if told else
        "Answered: Shepherdr gives it to its Assistant as soon as its turn ends." if to else
        "Answered: not delivered yet, Shepherdr is retrying. It stays on the question meanwhile." if retrying else
        "Answered: kept on the question, and sent to that space's Assistant when it runs again.")


def release(args, find, claim):
    """An Accept that failed: its claim taken back (if it is still ours), so the card can be tapped or asked again."""
    try:
        with open_store(args, wait=LOCK_WAIT) as s:
            x = find(s)
            if x and (x.get("accepting") or {}).get("at") == claim["at"]:
                x.pop("accepting")
                s.dirty = True
    except Busy:
        pass   # it lapses after CLAIM_MS
