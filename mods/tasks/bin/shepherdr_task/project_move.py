"""A project moves between channels (dmalis/shepherdr#848, phase 2 part 2; docs/specs/channels.md, "Part 2: a
project moves").

`shepherdr-task move-project [<folder>] --to <stable|insiders>` says what the move would do; with `--go` (the
developer's yes, refused for an agent's terminal by caller.py) it moves: drain, then switch. Part 3 carries the
conversations kept as records (through outbox.carry_*, the store's one writer) and the artifacts (each index and every
version's files) with the rest. Its record is
`<repo>/.git/shepherdr-move.json`, written before each step, so a run after a crash at any step carries on from it;
back is the same move the other way. Only this module writes a project's channel line (channel.GIT_KEY), its hold
(HOLD) and the record: test/test_repo.py holds that.

Interface:
  plan(folder, to, sides=None) -> what the move carries and ends, and what refuses it (nothing written)
  move(folder, to, sides=None, wait=0, env=None, procs=None, live=None) -> {"state": "moved" | "draining", ...}
  side(name, home=None, env=None) -> one channel's places (task store, settings file, artifacts) and its core, read
                                     through layout.py, so both channels' come from one command
  Side(name, store, settings, core, artifacts=None), and the core port: terminals(), working(k), kill(address), doc(name) ->
  (value, version), set_doc(name, value, version) -> True | False (a conflict: read again). HcCore is the real one.

Each step is safe to run again: what it finds done it leaves as it is. A list moves whole under its own lock (the
same flock Stable's older code takes), so a task that started meanwhile sends the move back to drain.
"""

import errno
import hashlib
import json
import os
import shutil
import subprocess
import time

from . import caller as caller_mod, durable, layout, need_rows, outbox, settings_safe
from .base import Fail, now
from .channel import GIT_KEY, label
from .store import archive_file, folder_store_path, is_task_list, locate, lock_path, read_list, TaskState, write_list

RECORD = "shepherdr-move.json"        # in the repo's git dir: the move under way
LAST = "shepherdr-move.last.json"     # the last move done: channel.runs_here reads which channel it moved to
HOLD = "shepherdr.moving"             # git config --local: while set, neither channel starts work in the project
STEPS = ("hold", "drain", "agents", "lists", "settings", "needs", "conversations", "artifacts", "spaces", "switch")
DOC = "shepherdr"                     # herdr-core's shared document; its "spaces" are the app's spaces
HC_CONFLICT = "conflict"              # herdr-core's doc.set error kind: written since the version read
MOVED = ".moved"                     # under a task store: the lists a move took out, kept, never deleted
DRAIN_EVERY = 2                       # seconds between drain's looks while --wait lasts
SWITCHES = {"settlement": "the settings boundary (Settings › Plugins)"}
SPANS = ("A question this project's Assistant handed up also covers another project's questions: answer or withdraw it "
         "first, then move. Nothing was changed.")


class Refused(Fail):
    """The move can't start or go on: its words, and nothing was written by that run."""


def channels():
    return ("stable", *layout.CHANNELS)


# ---- the two channels' places -------------------------------------------------------------------------------------

class Side:
    """One channel's places: its name, task store folder, settings file, core port and artifacts folder (beside the
    task store unless named, as layout.py keeps them)."""

    def __init__(self, name, store, settings, core, artifacts=None):
        self.name, self.store, self.settings, self.core = name, store, settings, core
        self.artifacts = artifacts or os.path.join(os.path.dirname(store), "artifacts")


