"""A worker's reviewer that never started, froze or failed (#1439, #1450): its worker hears why and what to do next,
at once, instead of waiting on it for many minutes, and never counts it as a review round."""

import json
import os
import platform
import re
import shutil

from .ask_closed import notice
from .base import hc_json, now, run, STORE
from .agents import error_words, owner_of, status_word
from . import refusals, reviewer_start
from .settings import reviewer_command

STATE = os.path.join(STORE, ".reviewers.json")
# Nothing at all on its screen this long after it began: it never started (a macOS permission prompt for codex after an
# OS update holds even `codex --version`, out of sight).
BLANK_MS = 90 * 1000
# Its screen the same, timers and spinners aside, this long while still on its first turn: it froze (Codex "Working"
# at 0% context for 30 minutes, #1439). A reviewer at work reads files, so its screen moves.
FROZEN_MS = 5 * 60 * 1000
# a reviewer start saved before its `hc run` with no launch row yet: this long its reviewed may still be at it (2 x HC_S)
STARTING_MS = 60 * 1000


def screen_text(address):
    """Its visible screen as plain text; None when it can't be read. No history (dmalis/shepherdr#212): this polls
    screens herdr-core reports no status for, where a history read may scroll a full-screen program."""
    r = run(["hc", "read", address, "--lines", "0", "--json"])
    if r.returncode != 0:
        return None
    try:
        return str(json.loads(r.stdout).get("text") or "")
    except (ValueError, AttributeError):
        return None


def still(text):
    """What of a screen counts as change: its words, without numbers (timers, token counts) or symbols (spinners)."""
    return " ".join(re.sub(r"[^A-Za-z]+", " ", text).split())


def last_line(text):
    lines = [" ".join(x.split()) for x in text.splitlines() if re.search(r"[A-Za-z]", x)]
    return lines[-1][:120] if lines else ""


def _load():
    try:
        with open(STATE) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    os.makedirs(STORE, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, STATE)


def verdict(k, seen, at, text):
    """Why reviewer k (its hc get) failed, or None while it looks fine. seen: what this pass kept of it ({since,
    screen}), updated in place. at: now (ms). text: its screen (None: unreadable)."""
    if status_word(k) == "error":
        return "error", error_words([k])
    if (k.get("turn") or 0) > 0 or text is None:
        return None
    # dmalis/shepherdr#212: its CLI's start screen (trust, hooks, sign-in) is the person's to answer, never a freeze
    asked = reviewer_start.start_screen(k, text)
    if asked:
        seen["screen"], seen["since"] = still(text), at
        return asked
    # never-stalls 4a: its own menu (Codex's rate-limit switch) mid-turn is the person's to answer, never a freeze: it
    # is left running, and Shepherdr's card for it names who waits
    from .agent_menu import menu_of
    if menu_of(text):
        seen["screen"], seen["since"] = still(text), at
        return None
    born = k.get("created_ms") or seen.setdefault("born", at)
    if not text.strip():
        return ("blank", None) if at - born >= BLANK_MS else None
    words = still(text)
    if seen.get("screen") != words:
        seen["screen"], seen["since"] = words, at
        return None
    same = at - seen.get("since", at)
    # dmalis/shepherdr#560: before its session, a screen that asks something (a prompt of the person's shell, Claude
    # Code's imports question) is the person's to answer, shown on its task's card (agents.not_begun): never frozen
    if same >= FROZEN_MS and not (reviewer_start.before_session(k) and reviewer_start.asks(text)):
        return "frozen", last_line(text)
    # #212: no status yet and no screen anyone knows: its worker hears early, and it's still ended at FROZEN_MS
    return ("screen", last_line(text)) if same >= reviewer_start.START_MS and reviewer_start.before_session(k) else None


def other_cli(k):
    """The other reviewer CLI's command, as a brief's Reviewer line gives it, when that CLI is here; else None."""
    who = (k.get("labels") or {}).get("shepherdr.agent") or ("codex" if "codex" in str(k.get("agent") or "") else "claude")
    other = "claude" if who == "codex" else "codex"
    if not shutil.which(other):
        return None, who
    return reviewer_command(other, folder=k.get("cwd")), who


