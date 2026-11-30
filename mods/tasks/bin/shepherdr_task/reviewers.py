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


# dmalis/shepherdr#725: a reviewer Herdr started that gave its answer while its worker sits idle: the worker hears once
WOKE = "~woke"   # in the state file beside the reviewers: never an hc address
WAKE_GAP_MS = 10 * 60 * 1000
FINISHED = ("Herdr: your reviewer {name} has finished its answer. Run `{again}` (with your --folder): Herdr records its "
            "own findings. It is no review round until you do.")


def task_row(key):
    """The saved task a shepherdr.task label names ("<list>#<id>"), read only, or None."""
    from .store import read_list, store_files
    slug, _, n = str(key or "").rpartition("#")
    for p in store_files():
        if os.path.basename(p)[:-5] != slug:
            continue
        d = read_list(p) or {}
        return next((t for t in d.get("tasks") or [] if str(t.get("id")) == n), None)
    return None


def answered(k):
    """Its own session log (the CLI's local file, found from its process as review_records reads it) holds the finished
    answer of its first turn: something to collect."""
    from .review_log import first_answer
    from .sessions import session_of
    pid = (k.get("foreground") or {}).get("pid")
    try:
        log = session_of(pid)[1] if pid else None
        return bool(log) and first_answer(log, (k.get("labels") or {}).get("shepherdr.review"))[0] is not None
    except Exception:  # noqa: BLE001: a process gone mid-read, a log not there yet: nothing to collect yet
        return False


@notice  # dmalis/shepherdr#639: Herdr's own words, never someone writing to an open ask
def finished_words(name):
    from .launch import own_path
    return FINISHED.format(name=name, again=f"{own_path()} reviewed {task_of(name)}")


def wake(k, seen, get=None, woken=None, has_answer=None):
    """dmalis/shepherdr#725: a reviewer Herdr started (its shepherdr.review label) whose first turn's answer is in its
    log, while its worker is idle (it stopped waiting: a message cut its wait short) and its task isn't stopped, tells
    that worker once to collect it, as task news goes (news.send_or_hold), marked as Herdr's own notice. One notice a
    worker each WAKE_GAP_MS (woken: {worker: when}). Returns the worker's address when told. Only words: nothing
    typed into the reviewer, nothing answered for it."""
    get = get or hc_json
    labels = k.get("labels") or {}
    if seen.get("woke") or not labels.get("shepherdr.review") or labels.get("shepherdr.review.design"):
        return None
    if str(k.get("name") or "").endswith("-review-design"):
        return None
    if not ((k.get("turn") or 0) >= 1 and status_word(k) in ("idle", "done")):
        return None
    parent = owner_of(k, get)
    if not parent or (woken is not None and parent in woken):   # told a moment ago: reviewed collects all at once
        return None
    pk = get("get", parent)
    if not pk or pk.get("state") != "live" or status_word(pk) not in ("idle", "done"):
        return None   # at work (its own wait-for sees the end): never a nudge it doesn't need
    t = task_row(labels.get("shepherdr.task"))
    if not t or t.get("state") != "running" or t.get("stopped_by"):
        return None   # the person's Stop (or a task no longer at work): its worker stays as they left it
    if not (has_answer or answered)(k):
        return None   # nothing to collect yet: reviewed would only say to wait
    from .news import send_or_hold
    if send_or_hold(parent, finished_words(k.get("name") or k["address"])) in ("sent", "held"):
        seen["woke"] = now()
        if woken is not None:
            woken[parent] = now()
        return parent
    return None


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
    # dmalis/shepherdr#725: each worker told its reviewer finished, and when: one notice a worker at most each WAKE_GAP_MS
    woken = {p: w for p, w in (state.get(WOKE) or {}).items() if at - w < WAKE_GAP_MS}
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
            if wake(k, seen, woken=woken):   # dmalis/shepherdr#725: its answer is in while its worker sits idle
                report.setdefault("reviewers", []).append({"reviewer": k.get("name") or row["address"], "why": "finished",
                                                           "task": (k.get("labels") or {}).get("shepherdr.task"), "ended": False})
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
    if woken:
        keep[WOKE] = woken
    if keep != state:
        _save(keep)