class HcCore:
    """The core port over hc, in one session (carry_over's calls, which reach a session from any terminal)."""

    def __init__(self, session):
        self.session = session

    def terminals(self):
        """Every live terminal with its record (hc ls, then hc get each). A list that can't be read stops the move:
        an empty answer would let it end nothing and move the spaces from under a running Assistant."""
        from .carry_over import hc_json_in
        rows = hc_json_in(self.session, "ls")
        if not isinstance(rows, dict) or not isinstance(rows.get("terminals"), list):
            raise Fail(f"couldn't read the terminals of session {self.session}: run the move again")
        out = []
        for k in rows["terminals"]:
            if k.get("state") == "live" and k.get("address"):
                d = hc_json_in(self.session, "get", k["address"])
                if not isinstance(d, dict):
                    raise Fail(f"couldn't read terminal {k['address']} in session {self.session}: run the move again")
                if d.get("state") == "live":
                    out.append(d)
        return out

    def working(self, k):
        """Not at rest: at work, waiting on the person or still starting (the one agent word, layer 6)."""
        return busy(k)

    def identity(self):
        """The id of the core that answers this session (its core.json), or None; a socket pinned for every session
        in herdr-core's config.toml would send both channels to one core, so it is refused."""
        from . import channel_core
        if channel_core.pinned():
            raise Refused("herdr-core's config.toml pins every session's socket: both channels would reach one core, "
                          "so no project can move. Nothing was changed.")
        return channel_core.core_id(self.session)

    def kill(self, address):
        from .carry_over import hc_in
        code, _, err = hc_in(self.session, "kill", address)
        if code != 0:
            raise Fail(f"couldn't end {address} in session {self.session}: {(err or '').strip()[-200:] or 'hc kill failed'}")

    def doc(self, name):
        from .carry_over import failed, rpc, why
        [got] = rpc(self.session, [("doc.get", {"name": name})])
        if failed(got):
            raise Fail(f"couldn't read the {name} document in session {self.session}: {why(got)}")
        return got.get("value"), got.get("version") or 0

    def set_doc(self, name, value, version):
        from .carry_over import failed, rpc, why
        [done] = rpc(self.session, [("doc.set", {"name": name, "value": value, "version": version})])
        if not failed(done):
            return True
        if ((done["error"].get("data") or {}).get("kind")) == HC_CONFLICT:
            return False
        raise Fail(f"couldn't write the {name} document in session {self.session}: {why(done)}")


def busy(k):
    """An agent not at rest by the one agent word (layer 6): working, asking or starting."""
    from .agent_word import agent_state, NOT_YET
    return agent_state(k).state in NOT_YET


def side(name, home=None, env=None):
    """The channel's places as its own commands resolve them (layout.Where with its root, or with none for Stable).
    A channel that isn't installed here (no root with its marker) is refused."""
    env = dict(os.environ if env is None else env)
    env.pop(layout.ROOT_VAR, None)
    if name != "stable":
        if name not in layout.CHANNELS:
            raise Refused(f"There is no channel {name!r}: {' or '.join(channels())}.")
        r = layout.channel_root(name, home)
        if layout.marker(r) != name:
            raise Refused(f"Shepherdr {label(name)} isn't installed on this machine, so no project can move to or from it.")
        env[layout.ROOT_VAR] = r
    w = layout.Where(home, env)
    return Side(name, w.path("tasks"), w.path("settings"), HcCore(layout.channel(env)["session"]), w.path("artifacts"))


# ---- the project and its record -------------------------------------------------------------------------------------