def refused_why(k, why, words, screen):
    """dmalis/shepherdr#434: the provider's refusal this failure may be (refusals.refusal's words; UNSURE for an
    error nothing places), or None when it is known not to be one: never answered on the other CLI."""
    prompt = " ".join(str(x) for x in k.get("argv") or [])   # its prompt, echoed on its screen, isn't the CLI's word
    return refusals.stated(screen, prompt) or (refusals.refusal(words) if why == "error" else None)


def task_of(name):
    """The task ref in a reviewer's name: <ref>-review, or one of several (dmalis/shepherdr#730): <ref>-review-2."""
    m = re.match(r"^(.+)-review(?:-\d+)?$", str(name or ""))
    return m.group(1).upper() if m else "<your task>"


# dmalis/shepherdr#725: the reviewers Herdr started for a round are all done while its worker sits idle: it hears once
DONE_WORDS = ("Herdr: your {who} {are} done (each gave its answer, or stopped). Run `{again}` (with your --folder): Herdr "
              "records what each gave, and says what comes next. It is no review round until you do.")


@notice  # dmalis/shepherdr#639: Herdr's own words, never someone writing to an open ask
def done_words(names, ref):
    from .launch import own_path
    who = ("reviewer " if len(names) == 1 else "reviewers ") + " and ".join(names)
    return DONE_WORDS.format(who=who, are="is" if len(names) == 1 else "are", again=f"{own_path()} reviewed {ref}")


def settled(s, t, row, k, get=None):
    """A reviewer `reviewed` can go on from, as review_records.collect judges it: ended (or gone), in an error, or at
    rest after its first turn with its answer in its own log, or with none past the moment collect gives it to write
    one (LOST_MS, then collect records it as stopped). One at work, starting or on its start screen (turn 0) isn't
    (reviewer_start tells its worker of a start screen). Never a wake collect would only answer "still reviewing" to:
    the moment is collect's own (the row's quiet_since, started here or there, the same one). A failed `hc get` is
    unknown, never settled (the Assistant's check): gone only when herdr-core answers its label lookup without it."""
    if not k and row.get("address"):
        got = (get or hc_json)("ls", "--label", f"shepherdr.review={row.get('id')}")
        if not isinstance(got, dict):
            return False   # herdr-core didn't answer: unknown
        k = next(iter(got.get("terminals") or []), None)
    if not k or k.get("state") != "live" or status_word(k) == "error":
        return True
    from .review_records import LOST_MS, answer_of, at_rest
    if not (k.get("turn") or 0):
        return False
    if not at_rest(k):
        # dmalis/shepherdr#741: at work again (someone typed to it): its rest starts over, as collect's rule has it
        if row.pop("quiet_since", None) is not None:
            s.dirty = True
        return False
    if answer_of(s, t, row, k)[0] is not None:
        return True
    since = row.get("quiet_since")
    if not since:
        row["quiet_since"] = since = now()
        s.dirty = True
    return now() - since >= LOST_MS


