"""What a space's Assistant knows of the person's settings (SHEP-49): the ones that shape how it
makes and runs tasks, resolved for its space (Everywhere's, then this machine's from before, then
the space's own), as a short "Your settings" block, like the Settings block a worker's brief ends
with. Its session gets the block at every start, resume, compaction and handoff (the chat's
SessionStart hook, mods/chat/session-note.sh, asks `shepherdr-task _session-note`); a running one gets
one hidden notice line per setting that changed for its space, several at once in one message,
never for a save that changed nothing there. Other agents (task workers, automation runs, agent
tabs) aren't told the block: their brief is fixed; they get only Reactions (reactions.py)."""

import hashlib
import json
import os
import sys

from .base import hc_json, now, run, STORE
from .settings import DEFAULTS, LOCAL_MACHINE, MUST_WORDS, REPO_SECTIONS, SETTINGS, TEMPLATES, agent_key, bare, pass_due, read_settings, repo_own
from .launch import coordinators, is_coordinator
from . import asking, asks, build_to_last, overrides, reactions, urgent, who_decides
from .reply_note import SETTINGS_ON

# What an Assistant was last told, on its terminal: "review:1a2b3c,merge:…", a short hash of each line.
LABEL = "shepherdr.settings"
STATE = os.path.join(STORE, ".assistant-settings.json")

HEAD = ("Your settings: (Shepherdr settings, the truth for every task you add. A task gets the settings of the repo or folder "
        "it works in, whichever space adds it; the task lines below are {where}'s, and Repo settings lists the repos that set "
        "their own. A task's own --set wins, and `shepherdr-task show <id>` says what one task has and where each value comes from)")
# dmalis/shepherdr#882: the names say who acts; Your Assistant decides is the default (settings.MERGE_DEFAULT)
# No longer than Ask's line: the note keeps its room for the project's vision (NOTE_MAX); templates/assistant.md
# says the request in full
MERGE_SHORT = {"decides": "your Assistant decides at ready (answer its request with --land)",
               "ask": "ask the person first (they Accept it on its card, which merges it)",
               "checks": "on its own when checks pass",   # short: the default since #603, said in every note
               "auto": "right away, an older setting kept (Shepherdr merges a ready task at once, waiting only on checks its base branch requires)"}
BY = {"space": "set for this space", "repo": "this repo's setting", "machine": "this machine's setting",
      "everywhere": "your setting everywhere", "prototype": "from the Prototype preset", "live_product": "from the Live product preset"}
# A notice can reach an Assistant mid-turn (between its tool calls): it carries on, as with the reactions notice
# (dmalis/shepherdr#7: "reply only <hc no-reply/>" ended its work there).
NOTICE_END = reactions.CARRY_ON
# Settings › Instructions is gone (SHEP-319): an Assistant told some before is told once that they no longer apply.
INSTRUCTIONS_GONE = ("Shepherdr's Instructions setting is gone: the instructions you were told from it no longer apply. "
                     "How to work comes from the repo's or folder's AGENTS.md / CLAUDE.md and your own global file.")
NO_INSTRUCTIONS = hashlib.sha1(b"none").hexdigest()[:6]  # what the old "instructions" line's hash was with none set


def space_of(k):
    labels = (k or {}).get("labels") or {}
    return labels.get("shepherdr.space") or labels.get("shepherdr.coordinator.space")


def space_folder(space, d=None):
    """The repo (main checkout) or plain folder a space sits on, as shepherdr-task keys a folder's tasks: its folder in
    Shepherdr's spaces (core_spaces), else the one its settings recorded; None when unknown."""
    from .launch import core_spaces
    from .store import locate
    from .base import Fail
    folder = next((x["folder"] for x in core_spaces() if x["id"] == bare(space)), None) if space else None
    if not folder and space:
        own = ((d or {}).get("spaces") or {}).get(bare(space))
        folder = own.get("folder") if isinstance(own, dict) else None
    if not folder:
        return None
    try:
        return locate(folder)["folder"]
    except (Fail, OSError):
        return folder


