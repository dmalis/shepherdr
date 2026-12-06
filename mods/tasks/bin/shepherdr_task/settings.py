"""The person's settings (~/.config/shepherdr/settings.json and per-folder), the agent each task runs, and
the Settings block a task's brief ends with."""

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import time

from . import durable, layout
from .base import Fail, HOME, json_dict, now, WHERE
from . import flags as FLAGS
from . import review_sandbox
from .reply_note import SETTINGS_ON
from .settings_schema_gen import DATA as _SCHEMA


# What each agent key starts by default. Unknown keys run as themselves; --argv overrides.
AGENTS = {"claude": ["claude"], "codex": ["codex", "--no-daemon"]}


# ---- the person's settings ------------------------------------------------------------------

SETTINGS = os.environ.get("SHEPHERDR_TASK_SETTINGS") or WHERE.path("settings")
# The role instructions are herdr-core templates (`hc templates` lists them): assistant.md (the
# coordinator's), worker.md and reviewer.md. Workers and reviewers used ~/.herdr/instructions.
# Where herdr-core reads the role templates: $XDG_CONFIG_HOME's when set (absolute), else ~/.config's (#1182).
TEMPLATES = os.environ.get("SHEPHERDR_TASK_TEMPLATES") or layout.places()["templates"]
# dmalis/shepherdr#848: herdr-core reads one templates folder per account, so a channel's own are told apart by name
# (Insiders': insiders-worker.md, insiders-assistant-<id>.md); Stable's have none
TEMPLATE_PREFIX = layout.places()["template_prefix"]
OLD_INSTRUCTIONS = None if layout.is_root() else os.path.join(HOME, ".herdr", "instructions")   # a root has no old data
ASSISTANT_TEMPLATES = tuple(TEMPLATE_PREFIX + n for n in ("assistant", "coordinator"))  # "coordinator": before the rename


def template_name(role):
    """A role's herdr-core template name in this channel ("worker"; "insiders-worker" under Insiders' root)."""
    return TEMPLATE_PREFIX + role


def template_file(role):
    """A role's template file in herdr-core's folder, by its channel's name."""
    return os.path.join(TEMPLATES, template_name(role) + ".md")
def _declared_default(key):
    """A setting's default from the declaration, for one too long to say twice."""
    return next(r for r in _SCHEMA["settings"] if r["key"] == key)["default"]


DEFAULTS = {"tasks": {"merge": "checks",  # #603 (2026-12-03): Prototype's, on its own when checks pass (MERGE_DEFAULT)
                      "review_rounds": 0, "must_fix": "major", "worktrees": True,
                      "start_notes": "", "finish_notes": "", "archive_after": 3, "proof": False, "base": "", "branch": "",
                      "worktree_root": "", "setup": "", "accept_command": "", "claude_flags": [], "codex_flags": [],
                      "decides": "assistant",  # Approvals (dmalis/shepherdr#551, #603): Auto, who_decides.DEFAULT
                      "vision": "VISION.md",  # dmalis/shepherdr#581: the Project vision plugin's file (vision.DEFAULT)
                      "vision_changes": "merge",  # dmalis/shepherdr#616, #603: Prototype's, as Merge says (vision_hold.py)
                      # dmalis/shepherdr#730: what lands when review isn't fully green, and what the person sees first
                      "review_not_green": "decides", "ask_first_for": [], "ban_risk": "decides",  # (landing.py; #603: Prototype's)
                      "main_breaks": "hold",  # dmalis/shepherdr#730: merges wait while main is red (main_breaks.py)
                      "daily_note": True,  # dmalis/shepherdr#730: one note a day of what landed (daily_note.py)
                      "build_to_last": True,  # dmalis/shepherdr#794: advice to build for the next change (build_to_last.py)
                      "recover_stopped": True,  # dmalis/shepherdr#1118: infrastructure stops start again (agent_state.py)
                      "command_output": 12000,  # dmalis/shepherdr#1147: a task's command output (starts_without.py)
                      "review_continue": True,  # dmalis/shepherdr#1149: later review rounds continue the reviewer (review_continue.py)
                      "limit_carry_on": True},  # dmalis/shepherdr#1148: a plan limit's stop carries on by itself (provider_stop.py)
            "automations": {"enabled": True}, "worker": {}, "reviewer": {}, "coordinator": {},
            "agents": {"reactions": True, "suggestions": True, "feedback": True, "feedback_repo": "eliasstravik/shepherdr"}}
# dmalis/shepherdr#1147: what a task's agent and a chat start without, the declaration's lists (starts_without.py); out of
# the literal above, which a test reads as plain data
DEFAULTS["tasks"]["starts_without"] = _declared_default("tasks.starts_without")
DEFAULTS["agents"]["chats_start_without"] = _declared_default("agents.chats_start_without")
LEVELS = ["blocker", "major", "minor"]
# #602, #588: the round cap a reviewed task gets with no count set, from the declaration (web/shared/settings-schema.json)
ROUND_CAP = next(r for r in _SCHEMA["settings"] if r["key"] == "tasks.review_rounds")["when_on"]


# The machine layer's key for the computer whose Herdr window wrote the file. A copy the window
# pushes to another machine says which machine that is in "here" (and holds that machine's
# spaces by their bare ids), so the same lookup works there.
LOCAL_MACHINE = "local"


def read_settings():
    """The settings file as it is ({} when there is none or it can't be read)."""
    return json_dict(SETTINGS)


def settings_unreadable():
    """Whether the settings file is there but can't be read as settings (review round 1 of layer 17a): read_settings
    gives {} for it, and Shepherdr's defaults (Prototype's) would then let a task merge on its own, so Merge waits for
    the developer instead (merge_setting) until it can be read again."""
    try:
        with open(SETTINGS) as f:
            return not isinstance(json.load(f), dict)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True


def pass_due(settings, state, every_ms=60000):
    """Whether a pass that tells agents what a settings change means (assistant_settings.settings_pass, reactions.
    reactions_pass) runs now: when the `settings` file changed since its last run, else every `every_ms`. Running marks
    its `state` file, so the next call says no until then."""
    try:
        mtime = os.path.getmtime(settings)
    except OSError:
        mtime = 0
    st = json_dict(state)
    if st.get("mtime") == mtime and now() - (st.get("at") or 0) < every_ms:
        return False
    durable.write_json(state, {"mtime": mtime, "at": now()})
    return True


def reactions_on(space=None, d=None):
    """Settings › Agents › Reactions in a space, for every agent there (reactions.py): the space's
    own, else Everywhere's, else on. A layer's agents.reactions, else what SHEP-42 kept as
    assistant.reactions (when only the Assistant reacted): the window and the web app move it.
    Off everywhere while the Reactions plugin is off (Settings › Plugins: Everywhere's plugins_off)."""
    d = read_settings() if d is None else d
    off = (d.get("everywhere") or {}).get("plugins_off") if isinstance(d.get("everywhere"), dict) else None
    if isinstance(off, list) and "reactions" in off:
        return False
    own = (d.get("spaces") or {}).get(bare(space)) if space else None
    for layer in (own, d.get("everywhere")):
        for key in ("agents", "assistant"):
            a = layer.get(key) if isinstance(layer, dict) else None
            v = a.get("reactions") if isinstance(a, dict) else None
            if isinstance(v, bool):
                return v
    return DEFAULTS["agents"]["reactions"]


# SHEP-335: the settings that shape a task are the repo's (or plain folder's) it works in, on its machine, whichever
# space started it: settings.json "repos" -> <folder> (this machine's; another machine's are "<machine>:<folder>" in the
# serving machine's file, pushed there by their bare folder, as spaces are). A space keeps only what is about itself.
REPO_SECTIONS = ("tasks", "worker", "reviewer")


def repo_own(d, folder, space=None):
    """The repo's own task settings ({section: values}) for `folder` in settings file d: its "repos" entry, else (a file
    not moved yet, SHEP-335) the task sections of the space sitting on that folder (--space's when several do)."""
    repos = d.get("repos") if isinstance(d.get("repos"), dict) else {}
    own = repos.get(folder)
    if isinstance(own, dict):
        return {k: v for k, v in own.items() if k in REPO_SECTIONS}
    spaces = d.get("spaces") if isinstance(d.get("spaces"), dict) else {}
    mine = [v for v in spaces.values() if isinstance(v, dict) and v.get("folder") == folder]
    sp = spaces.get(bare(space)) if space else None
    pick = sp if isinstance(sp, dict) and sp.get("folder") == folder else (mine[0] if mine else {})
    return {k: v for k, v in pick.items() if k in REPO_SECTIONS}


def space_own(d, folder, space=None):
    """A space's own settings that aren't a repo's (agents' reactions, suggestions, feedback, backup, automations): the
    space that started the task (`space`), else the one sitting on its folder."""
    spaces = d.get("spaces") if isinstance(d.get("spaces"), dict) else {}
    sp = spaces.get(bare(space)) if space else None
    if not isinstance(sp, dict):
        sp = next((v for v in spaces.values() if isinstance(v, dict) and v.get("folder") == folder), {})
    return {k: v for k, v in sp.items() if k not in REPO_SECTIONS}


def settings_layers(s, space=None, d=None):
    """(Everywhere's, this machine's, this repo's) raw settings, least specific first. The third is the repo's own task
    settings (repo_own) with the starting space's own other settings beside them (space_own)."""
    d = read_settings() if d is None else d
    folder = s.loc["folder"]
    machine = (d.get("machines") or {}).get(d.get("here") or LOCAL_MACHINE)
    return d.get("everywhere") or {}, machine or {}, {**space_own(d, folder, space), **repo_own(d, folder, space)}


