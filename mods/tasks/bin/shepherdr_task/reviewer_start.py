"""A reviewer still on its CLI's start screen is waiting on the person, not frozen (dmalis/shepherdr#212).

Codex 0.172's folder-trust screen ("Folder access … Trust this folder?") and Claude Code's --add-dir one ("Is this a
directory you created or one you trust?") hold a reviewer before it reads its prompt, and herdr-core reports no status
for either. reviewers.py counted that as frozen after 5 minutes: it ended the reviewer and told its worker it "froze
before its first answer", so the worker started it again, switched CLI, then answered the next trust screen itself.

Now such a reviewer is left running and its worker hears once, at once, what it waits on and that the screen is the
person's to answer (Shepherdr's trust card, or its terminal). One that reported no status at all for START_MS on an
unchanged screen nobody recognises is told early too ("screen"), but stays bounded: still ended as frozen at
reviewers.FROZEN_MS, as before (a Codex "Working" that never moves can report no status). A notice still held for a
busy worker is withdrawn once its reviewer moved on (withdraw).
Nothing here presses a key or answers a screen (AGENTS.md "Nothing that risks a ban").
"""

import datetime
import re

from .agent_word import ASKING, START_ASKS, STARTING, WORKING, agent_state
from .ask_closed import notice
from .agents import ASKS, screen_line, startup_reason, status_word
from .base import now

# Still the same screen this long and no status ever reported: it hasn't begun its session (both CLIs report working
# within seconds of reading their prompt).
START_MS = 90 * 1000
# What these verdicts are: the person's to answer, so the reviewer is never ended for them.
WAITS = ("startup", "screen")
CLI = {"codex": "Codex", "claude": "Claude Code"}


def cli_of(k):
    return (k.get("labels") or {}).get("shepherdr.agent") or ("codex" if "codex" in str(k.get("agent") or "") else "claude")


def start_screen(k, text):
    """("startup", its reason) while reviewer k shows a start screen the person answers (trust, hooks, sign-in), else
    None. Only before its session began: a reported status means it is past its start screens."""
    if status_word(k) not in (None, "", "blocked") or not text:
        return None
    reason = startup_reason(cli_of(k), text)
    return ("startup", reason) if reason else None


def before_session(k):
    """It has reported no status at all: still before its session (a start screen, or a slow start)."""
    return not status_word(k)


def first_turn(k, text):
    """What reviewer k does before its first turn has ended, from its agent word (layer 6, agent_word.agent_state):
    {state, words}, words the rest of a sentence that starts with its name. state: "working"; "starting" (just started:
    wait again); "start-screen" (the person's to answer); "stopped" (needs a look). None once a turn ended, when it
    isn't live, or while it waits on a prompt in its turn (wait-for says that itself). text: its screen's, or None.
    #830: "turn 0" alone never told working from stuck, so its worker read the screen by hand."""
    if not k or k.get("state", "live") != "live" or k.get("turn"):
        return None
    word = agent_state(k, text)
    born = k.get("created_ms")
    at = word.since or born
    since = f" since {datetime.datetime.fromtimestamp(at / 1000):%H:%M}" if at else ""

    def said(state, words):
        return {"state": state, "words": words}
    if word.state is WORKING:
        return said("working", f"is working{since} (first turn)")
    if word.state is ASKING:
        screen = start_screen(k, text)
        asked = screen[1] if screen else START_ASKS.get(word.asks)
        return said("start-screen", f"is on its start screen{since}: {asked}") if asked else None
    if not born:
        return None   # its start unknown, as agents.not_begun: nothing to claim
    if now() - born < START_MS:
        return said("starting", f"is starting{since}")
    if word.state is STARTING and before_session(k):
        line = screen_line(text)
        seen = f"its screen {'asks' if asks(text) else 'ends'} \"{line[:80]}\"" if line else "it reports no status"
        return said("start-screen", f"is on its start screen{since}: {seen}")
    return said("stopped", f"has stopped before its first turn{since}: {word.cause or 'idle, with no turn yet'}")


# A step its CLI shows as done or under way: Codex's "• Ran …", Claude Code's "⏺ Bash(…)"; never its own "Working (…)"
# footer or a bare bullet.
STEP = re.compile(r"^\s*[•⏺●]\s+(?!Working\b|Thinking\b)(\S.*?)\s*$")


def activity(k, text):
    """Feedback a3272533e0: what reviewer k does in a later turn that is still going, for wait-for's timeout: {since:
    when its working began (ms, herdr-core's status change), step: its screen's last step or None}. None unless it is
    live and working past its first turn (first_turn() says the rest)."""
    if not k or k.get("state", "live") != "live" or not k.get("turn"):
        return None
    word = agent_state(k, text)
    if word.state is not WORKING:
        return None
    steps = [m.group(1) for m in map(STEP.match, str(text or "").splitlines()) if m]
    return {"since": word.since, "step": steps[-1][:120] if steps else None}


