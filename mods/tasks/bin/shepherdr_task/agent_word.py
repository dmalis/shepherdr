"""Agent state's word for one agent (docs/specs/layers/6-agent-state.md): starting, working, asking, resting or gone,
with since when, its cause, what it asks and its last sign of progress, worked out from herdr-core's own record. One
table, kept the same in service/agent-state.ts; both read test/agent-state-cases.json. A file of its own beside
agent_state.py: that one still compares a task's state raw (back_to_work) until the task store's enum (layer 5), and
a file that reads the generated enums is held to compare none raw (test_repo.ClosedSets)."""

from collections import namedtuple

from .agent_menu import menu_of
from .agents import front, startup_reason
from .base import at_rest
from .protocol_gen import AgentState, Kind, PromptKind

Word = namedtuple("Word", "state since cause asks progress", defaults=(None, None, None, None))

# the five words, for callers that compare a word and still compare other words raw (so import no generated module)
STARTING, WORKING, ASKING, RESTING, GONE = AgentState
# its turn isn't over: what the old predicates meant by "working or blocked"
MID_TURN = frozenset({WORKING, ASKING})
# news waits: its turn isn't over, or it hasn't taken its first message (#444)
NOT_YET = MID_TURN | {STARTING}

# herdr-core's status word (its Status.state) -> the word; an unknown word reads as resting, as idle did
FROM_STATUS = {"working": AgentState.WORKING, "blocked": AgentState.ASKING, "idle": AgentState.RESTING,
               "done": AgentState.RESTING, "error": AgentState.RESTING}
# what a blocked program waits on (herdr-core's kind) -> what it asks
ASKS = {"permission": PromptKind.PERMISSION, "question": Kind.QUESTION, "auth": PromptKind.SIGN_IN}
# a start screen's words (agents.startup_reason) -> what it asks; any other start screen asks for trust
SIGN_IN = ("Codex needs you to sign in", "Claude Code needs you to sign in")
LAUNCHING = "launching"
QUIET = "it reports no status"


def agent_state(k, screen=None):
    """The word for the agent in terminal k (herdr-core's record: hc get's, hc ls's, a snapshot's; None: no terminal).
    screen: its screen's text, only for a prompt its program doesn't report (a start screen before its first report,
    its own menu): it can make the word asking, never take asking away (a read never clears the way for a send)."""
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
    if state is AgentState.ASKING:
        return Word(state, since, asks=ASKS.get(st.get("kind")) if isinstance(st, dict) else None)
    if screen:
        menu = menu_of(screen)
        if menu:
            return Word(AgentState.ASKING, since, menu["what"], PromptKind.MENU)
        why = None if word else startup_reason((k.get("labels") or {}).get("shepherdr.agent") or "claude", screen)
        if why:
            return Word(AgentState.ASKING, since, why, PromptKind.SIGN_IN if why in SIGN_IN else PromptKind.TRUST)
    if state is None:   # no report yet: starting at turn 0; a record that doesn't give its turn can't say
        return Word(AgentState.STARTING, since, LAUNCHING) if k.get("turn") == 0 else Word(AgentState.RESTING, since, QUIET)
    first = k.get("first_message")
    if word != "error" and state is AgentState.RESTING and not k.get("turn") and isinstance(first, dict) and not first.get("started"):
        return Word(AgentState.STARTING, since, LAUNCHING if first.get("sent") else
                    f"its first message wasn't sent: {first.get('reason') or 'no reason given'}")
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