def layers(d, space, folder=None):
    """(name, layer) of the settings file d, least specific first: Everywhere's, this machine's
    (agent and task values set before machine scope went), the space's own (only what is about the
    space: SHEP-335), then the task settings of the repo the space sits on (folder)."""
    def obj(x):
        x = x if isinstance(x, dict) else {}
        # Reactions as SHEP-42 kept them (the Assistant's) where the layer has no agents' (SHEP-48)
        old = x.get("assistant") if isinstance(x.get("assistant"), dict) else {}
        if isinstance(old.get("reactions"), bool):
            x = {**x, "agents": {"reactions": old["reactions"], **(x.get("agents") if isinstance(x.get("agents"), dict) else {})}}
        return x
    machine = obj(obj(d.get("machines")).get(d.get("here") or LOCAL_MACHINE))
    own = obj(obj(d.get("spaces")).get(bare(space))) if space else {}
    own = {k: v for k, v in own.items() if k not in REPO_SECTIONS}
    repo = repo_own(d, folder, space) if folder else {}
    return [("everywhere", obj(d.get("everywhere"))), ("machine", machine), ("space", own), ("repo", repo)]


def short_folder(folder):
    home = os.path.expanduser("~")
    return "~" + folder[len(home):] if folder == home or folder.startswith(home + "/") else folder


def repo_lines(d):
    """Repo settings: each repo or folder on this machine that sets its own task settings, with what it sets."""
    repos = d.get("repos") if isinstance(d.get("repos"), dict) else {}
    out = []
    for folder, layer in sorted(repos.items()):
        if ":" in folder or not isinstance(layer, dict):
            continue  # another machine's: its own Assistants are told there
        t = layer.get("tasks") if isinstance(layer.get("tasks"), dict) else {}
        said = []
        if t.get("merge") in MERGE_SHORT:
            said.append(f"Merge {MERGE_SHORT[t['merge']].split(' (')[0]}")
        if t.get("review_rounds") is not None:
            n = int(t.get("review_rounds") or 0)
            said.append(f"Review on, {n} round{'s' if n > 1 else ''}" if n > 0 else "Review off")
        if t.get("proof") is not None:
            said.append("Proof " + ("off" if t["proof"] is False else "on"))
        if layer.get("worker"):
            said.append(f"Task agent {pick_words(layer['worker'], 'claude')}")
        if layer.get("reviewer"):
            said.append(f"Reviewer {pick_words(layer['reviewer'], 'the other CLI')}")
        if str(t.get("base") or "").strip():
            said.append(f"Base branch {t['base']}")
        if who_decides.repo_words(t):
            said.append(who_decides.repo_words(t))  # dmalis/shepherdr#551
        if build_to_last.repo_words(t):
            said.append(build_to_last.repo_words(t))  # dmalis/shepherdr#794
        # sorted: the settings file's key order is no change (dmalis/shepherdr#1172: the same notice twice, only reordered)
        rest = [k for k in sorted(t) if k not in ("merge", "review_rounds", "proof", "base", who_decides.KEY, build_to_last.KEY)
                and t[k] not in (None, "", [])]
        if rest:
            said.append("also " + ", ".join(k.replace("_", " ") for k in rest))
        if said:
            out.append(f"{short_folder(folder)}: {', '.join(said)}")
    return out


ADVICE = (("understand_first", "Understand first"), ("review_final_check", "Final check"), ("autopilot", "Autopilot"),
          ("deploy", "Deploy"))   # layer 17a: declared with enforced false, so told as advice, never as switches
MOVE_UP = "suggest Live product once, saying why (real users, payments); never apply one or move down"


def preset_row(cfg):
    """The settings note's Preset line (layer 17a): the preset that applies, the advice it carries that Shepherdr doesn't
    enforce yet, and when the Assistant may suggest moving up."""
    from .effective_settings import DEFAULT_PRESET, PRESETS, words
    t = cfg.get("tasks") or {}
    v = t.get("preset") if t.get("preset") in PRESETS else DEFAULT_PRESET
    advice = ", ".join(f"{label} {words('tasks.' + k, t.get(k)) or ('on' if t.get(k) else 'off')}".replace(" True", " on")
                       for k, label in ADVICE if k in t)
    # short: every character here is one less for the project's vision in the session note (note_room)
    text = (f"{PRESETS[v]['label']} ("
            + (f"advice, not enforced, and a repo's own rule (its AGENTS.md's, deploy too) wins: {advice}. " if advice else "")
            + (f"{MOVE_UP})" if v != "live_product" else "never move a project down)"))
    return ("preset", "Preset", text, v, [("tasks", "preset")])