def task_wake(s, t, report, get=None, worker=None):
    """dmalis/shepherdr#725, each tick for a task at work: when every reviewer Herdr started for its open round (its
    launch rows still running) is settled, ended ones too, and its worker sits idle (a message cut its wait short),
    that worker is told once to run reviewed, as task news goes, marked as Herdr's own notice and never delivered once
    the person stopped the task (news' for_task guard). Once for that set of reviewers (t["review_woke"]): a round's
    reviewer started again is a new wait. Only words: nothing typed into a reviewer, nothing answered for it.

    dmalis/shepherdr#741: a Ready task's extra round (review-more) too. Each reviewer's rest is timed every tick, before
    anything else (whatever its worker does, a Stop too), so the moment collect gives it runs from when it rested. A
    wake held for its worker (the person writes to it, or its agent exited between two reads) is no wake yet: it is
    kept, with a mark, and recorded once it went (held_marks); one dropped is tried again. The person's Stop, Ready or
    Working, holds it (STOP_HOLD) until their next message to the task, from its chat (the said label) or a reply, or
    its resume. A slot left unstarted after a crash ("waiting", no launch) never holds the others back, and one left
    "starting" (maybe begun) keys its own wait until reviewed reads it, so its reviewer's end is a wait of its own."""
    if t.get("state") not in ("running", "ready"):
        return None
    from .review_records import running_all
    from . import review_slots
    get = get or hc_json
    rows = running_all(t)
    # every one read and timed now, never cut short by the first still at work
    done = [settled(s, t, r, get("get", r.get("address")) if r.get("address") else None, get) for r in rows]
    if t.get("stopped_by"):
        return None   # the person's Stop: its worker stays as they left it
    rnd = review_slots.current(t)
    loose = review_slots.unconfirmed(t, rnd) if rnd else []
    last = max([int(x.get("at") or 0) for x in rnd["slots"]] + [int(rnd.get("at") or 0)]) if rnd else 0
    if rnd and any((x.get("state") == "waiting" and (x.get("launch") or now() - last < STARTING_MS))
                   or (x.get("state") == "starting" and x not in loose) for x in rnd["slots"]):
        return None   # reviewed is starting one: its own words say what next
    if any(now() - int(x.get("at") or 0) < STARTING_MS for x in loose):
        return None   # maybe its reviewed is still at that start (a crash mid-start shows once this has passed)
    if not rows and not loose:
        return None   # nothing out
    # once per wait: a round's own launches (a slot collected keeps the key; one started again is a new wait). A start
    # never confirmed keys apart ("?"): read on by reviewed (adopt), its reviewer's own end is a new wait
    ids = ([x["launch"] + ("?" if x in loose else "") for x in rnd["slots"] if x.get("launch")] if rnd
           else [r.get("id") for r in rows])
    key = (rnd["id"] + ":" if rnd else "") + ",".join(sorted(str(i) for i in ids))
    if t.get("review_woke") == key:
        return None
    wk = None
    if t.get(STOP_HOLD):
        # the person's Stop, Ready or Working: Herdr doesn't carry it on for them, and a wake already held waits too
        # (asks.held_back), until they write to it from its chat (the said label), reply or resume
        if worker is None:
            from .asks import worker_of
            worker = worker_of(s, t)
        wk = get("get", worker) if worker else None
        if not said_since(wk, t[STOP_HOLD]):
            kept_wake(s, t, key)
            return None
        t.pop(STOP_HOLD, None)
        s.dirty = True   # they wrote to it from its chat since: carried on
    if kept_wake(s, t, key):
        return None   # held for its worker, or it went just now
    if not all(done):
        return None   # one still at work, unknown, or not yet past collect's moment: the key stays unused
    for x in loose:
        # a crash mid-start (a slot left "starting", no launch row): its worker's reviewed reads it (review_slots.adopt),
        # so it is told once that moment has passed, unless herdr-core shows it began and is still at it
        got = get("ls", "--label", f"shepherdr.review={x['launch']}")
        if not isinstance(got, dict):
            return None   # herdr-core didn't answer: unknown
        k = next((y for y in got.get("terminals") or [] if y.get("state") == "live"), None)
        if k and not ((k.get("turn") or 0) and status_word(k) in ("idle", "done", "error")):
            return None
    if worker is None:
        from .asks import worker_of
        worker = worker_of(s, t)
    if wk is None:
        wk = get("get", worker) if worker else None
    if not wk or wk.get("state") != "live" or status_word(wk) not in ("idle", "done"):
        return None   # at work (its own wait sees the end), or gone (its next agent runs reviewed): no nudge
    from .news import hold, screen_asks, send_or_hold, NO_AGENT
    if screen_asks(worker, wk):
        return None   # its screen asks the person (trust, permission, a menu), whatever its status says: tried again
    names = [str(r.get("name") or r.get("address")) for r in rows] + [str(x.get("name")) for x in loose if x.get("name")]
    words, mark = done_words(names, s.ref(t)), WAKE_MARK + os.urandom(6).hex()
    # as news: only while its agent is idle and asks nothing (news_send's guards), held till then
    got = send_or_hold(worker, words, how="news", for_task=s.key(t), mark=mark)
    if got == NO_AGENT:
        # its agent exited between two reads: kept for the agent that restarts the task, never typed into a shell
        hold(worker, words, "news", task=s.key(t), mark=mark, for_task=s.key(t))
        got = "held"
    if got == "sent":
        t["review_woke"] = key
    elif got == "held":
        t["review_wake_held"] = {"key": key, "mark": mark, "at": now(), "to": worker}
    else:
        return None
    s.dirty = True
    report.setdefault("reviewers", []).append({"reviewer": ", ".join(names), "why": "finished", "task": s.key(t),
                                               "ended": False, **({"held": True} if got == "held" else {})})
    return worker


