"""dmalis/shepherdr#730, slice 4: each repo's Assistant offers the repo's task switches to the person once: after the
update that grouped them (Starting, Working, Review, Landing, Telling you), and when a new repo is first set up.

offer_pass (from the tick) finds each live Assistant whose space sits on a git repo not offered yet, and sends it one
switch-offer notice: the repo's switches as they apply now, by group, and what to do with them: one question card the
person confirms, changes (Settings › Tasks, the repo's page) or declines. The Assistant never changes a switch itself
(its settings note says so too: assistant_settings.OFFER_ROW). STATE keeps each repo offered, written before the send
and put back when it fails, so it is offered once, whatever restarts. The notice carries a mark (held_marks): one whose
hold was lost before it reached the Assistant (its terminal gone, a hold run out) goes again to the repo's Assistant
then, at most TRIES times in all; once delivered it is done.
"""

import json
import os

from .base import STORE, hc_json, now

STATE = os.path.join(STORE, ".switch-offer.json")   # {repo folder: {"mark", "tries", "at"} while going, {"done"} once there}
TRIES = 3   # a notice whose hold is lost goes again, at most this many times in all
GROUPS = (("Starting", ("agent", "worktrees", "base", "setup", "notes")),
          ("Working", ("decides", "proof", "build_to_last")),
          ("Review", ("review", "not_green")),
          ("Landing", ("merge", "main_breaks", "ask_first", "ban_risk", "vision_changes")),
          ("Telling you", ("daily_note",)))
ASK = ("Offer the person {name}'s task switches once, on one question card (your question tool). First look at the repo "
       "(its README, VISION.md, CI checks, what its tasks have needed) and recommend, for each switch you would change, "
       "the value and one plain reason; when none needs changing, say so. Then: Confirm (they stay as they are), Change "
       "(they open Settings › Tasks, then {name}, and set what they want there) or Decline (nothing changes, and it "
       "isn't offered again). Never change a switch yourself, whatever they answer. Its switches now, by the task's life:")


def offer_rows(space, d, folder):
    """The settings note's rows (assistant_settings.rows), plus Landing's rows the note leaves out for room (its vision
    part says the vision's): Ban risk (unless the Assistant decides it), When main breaks (#760) and Changes to the vision
    file. Build to last (#794) says only its value here: its row's words are for the Assistant, not the person's card."""
    from . import build_to_last, landing, main_breaks, vision_hold
    from .assistant_settings import BAN_SHORT, layers, resolve, rows
    t = resolve(layers(d, space, folder)).get("tasks") or {}
    mb = main_breaks.value_of(t.get(main_breaks.KEY)) or main_breaks.DEFAULT
    vc = vision_hold.value_of(t.get(vision_hold.KEY)) or vision_hold.DEFAULT
    short = {build_to_last.KEY: build_to_last.OFFER}
    got = [{**r, "text": short[r["key"]][r["value"]]} if r["key"] in short else r for r in rows(space, d, folder)]
    ban = landing.ban_of(t.get(landing.BAN_KEY)) or landing.BAN_DEFAULT
    return [*got,
            # Ban risk: the note says it only when the Assistant decides it; the offer always names it
            *([] if any(r["key"] == "ban_risk" for r in got) else
              [{"key": "ban_risk", "label": landing.BAN_LABEL, "text": BAN_SHORT[ban]}]),
            {"key": "main_breaks", "label": "When main breaks",
             "text": "hold merges (while the base branch is red on GitHub, nothing merges into it without the person's "
                     "own Accept)" if mb == "hold" else "off (tasks merge whatever state their base branch is in)"},
            {"key": "vision_changes", "label": "Changes to the vision file",
             "text": "wait for the person's Accept" if vc == "accept" else "like any other change"}]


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


def same(a, b):
    return bool(a and b) and os.path.realpath(os.path.expanduser(a)) == os.path.realpath(os.path.expanduser(b))


def assistants(d=None):
    """Each live Assistant, as (address, its hc record, its space, the folder that space sits on: the main checkout of
    its repo when it is one, so a space on a subfolder counts as its repo's)."""
    from .assistant_settings import space_folder, space_of
    from .launch import coordinators, is_coordinator
    for addr in coordinators():
        k = hc_json("get", addr) or {}
        if k.get("state") != "live" or not is_coordinator(k):
            continue
        space = space_of(k)
        folder = space_folder(space, d) if space else None
        if folder:
            yield addr, k, space, folder


def delivery(entry):
    """Where a notice sent once stands, by its STATE entry ({"mark", "tries"}): "sent" (its Assistant has it), "wait"
    (held for it), "send" (its hold was lost: a terminal gone, a hold run out; sent again, to the repo's Assistant now)
    or "done" (an older entry, or given up after TRIES)."""
    if not isinstance(entry, dict) or entry.get("done") or not entry.get("mark"):
        return "done"
    from .held_marks import state
    got = state([entry["mark"]]).get(entry["mark"])
    if got in ("sent", "held"):
        return "sent" if got == "sent" else "wait"
    return "send" if int(entry.get("tries") or 0) < TRIES else "done"


def send(addr, event, msg, mark):
    """One notice to an Assistant, held while the person writes to it, asked after by mark (held_marks)."""
    from .news import hold
    esc = msg.replace("<", "‹").replace(">", "›")
    hold(addr, f'<shepherdr-news event="{event}">{esc}</shepherdr-news>', "news", mark=mark)


def offer_pass(report):
    """Each live Assistant on a repo not offered yet gets its one switch-offer notice; one whose hold was lost (its
    terminal gone, or never free) goes again to the repo's Assistant then. Never raises."""
    from .settings import read_settings
    st = read_state()
    d = read_settings()
    for addr, k, space, _ in assistants(d):
        try:
            if not k.get("turn"):
                continue   # just started: it hears it after its first turn
            folder = repo_of(space, d)
            if not folder:
                continue
            was = st.get(folder)
            step = delivery(was) if folder in st else "send"
            if step == "sent":
                st[folder] = {"done": True, "at": was.get("at") or now()}
                write_state(st)
            if step != "send":
                continue
            msg = text(os.path.basename(folder.rstrip("/")), offer_rows(space, d, folder))
            tries = int(was.get("tries") or 0) if isinstance(was, dict) else 0
            st[folder] = {"mark": f"switch-offer:{folder}", "tries": tries + 1, "at": now()}
            write_state(st)   # kept first: a crash after the send never offers it twice (its mark says it was lost)
            try:
                send(addr, "switch-offer", msg, st[folder]["mark"])
            except Exception:  # noqa: BLE001
                if was is None:
                    st.pop(folder, None)
                else:
                    st[folder] = was
                write_state(st)
                continue
            report.setdefault("switch_offer", []).append(os.path.basename(folder))
        except Exception as e:  # noqa: BLE001: never stops the tick
            report.setdefault("switch_offer_error", []).append(str(e)[:200])
