"""Agent state's word for one agent (docs/specs/layers/6-agent-state.md): starting, working, asking, resting or gone,
with since when, its cause, what it asks and its last sign of progress, worked out from herdr-core's own record. One
table, kept the same in service/agent-state.ts; both read test/agent-state-cases.json. A file of its own beside
agent_state.py: that one still compares a task's state raw (back_to_work) until the task store's enum (layer 5), and
a file that reads the generated enums is held to compare none raw (test_repo.ClosedSets)."""

from collections import namedtuple

from . import harness
from .agents import REASONS, front
from .base import at_rest
from .protocol_gen import AgentState, PromptKind

Word = namedtuple("Word", "state since cause asks progress", defaults=(None, None, None, None))

# the five words, for callers that compare a word and still compare other words raw (so import no generated module)
STARTING, WORKING, ASKING, RESTING, GONE = AgentState
# its turn isn't over: what the old predicates meant by "working or blocked"
MID_TURN = frozenset({WORKING, ASKING})
# news waits: its turn isn't over, or it hasn't taken its first message (#444)
NOT_YET = MID_TURN | {STARTING}

# what an asking agent asks only before its session begins (a start screen), in the words a person reads
START_ASKS = {PromptKind.TRUST: REASONS["trust"], PromptKind.SIGN_IN: REASONS["signed_out"]}

# herdr-core's status word (its Status.state) -> the word; an unknown word reads as resting, as idle did
FROM_STATUS = {"working": AgentState.WORKING, "blocked": AgentState.ASKING, "idle": AgentState.RESTING,
               "done": AgentState.RESTING, "error": AgentState.RESTING}
LAUNCHING = "launching"
# herdr-core couldn't hand its first message in (a start screen was up then) and never tries it again: the cause of
# a start that only ends with a message from elsewhere (send_gate.py lets one through; agent-state.ts the same words)
UNSENT = "its first message wasn't sent"
QUIET = "it reports no status"


def agent_state(k, screen=None):
    """The word for the agent in terminal k (herdr-core's record: hc get's, hc ls's, a snapshot's; None: no terminal).
    screen: its screen's text, only for a prompt its program doesn't report (a start screen before its first report,
    its own menu): it can make the word asking, or say what an ask waits on, never take asking away (a read never
    clears the way for a send). What a program reports, and what only its screen shows, is its harness's (harness.py)."""
    if not k:
        return Word(AgentState.GONE, cause="no terminal")
    if k.get("state", "live") != "live":   # a record that doesn't say is a live one (hc ls's rows)
        return Word(AgentState.GONE, k.get("finished_ms"), k.get("reason") or "finished")
    if front(dict(k, state="live")) == "shell":
        return Word(AgentState.GONE, k.get("status_ms"), "its agent exited: a plain shell")
    st = at_rest(k.get("status"))
    word = st.get("state") if isinstance(st, dict) else st
    since = k.get("status_ms")
    state = FROM_STATUS.get(word, AgentState.RESTING) if word else None
    h = harness.of(k)
    seen = harness.shown(h, screen, bool(word)) if screen else None
    if seen:
        return Word(AgentState.ASKING, since, seen[1], seen[0])
    if state is AgentState.ASKING:
        return Word(state, since, asks=harness.asks(h, st))
    if state is None:   # no report yet: starting at turn 0; a record that doesn't give its turn can't say
        return Word(AgentState.STARTING, since, LAUNCHING) if k.get("turn") == 0 else Word(AgentState.RESTING, since, QUIET)
    first = k.get("first_message")
    if word != "error" and state is AgentState.RESTING and not k.get("turn") and isinstance(first, dict) and not first.get("started"):
        return Word(AgentState.STARTING, since, LAUNCHING if first.get("sent") else
                    f"{UNSENT}: {first.get('reason') or 'no reason given'}")
    if state is AgentState.WORKING:
        return Word(state, since, progress=since)
    if word == "error":
        return Word(state, since, f"it reported an error: {(st.get('msg') if isinstance(st, dict) else None) or 'no message'}")
    return Word(state, since)


def rests_clean(k):
    """Resting after a turn it ended itself, without an error: the only rest in which its terminal may be ended (a
    resting word with a cause is an error, or a program that reports nothing)."""
    w = agent_state(k)
    return w.state is AgentState.RESTING and w.cause is None


# The stall rule (layer 6c, docs/specs/layers/6-agent-state.md "Part 6c, as built"; #830: stall news was false 4 of 4
# times): since when it stalled, and its cause ("cause unknown: …" says what was seen when nothing more is known).
Stall = namedtuple("Stall", "since cause")
NO_SIGNAL = "cause unknown: no signal, no running command and no log growth"
NOT_STARTED = "cause unknown: it hasn't started, no signal and no log growth"


def stall(word, now, limit_ms, child=False, log_ms=None, waits=None):
    """A Stall when an agent whose turn is in progress (or still starting) shows no sign of work for longer than
    limit_ms, else None. Signs of work: herdr-core's (its word's progress, or since), a running child (a long test, a
    build: child=True), its log growing (log_ms, when it last grew), and its own stated wait (waits: (its words, when
    it said them, until when or None)): while that lasts there is no stall, it is shown instead; once its time is
    past, the stall says so. An asking agent is shown asking, a resting or gone one has no turn: none of them stalls."""
    if word.state not in (WORKING, STARTING) or child:
        return None
    words, said, until = waits if waits else (None, None, None)
    if until is not None:
        if now <= until:
            return None
        # a sign of work since it ran out, within the limit, is work (layer 6c's review)
        fresh = max((t for t in (word.progress, word.since, log_ms) if t is not None and t > until), default=None)
        if fresh is not None and now - fresh <= limit_ms:
            return None
        return Stall(until, f"its stated wait ran out: {words}")
    last = max((t for t in (word.progress, word.since, log_ms, said) if t is not None), default=None)
    if last is None or now - last <= limit_ms:
        return None
    return Stall(last, NOT_STARTED if word.state is STARTING else NO_SIGNAL)