# dmalis/shepherdr#741: the person's Stop on a task (Ready or Working), when: no reviewer's wake goes until they carry
# it on (their message to it, or its resume)
STOP_HOLD = "review_wake_stop"
WAKE_MARK = "rw-"   # a review wake's held mark starts so (asks.held_back holds it while STOP_HOLD stands)


def stop_hold(t):
    """delivery.cmd_stop, under the task list's lock."""
    t[STOP_HOLD] = now()


def carried_on(t):
    """Their reply to the task (delivery.cmd_reply) or its resume (cmd_resume): True when a hold came off."""
    return t.pop(STOP_HOLD, None) is not None


def said_since(k, at):
    """The person wrote to this agent from its chat after `at` (the service labels its terminal news.SAID as it sends:
    service/actions.ts saidTo)."""
    from .news import SAID
    try:
        return int(((k or {}).get("labels") or {}).get(SAID) or 0) > int(at)
    except (TypeError, ValueError):
        return False


def kept_wake(s, t, key):
    """A wake held for its worker (t["review_wake_held"]): True while it waits in the held list; once it went, the
    wait's key is recorded as woken (True). A held wake for another wait, or one dropped (its agent ended, kept too
    long), comes off: False, so it is tried again."""
    w = t.get("review_wake_held")
    if not isinstance(w, dict):
        return False
    if w.get("key") == key:
        from .held_marks import state
        st = state([w.get("mark")]).get(w.get("mark"))
        if st == "held":
            return True   # the held list shows it, as every held message (overdue.py's held rows)
        if st == "sent":
            t["review_woke"] = key
            t.pop("review_wake_held", None)
            s.dirty = True
            return True
    t.pop("review_wake_held", None)
    s.dirty = True
    return False


@notice  # dmalis/shepherdr#639: Herdr's own words, never someone writing to an open ask
def message(k, why, words, ended, screen=None):
    """What its worker hears: why, that it is no round, and what to do next. screen: its screen, when read."""
    name = k.get("name") or k["address"]
    if why == "error":
        head = f'Herdr: your reviewer {name} ended in an error before its findings ("{words}").'
    elif why == "blank":
        head = f"Herdr: your reviewer {name} never started: nothing showed on its screen {BLANK_MS // 1000} s after it began."
    elif why == "screen":   # as reviewer_start.message's head, which withdraw() knows it by
        head = (f"Herdr: your reviewer {name} hasn't begun its session: its screen has stayed the same for "
                f"{reviewer_start.START_MS // 1000} s before it read your prompt.")
    else:
        head = (f"Herdr: your reviewer {name} froze before its first answer: its screen hasn't changed in "
                f"{FROZEN_MS // 60000} minutes" + (f' (its last line: "{words}").' if words else "."))
    cmd, who = other_cli(k)
    parts = [head, "It is no review round: don't record it with reviewed."]
    parts.append("I ended it." if ended else f"Read what it said (`hc read {name}`), then end it (`hc kill {name}`).")
    # dmalis/shepherdr#434: a provider's refusal (or an error not known to be something else) is the person's
    refused = refused_why(k, why, words, screen)
    if refused:
        parts.append(("Herdr can't tell whether its provider refused it" if refused == refusals.UNSURE else
                      f"Its provider refused it ({refused})") + ": don't start it again and don't review with the "
                     "other CLI (no retrying on another agent after a provider's refusal). Ask the person with your "
                     "question tool, saying what it said; start the same reviewer again only once they say so.")
        return " ".join(parts)
    if (k.get("labels") or {}).get("shepherdr.review"):
        # dmalis/shepherdr#4: Herdr started it (review_records.py): the same command starts it once more, never by hand
        # and never on the other CLI
        design = name.endswith("-review-design")   # feedback c9ffcc8272: a design round's, started again as one
        base = name[:-len("-design")] if design else name
        task = task_of(base)
        from .launch import own_path
        import shlex
        file = (k.get("labels") or {}).get("shepherdr.review.design")
        again = f"{own_path()} reviewed {task}" + ((f" --design {shlex.quote(file)}" if file else " --design <your design file>")
                                                    if design else "")
        parts.append(f"Run `{again}` (with your --folder) to start it once more; if that one fails "
                     "too, ask the person with your question tool, saying what failed.")
        return " ".join(parts)
    if why == "error":
        parts.append("Start it once more with a smaller prompt (only the diff and what it needs)")
    else:
        parts.append("Start it once more")
    # #434: a second failure may be a refusal, so the other CLI only on Herdr's word of that failure, never ahead of it
    parts[-1] += (f"; if that one fails too, wait for Herdr's notice of it and review with the other CLI only if "
                  f"that notice offers it again, its command `{cmd}`." if cmd else ".")
    if why != "error" and who == "codex" and platform.system() == "Darwin":
        parts.append("On a Mac this is often a system permission prompt for codex after a macOS update, out of sight "
                     "(even `codex --version` hangs): ask the person to look for it on the Mac's screen and allow it.")
    parts.append("If no reviewer can run, ask the person with your question tool, saying what failed.")
    return " ".join(parts)