def _git(repo, *args):
    try:
        r = subprocess.run(["git", "-C", repo, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        raise Fail(f"git didn't run in {repo}: {e}")
    return r


def _config(repo, key):
    r = _git(repo, "config", "--local", "--get", key)
    return r.stdout.strip() if r.returncode == 0 else ""


def _set_config(repo, key, value):
    r = _git(repo, "config", "--local", key, value) if value else _git(repo, "config", "--local", "--unset-all", key)
    if r.returncode not in (0, 5):   # 5: --unset of a key that isn't there
        raise Fail(f"couldn't change {key} in {repo}: {r.stderr.strip()[-200:]}")


def project(folder):
    """(the repo's main folder, its git dir): a subfolder or worktree names its repo. A folder with no git is refused."""
    loc = locate(folder)
    if loc["kind"] != "repo":
        raise Refused(f"{loc['folder']} isn't a git repo: a project's channel is a line in its repo, so only a repo moves for now.")
    return loc["folder"], loc["common"]


def record(common):
    p = os.path.join(common, RECORD)
    try:
        with open(p) as f:
            d = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Refused(f"The move's record {p} can't be read ({e}); nothing was changed.")
    return d if isinstance(d, dict) else None


def _save(common, rec):
    durable.write_json(os.path.join(common, RECORD), rec, sync=True, indent=1)


def on(repo):
    """The channel a project runs on now: its line's, else Stable."""
    v = _config(repo, GIT_KEY)
    return v if v in layout.CHANNELS else "stable"


def moved_to(common):
    """The channel the project's last finished move took it to, or None."""
    try:
        with open(os.path.join(common, LAST)) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d.get("to") if isinstance(d, dict) else None


def holding(folder):
    """The channel a project is moving to while its hold is on, else None (channel.runs_here asks)."""
    v = _config(folder, HOLD) if folder and os.path.isdir(folder) else ""
    return v or None


# ---- what belongs to the project, in one channel -------------------------------------------------------------------

def _inside(path, top):
    p, t = os.path.realpath(path), os.path.realpath(top)
    return p == t or p.startswith(t.rstrip("/") + "/")


def lists_of(s, repo):
    """[(path, list)] of the project's task lists in a channel's store: the repo's and a subfolder project's, and one
    kept under the repo's id from before it was renamed or moved (the store finds a list by its project_id: SHEP-141)."""
    names = sorted(f for f in os.listdir(s.store) if f.endswith(".json")) if os.path.isdir(s.store) else []
    pid = _config(repo, "shepherdr.id")
    out = []
    for n in names:
        p = os.path.join(s.store, n)
        d = read_list(p)
        if is_task_list(d) and (_inside(d["folder"], repo) or (pid and d.get("project_id") == pid)):
            out.append((p, d))
    return out


def _ours(rec, name):
    """A file in the target's store this move wrote, or began to write (a crash between the copy and its record)."""
    return name in ((rec or {}).get("written") or {}) or name == (rec or {}).get("writing")


def kept_conversations(s, ids):
    """How many conversations of these spaces the channel's conversation store keeps (Messages kept as records),
    whatever its switch says now: the move carries them."""
    n = 0
    for i in ids:
        try:
            got = outbox.messages_of(f"space:{i}", limit=1, storage=outbox.DbFile(s.store))
        except Exception as e:   # a store that can't be read refuses the move rather than leaving its rows behind
            raise Refused(f"Shepherdr {label(s.name)}'s kept messages can't be read ({e}); nothing was changed.") from None
        n += len(got["conversations"]) + got["left_out"]
    return n


def artifact_lists_of(s, repo):
    """[(path, index)] of the project's artifact indexes in a channel's artifacts folder (shepherdr-artifact's, one per
    folder: a repo's is its main folder's). A folder under a dot folder of the home has a name that starts with a dot
    (".config-x.json"): an index is known by what it holds, never by its name."""
    names = sorted(f for f in os.listdir(s.artifacts) if f.endswith(".json")) if os.path.isdir(s.artifacts) else []
    out = []
    for n in names:
        p = os.path.join(s.artifacts, n)
        d = read_list(p)
        if isinstance(d, dict) and isinstance(d.get("artifacts"), list) and isinstance(d.get("folder"), str) \
                and _inside(d["folder"], repo):
            out.append((p, d))
    return out


def _art_ids(d):
    return [a["id"] for a in d.get("artifacts") or [] if isinstance(a, dict) and isinstance(a.get("id"), str)
            and a["id"] and "/" not in a["id"] and not a["id"].startswith(".")]


def _art_clash(src, dst, repo, rec):
    """The first artifact id the target keeps files for already that this move didn't carry, or None."""
    for _, d in artifact_lists_of(src, repo):
        for i in _art_ids(d):
            if os.path.lexists(os.path.join(dst.artifacts, "files", i)) and i not in ((rec or {}).get("artifacts") or []):
                return i
    return None


def _slug(path):
    return os.path.basename(path)[:-5]


def spaces_of(s, repo):
    """This machine's spaces on the project's folders, from the channel core's shared document."""
    value, _ = s.core.doc(DOC)
    spaces = (value or {}).get("spaces") if isinstance(value, dict) else None
    return [x for x in spaces or [] if isinstance(x, dict) and not x.get("machine") and x.get("id")
            and isinstance(x.get("folder"), str) and _inside(x["folder"], repo)]


def agents_of(s, slugs, space_ids):
    """The project's live agents in a channel's core, on this machine: its tasks' (by their list) and its spaces'
    Assistants."""
    out = []
    for k in s.core.terminals():
        if "/" in str(k.get("address") or ""):
            continue
        lb = k.get("labels") or {}
        task = str(lb.get("shepherdr.task") or "")
        space = lb.get("shepherdr.coordinator.space") or (lb.get("shepherdr.space") if lb.get("shepherdr.role") == "coordinator" else None)
        if (task and task.rpartition("#")[0] in slugs) or (not task and space in space_ids):
            out.append(k)
    return out


def who(k):
    lb = k.get("labels") or {}
    if lb.get("shepherdr.task"):
        role = lb.get("shepherdr.role") or "worker"
        return f"the {role} of task {lb['shepherdr.task']}"
    return f"the Assistant of space {lb.get('shepherdr.coordinator.space') or lb.get('shepherdr.space')}"


def settings_rows(d, repo, space_ids):
    """The project's own rows in a settings file: {"repos": {...}, "spaces": {...}}."""
    repos = d.get("repos") if isinstance(d.get("repos"), dict) else {}
    spaces = d.get("spaces") if isinstance(d.get("spaces"), dict) else {}
    return {"repos": {k: v for k, v in repos.items() if _inside(k, repo)},
            "spaces": {k: v for k, v in spaces.items() if k in space_ids}}


def _entries(rows):
    return [f"{sec}/{k}" for sec, part in rows.items() for k in part]


def needs_of(store, repo, slugs, space_ids):
    """The open Needs rows about the project, in a channel's store."""
    def ours(r):
        tasks = [r.get("task"), *(r.get("tasks") or [])]
        return (any(isinstance(t, str) and t.rpartition("#")[0] in slugs for t in tasks)
                or (isinstance(r.get("folder"), str) and _inside(r["folder"], repo)) or r.get("space") in space_ids)
    return [r for r in need_rows.open_needs(need_rows.NeedsFile(store)) if ours(r)]


def _switch_on(settings, name):
    try:
        d = settings_safe.read_strict(settings)
    except settings_safe.SettingsEmptied:
        return False
    e = d.get("everywhere") if isinstance(d.get("everywhere"), dict) else {}
    have, off = e.get("plugins_on"), e.get("plugins_off")
    return isinstance(have, list) and name in have and not (isinstance(off, list) and name in off)


def _read_settings(path):
    try:
        return settings_safe.read_strict(path)
    except settings_safe.SettingsEmptied as e:
        raise Refused(f"{e}") from None


def _sha(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


# ---- the plan ---------------------------------------------------------------------------------------------------------

def plan(folder, to, sides=None):
    """What moving the project at folder to channel `to` carries and ends, and the words that refuse it (or None).
    Reads only."""
    repo, common = project(folder)
    rec = record(common)
    out = {"project": repo, "to": to, "step": (rec or {}).get("step"), "refused": None}
    try:
        if to not in channels():
            raise Refused(f"There is no channel {to!r}: {' or '.join(channels())}.")
        if rec and rec.get("to") != to:
            raise Refused(f"A move of this project to Shepherdr {label(rec.get('to'))} is under way: finish it first "
                          f"(--to {rec.get('to')}).")
        src_name = rec["from"] if rec else on(repo)
        out["from"] = src_name
        if not rec and src_name == to:
            raise Refused(f"This project runs on Shepherdr {label(to)} already.")
        sides = sides or {}
        src = sides.get(src_name) or side(src_name)
        dst = sides.get(to) or side(to)
        for s in (src, dst):
            if _switch_on(s.settings, "settlement"):
                raise Refused(f"{SWITCHES['settlement']} is on in Shepherdr {label(s.name)}: a move across it comes in a later part.")
        a, b = src.core.identity(), dst.core.identity()
        if not a or not b or a == b:
            raise Refused(f"Shepherdr {label(src.name)}'s and Shepherdr {label(to)}'s cores can't be told apart "
                          f"({a or 'none answers'}, {b or 'none answers'}): each channel's core must be running, its own. "
                          "Nothing was changed.")
        lists = lists_of(src, repo)
        for p, _ in lists:
            there = os.path.join(dst.store, os.path.basename(p))
            if os.path.exists(there) and not _ours(rec, os.path.basename(p)):
                raise Refused(f"Shepherdr {label(to)} already keeps a task list at {there} that this move didn't write: "
                              "move it aside first.")
        slugs = (rec or {}).get("slugs") or [_slug(p) for p, _ in lists]
        spaces = spaces_of(src, repo)
        ids = sorted({*((rec or {}).get("spaces") or []), *(x["id"] for x in spaces)})
        spans = outbox.carry_out(ids, storage=outbox.DbFile(src.store))["spans"]
        if spans:
            raise Refused(SPANS)
        clash = _art_clash(src, dst, repo, rec)
        if clash:
            raise Refused(f"Shepherdr {label(to)} already keeps an artifact {clash} that this move didn't carry: "
                          "nothing was changed.")
        tasks = [t for _, d in lists for t in d.get("tasks") or [] if isinstance(t, dict)]
        agents = agents_of(src, slugs, ids)
        out.update(
            lists=[os.path.basename(p) for p, _ in lists], tasks=len(tasks),
            schedules=sum(len(d.get("automations") or []) for _, d in lists),
            questions=sum(1 for _, d in lists for a in d.get("person_asks") or [] if isinstance(a, dict) and not a.get("closed")),
            running=[f"{_slug(p)}#{t.get('id')}" for p, d in lists for t in d.get("tasks") or []
                     if isinstance(t, dict) and t.get("state") == str(TaskState.RUNNING)],
            settings=_entries(settings_rows(_read_settings(src.settings), repo, ids)),
            needs=len(needs_of(src.store, repo, slugs, ids)), spaces=[x.get("name") or x["id"] for x in spaces],
            conversations=kept_conversations(src, ids),
            artifacts=sum(len(_art_ids(d)) for _, d in artifact_lists_of(src, repo)),
            agents=[who(k) for k in agents], working=[who(k) for k in agents if src.core.working(k)])
    except Refused as e:
        out["refused"] = str(e)
    return out


def plan_words(p):
    if p["refused"]:
        return p["refused"]
    ago = f" (a move under way, at its {p['step']} step)" if p.get("step") else ""
    lines = [f"Moving {p['project']} from Shepherdr {label(p['from'])} to Shepherdr {label(p['to'])}{ago} carries:",
             f"- {p['tasks']} task(s) and {p['schedules']} schedule(s) in {len(p['lists'])} task list(s), "
             f"{p['questions']} open question(s)",
             f"- {len(p['settings'])} settings row(s), {p['needs']} open need(s), the space(s) {', '.join(p['spaces']) or 'none'}",
             f"- {p['conversations']} conversation(s) kept as records, {p['artifacts']} artifact(s) with every kept version"]
    if p["agents"]:
        lines.append(f"These end in Shepherdr {label(p['from'])}: " + "; ".join(p["agents"]) + ". In Shepherdr "
                     f"{label(p['to'])} a message in the space's chat starts a new Assistant, and a task's agent starts "
                     "again when you resume it; neither goes on with its own conversation yet (a later part).")
    if p["running"] or p["working"]:
        lines.append("It waits for these to finish first: " + "; ".join(p["running"] + p["working"]) + ".")
    lines.append("Nothing moved yet. To move it, run this again with --go from a terminal of your own.")
    return "\n".join(lines)


# ---- the move ---------------------------------------------------------------------------------------------------------

def move(folder, to, sides=None, wait=0, env=None, procs=None, live=None):
    """Moves the project at folder to channel `to`, or carries on with the move under way. The developer's yes: an
    agent's terminal is refused before anything is written. -> {"state": "moved"} or {"state": "draining", "waits"}."""
    why = caller_mod.agent_caller(env, procs, True if live is None else live)
    if why:
        raise Refused(f"Only the developer moves a project, from a terminal of their own outside Herdr: {why}. "
                      "Nothing was changed.")
    p = plan(folder, to, sides)
    if p["refused"]:
        raise Refused(p["refused"])
    repo, common = project(folder)
    sides = sides or {}
    src = sides.get(p["from"]) or side(p["from"])
    dst = sides.get(to) or side(to)
    rec = record(common)
    if not rec:
        lists = lists_of(src, repo)
        rec = {"from": src.name, "to": to, "project": repo, "started": now(), "step": STEPS[0], "done": [],
               "slugs": [_slug(q) for q, _ in lists], "spaces": [x["id"] for x in spaces_of(src, repo)], "written": {}}
        _save(common, rec)
    ctx = {"repo": repo, "common": common, "src": src, "dst": dst, "rec": rec, "wait": wait}
    while rec["step"] in STEPS:
        step = rec["step"]
        got = STEP_FNS[step](ctx)
        if got and got.get("state") == "draining":
            return got
        if got and got.get("again"):
            rec["step"] = got["again"]
            _save(common, rec)
            continue
        _after(step)
        rec["done"] = [*rec.get("done", []), step]
        at = STEPS.index(step) + 1
        rec["step"] = STEPS[at] if at < len(STEPS) else "finished"
        if rec["step"] == "finished":
            _finish(ctx)
        else:
            _save(common, rec)
    return {"state": "moved", "project": repo, "from": rec["from"], "to": to}


def _after(step):
    """Called once each step is done, before the record says so (a test stops the move here, as a crash would)."""


def _hold(ctx):
    _set_config(ctx["repo"], HOLD, ctx["rec"]["to"])


def _drain(ctx):
    src, rec, repo = ctx["src"], ctx["rec"], ctx["repo"]
    until = time.time() + max(0, ctx["wait"])
    while True:
        running = [f"{_slug(q)}#{t.get('id')}" for q, d in lists_of(src, repo) for t in d.get("tasks") or []
                   if isinstance(t, dict) and t.get("state") == str(TaskState.RUNNING)]
        at_work = [who(k) for k in agents_of(src, rec["slugs"], _space_ids(ctx)) if src.core.working(k)]
        if not running and not at_work:
            return None
        if time.time() >= until:
            return {"state": "draining", "waits": running + at_work, "project": repo, "to": rec["to"]}
        time.sleep(DRAIN_EVERY)


def _agents(ctx):
    src, rec = ctx["src"], ctx["rec"]
    ks = agents_of(src, rec["slugs"], _space_ids(ctx))
    if any(src.core.working(k) for k in ks):
        return {"again": "drain"}
    for k in ks:
        src.core.kill(k["address"])


def _lists(ctx):
    src, dst, rec, common = ctx["src"], ctx["dst"], ctx["rec"], ctx["common"]
    os.makedirs(dst.store, exist_ok=True)
    for p, _ in lists_of(src, ctx["repo"]):
        name = os.path.basename(p)
        with durable.Lock(lock_path(p)):
            d = read_list(p)
            if not is_task_list(d):
                continue   # set aside meanwhile
            if any(isinstance(t, dict) and t.get("state") == str(TaskState.RUNNING) for t in d.get("tasks") or []):
                return {"again": "drain"}   # Stable's older code started one: it doesn't read the hold
            there = os.path.join(dst.store, name)
            with durable.Lock(lock_path(there)):
                if os.path.exists(there) and not _ours(rec, name):
                    raise Refused(f"Shepherdr {label(dst.name)} already keeps a task list at {there} that this move "
                                  "didn't write: move it aside first. The move stays at its lists step.")
                rec["writing"] = name   # before the copy: a crash after it finds its own file, never a stranger's
                _save(common, rec)
                arch = archive_file(p, d)
                if arch and os.path.exists(arch):
                    _copy(arch, os.path.join(dst.store, os.path.basename(arch)))   # first: the list names it
                _copy(p, there)
                rec.setdefault("written", {})[name] = _sha(there)
                rec.pop("writing", None)
                _save(common, rec)
            _aside(src, p, arch)


def _copy(src, dst):
    """src's text as the whole of dst, the file and its folder synced on disk (durable.write). A task list and its
    archive are UTF-8 JSON, written by the store as such."""
    with open(src, encoding="utf-8", newline="") as f:
        text = f.read()
    durable.write(dst, text, sync=True, private=True, encoding="utf-8")


def _aside(s, path, arch):
    """The source's list (and its archive) moved to <store>/.moved/<when>/: kept, never deleted."""
    to = os.path.join(s.store, MOVED, str(now()))
    os.makedirs(to, exist_ok=True)
    if arch and os.path.exists(arch):
        durable.move(arch, os.path.join(to, os.path.basename(arch)))
    durable.move(path, os.path.join(to, os.path.basename(path)))
    durable.sync_dir(s.store)


class _Changed(Exception):
    """The source's rows changed between their copy and their removal: copied again."""


def _space_ids(ctx):
    """The project's spaces: those named when the move began and any made on its folders since (a space added while
    the move drained moves too). Kept in the record."""
    rec = ctx["rec"]
    ids = sorted({*rec["spaces"], *(x["id"] for x in spaces_of(ctx["src"], ctx["repo"]))})
    if ids != rec["spaces"]:
        rec["spaces"] = ids
        _save(ctx["common"], rec)
    return ids


def _settings(ctx, tries=5):
    src, dst, repo = ctx["src"], ctx["dst"], ctx["repo"]
    ids = _space_ids(ctx)
    for _ in range(tries):
        mine = settings_rows(_read_settings(src.settings), repo, ids)
        if not _entries(mine):
            return

        def put(now_d):
            out = dict(now_d)
            for sec, part in mine.items():
                if part:
                    out[sec] = {**(out.get(sec) if isinstance(out.get(sec), dict) else {}), **json.loads(json.dumps(part))}
            return out
        settings_safe.write_checked(dst.settings, put)

        def drop(now_d):
            # under the file's lock: rows changed since their copy (a setting saved meanwhile) are copied again first
            if settings_rows(now_d, repo, ids) != mine:
                raise _Changed()
            out = dict(now_d)
            for sec, part in mine.items():
                if isinstance(out.get(sec), dict):
                    out[sec] = {k: v for k, v in out[sec].items() if k not in part}
            return out
        try:
            settings_safe.write_checked(src.settings, drop, allow=tuple(_entries(mine)))
            return
        except _Changed:
            continue
    raise Fail("the project's settings kept changing while the move carried them: run the move again")


def _needs(ctx):
    src, dst, rec, repo = ctx["src"], ctx["dst"], ctx["rec"], ctx["repo"]
    there = need_rows.NeedsFile(dst.store)
    os.makedirs(dst.store, exist_ok=True)
    open_there = {r["id"] for r in need_rows.open_needs(there)}
    for r in needs_of(src.store, repo, rec["slugs"], rec["spaces"]):
        if r["id"] not in open_there:
            need_rows.raise_need({k: r[k] for k in ("id", "source", "why", "body", *need_rows.EXTRA) if k in r}, storage=there)
        need_rows.clear_need(r["id"], "moved-on", note=f"the project moved to Shepherdr {label(dst.name)}",
                             storage=need_rows.NeedsFile(src.store))


def _conversations(ctx, tries=5):
    """The spaces' conversations kept as records go to the target's store, then leave the source's (outbox.carry_*,
    one transaction each). A mark moved or a message recorded between the two is carried again first."""
    src, dst = ctx["src"], ctx["dst"]
    ids = _space_ids(ctx)
    for _ in range(tries):
        rows = outbox.carry_out(ids, storage=outbox.DbFile(src.store))
        if rows["spans"]:
            raise Refused(SPANS.replace("Nothing was changed.", "The move stays at its conversations step."))
        if not rows["ids"]:
            return
        outbox.carry_in(rows, storage=outbox.DbFile(dst.store))
        try:
            outbox.carry_drop(rows, storage=outbox.DbFile(src.store))
            return
        except outbox.Changed:
            continue
    raise Fail("the project's conversations kept changing while the move carried them: run the move again")


def _art_files(src, dst, whole=False, copied=lambda: None):
    """One artifact's kept versions (files/<id>) moved whole to the target's files: a rename, else (another disk) a
    copy put in place by a rename, recorded whole (copied()) before the source's is removed. whole: the record says the
    target's copy is whole already, so only the source's removal is left. Else what the target holds there is this
    move's own (checked and recorded before) and the source's is still whole: replaced by a new copy."""
    if not os.path.isdir(src):
        return   # moved already
    if whole:
        shutil.rmtree(src, ignore_errors=True)   # a removal cut short: the copy is whole and kept
        durable.sync_dir(os.path.dirname(src))
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.lexists(dst):
        shutil.rmtree(dst)
    try:
        os.rename(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        tmp = f"{dst}.moving"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp, symlinks=True)
        os.rename(tmp, dst)
        durable.sync_dir(os.path.dirname(dst))
        copied()
        shutil.rmtree(src)
    durable.sync_dir(os.path.dirname(dst))
    durable.sync_dir(os.path.dirname(src))


def _artifacts(ctx):
    """Each artifact index of the project goes to the target's artifacts folder, beside what the target keeps for the
    folder already (by id: never twice), with every version's files; under the index's own lock, the one
    shepherdr-artifact takes to publish. The source's index is then set aside under .moved/, kept."""
    src, dst, rec, common, repo = ctx["src"], ctx["dst"], ctx["rec"], ctx["common"], ctx["repo"]
    for p, _ in artifact_lists_of(src, repo):
        with durable.Lock(lock_path(p)):
            d = read_list(p)
            if not (isinstance(d, dict) and isinstance(d.get("artifacts"), list) and isinstance(d.get("folder"), str)):
                continue   # set aside meanwhile
            folder, ids = d["folder"], _art_ids(d)
            there = folder_store_path(folder, dst.artifacts)[1]
            with durable.Lock(lock_path(there)):
                mine = rec.get("artifacts") or []
                for i in ids:
                    if os.path.lexists(os.path.join(dst.artifacts, "files", i)) and i not in mine:
                        raise Refused(f"Shepherdr {label(dst.name)} already keeps an artifact {i} that this move didn't "
                                      "carry: the move stays at its artifacts step.")
                rec["artifacts"] = sorted({*mine, *ids})   # before any file moves: a crash after finds its own
                _save(common, rec)
                for i in ids:
                    _art_files(os.path.join(src.artifacts, "files", i), os.path.join(dst.artifacts, "files", i),
                               i in (rec.get("whole") or []), lambda i=i: _whole(ctx, i))
                have = read_list(there)
                have = have if isinstance(have, dict) and have.get("folder") == folder and isinstance(have.get("artifacts"), list) else {}
                carried = set(ids)
                arts = [*d["artifacts"], *(a for a in have.get("artifacts") or [] if not (isinstance(a, dict) and a.get("id") in carried))]
                arts.sort(key=lambda a: -(a.get("at") or 0) if isinstance(a, dict) and isinstance(a.get("at"), (int, float)) else 0)
                write_list(there, {**have, **{k: v for k, v in d.items() if k != "artifacts"},
                                   "slug": os.path.basename(there)[:-5], "artifacts": arts})
                durable.sync_dir(dst.artifacts)
            _aside_index(src, p)


def _whole(ctx, i):
    """Artifact i's copy on the target is whole: recorded before the source's files are removed."""
    rec = ctx["rec"]
    rec["whole"] = sorted({*(rec.get("whole") or []), i})
    _save(ctx["common"], rec)


def _aside_index(s, path):
    """The source's artifact index moved to <artifacts>/.moved/<when>/: kept, never deleted (its files moved on)."""
    to = os.path.join(s.artifacts, MOVED, str(now()))
    os.makedirs(to, exist_ok=True)
    durable.move(path, os.path.join(to, os.path.basename(path)))
    durable.sync_dir(s.artifacts)


def _edit_doc(core, fn, tries=5):
    """fn(the shared document's value) -> the new value, or None when nothing changes; written at the version read."""
    for _ in range(tries):
        value, version = core.doc(DOC)
        new = fn(value if isinstance(value, dict) else {})
        if new is None or core.set_doc(DOC, new, version):
            return
    raise Fail("the spaces list kept changing while the move wrote it: run the move again")


HISTORY = "chat.history"   # the shared document's {space id: the Assistant's conversation log}: the chat's reader


def _spaces(ctx):
    """The project's spaces and their chat history entries (the conversation log each space's chat reads) go to the
    target core's document, then leave the source's."""
    src, dst = ctx["src"], ctx["dst"]
    ids = set(_space_ids(ctx))
    value, _ = src.core.doc(DOC)
    value = value if isinstance(value, dict) else {}
    mine = [x for x in value.get("spaces") or [] if isinstance(x, dict) and not x.get("machine") and x.get("id") in ids]
    history = {k: v for k, v in (value.get(HISTORY) or {}).items() if k in ids} if isinstance(value.get(HISTORY), dict) else {}

    def add(v):
        have = {x.get("id") for x in v.get("spaces") or [] if isinstance(x, dict) and not x.get("machine")}
        new = [dict(x) for x in mine if x["id"] not in have]
        had = v.get(HISTORY) if isinstance(v.get(HISTORY), dict) else {}
        hist = {k: h for k, h in history.items() if had.get(k) != h}
        if not new and not hist:
            return None
        return {**v, "spaces": [*(v.get("spaces") or []), *new], **({HISTORY: {**had, **hist}} if hist else {})}

    def remove(v):
        keep = [x for x in v.get("spaces") or [] if not (isinstance(x, dict) and not x.get("machine") and x.get("id") in ids)]
        had = v.get(HISTORY) if isinstance(v.get(HISTORY), dict) else {}
        hist = {k: h for k, h in had.items() if k not in ids}
        if len(keep) == len(v.get("spaces") or []) and len(hist) == len(had):
            return None
        return {**v, "spaces": keep, **({HISTORY: hist} if HISTORY in v else {})}
    if mine or history:
        _edit_doc(dst.core, add)
    _edit_doc(src.core, remove)


def _switch(ctx):
    """The line names the target, once the target reads every list this move wrote as a task list (else the move
    stays here, held, and says which)."""
    rec, dst = ctx["rec"], ctx["dst"]
    unread = [n for n in (rec.get("written") or {}) if not is_task_list(read_list(os.path.join(dst.store, n)))]
    if unread:
        raise Fail(f"Shepherdr {label(dst.name)} can't read the task list(s) {', '.join(unread)} this move wrote: the "
                   "project stays held, its line unchanged; Stable's copies are kept under .moved/.")
    _set_config(ctx["repo"], GIT_KEY, "" if rec["to"] == "stable" else rec["to"])


def _finish(ctx):
    rec, common = ctx["rec"], ctx["common"]
    rec["finished"] = now()
    durable.write_json(os.path.join(common, LAST), rec, sync=True, indent=1)
    _set_config(ctx["repo"], HOLD, "")
    try:
        os.remove(os.path.join(common, RECORD))
    except FileNotFoundError:
        pass


STEP_FNS = {"hold": _hold, "drain": _drain, "agents": _agents, "lists": _lists, "settings": _settings,
            "needs": _needs, "conversations": _conversations, "artifacts": _artifacts, "spaces": _spaces,
            "switch": _switch}


# ---- the command --------------------------------------------------------------------------------------------------

def cmd_move_project(args):
    from .output import say
    folder = args.folder or os.getcwd()
    if not args.go:
        p = plan(folder, args.to)
        say(args, p, plan_words(p))
        if p["refused"]:
            raise SystemExit(1)
        return
    got = move(folder, args.to, wait=args.wait)
    if got["state"] == "draining":
        say(args, got, f"Draining: the move waits for {'; '.join(got['waits'])}. Nothing new starts in the project "
                       "meanwhile; run this again to go on.")
        raise SystemExit(3)
    say(args, got, f"Moved: {got['project']} runs on Shepherdr {label(got['to'])} now.")