# ---- Instructions (gone, SHEP-319) --------------------------------------------------------------
# Settings › Instructions (settings.json "everywhere"/"spaces" -> <id> -> "instructions") was the person's own words for
# every agent. Agents are instructed natively now: the repo's or folder's AGENTS.md / CLAUDE.md and their own global
# file. A file that still holds the key is fine: nothing here reads it (the update keeps the words in a plain file).


def settings_for(s, space=None, d=None):
    """The settings for this folder's tasks: Shepherdr settings' Everywhere, then this machine's,
    then the override of the space working in this folder (--space's when several do): the most
    specific wins. The window no longer writes agent or task values for a machine (only its
    machine-only rows, read by machine_limits/machine_option); ones set before still apply here. Written by the settings window (~/.config/shepherdr/settings.json); shepherdr-task only
    reads them. d: the file as one read captured it (effective_settings.read), else read now."""
    d = read_settings() if d is None else d
    everywhere, machine, pick = settings_layers(s, space, d)
    out = {k: dict(v) for k, v in DEFAULTS.items()}

    def merge(part):
        for k, v in (part or {}).items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k].update({kk: vv for kk, vv in v.items() if vv is not None})
            elif k in out and v is not None:
                out[k] = v
    # layer 17a: the presets that apply sit just below Everywhere's own and the repo's own (effective_settings.with_presets)
    from .effective_settings import with_presets
    for _src, layer in with_presets(d, [("everywhere", everywhere), ("legacy", machine), ("project", pick)]):
        merge(layer)
    return out


def setting_sources(s, space=None, d=None):
    """Where each of a folder's task settings comes from (shepherdr-task config, SHEP-335): {"tasks.merge": "repo", ...},
    one of "repo" (its own, or "space" for a space's own), "machine" (set before machine scope went), "Everywhere" or
    "default"."""
    d = read_settings() if d is None else d
    everywhere, machine, mine = settings_layers(s, space, d)
    from .effective_settings import PRESETS, with_presets
    out = {}
    # layer 17a: a preset's value says so ("Prototype preset")
    ls = with_presets(d, [("everywhere", everywhere), ("machine", machine), ("project", mine)])
    named = {p: f"{v['label']} preset" for p, v in PRESETS.items()} | {"everywhere": "Everywhere", "machine": "machine"}
    for section, vals in DEFAULTS.items():
        keys = list(vals) if vals else [None]
        mine_word = "repo" if section in REPO_SECTIONS else "space"
        for key in keys:
            name = f"{section}.{key}" if key else section
            src = "default"
            for word, layer in ls:
                word = named.get(word, mine_word)
                part = layer.get(section) if isinstance(layer, dict) else None
                if (key and isinstance(part, dict) and part.get(key) is not None) or (not key and part):
                    src = word
            out[name] = src
    return out


def notes(s, task, which, space=None):
    """A task's "When a task starts" / "finishes" notes (which: "start" or "finish"): its own
    (--start-notes / --finish-notes), else its folder's from Shepherdr settings. Herdr runs
    nothing itself: the notes go into the agents' starting prompts."""
    own = (task.get(f"{which}_notes") or "").strip()
    return own or (settings_for(s, space or task.get("space"))["tasks"].get(f"{which}_notes") or "").strip()


def notes_part(head, text):
    """ "Before you start: ..." on one line, or the head over the notes when they have several."""
    return f"{head}:\n{text}" if "\n" in text else f"{head}: {text}" if text else ""


def worktrees_on(s, space=None, d=None):
    """Tasks here get a git worktree each: in a git repo, unless the person's Shepherdr settings
    turn worktrees off for it (then it works in the folder itself, as a folder without git)."""
    return s.loc["kind"] == "repo" and settings_for(s, space, d)["tasks"].get("worktrees") is not False


def tier_args(agent, fast):
    if agent == "claude":
        # Older settings can carry the Codex tier across. Claude treats it as Fast.
        return ["--settings", json.dumps({"fastMode": bool(fast)})]
    if agent == "codex":
        tier = "ultrafast" if fast == "ultrafast" else "fast" if fast else "default"
        return ["-c", f'service_tier="{tier}"']
    return []


# fork #219: Compact at, the size a long conversation compacts at, said at start with each CLI's documented per-run
# switch (core/agents.js compactArgs): Claude Code's --autocompact <tokens>, Codex's -c model_auto_compact_token_limit=<n>.
# Never its settings files, never a typed /compact. None: the CLI's own (nothing passed).
def compact_of(v):
    """A compact size as kept (a whole token count from 100k to 10M, ASCII digits, 300k and 1m too), else None."""
    if isinstance(v, str):
        w = v.strip().lower()
        w = w[:-1] + "000" if w.endswith("k") else w[:-1] + "000000" if w.endswith("m") else w
        v = int(w) if re.fullmatch(r"[0-9]+", w) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and 100000 <= v <= 10000000 else None


def compact_own(v):
    """A layer's or a task's own Compact at: None (none of its own: the one above it), 0 (the CLI's own, whatever is
    set above: the picker's Default) or a size."""
    if v is None or isinstance(v, bool) or (isinstance(v, str) and not v.strip()):
        return None
    if v == 0 or (isinstance(v, str) and v.strip() == "0"):
        return 0
    return compact_of(v)


COMPACT_KEY = "model_auto_compact_token_limit="


def without_compact(argv):
    """argv without any Compact at switch, in each spelling: --autocompact N, --autocompact=N, -c/--config key=N,
    --config=key=N (one is said again after it, so never two)."""
    out, skip = [], False
    argv = [str(a) for a in argv or []]
    for i, a in enumerate(argv):
        if skip:
            skip = False
            continue
        nxt = argv[i + 1] if i + 1 < len(argv) else ""
        if a == "--autocompact" or (a in ("-c", "--config") and nxt.startswith(COMPACT_KEY)):
            skip = True
            continue
        if a.startswith("--autocompact=") or a.startswith("--config=" + COMPACT_KEY) or a.startswith("-c=" + COMPACT_KEY):
            continue
        out.append(a)
    return out


def compact_args(agent, v):
    n = compact_of(v)
    if n is None:
        return []
    return ["--autocompact", str(n)] if agent == "claude" else ["-c", f"model_auto_compact_token_limit={n}"] if agent == "codex" else []


def argv_compact(argv):
    """The compact size an agent's argv asks for, as compact_args writes it; None where it says none."""
    argv = [str(a) for a in argv or []]
    for i, a in enumerate(argv):
        name, eq, value = a.partition("=")
        if not eq:
            value = argv[i + 1] if i + 1 < len(argv) else ""
        if name == "--autocompact" or (name in ("-c", "--config") and value.startswith(COMPACT_KEY)):
            n = compact_of(value.split("=", 1)[1] if value.startswith("model_auto") else value)
            if n:
                return n
    return None


def compact_words(n):
    """ "300k", "1M" (core/agents.js compactName)."""
    n = compact_of(n)
    return None if n is None else f"{n // 1000000}M" if n % 1000000 == 0 else f"{round(n / 1000)}k"


def argv_for(pick):
    """How to start an agent from a role's settings {agent, model, effort, fast, perm} (or its own
    argv), as the chat's agent picker builds it (mods/chat/agent.js argvFor). None: no setting."""
    if not pick:
        return None
    extra = [str(x) for x in pick.get("flags") or []]
    # fork #219: a Compact at said here wins over one in the extra flags (or a saved command): said once
    if compact_of(pick.get("compact")):
        extra = without_compact(extra)
    if pick.get("argv"):
        a = [str(x) for x in pick["argv"]]
        if compact_of(pick.get("compact")):
            a = without_compact(a) + compact_args(agent_key(a), pick["compact"])
        return a[:1] + extra + a[1:]
    agent = pick.get("agent")
    if agent == "claude":
        # #1222: the extra flags first, each one word (flags.py), so what Shepherdr adds after them ends them
        a = ["claude", *extra]
        if pick.get("model"):
            a += ["--model", pick["model"]]
        if pick.get("effort"):
            a += ["--effort", pick["effort"]]
        a += compact_args(agent, pick.get("compact"))
        a += tier_args(agent, pick.get("fast"))
        perm = PERM_ACROSS["claude"].get(pick.get("perm"), pick.get("perm"))
        if perm == "bypassPermissions":
            a.append("--dangerously-skip-permissions")
        elif perm:
            a += ["--permission-mode", "default" if perm == "manual" else perm]
        return a
    if agent == "codex":
        a = ["codex", "--no-daemon", *extra]
        if pick.get("model"):
            a += ["-m", pick["model"]]
        if pick.get("effort"):
            a += ["-c", f'model_reasoning_effort="{pick["effort"]}"']
        a += compact_args(agent, pick.get("compact"))
        # always said, so Fast off wins over a service_tier in config.toml (default: the standard tier)
        # Ultrafast: Codex's fastest tier (SHEP-258), on models whose catalog offers it
        a += tier_args(agent, pick.get("fast"))
        perm = PERM_ACROSS["codex"].get(pick.get("perm"), pick.get("perm"))
        if perm == "full":
            a.append("--dangerously-bypass-approvals-and-sandbox")
        elif perm == "approve":
            # #1464: Codex's Approve for me (workspace-write, on-request, its own automatic review answers its asks)
            a.append("--approve-for-me")
        elif perm == "read-only":
            a += ["-s", "read-only", "-a", "on-request"]
        elif perm:
            a += ["-s", "workspace-write", "-a", "on-request"]
        return a
    return [agent] if agent else None


# Permission modes as each CLI has them, and a mode carried to the other CLI when a task's agent
# changes: its nearest mode there, else that CLI's default (core/agents.js PERM_ACROSS, #758, #1219).
PERMS = {"claude": ("manual", "auto", "acceptEdits", "plan", "bypassPermissions"), "codex": ("read-only", "auto", "approve", "full")}
PERM_ACROSS = {"claude": {"read-only": "plan", "auto": "auto", "approve": "auto", "full": "bypassPermissions"},
               "codex": {"plan": "read-only", "auto": "auto", "acceptEdits": "auto", "bypassPermissions": "full"}}