def reviewer_pass(report, read=screen_text):
    """Every live reviewer here, each tick: one that ended in an error, showed nothing or froze on its first turn
    is ended (unless it already stopped) and its worker is told once, with why and what next."""
    d = hc_json("ls", "--label", "shepherdr.role=reviewer") or {}
    live = [k for k in d.get("terminals") or [] if k.get("state") == "live" and "/" not in str(k.get("address"))]
    state = _load()
    if not live and not state:
        return
    keep, at = {}, now()
    for row in live:
        k = hc_json("get", row["address"]) or row
        seen = keep[row["address"]] = dict(state.get(row["address"]) or {})
        if seen.get("told"):
            continue
        text = read(row["address"])
        v = verdict(k, seen, at, text)
        if seen.get("asked") and (not v or v[0] not in reviewer_start.WAITS):
            # #212: it moved on (begun, answered, or ended below): a wait notice still held for its worker is stale
            parent, name = seen.get("parent"), seen.get("name")
            if not reviewer_start.withdraw(seen) and not v and parent and name and reviewer_start.begun(k):
                # dmalis/shepherdr#346: one its worker already read is too: it hears that it has begun after all
                # (only on its own word, a status or a turn: a blank or unreadable screen says nothing)
                from .news import send_or_hold
                send_or_hold(parent, reviewer_start.moved_on(name))
        if not v:
            continue
        why, words = v
        if why in reviewer_start.WAITS:
            # #212: left running for the person; its worker hears once of each
            if seen.get("asked") != why:
                # dmalis/shepherdr#597: since when, for which task and why it waits, for the overdue list (never its
                # screen: only a start screen's own reason)
                seen.update(asked_at=at, task=(k.get("labels") or {}).get("shepherdr.task"),
                            asked_why=words if why == "startup" else None)
                parent = owner_of(k, hc_json)  # #544: its new worker once its own ended
                if parent:
                    from .news import send_or_hold
                    # #434: a screen that states a refusal (an expired sign-in) gets no "start it once more"
                    send_or_hold(parent, message(k, why, words, False, text) if why == "screen" and refused_why(k, why, words, text)
                                 else reviewer_start.message(k, why, words, FROZEN_MS, asked=reviewer_start.asks(text)))
                    seen["parent"], seen["name"] = parent, k.get("name") or row["address"]
                seen["asked"] = why
                report.setdefault("reviewers", []).append({"reviewer": k.get("name") or row["address"], "why": why,
                                                           "task": (k.get("labels") or {}).get("shepherdr.task"), "ended": False})
            continue
        ended = False
        if why != "error":
            from .tick import quiet_hc
            ended = quiet_hc("kill", k).returncode == 0
        parent = owner_of(k, hc_json)  # #544
        if parent:
            from .news import send_or_hold
            send_or_hold(parent, message(k, why, words, ended, text))
        seen["told"] = why
        report.setdefault("reviewers", []).append({"reviewer": k.get("name") or row["address"], "why": why,
                                                   "task": (k.get("labels") or {}).get("shepherdr.task"), "ended": ended})
    for address, old in state.items():
        if address not in keep and old.get("asked"):
            reviewer_start.withdraw(old)   # #212: it ended on its start screen (the person said No, or it was killed)
    if keep != state:
        _save(keep)
