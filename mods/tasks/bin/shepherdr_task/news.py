"""News: what changed in a space's tasks, told to its Assistant."""

import html
import json
import os
import re
import select
import subprocess
import sys
import time
from contextlib import contextmanager

from . import durable
from .base import guard, hc_forgot, hc_json, json_dict, now, run, STORE
from .settings import bare, settings_for
from .agents import (
    agent_log, agent_running, asking, fit, from_person, front, last_question, live_agents, log_tail, said, starting,
    status_word, REASONS, STATUSES, startup_asked, task_agents, turn_began, written_since,
)
from .sessions import session_of
from .launch import coordinator_in, core_spaces, told_in as told_in_space
from .store import locate, read_list, Store, store_files
from .output import line, minutes, view
from .answered import prompt_answered
from . import urgent
from . import wait_record
from . import assistant_wait  # #883: a late wait nudges its Assistant (late_wait)
from . import stall_history
from . import running_cmd
from . import queue_owed
from . import queue_stall  # dmalis/shepherdr#745
from . import person_ask  # dmalis/shepherdr#756: answers to the Assistant still to hand over
from . import ask_closed
from .agent_word import agent_state, NOT_YET, WORKING


# ---- news -----------------------------------------------------------------------------------
# A prompt on an agent's own screen (trust, permission, sign-in, a question card) is the person's alone (VISION's
# promise 5): its news says so, so its Assistant points the person at that terminal and never offers to type there.
PERSONS_OWN = "only the person answers it, in its agent's own terminal: never answer it, press its keys or offer to"

# Herdr itself tells a space's Assistant (its coordinator) when one of its tasks needs the person
# (with the reason), is Ready, is Done, failed, or went quiet: one tagged line each, and the lines
# of one moment as one message (as Shepherdr's task news); workers don't report. The status is
# the one people see (view(): task_status() and its reason, as `list` and the Tasks panel). Each
# task's last told status is kept in .news.json, so a change is told once, also across restarts.
# A line goes only if its task still says so when it's sent: a status that flickers tells nothing.

NEWS = os.path.join(STORE, ".news.json")
NEWS_SETTLE_MS = 5000          # a line waits this long for others of the same moment
NEWS_KEEP_MS = 6 * 3600000     # undelivered (no Assistant to tell) this long: dropped
QUIET_MS = 20 * 60000          # Working with nothing happening this long: stalled


# ---- what wakes a space's chat (dmalis/shepherdr#1143) -------------------------------------------------------------
# Most of a chat's spend followed a wake it had nothing to do with. rides() is the one list of the news that waits for
# its Assistant's next real wake instead of waking it alone (a setting notice waits too: ride_setting); every other
# line, and every other message, wakes it. A line that waits is kept in RIDING and goes with the next batch typed in, or
# with a prompt of any other kind through the chat's own UserPromptSubmit hook (prompt_news; launch.assistant_ask_wait
# gives it). It is never dropped, for its age or its task going: only a newer word on the same task replaces it. Only a
# chat whose hook has run waits (can_wait): a Codex one, one running from before this and one on another machine are
# told at once. Chosen: the hook; turned down: waiting for the next news alone, which would leave a chat on an old
# setting when the person writes to it.
RIDING = os.path.join(STORE, ".riding.json")  # {"hooked": {terminal: when its hook last ran}, "lines": [waiting]}
ATTENTION_TAG = re.compile(r'<shepherdr-news [^>]*\bneeds="attention"')
PROMPT_ROOM = 9000   # Claude Code keeps a hook's words whole up to 10,000 characters: the rest waits for the next prompt
HOOK_WAIT_S = 1      # the hook's wait for RIDING; held by a pass typing these very lines, it adds nothing
PROMPT_HEAD = "Shepherdr's news that waited for this turn, oldest first. None of it needs an answer on its own:"


# THE one list: the events whose line may wait, each with when it does (its task, its line's words)
RIDING_NEWS = {
    "working-again": lambda t, text: True,
    # a wait Shepherdr handles (checks, a conflict, a start that can't be): late, it is a stall, which wakes
    "waiting": lambda t, text: bool(ATTENTION_TAG.match(text)),
    # nothing unproven, and nothing it found for the developer to hear
    "done": lambda t, text: not (t.get("unproven") or t.get("closed_alone") and str(t.get("summary") or "").strip()),
}


def rides(event, text, t, urgent_now):
    """Whether a news line (its event and words) about task t waits for the next real wake: never an urgent task's."""
    return not urgent_now and event in RIDING_NEWS and RIDING_NEWS[event](t, text)


@contextmanager
def _riding(wait=None):
    """RIDING under its lock, saved when changed; None when the lock isn't free within wait seconds."""
    with durable.Lock(RIDING + ".lock", wait) as lock:
        if not lock.held:
            yield None
            return
        d = json_dict(RIDING)
        d.setdefault("hooked", {})
        d.setdefault("lines", [])
        before = json.dumps(d, sort_keys=True)
        yield d
        if json.dumps(d, sort_keys=True) != before:
            durable.write_json(RIDING, d)


def can_wait(address, k, ride=None):
    """Whether lines for the Assistant at `address` (k: its hc get) may wait for its next wake: here on this machine, a
    CLI whose prompt hook has run in that terminal."""
    ride = json_dict(RIDING) if ride is None else ride
    return bool(k) and "/" not in address and not is_codex(k) and address in (ride.get("hooked") or {})


def _superseded(waiting, x):
    """Whether line x is a newer word on a waiting line's task (as an unsent line is replaced in the outbox)."""
    return (waiting["key"] == x["key"] and not x.get("ask") and x["event"] not in APART
            and (waiting["event"] == x["event"] or x["event"] != "stalled"))


def _is_setting(x):
    """A waiting setting notice (ride_setting's): the one kind that names the terminal it is for."""
    return "to" in x


def _still_for(x, address, k):
    """A setting notice is said only to the chat it was made for, while that chat's label still says what it did: told
    otherwise since (a new session's note), it is dropped."""
    if not _is_setting(x):
        return True
    from .assistant_settings import LABEL
    return x["to"] == address and ((k or {}).get("labels") or {}).get(LABEL) == x["was"]


def ride_setting(address, space, text, was, labels, recorded=()):
    """A setting notice for the Assistant at `address` waiting for its next wake, in place of one still waiting. was: its
    settings label now; labels: what its labels say once it was told; recorded: its Delivery records (layer 10d)."""
    key = f"setting:{address}"
    with _riding() as ride:
        old = next((x for x in ride["lines"] if x["key"] == key), None)
        item = {"key": key, "event": "setting", "space": space, "to": address, "text": text, "was": was,
                "labels": labels, "recorded": [list(r) for r in recorded], "at": old["at"] if old else now()}
        ride["lines"] = [item if x is old else x for x in ride["lines"]] + ([] if old else [item])


def drop_setting(address):
    """No setting notice waits for it any more: set back, or told another way."""
    key = f"setting:{address}"
    if any(x["key"] == key for x in json_dict(RIDING).get("lines") or []):
        with _riding() as ride:
            ride["lines"] = [x for x in ride["lines"] if x["key"] != key]


def _noted(address, lines):
    """The lines that went: a setting notice's labels now say it was told."""
    for x in lines:
        for name, value in (x.get("labels") or {}).items():
            run(["hc", "label", address, f"{name}={value}"])


def _recorded(lines):
    return [tuple(r) for x in lines for r in x.get("recorded") or []]


def prompt_news(terminal, prompt="", emit=None):
    """What the chat's UserPromptSubmit hook adds to a prompt in `terminal`: the lines waiting for its space's chat, in
    the order they came, as many as fit; "" for any other agent. Notes that its hook runs (can_wait). A line leaves
    RIDING only once emit (the hook's answer, written out) has gone through, so a failure on the way loses none: it is
    said again with the next prompt."""
    k = hc_json("get", terminal) if terminal else None
    if not k or not is_assistant(k):
        return ""
    from .assistant_settings import _claim, _typed, _untried
    claimed = []
    with _riding(HOOK_WAIT_S) as ride:
        if ride is None:
            return ""
        ride["hooked"][terminal] = now()
        ride["hooked"] = dict(sorted(ride["hooked"].items(), key=lambda x: x[1])[-50:])
        if str(prompt).lstrip().startswith("/"):
            return ""   # a command of the CLI's own may ask the model nothing: what's added to it would be lost
        mine = {sp: coordinator_in(sp) == terminal for sp in {x["space"] for x in ride["lines"]}}
        taken, stale, size = [], [], 0
        for x in sorted((x for x in ride["lines"] if mine[x["space"]]), key=lambda x: x["at"]):
            if not _still_for(x, terminal, k):
                stale.append(x)
                continue
            if taken and size + len(x["text"]) > PROMPT_ROOM:
                break
            if x.get("recorded") and not _claim(_recorded([x]), terminal, {}, claimed):
                _untried(claimed, {})
                claimed = []
                continue
            taken.append(x)
            size += len(x["text"]) + 1
        ride["lines"] = [x for x in ride["lines"] if x not in stale]
    if not taken:
        return ""
    text = "\n".join([PROMPT_HEAD] + [x["text"] for x in taken])
    try:
        if emit:
            emit(text)
    except Exception:  # nothing went out: all of it is still waiting
        _untried(claimed, {})
        raise
    with _riding(10) as ride:   # (a lock not had: it is said twice, never lost)
        if ride is not None:
            ride["lines"] = [x for x in ride["lines"] if x not in taken]
    try:  # what the lines say went is bookkeeping: its failure never un-says them
        _typed(_recorded(taken), {})
        _noted(terminal, taken)
        try:  # kept for the main machine's home Assistant, as a typed batch is
            from .home import log_news
            news_ = [x for x in taken if not _is_setting(x)]
            if news_:
                log_news([{"at": now(), "space": news_[0]["space"], "folder": news_[0].get("folder"), "to": terminal,
                           "lines": [x["text"] for x in news_]}])
        except Exception:  # never stops the news
            pass
    except Exception:  # never stops the news
        pass
    return text


def cmd_held_news(args):
    """`shepherdr-task _held-news`: an Assistant's UserPromptSubmit hook (Claude Code's JSON on stdin, its answer on
    stdout). It never fails a prompt."""
    def emit(said_):
        sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                            "additionalContext": said_}}, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    try:
        data = json.loads(sys.stdin.read(1 << 20) or "{}")
        prompt_news(os.environ.get("HC_TERMINAL_ID"), data.get("prompt") or "", emit)
    except Exception:  # a hook never fails a prompt
        return


def activity(task, live):
    """When its agent last did something: its session log written, its status changed, a report."""
    times = [task.get("started") or 0, ((task.get("agents") or [{}])[-1] or {}).get("at") or 0,
             (task.get("progress") or {}).get("at") or 0]
    times += [k.get("status_ms") or 0 for k in live]
    log = agent_log(task)
    try:
        times.append(int(os.path.getmtime(log) * 1000) if log else 0)
    except OSError:
        pass
    return max(times)


