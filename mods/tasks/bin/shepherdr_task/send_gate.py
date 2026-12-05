"""The send gate (layer 9, part 9c: docs/specs/layers/9-safe-delivery-and-settlement.md; communication.md G9): the check
made right before text is typed into an agent's terminal, on Agent state's word (agent_word.py). A send to an agent
that is starting or asking is held, never typed: herdr-core's send ends with Enter, and Enter on a start screen or a
prompt would answer it for the developer. Working and resting agents are left to the sender's own rules (a mid-turn
send is queued by the agent or held on purpose), and a gone one to the send path's refusal. Both languages play
test/send-gate-cases.json (the service's twin: service/send-gate.ts, which also holds while its stream isn't known).

Behind the switch `safe-delivery` (Settings › Plugins, off by default): off, every send path decides as before."""

from collections import namedtuple

from .agent_word import ASKING, STARTING, UNSENT, agent_state
from .base import plugin_opted_in

SWITCH = "safe-delivery"

# what holds a send: the agent's word
HOLDS = frozenset({STARTING, ASKING})

Hold = namedtuple("Hold", "state why")


def hold(k):
    """Why a message to the agent in terminal k (herdr-core's record) can't be typed now, as a Hold(state, why), or None
    when it may be. Pure: the switch is the caller's (held())."""
    w = agent_state(k)
    if w.state not in HOLDS:
        return None
    # idle at turn 0 with its first message unsent (a start screen was up then; herdr-core never tries it again): past
    # its start, at its prompt, so a send may be typed (service/send-gate.ts holdOf, the same rule)
    if w.state is STARTING and (w.cause or "").startswith(UNSENT):
        return None
    if w.state is STARTING:
        return Hold(w.state, f"it is still starting ({w.cause or 'launching'}); it goes once it has begun")
    return Hold(w.state, f"it waits on its own {w.asks or 'prompt'}, which only the developer answers; it goes once that's answered")


def on():
    """The switch, safe-delivery, is on (off by default)."""
    return plugin_opted_in(SWITCH)


def held(k):
    """The gate as a send path asks it: hold(k) while the switch is on, else None (today's behaviour)."""
    return hold(k) if on() else None
