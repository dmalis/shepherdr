"""An agent's own in-session menu that waits on the person (dmalis/shepherdr never-stalls 4a), read only from what its
screen shows, as the trust screen is (agents.startup_reason).

One menu now: Codex's rate-limit model switch ("Approaching rate limits" / "Switch to <model> for lower credit usage?"
over "Switch to …", "Keep current model", "Keep current model (never show again)"). It is the person's to answer, in its
terminal: Shepherdr and its agents never answer it, press a key in it, type a message into it, end the agent for it or
read the plan usage behind it (AGENTS.md "Nothing that risks a ban"). Only while it is open: its heading line, then its
numbered choices with the selection cursor on one, then its footer among the screen's last lines (Codex 0.172, seen
live: "enter select · esc back") with no input prompt after the choices, so an agent's own words about the menu (quoted
findings, an echoed prompt) or a menu already answered are never it. The service's twin is core/screens.js
agentMenuOf; both read test/agent-menu-screens.json.
"""

import re

from .ask_closed import notice
from .wait_words import wait_line  # #584: the one wait, in the same words everywhere

MENUS = (
    {"id": "rate-limit", "cli": "Codex", "what": "its rate-limit menu",
     "head": re.compile(r"^\s*Approaching rate limits\s*$"),
     "choice": re.compile(r"^\s*(?:[❯›▶►➤→>]\s*)?\d{1,2}[.)]\s+Keep current model\b")},
)
FOOTER = re.compile(r"press enter to confirm|^\s*enter select\b", re.I)
CURSOR_CHOICE = re.compile(r"^\s*[❯›▶►➤→>]\s*\d{1,2}[.)]\s")
PROMPT_LINE = re.compile(r"^\s*[❯›>](?!\s*\d{1,2}[.)]\s)")


def _open(m, lines):
    filled = [i for i, line in enumerate(lines) if line.strip()]
    foot = [i for i in filled[-3:] if FOOTER.search(lines[i])]
    if not foot:
        return False
    choice = [i for i in range(foot[-1]) if m["choice"].search(lines[i])]
    if not choice or any(PROMPT_LINE.search(line) for line in lines[choice[-1] + 1:]):
        return False
    head = [i for i in range(choice[-1]) if m["head"].search(lines[i])]
    return bool(head) and any(CURSOR_CHOICE.search(line) for line in lines[head[-1] + 1:foot[-1]])


def menu_of(text):
    """The known menu a visible screen shows open now ({id, cli, what}), else None."""
    lines = [re.sub(r"[│┃]", " ", line).rstrip() for line in str(text or "").split("\n")][-40:]
    for m in MENUS:
        if _open(m, lines):
            return {k: m[k] for k in ("id", "cli", "what")}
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
