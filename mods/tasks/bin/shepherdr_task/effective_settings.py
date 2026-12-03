"""Effective settings' read side (layer 3c, docs/specs/layers/3c-effective-settings.md): the one declaration of every
setting (web/shared/settings-schema.json, copied into settings_schema_gen.py) and the one merge that says, for a subject,
each setting's value and where it comes from. shepherdr-task config and the service (config --table) read through it.

Interface:
  read(path=None) -> Read(d, state)            the file once; state "ok", "fresh", "lost" or "unreadable" (#711)
  effective(r, subject, key) -> Effective      value, source, kept_from (and fields, for an agent pick)
  table(r, subject) -> {key: Effective}        every declared key that applies to the subject
  page_table(r, subject) -> {key: dict}        the same, as the page may see it (no command, path or flag)
  round_cap() -> int                           the review round cap with no count set
Subjects: Everywhere(), Machine(name), Repo(folder, space=None), Space(id).
Sources: task, brief, project, space, legacy, machine, everywhere, default, and a preset's own ("prototype",
"live_product": layer 17a, with_presets); "unreadable" when the file can't be trusted. A value the declaration can't read counts as not set. kept_from is for a task's kept brief (layer 17)."""

import json
import os
import sys
from collections import namedtuple
from types import SimpleNamespace

from . import settings as S
from . import settings_safe
from .output import say
from .settings_schema_gen import DATA
from .store import open_store

ROWS = DATA["settings"]
_BY_KEY = {r["key"]: r for r in ROWS}
PICK_FIELDS = ("agent", "model", "effort", "fast", "perm", "compact")

Read = namedtuple("Read", "d state")
_Eff = namedtuple("Effective", "value source kept_from fields")


def Effective(value, source, kept_from=None, fields=None):
    return _Eff(value, source, kept_from, fields)


Everywhere = namedtuple("Everywhere", "")
Machine = namedtuple("Machine", "name")
Repo = namedtuple("Repo", "folder space", defaults=(None,))
Space = namedtuple("Space", "id")


def row(key):
    return _BY_KEY.get(key)


def round_cap():
    return S.ROUND_CAP


def words(key, value):
    """The words a value shows as on its control (its declared values, then older ones)."""
    r = row(key) or {}
    for v, w in (r.get("values") or []) + (r.get("older") or []):
        if v == value:
            return w
    return None


# ---- the file ------------------------------------------------------------------------------------------------------

def _kept_copy(path):
    try:
        with open(f"{path}.1") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if settings_safe.holds(d) else None


def _confirmed(path, text):
    try:
        with open(f"{path}.sum") as f:
            return f.read().strip() == settings_safe.checksum(text)
    except OSError:
        return False


def read(path=None):
    """The settings file as one read captured it, and whether it can be trusted (#711): "fresh" (none, nothing kept:
    a first run, defaults), "ok", "lost" (missing, emptied or wiped while its kept copy holds settings and no checked
    write left it so: the settings keeper's window) or "unreadable" (not JSON, or not an object)."""
    path = path or S.SETTINGS
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        return Read({}, "lost" if _kept_copy(path) else "fresh")
    except OSError:
        return Read({}, "unreadable")
    try:
        d = json.loads(text)
    except ValueError:
        return Read({}, "unreadable")
    if not isinstance(d, dict):
        return Read({}, "unreadable")
    kept = _kept_copy(path)
    if kept is not None and settings_safe.wiped(kept, d) and not _confirmed(path, text):
        return Read({}, "lost")
    return Read(d, "ok")


def trusted(r):
    return r.state in ("ok", "fresh")


def seen_by(d, machine):
    """The settings file d as `machine` gets its copy (service/settings.ts pushBody, which sends it): Everywhere, its own
    machine block, its spaces and repos by their names there, and "here" naming it. So the serving machine reads a
    repo on another machine as that machine reads it."""
    def theirs(sec, sep):
        got = _obj(d.get(sec))
        return {k[len(machine) + 1:]: v for k, v in got.items() if k.startswith(f"{machine}{sep}")}
    out = {"version": 1, "here": machine, "everywhere": _obj(d.get("everywhere")), "spaces": theirs("spaces", "/"),
           "repos": theirs("repos", ":")}
    mine = _obj(d.get("machines")).get(machine)
    out["machines"] = {machine: mine} if mine else {}
    return out


# ---- the merge -----------------------------------------------------------------------------------------------------