def resolve(ls):
    """The values that apply, from DEFAULTS and the layers (most specific wins)."""
    out = {k: dict(v) for k, v in DEFAULTS.items()}
    for _, layer in ls:
        for k, v in layer.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k].update({kk: vv for kk, vv in v.items() if vv is not None})
            elif k in out and v is not None:
                out[k] = v
    return out


def pick_words(p, unset):
    """An agent pick {agent, model, effort} (or its argv) in a few words."""
    several = [a for a in (p.get("agents") or []) if isinstance(a, str)] if isinstance(p, dict) and isinstance(p.get("agents"), list) else []
    if len(several) > 1:  # several reviewers (settings.reviewer_picks), in parallel
        return " and ".join(several) + ", in parallel (a task passes only when every one passes it)"
    if not isinstance(p, dict) or not (p.get("agent") or p.get("argv")):
        return unset
    agent = p.get("agent") or agent_key([str(x) for x in p["argv"]])
    return agent + (f", model {p['model']}" if p.get("model") else "") + (f", effort {p['effort']}" if p.get("effort") else "")


OFFER_ROW = ("never change one yourself. A switch-offer notice asks you, once per repo, to show the person its switches "
             "on one question card: they confirm, change or decline them")
# When review isn't fully green, as the Assistant hears it (landing.NOT_GREEN_WORDS speak to a task's worker)
NOT_GREEN_SHORT = {"decides": "Shepherdr decides (a task whose rounds are used with a must-fix left asks you at ready: "
                              "merge, merge with a follow-up, or one fix)",
                   "ask": "ask the person (such a task waits for them at ready)",
                   "merge": "merge anyway (such a task merges as Merge says)"}
BAN_SHORT = {"ask": "ask the person (a reviewer's ban-risk flag waits for their Accept)",
             "decides": "you decide (a ban-risk flag asks you at ready: read its line; hold if the change touches an "
                        "agent's sign-in, tokens, config, screens or plan usage)",
             # dmalis/shepherdr#801
             "off": "off (no ban-risk check: briefs ask none, reviewers aren't asked, nothing waits for it)"}


def landing_rows(cfg):
    """dmalis/shepherdr#730 slice 4: the Landing and Telling you switches, and that the Assistant only offers them.
    Short: every character here is one less for the project's vision in the session note (note_room). Changes to the
    vision file is said in the vision's own part of the note (vision.assistant_part), so it has no row here."""
    from . import daily_note, landing
    t = cfg.get("tasks") or {}
    ng = landing.not_green_of(t.get(landing.NOT_GREEN_KEY)) or landing.NOT_GREEN_DEFAULT
    items = landing.items_of(t.get(landing.ASK_FIRST_KEY))
    ban = landing.ban_of(t.get(landing.BAN_KEY)) or landing.BAN_DEFAULT
    first = (("; ".join(items) + "; and always ban risk") if items else "only ban risk") if ban == "ask" else \
        ("; ".join(items) if items else "none") + ("; ban risk: yours at ready" if ban == "decides" else "")
    note = t.get(daily_note.KEY) is not False
    return [
        ("not_green", landing.NOT_GREEN_LABEL, NOT_GREEN_SHORT[ng], ng, [("tasks", landing.NOT_GREEN_KEY)]),
        ("ask_first", landing.ASK_FIRST_LABEL, f"{first} (a change a reviewer says touches one waits for the person's "
         "Accept)", ",".join(items) or "none", [("tasks", landing.ASK_FIRST_KEY)]),
        # Ban risk: said in Ask me first for at Ask me or My Assistant decides (#603's default), its own row only at
        # Off, so the note stays short
        *([("ban_risk", landing.BAN_LABEL, BAN_SHORT[ban], ban, [("tasks", landing.BAN_KEY)])] if ban == "off" else []),
        ("daily_note", "Daily note", "on (each morning, one note of what landed here the day before: pass on what "
         "matters)" if note else "off (no note of what landed)", "on" if note else "off", [("tasks", daily_note.KEY)]),
        ("switch_offer", "Repo switches", OFFER_ROW, "offer", []),
    ]


