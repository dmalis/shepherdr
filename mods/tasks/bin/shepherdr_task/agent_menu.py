"""An agent's own in-session menu that waits on the person (dmalis/shepherdr never-stalls 4a), read only from what its
screen shows, as the trust screen is (agents.startup_reason).

Two menus now: Codex's rate-limit model switch ("Approaching rate limits" / "Switch to <model> for lower credit usage?"
over "Switch to …", "Keep current model", "Keep current model (never show again)"), and Claude Code's usage-limit menu
("You've hit your session limit · resets 4pm" over "Stop and wait for limit to reset" and the rest, footer "Enter to
confirm · Esc to cancel"; layer 6b, from Claude Code 2.1.335's own program text, not yet seen live), with when its
limit resets. Each is the person's to answer, in its terminal: Shepherdr and its agents never answer it, press a key in it, type a message into it, end the agent for it or
read the plan usage behind it (AGENTS.md "Nothing that risks a ban"). Only while it is open: its heading line, then its
numbered choices with the selection cursor on one, then its footer among the screen's last lines (Codex 0.172, seen
live: "enter select · esc back") with no input prompt after the choices, so an agent's own words about the menu (quoted
findings, an echoed prompt) or a menu already answered are never it. The service's twin is core/screens.js
agentMenuOf; both read test/agent-menu-screens.json.
"""

import re

from .ask_closed import notice
from .wait_words import wait_line  # #584: the one wait, in the same words everywhere

FOOTER = re.compile(r"press enter to confirm|^\s*enter select\b", re.I)
CURSOR_CHOICE = re.compile(r"^\s*[❯›▶►➤→>]\s*\d{1,2}[.)]\s")
PROMPT_LINE = re.compile(r"^\s*[❯›>](?!\s*\d{1,2}[.)]\s)")
# Each menu: its heading, a choice only it has, its footer, its selection cursor, the input prompt that shows it
# answered (None: its footer among the screen's last lines is enough, as Claude Code draws its input box under any
# answer), and where its heading says when the limit resets. core/screens.js AGENT_MENUS is the same table.
MENUS = (
    {"id": "rate-limit", "cli": "Codex", "what": "its rate-limit menu",
     "head": re.compile(r"^\s*Approaching rate limits\s*$"),
     "choice": re.compile(r"^\s*(?:[❯›▶►➤→>]\s*)?\d{1,2}[.)]\s+Keep current model\b"),
     "foot": FOOTER, "cursor": CURSOR_CHOICE, "prompt": PROMPT_LINE, "reset": None},
    {"id": "usage-limit", "cli": "Claude Code", "what": "its usage-limit menu",
     "head": re.compile(r"^\s*(?:You've hit your .*\blimit\b|Usage limit reached\b)"),
     "choice": re.compile(r"^\s*(?:❯\s*)?(?:\d{1,2}[.)]\s+)?Stop and wait for limit to reset\b"),
     "foot": re.compile(r"^\s*Enter to confirm\b", re.I), "cursor": re.compile(r"^\s*❯\s*\S"), "prompt": None,
     "reset": re.compile(r"\bresets\s+(.+?)\s*$")},
)


def _open(m, lines):
    """Its heading line, when the menu is open on these lines, else None."""
    filled = [i for i, line in enumerate(lines) if line.strip()]
    foot = [i for i in filled[-3:] if m["foot"].search(lines[i])]
    if not foot:
        return None
    choice = [i for i in range(foot[-1]) if m["choice"].search(lines[i])]
    if not choice or (m["prompt"] and any(m["prompt"].search(line) for line in lines[choice[-1] + 1:])):
        return None
    head = [i for i in range(choice[-1]) if m["head"].search(lines[i])]
    if not head or not any(m["cursor"].search(line) for line in lines[head[-1] + 1:foot[-1]]):
        return None
    return lines[head[-1]]


def menu_of(text):
    """The known menu a visible screen shows open now ({id, cli, what}, and reset: when its limit resets, in its own
    words, where its heading says), else None."""
    lines = [re.sub(r"[│┃]", " ", line).rstrip() for line in str(text or "").split("\n")][-40:]
    for m in MENUS:
        head = _open(m, lines)
        if head:
            reset = m["reset"] and m["reset"].search(head)
            return {**{k: m[k] for k in ("id", "cli", "what")}, **({"reset": reset.group(1)} if reset else {})}
    return None


@notice  # dmalis/shepherdr#639: Herdr's own words, never someone writing to an open ask
def note(name, menu, findings=True):
    """What a worker hears when its reviewer or helper waits on its own menu: whose it is, and what to do next.
    findings: its turn ended (it may have given them), else it stopped mid-turn on the menu."""
    what = menu["what"][4:] if menu["what"].startswith("its ") else menu["what"]
    head = (f"Herdr: {name} waits on {menu['cli']}'s own {what}. That menu is the person's to answer in its terminal (Shepherdr shows them where it waits under Needs you), never yours or Shepherdr's: "
            "don't press keys in it, don't send it messages, and this time don't end it with `hc kill` (that overrides "
            "your brief's \"then end it\" for this one; it ends with you).")
    if findings:
        return head + (f" If its findings are there, they are above the menu: read them (`hc read {name} --lines 400`) and "
                       "go on, recording the round as usual. If they aren't, it is no review round: don't record it.")
    from .launch import own_path
    return head + (f" It stopped before its findings: it goes on once the person answers, so wait for it again "
                   f"({wait_line(name, own_path())}). Until it gives them, it is no review round.")