def _valid(r, v):
    t = r["type"]
    if t == "choice":
        return v in [x[0] for x in (r.get("values") or []) + (r.get("older") or [])]
    if t == "bool":
        return isinstance(v, bool)
    if t == "int":
        return isinstance(v, int) and not isinstance(v, bool) and v >= 0
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if t == "minutes":
        return (isinstance(v, int) and not isinstance(v, bool) and v >= 0) or (isinstance(v, str) and v.strip().lower() in ("now", "right away"))
    if t == "text":
        return isinstance(v, str)
    if t == "path":
        return isinstance(v, str) or v is False
    if t in ("list", "cli_list"):
        return isinstance(v, list)
    if t == "pick":
        return isinstance(v, dict)
    return v is not None


def _obj(v):
    return v if isinstance(v, dict) else {}


# ---- presets (layer 17a, docs/specs/layers/17a-presets.md) -------------------------------------------------------------
# A scope's preset fills each key it names that the same scope doesn't set: its layer goes just below that scope's own,
# only where the scope sets one (Everywhere's, a repo's). Shepherdr's own defaults are Prototype's values (the developer,
# 2026-12-03: "each new project is mvp class"), so a value nobody set is the declaration's default, Prototype's.

PRESETS = {p["id"]: p for p in DATA["presets"]["sets"]}
DEFAULT_PRESET = DATA["presets"]["default"]
PROJECT_SOURCES = ("project", "repo")   # the repo's own layer, by the names its callers give it
# Approval gates (Merge, Changes to the vision file, Ban risk): an explicit value at any scope wins over any preset, so
# a preset never loosens a gate someone set (review round 1; the Assistant decided). Turned down: a preset's gate at its
# scope's place, which let a repo's Prototype override Everywhere's explicit Wait for my Accept.
GATES = tuple(DATA["presets"]["gates"])


def preset_of(layer):
    """The preset a layer sets itself, or None (none, or one the declaration doesn't know)."""
    v = _get(_obj(layer), "tasks.preset")
    return v if isinstance(v, str) and v in PRESETS else None


def everywhere_preset(d):
    return preset_of(_obj(d).get("everywhere"))


def preset_layer(name, gates=None):
    """A preset's values as a settings layer ({"tasks": {...}}); gates: True only its approval gates, False all but
    them, None all."""
    out = {}
    for key, v in PRESETS[name]["values"].items():
        if gates is not None and (key in GATES) != gates:
            continue
        section, _, field = key.partition(".")
        out.setdefault(section, {})[field] = v
    return out


def with_presets(d, layers):
    """`layers` ((source, layer), least specific first) with the presets that apply put in: Everywhere's just below
    Everywhere's own, a repo's just below the repo's own; each named by its preset ("prototype", "live_product"). The
    approval gates (GATES) of the most specific preset go below every layer: any explicit value wins over them."""
    out, gate = [], None
    for src, layer in layers:
        name = everywhere_preset(d) if src == "everywhere" else preset_of(layer) if src in PROJECT_SOURCES else None
        if name:
            out.append((name, preset_layer(name, gates=False)))
            gate = name
        out.append((src, layer))
    return [(gate, preset_layer(gate, gates=True))] + out if gate else out


def _layers(d, subject, section):
    """(source, layer) least specific first, for a key in `section`, the presets that apply among them."""
    ev = _obj(d.get("everywhere"))
    machines = _obj(d.get("machines"))
    if isinstance(subject, Everywhere):
        return with_presets(d, [("everywhere", ev)])
    if isinstance(subject, Machine):
        return [("everywhere", ev), ("machine", _obj(machines.get(subject.name)))]
    legacy = _obj(machines.get(d.get("here") or S.LOCAL_MACHINE))
    if isinstance(subject, Space):
        own = {k: v for k, v in _obj(_obj(d.get("spaces")).get(S.bare(subject.id))).items() if k not in S.REPO_SECTIONS}
        return [("everywhere", ev), ("legacy", legacy), ("space", own)]
    if section in S.REPO_SECTIONS:
        return with_presets(d, [("everywhere", ev), ("legacy", legacy), ("project", S.repo_own(d, subject.folder, subject.space))])
    return [("everywhere", ev), ("legacy", legacy), ("space", S.space_own(d, subject.folder, subject.space))]


def _get(layer, key):
    section, _, name = key.partition(".")
    v = layer.get(section)
    return (v.get(name) if isinstance(v, dict) else None) if name else v


def effective(r, subject, key):
    """key's value for subject, and its source. Null inherits; false, 0, "" and [] are values."""
    rw = row(key)
    if rw is None:
        raise KeyError(f"{key} is not a declared setting (web/shared/settings-schema.json)")
    if not trusted(r):
        return Effective(None, "unreadable")
    layers = _layers(r.d, subject, key.partition(".")[0])
    if rw["type"] == "pick":
        value, fields, source = {}, {}, "default"
        for src, layer in layers:
            v = _get(layer, key)
            if not isinstance(v, dict):
                continue
            got = {k: x for k, x in v.items() if x is not None}
            if got:
                value.update(got)
                fields.update({k: src for k in got})
                source = src
        return Effective(value or rw["default"], source, None, fields or None)
    value, source = rw["default"], "default"
    for src, layer in layers:
        v = _get(layer, key)
        if v is not None and _valid(rw, v):
            value, source = v, src
    return Effective(value, source)