def rows(space, d=None, folder=None):
    """The block's lines for a space: [{key, label, text, value, by, scope}]. by: who set a line
    that differs from Herdr's default (None: the default); scope: "space" when the space sets one of
    its parts itself, "repo" when the repo it sits on does, else "everywhere" (or "machine"). d: the
    settings file (read when None); folder: the repo the space sits on (space_folder when None)."""
    d = read_settings() if d is None else d
    folder = space_folder(space, d) if folder is None else folder
    from .effective_settings import with_presets
    ls = with_presets(d, layers(d, space, folder))   # layer 17a: the presets that apply, each below its scope's own

    def lines(cfg):
        t = cfg["tasks"]
        rounds = int(t.get("review_rounds") or 0)
        must = t.get("must_fix") if t.get("must_fix") in MUST_WORDS else "major"
        review = "off" if rounds <= 0 else (f"on, at most {rounds} round{'s' if rounds > 1 else ''}, must fix {MUST_WORDS[must]}, "
                                            f"reviewer {pick_words(cfg.get('reviewer'), 'the other CLI')}")
        from .settings import MERGE_DEFAULT
        merge = t.get("merge") if t.get("merge") in MERGE_SHORT else MERGE_DEFAULT
        notes = [w for w, k in (("start", "start_notes"), ("finish", "finish_notes")) if str(t.get(k) or "").strip()]
        setup = " ".join(str(t.get("setup") or "").split())[:200]
        reacting = (cfg.get("agents") or {}).get("reactions") is not False
        offering = (cfg.get("agents") or {}).get("feedback") is not False
        suggesting = (cfg.get("agents") or {}).get("suggestions") is not False
        from .feedback import feedback_repo
        from .feedback_check import SETTINGS_WORDS as FEEDBACK_SHAPE  # record, keep on the page, shape (#94)
        from .feedback_post import SETTINGS_WORDS as FEEDBACK_POST  # the card shows the draft; a yes posts it once (#94)
        from .feedback_tie import SETTINGS_WORDS as FEEDBACK_TIE  # dmalis/shepherdr#370: tie a row to the work that fixes it
        repo = feedback_repo(d)
        return [
            ("review", "Review", review, "on" if rounds > 0 else "off",
             [("tasks", "review_rounds"), ("tasks", "must_fix"), ("reviewer", None)]),
            ("merge", "Merge", MERGE_SHORT[merge], merge, [("tasks", "merge")]),
            who_decides.row(cfg),  # dmalis/shepherdr#551: the person or the Assistant answers a task's questions
            preset_row(cfg),  # layer 17a: the preset, and the advice it gives that nothing enforces yet
            overrides.row(cfg),  # dmalis/shepherdr#617: the rounds it may add itself, and that overrides are the person's
            ("proof", "Proof", "on" if t.get("proof") is not False else "off",
             "off" if t.get("proof") is False else "on", [("tasks", "proof")]),
            build_to_last.row(cfg),  # dmalis/shepherdr#794: how to split an ask, and the code-shape follow-ups kept
            ("agent", "Task agent", pick_words(cfg.get("worker"), "claude, its own default model and effort"),
             pick_words(cfg.get("worker"), "claude").replace(", model ", "/").replace(", effort ", "/"), [("worker", None)]),
            ("base", "Base branch", f"{t['base']} (new tasks branch from it and merge into it)" if str(t.get("base") or "").strip()
             else "the folder's checked-out branch", str(t.get("base") or "").strip(), [("tasks", "base")]),
            ("worktrees", "Worktrees", "on (in a git repo, a worktree and branch per task)" if t.get("worktrees") is not False
             else "off (tasks work in the folder itself)", "off" if t.get("worktrees") is False else "on", [("tasks", "worktrees")]),
            ("notes", "Task notes", (" and ".join(notes) + " notes set (every brief includes them)") if notes else "none",
             ",".join(notes) or "none", [("tasks", "start_notes"), ("tasks", "finish_notes")]),
            ("setup", "Before the agent starts", (f"{setup} (runs in each new worktree first; if it fails the task waits "
             "with why and its agent doesn't start)") if setup else "none", "on" if setup else "off", [("tasks", "setup")]),
            *landing_rows(cfg),  # dmalis/shepherdr#730 slice 4: Landing's and Telling you's switches, and the offer
            ("reactions", "Reactions", "on (react to some of the person's messages with one emoji)" if reacting
             else "off (never react to the person's messages)", "on" if reacting else "off", [("agents", "reactions")]),
            ("suggestions", "Suggested replies", SETTINGS_ON  # dmalis/shepherdr#499: the brief's line, reply_note.WHEN
             if suggesting else "off (no suggested replies)", "on" if suggesting else "off", [("agents", "suggestions")]),
            ("feedback", "Feedback offers", f"on (offer once to file a Shepherdr problem as an issue on {repo}, only on the person's yes. {FEEDBACK_SHAPE}. {FEEDBACK_POST}. {FEEDBACK_TIE})"
             if offering else "off (never offer feedback for Shepherdr; file nothing)", "on" if offering else "off",
             [("agents", "feedback"), ("agents", "feedback_repo")]),
            urgent.row(),  # dmalis/shepherdr#119: what urgent means (no setting sets it)
            asking.row(),  # "Shepherdr's asks in Needs you": ask with the question tool (no setting sets it)
            asks.row(),  # Stalls 2d: answer a task's reply wait typed (shepherdr-task answer; no setting sets it)
        ]
    have = lines(resolve(ls))
    default = {x[0]: x[2] for x in lines(resolve([]))}
    out = []
    for key, label, text, value, parts in have:
        def sets(layer):
            return any((f is None and layer.get(sec)) or (f is not None and isinstance(layer.get(sec), dict) and layer[sec].get(f) is not None)
                       for sec, f in parts)
        setters = [name for name, layer in ls if sets(layer)]
        scope = setters[-1] if setters else "everywhere"
        by = setters[-1] if setters and text != default.get(key) else None
        out.append({"key": key, "label": label, "text": text, "value": value, "by": by, "scope": scope})
    # SHEP-335: the repos that set their own task settings, so a task added in one is known to get them
    own = repo_lines(d)
    out.append({"key": "repos", "label": "Repo settings", "text": "; ".join(own) if own else "none (every repo has the task lines above)",
                "value": str(len(own)), "by": None, "scope": "repo", "where": short_folder(folder) if folder and repo_own(d, folder, space) else "Everywhere"})
    return out