def stall_of(task, v, live):
    """(mark, words) when a Working task went quiet (QUIET_MS) or is far past its own time left
    (as Shepherdr: its report's minutes, plus as many again, at least 20, gone by); else None.
    The mark says which stall it is: the same one is told once."""
    if v["status"] != "working" or task["state"] != "running" or starting(task):
        return None
    last = activity(task, live)
    p = task.get("progress") or {}
    said = isinstance(p.get("left"), (int, float)) and p.get("at")
    eta, gone = (p["left"] // 60000, (now() - p["at"]) // 60000) if said else (0, 0)
    # dmalis/shepherdr#756: a command its worker runs (a test run, a build) is work until its own limit, which counts
    # apart from the quiet timer: its agent's own words meanwhile never hide a command past it
    cmd = running_cmd.running(live)
    if cmd:
        if now() - last >= QUIET_MS or said and gone > eta + max(eta, 20):
            v["running"] = {"cmd": cmd["cmd"], "since": cmd["since"]}  # the row says so (core/tasks.js)
        return running_cmd.stall(cmd)
    if now() - last >= QUIET_MS:
        return f"quiet:{last}", f"went quiet: nothing for {(now() - last) // 60000} min"
    if said and gone > eta + max(eta, 20):
        return f"late:{p['at']}", f"is far past its time: said {minutes(eta)} left, {minutes(gone)} ago"
    return None


# #114: the stock reason of a wait on a reply ("Waits for your reply") said "your" to whoever read it; news of a wait
# the Assistant handles says it plainly.
WAITS_REPLY = "Waits for a reply"
# the news event of each wait kind (news_state): the person's prompt, a stop, else a wait its Assistant handles
WAIT_EVENTS = {"asks": "needs-you", "stopped": "failed", "reply": "waiting", "attention": "waiting"}


def news_line(s, t, v, event, words=None):
    # SHEP-322: the words name the task by its title; its key rides only in the tag, for commands.
    ref, title = s.ref(t), s.name(t)
    attr = lambda x: str(x).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
    note = " ".join(str(t.get("agents_md") or "").split())
    said = " ".join(str(t.get("summary") or "").split())
    ban = " ".join(str(t.get("ban_landed") or "").split())   # dmalis/shepherdr#730: a ban flag its Assistant landed
    text = {"ready": f"{title} is ready" + (f" · {said}" if said else "") + (f" · {ban}" if ban else "")
                     + (f" · For AGENTS.md: {note}" if note else ""),
            # dmalis/shepherdr#114: news is written for the Assistant, and "needs you" read as the person. A wait it
            # handles first (a question in chat, checks, a conflict, rounds out) is "waiting"; only a prompt on the
            # agent's own screen (a question card, a permission, trust or sign-in) is the person's, and says so.
            "waiting": f"{title} is waiting: {WAITS_REPLY if v.get('why') in (None, '', REASONS['reply']) else v['why']}",
            # Feedback 296b6a2db0: an Assistant offered the person to press Trust in a reviewer's screen for them
            "needs-you": f"{title} needs the person: {v.get('why') or 'Needs you'} · {PERSONS_OWN}",
            "failed": f"{title} failed: {v.get('why') or 'Agent stopped'}",
            "stalled": f"{title} {words}",
            "working-again": f"{title} is working again: {words or (t.get('back') or {}).get('why') or 'its agent is at work again'}",
            # A schedule's run that only had something to say (ready --told): its words, for the space's chat.
            "told": f"{title}, a schedule's run, says: {words}",
            # Its space's "When a task is accepted" command failed (after_accept.py): the task stays done.
            "accept-failed": f"{title} is done, but its \"When a task is accepted\" command failed: {words}",
            # dmalis/shepherdr#576: an older record's merge queue entry no pull request can be named for (queue_owed.py)
            "queue-entry": f"{title} may have an earlier merge queue entry still active: {words}",
            "done": f"{title} is done" + (": merged" if t.get("merged") else
                                          # closed by its Merge setting at ready (waits.py): what it found, for the Assistant
                                          f": nothing to merge, closed by its Merge setting" + (f" · {said}" if said else "")
                                          if t.get("closed_alone") else ": nothing to merge" if t.get("nothing_to_merge")
                                          else ": accepted" if t.get("accepted_at") else "")
                    + (f" · Unproven: {'; '.join(t['unproven'])}" if t.get("unproven") else "")}[event]
    # The wait's kind (attention, reply, stopped, asks) rides along, so the chat tells the Assistant's from the person's
    # (web/shared/needs-you.ts forAssistant).
    kind = f' needs="{attr(v["needs"])}"' if event in ("waiting", "needs-you", "failed") and v.get("needs") else ""
    # dmalis/shepherdr "Needs you 6a": the wait it is about, by the id Herdr keeps for it (wait_record.py)
    w = wait_record.open_wait(t) if event in ("waiting", "failed") else None
    kind += f' wait="{attr(w["id"])}"' if w and w.get("kind") == v.get("needs") else ""
    # Stalls 2d (docs/specs/typed-asks.md): the worker's own `shepherdr-task ask`, its choices in the words
    typed = event == "waiting" and w and w.get("typed") and w.get("kind") == v.get("needs")
    if typed:
        kind += ' ask="typed"'
        text = typed_words(s, t, text)
    if event == "waiting" and w and w.get("kind") == "reply" == v.get("needs"):
        from .asks import hint
        text += hint(ref, w["id"])  # a running Assistant learns the typed answer from the line itself
    # dmalis/shepherdr#119: an urgent task's line says so on its tag (read again when it goes: urgent.first)
    return f'<shepherdr-news task="{attr(ref)}" event="{event}"{kind}{urgent.attr(t)}>{text.replace("<", "‹").replace(">", "›")}</shepherdr-news>'


def typed_words(s, t, text):
    """A typed ask's waiting words (Stalls 2d): its whole question, not the task row's short preview, its choices and
    what its brief said of who decides."""
    q = " ".join(str((t.get("ask") or {}).get("q") or "").split())
    if q:
        text = f"{s.name(t)} is waiting: {q}"
    # #833 (Feedback 60): the worker's --context, its lines joined (one tag)
    context = " / ".join(ln for ln in str((t.get("ask") or {}).get("context") or "").splitlines() if ln.strip())
    text = text + (f" · Context: {context}" if context else "")
    picks = [str(c) for c in ((t.get("ask") or {}).get("choices") or []) if str(c).strip()]
    text = text + (f" · Choices: {' / '.join(picks)}" if picks else "")
    if not (t.get("ask") or {}).get("landing"):
        from .landing import review_left   # dmalis/shepherdr#730: what review it has left, from its own settings
        text += review_left(s, t)
    from .who_decides import ask_words  # dmalis/shepherdr#551: what its brief said, whatever this Assistant's setting
    return text + ask_words(s, t)


ASK_TELL_MS = 20_000  # an ask untold this long (its worker still at work, or another wait shown): told on its own


def ask_line(s, t):
    """feedback 5e26511521: the task's open typed ask told on its own, whatever its task shows now: its worker still
    at work (a fresh status line keeps a conflict "on it"), or another wait (a conflict, failing checks, a stop) holding
    the task's one wait record. Its id is the ask's, which `shepherdr-task answer` takes while the ask is open."""
    ref, a = s.ref(t), t["ask"]
    attr = lambda x: str(x).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
    from .asks import hint
    text = typed_words(s, t, f"{s.name(t)} is waiting: {a.get('q') or ''}")
    w = wait_record.open_wait(t)
    if w and w.get("id") != a["id"]:
        text += f" · Still open, while it also waits on: {w.get('why') or w.get('kind')}"
    text += hint(ref, a["id"])
    return (f'<shepherdr-news task="{attr(ref)}" event="waiting" needs="reply" wait="{attr(a["id"])}" ask="typed"'
            f'{urgent.attr(t)}>{text.replace("<", "‹").replace(">", "›")}</shepherdr-news>')


TYPED_TAG = re.compile(r'<shepherdr-news [^>]*\bask="typed"')  # its opening tag only, never the words


def ask_of(x):
    """The typed ask an outbox line tells, else None: its mark, or, for a line queued before marks (feedback
    5e26511521), its typed waiting line's wait id (a typed wait's id is its ask's)."""
    return x.get("ask") or (x.get("wait") if TYPED_TAG.match(str(x.get("text") or "")) else None)


def untold(t):
    """A schedule's run that ended on ready --told, its words not passed on to its space's chat yet."""
    return t.get("quiet") == "told" and bool(t.get("told")) and not t.get("told_sent")


# Lines that stand apart: neither replaced by a newer word on the same task nor dropped when it moved on.
APART = {"accept-failed", "told", "queue-entry", "ask-closed"}  # ask-closed: dmalis/shepherdr#639


def accept_failed(t):
    """Its "When a task is accepted" command failed and its Assistant wasn't told yet."""
    aa = t.get("after_accept") or {}
    return aa.get("state") == "failed" and not aa.get("told")


def owes(t):
    """Something about task t the news pass still has to tell, which it reads off the task in its list: a run's told
    words, a failed "When a task is accepted" command, a merge queue notice, a closed ask's notices (layer 5: a task
    with any of these is never set aside out of its list, store.Store.set_aside)."""
    return bool(untold(t) or accept_failed(t) or queue_owed.untold(t) or t.get("ask_closed"))


def accept_failure(t):
    from .after_accept import failure_words
    aa = t["after_accept"]
    return failure_words(aa) + (f". All its output: {aa['log']}" if aa.get("log") else "")


def news_state(s, t, live, helpers=()):
    """What news would say of this task now: {status, why, event, stall}, with live = its running agents (helpers:
    its worker's, task_agents)."""
    if t["state"] in ("running", "ready") or (t["state"] == "queued" and t.get("attention")):  # dmalis/shepherdr#706
        v = view(s, t, live, helpers)
    else:
        v = {"status": t["state"] if t["state"] in STATUSES else "todo", "needs": None, "why": None}
    event = {"ready": "ready", "done": "done", "needs": "needs-you"}.get(v["status"])
    if event == "needs-you" and (v["needs"] == "stopped" or str(v.get("why") or "").startswith("Couldn't start")):
        # Stopped by the person themselves (shepherdr-task stop) is no news to their Assistant.
        event = None if v.get("stopped_by") == "you" else "failed"
    elif event == "needs-you" and v["needs"] != "asks":
        event = "waiting"  # #114: the Assistant's to handle first, never "needs you" (as service/compat.ts assistantFirst)
    from .landing import alert_refused
    # #1116: an open landing request, unanswered: late by its own deadline whatever the task shows (Working while its checks
    # run, Ready), so its retry is never skipped
    standing = bool(alert_refused(t, ""))
    stall = late_wait(t, s.ref(t)) if standing else stall_of(t, v, live) if v["status"] == "working" else \
        late_wait(t, s.ref(t)) if event == "waiting" else None
    return v, event, stall


# #883: an open wait its Assistant handles, past its Late after time and not handed up, is late: a stall, told to its
# Assistant once (the mark is the wait and its generation) on the same "stalled" line as a quiet task. The clock never
# makes it the person's: the Assistant settles it, or hands it up when only the person can decide.
LATE_WAIT = ("is late: its wait is past its Late after time. Settle it, or hand it up with shepherdr-task alert if "
             "only the person can decide")


def late_wait(t, ref=None):
    """(mark, words) once the task's open wait is late (assistant_wait.late) and not handed up; else None.
    dmalis/shepherdr#1121: a wait on a condition says what it waits for, whose step that is, since when, and what the
    last check found (the news pass re-checked it just before), never only the generic words."""
    w = wait_record.open_wait(t) or {}
    up = w.get("up")
    handed = isinstance(up, dict) and up and not up.get("settled")
    if handed or not assistant_wait.late(t):
        return None
    mark = f"late-wait:{w['id']}:{w.get('gen', 1)}"
    u = wait_record.open_until(w)
    if not u:
        from .landing import late_words   # a landing decision is the Assistant's to answer, never to hand up
        return mark, late_words(t, ref) or LATE_WAIT
    from .wait_until import owner_words
    return mark, (f"is late: it waits until {wait_record.until_words(u)}, {owner_words(u)}'s step, for "
                  f"{minutes(max(0, now() - (u.get('at') or 0)) // 60_000)}; Shepherdr checked it just now: "
                  f"{u.get('seen') or 'not yet known'}. It wakes its worker on its own once that holds: see whether "
                  "it is stuck, and tell its worker if it can go on without it")


# #965: the developer's own words, typed into an Assistant's message box and never sent, held every message to it for
# hours, and nothing said so. Each pass notes the agents whose messages wait behind such words (typing() says "input":
# its CLI's input line; "chat": the window's chat box), and held_marks keeps a label on each while it lasts, which its
# chat shows ("Held since 13:50 …", web/plugins/chat/held.tsx). Shown only: nothing is typed over the words or cleared.
HELD_LABEL = "shepherdr.held"
TYPED_WORDS = ("input", "chat")
_behind = set()


def behind(address):
    """This pass found messages to address waiting behind words someone typed there and didn't send."""
    _behind.add(address)


def _label(address, value):
    run(["hc", "label", address, f"{HELD_LABEL}={value}"], check=True)  # a failed write raises: tried again next pass


def held_marks(state, at=None):
    """#965: the label set on each agent found held behind typed words this pass (its value: since when, ms, kept while
    it lasts) and taken off once its words are gone (one marked before and not tried this pass is read again, so its
    since never restarts while nothing was sent). state: the news state, which keeps {address: since}."""
    was = state["behind"] if isinstance(state.get("behind"), dict) else {}
    state["behind"] = was
    found, at = set(_behind), now() if at is None else at
    _behind.clear()
    for addr in set(was) - found:
        if typing(addr) in TYPED_WORDS:
            found.add(addr)
    for addr in sorted(found - set(was)):
        try:
            _label(addr, at)
            was[addr] = at
        except Exception:  # never stops the news: told again next pass
            pass
    for addr in sorted(set(was) - found):
        try:
            _label(addr, "")
        except Exception:  # never stops the news
            continue
        was.pop(addr, None)


def respace(s, t, key, outbox, told_in):
    """#965: a task kept with a space that names none ("null": its Assistant's SPACE line found no label) is told
    nowhere: no Assistant has that space. Its space is read again from the Assistant that started it, kept, and its
    lines already queued go there too, on every pass (one whose outbox save was lost is moved again). True when the
    task's space changed."""
    from .launch import real_space, space_of_parent
    changed = False
    if t.get("space") is not None and real_space(t["space"]) is None:
        sp = space_of_parent(t, get=lambda a: hc_json("get", a), tasks=s.data.get("tasks") or [])
        if sp:
            t["space"], s.dirty, changed = sp, True, True
    if real_space(t.get("space")):
        for x in outbox:
            if x.get("key") == key and real_space(x.get("space")) is None:
                x["space"] = told_in(bare(t["space"]))
    return changed


LANDING_AGAIN_MS = 5 * 60_000   # a landing request's retries, at the least this far apart (Late after "right away" too)


def delivery_checked(s, t, ask, space, outbox):
    """#965: the late typed ask's delivery checked (delivery_check.py), kept on its wait as `check`. True: send its line
    again now (until one retry is typed in: ask_wait.retold)."""
    from . import delivery_check as dc
    from .agent_word import RESTING
    from .ask_wait import retold_at, told_at
    from .launch import real_space
    to = coordinator_in(space) if real_space(space) else None
    k = hc_json("get", to) if to else None
    why = typing(to, k) if k and k.get("state") == "live" else None
    found = dc.found(to, k, why, told_at(ask["id"], s.ref(t)))
    queued = any(ask_of(x) == ask["id"] and real_space(x.get("space")) for x in outbox)
    idle = bool(k) and agent_state(k).state is RESTING
    w = wait_record.open_wait(t)
    every = None
    if ask.get("landing"):   # #1116: its Assistant's to answer: asked again each Late after, never only once
        every = max(wait_record.ask_after_ms(settings_for(s, bare(t["space"]))), LANDING_AGAIN_MS)
    chk, again = dc.step(w, found, idle, queued, now(), retold_at(ask["id"]), every)
    if w.get("check") != chk:
        w["check"] = chk
        s.dirty = True
    return again


def late_resend(s, t, mark, space, outbox, key):
    """dmalis/shepherdr#1121: its late line's owner (its space's Assistant) checked and kept on the wait (`late`,
    delivery_check.late_step); the words to add to the line sent once more now, else None."""
    from . import delivery_check as dc
    from .agent_word import RESTING
    from .launch import real_space
    w = wait_record.open_wait(t)
    if not w:
        return None
    to = coordinator_in(space) if real_space(space) else None
    k = hc_json("get", to) if to else None
    live = bool(k) and k.get("state") == "live"
    owner = dc.owner_of(k, typing(to, k) if live else None, live and agent_state(k).state is RESTING)
    queued = any(x.get("key") == key and x.get("stall") == mark for x in outbox)
    at = now()
    changed, again = dc.late_step(w, mark, owner, queued, at,
                                  wait_record.ask_after_ms(settings_for(s, t.get("space"))))
    s.dirty = changed or s.dirty
    if not again:
        return None
    told = (w.get("late") or {}).get("told") or at
    return dc.RESENT.format(ago=minutes(max(0, at - told) // 60_000),
                            owner="was idle at its prompt" if owner == dc.OWNER_IDLE else "was not running")


def news_pass(report, folder=None):
    """Notes each task's status; queues a line for each change worth telling, and sends the lines
    that settled, one message per Assistant. Runs inside the tick lock (scheduler, tick)."""
    try:
        with open(NEWS) as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    seen, outbox, quiet = state.setdefault("seen", {}), state.setdefault("outbox", []), state.setdefault("quiet", {})
    # 3.2.8: news of a task in this computer's own ~ space goes to Everything beside it, which keeps every task's news
    # (once: the overview skips what Everything had itself); the ~ space's Assistant is never told it too.
    here = core_spaces()
    told_in = lambda sp: told_in_space(sp, here)
    current = {}  # key -> (status, stall mark, open wait), to check queued lines against
    # dmalis/shepherdr "Needs you 6a": tasks herdr-core couldn't be asked about this pass. Unknown is no news: their
    # wait records, fields and queued lines stay as they were, and their lines wait for a pass that reads them.
    unknown = set()
    marks = {}  # dmalis/shepherdr#119: key -> urgent now, for every list this pass reads
    stalled, read = {}, set()  # dmalis/shepherdr#488: the stalls found, and the lists read, kept for the app (stalls.py)
    looked = {}  # dmalis/shepherdr#536: what this pass read of each task, for how a stall of it ended (stall_history.py)
    from .overdue import Found
    overdue = Found(full=not folder)  # dmalis/shepherdr#597: every wait this pass read, for the app's overdue list
    from . import wait_until
    facts = wait_until.Facts()  # dmalis/shepherdr#1121: each wait condition's source read once a pass
    for path in store_files(folder):
        d = read_list(path)
        if not d or not os.path.isdir(d.get("folder") or ""):
            continue
        # (a wait still open on a task gone since is closed too: wait_record.track)
        active = any(t.get("state") in ("running", "ready") or accept_failed(t) or untold(t) or queue_owed.untold(t)
                     or wait_record.open_wait(t)
                     or t.get("ask_closed")  # dmalis/shepherdr#639: a closed question still to tell
                     or (t.get("state") == "queued" and t.get("attention"))  # dmalis/shepherdr#706: can't start
                     for t in d.get("tasks") or []) or person_ask.any_untold(d) or person_ask.any_open_setting(d)  # #756, #928
        with Store(locate(d["folder"]), write=active) as s:
            mine = seen.setdefault(s.slug, {})
            read.add(s.slug)
            # The first look at a list only notes how its tasks are: old news isn't news.
            first = "_init" not in mine
            mine["_init"] = True
            # the service reads this list's waits by their records (service/wait-record.ts): it keeps them
            if s.write and s.data.get("wait_records") != 1:
                s.data["wait_records"] = 1
                s.dirty = True
            if s.write:
                person_ask.tell_pass(s)  # dmalis/shepherdr#756: held_pass at this pass's end sends them
            for t in s.data["tasks"]:
                key = f"{s.slug}#{t['id']}"
                if s.write and not t.get("archived"):
                    respace(s, t, key, outbox, told_in)  # #965: a space that names none ("null"), found again
                overdue.seen(s, t)
                if t["state"] in ("running", "ready") and hc_json("ls", "--label", f"shepherdr.task={s.key(t)}") is None:
                    unknown.add(key)
                    continue
                # dmalis/shepherdr#560: its reviewers too (helpers), for a start that holds one
                workers, helpers = task_agents(s.key(t)) if t["state"] in ("running", "ready") else ([], [])
                live = [k for k in workers if agent_running(k)]
                helpers = [k for k in helpers if agent_running(k)]
                # dmalis/shepherdr#1121: what its wait waits for re-checked first: once it holds, its worker is woken
                # (one held answer, gated on this save) and nothing about it is late
                if s.write:
                    try:
                        s.dirty = wait_until.step(s, t, facts) or s.dirty
                    except Exception:  # never stops the news: checked again next pass
                        pass
                v, event, stall = news_state(s, t, live, helpers)
                # dmalis/shepherdr "Needs you 6a": its inferred wait kept here, with its id, generation, first and deadline
                # (wait_record.py); a new question in the same status is a new wait. Not while herdr-core can't be read.
                waited = (wait_record.open_wait(t) or {}).get("id")
                # the ask whose wait is open now (unanswered, or answered and not yet landed): this view reads its words
                w0 = wait_record.open_wait(t) or {}
                asked0 = (t.get("ask") or {}).get("q") if w0.get("typed") and w0.get("id") == (t.get("ask") or {}).get("id") else None
                if s.write:
                    changed, _ = wait_record.track(t, v, live, settings=lambda: settings_for(s, t.get("space")),
                                                   began=lambda: turn_began(t),
                                                   wrote=lambda at: written_since(t, at, wait=(t.get("ask") or {}).get("id"), who=True),
                                                   asked=lambda: bool(last_question(t)))
                    s.dirty = s.dirty or changed
                    w1 = wait_record.open_wait(t) or {}
                    if asked0 and not w1.get("typed") and v.get("why") == fit(" ".join(str(asked0).split())):
                        # Stalls 2d: its ask's wait ended in this pass (someone wrote after it, or its answer landed):
                        # this view's words were the ask's, so the row, the new wait and its news take its worker's
                        # latest words, never the old question again
                        from .agents import last_words, own_line
                        v["why"] = own_line(t) or last_words(t) or wait_record.STOCK[0]
                        if w1 and w1.get("why") != v["why"]:
                            w1["why"] = str(v["why"])[:200]
                            s.dirty = True
                        # Stalls 4b: its mark and class from those same words, so the next pass reads the same wait
                        if wait_record.remark(t, v, live, began=lambda: turn_began(t), asked=lambda: bool(last_question(t))):
                            s.dirty = True
                wait = (wait_record.open_wait(t) or {}).get("id")
                # dmalis/shepherdr#1174: a new reply wait that keeps its settled or parked hold, or has only the stock
                # words right after its answer, is no news: one held back so is told once its words say something
                hush = event == "waiting" and wait_record.quiet_news(wait_record.open_wait(t))
                # Stalls 2d: `shepherdr-task ask` opens its wait between passes, so the wait last told counts too
                told_wait = ((mine.get(str(t["id"])) or {}).get("wait") if "wait" in (mine.get(str(t["id"])) or {}) else waited)
                regen = bool(waited and wait and waited != wait) or bool(told_wait and wait and told_wait != wait)
                seen0 = mine.get(str(t["id"]))
                if (wait and seen0 and "wait" not in seen0 and (wait_record.open_ask(t) or {}).get("id") == wait
                        and not wait_record.answered(wait_record.open_wait(t) or {})):
                    regen = True  # Stalls 2d: told before waits had ids (an older shepherdr-task): a typed ask is new news
                # The Tasks panel reads the store, not the log: why its agent waits (its own status
                # line, its question, its last words), as `list` says it, it shows from here.
                waits = v["why"] if v.get("needs") in ("reply", "asks") else None
                if s.write and t.get("waits") != waits:
                    if waits:
                        t["waits"] = waits
                    else:
                        t.pop("waits", None)
                    s.dirty = True
                # Keep the address in the existing trust_ask field while the startup prompt waits.
                startup = startup_asked([*live, *helpers], t) if v.get("needs") == "asks" else None
                trust = startup[0] if startup else None
                if s.write and t.get("trust_ask") != trust:
                    if trust:
                        t["trust_ask"] = trust
                    else:
                        t.pop("trust_ask", None)
                    s.dirty = True
                # #995: its question or permission held on the chat's card while its agent reads
                # working (Codex, until its hook returns): Needs you in the Tasks panel too.
                held = next((k["address"] for k in live if status_word(k) != "blocked" and asking(k)), None) \
                    if v.get("needs") == "asks" else None
                if s.write and t.get("held_ask") != held:
                    if held:
                        t["held_ask"] = held
                    else:
                        t.pop("held_ask", None)
                    s.dirty = True
                # #1082: Ready through a turn nobody asked for (a compaction, a toast): Ready in the Tasks panel too.
                unasked = v["status"] == "ready" and any(status_word(k) == "working" for k in live)
                if s.write and bool(t.get("unasked_turn")) != unasked:
                    if unasked:
                        t["unasked_turn"] = True
                    else:
                        t.pop("unasked_turn", None)
                    s.dirty = True
                # Quiet on its own background work (SHEP-53): Working in the Tasks panel too.
                if s.write and bool(t.get("own_work")) != bool(v.get("own_work")):
                    if v.get("own_work"):
                        t["own_work"] = True
                    else:
                        t.pop("own_work", None)
                    s.dirty = True
                # dmalis/shepherdr#756: quiet, but its worker runs a command (stall_of): "Running <command> since <time>"
                if s.write and t.get("running") != v.get("running"):
                    if v.get("running"):
                        t["running"] = v["running"]
                    else:
                        t.pop("running", None)
                    s.dirty = True
                # feedback 5e26511521: an open typed ask, told only while its task runs and the person didn't stop it
                # (`answer` refuses it then; it comes back once the task runs again). A crash or a usage limit keeps it:
                # its answer is kept for the task's next agent
                ask = wait_record.open_ask(t) if t.get("state") == "running" and t.get("stopped_by") != "you" else None
                cur = {"status": v["status"], "why": v.get("why"), "stall": stall[0] if stall else None, "wait": wait,
                       # Stalls 2d: a wait the Assistant answered (shepherdr-task answer) is no news any more
                       "answered": bool(wait_record.answered(wait_record.open_wait(t))),
                       # feedback 5e26511521: the typed ask still open, whatever wait the task shows
                       "ask": (ask or {}).get("id")}
                current[key] = cur
                if stall:
                    stalled[key] = stall
                overdue.task(s, t, v)
                looked[key] = stall_history.seen(t, v)
                marks[key] = urgent.urgent_now(t)
                prev = mine.get(str(t["id"]))
                mine[str(t["id"])] = {"status": cur["status"], "stall": cur["stall"] or (prev or {}).get("stall"),
                                      **({"needs": v["needs"]} if v.get("needs") else {}),
                                      **({"event": event} if v["status"] == "needs" and event else {}),
                                      **({"wait": wait} if wait else {}),
                                      **({"untold": wait} if hush and wait else {}),
                                      # feedback 5e26511521: the open ask last told, so it is told once on its own
                                      **({"ask": (prev or {})["ask"]} if ask and (prev or {}).get("ask") == ask["id"] else {})}
                # Its "When a task is accepted" command failed (after_accept.py): told once, even on a first look.
                failed = s.write and accept_failed(t)
                if failed:
                    t["after_accept"]["told"] = True
                    s.dirty = True
                # A schedule's run that only had something to say (3.2): its words go to its space's chat, once.
                told = s.write and untold(t)
                if told:
                    t["told_sent"] = now()
                    s.dirty = True
                # dmalis/shepherdr#576: an earlier merge queue entry no pull request can be named for, told once, even
                # on a first look (queue_owed.py)
                unnamed = s.write and queue_owed.untold(t) and bool(t.get("space")) and not t.get("archived")
                if unnamed:
                    t[queue_owed.NOTICE]["told"] = now()
                    s.dirty = True
                # dmalis/shepherdr#745: held after one that ended without merging: how to settle it, told once, even on
                # a first look or when an earlier cause's wait was told (its wait record keeps that one's id)
                settle = s.write and bool(t.get("space")) and not t.get("archived") and queue_stall.untold_settle(t)
                if settle:
                    s.dirty = True
                # Stalls 2d: a typed ask is news even on a first look (its ask command opened it: never old news)
                # (feedback 5e26511521: also one another wait hides: it is told on its own below)
                asked = first and bool(ask)
                # #883: a wait already late is news even on a first look: its Assistant is nudged once, never only marked
                late = first and bool(stall) and str(stall[0]).startswith("late-wait:")
                # dmalis/shepherdr#639: an ask that closed unanswered is never silent, even once its task is archived:
                # its worker hears why, its Assistant gets the question (ask_closed.py)
                if s.write and t.get("space"):
                    ask_closed.tell(s, t, live, outbox, state, {"key": key, "space": told_in(bare(t["space"])), "status": v["status"],
                                    "folder": os.path.basename(s.loc["folder"]), "urgent": marks[key]})
                if (first and not failed and not told and not asked and not unnamed and not settle and not late) or t.get("archived") or not t.get("space"):
                    continue
                lines = [("told", news_line(s, t, v, "told", t["told"]))] if told else []
                if failed:
                    lines.append(("accept-failed", news_line(s, t, v, "accept-failed", accept_failure(t))))
                if unnamed:
                    lines.append(("queue-entry", news_line(s, t, v, "queue-entry", queue_owed.news_words(s.ref(t)))))
                if settle:
                    lines.append(("waiting", news_line(s, t, v, "waiting")))  # its why: the settle words (note())
                # Taken back to work after it said ready (back_to_work(), busy_again()): told as it happens.
                # Its agent took up what needed the person (failing checks: on_it()) too.
                wait_cleared = (prev or {}).get("status") == "needs" and (prev or {}).get("needs") in ("asks", "reply")
                if v["status"] == "working" and ((prev or {}).get("status") in ("ready", "merging")
                                                 or (prev or {}).get("needs") == "attention" and t.get("attention")
                                                 or wait_cleared):
                    event = "working-again"
                # A schedule's run that ended quietly (ready --nothing / --told) is no "done" news: nothing, or its own words.
                # #114: a wait that changes hands (its Assistant's, the person's prompt, a stop) is news too, though it
                # still reads Needs-you status: else a prompt after a wait on a reply never reaches the Assistant.
                # A record from before #114 has no event: its wait's kind says which it was.
                was = (prev or {}).get("event") or WAIT_EVENTS.get((prev or {}).get("needs"))
                handed = v["status"] == "needs" and (prev or {}).get("status") == "needs" and was not in (None, event)
                # A new question in the same status (a new wait, wait_record.py) is news again.
                again = regen and event in ("waiting", "failed") and was == event
                # dmalis/shepherdr#1174: a wait held back from news (hush) is told once it says something
                again = again or bool(event == "waiting" and wait and (prev or {}).get("untold") == wait)
                if event and ((prev or {}).get("status") != v["status"] or handed or again) and not t.get("quiet") \
                        and not (settle and event == "waiting") and not hush:  # #745: its settle line is that line
                    words = "its earlier question or wait has cleared" if event == "working-again" and wait_cleared else None
                    lines.append((event, news_line(s, t, v, event, words)))
                # #965: late while its Assistant rests: what became of its question is kept on its wait, and an idle
                # Assistant that has it (or lost it) gets the same question once more, under its id (before the
                # stall line, which a newer line of the task would replace in the outbox)
                retry = None
                if s.write and ask and wait == ask["id"] and stall and str(stall[0]).startswith("late-wait:") \
                        and delivery_checked(s, t, ask, told_in(bare(t["space"])), outbox):
                    retry = ask_line(s, t)  # its outbox line says so (retry), and its delivery is kept apart
                    lines.append(("waiting", retry))
                late_again = None
                if stall and stall[0] != (prev or {}).get("stall"):
                    lines.append(("stalled", news_line(s, t, v, "stalled", stall[1])))
                    if s.write and str(stall[0]).startswith("late-wait:") and wait_record.open_wait(t):
                        from .delivery_check import late_told
                        s.dirty = late_told(wait_record.open_wait(t), stall[0], now()) or s.dirty
                elif s.write and stall and str(stall[0]).startswith("late-wait:") and retry is None \
                        and not (ask and wait == ask["id"]) and not t.get("quiet"):
                    # dmalis/shepherdr#1121: told already; its Assistant idle or gone a Late after later: once more,
                    # the same line under the same mark (#965 does this for a typed ask, above)
                    again = late_resend(s, t, stall[0], told_in(bare(t["space"])), outbox, key)
                    if again:
                        late_again = news_line(s, t, v, "stalled", stall[1] + again)
                        lines.append(("stalled", late_again))
                # dmalis/shepherdr#45: a prompt herdr-core told its Assistant about, answered (answered.py)
                answered = prompt_answered(t, v, live)
                if answered:
                    lines.append(("working-again", news_line(s, t, v, "working-again", answered)))
                # feedback 5e26511521: an open typed ask is told on its own when nothing else told it (its worker still
                # at work, or another wait shown: a conflict "on it" read Working for an hour), and told again beside
                # each later wait that hides it, so that wait's news never stands in for the question
                typed = any(ev == "waiting" and TYPED_TAG.match(text) for ev, text in lines)
                # told before this pass: its own line, or its wait told as Needs you (a record from before this)
                told = (prev or {}).get("ask") == (ask or {}).get("id") or (
                    (prev or {}).get("wait") == (ask or {}).get("id") and (prev or {}).get("status") == "needs")
                apart = None
                if ask and not typed and not t.get("quiet") and (
                        not told and now() - (ask.get("at") or 0) >= ASK_TELL_MS
                        or wait != ask["id"] and any(ev in ("waiting", "failed") for ev, _ in lines)):
                    apart = ask_line(s, t)
                    lines.append(("waiting", apart))
                    typed = True
                if ask and typed:
                    mine[str(t["id"])]["ask"] = ask["id"]
                for ev, text in lines:
                    # A newer word on the same task replaces one not sent yet.
                    # A failed command's line stands apart: it neither replaces nor is replaced.
                    # feedback 5e26511521: a typed ask's line is replaced only by a newer line of that same ask, and
                    # one told on its own (ask_line) replaces nothing else
                    mark = ask["id"] if ask and TYPED_TAG.match(text) else None
                    outbox[:] = [x for x in outbox if not (x["key"] == key and not APART & {ev, x["event"]}
                                                           and (x["event"] == ev or ev != "stalled")
                                                           and ask_of(x) in ((mark,) if text is apart else (None, mark)))]
                    outbox.append({"key": key, "space": told_in(bare(t["space"])), "folder": os.path.basename(s.loc["folder"]), "event": ev, "status": v["status"],
                                   "stall": stall[0] if ev == "stalled" else None, "text": text, "at": now(), "urgent": marks[key],
                                   **({"retry": True} if (retry is not None and text is retry)
                                      or (late_again is not None and text is late_again) else {}),
                                   **({"ride": True} if rides(ev, text, t, marks[key]) else {}),
                                   **({"ask": mark, "wait": mark} if mark else
                                      {"wait": wait} if wait and ev in ("waiting", "failed") else {})})
            ids = {str(t["id"]) for t in s.data["tasks"]}
            for k in [k for k in mine if k not in ids and k != "_init"]:
                mine.pop(k)
            overdue.schedules(s)
    report.setdefault("news", [])
    # Still true? A line whose task moved on since (or was removed) goes unsaid.
    def holds(x):
        c = current.get(x["key"])
        if ask_of(x):
            # feedback 5e26511521: a typed ask's line holds while that ask is open, whatever its task shows now; one a
            # pass didn't read (another folder's, a list not read) waits, unsent, for a pass that reads it
            return c.get("ask") == ask_of(x) if c else bool(folder) or x["key"] in unknown
        if (folder and c is None) or x["event"] in APART or x["key"] in unknown:
            return True  # another folder's task: not looked at this time; a failed command's line is news either way
        # dmalis/shepherdr "Needs you 6a": a line about a wait a newer one replaced, or one that closed, goes unsaid
        if c and x.get("wait") and (c.get("wait") != x["wait"] or c.get("answered")):
            return False
        return bool(c) and (c["stall"] == x["stall"] if x["event"] == "stalled" else c["status"] == x["status"])
    # (a typed ask's line keeps while its ask is open: holds() drops it once it is over, feedback 5e26511521)
    outbox[:] = [x for x in outbox if holds(x) and (ask_of(x) or ask_closed.kept(x, now(), NEWS_KEEP_MS))]
    try:
        from .ask_wait import confirm
        confirm(now())  # a typed ask an Assistant was started again with: delivered once it took it up
    except Exception:  # never stops the news
        pass
    waiting_for = [x["space"] for x in json_dict(RIDING).get("lines") or []]  # #1143: lines held for a wake
    for space in dict.fromkeys([x["space"] for x in outbox] + waiting_for):
        batch = [x for x in outbox if x["space"] == space and x["key"] not in unknown
                 and not (ask_of(x) and x["key"] not in current)]  # (an ask's line: only once a pass read its task)
        if not batch and space not in waiting_for:
            continue
        if batch and now() - min(x["at"] for x in batch) < NEWS_SETTLE_MS:
            continue
        to = coordinator_in(space)
        if not to and batch:
            try:  # layer 7's outbox: a typed ask here is held, "no live Assistant reachable", visible to its worker
                from .ask_outbox import unreachable
                unreachable(batch)
            except Exception:  # never stops the news
                pass
        k = hc_json("get", to) if to else None
        batch = [x for x in batch if ask_closed.can_send(x, k)]  # dmalis/shepherdr#639: never into the held queue
        # dmalis/shepherdr#653: one its Assistant's session already carries (a restart took it, the save after failed)
        done = ask_closed.already_told(batch, k)
        try:  # layer 9b (7b's follow-up): a typed ask whose question went in already, its pass ended before the save
            from .ask_outbox import went
            done += [x for x in went(batch) if x not in done]
        except Exception:  # never stops the news
            pass
        if done:
            ask_closed.sent(state, done, True, now())
            outbox[:] = [x for x in outbox if x not in done]
            batch = [x for x in batch if x not in done]
        if not batch and space not in waiting_for:
            continue
        # layer 7's outbox (switch on): no typed ask's line is typed before its row is committed; one not recorded
        # waits in the outbox for the next pass
        try:
            from . import ask_outbox
            unrecorded = ask_outbox.before_send(batch)
        except Exception:  # never stops the news
            unrecorded = []
        batch = [x for x in batch if x not in unrecorded]
        with _riding() as ride:
            # #1143: a line that needn't wake it (rides()) is queued first, whether or not the rest goes out now, so
            # the person's next turn carries it as well as this send
            if to and can_wait(to, k, ride):
                for x in batch:
                    if x.get("ride"):
                        ride["lines"] = [h for h in ride["lines"] if not _superseded(h, x)] + [x]
                outbox[:] = [x for x in outbox if not (x in batch and x.get("ride"))]
                batch = [x for x in batch if not x.get("ride")]
                if not batch:
                    continue
            if not to:
                continue
            ride["lines"] = [x for x in ride["lines"] if x["space"] != space or _still_for(x, to, k)]
            # what waited goes with this one, older than every line in it
            waiting = sorted((x for x in ride["lines"] if x["space"] == space and not any(_superseded(x, n) for n in batch)),
                             key=lambda x: x["at"])
            if not batch and not waiting:
                continue
            # dmalis/shepherdr#119: urgent tasks' lines first, each marked as its task is now, led by what urgent means
            # for a running chat not told yet
            batch = urgent.first(batch, marks, k)
            lead = urgent.lead(k, batch)
            if lead and any(f'name="{urgent.KEY}"' in x["text"] for x in waiting):
                lead = None   # its row waits already
            # dmalis/shepherdr#646: a closed question's line never goes to the held queue (a shell found in front after all);
            # nor, switched on, a typed ask's (layer 7: the held queue drops it with its terminal or after six hours)
            keep = ask_closed.never_held(batch)
            try:
                from .ask_outbox import never_held
                keep += never_held(batch)
            except Exception:  # never stops the news
                pass
            from .assistant_settings import _claim, _typed, _untried
            refused = []   # a waiting line whose delivery claim a save refused stays waiting: the rest still goes
            while True:
                sendable = [x for x in waiting if x not in refused]
                if not batch and not sendable:
                    got = False
                    break
                # in the order they came, urgent tasks' lines first
                lines = [x for x in batch if x.get("urgent")] + sorted(
                    sendable + [x for x in batch if not x.get("urgent")], key=lambda x: x["at"])
                # what waits is never the held queue's (it drops what it holds): it stays waiting until it really went
                unheld = [part for x in sendable for part in x["text"].split("\n")] + [x["text"] for x in keep]
                records, claimed, bad, more = _recorded(sendable), [], [], {}
                if records:
                    def claim(sendable=sendable, claimed=claimed, bad=bad):
                        for x in sendable:
                            if x.get("recorded") and not _claim(_recorded([x]), to, report, claimed):
                                bad.append(x)
                                return False
                        return True
                    more["claim"] = claim
                got = news_send(to, "\n".join(([lead[0]] if lead else []) + [x["text"] for x in lines]), unheld=unheld, **more)
                if records:
                    if got in (True, "restarted"):
                        _typed(records, report)
                    else:
                        _untried(claimed, report)
                if not got and bad and (batch or len(sendable) > 1):
                    refused += bad
                    continue
                break
            if got:
                # (a shell found in front after all: what waited stays, only the batch went to the held queue)
                held = got == "held"
                went = [] if held else sendable
                ride["lines"] = [x for x in ride["lines"] if x["space"] != space or x in waiting and x not in went]
                _noted(to, went)
                urgent.told(to, lead)
                ask_closed.sent(state, batch, got, now())  # dmalis/shepherdr#639: its notices leave their tasks next pass
                from .ask_wait import told as ask_told
                ask_told(batch, got, now())  # a typed ask's line typed in: wait-for <its id> says delivered
                # held: what was held leaves the outbox; a closed question's line stays there, its one way to its Assistant
                batch = [x for x in batch if not (held and x in keep)]
                outbox[:] = [x for x in outbox if x not in batch]
                told_ = [x for x in lines if x in went or x in batch]
                report["news"].append({"to": to, "lines": [x["text"] for x in told_]})
                # Kept for the main machine's home Assistant, which keeps every machine's overview.
                try:
                    from .home import log_news
                    log_news([{"at": now(), "space": space, "folder": next((x["folder"] for x in told_ if x.get("folder")), None),
                               "to": to, "lines": [x["text"] for x in told_]}])
                except Exception:  # never stops the news
                    pass
                # Read before the news: a <no-reply> to it leaves it read (news_read()).
                # (its own name: `read` is the lists this pass read, which keep() and record() take below)
                turn_read = (k.get("labels") or {}).get(READ) if k else None
                if k and str(turn_read) == str(k.get("turn")) and to not in quiet:
                    quiet[to] = {"turn": k.get("turn"), "at": now()}
    # Settings changed for a space: its running Assistant told once, in one message (assistant_settings.py).
    try:
        from .assistant_settings import settings_pass
        settings_pass(report, quiet)
    except Exception as e:  # never stops the news
        report["settings_error"] = str(e)
    # Reactions changed for a space: every other running agent its hook taught told once (reactions.py).
    try:
        from .reactions import reactions_pass
        reactions_pass(report, quiet)
    except Exception as e:  # never stops the news
        report["reactions_error"] = str(e)
    news_read(quiet)
    # dmalis/shepherdr#653: what was sent (an Assistant restarted with its ask-closed line, TOLD) is saved before the
    # held queue's own work, which may fail: never sent again from the outbox
    _save_news(state)
    held_pass(report)
    try:
        held_marks(state)  # #965: messages held behind typed words, said in that agent's chat
    except Exception as e:  # never stops the news
        report["held_marks_error"] = str(e)
    _save_news(state)
    # dmalis/shepherdr#488: the stalls found this pass, for the app's quiet stall view (stalls.py). Last, once the news
    # and its outbox are saved: slow or failing, it never holds up or undoes what was sent
    try:
        from .stalls import keep
        overdue.machine()  # dmalis/shepherdr#597: the held messages left after held_pass, and the reviewers' watch
        keep(stalled, read, unknown, overdue)
        if overdue.error:
            report["waits_error"] = overdue.error
    except Exception as e:  # never stops the news
        report["stalls_error"] = str(e)
    # dmalis/shepherdr#536: the same stalls as episodes, for `shepherdr-task stalls` (stall_history.py). After the view: a
    # failure here never stops the news or the view
    try:
        stall_history.record(stalled, read, unknown, looked)
    except Exception as e:  # never stops the news
        report["stall_history_error"] = str(e)


READ = "shepherdr.chat.read"  # the Assistant's turn last read (mods/chat/unread.js)
NO_REPLY = re.compile(r"^\s*(?:<hc\s+no-reply\b[^>]*/>|</?no-reply\b[^\n]*)\s*$")


def news_read(quiet):
    """Unread is a new turn of the Assistant's (mods/chat/unread.js). News it answered only with
    <no-reply> shows nothing, so it isn't new: an Assistant read before the news is read after
    it too. quiet = {address: {turn, at}}, the ones told while read; done ones leave it."""
    for addr, q in list(quiet.items()):
        k = hc_json("get", addr) or {}
        if k.get("state") != "live" or now() - q["at"] > 30 * 60000:
            quiet.pop(addr)
            continue
        if status_word(k) == "working" or (k.get("turn") or 0) <= (q.get("turn") or 0):
            continue
        quiet.pop(addr)
        if str((k.get("labels") or {}).get(READ)) != str(q["turn"]):
            continue  # read since, or changed by someone else
        log = session_of((k.get("foreground") or {}).get("pid") or "")[1] if (k.get("foreground") or {}).get("pid") else None
        for d in reversed(log_tail(log, 65536)):
            if from_person(d) is not None:
                break
            text = said(d)
            if text is None or not text:
                continue
            if all(NO_REPLY.match(line) for line in text.split("\n") if line.strip()):
                run(["hc", "label", addr, f"{READ}={k.get('turn')}"])
            break


# dmalis/shepherdr#1172 (item 8): herdr-core refuses a send while its agent's program is still starting ("t8 is still
# starting: its output has not settled"): nothing was typed, and it can go once the start settles. Told by hc's words,
# as the service tells it (core/send.js stillStarting, dmalis/shepherdr#921): held, never a failure the sender retries.
STILL_STARTING = re.compile(r"\bis still starting: its output has not settled\b")


def still_starting(r):
    """Whether hc's answer r (a finished hc send) is its refusal of an agent still starting."""
    return getattr(r, "returncode", 0) != 0 and bool(STILL_STARTING.search(f"{getattr(r, 'stdout', '') or ''}\n{getattr(r, 'stderr', '') or ''}"))


def news_send(address, text, check=True, unheld=(), mark=None, for_task=None, claim=None, refused=None):
    """Delivers news with herdr-core's own send (paste + Enter), only while the agent is idle: never pushed into a turn
    (no key of its own, AGENTS.md "Nothing that risks a ban"). Not as a message from this terminal: no <hc from>.
    False when it can't take it now (it works, a dialog of its own is open, or the person is writing to it:
    typing()): tried again next time. check=False: typing() was just asked. Never typed into a terminal
    whose agent isn't in front (SHEP-324: not_typed()): then "restarted" (an Assistant started again with it as its first
    message: delivered, #653) or "held" (held, not delivered: dmalis/shepherdr#639), the lines `unheld` never held
    (dmalis/shepherdr#646: the caller keeps them). mark: the held one's (held_marks, dmalis/shepherdr#741). claim: asked
    right before the paste, once every check passed (layer 10d: a recorded try kept as unknown, fan_send.trying), and
    before an exited Assistant is started again with it (its first message: a handoff is a try too); falsy, nothing is
    pasted or handed over (False). A claimed paste whose hc never started is False: nothing reached the agent."""
    k = hc_json("get", address)
    f = front(k)
    if f == "shell":
        if claim is not None and not claim():
            return False
        got = not_typed(address, text, "news", k, unheld, mark=mark, for_task=for_task)
        return "restarted" if str(got or "").startswith("restarted:") else "held" if got else False
    if f != "agent":
        return False
    why = typing(address, k) if check else None
    if why:
        if why in TYPED_WORDS:
            behind(address)  # #965: said in its chat while it lasts (held_marks)
        return False
    if waits_for_news(k):
        return False
    if asking(k):
        return False  # Stalls 2d: a question or permission its chat hook holds (#995): never pasted onto it
    env = {k: v for k, v in os.environ.items() if k != "HC_TERMINAL_ID"}
    guard(["hc"])
    if claim is not None and not claim():
        return False
    from .ask_closed import sent_to
    sent_to(text, address)  # dmalis/shepherdr#653: its notices are for this agent
    try:
        r = subprocess.run(["hc", "send", address, text], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    except OSError:
        if claim is None:
            raise
        return False   # hc never started: its claimed try goes back to owed (the caller's), never left as maybe sent
    if refused is not None and still_starting(r):
        refused.append("starting")
    return r.returncode == 0


def busy(k):
    """A live agent in the middle of a turn: Shepherdr's own news waits until it's idle."""
    return agent_state(k).state is WORKING


def waits_for_news(k):
    """An agent turning, at a prompt, or before it took its first message can't take news yet."""
    return agent_state(k).state in NOT_YET


# ---- Codex mid-turn (#1227) -------------------------------------------------------------------
# A message pasted into Codex while it works can sit in its input box unsent ("tab to queue message"), at times
# missing its first letter, and hc send says nothing of it. So nothing automatic goes to a working Codex: it
# waits until the turn ends (as Codex's own queue would). Nothing presses its keys after a send.

def is_codex(k):
    k, st = k or {}, (k or {}).get("status")
    return (k.get("labels") or {}).get("shepherdr.agent") == "codex" or (isinstance(st, dict) and "codex" in str(st.get("app") or ""))


def codex_busy(k):
    """A live Codex in the middle of a turn: what's sent to it now waits."""
    return is_codex(k) and agent_state(k).state is WORKING


# ---- the person's message to a working agent (SHEP-329) ---------------------------------------
# herdr-core's own send (paste + Enter) and nothing else: no Ctrl+Enter, Esc or Tab of Shepherdr's own (AGENTS.md
# "Nothing that risks a ban"). Claude Code queues a message typed mid-turn itself and reads it when its turn allows;
# Codex takes it mid-turn by itself.


def person_send(address, text):
    """The person's message to an agent (shepherdr-task reply): sent now with herdr-core's send. Held only while the person
    writes in that agent's own box (typing()), or another program than its agent is in front. Returns
    "sent", "held", NO_AGENT (a plain shell is in front: nothing typed, the caller restarts it) or None (hc refused it)."""
    k = hc_json("get", address)
    f = front(k)
    if f == "shell":
        return NO_AGENT
    from .send_gate import held as gate_holds  # layer 9c: starting or asking, never typed (switch safe-delivery)
    if f == "other" or typing(address, k) or gate_holds(k):
        hold(address, text)
        return "held"
    r = run(["hc", "send", address, text])
    if still_starting(r):
        hold(address, text)   # item 8: its agent is still starting: goes once it has begun, never a failure
        return "held"
    if r.returncode != 0:
        return None
    return "sent"


GATED = "gated"   # plain_send's last read: the send gate holds it now (layer 9d); nothing was typed or kept


def plain_send(address, text, mark=None, for_task=None, refused=None):
    """An agent's message (hc send) to `address`, herdr-core's send alone. Never typed into a terminal whose agent isn't
    in front (SHEP-324: not_typed()): then "kept" (dmalis/shepherdr#741: held for its task's next agent, not
    delivered; truthy, as before) or "restarted:<address>" (an Assistant started with it), else False. GATED: its
    agent, read right before the send, is starting or asking (the send gate, switch safe-delivery): nothing typed, and
    the caller holds it."""
    k = hc_json("get", address)
    f = front(k)
    if f == "shell":
        return not_typed(address, text, "send", k, mark=mark, for_task=for_task) or False
    if f != "agent":
        return False
    from .send_gate import held as gate_holds  # layer 9d: the gate on the last read, right before it types
    if gate_holds(k):
        return GATED
    from .ask_closed import sent_to
    sent_to(text, address)  # dmalis/shepherdr#653: a notice of Herdr's in it is for this agent, unless it went before
    r = run(["hc", "send", address, text])
    if refused is not None and still_starting(r):
        refused.append("starting")
    return r.returncode == 0


# ---- the person is writing ------------------------------------------------------------------
# Nothing automatic is typed into an agent while the person writes to it (HERD-71): news,
# the overview, GitHub news, another Assistant's words, a task's messages. They
# wait until the person has sent or cleared what they wrote, then go as one message. Writing is
# its chat box holding unsent words (mods/chat labels the terminal shepherdr.typing=<ms>, again each
# minute while they stay, removed once they're gone), or the CLI's own input line holding text
# typed in its terminal (read off the screen: the CLI's dim placeholder or suggestion isn't
# theirs). hc send itself also waits until no key went in for ~3 s.

TYPING = "shepherdr.typing"
TYPING_KEEP_MS = 5 * 60000     # unsent words untouched this long hold nothing any more
# The person's last message to an agent: the web chat labels its task worker's terminal shepherdr.said=<ms> as it
# sends (service/actions.ts saidTo; dmalis/shepherdr#741: their message carries a stopped task's review wake on).
SAID = "shepherdr.said"
HELD = os.path.join(STORE, ".held.json")  # {address: [{text, how, at}]}: held_pass sends them
ESCAPES = re.compile(r"\x1b(?:\[([0-9;:?<=>!]*)[ -/]*([@-~])|\][^\x07\x1b]*(?:\x07|\x1b\\)|P[^\x1b]*\x1b\\|[()*+][0-9A-Za-z]|.)"
                     r"|[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]|[\r\n]|[^\x1b\x00-\x1f\x7f]+", re.S)
PROMPT = re.compile(r"^\s*[❯›>]\s")   # Claude Code's input line, Codex's
RULE = re.compile(r"^\s*[─━]{8,}")     # Claude Code's box edge


def screen_raw(address, there=None):
    """Its screen as herdr-core repaints it for a watcher (hc attach --observe: never types or
    resizes), colors and all; '' when it can't be read. there: runs a command on its machine
    (machines.py's routes)."""
    if there:
        return there(["sh", "-c", 'hc attach --observe "$1" </dev/null 2>/dev/null & p=$!; sleep 1; kill $p 2>/dev/null; wait $p 2>/dev/null; true',
                      "sh", address]).stdout or ""
    guard(["hc"])
    env = {k: v for k, v in os.environ.items() if k != "HC_TERMINAL_ID"}
    p = subprocess.Popen(["hc", "attach", "--observe", address], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out, start, last = b"", time.time(), None
    try:
        while time.time() - start < 3:
            if select.select([p.stdout], [], [], 0.15)[0]:
                b = os.read(p.stdout.fileno(), 65536)
                if not b:
                    break
                out, last = out + b, time.time()
            elif last and time.time() - last > 0.25:
                break  # the repaint is all there
    finally:
        p.kill()
        p.wait()
    return out.decode("utf-8", "replace")


def screen_rows(raw):
    """A repaint's rows: {row: {col: (char, dim)}}. Only what a repaint uses: text, line ends,
    cursor moves, clears and SGR's dim."""
    rows, row, col, dim = {}, 0, 0, False
    for m in ESCAPES.finditer(raw):
        s, op = m.group(0), m.group(2)
        if s[0] == "\x1b":
            if op == "m":
                ps, i = (m.group(1) or "0").replace(":", ";").split(";"), 0
                while i < len(ps):
                    if ps[i] in ("38", "48", "58"):  # a color: 38;5;n or 38;2;r;g;b
                        i += 3 if ps[i + 1:i + 2] == ["5"] else 5
                        continue
                    dim = True if ps[i] == "2" else False if ps[i] in ("", "0", "22") else dim
                    i += 1
            elif op in ("H", "f") and not (m.group(1) or "").startswith("?"):
                a = (m.group(1) or "").split(";")
                row, col = int(a[0] or 1) - 1, int(a[1] or 1) - 1 if len(a) > 1 and a[1] else 0
            elif op == "G":
                col = int(m.group(1) or 1) - 1
            elif op == "J" and m.group(1) in ("2", "3"):
                rows = {}
        elif s == "\r":
            col = 0
        elif s == "\n":
            row, col = row + 1, 0
        elif s[0] >= " ":
            line = rows.setdefault(row, {})
            for ch in s:
                line[col] = (ch, dim)
                col += 1
    return rows


def typed_input(raw):
    """What the person typed in an agent CLI's input line on this screen (Claude Code's ❯ box,
    Codex's ›): the bottom-most prompt line and the lines under it, without the CLI's dim
    placeholder or suggestion. '' when it's empty or there's none."""
    rows = screen_rows(raw)
    text = {r: "".join(ch for _, (ch, _) in sorted(line.items())).replace("\xa0", " ") for r, line in rows.items()}
    marks = [r for r in sorted(rows) if PROMPT.match(text[r])]
    if not marks:
        return ""
    top, out = marks[-1], []
    for r in range(top, max(rows) + 1):
        if r != top and (RULE.match(text.get(r, "")) or not text.get(r, "").strip()):
            break
        cs = sorted(rows.get(r, {}).items())
        if r == top:
            cs = cs[PROMPT.match(text[r]).end():]
        out.append("".join(ch for _, (ch, dim) in cs if not dim))
    return "\n".join(out).strip()


def screen_text(raw):
    """A repaint's (screen_raw's) visible text, one line per row."""
    rows = screen_rows(raw)
    if not rows:
        return ""
    line = lambda r: "".join(r.get(c, (" ", False))[0] for c in range(max(r) + 1)) if r else ""
    return "\n".join(line(rows.get(i, {})).replace("\xa0", " ") for i in range(max(rows) + 1))


def screen_asks(address, k):
    """dmalis/shepherdr#741: its screen asks the person now, whatever its status says: a trust, sign-in or permission
    screen, its CLI's own menu, or any numbered choice with its cursor and no input line after it. Herdr's own notice
    (a review wake) waits while it does: hc send's Enter would answer it. Only read: nothing pressed."""
    return _asks(screen_raw(address), k)


# a dialog's own key line under its choices ("Enter to confirm · Esc to cancel"): core/screens.js DIALOG_FOOTER's words
DIALOG_FOOTER = re.compile(r"^\s*(?:(?:enter|press enter|esc|escape|tab)\b|[↑↓]).*\b(?:confirm|select|cancel|deny|"
                           r"continue|close|dismiss|skip|submit|choose|navigate)\b", re.I)
CONTINUE = re.compile(r"^\s*press (?:enter|return) to continue[.!]?\s*$", re.I)


def _asks(raw, k, footer=False):
    """screen_asks on a screen already read (screen_raw's). footer: a numbered choice counts only with a dialog's key
    line under it (dialog_open: never words typed in its input box, "❯ 1. fix the test")."""
    from .agent_menu import CURSOR_CHOICE, PROMPT_LINE, menu_of
    from .agents import startup_reason
    text = screen_text(raw)
    lines = [re.sub(r"[│┃]", " ", x).rstrip() for x in text.split("\n") if x.strip()][-20:]
    if footer:
        # its input line is out (an idle Claude Code's "❯ ", Codex's "›"): only what is under it can be a dialog, never
        # words above it ("choose Yes, I trust this folder" in its last answer)
        inp = [i for i, x in enumerate(lines) if PROMPT_LINE.search(x)]
        lines = lines[inp[-1] + 1:] if inp else lines
    if not lines:
        return False
    cli = ((k or {}).get("labels") or {}).get("shepherdr.agent") or "claude"
    if menu_of("\n".join(lines)) or startup_reason(cli, "\n".join(lines)):
        return True
    if footer and CONTINUE.match(lines[-1]):
        return True
    cur = [i for i, x in enumerate(lines) if CURSOR_CHOICE.search(x)]
    after = lines[cur[-1] + 1:] if cur else []
    return bool(cur) and not any(PROMPT_LINE.search(x) for x in after) and (
        not footer or any(DIALOG_FOOTER.search(x) for x in after))


def dialog_open(raw, k):
    """Its agent's own dialog, menu or prompt is open on this screen (screen_raw's), whatever its status says: a trust,
    sign-in or permission screen, its CLI's own menu, a numbered choice with its cursor and its key line ("Enter to
    confirm · Esc to cancel") and no input line under it, or "Press Enter to continue". "Teach auto mode about your
    environment?" read as idle, and the person's next message went into it unread: every send waits while one is open
    (typing()). Only read: nothing pressed."""
    return _asks(raw, k, footer=True)


def on_own_menu(raw):
    """Whether this screen (screen_raw's) shows the agent's own menu open (agent_menu.py): the person's to answer."""
    from .agent_menu import menu_of
    text = screen_text(raw)
    return bool(text) and bool(menu_of(text))


def typing(address, k=None, there=None):
    """Why the person is writing to this agent now, else None: "chat" (its chat box holds unsent
    words), "input" (its CLI's input line holds text they typed), "asking" (#12: its status says a question or
    permission dialog is open: no one writes, yet what's sent waits, as hc send would answer it) or "dialog" (its screen
    shows a dialog of its own open, whatever its status says). k: its hc get, when at hand."""
    if k is None:
        if there:
            try:
                k = json.loads(there(["hc", "get", address, "--json"]).stdout or "null")
            except ValueError:
                k = None
        else:
            k = hc_json("get", address)
    if not k or k.get("state") != "live":
        return None
    try:
        at = int((k.get("labels") or {}).get(TYPING) or 0)
    except ValueError:
        at = 0
    if at and now() - at < TYPING_KEEP_MS:
        return "chat"
    if status_word(k) == "blocked":
        return "asking"  # #12: its dialog's highlighted option (❯ 1. Red) read as the input line
    raw = screen_raw(address, there)
    # never-stalls 4a: its own menu open (Codex's rate-limit switch): what's sent waits, as hc send's Enter would answer it
    if on_own_menu(raw):
        return "asking"
    # any other dialog of its own ("Teach auto mode…?", a trust or permission screen) while hc says idle: only the
    # person may answer it, and hc send's Enter would
    if dialog_open(raw, k):
        return "dialog"
    typed = typed_input(raw)
    if not typed:
        return None
    # #1207: one of the agent's own suggested replies (<hc suggest="…"/>) sitting in its input is no one typing: held
    # for it, review-more's message (and any news) waited for good, the agent idle till a person pressed Enter.
    return None if not there and any(same_words(typed, x) for x in suggested(k)) else "input"


SUGGEST = re.compile(r"<hc\s+suggest=\"([^\"]*)\"\s*/?>")


def same_words(a, b):
    return bool(a and b) and " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def suggested(k):
    """The replies this agent's newest reply suggests (its <hc suggest="…"/> lines, up to five), or []: none, or the
    person wrote since. k: its hc get (its session log from its shepherdr.resume label)."""
    try:
        log = json.loads(((k or {}).get("labels") or {}).get("shepherdr.resume") or "{}").get("log")
    except (ValueError, AttributeError):
        return []
    for d in reversed(log_tail(log, 65536)):
        if from_person(d) is not None:
            return []
        text = said(d)
        if text:
            return [html.unescape(x) for x in SUGGEST.findall(text)]
    return []


_held_open = []  # the HELD this process has open under its lock: a hold() from inside held_pass uses it (no deadlock)


def _save_news(state):
    durable.write_json(NEWS, state)


@contextmanager
def held_messages():
    """HELD under its lock (the scheduler and an agent's shepherdr-task may both write it)."""
    if _held_open:
        yield _held_open[-1]
        return
    os.makedirs(STORE, exist_ok=True)
    with durable.Lock(HELD + ".lock"):
        try:
            with open(HELD) as f:
                held = json.load(f)
        except (OSError, ValueError):
            held = {}
        from .ask_closed import upgrade, upgraded
        # dmalis/shepherdr#639: Herdr's notices held before they were marked get their mark, once. #653: saved, and
        # only then done, before anyone here takes from it: a save that fails raises here, so nothing is delivered
        # from a queue whose marks aren't on disk, and it is left to do at the next open
        if upgrade(held):
            _save_held(held)
            upgraded()
        _held_open.append(held)
        try:
            yield held
        finally:
            _held_open.pop()
        _save_held(held)


def _save_held(held):
    durable.write_json(HELD, held)


def hold(address, text, how="send", task=None, keep_ms=None, mark=None, for_task=None, space=None):
    """Keeps a message for an agent the person is writing to, or one waiting on a question (a Mark up note, #1213);
    held_pass sends it once they've stopped, or it's answered. how: "send" (a plain hc send, as an agent's message)
    or "news" (news_send). task: the task whose agent it is for (its key), when that agent has stopped: kept for the
    agent that restarts the task (take_kept), however long that takes (TASK_KEEP_MS). keep_ms: kept this long instead
    of NEWS_KEEP_MS (restart.sh's handoff to an agent on its own menu, which waits on the person: `_hold <t> --long`).
    mark: what the page that sent it asks after it by (held_marks, dmalis/shepherdr#535). for_task: the task (its key)
    a notice is about: never delivered while the person has it stopped (asks.held_back; dmalis/shepherdr#730). space:
    the space whose Assistant `address` is (dmalis/shepherdr#1172: its space's Assistant gets it if that one ends)."""
    from .ask_closed import sent_to
    sent_to(text, address)  # dmalis/shepherdr#653: its notices are for this agent (or its task's next: start_again)
    with held_messages() as held:
        # task "Handoff rows say what": a request from another space is one message by its request id. Held again for
        # the same agent, it is the one already waiting; held for another (its space's Assistant started again under a
        # new address), it waits there only
        rid = request_id(text)
        if rid and (any(request_id(x.get("text")) == rid for x in held.get(address) or []) or delivered_before(address, text)):
            return
        if rid:
            settle_requests([rid], held)
        held.setdefault(address, []).append(held_item(text, how, **({"task": task} if task else {}),
                                                      **({"keep": keep_ms} if keep_ms else {}), **({"mark": mark} if mark else {}),
                                                      **({"for_task": for_task} if for_task else {}),
                                                      **({"space": space} if space else {})))


# task "Handoff rows say what": a request from another space or machine (machines.tell's <shepherdr-assistant …>) carries
# its request id: the same asker, receiver and words are the same request, so a resend is never a second message
REQUEST_TAG = re.compile(r'^<shepherdr-assistant [^>]*?\bid="([0-9a-f]{16})"')


def request_id(text):
    """The request id of a request from another space (machines.tell), else None."""
    m = REQUEST_TAG.match(str(text or ""))
    return m.group(1) if m else None


# dmalis/shepherdr#1172: a request delivered once is delivered: the same one again (a resend after "not known whether
# it reached", a broadcast run twice) within ONCE_MS reaches its Assistant once, here or on the machine it lands on
ONCE_MS = 3600000


def _delivered_file():
    """{"<address> <request id>": when it went}, kept beside the held list (the one delivery record it settles)."""
    return os.path.join(os.path.dirname(HELD), ".requests-delivered.json")


def _delivered_key(address, rid):
    return f"{address} {rid}"


def delivered_before(address, text):
    """Whether this request (machines.tell's, by its id) already went to `address` within ONCE_MS."""
    rid = request_id(text)
    if not rid:
        return False
    at = json_dict(_delivered_file()).get(_delivered_key(address, rid))
    return isinstance(at, (int, float)) and now() - at < ONCE_MS


def note_delivered(address, texts):
    """These messages went to `address`: each request among them is kept as delivered there for ONCE_MS."""
    keys = [_delivered_key(address, r) for r in {request_id(x) for x in texts} if r]
    if not keys:
        return
    path = _delivered_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with durable.Lock(path + ".lock"):
        t = now()
        d = {k: at for k, at in json_dict(path).items() if isinstance(at, (int, float)) and t - at < ONCE_MS}
        d.update({k: t for k in keys})
        durable.write_json(path, d)


def settle_requests(ids, held=None):
    """These requests reached their Assistant (or wait elsewhere now): no held copy of them stays behind, at any
    address, so a handled request leaves the overdue list. held: the held list already open (hold, held_pass)."""
    ids = {i for i in ids or () if i}
    if not ids:
        return
    if held is None:
        if not os.path.exists(HELD):
            return
        with held_messages() as h:
            return settle_requests(ids, h)
    for addr, items in list(held.items()):
        if not isinstance(items, list):
            continue
        items[:] = [x for x in items if not (isinstance(x, dict) and request_id(x.get("text")) in ids)]
        if not items:
            held.pop(addr)


def kept_why(items, why):
    """What held_pass saw holding these held messages this pass (overdue.HELD_WHY's word, None: nothing it could name),
    kept on each: the overdue list reads it in any process, also after a restart, never "cause unknown" for a cause
    seen (task "Handoff rows say what")."""
    for x in items:
        if why:
            x["held_why"] = why
        else:
            x.pop("held_why", None)


def held_item(text, how, **more):
    """A message to keep in HELD, as every enqueue makes it: held now, with its own id (the key of its row in the list
    of overdue waits, dmalis/shepherdr#597: two the same, held at once, stay two)."""
    return {"text": text, "how": how, "at": now(), **more, "id": os.urandom(6).hex()}


def held_keep_ms(x):
    """How long held message x is kept (hold())."""
    return x.get("keep") or (TASK_KEEP_MS if x.get("task") else NEWS_KEEP_MS)


# SHEP-324: a message for an agent that isn't in front of its terminal any more (it exited, or herdr-core lost it and
# left a plain shell) is never typed there, where the shell would run it. NO_AGENT is send_or_hold's word for it.
NO_AGENT = "no-agent"
TASK_KEEP_MS = 14 * 86400000   # kept for a stopped task's next agent this long
KEPT_INTRO = "While your agent was stopped, these messages came for you:"


def is_assistant(k):
    labels = (k or {}).get("labels") or {}
    return labels.get("shepherdr.role") == "coordinator" or (k or {}).get("template") in ("assistant", "coordinator")


def not_typed(address, text, how, k, unheld=(), mark=None, for_task=None):
    """A message for `address`, whose agent isn't in front (front(k) == "shell"): nothing is typed. An Assistant starts
    again on its own conversation with the message as its first (revive.restart_assistant); a task's agent's message
    is kept for the agent that restarts the task (take_kept). -> "restarted:<new address>", "kept", or None (neither:
    not sent). unheld: lines of text never held (the caller keeps them, dmalis/shepherdr#646)."""
    rest = "\n".join(x for x in str(text).split("\n") if x not in set(unheld)) if unheld else text
    task = ((k or {}).get("labels") or {}).get("shepherdr.task")
    if task:
        if rest.strip():
            hold(address, rest, how, task=task, **({"mark": mark} if mark else {}), for_task=for_task)
        return "kept"
    if is_assistant(k):
        from .revive import restart_assistant
        new = restart_assistant(k, text)
        if new:
            return f"restarted:{new}"
        if rest.strip():
            hold(address, rest, how)  # held_pass tries again (it waits a while between tries)
        return "kept"
    return None


def take_kept(key, addresses=(), taken=None, t=None):
    """The messages kept for task `key`'s stopped agent (or held for one of its old terminals, `addresses`), taken out
    for its new agent's first message: one text, or None. taken: a list the taken entries are added to, as
    (address, entry), for put_back if that agent doesn't start (dmalis/shepherdr#535). t: the task as it starts again:
    a notice held behind its still open wait stays, to go with that wait's answer (dmalis/shepherdr#580). An answer goes
    only once its task list on disk holds it (answer_first.unsaved), never on `t`'s word: the record in memory may hold
    what its save never wrote (dmalis/shepherdr#591)."""
    from .answer_first import unsaved, waits_on
    out, tasks = [], {}
    with held_messages() as held:
        for addr, items in list(held.items()):
            mine = [x for x in items if (x.get("task") == key or addr in addresses) and not waits_on(x, t)
                    and not unsaved(x, tasks)]
            if not mine:
                continue
            out += mine
            if taken is not None:
                taken += [(addr, x) for x in mine]
            items[:] = [x for x in items if x not in mine]
            if not items:
                held.pop(addr)
        # before the held list is saved without them: a page asking after one sees it held until its agent started
        from .held_marks import going
        going(out)
    if not out:
        return None
    out.sort(key=lambda x: x.get("at") or 0)
    from .answer_first import first
    out = first(out)  # dmalis/shepherdr#580: an answer before what came after it
    from .ask_closed import marked
    # dmalis/shepherdr#653: its introduction is Herdr's own line too, never someone writing to an open ask
    return marked(KEPT_INTRO) + "\n\n" + "\n\n".join(x["text"] for x in out)


def put_back(key, taken):
    """take_kept's entries `taken` ((address, entry)) back in the held list as they were (their marks and times), each
    kept for task `key`'s next agent, when the agent they were taken for didn't start (dmalis/shepherdr#535)."""
    if not taken:
        return
    with held_messages() as held:
        for addr, x in taken:
            held.setdefault(addr, []).append({**x, "task": x.get("task") or key})
    from .held_marks import not_going
    not_going([x for _, x in taken])


def send_or_hold(address, text, how="send", for_task=None, mark=None):
    """Sends it now, or holds it while the person is writing to that agent (or another program than its agent is in
    front). Returns "sent", "held", NO_AGENT (its agent isn't running: a plain shell is in front; nothing was typed or
    kept, the caller decides) or None when it couldn't go (hc refused it). for_task: the task it is about (hold's).
    dmalis/shepherdr#741: "held" too when its agent exited between the two reads (kept for the agent that restarts its
    task: not delivered). mark: what the caller asks after a held one by (held_marks). dmalis/shepherdr#1172: the
    same request again within ONCE_MS of its delivery is "sent" with nothing typed: one delivery per message."""
    if delivered_before(address, text):
        settle_requests([request_id(text)])
        return "sent"
    k = hc_json("get", address)
    f = front(k)
    if f == "shell":
        return NO_AGENT
    from .answer_first import answer_held  # dmalis/shepherdr#580: an answer held for it goes first
    from .send_gate import held as gate_holds  # layer 9c: starting or asking, never typed (switch safe-delivery)
    # dmalis/shepherdr#1172: held for an Assistant, it keeps the space it serves from the start, so it still finds that
    # space's Assistant should this terminal end before any held pass reads it
    whose = {"space": assistant_space(address, k)} if is_assistant(k) and _space_label(k) else {}
    if (f == "other" or typing(address, k) or codex_busy(k) or (how == "news" and waits_for_news(k)) or answer_held(address)
            or gate_holds(k)):
        hold(address, text, how, **({"for_task": for_task} if for_task else {}), **({"mark": mark} if mark else {}), **whose)
        return "held"
    refused = []
    got = (news_send(address, text, check=False, mark=mark, for_task=for_task, refused=refused) if how == "news"
           else plain_send(address, text, mark=mark, for_task=for_task, refused=refused))
    if got == GATED or refused:   # layer 9d: its word changed between the two reads; item 8: hc said it's starting
        hold(address, text, how, **({"for_task": for_task} if for_task else {}), **({"mark": mark} if mark else {}), **whose)
        return "held"
    kept = got in ("held", "kept")
    if got and not kept:
        settle_requests([request_id(text)])  # a resend that went: the copy held before is the same request, delivered
        note_delivered(address, [text])
    return "held" if kept else "sent" if got else None


def wake(x):
    """A held review wake (reviewers.WAKE_MARK, dmalis/shepherdr#741), about its task (for_task)."""
    from .reviewers import WAKE_MARK
    return str(x.get("mark") or "").startswith(WAKE_MARK) and bool(x.get("for_task"))


# ---- dmalis/shepherdr#1172: what was held for an Assistant that has ended goes to its space's Assistant now ---------

def _space_label(k):
    labels = (k or {}).get("labels") or {}
    return labels.get("shepherdr.space") or labels.get("shepherdr.coordinator.space")


def ended_record(k):
    """A terminal record hc gave whose terminal has ended (finished, or the stand-in held_pass makes for one herdr-core
    forgot), never a record that couldn't be read (None) nor a plain shell's. A record that doesn't say is a live one
    (hc ls's rows), as agent_word reads it."""
    return k is not None and k.get("state", "live") != "live"


def assistant_space(addr, k):
    """The space Assistant terminal `addr` serves (k: its live record), its address kept with it (old_addresses), so
    both still say whose it was once herdr-core forgets the terminal. None: no space on its record."""
    space = _space_label(k)
    if space:
        from .old_addresses import note_one
        note_one(addr, space)
    return space


def stamp_space(addr, items, k):
    """Each message held for Assistant terminal `addr` (k: its live record) keeps the space it serves."""
    space = assistant_space(addr, k)
    for x in items if space else ():
        x.setdefault("space", space)


# How long what was held for an ended Assistant waits for its space's next one, its overdue row saying so
ENDED_KEEP_MS = 14 * 86400000


def ended_space(addr, items, k):
    """The space whose Assistant ended terminal `addr` was (k: its finished record, or a stand-in for one herdr-core
    forgot), or None: not an Assistant's (a task's agent, or never known as one)."""
    if (k or {}).get("labels"):
        return _space_label(k) if is_assistant(k) else None
    space = next((x.get("space") for x in items if x.get("space")), None)
    if space:
        return space
    from .old_addresses import space_of
    return space_of(addr)


def ended_assistant(held, addr, items, k, report):
    """Held messages for an Assistant whose terminal has ended (`addr`, front gone): its space's Assistant running now
    gets them (moved to its address, each as it was: its mark, id and time; a request already waiting there is not
    moved twice). None runs: they wait here for the next one, the overdue row saying its Assistant ended. An answer to
    the person's card is never moved or kept here: it goes back to its card, which holds it again for the space's
    Assistant, saying whose card it was (person_ask.deliver), never promising a terminal that is gone.
    -> False when `addr` wasn't an Assistant's (the caller goes on)."""
    mine = [x for x in items if not x.get("task")]
    space = ended_space(addr, items, k) if mine else None
    if not space:
        return False
    from .overdue import saw
    from .person_ask import retries_itself
    items[:] = [x for x in items if x.get("task") or not retries_itself(x)]
    mine = [x for x in items if not x.get("task")]
    to = coordinator_in(space) if mine else None
    if to and to != addr:
        # each as it was, its keep counted again from the move (held_pass's age): never lost to the time it waited
        there = held.setdefault(to, [])
        rids = {request_id(x.get("text")) for x in there} - {None}
        there += [{**x, "space": space, "moved": now()} for x in mine if not (request_id(x.get("text")) in rids)]
        items[:] = [x for x in items if x.get("task")]
        report.setdefault("moved", []).append({"from": addr, "to": to, "messages": len(mine)})
        return True
    items[:] = [x for x in items if x.get("task") or now() - (x.get("at") or 0) < ENDED_KEEP_MS]
    if any(not x.get("task") for x in items):
        saw(addr, {"labels": {"shepherdr.coordinator.space": space}}, "ended")
        kept_why(items, "ended")
    return True


def held_pass(report, only=None):
    """Sends what was held for agents the person no longer writes to, one message per agent and
    kind. Dropped once its agent has ended, or after NEWS_KEEP_MS; one kept for a stopped task's agent stays for the
    agent that restarts it (take_kept). An Assistant whose agent exited starts again with them (SHEP-324).
    only: just these addresses (shepherdr-task answer sends its own answer at once this way)."""
    if not os.path.exists(HELD):
        return
    from .asks import held_back
    from .answer_first import first, is_answer, prune, rehome, unsaved, waiting
    restart, tasks, went = [], {}, []
    with held_messages() as held:
        rehome(held, tasks)  # dmalis/shepherdr#580: what waits on a wait goes to the task's worker now
        from .ask_closed import drop_told
        drop_told(held)  # dmalis/shepherdr#646: a closed question's line its Assistant took already, never twice
        from .held_marks import drop_sent
        drop_sent(held)  # dmalis/shepherdr#756: one sent before the held list's save failed, never sent twice
        for addr, items in list(held.items()):
            if only is not None and addr not in only:
                continue
            # dmalis/shepherdr#580: an answer whose save never came, its notices given back (dmalis/shepherdr#591)
            k = hc_json("get", addr) if items else None
            from . import send_gate
            if items and k is None and hc_forgot(addr):
                # dmalis/shepherdr#1172: herdr-core has no such terminal any more (removed at a restart, or forgotten
                # long after it ended): gone, never "unread" for days. An Assistant's go to its space's Assistant now
                k = {"address": addr, "state": "forgotten"}
            elif items and k is None and send_gate.on():
                # layer 9d: a record that couldn't be read says nothing of its agent: what waits stays (its age and
                # since when kept), never dropped as gone, and is looked at again next pass
                kept_why(items, "unread")
                continue
            # layer 9c (switch safe-delivery): what waits for an agent that hasn't begun is never dropped by its age (the
            # overdue row shows it waiting, since when and why), and its keep counts again from the gate's last hold
            from .send_gate import held as gate_holds
            if k and gate_holds(k):
                for x in items:
                    x["gated"] = now()
            # dmalis/shepherdr#1172: an ended Assistant's go to its space's Assistant now, or wait for the next one,
            # before any is dropped by its age; known ended only from a record hc gave (finished, or forgotten): an
            # unreadable one stays as before
            if ended_record(k) and ended_assistant(held, addr, items, k, report):
                if not items:
                    held.pop(addr)
                continue
            items[:] = prune([x for x in items if now() - max(x.get("at") or 0, x.get("gated") or 0, x.get("moved") or 0)
                              < held_keep_ms(x)], tasks)
            k = k if items else None
            f = front(k)
            if f == "gone":
                # dmalis/shepherdr#741: a review wake stays too, kept for its task's next agent (take_kept), so its record
                # (the task's review_wake_held) stays visible and it is never sent a second time
                for x in items:
                    if not x.get("task") and wake(x):
                        x["task"] = x["for_task"]
                items[:] = [x for x in items if x.get("task")]
                if not items:
                    held.pop(addr)
                continue
            if is_assistant(k):
                stamp_space(addr, items, k)   # dmalis/shepherdr#1172: known by its space, also after it ends
            if f == "shell":
                # never typed into its shell: a task's waits for its next agent, an Assistant's starts it again
                task = ((k or {}).get("labels") or {}).get("shepherdr.task")
                for x in items:
                    if task:
                        x["task"] = task
                if not task and is_assistant(k):
                    restart.append((k, list(items)))
                from .overdue import saw
                # dmalis/shepherdr#597: what it saw, its shell in front; a restart that works takes the messages with it
                saw(addr, k, "stopped" if task else "shell")
                kept_why(items, "stopped" if task else "shell")
                continue
            # blocked: on a question card (#1213), and hc send would answer its dialog. Stalls 2d: so is a question
            # or permission its chat hook holds while its status misses it (asking(), #995)
            why = typing(addr, k) if f != "other" else None
            blocked = ("other" if f == "other" else "dialog" if why == "dialog" else "typing" if why
                       else "busy" if codex_busy(k) else "asking" if asking(k) else None)
            if not blocked:
                from .send_gate import held as gate_holds  # layer 9c (switch safe-delivery): the word's own hold
                g = gate_holds(k)
                blocked = str(g.state) if g else None
            if not blocked and any(is_answer(x) and (held_back(x) or unsaved(x, tasks)) for x in items):
                # dmalis/shepherdr#580: an answer that waits for the person's go, or for its decision's save, holds all
                # that follows it
                blocked = "answer"
            from .overdue import saw
            saw(addr, k, blocked)  # dmalis/shepherdr#597: what holds them, for the overdue list
            kept_why(items, blocked)
            if why in TYPED_WORDS:
                behind(addr)  # #965: said in its chat while it lasts (held_marks)
            if blocked:
                continue
            seen = {}
            # dmalis/shepherdr#741: read once, only for a review wake
            asks_now = lambda: seen["v"] if "v" in seen else seen.setdefault("v", screen_asks(addr, k))
            for how in ("news", "send"):
                # Stalls 2d: an answer for a task the person stopped waits until they carry it on (asks.held_back)
                batch = [x for x in items if x.get("how", "send") == how and not held_back(x) and not waiting(x, tasks)
                         and not (wake(x) and asks_now())]
                # dmalis/shepherdr#580: an answer goes first, with what waited for it after it; nothing goes before it
                batch = first(batch)
                if not batch or how == "send" and any(is_answer(x) for x in items):
                    continue
                # task "Messages held while a dialog is open": the first batch may have opened its own dialog: one more
                # read before the next (#741's screen check), and the rest wait for it in their place
                why = seen.get("went") and typing(addr, k)
                if why:
                    saw(addr, k, why)
                    break
                text = "\n\n".join(x["text"] for x in batch)
                was = list(items)
                ok = news_send(addr, text, check=False) if how == "news" else plain_send(addr, text)
                if ok == GATED:
                    # layer 9d: its word changed since this pass's first read: nothing typed, and the rest wait in place
                    g = gate_holds(hc_json("get", addr))
                    saw(addr, k, str(g.state) if g else "starting")
                    break
                seen["went"] = True
                if ok in ("held", "kept"):
                    # dmalis/shepherdr#741: its agent exited between two reads: nothing went. They stay as they were, with
                    # their marks, kept for its task's next agent (not_typed's one copy of them all comes off)
                    new = [x for x in items if x not in was]
                    task = next((x.get("task") for x in new if x.get("task")), None)
                    items[:] = [x for x in items if x not in new]
                    for x in batch:
                        if task:
                            x["task"] = task
                    continue
                if ok:
                    from .held_marks import delivered
                    delivered(batch)
                    from .ask_wait import ids_in, note
                    note(ids_in(text), now())  # a typed ask's line held, typed in now: wait-for says delivered
                    from .ask_outbox import answers_typed
                    answers_typed(text, addr)  # layer 9d, U2's mark (#861): an answer typed into its worker, tied to its ask
                    items[:] = [x for x in items if x not in batch]
                    went += [request_id(x.get("text")) for x in batch]
                    note_delivered(addr, [x.get("text") for x in batch])
                    report.setdefault("held", []).append({"to": addr, "messages": len(batch)})
            if not items:
                held.pop(addr)
        # task "Handoff rows say what": a request delivered here has no copy left waiting at another address
        settle_requests(went, held)
    # outside the lock: the restart takes a while
    from .revive import restart_assistant
    for k, items in restart:
        new = restart_assistant(k, "\n\n".join(x["text"] for x in items))
        if new:
            from .held_marks import delivered
            delivered(items)
            from .ask_wait import ids_in, note
            # its first message: a typed ask in it is delivered once the new Assistant took it up (ask_wait.confirm)
            note(ids_in("\n\n".join(x["text"] for x in items)), now(), to=new)
            with held_messages() as held:
                left =[x for x in held.get(k["address"], []) if x not in items]
                if left:
                    held[k["address"]] = left
                else:
                    held.pop(k["address"], None)
                settle_requests([request_id(x.get("text")) for x in items], held)
            report.setdefault("restarted", []).append({"from": k["address"], "to": new, "messages": len(items)})