def activity_words(act, turn):
    """"since 14:02 (turn 2), its last step “Ran pytest”", or "" when nothing is known."""
    if not act:
        return ""
    since = f" since {datetime.datetime.fromtimestamp(act['since'] / 1000):%H:%M}" if act.get("since") else ""
    step = f", its last step \u201c{act['step']}\u201d" if act.get("step") else ""
    return f"{since} (turn {turn}){step}"


def next_step(state, name):
    """What its waiter does about first_turn's state."""
    if state == "start-screen":
        return (f"`hc read {name}` shows it: that screen is the person's to answer, so tell them \"Your reviewer is waiting "
                "on a startup screen; answer it in its terminal\", never press keys in it, then wait for it again.")
    if state == "stopped":
        return f"`hc read {name}` to see why."
    return "wait for it again."


def asks(text):
    """dmalis/shepherdr#560: its screen's last line asks something (a question, a yes/no choice, "Enter to confirm")."""
    return bool(ASKS.search(screen_line(text)))


@notice  # dmalis/shepherdr#639: Herdr's own words, never someone writing to an open ask
def message(k, why, words, end_ms=5 * 60 * 1000, asked=False):
    """What its worker hears: what it waits on, that it is the person's, that it was left running and what to do."""
    name = k.get("name") or k["address"]
    cli = CLI.get(cli_of(k), "Its CLI")
    # dmalis/shepherdr#475: the same wait as the brief's (#215): hc wait alone can end at its startup, turn 0
    from .launch import own_path
    from .wait_words import wait_line  # #584: the one wait, in the same words everywhere
    wait = wait_line(name, own_path())
    if why == "startup":
        return (f'Herdr: your reviewer {name} hasn\'t begun its review: {cli} is waiting on its start screen ("{words}") '
                "and hasn't read your prompt yet. That screen is the person's to answer: Shepherdr shows them a card for "
                "it under Needs you, and they can answer it in its terminal. Never press keys in it yourself, and don't "
                "start another reviewer to get around it: it would stop on the same kind of screen. I left it running. "
                f"Wait for it ({wait}): it begins once they answer. If it ends because they said "
                "No, ask the person with your question tool how to review.")
    return (f"Herdr: your reviewer {name} hasn't begun its session: {cli}'s screen has stayed the same for "
            f"{START_MS // 1000} s before it read your prompt" + (f' (its last line: "{words}")' if words else "") + ". "
            "It may be waiting on a start screen (trust, hooks, imports or sign-in), which is the person's to answer: "
            f"read it (`hc read {name}`) and, if it asks something, tell the person \"Your reviewer is waiting on a "
            f"startup screen; answer it in its terminal\", then wait again ({wait}). Never press keys in it yourself. " +
            ("Its screen asks something, so I left it running for the person: its task shows under Needs you with that "
             "line. " if asked else
             f"I left it running for now; if its screen still hasn't changed {end_ms // 60000} minutes in, I'll end it as frozen. ") +
            f"If it shows no question, end it now (`hc kill {name}`) and start it once more; it is no review round.")


def withdraw(seen):
    """Drops the wait notice (message) still held for its worker (news.hold: a Codex worker busy in `hc wait` gets
    held messages only once it's idle): once the reviewer moved on, it would tell the worker of a screen that's gone.
    seen: the reviewer's kept state ({asked, parent, name}); its notice keys are cleared.
    Returns whether a held notice was dropped: False when it had already reached the worker."""
    parent, name = seen.pop("parent", None), seen.pop("name", None)
    seen.pop("asked", None)
    if not parent or not name:
        return False
    from .news import held_messages
    head = (f"Herdr: your reviewer {name} hasn't begun its review:", f"Herdr: your reviewer {name} hasn't begun its session:")
    with held_messages() as held:
        items = held.get(parent)
        if not items:
            return False
        before = len(items)
        items[:] = [x for x in items if not str(x.get("text") or "").startswith(head)]
        if not items:
            held.pop(parent)
        return len(items) < before


def begun(k):
    """Its session began, by its own word: it reported a status past its start screens, or took a turn."""
    return status_word(k) not in (None, "", "blocked") or bool(k.get("turn"))


@notice  # dmalis/shepherdr#639: Herdr's own words, never someone writing to an open ask
def moved_on(name):
    """dmalis/shepherdr#346: what its worker hears once a reviewer it was told is waiting on its start screen has begun
    after all (the person answered it, or it started late): the notice it already read is out of date."""
    from .launch import own_path
    from .wait_words import wait_line
    return (f"Herdr: your reviewer {name} has begun now: it is past its start screen, so my notice that it hasn't begun "
            f"is out of date and nobody needs to answer anything. Keep waiting for it ({wait_line(name, own_path())}).")