def block(rs):
    """The "Your settings" lines."""
    where = next((r.get("where") for r in rs if r["key"] == "repos"), None) or "Everywhere"
    return "\n".join([HEAD.format(where=where)] + [f"- {r['label']}: {r['text']}" + (f"; {BY[r['by']]}" if r["by"] else "") for r in rs])


def digest(rs):
    """The label's value: each line's key and a short hash of what it says."""
    return ",".join(f"{r['key']}:{hashlib.sha1(r['text'].encode()).hexdigest()[:6]}" for r in rs)


def parse(label):
    return dict(x.split(":", 1) for x in (label or "").split(",") if ":" in x) if label else None


def attr(v):
    return str(v).replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def notice(changed):
    """The message a running Assistant gets when some of its settings changed: one hidden
    <shepherdr-setting> line each (the chat strips Herdr's tags), the last saying nothing needs an answer."""
    out = []
    for i, r in enumerate(changed):
        words = (reactions.TURNED_ON if r["value"] == "on" else reactions.TURNED_OFF) if r["key"] == "reactions" else \
            INSTRUCTIONS_GONE if r["key"] == "instructions" else urgent.NOTICE if r["key"] == urgent.KEY else \
            asking.NOTICE if r["key"] == asking.KEY else \
            asks.NOTICE if r["key"] == asks.KEY else \
            f"{r['label']} is now {r['text']}" + (f"; {BY[r['by']]}" if r["by"] else "; Herdr's default") + \
            ("." if r["key"] == "feedback" else ". Tasks you add from now on get it; running ones keep their brief.")
        if r["key"] == "repos":
            words = f"Repo settings are now: {r['text']}. Tasks added in those repos from now on get them; running ones keep their brief."
        end = f" {NOTICE_END}" if i == len(changed) - 1 else ""
        out.append(f'<shepherdr-setting name="{r["key"]}" value="{attr(r["value"])}" scope="{r["scope"]}">{words}{end}</shepherdr-setting>')
    return "\n".join(out)


# An Assistant's starting instructions are its first message (the assistant template's words, herdr-core's template
# start), so /clear takes them out of its conversation and /compact may leave only a summary of them. Its SessionStart
# hook (the documented way to re-add context after either: Claude Code's and Codex's `source`) points it back at them:
# the template is far over a hook's cap on added words (Claude Code 10,000 characters, Codex about 2,500 tokens), so
# it reads the file itself, the same file a new Assistant starts from.
BACK = {"clear": "Your conversation was just cleared, and with it your starting instructions as this space's Shepherdr "
                 "(they were your first message).",
        "compact": "Your conversation was just compacted: its summary may have left out parts of your starting "
                   "instructions as this space's Shepherdr (they were your first message)."}
