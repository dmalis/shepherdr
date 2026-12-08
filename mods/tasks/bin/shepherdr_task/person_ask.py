"""Asking the person never stops the Assistant answering its tasks (dmalis/shepherdr#756; docs/specs/needs-you.md,
"As built: the Assistant's own asks").

A CLI's question tool (Claude Code's AskUserQuestion) holds the Assistant's turn until the person answers: meanwhile its
tasks' questions wait unseen. This is Shepherdr's own card instead, which holds nothing:

- `shepherdr-task alert "<question>" --ask [--choice "<recommended>" --choice ...] [--body "<why>"]`: the space's
  Assistant asks. The question is kept on its space's task list (`person_asks`), its card shows under Needs you
  (web/shared/attention.ts, `ask:<id>`), and the command returns at once. Asked again with the same words (or
  `--ask <id>`), it is the same card with the new words. `alert --ask <id> --settled` withdraws it.
- `alert --ask "<question>" --accept <task>` (layer 10d part 6, Feedback ba8f231713): the card offers that Ready
  task's Accept in one tap. It keeps the task's approval record as the card showed it (`accepts`: its key, the commit
  and branch its own card shows, a vision hold's pair), and `ask-answer <id> --accept --rev <rev>` runs that task's
  own Accept with them (merge_gate.cmd_accept, `--card`): refused, nothing accepted and the card kept, when the card
  was asked again since, or the task's record moved (a newer hand-in, another branch, another pair). So a card read
  before a change can never merge another task or another commit.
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
from .kept_writes import Missed, turn_wait

READY = "ready"   # a task list's Ready state (store.py), the only one whose Accept a card offers
# #1173 (item 7): a --choice that says the person's Accept (Accept it): offered only by --accept, never as words; "Merge
# unreviewed" and the like stay words its Assistant acts on
ACCEPT_WORDS = re.compile(r"\s*accept\b", re.I)
ACCEPTED = "accept"   # an answer's how (beside "words") when it was the card's one-tap Accept (layer 10d part 6)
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
# a busy list: waited for in turn (kept_writes.turn_wait), and an agent's kept past it (kept_writes.Missed)
# A setting request's Set claims its card before it writes the setting (#928's follow-up): while the claim holds, the
# card is never withdrawn, asked again, answered otherwise or closed by the setting's move. A Set that died frees it
# after this long; its write, if it landed, then closes it as a change in Settings (moved_pass). Its write must land
# within service/person-asks.ts SET_WITHIN of the claim, half of this, or it writes nothing (expected's until).
CLAIM_MS = 2 * 60 * 1000
BEING_SET = "That card is being set now: try again in a moment. Nothing was {}."


def words(x):
    return " ".join(str(x or "").split())


def is_open(x):
    return not x.get("answered") and not x.get("withdrawn")


def accept_went_through(s, x):
    """The Accept a tap on this card started (its intent, `accepting`, saved before it ran) went through: its task was
    accepted at or after that intent (merge_gate's accepted_at; it may still be Ready while its checks run)."""
    i = x.get("accepting")
    if not isinstance(i, dict) or not isinstance(i.get("at"), int):
        return False
    try:
        t = s.find((x.get("accepts") or {}).get("task") or "")
    except Fail:
        return False
    return isinstance(t.get("accepted_at"), int) and t["accepted_at"] >= i["at"]


def settle_accept(s, x, at=None):
    """A card whose tap's Accept died before its answer was saved (no claim left): the answer saved now, untold, so the
    news pass tells its Assistant (deliver), and the card closed; an Accept that never went through: its intent
    dropped, the card as it was. True when it closed the card. The review's second blocker: the person's Accept is
    never lost to its Assistant, and never run twice."""
    at = now() if at is None else at
    if not isinstance(x.get("accepting"), dict) or claim_of(x, at) or not is_open(x):
        return False
    went = accept_went_through(s, x)
    x.pop("accepting", None)
    x.pop("claim", None)
    s.dirty = True
    if went:
        x["answered"] = {"at": at, "text": f"Accept “{(x.get('accepts') or {}).get('title') or x['accepts']['task']}”",
                         "how": ACCEPTED, "told": False}
    return went


def claim_of(x, at=None):
    """The claim of a Set under way on this card, or None (none, or one older than CLAIM_MS: a Set that died)."""
    c = x.get("claim")
    if not isinstance(c, dict) or not isinstance(c.get("at"), int):
        return None
    return c if (now() if at is None else at) - c["at"] < CLAIM_MS else None


def changed_words(key, value):
    """A Set refused because its setting moved since the card showed: what it is now, in its Settings row's words."""
    return f"This setting changed since the card showed: {label_of(key)} is {setting_words(key, value)} now. Nothing was set."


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
    """Where its answer goes: the Assistant that asked while it still runs as its space's Assistant
    (dmalis/shepherdr#1172: an answer goes to whoever asked), else the space's Assistant running now, or None (it stays
    untold). A terminal that has ended gets nothing."""
    from .launch import coordinator_in
    by = x.get("by")
    if by and "/" not in str(by):
        from .base import hc_json
        try:
            k = hc_json("get", by) or {}
        except Exception:  # noqa: BLE001 - hc refused: not known to run, so the space's Assistant now
            k = {}
        labels = k.get("labels") or {}
        from .agents import agent_running   # its agent still runs there, not a plain shell left after it exited
        if (k.get("state") == "live" and agent_running(k) and labels.get("shepherdr.role") == "coordinator"
                and space_of(labels) == x.get("space")):
            return by
    return coordinator_in(x.get("space"))


MARK = "person-ask:"


def mark_of(x):
    """The held message's mark for this answer's current try (held_marks: held, sent or lost). Made from the answer
    itself, so a list whose save was lost after the hold finds the same message, never holds it twice."""
    a = x["answered"]
    return f"{MARK}{x['id']}:{a.get('at')}:{a.get('tries') or 0}"


def retries_itself(held_item):
    """A held message that is an answer's try (its mark): taken out of the held list, its card holds it again for the
    space's next Assistant (deliver), so it never waits on a terminal that is gone (dmalis/shepherdr#1172)."""
    return str((held_item or {}).get("mark") or "").startswith(MARK)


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
        hold(to, answer_line(x, a.get("text") or "", a.get("how") or "words", to=to), how="news", mark=mark_of(x))
        a["queued"] = {"to": to, "at": now()}
        a.pop("retrying", None)
        return True, to
    except Exception:  # noqa: BLE001: kept untold, the next pass tries again; its card says so, never "stopped"
        changed = changed or not a.get("retrying")
        a["retrying"] = a.get("retrying") or now()
        return changed, None


def tell_pass(s):
    """news.news_pass, for each list it reads with a write lock: each setting request whose setting moved closed
    (moved_pass), then each untold answer delivered (deliver), the new ones held for their space's running Assistant
    (news_pass's held_pass right after sends them)."""
    moved_pass(s)
    for x in asks_of(s):
        if isinstance(x, dict):
            settle_accept(s, x)
        if deliver(x)[0]:
            s.dirty = True


def any_untold(d):
    """news_pass's read of a list's raw data: whether it has an answer to tell (it then opens the list to write)."""
    xs = d.get(KEY) if isinstance(d, dict) else None
    return isinstance(xs, list) and any(untold(x) or (isinstance(x, dict) and is_open(x) and x.get("accepting"))
                                        for x in xs)


# ---- #928: a setting request, an Assistant's card asking the developer to change one project setting ---------------
# The settings are the developer's: no agent writes them. The card's Set is the developer's own write through Settings'
# own path (service/next.ts setConfig), so a setting is asked for only where that path can set it: these keys.
SETTABLE = ("tasks.review_rounds", "tasks.must_fix", "tasks.merge", "tasks.decides", "tasks.proof",
            "tasks.review_not_green", "tasks.ban_risk", "tasks.land_up_to_date")
ON, OFF_WORDS = ("on", "true", "yes"), ("off", "false", "no")


def setting_words(key, value):
    """A value as its Settings row says it: its declared words, else On or Off."""
    from . import effective_settings as E
    w = E.words(key, value)
    if w is not None:
        return w
    return ("On" if value else "Off") if isinstance(value, bool) else str(value)


def label_of(key):
    from . import effective_settings as E
    return (E.row(key) or {}).get("label") or key


def setting_of(given):
    """--setting's `<key>=<value>`, read by the settings declaration: (key, value). The key as declared, without its
    section, or as its row's label; the value as declared, or as its row's words."""
    from . import effective_settings as E
    k, sep, v = str(given or "").partition("=")
    k, v = words(k), words(v)
    if not sep or not k or not v:
        raise Fail("Name the setting and the value you recommend, as key=value: --setting review_rounds=2. Nothing was asked.")
    rw = E.row(k) or E.row(f"tasks.{k}") or next((r for r in E.ROWS if r.get("label", "").casefold() == k.casefold()), None)
    if not rw or "repo" not in (rw.get("scopes") or []) or rw.get("retired"):
        raise Fail(f"{k} isn't a project setting Shepherdr knows (web/shared/settings-schema.json). Nothing was asked.")
    key, label = rw["key"], rw.get("label") or rw["key"]
    if key not in SETTABLE:
        raise Fail(f"{label} can't be set from a card: ask in words instead (--ask without --setting). A card sets "
                   f"{', '.join(label_of(x) for x in SETTABLE)}. Nothing was asked.")
    declared = rw.get("values") or []
    if rw["type"] == "bool":
        low = v.casefold()
        value = True if low in ON else False if low in OFF_WORDS else None
        takes = "on or off"
    else:
        value = next((x for x, w in declared if str(x).casefold() == v.casefold() or str(w).casefold() == v.casefold()), None)
        takes = ", ".join(f"{x}" if str(x) == str(w) else f"{x} ({w})" for x, w in declared)
    if value is None:
        raise Fail(f"{label} takes {takes}. Nothing was asked.")
    return key, value


def setting_now(r, folder, space, key):
    """The project's value of key now (its effective value for the folder), or raise ValueError when the settings file
    can't be trusted: never the defaults read as its value."""
    from . import effective_settings as E
    if not E.trusted(r):
        raise ValueError("unreadable")
    return E.effective(r, E.Repo(folder, space), key).value


def expected(expect):
    """The settings file's writer's check for a setting request's Set (`_settings-save`'s `expect`: key, was, repo as
    the service keys it, space), run on the file as it is under the file's own lock, in the same step as the write
    (authority.cmd_save): -> check(d), which raises settings_safe.Stale with changed_words when the project's value isn't
    `was` (Fail when d can't be read). A repo on another machine ("<machine>:<folder>") is read as that machine reads its copy (effective_settings.seen_by)."""
    from . import effective_settings as E
    key, was = expect.get("key"), expect.get("was")
    repo = str(expect.get("repo") or "")
    far = re.match(r"([\w.-]+):(/.*)$", repo)   # as service/next.ts setConfig reads a repo's key
    machine, folder = far.groups() if far else (None, repo)

    def check(d):
        from .settings_safe import Stale
        # its review: the write lands while the card's claim still holds, or not at all (`until`, the service's clock
        # before it claimed plus SET_WITHIN, well inside CLAIM_MS, so a withdrawal once the claim ran out comes after)
        until = expect.get("until")
        if isinstance(until, int) and now() > until:
            raise Stale("This Set took too long, so its card may have changed meanwhile: read it again. Nothing was set.")
        try:
            v = setting_now(E.Read(E.seen_by(d, machine) if machine else d, "ok"), folder, expect.get("space"), key)
        except (KeyError, ValueError):
            raise Fail("The settings file couldn't be read, so the setting's value now isn't known: try again in a "
                       "moment. Nothing was set.") from None
        if v != was or type(v) is not type(was):
            raise Stale(changed_words(key, v))
    return check


def moved_pass(s):
    """Each open setting request whose project's value is no longer the one it was asked over is closed with what it
    is now, as an answer its Assistant is told (deliver). Settings that can't be read close nothing."""
    xs = [x for x in asks_of(s) if isinstance(x, dict) and is_open(x) and isinstance(x.get("setting"), dict)]
    if not xs:
        return
    from . import effective_settings as E
    r = E.read()
    for x in xs:
        st = x["setting"]
        if claim_of(x):
            continue   # its Set is under way: its own write is no change made in Settings
        try:
            v = setting_now(r, s.loc["folder"], x.get("space"), st.get("key"))
        except (KeyError, ValueError):
            continue
        if v == st.get("was") and type(v) is type(st.get("was")):
            continue
        key = st.get("key")
        x["answered"] = {"at": now(), "text": f"{label_of(key)} is {setting_words(key, v)} now: changed in Settings.",
                         "how": "setting", "told": False}
        s.dirty = True


def any_open_setting(d):
    """news_pass's read of a list's raw data: whether a setting request is open (its setting may have moved)."""
    xs = d.get(KEY) if isinstance(d, dict) else None
    return isinstance(xs, list) and any(isinstance(x, dict) and is_open(x) and isinstance(x.get("setting"), dict) for x in xs)


def esc(text):
    from .asks import esc as e
    return e(text)


def answer_line(x, text, how="words", to=None):
    """The answer as its Assistant gets it. to: the terminal it goes to; another than the one that asked (that one
    ended) is told whose card it was (dmalis/shepherdr#1172), never left to think it asked."""
    q = esc(x.get("q") or "")
    by = x.get("by")
    if to and by and to != by:
        body = (f"The person answered a question this space's earlier Assistant ({esc(by)}, now ended) asked on its card "
                f"“{q}” (ask {esc(x['id'])}): {esc(text)}. You didn't ask it: act on it only as far as this space's work "
                f"still needs it")
    else:
        body = f"The person answered your question “{q}”: {esc(text)}"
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
    # #928: a setting request: the card's own Set and Keep, never an agent's buttons
    setting = setting_of(args.setting) if getattr(args, "setting", None) else None
    if setting and choices:
        raise Fail("A setting request has its own Set and Keep buttons: leave out --choice. Nothing was asked.")
    acc = words(getattr(args, "accept_task", None) or "")
    if (said := next((c for c in choices if ACCEPT_WORDS.match(c)), None)):
        # #1173 (item 7): an "Accept it" the person tapped was only words to its Assistant, and nothing merged
        raise Fail(f"“{said}” would be only words to you, and nothing would merge: offer a task's Accept as the card's own "
                   "one-tap Accept with --accept <task>, which merges as accept does, and keep --choice for other "
                   "answers. Nothing was asked.")
    if acc and setting:
        raise Fail("A setting request can't offer a task's Accept too: ask them apart. Nothing was asked.")
    at = now()
    try:
        with open_store(args, wait=turn_wait()) as s:
            prune(s, at)
            # dmalis/shepherdr#775: a task this card names, by its title or its key, is told as its review was recorded
            from . import overrides, review_slots
            said = " ".join([q, why, *choices]).casefold()
            for t in s.data.get("tasks") or []:
                title = words(t.get("title")).casefold()
                named = (len(title) >= 4 and title in said) or re.search(rf"\b{re.escape(s.ref(t).casefold())}\b", said)
                if t.get("state") in ("running", "ready", "merging") and named:
                    wrong = review_slots.told_wrong(t, s.name(t), [q, why], choices)
                    if wrong:
                        raise Fail(wrong.replace("Nothing was sent.", "Nothing was asked."))
                # One ask for a setting change: a settings request open for the same change is the one card
                if named and (twice := overrides.one_card(s, t, [q, why, *choices])):
                    raise Fail(twice)
            xs = asks_of(s)
            mine = [x for x in xs if isinstance(x, dict) and is_open(x) and x.get("space") == space]
            was = None
            if setting:
                from . import effective_settings as E
                try:
                    was = setting_now(E.read(), s.loc["folder"], space, setting[0])
                except ValueError:
                    raise Fail("The settings file couldn't be read, so the setting's value now isn't known: try "
                               "again in a moment. Nothing was asked.")
                if was == setting[1] and type(was) is type(setting[1]):
                    raise Fail(f"{label_of(setting[0])} is {setting_words(setting[0], was)} already here. Nothing was asked.")
            # one card per question: a setting request by its setting, any other by its words
            same = ((lambda x: (x.get("setting") or {}).get("key") == setting[0]) if setting else
                    (lambda x: not x.get("setting") and words(x.get("q")).casefold() == q.casefold()))
            if ask_id:
                x = next((x for x in mine if x.get("id") == ask_id), None)
                if not x:
                    raise Fail(f"Ask {ask_id} isn't open in this space (answered, withdrawn or never asked): nothing was "
                               "asked. Leave out the id to ask a new question.")
            else:
                x = next((x for x in mine if same(x)), None)
            if x is not None and settle_accept(s, x, at):
                e = Fail("That card was answered: its task was accepted from it, and its Assistant is told. Nothing "
                         "was asked: ask a new question without its id.")
                e.save_store = True   # the answer it saved is kept (store's __exit__)
                raise e
            if x is not None and claim_of(x, at):
                raise Fail(BEING_SET.format("asked"))
            accepts = accepts_of(s, acc) if acc else None
            again = x is not None
            if not x:
                x = {"id": secrets.token_hex(6), "at": at}
                xs.append(x)
                s.data[KEY] = xs
            x.update({"q": q, "space": space, "by": os.environ.get("HC_TERMINAL_ID") or x.get("by")})
            x.pop("accept", None)   # a card from before: its Accept is the task's own card's now
            for k, v in (("why", why), ("choices", choices), ("accepts", accepts),
                         ("setting", setting and {"key": setting[0], "value": setting[1], "was": was})):
                if v:
                    x[k] = v
                else:
                    x.pop(k, None)
            if again:
                # a new revision, always later than the one a page shows (two asks in one millisecond stay two)
                x["asked_again"] = max(at, rev_of(x) + 1)
            s.dirty = True
    except Busy:
        raise Missed("Not saved: busy, try again. The task list was busy, so nothing was asked. Run the same command again.")
    st = x.get("setting")
    say(args, {"ask": x["id"], "again": again, "q": q, **({"choices": choices} if choices else {}),
               **({"setting": st} if st else {}), **({"accepts": accepts} if accepts else {})},
        (f'Asked again (ask {x["id"]}): the same card under Needs you has the new words.' if again else
         f'Asked the person (ask {x["id"]}): its card shows under Needs you.') +
        (f' It shows {label_of(st["key"])} at {setting_words(st["key"], st["was"])} now, and your '
         f'{setting_words(st["key"], st["value"])}; it closes when they answer or the setting changes.' if st else '') +
        (f' It offers Accept for “{accepts["title"]}”, as its own card shows it now; a newer hand-in makes that tap '
         'refused, so ask again then.' if accepts else '') +
        f' This returns now: carry on with your tasks. Their answer comes as a <shepherdr-news event="answer" '
        f'ask="{x["id"]}"> line; withdraw it with shepherdr-task alert --ask {x["id"]} --settled.')


def accepts_of(s, ref):
    """The Ready task the card offers to accept, as the card will show it: its key and title, and its approval record now
    (landing.card: the commit and branch its own card shows; a vision hold's pair). Its Accept later runs only with
    these (accept_answer), so a newer hand-in or another task is never what one tap merges."""
    from .landing import card
    t = s.find(ref)
    if t.get("state") != READY:
        raise Fail(f"{s.name(t)} isn't Ready ({t.get('state')}): only a Ready task's Accept can be offered. Nothing was asked.")
    c = card(t)
    held = t.get("vision_held") or {}
    return {"task": s.ref(t), "title": words(t.get("title")), "commit": c["head"], "into": c["into"],
            **({"vision": {"head": held.get("head"), "base": held.get("base")}} if held.get("head") else {})}


def accept_answer(args, ask_id):
    """ask-answer --accept: the person's one tap on a card that offers a Ready task's Accept. The card as it showed
    (open, --rev), claimed under its list's lock with the Accept's intent (`accepting`) before anything is accepted, so
    a re-ask or withdrawal can't overtake it (claim_of, as a Set's claim: the review's first blocker). Then that task's
    own Accept bound to the record the card keeps (merge_gate.cmd_accept with --card, its commit and branch, a vision
    hold's pair): refused, nothing accepted and the card freed, when either moved. Then the card is answered, and its
    Assistant told, as any answer. A tap that died after the Accept and before the answer (the review's second
    blocker): the same tap again finds the intent and the task accepted since, so it only records and tells the
    answer, never accepts twice."""
    import argparse
    import contextlib
    import io
    import json
    rev, at = getattr(args, "rev", None), now()
    claim = secrets.token_hex(6)
    try:
        with open_store(args, wait=turn_wait()) as s:
            x = next((y for y in asks_of(s) if isinstance(y, dict) and y.get("id") == ask_id), None)
            if not x:
                raise Fail("That question isn't here any more: nothing was accepted.")
            if not is_open(x):
                raise Fail("That question was " + ("answered" if x.get("answered") else "withdrawn") + " already: "
                           "nothing was accepted.")
            if rev is None or rev != rev_of(x):
                raise Fail("That card changed since you saw it: it was asked again. Read it again. Nothing was accepted.")
            a = x.get("accepts")
            if not isinstance(a, dict) or not a.get("task"):
                raise Fail("That question doesn't offer a task's Accept: answer it in words. Nothing was accepted.")
            if claim_of(x, at):
                raise Fail(BEING_SET.format("accepted again"))
            # an earlier tap's Accept went through (the task was accepted since its intent): only its answer is owed
            done = accept_went_through(s, x)
            x["claim"] = {"id": claim, "at": at, "accept": True}
            if not done:
                x["accepting"] = {"at": at, "commit": a.get("commit")}
            s.dirty = True
    except Busy:
        raise Fail("Not saved: busy, try again. The task list was busy, so nothing was accepted. Run the same command again.")
    accepted = None
    if not done:
        from .merge_gate import cmd_accept
        vision = a.get("vision") or {}
        ns = argparse.Namespace(**{**vars(args), "id": a["task"], "commit": a.get("commit"), "into": a.get("into"),
                                   "card": True, "head": vision.get("head"), "base": vision.get("base"), "on_hold": None,
                                   "on_hold_at": None, "red_main": None, "json": True})
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                cmd_accept(ns)
        except BaseException:
            _unclaim(args, ask_id, claim)   # refused (Fail, Stale): nothing accepted, the card free again
            raise
        try:
            accepted = json.loads(out.getvalue() or "null")
        except ValueError:
            accepted = None
    text = f"Accept “{a.get('title') or a['task']}”"
    return _answered(args, ask_id, text, ACCEPTED, rev, claim, accepted)


def _unclaim(args, ask_id, claim):
    """An Accept refused: its claim and intent off the card, so it can be answered, asked again or withdrawn."""
    try:
        with open_store(args, wait=turn_wait()) as s:
            x = next((y for y in asks_of(s) if isinstance(y, dict) and y.get("id") == ask_id), None)
            if x and (x.get("claim") or {}).get("id") == claim:
                x.pop("claim", None)
                x.pop("accepting", None)
                s.dirty = True
    except (Busy, Exception, SaveError):  # noqa: BLE001: the claim runs out by itself (CLAIM_MS)
        pass


def withdraw(args, ask_id, space):
    if not ask_id:
        raise Fail("Name the ask you withdraw: shepherdr-task alert --ask <its id> --settled. Nothing was withdrawn.")
    try:
        with open_store(args, wait=turn_wait()) as s:
            x = next((x for x in asks_of(s) if isinstance(x, dict) and x.get("id") == ask_id and x.get("space") == space), None)
            if not x:
                raise Fail(f"Ask {ask_id} isn't in this space: nothing was withdrawn.")
            settle_accept(s, x)   # its Accept went through: answered, not withdrawn
            if not is_open(x):
                say(args, {"ask": ask_id, "withdrawn": False}, f"Ask {ask_id} is closed already: its card is gone.")
                return
            if claim_of(x):
                raise Fail(BEING_SET.format("withdrawn"))
            x["withdrawn"] = now()
            prune(s, x["withdrawn"])
            s.dirty = True
    except Busy:
        raise Missed("Not saved: busy, try again. The task list was busy, so nothing was withdrawn. Run the same command again.")
    say(args, {"ask": ask_id, "withdrawn": True}, f"Ask {ask_id} withdrawn: its card is gone from Needs you.")


def claim_answer(args, ask_id):
    """ask-answer --claim (#928's follow-up): a setting request's Set (the service's setting-ask) claims its card before
    it writes the setting, under the list's lock: still open, at the revision the card showed, no other Set under way,
    and its setting still at the value it was asked over. While the claim holds, nothing else answers, withdraws or asks
    the card again (claim_of). The Set then writes through the settings file's writer with that value checked under the
    file's lock (expected), and answers with --claimed, or frees the card with --release when its write was refused."""
    rev = getattr(args, "rev", None)
    at = now()
    try:
        with open_store(args, wait=turn_wait()) as s:
            x = next((y for y in asks_of(s) if isinstance(y, dict) and y.get("id") == ask_id), None)
            if not x:
                raise Fail("That question isn't here any more: nothing was set.")
            if not is_open(x):
                raise Fail("That question was " + ("answered" if x.get("answered") else "withdrawn") + " already: "
                           "nothing was set.")
            if rev is None or rev != rev_of(x):
                raise Fail("That card changed since you saw it: it was asked again. Read it again. Nothing was set.")
            st = x.get("setting")
            if not isinstance(st, dict):
                raise Fail("That question doesn't ask for a setting: answer it in words. Nothing was set.")
            if claim_of(x, at):
                raise Fail("That card is being set already. Nothing was set again.")
            from . import effective_settings as E
            try:
                v = setting_now(E.read(), s.loc["folder"], x.get("space"), st.get("key"))
            except (KeyError, ValueError):
                raise Fail("The settings file couldn't be read, so the setting's value now isn't known: try again "
                           "in a moment. Nothing was set.")
            if v != st.get("was") or type(v) is not type(st.get("was")):
                raise Fail(changed_words(st.get("key"), v))
            x["claim"] = {"id": secrets.token_hex(6), "at": at}
            s.dirty = True
    except Busy:
        raise Missed("Not saved: busy, try again. The task list was busy, so nothing was set. Run the same command again.")
    say(args, {"ask": ask_id, "claim": x["claim"]["id"], "space": x.get("space"),
               "setting": {k: st.get(k) for k in ("key", "value", "was")}},
        f"Claimed for its Set (claim {x['claim']['id']}): write the setting, then answer with --claimed.")


def release_claim(args, ask_id, claim):
    """ask-answer --release <claim>: a Set whose write was refused frees its card at once (another Set's claim stays)."""
    try:
        with open_store(args, wait=turn_wait()) as s:
            x = next((y for y in asks_of(s) if isinstance(y, dict) and y.get("id") == ask_id), None)
            mine = bool(x) and (x.get("claim") or {}).get("id") == claim
            if mine:
                x.pop("claim")
                s.dirty = True
    except Busy:
        raise Missed("Not saved: busy, try again. The task list was busy, so the card wasn't freed. Run the same command again.")
    say(args, {"ask": ask_id, "released": mine}, "Its card is free again." if mine else "That claim isn't on its card.")


def cmd_ask_answer(args):
    """The person answers one of the Assistant's asks, in words. A Ready task's Accept is never here: it stays on the
    task's own card, so a card read before a change can never merge another task."""
    from .feedback_page import in_agent_terminal
    if in_agent_terminal():   # cli.main refuses one first, before --detach or --on: this is the command's own check
        raise Fail(AGENT_REFUSED)
    ask_id = words(args.ask_id)
    if getattr(args, "claim", False):
        return claim_answer(args, ask_id)
    if getattr(args, "release", None):
        return release_claim(args, ask_id, words(args.release))
    if getattr(args, "accept", False):
        return accept_answer(args, ask_id)
    claimed = words(getattr(args, "claimed", None)) or None
    given = getattr(args, "text_opt", None)
    text = words(given if given is not None else getattr(args, "text", None))
    if not text:
        raise Fail("Give the answer's words. Nothing was answered.")
    if len(text) > ANSWER_MAX:
        raise Fail(f"Keep the answer under {ANSWER_MAX} characters. Nothing was answered.")
    return _answered(args, ask_id, text, "words", getattr(args, "rev", None), claimed)


def _answered(args, ask_id, text, how, rev, claimed, accepted=None):
    """The answer saved on its card, then told to its Assistant (words, or a one-tap Accept already done: accepted is
    what that Accept said)."""
    def find(s):
        return next((y for y in asks_of(s) if isinstance(y, dict) and y.get("id") == ask_id), None)

    at = now()
    try:
        with open_store(args, wait=turn_wait()) as s:
            x = find(s)
            if not x:
                raise Fail("That question isn't here any more: nothing was answered.")
            if not is_open(x):
                raise Fail("That question was " + ("answered" if x.get("answered") else "withdrawn") + " already: "
                           "nothing was sent again.")
            if rev is not None and rev != rev_of(x):
                raise Fail("That card changed since you saw it: it was asked again with new words. Read it again. "
                           "Nothing was answered.")
            # a Set under way: only its own answer (--claimed) closes the card
            c = claim_of(x, at)
            if c and c.get("id") != claimed:
                raise Fail(BEING_SET.format("answered"))
            x.pop("claim", None)
            x.pop("accepting", None)   # its Accept's intent, now answered
            # saved pending, keyed to its space, before anything is held: a list that fails to save leaves nothing
            # held, so the same answer again is never held twice; a crash after this leaves it for the news pass
            x["answered"] = {"at": at, "text": text, "how": how, "told": False}
            prune(s, at)
            s.dirty = True
    except Busy:
        raise Missed("Not saved: busy, try again. The task list was busy, so nothing was answered. Run the same command again.")
    to, retrying = None, False
    try:
        with open_store(args, wait=turn_wait()) as s:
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
            with open_store(args, wait=turn_wait()) as s:
                y = find(s)
                if y and deliver(y)[0]:
                    s.dirty = True
                told = bool(y) and not untold(y)
        except (Exception, SaveError):  # noqa: BLE001: the news pass confirms it
            pass
    say(args, {"ask": ask_id, "how": how, "answer": text, "to": to, "told": told, "retrying": retrying,
               **({"accepted": accepted} if accepted is not None else {})},
        ("Accepted. " if how == ACCEPTED else "") +
        ("Answered: its Assistant has it." if told else
        "Answered: Shepherdr gives it to its Assistant as soon as its turn ends." if to else
        "Answered: not delivered yet, Shepherdr is retrying. It stays on the question meanwhile." if retrying else
        "Answered: kept on the question, and sent to that space's Assistant when it runs again."))