# the scopes a subject's table shows: a repo's What applies here has its own keys and its spaces'
_SHOWN = {Everywhere: {"everywhere"}, Machine: {"machine"}, Space: {"space"}, Repo: {"repo", "space"}}


def _applies(rw, subject):
    if rw.get("retired") or rw.get("reader"):
        return False
    return bool(set(rw["scopes"]) & _SHOWN[type(subject)])


def table(r, subject):
    """Every declared key that applies to subject, with its value and source."""
    return {rw["key"]: effective(r, subject, rw["key"]) for rw in ROWS if _applies(rw, subject)}


def _page(rw, e):
    shown = rw.get("shown", "value")
    out = {"value": e.value, "source": e.source, "kept_from": e.kept_from}
    if shown == "set":
        out.update(value=bool(e.value) if e.value is not None else None, shown="set")
    elif shown == "pick" and isinstance(e.value, dict):
        out["value"] = {**{k: e.value[k] for k in PICK_FIELDS if k in e.value}, **({"command": True} if e.value.get("argv") else {})}
        out["fields"] = {k: s for k, s in (e.fields or {}).items() if k in PICK_FIELDS or k == "argv"}
    return out


def page_table(r, subject):
    """table() as a page or an agent's JSON may see it: a value that can hold a command, a path or a credential only as
    set or not, an agent pick without its command."""
    return {k: _page(row(k), e) for k, e in table(r, subject).items()}


# ---- config --------------------------------------------------------------------------------------------------------

UNREADABLE_LINE = "The settings file couldn't be read: these are Shepherdr's defaults, not yours."


def config_out(s, r, prefix_ignored=False):
    """config's JSON and text from one read: its old fields as they were (settings_for and setting_sources on the same
    captured file), effective and file beside them."""
    if isinstance(s, str):
        s = SimpleNamespace(loc={"folder": s, "kind": "repo"})
    d = r.d
    out = {"folder": s.loc["folder"], "settings": S.settings_for(s, d=d), "from": S.setting_sources(s, d=d),
           "worktrees": S.worktrees_on(s, d=d), "file": r.state,
           "effective": page_table(r, Repo(s.loc["folder"]))}
    where = "a worktree each" if out["worktrees"] else "in the folder itself"
    # SHEP-335: what this repo's tasks get, and where each comes from (Everywhere, this repo, or Herdr's default)
    shown = [f"  {k}: {json.dumps(out['settings'][k.split('.')[0]].get(k.split('.')[1]) if '.' in k else out['settings'][k])} ({v})"
             for k, v in out["from"].items() if k.split(".")[0] in ("tasks", "worker", "reviewer")]
    head = f"{out['folder']}: tasks work {where}." + (" Tasks are named by their titles now: --prefix changes nothing."
                                                       if prefix_ignored else "")
    lines = [head, *([UNREADABLE_LINE] if not trusted(r) else []), "Settings for its tasks (a task's own --set wins):", *shown]
    return out, "\n".join(lines)


def cmd_config(args):
    if getattr(args, "table", False):
        return table_answer(args)
    # SHEP-322: tasks are named by their titles; a task's key is shepherdr-task's own, so --prefix (an older Assistant's
    # habit) changes nothing.
    ignored = getattr(args, "prefix", None) is not None
    with open_store(args) as s:
        out, text = config_out(s, read(), ignored)
    if ignored:
        out["prefix_ignored"] = True
    say(args, out, text)


def answer(r, request):
    """The service's read (config --table): Everywhere's, each space's and each repo's tables, as the page may see them.
    request: {"repos": [{"key", "spaces"}], "spaces": [ids]}."""
    if not trusted(r):
        return {"file": r.state}
    repos = {}
    for rp in request.get("repos") or []:
        key = rp.get("key")
        spaces = rp.get("spaces") or [None]
        repos[key] = page_table(r, Repo(key, spaces[0]))
    return {"file": r.state, "all": page_table(r, Everywhere()),
            "spaces": {i: page_table(r, Space(i)) for i in request.get("spaces") or []}, "repos": repos}


def table_answer(args):
    """config --table: one request as JSON on stdin, one answer as JSON on stdout (the service's reader)."""
    try:
        request = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        request = {}
    sys.stdout.write(json.dumps(answer(read(), request if isinstance(request, dict) else {})) + "\n")