BACK_READ = ("Before anything else, read them again in full from {path} (everything after its --- front matter) and "
             "follow them exactly as before; then carry on. Your tasks keep running (`shepherdr-task list` shows them).")


def instructions_file():
    """The Assistant's instructions as a new one starts from them: the assistant template here (the older
    coordinator one before the rename)."""
    from .settings import template_name
    for name in ("assistant", "coordinator"):
        p = os.path.join(TEMPLATES, template_name(name) + ".md")
        if os.path.isfile(p):
            return p
    return os.path.join(TEMPLATES, template_name("assistant") + ".md")


def back_words(source):
    """What an Assistant hears after /clear or /compact (source: the hook's), else ""."""
    return f"{BACK[source]} {BACK_READ.format(path=instructions_file())}" if source in BACK else ""


def session_note(terminal, source=None):
    """What an Assistant's new session is told: after /clear or /compact first where its instructions are
    (back_words), then its settings block, then the Reactions guide (when and how with them on, never with
    them off); any other agent only the Reactions words (reactions.agent_note); "" outside Herdr. Notes on its
    terminal what it was told. source: the hook's (startup, resume, clear, compact, fork), None when unknown."""
    k = hc_json("get", terminal) if terminal else None
    if not k:
        return ""
    if not is_coordinator(k):
        return reactions.agent_note(terminal, k)
    rs = rows(space_of(k))
    on = next(r for r in rs if r["key"] == "reactions")["value"] == "on"
    run(["hc", "label", terminal, f"{LABEL}={digest(rs)}"])
    run(["hc", "label", terminal, f"{reactions.LABEL}={'on' if on else 'off'}"])
    back = back_words(source)
    from .brief_check import ASSISTANT_NOTE  # dmalis/shepherdr#275, #442: briefs that work as written
    from .vision import assistant_part  # dmalis/shepherdr#581: its project's vision, while the plugin is on
    from .vision_start import started_with  # dmalis/shepherdr#620: or in its instructions, from its start

    def note(rs, seen):
        # after /clear or /compact first where its instructions are (upstream's back_words), then its settings block,
        # its vision before the brief words: upstream's tests read those, then the Reactions words, last
        return ((back + "\n" if back else "") + block(rs) + "\n" + (seen + "\n" if seen else "") + ASSISTANT_NOTE + "\n"
                + (reactions.GUIDE if on else reactions.OFF))

    try:
        folder, space, given = space_folder(space_of(k)), space_of(k), started_with(k)

        def part(rs, whole=False):
            # Claude Code keeps a hook's context whole up to 10,000 characters (hooks/session-note.sh's own words first)
            room = None if whole else note_room(rs, on) - (len(back) + 1 if back else 0)
            return assistant_part(folder, space, room=room, given=given)
        seen = part(rs)
        # dmalis/shepherdr#794: Build to last's condensed words give way to its short form where they would keep the
        # vision out of this note, or put the note over the cap
        short = build_to_last.shortened(rs)
        if short != rs and ((seen != part(rs, True) and part(short) == part(rs, True))
                            or len(note(rs, seen)) + HOOK_WORDS > NOTE_MAX):
            rs, seen = short, part(short)
    except Exception:  # noqa: BLE001: its vision never stops a session's start
        seen = ""
    return note(rs, seen)


NOTE_MAX = 10000   # dmalis/shepherdr#581: what Claude Code keeps whole of a hook's additionalContext
HOOK_WORDS = 1500  # hooks/session-note.sh's own words before the note, with room to spare


def note_room(rs, reactions_on=True):
    """dmalis/shepherdr#581: the characters an Assistant's session note has left for its project's vision, beside its
    settings block (rows rs), the brief guide and the Reactions words."""
    from .brief_check import ASSISTANT_NOTE
    rest = block(rs) + "\n" + ASSISTANT_NOTE + "\n" + (reactions.GUIDE if reactions_on else reactions.OFF)
    return NOTE_MAX - HOOK_WORDS - len(rest)


def cmd_session_note(args):
    """`shepherdr-task _session-note <terminal>`: the hook's extra words, as JSON string content
    (escaped, without the quotes) so the hook can put them in its own JSON as they are."""
    try:
        text = session_note(args.terminal, getattr(args, "source", None))
    except Exception:  # a hook never fails a session's start
        text = ""
    if text:
        sys.stdout.write(json.dumps(" " + text, ensure_ascii=False)[1:-1])


