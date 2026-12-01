"""dmalis/shepherdr#730, slice 4: each repo's Assistant offers the repo's task switches to the person once: after the
update that grouped them (Starting, Working, Review, Landing, Telling you), and when a new repo is first set up.

offer_pass (from the tick) finds each live Assistant whose space sits on a git repo not offered yet, and sends it one
switch-offer notice: the repo's switches as they apply now, by group, and what to do with them: one question card the
person confirms, changes (Settings › Tasks, the repo's page) or declines. The Assistant never changes a switch itself
(its settings note says so too: assistant_settings.OFFER_ROW). STATE keeps each repo offered, written before the send
and put back when it fails, so it is offered once, whatever restarts.
"""

import json
import os

from .base import STORE, hc_json, now

STATE = os.path.join(STORE, ".switch-offer.json")
GROUPS = (("Starting", ("agent", "worktrees", "base", "setup", "notes")),
          ("Working", ("decides", "proof")),
          ("Review", ("review", "not_green")),
          ("Landing", ("merge", "ask_first", "vision_changes")),
          ("Telling you", ("daily_note",)))
ASK = ("Offer the person {name}'s task switches once, on one question card (your question tool), with your recommendation "
       "first: Confirm (they stay as they are), Change (they open Settings › Tasks, then {name}, and change what they "
       "want there) or Decline (nothing changes, and it isn't offered again). Never change a switch yourself, whatever "
       "they answer. Its switches now, by the task's life:")


def text(name, rs):
    by = {r["key"]: r for r in rs}
    lines = [ASK.format(name=name)]
    for group, keys in GROUPS:
        got = [f"{by[k]['label']}: {by[k]['text']}" for k in keys if k in by]
        if got:
            lines.append(f"- {group}: " + "; ".join(got))
    return "\n".join(lines)


def read_state():
    try:
        with open(STATE) as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(st):
    tmp = f"{STATE}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def repo_of(space, d):
    """The git repo (its main checkout) the space sits on, or None (a plain folder, Everything, unknown)."""
    from .assistant_settings import space_folder
    from .store import locate
    folder = space_folder(space, d)
    if not folder:
        return None
    try:
        loc = locate(folder)
    except Exception:  # noqa: BLE001: a folder gone or unreadable is no repo
        return None
    return loc["folder"] if loc.get("kind") == "repo" else None


def offer_pass(report):
    """Each live Assistant on a repo not offered yet gets its one switch-offer notice. Never raises."""
    from .assistant_settings import rows, space_of
    from .launch import coordinators, is_coordinator
    from .news import hold
    from .settings import read_settings
    st = read_state()
    d = read_settings()
    for addr in coordinators():
        try:
            k = hc_json("get", addr) or {}
            if k.get("state") != "live" or not is_coordinator(k) or not k.get("turn"):
                continue   # just started: it hears it after its first turn
            space = space_of(k)
            folder = repo_of(space, d) if space else None
            if not folder or folder in st:
                continue
            msg = text(os.path.basename(folder.rstrip("/")), rows(space, d, folder))
            st[folder] = now()
            write_state(st)   # kept first: a crash after the send never offers it twice
            try:
                esc = msg.replace("<", "‹").replace(">", "›")
                hold(addr, f'<shepherdr-news event="switch-offer">{esc}</shepherdr-news>', "news")
            except Exception:  # noqa: BLE001
                st.pop(folder, None)
                write_state(st)
                continue
            report.setdefault("switch_offer", []).append(os.path.basename(folder))
        except Exception as e:  # noqa: BLE001: never stops the tick
            report.setdefault("switch_offer_error", []).append(str(e)[:200])