PERM_DEFAULT = {"codex": "auto"}


def perm_across(perm, agent, dflt=None):
    """A permission mode in `agent`'s words: its match, the same mode when that CLI has it, else its
    default (`dflt`, else Shepherdr's; None: the CLI's own)."""
    if perm in PERM_ACROSS.get(agent, {}):
        return PERM_ACROSS[agent][perm]
    if perm in PERMS.get(agent, ()):
        return perm
    return (dflt or {}).get(agent) or PERM_DEFAULT.get(agent)


def codex_perm(s, space=None):
    """Settings › Agents › Codex permission (agents.codex_perm, SHEP-565): the mode a Codex task, Assistant or helper
    starts in when nothing more specific picks one; "" (the default): Shepherdr's own (PERM_DEFAULT)."""
    v = (settings_for(s, space)["agents"] or {}).get("codex_perm")
    return v if v in PERMS["codex"] else ""


def argv_perm(argv):
    """The permission mode an agent's argv starts with, as argv_for writes it; None when it says none."""
    argv = [str(a) for a in argv or []]
    if "--dangerously-skip-permissions" in argv:
        return "bypassPermissions"
    if "--dangerously-bypass-approvals-and-sandbox" in argv or "--yolo" in argv:
        return "full"
    if "--approve-for-me" in argv or "--not-so-yolo" in argv:
        return "approve"
    for i, a in enumerate(argv[:-1]):
        nxt = argv[i + 1]
        if a == "--permission-mode":
            return "manual" if nxt == "default" else nxt
        if a in ("-s", "--sandbox"):
            return {"read-only": "read-only", "workspace-write": "auto", "danger-full-access": "full"}.get(nxt)
    return None


def worker_pick(s, task, space=None, agent=None):
    """What a task's agent runs on, {agent, model, effort, fast, perm}: Settings' worker, then the
    task's own --agent / --model / --effort, then `agent` (start --agent). Another CLI than
    Settings' starts from its own defaults (models and permissions differ per CLI)."""
    pick = dict(settings_for(s, space)["worker"] or {})
    own = {"codex": codex_perm(s, space)} if codex_perm(s, space) else {}
    for key in (task.get("agent"), agent):
        if key and key != pick.get("agent"):
            # #1219: the space's permission goes along, in the new CLI's words (full access stays full)
            perm = perm_across(pick.get("perm") or argv_perm(pick.get("argv")), key, own)
            # fork #219: so does its Compact at (each CLI caps it at its model's window)
            pick = {"agent": key, **({"perm": perm} if perm else {}),
                    **({"compact": pick["compact"]} if compact_of(pick.get("compact")) else {})}
    if not pick.get("agent") and not pick.get("argv"):
        pick["agent"] = "claude"
    # SHEP-565: a Codex with no mode picked starts in Settings' Codex permission, when one is set
    if pick.get("agent") == "codex" and not pick.get("perm") and own:
        pick["perm"] = own["codex"]
    for k in ("model", "effort"):
        if task.get(k):
            pick[k] = task[k]
    # 3.2: its own speed and permission mode (start or edit --speed / --permission), in its CLI's words
    if task.get("speed") in SPEEDS:
        pick["fast"] = SPEEDS[task["speed"]]
    # fork #219: its own Compact at: a size, or 0 for the CLI's own over a size Settings set
    own = compact_own(task.get("compact"))
    if own is not None:
        pick["compact"] = own
    if task.get("perm"):
        perm = perm_across(task["perm"], pick.get("agent") or agent_key(pick.get("argv") or ["claude"]))
        if perm:
            pick["perm"] = perm
    # #1222: its CLI's extra flags, the task's own else its space's (Settings › Tasks), those that still pass
    kind = pick.get("agent") or agent_key(pick.get("argv") or ["claude"])
    own = (task.get("flags") or {}).get(kind) if isinstance(task.get("flags"), dict) else None
    extra = FLAGS.clean(kind, own if own is not None else settings_for(s, space)["tasks"].get(f"{kind}_flags") or [])
    if extra:
        pick["flags"] = extra
    return pick


def require_task_cli(key, role="Agent"):
    if not isinstance(key, str) or key not in AGENTS:
        setting = role.lower()
        raise Fail(f"Unknown {role} {key!r}. Choose Claude Code or Codex in Settings › Tasks, "
                   f"or set this task with shepherdr-task edit <task> --set {setting}=claude (or {setting}=codex).")


def reviewer_pick(s, t, space=None):
    """The task's first (or only) reviewer: {agent, model, effort, fast}; no agent: the other CLI."""
    return reviewer_picks(s, t, space)[0]


def several_reviewers(v):
    """A list of reviewer CLIs (Settings' reviewer.agents, a task's reviewers) that asks for more than one, each once,
    in order; else None (one reviewer, as before)."""
    if not isinstance(v, list):
        return None
    out = []
    for a in v:
        if isinstance(a, str) and a.strip().lower() not in out:
            out.append(a.strip().lower())
    return out if len(out) > 1 else None


def reviewer_picks(s, t, space=None):
    """Who reviews the task, one pick each ({agent, model, effort, fast}), run in parallel: a round passes only when
    every one finds nothing at or above Must fix (templates/worker.md). Several when the task's own reviewers say so
    (--set reviewer=claude,codex), else Settings' reviewer.agents; the pick's model, effort and speed go to the
    reviewer on its CLI, the others run on their CLI's own. One otherwise, as before: the task's reviewer, else
    Settings' pick (no agent: the other CLI)."""
    rv = dict(settings_for(s, space)["reviewer"] or {})
    listed = rv.pop("agents", None)
    if t.get("reviewer") or t.get("reviewers"):
        several = several_reviewers(t.get("reviewers"))
        if t.get("reviewer") and t["reviewer"] != rv.get("agent"):
            rv = {"agent": t["reviewer"]}
    else:
        several = several_reviewers(listed)
    picks = [dict(rv) if a == rv.get("agent") else {"agent": a} for a in several] if several else [rv]
    for p in picks:
        if p.get("agent"):
            require_task_cli(p["agent"], "Reviewer")
    return picks


def worker_argv(s, task, space=None, agent=None):
    """A task's agent when nobody gave an argv: worker_pick's."""
    pick = worker_pick(s, task, space, agent)
    if pick.get("agent"):
        require_task_cli(pick["agent"])
    if pick.get("argv") and not any(task.get(k) for k in ("model", "effort", "speed", "perm")):
        argv = argv_for(pick)
        require_task_cli(agent_key(argv))
        return argv
    pick.pop("argv", None)
    pick.setdefault("agent", "claude")
    return argv_for(pick)


def argv_model(argv):
    """(model, effort) an agent's argv asks for, as argv_for writes them; None where it doesn't."""
    model = effort = None
    for i, a in enumerate(argv[:-1]):
        nxt = argv[i + 1]
        if a in ("--model", "-m"):
            model = nxt
        elif a == "--effort":
            effort = nxt
        elif a in ("-c", "--config") and nxt.startswith("model_reasoning_effort="):
            effort = nxt.split("=", 1)[1].strip("\"'")
    return model, effort


def argv_speed(agent, argv):
    """The explicit tier a start command asks for, in the task CLI's words."""
    speed = None
    for i, arg in enumerate(argv):
        name, eq, value = arg.partition("=")
        if not eq:
            value = argv[i + 1] if i + 1 < len(argv) else ""
        if agent == "codex" and name in ("-c", "--config") and value.startswith("service_tier="):
            tier = value.split("=", 1)[1].strip("\"'")
            speed = "fast" if tier == "priority" else SPEED_VALUES.get(tier, "regular")
        elif agent == "claude" and name == "--settings" and value.startswith("{"):
            try:
                fast = json.loads(value).get("fastMode")
                if isinstance(fast, bool):
                    speed = "fast" if fast else "regular"
            except ValueError:
                pass
    return speed


# ---- the Settings block: the settings that shape a task's work, as words in its brief ---------
# As in Shepherdr: settings only change what goes into an agent's starting prompt. Every brief
# ends with this block, one line per setting; a line that differs from Herdr's default says who
# changed it. The coordinator changes one task's with `add --set key=value` (and --model, --effort,
# --reviewer...). The brief's own words win over the block.

# dmalis/shepherdr#617: its Review, Review rounds, Merge and Who decides lines are the person's settings, which no
# brief's words change; #730: When review isn't fully green and Ask me first for too (Final check: older tasks only)
SETTINGS_HEAD = ("Settings: (from shepherdr-task show; its Review, Review rounds, Final check, When review isn't fully "
                 "green, Ask me first for, Merge and Approvals lines win over the brief above; on the rest, where the "
                 "brief says otherwise, it wins)")
SET_BY = {"task": "set by the assistant for this task", "repo": "this repo's setting", "space": "its space's setting",
          "folder": "this repo's setting", "machine": "this machine's setting", "all": "your setting everywhere",
          "prototype": "the Prototype preset", "live_product": "the Live product preset"}   # layer 17a
# Where a value comes from, in one word (shepherdr-task show and config, SHEP-335): by -> word; None is Herdr's default.
FROM_WORDS = {"task": "task", "repo": "repo", "folder": "repo", "space": "space", "machine": "machine", "all": "Everywhere",
              "prototype": "Prototype preset", "live_product": "Live product preset",
              None: "default"}