def _fan_out_sends(d, found):
    """Layer 10d (docs/specs/layers/10-authority-fan-out-and-wakeups.md, "Part 10d"): with `settlement` on and the
    settings file carrying its revision (10b's counter), each changed line goes through Delivery's fan-out send: one
    `setting` record per space, key and revision, to the Assistants fan_out finds in that space (by id, never folder),
    typed once. -> sends(space, changed, report) -> (the lines to type now, [(record id, recipient)] to mark typed
    once they went), or None: switched off, or a file with no revision yet, which goes as before."""
    from . import authority, fan_send
    seq = d.get(authority.REVISION) if isinstance(d, dict) else None
    if not (authority.on(SETTINGS) and isinstance(seq, int) and seq >= 1):
        return None
    agents = fan_send.agents_of([dict(k, address=addr) for addr, k in found])

    def sends(space, changed, report, had=None):
        out, recorded = [], []
        for r in changed:
            if not space or r["key"] == "instructions":   # Shepherdr's own line, no setting of its own: as before
                out.append(r)
                continue
            me = f"assistant:{bare(space)}"
            try:
                # keyed by this setting's own change (10d part 3): its newest record is that change while it says the
                # same (its line, the body: Review's value stays "on" while its rounds move) and its Assistant's label
                # still shows what it showed when that record was made (`was`): its telling may have gone, unconfirmed,
                # so another save never types the same words again. A label that moved since (its session hook told
                # it another value, no record did) makes this a change of its own (the review's blocker).
                said = notice([r])
                knew = (had or {}).get(r["key"])
                was = fan_send.newest("setting", {"space": bare(space)}, {"key": r["key"]})
                at = was[1]["payload"]["seq"] if was and was[1].get("body") == said and \
                    was[1]["payload"].get("value") == r.get("value") and was[1]["payload"].get("was") == knew else seq
                got = fan_send.send({"kind": "setting", "from": "shepherdr", "scope": {"space": bare(space)},
                                     "concerns": ["assistant"], "body": said, "payload": {
                                         "key": r["key"], "value": r.get("value"), "seq": at, "was": knew,
                                         "changed_by": "developer"}},   # who changed it: Settings' change record, layer 13
                                    agents, id=f"setting:{bare(space)}:{r['key']}:{at}")
            except Exception as e:  # noqa: BLE001: the store never stops the news: the line goes as before
                report.setdefault("settings_error", str(e)[:200])
                out.append(r)
                continue
            if got["refused"]:
                continue   # an older revision (stale): never typed over a newer one
            rec = got["record"]
            if rec is None or me not in rec["marks"]:
                out.append(r)   # not recorded for it (it started after the record): as before
            elif me in got["owes"]:
                out.append(r)
                recorded.append((rec["id"], me))
            # else typed already, its record says: never again
        return out, recorded
    return sends


def _typed(recorded, report):
    """Each record's line went into its Assistant's terminal: one try kept on its mark (Not yet confirmed)."""
    from . import fan_send
    for mid, to in recorded:
        try:
            fan_send.typed(mid, to)
        except Exception as e:  # noqa: BLE001
            report.setdefault("settings_error", str(e)[:200])


def _claim(recorded, addr, report, claimed):
    """Right before the paste (news_send's claim): each recorded line's try kept as unknown (fan_send.trying), so a pass
    that dies after the paste never types it again. One that can't be kept: nothing is pasted (False), the ones kept
    so far go back to owed (claimed, for _untried), and the next pass tries again."""
    from . import durable, fan_send
    for mid, to in recorded:
        try:
            fan_send.trying(mid, to, addr)
        except (Exception, durable.SaveError) as e:  # noqa: BLE001: a save the store refused: no paste without its claim
            report.setdefault("settings_error", str(e)[:200])
            return False
        claimed.append((mid, to))
    return True


def _untried(claimed, report):
    """A paste that didn't go after its claim: each claimed line failed, owed again (the next pass types it)."""
    from . import durable, fan_send
    for mid, to in claimed:
        try:
            fan_send.untried(mid, to)
        except (Exception, durable.SaveError) as e:  # noqa: BLE001: left unknown, Not yet confirmed: never typed twice
            report.setdefault("settings_error", str(e)[:200])