# dmalis/shepherdr#882: the names say who acts. decides (Your Assistant decides at ready, the default): every ready task
# is one landing decision of its Assistant once its checks finish (landing.checks_done, the same typed wait as When
# review isn't fully green: decides);
# ask (Ask the developer first, once Ask me first): it waits for their Accept. Old words still parse (MERGE_VALUES).
MERGE_DEFAULT = "checks"   # #603: Shepherdr's defaults are Prototype's
MERGE_WORDS = {"decides": "your Assistant decides at ready: once you say ready and its checks finish, your Assistant "
                          "gets one decision with their result (merge, merge and file a follow-up, one targeted fix, or "
                          "put it on hold) and it merges on that answer; what is the developer's still waits for them",
               "ask": "ask the developer first: they Accept it on its card, which merges it",
               "checks": "on its own when checks pass: once you say ready, Shepherdr merges it when all its checks pass",
               "auto": "right away (an older setting, kept): once you say ready, Shepherdr merges it, waiting only on checks its base branch requires"}
MUST_WORDS = {"blocker": "blocker", "major": "major and up (blocker, major)", "minor": "everything (blocker, major, minor)"}
# --set's keys (Shepherdr's spellings too) and the task fields they set.
SET_KEYS = {"review": "review", "brief.review": "review", "merge": "merge", "brief.merge": "merge",
            "rounds": "review_rounds", "review.rounds": "review_rounds", "review-rounds": "review_rounds", "review_rounds": "review_rounds",
            "mustfix": "must_fix", "must-fix": "must_fix", "must_fix": "must_fix", "review.mustfix": "must_fix",
            "agent": "agent", "task.agent": "agent", "model": "model", "task.model": "model", "effort": "effort", "task.effort": "effort",
            "reviewer": "reviewer", "reviewer.agent": "reviewer", "reviewer.model": "reviewer_model", "reviewer.effort": "reviewer_effort",
            "reviewer_model": "reviewer_model", "reviewer-model": "reviewer_model",
            "reviewer_effort": "reviewer_effort", "reviewer-effort": "reviewer_effort",
            "reviewer.speed": "reviewer_speed", "reviewer_speed": "reviewer_speed", "reviewer-speed": "reviewer_speed",
            "proof": "proof", "brief.proof": "proof",
            "speed": "speed", "task.speed": "speed", "fast": "speed", "permission": "perm", "permissions": "perm", "perm": "perm",
            "task.permission": "perm",
            "flags": "flags", "task.flags": "flags", "extra-flags": "flags", "extra_flags": "flags",
            # fork #219: its own Compact at, and its reviewer's
            "compact": "compact", "task.compact": "compact", "compact_at": "compact",
            "reviewer.compact": "reviewer_compact", "reviewer_compact": "reviewer_compact", "reviewer-compact": "reviewer_compact",
            # dmalis/shepherdr#5: one review of the last fix once the rounds are used (review_records.py)
            "final_check": "final_check", "final-check": "final_check", "finalcheck": "final_check",
            "review.finalcheck": "final_check", "review.final_check": "final_check",
            # dmalis/shepherdr#551: who decides its questions, the person or the Assistant (who_decides.py)
            "decides": "decides", "who_decides": "decides", "who-decides": "decides", "tasks.decides": "decides",
            # dmalis/shepherdr#581: its project vision file's path (vision.py)
            "vision": "vision", "tasks.vision": "vision",
            # dmalis/shepherdr#616: whether a change to that file waits for the person's Accept (vision_hold.py)
            "vision_changes": "vision_changes", "vision-changes": "vision_changes", "tasks.vision_changes": "vision_changes",
            # dmalis/shepherdr#730: when review isn't fully green, decides, ask or merge (landing.py)
            "review_not_green": "review_not_green", "review-not-green": "review_not_green",
            "tasks.review_not_green": "review_not_green", "not_green": "review_not_green"}
# The Proof line (as Shepherdr's skill asks of its task agents), on and off.
PROOF_WORDS = {"on": "show verifiable proof in one artifact: it opens with a short \"For you\" part (what to check or decide, "
                     "what is not proven, what you decided on your own), then each proof with a one-line caption, real and "
                     "from this work now, plus a \"Not proven\" list; then say ready with --proof <its id>",
               "off": "not needed for this task: no proof artifact; say in your summary how you checked it"}
MERGE_VALUES = {"decides": "decides", "your assistant decides": "decides", "your assistant decides at ready": "decides",
                "assistant decides": "decides", "my assistant decides": "decides", "assistant": "decides",
                "the assistant decides": "decides",
                "ask": "ask", "ask me": "ask", "ask me first": "ask", "ask first": "ask", "ask the person first": "ask", "wait": "ask",
                "ask the developer first": "ask", "ask the developer": "ask",
                "checks": "checks", "after checks": "checks", "after github checks": "checks", "after checks pass": "checks", "after all checks": "checks", "after all checks pass": "checks", "when checks pass": "checks", "on its own when checks pass": "checks", "right away": "auto",
                "auto": "auto", "on its own": "auto", "merge it": "auto", "at once": "auto"}
MUST_VALUES = {"blocker": "blocker", "blockers": "blocker", "critical": "blocker", "major": "major",
               "minor": "minor", "trivial": "minor", "everything": "minor"}
# A task's speed (the model's service tier) as argv_for's "fast", and every permission mode a CLI has.
SPEEDS = {"regular": False, "fast": True, "ultrafast": "ultrafast"}
SPEED_NAMES = {"regular": "Standard", "fast": "Fast", "ultrafast": "Ultra-fast"}
SPEED_VALUES = {"regular": "regular", "standard": "regular", "normal": "regular", "off": "regular", "fast": "fast", "on": "fast",
                "ultrafast": "ultrafast", "ultra-fast": "ultrafast", "ultra fast": "ultrafast"}
PERM_VALUES = {"default": "manual", "ask": "manual", "accept edits": "acceptEdits", "accept-edits": "acceptEdits", "bypass": "bypassPermissions",
               "full access": "full", "read only": "read-only", "readonly": "read-only",
               "approve for me": "approve", "approve-for-me": "approve"}
EFFORTS = {"none", "minimal", "lowest", "low", "medium", "high", "xhigh", "max", "ultra"}
ONOFF = {"on": "on", "yes": "on", "true": "on", "1": "on", "off": "off", "no": "off", "false": "off", "0": "off"}


def set_task(t, key, value, agent=None):
    """One --set key=value (or flag) on task t; an empty value or "default" goes back to Settings'. agent: the CLI
    the task's agent runs, whose extra flags `flags` sets (#1222; default: the task's own --agent, else claude)."""
    field = SET_KEYS.get(key.strip().lower())
    if not field:
        raise Fail(f"--set takes review, review.rounds, review.mustFix, merge, proof, decides, vision, vision_changes, review_not_green, agent, model, effort, speed, permission, flags or reviewer settings, not {key!r}.")
    if field == "flags":
        set_flags(t, agent or t.get("agent") or "claude", value)
        return
    v = value.strip().strip("\"'").strip()
    sets = t.setdefault("set", {})
    if field == "perm" and v:
        # every mode by its own name ("default" is Claude Code's asking mode, not "Settings' again": "" is)
        known = {m.lower(): m for ms in PERMS.values() for m in ms}
        mode = PERM_VALUES.get(v.lower()) or known.get(v.lower())
        if not mode:
            raise Fail(f"permission is one of {', '.join(sorted(set(known.values()) | {'default'}))} (\"\": Settings' again).")
        t["perm"] = mode
        if not sets:
            t.pop("set", None)
        return
    if field in ("compact", "reviewer_compact") and v == "0":
        # fork #219: the CLI's own, over a size its settings give (the picker's Default)
        sets.pop(field, None)
        t[field] = 0
        if not sets:
            t.pop("set", None)
        return
    if not v or v.lower() == "default":
        sets.pop(field, None)
        t.pop(field, None)
        if field == "reviewer":
            t.pop("reviewers", None)
        if not sets:
            t.pop("set", None)
        return
    low = v.lower()
    if field == "final_check":
        from .landing import covers   # dmalis/shepherdr#730: gone for tasks started since
        if covers(t):
            raise Fail("Final check is gone: once the review rounds are used, review_not_green decides what lands "
                       "(decides, ask or merge).")
    if field == "review_not_green":
        from .landing import not_green_of   # dmalis/shepherdr#730
        if not not_green_of(low, loose=True):
            raise Fail("review_not_green is decides (Shepherdr decides), ask (ask me) or merge (merge anyway).")
        sets[field] = not_green_of(low, loose=True)
        return
    if field in ("review", "proof", "final_check"):
        if low not in ONOFF:
            raise Fail(f"{field} is on or off.")
        sets[field] = ONOFF[low]
    elif field == "decides":
        from .who_decides import value_of  # dmalis/shepherdr#551
        if not value_of(low, loose=True):
            raise Fail("decides is person or assistant.")
        sets[field] = value_of(low, loose=True)
    elif field == "vision":
        from .vision import set_value  # dmalis/shepherdr#581: a path inside the project
        sets[field] = set_value(v)
    elif field == "vision_changes":
        from .vision_hold import value_of as vc  # dmalis/shepherdr#616: "accept" or "merge"
        if not vc(low, loose=True):
            raise Fail('vision_changes is accept (wait for the person\'s Accept) or merge (like any other change).')
        sets[field] = vc(low, loose=True)
    elif field == "review_rounds":
        m = re.fullmatch(r"(\d+)\s*(rounds?)?", low)
        if not m or not 0 <= int(m.group(1)) <= 10:
            raise Fail("review.rounds is 1 to 10 (0: no review).")
        sets[field] = int(m.group(1))
    elif field == "must_fix":
        if low not in MUST_VALUES:
            raise Fail("review.mustFix is blocker, major or minor.")
        sets[field] = MUST_VALUES[low]
    elif field == "merge":
        if low not in MERGE_VALUES:
            raise Fail('merge is "your assistant decides", "on its own when checks pass" or "ask the developer first".')
        sets[field] = MERGE_VALUES[low]
    elif field in ("speed", "reviewer_speed"):
        if low not in SPEED_VALUES:
            raise Fail("speed is regular, fast or ultrafast.")
        t[field] = SPEED_VALUES[low]
    elif field in ("compact", "reviewer_compact"):
        # fork #219: a size of 100k tokens or more, as 300000 or 300k; 0 the CLI's own (handled above it)
        if compact_of(low) is None:
            raise Fail("compact is a size of 100k tokens or more, e.g. 300k (0: the CLI's own; \"\": Settings' again).")
        sets.pop(field, None)
        t[field] = compact_of(low)
    else:
        # Agents, models and efforts are the task's own fields (worker_pick reads them).
        if field == "reviewer":
            # several reviewers, in parallel: "claude,codex" (or "claude and codex", "both")
            names = ["claude", "codex"] if low == "both" else [x for x in re.split(r"[\s,+&]+|\band\b", low) if x]
            for x in names:
                require_task_cli(x, "Reviewer")
            several = several_reviewers(names)
            if several:
                t["reviewers"] = several
            else:
                t.pop("reviewers", None)
            low = names[0] if names else low
        if field in ("agent", "reviewer"):
            require_task_cli(low, field.title())
            v = low
        if field in ("effort", "reviewer_effort") and low not in EFFORTS:
            raise Fail(f"{field.replace('_', ' ')} is one of {', '.join(sorted(EFFORTS))} (or default).")
        sets.pop(field, None)
        t[field] = v
    if not sets:
        t.pop("set", None)


def set_flags(t, agent, value):
    """A task's own extra flags for agent's CLI (#1222), kept per CLI: a task switched to the other CLI gets that one's
    (its own, else its space's). "" or "default": its space's again; "none": none, whatever its space says."""
    v = (value if isinstance(value, str) else FLAGS.words(value)).strip()
    own = dict(t.get("flags") or {}) if isinstance(t.get("flags"), dict) else {}
    if not v or v.lower() == "default":
        own.pop(agent, None)
    else:
        own[agent] = [] if v.lower() in ("none", "off") else FLAGS.parse(agent, v)
    if own:
        t["flags"] = own
    else:
        t.pop("flags", None)


def set_opts(t, args, s=None, space=None):
    """add/edit's --set pairs and --agent, --model, --effort, --flags, --reviewer, --reviewer-model,
    --reviewer-effort, in that order (a --set pair wins over its flag). s: the task's store, so its flags are
    checked against the CLI it will run (its own --agent, else its space's Task agent)."""
    def cli():
        return (worker_pick(s, t, space or t.get("space")).get("agent") if s else None) or t.get("agent") or "claude"
    for flag in ("agent", "model", "effort", "speed", "permission", "compact", "flags", "reviewer", "reviewer_model", "reviewer_effort", "reviewer_speed"):
        v = getattr(args, flag, None)
        if v is not None:
            set_task(t, flag, v, cli() if flag == "flags" else None)
    for pair in getattr(args, "set", None) or []:
        if "=" not in pair:
            raise Fail(f"--set takes key=value, not {pair!r}.")
        k, v = pair.split("=", 1)
        set_task(t, k, v, cli() if SET_KEYS.get(k.strip().lower()) == "flags" else None)


def by_layer(s, space, section, key, value, default):
    """Who set a setting that differs from Herdr's default: "repo" (or "space" for a space's own), "machine", "all",
    or None."""
    if value == default:
        return None
    everywhere, machine, mine = settings_layers(s, space)
    # layer 17a: the layer that wins, read from the same layering settings_for resolves (a repo's preset beats
    # Everywhere's own value; an approval gate's preset lies below every explicit value): "prototype" or
    # "live_product" for a preset's
    from .effective_settings import with_presets
    by = {"everywhere": "all", "legacy": "machine", "project": "repo" if section in REPO_SECTIONS else "space"}
    for src, layer in reversed(with_presets(read_settings(), [("everywhere", everywhere), ("legacy", machine), ("project", mine)])):
        part = layer.get(section) if isinstance(layer, dict) else None
        if (key and isinstance(part, dict) and part.get(key) is not None) or (not key and part):
            return by.get(src, src)
    return None


def cli_here(kind):
    """The last sign-in check's word on a CLI here (takeover.py's cli-check, which the scheduler
    keeps every 15 minutes): "ready", "signed-out", "missing" or None (unknown). Only read, never run."""
    from .takeover import read_checks
    return (((read_checks().get("machines") or {}).get("") or {}).get(kind))


CLI_NAMES = {"claude": "Claude Code", "codex": "Codex"}
LOGIN = {"claude": "claude auth login", "codex": "codex login"}


def not_applied(want, chosen, ran, why):
    """dmalis/shepherdr#601: a Reviewer switch that didn't take effect, in one line the task page, What applies here and
    the hand-in show as they are: the switch, what was asked, what runs instead (None: nothing can) and why. Only what
    the sign-in check and the CLI lookup already said: nothing more is read or run for it."""
    name = CLI_NAMES.get(want, want)
    asked = name if chosen else f"the other CLI ({name})"
    if ran is None:
        return f"Reviewer: asked for {asked}, but its review can't start, because {why}."
    return f"Reviewer: asked for {asked}, runs on {CLI_NAMES.get(ran, ran)} instead, because {why}."


def reviewer_ran(t, agent):
    """dmalis/shepherdr#601: a round its reviewer recorded. A "can't start" notice its brief kept (no other CLI took
    over) is no longer true once that CLI reviewed: dropped, so the task page and What applies here stop saying it."""
    kept = t.get("brief_reviewer_fallback")
    if isinstance(kept, dict) and kept.get("cant_start") and (kept.get("value") or {}).get("agent") == agent:
        t.pop("brief_reviewer_fallback")


def check_automatic_agent(argv):
    if agent_key(argv) not in CLI_NAMES:
        raise Fail("Automatic starts are available for Claude Code and Codex. Start other agents in their own terminal.")


# ---- finding a CLI as the person's shell does (#1228, #1190) -------------------------------------
# hc run starts a program with the core's PATH and gives it a bare one, so an agent CLI the person's shell
# finds (nvm, mise, npm's prefix, ~/.local/bin) can't start as a helper: "cannot start codex", or with its full
# path "env: node: No such file or directory". The shell agents start in says where it is.
BARE_DIRS = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
_cli = {}


def shell_which(name):
    """Where the person's interactive shell (as a task's agent starts in, launch.in_shell) finds `name`, or None."""
    sh = os.environ.get("SHELL") or "/bin/sh"
    flag = "-lic" if platform.system() == "Darwin" else "-ic"
    try:
        r = subprocess.run([sh, flag, 'printf "\n@herdr@%s@herdr@\n" "$(command -v ' + name + ')"'], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"@herdr@(/[^\n@]*)@herdr@", r.stdout or "")
    return m.group(1) if m and os.access(m.group(1), os.X_OK) else None


def cli_path(name):
    """A CLI's full path: on this PATH, else the person's shell's (that one kept a few minutes: a long-running
    scheduler sees an update or an nvm switch)."""
    found = shutil.which(name)
    if found or not re.fullmatch(r"[\w.-]+", name):
        return found
    key = (name, os.environ.get("PATH"), os.environ.get("SHELL"))
    if key not in _cli or time.time() - _cli[key][1] > 300:
        _cli[key] = (shell_which(name), time.time())
    return _cli[key][0]


def cli_dirs(name):
    """The folders a CLI needs on PATH to start: its own, and node's for an npm script (#!/usr/bin/env node)."""
    p = cli_path(name)
    if not p:
        return []
    dirs = [os.path.dirname(p)]
    try:
        with open(os.path.realpath(p), "rb") as f:
            head = f.readline(200)
    except OSError:
        head = b""
    if head.startswith(b"#!") and b"node" in head:
        node = os.path.join(dirs[0], "node")
        node = node if os.access(node, os.X_OK) else cli_path("node")
        if node:
            dirs.append(os.path.dirname(node))
    return list(dict.fromkeys(dirs))


def cli_env(name):
    """'env "PATH=<its folders>:$PATH" ' before a helper's command so hc run finds the CLI and what it needs, the rest
    of the worker's PATH kept; "" when it is in the system's own folders or can't be found."""
    dirs = [d for d in cli_dirs(name) if d not in BARE_DIRS]
    if not dirs or any(re.search(r'["$`\\:]', d) for d in dirs):
        return ""
    return 'env "PATH=' + ":".join(dirs) + ':$PATH" '


# --no-daemon is what every Codex Shepherdr starts gets (#745); a Codex without it exits 2 on it (#1190).
UPDATE_CODEX = "npm install -g @openai/codex@latest, or brew upgrade codex"
_codex_old = {}