def settings_pass(report, quiet):
    """Tells each live Assistant here what changed in its settings since it was last told (its
    LABEL), in one message. One without the label (started before this) gets the whole block once
    it has had a turn. quiet: news_pass's {address: {turn, at}}, so a no-reply to this leaves a read
    chat read."""
    if not pass_due(SETTINGS, STATE):
        return
    from .news import news_send, READ, can_wait, drop_setting, ride_setting
    from .effective_settings import read, trusted
    r = read(SETTINGS)
    if not trusted(r):
        return  # #711: a file that can't be trusted is never a set of defaults: nobody is told, nothing recorded
    d = r.d
    found = [(addr, hc_json("get", addr) or {}) for addr in coordinators()]
    sends = _fan_out_sends(d, found)
    for addr, k in found:
        if k.get("state") != "live" or not is_coordinator(k):
            continue
        labels = k.get("labels") or {}
        rs = rows(space_of(k), d)
        had = parse(labels.get(LABEL))
        now_digest = parse(digest(rs))
        recorded = []
        if had == now_digest:
            drop_setting(addr)   # set back, or told another way
            continue
        if had is None:
            if not k.get("turn"):
                continue  # just started: its hook is about to tell it
            # started before Assistants were told their settings: the whole block, once
            rs = urgent.for_running(rs, k)  # dmalis/shepherdr#119: its row only to a running agent
            rs = asking.for_running(rs, k) or rs  # the whole block goes anyway: its row only to a running agent
            rs = asks.for_running(rs, k) or rs  # Stalls 2d: the same for its row
            on = next(r for r in rs if r["key"] == "reactions")["value"] == "on"
            guide = reactions.GUIDE if on and labels.get(reactions.LABEL) != "on" else ""
            text = (f'<shepherdr-setting name="all">{block(rs)}' + (f"\n{guide}" if guide else "") + f" {NOTICE_END}</shepherdr-setting>")
            changed = [{"key": "all"}]
        else:
            changed = [r for r in rs if had.get(r["key"]) != now_digest[r["key"]]]
            if had.get("instructions") not in (None, NO_INSTRUCTIONS):  # it was told some: once, that they're gone
                changed.append({"key": "instructions", "value": "off", "scope": "everywhere"})
            changed = urgent.for_running(changed, k)  # dmalis/shepherdr#119: its row only to a running agent
            changed = asking.not_alone(changed, k)  # its row never sends a message of its own: its next start reads it
            changed = asks.not_alone(changed, k)  # Stalls 2d: the same for its row
            changed = who_decides.not_new(changed, had)  # dmalis/shepherdr#551: a new row at its default just noted
            if changed is None:
                continue
            if changed and sends:   # layer 10d: each line one record, typed once (behind settlement)
                changed, recorded = sends(space_of(k), changed, report, had)
            if not changed:  # a line no longer said (or typed already, its record says): just note it
                drop_setting(addr)
                run(["hc", "label", addr, f"{LABEL}={digest(rs)}"])
                continue
            text = notice(changed)
        on = next(r for r in rs if r["key"] == "reactions")["value"]
        # dmalis/shepherdr#1143: a notice never wakes a chat that can take it with its next wake (news.py)
        if can_wait(addr, k):
            ride_setting(addr, bare(space_of(k)), text, was=labels.get(LABEL),
                         labels={LABEL: digest(rs), reactions.LABEL: on}, recorded=recorded)
            continue
        drop_setting(addr)
        if not recorded:
            if not news_send(addr, text):
                continue  # busy with the person: next time
        else:
            # 10d: a recorded line stays owed in Delivery until it really went: never into the held queue (which can
            # drop it while its record says typed); held or not sent, its record and the label wait for the next pass.
            # Each line's try is claimed right before the paste: a pass that dies after it never types it again.
            claimed = []
            got = news_send(addr, text, unheld=text.split("\n"),
                            claim=lambda recorded=recorded, addr=addr, claimed=claimed: _claim(recorded, addr, report, claimed))
            if got not in (True, "restarted"):
                _untried(claimed, report)
                continue
            _typed(recorded, report)
        run(["hc", "label", addr, f"{LABEL}={digest(rs)}"])
        run(["hc", "label", addr, f"{reactions.LABEL}={on}"])
        report.setdefault("settings", []).append({"to": addr, "changed": [r["key"] for r in changed]})
        if str(labels.get(READ)) == str(k.get("turn")) and addr not in quiet:
            quiet[addr] = {"turn": k.get("turn"), "at": now()}