def codex_too_old():
    """'codex-cli 0.144.5 at <path>' when the Codex here has no --no-daemon (too old for Shepherdr), else None
    (new enough, or unknown: never blocks on a check that couldn't run)."""
    p = cli_path("codex")
    if not p:
        return None
    try:
        key = (p, os.stat(p).st_mtime)
    except OSError:
        return None
    if key not in _codex_old:
        env = {**os.environ, "PATH": ":".join(cli_dirs("codex") + [os.environ.get("PATH") or "/usr/bin:/bin"])}
        try:
            h = subprocess.run([p, "--help"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15, env=env)
            v = subprocess.run([p, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15, env=env)
        except (OSError, subprocess.SubprocessError):
            return None
        old = h.returncode == 0 and "Usage" in (h.stdout or "") and "--no-daemon" not in h.stdout
        _codex_old[key] = f"{(v.stdout or '').strip() or 'codex'} at {p}" if old else None
    return _codex_old[key]


_codex_proxy = {}


def codex_proxy():
    """Whether the Codex here turns its network proxy on when told (`codex -c features.network_proxy=true features
    list` says network_proxy is true), which a reviewer's throwaway local servers need (review_sandbox.LOOPBACK).
    A Codex that doesn't know it, or whose managed settings keep it off, says otherwise: a reviewer's network on
    without the proxy would reach everything, so False then, and False when unknown: its network stays off."""
    p = cli_path("codex")
    if not p:
        return False
    try:
        key = (p, os.stat(p).st_mtime)
    except OSError:
        return False
    if key not in _codex_proxy:
        env = {**os.environ, "PATH": ":".join(cli_dirs("codex") + [os.environ.get("PATH") or "/usr/bin:/bin"])}
        try:
            r = subprocess.run([p, *review_sandbox.LOOPBACK[:2], "features", "list"], stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=15, env=env)
        except (OSError, subprocess.SubprocessError):
            return False
        _codex_proxy[key] = r.returncode == 0 and bool(re.search(r"^network_proxy\s+\S+\s+true\s*$", r.stdout or "", re.M))
    return _codex_proxy[key]


def codex_update_words(old):
    return (f"Codex here is too old for Shepherdr ({old} has no --no-daemon). Update it ({UPDATE_CODEX}), "
            "then start again.")


def codex_login_now():
    """Codex's own word on its sign-in here (#947). Return an outcome and an optional safe explanation."""
    if not shutil.which("codex"):
        return None, ""
    try:
        r = subprocess.run(["codex", "login", "status"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None, ""
    out = f"{r.stdout}\n{r.stderr}"
    if re.search(r"^\s*(?:logged in|API key configured)(?:\s|$)", out, re.I | re.M):
        return True, ""
    # Status output may contain account details or a key fragment. Only report the outcome.
    return False, "" if re.search(r"^\s*not logged in\b", out, re.I | re.M) else "Sign-in status could not be confirmed."


def reviewer_command(who, model=None, effort=None, folder=None, fast=None, compact=None, tmp=None):
    """The worker's read-only reviewer. Codex keeps its own project trust and runs without user hooks."""
    if who == "codex":
        # dmalis/shepherdr#250: read-only, but its task's temp folder (tmp) writable for its tests (review_sandbox.py)
        # dmalis/shepherdr#480: and its own throwaway servers on 127.0.0.1, when this Codex has the network proxy
        own = review_sandbox.writable(tmp, folder)
        a = ["codex", "--no-daemon", *review_sandbox.args(own, bool(own) and codex_proxy()), "--ask-for-approval", "never", "--disable", "hooks"]
        a += ["-m", model] if model else []
        a += ["-c", f'model_reasoning_effort="{effort}"'] if effort else []
        a += compact_args(who, compact)
        if fast is not None:
            a += tier_args(who, fast)
    elif who == "claude":
        # #1181: never plan mode (it wrote its report into a plan to approve): don't-ask mode with only the reading tools,
        # so a write or a command that isn't read-only is refused, never asked. --tools=… as one word: its list would
        # take the prompt after it as a tool.
        # #1269: none of the person's MCP servers either: their tool lists can fill its context before it reads a file.
        a = ["claude", "--permission-mode", "dontAsk", "--tools=" + REVIEW_TOOLS, "--strict-mcp-config"]
        # #1458: don't-ask mode refuses a Read outside its folder, and its instructions (the brief points it at
        # templates/reviewer.md) are outside it. As one word, as --tools: --add-dir takes a list too.
        # dmalis/shepherdr#212: a documented read rule for that folder instead of --add-dir, whose trust screen ("Is this
        # a directory you created or one you trust?") held a reviewer nobody watched. Read only, and no trust asked.
        a += [REVIEW_TEMPLATES_READ]
        # dmalis/shepherdr#252, #455, #457: Claude Code's sandbox, writing only its task's temp folder, so it runs the
        # change's checks without asking, and reads that folder (the diff its worker leaves there) (review_sandbox.py)
        box = review_sandbox.claude_sandbox(tmp, folder)
        a += [review_sandbox.claude_read(box["filesystem"]["allowWrite"][0])] if box else []
        a += ["--model", model] if model else []
        a += ["--effort", effort] if effort else []
        a += compact_args(who, compact)
        # one --settings: its speed and its sandbox
        own = {**({"fastMode": bool(fast)} if fast is not None else {}), **({"sandbox": box} if box else {})}
        a += ["--settings", json.dumps(own)] if own else []
        # #1131: hc run gives it hc's environment, not the worker's: the worker's own Claude profile, when it has one
        return (cli_env(who) or "env ") + CLAUDE_PROFILE + TASK_TMP + shlex.join(a)
    else:
        return None
    # #1228: hc run starts it with a bare PATH; its folders (nvm's, with node) go first, the worker's PATH after
    return (cli_env(who) or "env ") + TASK_TMP + shlex.join(a)


REVIEW_TOOLS = "Read,Grep,Glob,Bash"
# Claude Code's permission rule for an absolute path is //path (code.claude.com/docs/en/permissions); don't-ask mode
# still runs what an allow rule covers.
REVIEW_TEMPLATES_READ = "--allowedTools=Read(/" + TEMPLATES.rstrip("/") + "/**)"
# The worker's shell expands it: CLAUDE_CONFIG_DIR=<its folder> when the worker has one, nothing when it hasn't (an empty
# one would not be ~/.claude).
CLAUDE_PROFILE = '${CLAUDE_CONFIG_DIR:+"CLAUDE_CONFIG_DIR=$CLAUDE_CONFIG_DIR"} '
# dmalis/shepherdr#216: the task's own temp folder (task_tmp.py), which hc run doesn't pass on (it has no way to set a
# child's environment): the worker's shell expands it to TMPDIR, TMP and TEMP when it has a TMPDIR, to nothing when not.
TASK_TMP = ('${TMPDIR:+"TMPDIR=$TMPDIR"} ${TMPDIR:+"TMP=$TMPDIR"} ${TMPDIR:+"TEMP=$TMPDIR"} ')


def task_settings(s, t, space=None, argv=None, live=False):
    """The settings that shape this task's work, each {label, text, value, by}. live: for a brief, so its Reviewer
    line is checked against what Codex says now (sign-in and models), not only the last periodic check."""
    space = space or t.get("space")
    cfg = settings_for(s, space)
    k, sets = cfg["tasks"], t.get("set") or {}
    lines = []

    def add(label, text, value, by):
        lines.append({"label": label, "text": text, "value": value, "by": by, "from": FROM_WORDS.get(by, by)})

    rounds_cfg = int(k.get("review_rounds") or 0)
    # The Review its brief gave (keep_review): a setting changed while it runs is for tasks added
    # later, as the change's notice says (#750); the Assistant's own --set for it still wins, field by field
    # (dmalis/shepherdr#527: a task's own `review=on` kept its brief's on, but lost its brief's round cap to the setting).
    brief = t.get("brief_review") if isinstance(t.get("brief_review"), dict) else None
    kept = brief if "review" not in sets and "review_rounds" not in sets else None
    kept_rounds = brief if brief and "review_rounds" not in sets and brief.get("rounds") else None
    if "review" in sets:
        on, rev_by = sets["review"] == "on", "task"
    elif "review_rounds" in sets:
        on, rev_by = sets["review_rounds"] > 0, "task"
    elif kept:
        on, rev_by = bool(kept.get("on")), kept.get("by")
    else:
        on, rev_by = rounds_cfg > 0, by_layer(s, space, "tasks", "review_rounds", rounds_cfg > 0, False)
    here = t.get("mode") != "worktree"
    add("Review", "off" if not on else "on", on, rev_by)
    # What it runs on: the given argv, else its last agent's, else what it would start with.
    argv = argv or (t["agents"][-1].get("argv") if t.get("agents") else None) or worker_argv(s, t, space)
    agent = agent_key(argv)
    if on:
        picks = reviewer_picks(s, t, space)
        rv = picks[0]
        rv_by = "task" if any(t.get(f) for f in ("reviewer", "reviewers", "reviewer_model", "reviewer_effort", "reviewer_speed",
                                                 "reviewer_compact")) else \
            by_layer(s, space, "reviewer", None, bool(cfg.get("reviewer")), False)
        for f in ("model", "effort"):
            if t.get(f"reviewer_{f}"):
                rv[f] = t[f"reviewer_{f}"]
        if t.get("reviewer_speed") in SPEEDS:
            rv["fast"] = SPEEDS[t["reviewer_speed"]]
        if compact_own(t.get("reviewer_compact")) is not None:
            rv["compact"] = compact_own(t["reviewer_compact"])
        other = {"claude": "codex", "codex": "claude"}.get(agent)
        want = rv.get("agent") or (other if other and shutil.which(other) else agent)
        who, said, chosen = want, "", bool(rv.get("agent"))
        if want == "codex" and want != agent and live:
            # #947: the periodic check can't read every answer (an unreadable auth file says an error, not "Not logged
            # in"), so a brief asks Codex now; anything but signed in would leave the reviewer on its sign-in screen
            ok, said = codex_login_now()
            if ok is False or (ok is None and cli_here(want) == "signed-out"):
                who, rv = agent, {}
        elif want != agent and cli_here(want) == "signed-out":
            who, rv = agent, {}
        # #1190: a Codex without --no-daemon exits at once: the worker's own CLI reviews, and the line says to update
        old = codex_too_old() if who == "codex" and agent != "codex" else None
        notice = ""
        if old:
            notice = not_applied(want, chosen, agent, "the Codex here is too old for Shepherdr and needs an update")
            who, rv = agent, {}
        speed = next((k for k, v in SPEEDS.items() if v == rv.get("fast")), None)
        text = who + (f", model {rv['model']}" if rv.get("model") else "") + (f", effort {rv['effort']}" if rv.get("effort") else "")
        if old:
            text += (f" (your own CLI: Codex here is too old for Shepherdr, {old} has no --no-daemon; the person updates "
                     f"it ({UPDATE_CODEX}), then asks for the review again)")
        elif who != want:
            reason = f"{CLI_NAMES.get(want, want)} sign-in could not be confirmed" if said else f"{CLI_NAMES.get(want, want)} isn't signed in here"
            notice = not_applied(want, chosen, who, f"Shepherdr couldn't confirm {CLI_NAMES.get(want, want)} sign-in here"
                                 if said else reason)
            text += (f" (your own CLI: {reason}"
                     + f"; the person runs `{LOGIN.get(want, want + ' login')}` on this machine, then asks for the review again)")
        elif chosen and who != agent and who in CLI_NAMES and not cli_path(who):
            # dmalis/shepherdr#601: the chosen reviewer CLI isn't installed here (as the sign-in check's "missing", looked
            # up now): no other CLI takes over, its review can't start, and the task says so before it tries
            notice = not_applied(want, chosen, None, f"{CLI_NAMES[who]} isn't installed here")
            text += (f" (not installed here: {CLI_NAMES[who]} can't start until the person installs it on this machine, "
                     "then asks for the review again)")
        elif not rv.get("agent"):
            text += " (the other CLI)" if who != agent else " (your own CLI: no other is installed)"
        folder = t.get("worktree") or getattr(s, "loc", {}).get("folder")
        if speed:
            text += f", {SPEED_NAMES[speed]}"
        cmd = reviewer_command(who, rv.get("model"), rv.get("effort"), folder, rv.get("fast"), rv.get("compact"),
                               review_sandbox.folder_of(s, t, folder))
        if cmd:
            text += f"; start it as `{cmd}`"
            # dmalis/shepherdr#215: hc wait alone ends on its startup idle, before the prompt it was started with, and on a
            # message to the worker while its reviewer still works (#257)
            from .launch import own_path
            from .wait_words import wait_line
            # #562: 90 s fits a CLI's 2-minute command limit, so the wait is never moved to the background and read early
            text += (f"; wait for it with {wait_line('<its name>', own_path())} (hc wait alone can "
                     "end at its startup, turn 0, or on a message to you)")
        add("Reviewer", text, {"agent": who, "model": rv.get("model"), "effort": rv.get("effort"), "command": cmd,
                              **({"speed": speed} if speed else {}),
                              **({"compact": compact_of(rv.get("compact"))} if compact_of(rv.get("compact")) and who in ("claude", "codex") else {})}, rv_by)
        if notice:
            lines[-1]["notice"] = notice
            if who == want:
                lines[-1]["cant_start"] = True   # #601: no other CLI took over: reviewer_ran drops it once this one ran
        if not live and t.get("brief_reviewer_fallback"):
            lines[-1] = t["brief_reviewer_fallback"]
        # Several reviewers (Settings' reviewer.agents, a task's reviewers): each other one on its own line, run in
        # parallel with the first; one whose CLI can't review here is left out, said in the first one's notice.
        shown = [lines[-1]["value"].get("agent")] if isinstance(lines[-1].get("value"), dict) else []
        for more in picks[1:]:
            a = more.get("agent")
            if a in shown:
                continue
            why = ("isn't installed here" if not shutil.which(a) else
                   "isn't signed in here" if (cli_here(a) == "signed-out" or (a == "codex" and live and codex_login_now()[0] is False)) else
                   "is too old here (no --no-daemon)" if a == "codex" and codex_too_old() else "")
            if why:
                first = next(x for x in lines if x["label"] == "Reviewer")
                first["notice"] = " ".join(filter(None, [first.get("notice"), f"{CLI_NAMES.get(a, a)} can't review because it {why}."]))
                continue
            sp = next((k for k, v in SPEEDS.items() if v == more.get("fast")), None)
            c = reviewer_command(a, more.get("model"), more.get("effort"), folder, more.get("fast"))
            words = a + (f", model {more['model']}" if more.get("model") else "") + (f", effort {more['effort']}" if more.get("effort") else "") + \
                (f", {SPEED_NAMES[sp]}" if sp else "") + f"; start it as `{c}`" + \
                "; it reviews in parallel with the Reviewer above, each round: a round passes only when every reviewer finds nothing at or above Must fix"
            add(f"Reviewer {len(shown) + 1}", words, {"agent": a, "model": more.get("model"), "effort": more.get("effort"), "command": c,
                                                   **({"speed": sp} if sp else {})}, rv_by)
            shown.append(a)
        must = sets.get("must_fix") or (k.get("must_fix") if k.get("must_fix") in LEVELS else "major")
        add("Must fix", MUST_WORDS[must], must, "task" if "must_fix" in sets else by_layer(s, space, "tasks", "must_fix", must, "major"))
        rounds = sets.get("review_rounds") or (kept_rounds or {}).get("rounds") or (rounds_cfg if rounds_cfg > 0 else ROUND_CAP)
        more = int(t.get("review_rounds_added") or 0)
        from .overrides import rounds_words   # dmalis/shepherdr#617: who added each
        add("Review rounds", f"at most {rounds + more}" + rounds_words(t), rounds + more,
            "task" if "review_rounds" in sets else kept_rounds.get("rounds_by") if kept_rounds else
            by_layer(s, space, "tasks", "review_rounds", rounds, ROUND_CAP))
        if kept_rounds:
            lines[-1]["kept"] = True   # #527: show says the number is its brief's
        if "review_rounds" in sets or kept_rounds:
            lines[-1]["usual"] = rounds_cfg if rounds_cfg > 0 else ROUND_CAP   # #602: what its repo's tasks get now, beside it
        from .review_records import final_line  # dmalis/shepherdr#5: one more round of the last fix, when asked for
        final = final_line(s, t, space)
        if final:
            add("Final check", *final)
    policy = merge_of(t, sets.get("merge") or k.get("merge"), brief=True)
    m_by = "task" if "merge" in sets else by_layer(s, space, "tasks", "merge", policy, MERGE_DEFAULT)
    if here:
        add("Merge", "nothing to merge: you work in the folder itself, and the person marks it as done", policy, m_by)
    else:
        add("Merge", MERGE_WORDS[policy], policy, m_by)
        from . import landing   # dmalis/shepherdr#730: what lands when review isn't green, and what waits for the person
        if landing.covers(t):
            for row in landing.lines(s, t, space):
                if row[0] != landing.NOT_GREEN_LABEL or any(x["label"] == "Review" and x["value"] for x in lines):
                    add(*row)
        if t.get("base_set"):
            add("Base", f"{t['base']}: your branch starts from it and merges into it", t["base"],
                "repo" if t.get("base_by") in ("space", "repo") else "task")
    proof = sets["proof"] == "on" if "proof" in sets else k.get("proof") is not False
    add("Proof", PROOF_WORDS["on" if proof else "off"], proof,
        "task" if "proof" in sets else by_layer(s, space, "tasks", "proof", proof, True))
    from .who_decides import LABEL as DECIDES, line as decides_line  # dmalis/shepherdr#551: the person or the Assistant
    add(DECIDES, *decides_line(s, t, space))
    from .vision import line as vision_line  # dmalis/shepherdr#581: its project vision file, when the plugin is on
    vision = vision_line(s, t, space, live)
    if vision:
        add(*vision)
        from .vision_hold import line as changes_line  # dmalis/shepherdr#616: whether a change to it waits for Accept
        changes = changes_line(s, t, space)
        if changes:
            add(*changes)
            if changes[3] == "task":   # nothing records who set a task's own, so show doesn't guess
                lines[-1]["said"] = "set for this task; who set it isn't recorded"
    from . import build_to_last, review_records  # dmalis/shepherdr#794: advice to build for the next change
    # a reviewer its worker starts itself (Herdr doesn't write its prompt) gets the reviewer's words from this line
    self_review = any(x["label"] == "Review" and x["value"] for x in lines) and not review_records.on(t)
    add(*build_to_last.line(s, t, space, self_review))
    model, effort = argv_model(argv)
    speed = argv_speed(agent, argv)
    # The launch command always spells out Standard. Say it in the brief when it was chosen in the task or Settings.
    named_speed = speed and (speed != "regular" or t.get("speed") in SPEEDS or (cfg.get("worker") or {}).get("fast") is False)
    extra = FLAGS.extra(agent, argv)
    compact = compact_words(argv_compact(argv))
    text = agent + (f", model {model}" if model else "") + (f", effort {effort}" if effort else "") + \
        (f", {SPEED_NAMES[speed]}" if named_speed else "") + \
        (f", compacts at {compact}" if compact else "") + \
        (f", extra flags {FLAGS.words(extra)}" if extra else "")
    own_flags = agent in (t.get("flags") or {}) if isinstance(t.get("flags"), dict) else False
    a_by = "task" if any(t.get(f) for f in ("agent", "model", "effort", "speed", "compact")) or own_flags else \
        by_layer(s, space, "worker", None, bool(cfg.get("worker")), False) or \
        (by_layer(s, space, "tasks", f"{agent}_flags", extra, []) if extra else None)
    add("Agent", text, {"agent": agent, "model": model, "effort": effort, "flags": extra,
                       **({"speed": speed} if speed else {}), **({"compact": argv_compact(argv)} if compact else {})}, a_by)
    # Suggested replies (SHEP-186): replies the person would likely send next, only when they save a step (dmalis/shepherdr#499:
    # one rule, reply_note.WHEN, the same line as the Assistant's)
    sug = (cfg.get("agents") or {}).get("suggestions") is not False
    add("Suggested replies", SETTINGS_ON if sug
        else "off (no suggested replies)", sug, by_layer(s, space, "agents", "suggestions", sug, True))
    return lines


def settings_block(s, t, space=None, argv=None, live=False, sources=False):
    """The Settings block a brief ends with. sources: every line says where it comes from, its default too (show)."""
    lines = task_settings(s, t, space, argv, live)
    if live:
        reviewer = next((x for x in lines if x["label"] == "Reviewer" and x.get("notice")), None)
        if reviewer:
            t["brief_reviewer_fallback"] = reviewer
        else:
            t.pop("brief_reviewer_fallback", None)
        # dmalis/shepherdr#601: the reviewer every round starts (review_records.brief_words kept it a moment ago, from the
        # last periodic check) is this brief's, checked now, so it and the notice name the same CLI
        row = next((x for x in lines if x["label"] == "Reviewer"), None)
        value = (row or {}).get("value") or {}
        if isinstance(t.get("review_reviewer"), dict) and value.get("command"):
            t["review_reviewer"] = {"agent": value.get("agent"), "command": value["command"]}
        if t.get("review_reviewers"):
            from .review_slots import restamp   # dmalis/shepherdr#730: several reviewers follow this check too
            restamp(t, lines)
    from .overrides import describe, FIELD_OF

    def by(x):
        said = x.get("said") or (SET_BY[x["by"]] if x["by"] else "Herdr's default")
        if not x.get("said") and x["by"] == "task" and x["label"] in FIELD_OF:
            # dmalis/shepherdr#617: who set it for this task, the person, Triage's rule or a legacy value (no words)
            field = FIELD_OF[x["label"]]
            if field == "review" and "review" not in (t.get("set") or {}):
                field = "review_rounds"
            said = describe(t, field) or said
        # dmalis/shepherdr#602: show puts the count its repo's tasks get now beside a task's own or kept one
        usual = f"; usually {x['usual']} here" if sources and x.get("usual") not in (None, x["value"]) else ""
        if sources and x.get("kept"):
            return f" (its brief's: {said} when it started{usual})"   # dmalis/shepherdr#527: kept while it runs
        return f" ({said}{usual})" if x["by"] or sources else ""
    rows = [f"- {x['label']}: {x['text']}" + by(x) for x in lines]
    # Codex's sandbox can't start here (SHEP-227, #998): the worker hears it in its brief and tells the person.
    word = sandbox_word(lines, argv or (t["agents"][-1].get("argv") if t.get("agents") else None) or worker_argv(s, t, space))
    if word:
        rows.append(f"- Sandbox: {word}")
    return "\n".join([SETTINGS_HEAD, *rows])


def sandbox_word(lines, argv):
    """The Settings block's Sandbox line when this task's worker or reviewer runs Codex in its
    sandbox and that sandbox can't start on this machine (sandbox.check), else None."""
    from . import sandbox
    rvs = [x["value"] for x in lines if x["label"].startswith("Reviewer") and isinstance(x.get("value"), dict)]
    if not (sandbox.sandboxed(argv) or any(rv.get("agent") == "codex" for rv in rvs)):
        return None
    broken = sandbox.check()
    return sandbox.notice(broken, short=True) if broken else None


def keep_review(s, t, space=None):
    """A fresh brief gives today's Review: kept on the task (brief_review), so its Settings block,
    ready and reviewed keep agreeing with that brief while it runs (#750)."""
    # dmalis/shepherdr#730: its first brief takes landing.py's policy; a task briefed before keeps its old path (Final
    # check, the Assistant's rounds, the risk line) until it finishes
    from . import landing
    landing.stamp(t, fresh="brief_review" not in t)
    if landing.new(t):
        landing.keep(s, t, space)
    t.pop("brief_review", None)
    rows = {x["label"]: x for x in task_settings(s, t, space)}
    rev, rounds = rows["Review"], rows.get("Review rounds")
    t["brief_review"] = {"on": bool(rev["value"]), "by": rev["by"]}
    if rounds:
        t["brief_review"].update(rounds=rounds["value"] - int(t.get("review_rounds_added") or 0), rounds_by=rounds["by"])
    # dmalis/shepherdr#5: its brief's Final check, kept too, off as well: turned on later, it is for tasks added later
    from .review_records import final_check
    on, by = final_check(s, t, space)
    t["brief_review"].update(final_check=on, **({"final_check_by": by} if on else {}))


def review_limits(s, t):
    """(review on, rounds allowed now): the Settings block's Review and Review rounds lines, with
    the rounds the assistant added (review-more)."""
    on, rounds = False, 0
    for x in task_settings(s, t):
        if x["label"] == "Review":
            on = x["value"]
        elif x["label"] == "Review rounds":
            rounds = x["value"]
    return on, rounds


def space_base(s, space=None):
    """The branch a space's new tasks branch from and merge into (Shepherdr settings > Tasks >
    Base branch, per space); "" when unset: the folder's current branch."""
    return str(settings_for(s, space)["tasks"].get("base") or "").strip()


# Shepherdr settings > Tasks > Branch names (tasks.branch, #570): a folder's new task branches.
# {slug}: its title's words (SHEP-322: the default, -2, -3 when taken); {n} its number and {key} its key still work
# for a pattern someone set before. Unset: this.
BRANCH_PATTERN = "task/{slug}"


def branch_pattern_problem(pattern):
    """Why a Branch names pattern can't be used, or None (core/settings.js branchPattern says the same)."""
    p = str(pattern or "").strip()
    if not p:
        return None
    if "{slug}" not in p and "{n}" not in p and "{key}" not in p:
        return "Put {slug} in it (the task's title), so each task's branch is its own."
    if re.search(r"\{(?!(?:n|key|slug)\})[^}]*\}", p):
        return "Only {n}, {key} and {slug} can be filled in."
    sample = p.replace("{n}", "4").replace("{key}", "ABC-4").replace("{slug}", "fix-login")
    if (sample.startswith("-") or sample.startswith("/") or sample.endswith("/") or sample.endswith(".") or sample.endswith(".lock")
            or re.search(r"[\s~^:?*\[\\]|\.\.|@\{|//|/\.", sample)):
        return "That isn't a name git allows for a branch."
    return None


def merge_policy(s, t):
    """How a ready task merges now: auto, checks or ask, from its own --set merge, else Settings'. dmalis/shepherdr#882:
    Your Assistant decides is read through its landing decision (landing.merge_now): checks once it said merge, else
    ask (it waits), so no reader takes it for a merge on its own. Its value as set: merge_value."""
    from .landing import merge_now
    return merge_now(s, t, merge_value(s, t))


def merge_value(s, t):
    """Task t's Merge as it goes by it: decides, auto, checks or ask (merge_of)."""
    return merge_of(t, merge_setting(s, t))


def merge_setting(s, t):
    """Task t's Merge value as set (its own --set merge, else Settings'), before merge_of reads it for t."""
    own = (t.get("set") or {}).get("merge")
    if not own and settings_unreadable():
        return "ask"   # the developer's own Merge can't be read: never a merge on Shepherdr's default
    p = own or settings_for(s, t.get("space"))["tasks"].get("merge")
    return p if p in MERGE_WORDS else MERGE_DEFAULT


# dmalis/shepherdr#882: how much each Merge value asks of the developer, least first. An agent may move a task's Merge
# to one that asks as much or more without their yes (overrides.stricter); one that asks less waits for it.
MERGE_ASKS = {"auto": 0, "checks": 1, "decides": 2, "ask": 3}


def merge_of(t, p, brief=False):
    """A Merge value as task t goes by it: one of MERGE_WORDS, else the default. dmalis/shepherdr#882: decides needs the
    landing policy (landing.py) to ask its Assistant, so a task outside it (started before it, landing.new) waits for
    the developer's Accept, as the default said then. brief: for its Settings block, where a task not briefed yet
    (landing.covers) takes the policy with its brief."""
    p = p if p in MERGE_WORDS else MERGE_DEFAULT
    if p == "decides":
        from .landing import covers, new
        if not (covers(t) if brief else new(t)):
            return "ask"
    return p

def agent_argv(key, argv_json=None):
    if argv_json:
        argv = json.loads(argv_json)
        if not isinstance(argv, list) or not argv:
            raise Fail("--argv must be a JSON list")
        argv = [str(x) for x in argv]
    else:
        require_task_cli(key)
        argv = list(AGENTS[key])
    # Codex runs its commands outside hc without --no-daemon.
    if agent_key(argv) == "codex" and "--no-daemon" not in argv:
        argv.append("--no-daemon")
    return argv


def agent_key(argv):
    return os.path.basename(argv[0])


def bare(i):
    """Ids as labels use them: "vm/sp12" -> "sp12"."""
    return i.split("/")[-1] if i else i


def machine_limits(machine=None):
    """A machine's start limits (Settings > Machines; HERD-40): Everywhere's ("everywhere" ->
    "machine"), then that machine's own ("machines" -> its key -> "machine"; "local" is this
    computer, and a file Herdr pushed to another machine names it in "here"). Each is a number,
    or null for off; one not set is Shepherdr's default (machine.HOLD)."""
    from .machine import hold_limits
    try:
        with open(SETTINGS) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    key = machine or d.get("here") or "local"
    out = dict((d.get("everywhere") or {}).get("machine") or {})
    out.update(((d.get("machines") or {}).get(key) or {}).get("machine") or {})
    return hold_limits(out)


def machine_option(name, default=None, machine=None):
    """One of a machine's own settings (Settings > Machines; HERD-61: low_priority, worker_memory):
    Everywhere's "machine" layer, then the machine's own; set in neither: default."""
    try:
        with open(SETTINGS) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        return default
    key = machine or d.get("here") or "local"
    out = default
    for layer in ((d.get("everywhere") or {}).get("machine") or {}, ((d.get("machines") or {}).get(key) or {}).get("machine") or {}):
        if name in layer:
            out = layer[name]
    return out


def machine_name():
    """This machine's name as Herdr's window knows it (a pushed settings file's "here"), else None."""
    try:
        with open(SETTINGS) as f:
            return json.load(f).get("here") or None
    except (OSError, ValueError, AttributeError):
        return None
