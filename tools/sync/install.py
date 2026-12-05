"""Install, health and rollback (docs/specs/sync-pipeline.md, "Install and rollback").

- `baseline`: reads what is installed (`installed.json`, the install folder's HEAD and its VERSION) and proves it
  matches the state's baseline; `--capture` writes it the first time.
- `install`: the checks before anything moves, the before-pictures for health, the run's own sync hold, then the
  install folder moved to the candidate and the update asked for (`shepherdr-task update-shepherdr`, with the hold
  patch's variable), its outcome read from its JSON state, never from an exit code.
- `health`: every line must hold, `shepherdr doctor` last. A pass makes the candidate the baseline.
- `rollback`: the install step aimed at the baseline, with its own checks first, then health against the baseline.
  Only that health passing is "rolled back"; anything else is "broken".

The phase is written before each step acts, so a call that dies is resumed by the next one, never repeated blindly.
The installer's output and its log stay private: only fixed words from the state's fields leave here.

`live` is the real home (no `--root`): the Assistants, the scheduler and the installed CLI on the runner's PATH are
read only there. A scratch root (the rehearsal, tests) has none of them."""
import hashlib
import json
import os
import calendar
import re
import shutil
import subprocess
import sys
import tempfile
import time

from . import channel, down, gate, names, patches, release, state
from .health import Check, Pending, Result, health as run_checks
from .release import git, is_ancestor, rev, tree
from .state import Refused

SHARE = os.path.join(".local", "share", "shepherdr")
RECORD = os.path.join(SHARE, "installed.json")
HOOK_FILES = (".claude/settings.json", ".codex/hooks.json")
HOOK_NAMES = {".claude/settings.json": "Claude Code's settings", ".codex/hooks.json": "Codex's hooks file"}
HOLD_PATCH_TEST = "test_hold_patch.py"          # the hold patch's test, named in its patch list file (build task 5)
# The run's own sync hold (Narrow exceptions, "Propagation to other machines"): no "install at <stamp>:", so
# shepherdr-task's base.sync_held never clears it; only `shepherdr doctor` without HOLD_VAR lets go of it.
HOLD_LINE = "held by the fork's sync until its health check passes: run shepherdr doctor"
HOLD_VAR = "SHEPHERDR_KEEP_SYNC_HOLD"            # on the update only: the hold patch keeps the installer off the hold
PIPELINE_CODE = ("tools", "tools/sync")        # what a rehearsal covers
UNKNOWN_AFTER_S = 40 * 60                         # an update still running this long after it began: unknown
LATE = (f"it may not have been asked for, and its state can't be read {UNKNOWN_AFTER_S // 60} minutes after "
        "it was recorded; nothing was asked again")     # an unmarked ask past its time (never_sent, #739 review)
# The rehearsal's test flag (tools/rehearse, its forced failure): health on a candidate fails before its doctor, so
# the rollback runs. Only on a scratch root: the real home never reads it.
FORCE_HEALTH_FAIL = "FORK_SYNC_FORCE_HEALTH_FAIL"
BUILT = ("web/dist/",)                            # installed files built, not tracked: health line 2 skips them
VERSION_LINE = re.compile(r'^VERSION = "([^"]+)"', re.M)


def update_poll_s():
    return float(os.environ.get("FORK_SYNC_UPDATE_POLL_S", "10"))


def health_wait_s():
    """How long health waits for the Assistants, and for a scheduler that isn't running to come back."""
    return float(os.environ.get("FORK_SYNC_HEALTH_WAIT_S", "30"))


def scheduler_wait_s():
    """The scheduler line's ceiling while the scheduler runs: it re-execs only between its rounds (after a round and
    its 15 s nap), and a round that starts and checks tasks can outlast 30 s by minutes."""
    return float(os.environ.get("FORK_SYNC_SCHEDULER_WAIT_S", str(5 * 60)))


clock = time.monotonic                            # the waits' clock (the tests' fake time moves it)


# --- where things are ---

class Site:
    """The paths one call works with: the home (or scratch root), Shepherdr's own folder, the install folder. A
    channel's (p.channel): its root's current release, record and candidate checkout (channel.py)."""

    def __init__(self, p, cfg, live):
        self.p, self.cfg, self.live = p, cfg, live
        self.channel = p.channel
        self.home = os.path.realpath(p.home)
        self.share = os.path.join(self.home, SHARE)
        self.record = os.path.join(self.home, RECORD)
        self.folder = os.path.realpath(os.path.expanduser(cfg["install_folder"]))
        if self.channel:
            self.share, self.record, self.folder = channel.places(p)
        self.tasks_bin = os.path.join(self.share, "mods", "tasks", "bin")


def site(p, live, hostname=None):
    cfg = state.config(p)
    state.check_machine(cfg, hostname)
    return Site(p, cfg, live)


def run(argv, env=None, timeout=120, cwd=None):
    """(exit code, stdout, stderr); never raises for the program's own failures."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, "", type(e).__name__
    return r.returncode, r.stdout, r.stderr


def json_line(out):
    """The last line of a program's output that is JSON, or None."""
    for line in reversed((out or "").strip().splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return None


def record(s):
    """installed.json, or None when it isn't there or can't be read."""
    try:
        with open(s.record, encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def record_hash(s):
    """installed.json's bytes, hashed: the install's before-picture of it (an update rewrites it), or None."""
    try:
        with open(s.record, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def version_at(repo, sha):
    """The VERSION in bin/shepherdr at that commit, or None."""
    ok, text, _ = git(repo, "show", f"{sha}:bin/shepherdr")
    m = VERSION_LINE.search(text) if ok else None
    return m.group(1) if m else None


def same_path(a, b):
    return bool(a and b) and os.path.realpath(os.path.expanduser(str(a))) == os.path.realpath(os.path.expanduser(str(b)))


def folder_head(s):
    """(HEAD's SHA, its branch or None, clean) of the install folder."""
    head = rev(s.folder, "HEAD")
    ok, branch, _ = git(s.folder, "symbolic-ref", "--quiet", "--short", "HEAD")
    ok2, porcelain, _ = git(s.folder, "status", "--porcelain")
    return head, (branch if ok else None), (ok2 and not porcelain)


def stamp_epoch(at):
    """installed.json's `at` (the installer's local time, %Y%m%d-%H%M%S, maybe with -n) as seconds, or None."""
    m = re.match(r"^(\d{8}-\d{6})", str(at or ""))
    if not m:
        return None
    try:
        return time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S"))
    except (ValueError, OverflowError):
        return None


# --- the installed shepherdr-task, asked for what only it knows ---

PROBE = r'''
import importlib, json, os, sys
sys.path.insert(0, sys.argv[1])
pkg = sys.argv.pop(3)  # the installed copy's package: shepherdr_task, or an older install's (names.py)
mod = lambda name: importlib.import_module(pkg + "." + name)
if sys.argv[2] == "path":
    self_update = mod("self_update")
    print(json.dumps({"path": self_update.clean_env(dict(os.environ)).get("PATH", "")}))
elif sys.argv[2] == "holds":
    layout = mod("layout")
    home = sys.argv[3]
    w = layout.Where(home=home, env=None if sys.argv[4] == "live" else {})
    print(json.dumps({"paths": [os.path.join(home, ".herdr", "sync-hold"), os.path.join(w.roots["state"], "sync-hold")]}))
elif sys.argv[2] == "service":
    layout = mod("layout")
    w = layout.Where(home=sys.argv[3], env=None if sys.argv[4] == "live" else {})
    print(json.dumps({"dir": w.path("service")}))
elif sys.argv[2] == "triage":
    store, triage = mod("store"), mod("triage")
    out = {}
    for f in sys.argv[3:]:
        if triage.plugin_off(triage.PLUGIN):
            out[f] = True
            continue
        try:
            d = store.read_list(store.store_path(store.locate(f)["folder"])[1])
        except Exception:
            d = None
        a = next((a for a in (d or {}).get("automations") or [] if isinstance(a, dict) and isinstance(a.get("triage"), dict)), None) if isinstance(d, dict) else None
        out[f] = None if a is None else bool(triage.paused(a))  # its schedule unreadable or gone: unknown
    print(json.dumps({"paused": out}))
else:
    base, scheduler = mod("base"), mod("scheduler")
    print(json.dumps({"hash": scheduler.script_hash(), "store": base.STORE, "entry": base.ENTRY}))
'''

MERGED_PR = re.compile(r"(?:\(#(\d+)\)\s*$|^Merge pull request #(\d+)\b)")


def triage_hold(s, repo, base, sha, links_path=None):
    """dmalis/shepherdr#235 (docs/specs/issue-loop.md, "Guards"): while Triage is paused, the install holds any Triage
    fix merged between the installed build and the candidate (blocker `triage-paused`). Triage's record unreadable, or
    the pause unreadable: it holds too. The record is the installed shepherdr-task's (its store); a fix is seen by its
    squash or merge commit's subject (Shepherdr merges a fix by squash where the repo allows it)."""
    from . import issues
    path = links_path
    if not path:
        store = (probe(s, "store") or {}).get("store")  # the installed shepherdr-task's store (triage.RECORD's folder)
        if not isinstance(store, str) or not store:
            raise Refused("the installed shepherdr-task can't say where its tasks are kept (Triage's record)",
                          outcome="held", kind="install", gate="triage", blocker="triage-paused")
        path = os.path.join(store, issues.TRIAGE_FILE)
    links = issues.triage_links(path)
    if links is None:
        raise Refused("Triage's record can't be read: whether a Triage fix is in this install can't be told",
                      outcome="held", kind="install", gate="triage", blocker="triage-paused")
    if not links or not base:
        return
    ok, out, _ = git(repo, "log", "--format=%s", f"{base}..{sha}")
    if not ok:
        raise Refused(f"the commits between {base[:12]} and {sha[:12]} can't be read", outcome="held", kind="install",
                      gate="triage", blocker="triage-paused")
    merged = {int(a or b) for m in (MERGED_PR.search(l) for l in out.splitlines()) if m for a, b in [m.groups()]}
    fixes = sorted(pr for pr in links.values() if pr in merged)
    if not fixes:
        return
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    folders = sorted({str(v.get("folder")) for v in (data.get("fixes") or {}).values()
                      if isinstance(v, dict) and v.get("folder") and v.get("pr") in fixes})
    v = probe(s, "triage", *folders) if folders else None
    paused = (v or {}).get("paused")
    if not isinstance(paused, dict) or any(paused.get(f) is not False for f in folders):
        raise Refused("Triage is paused, and this install brings its fix" + ("es " if len(fixes) > 1 else " ") +
                      ", ".join(f"#{p}" for p in fixes) + ": it waits for Resume", outcome="held", kind="install",
                      gate="triage", blocker="triage-paused", prs=fixes)


def installed_names(s):
    """(entry, package) of the installed copy's task CLI: the name its build's tree has (installed.json's build, in the
    install folder's history). A rollback across upstream's rename leaves the other name's files beside the ones in
    use, so the folders alone can't tell; without a readable build, names.py's guess from them."""
    try:
        with open(s.record, encoding="utf-8") as f:
            build = json.load(f).get("build")
    except (OSError, ValueError, AttributeError):
        build = None
    if isinstance(build, str) and build:
        has = {n: git(s.folder, "cat-file", "-e", f"{build}:mods/tasks/bin/{n}_task")[0] for n in (names.NEW, names.OLD)}
        if has[names.NEW] != has[names.OLD]:
            n = names.NEW if has[names.NEW] else names.OLD
            return os.path.join(s.tasks_bin, f"{n}-task"), f"{n}_task"
    return names.task_entry(s.tasks_bin), names.package(s.tasks_bin)


def probe(s, what, *args, timeout=60):
    code, out, _ = run([sys.executable, "-c", PROBE, s.tasks_bin, what, installed_names(s)[1], *args],
                       timeout=timeout)
    v = json_line(out) if code == 0 else None
    return v if isinstance(v, dict) else None


def installed_cli(s):
    """Where `shepherdr` resolves for the runner, or a Refused. Live: on the run's PATH with the guard's folder taken
    out by the installed shepherdr-task's own self_update.clean_env (the run's own PATH finds the guard's first). A
    scratch root: its own .local/bin/shepherdr."""
    if s.live:
        v = probe(s, "path")
        if not v:
            raise Refused("the installed shepherdr-task can't say the runner's PATH", outcome="held", kind="install",
                          gate="cli")
        found = shutil.which("shepherdr", path=v["path"])
    else:
        found = os.path.join(s.home, ".local", "bin", "shepherdr")
    real = os.path.realpath(found) if found and os.path.exists(found) else None
    if not real or not real.startswith(os.path.join(s.share, "bin") + os.sep):
        raise Refused("the shepherdr the update would run isn't the installed one under "
                      f"{s.p.show(os.path.join(s.share, 'bin'))}", outcome="held", kind="install", gate="cli")
    return real


def recorded_source(s):
    """installed.json's source is the config's install folder and its root is the home: `shepherdr update` installs
    from exactly that folder (cmd_install, hand_over)."""
    rec = record(s)
    if rec is None:
        raise Refused(f"{s.p.show(s.record)} can't be read", outcome="held", kind="install", gate="source")
    if not same_path(rec.get("source"), s.folder):
        raise Refused("Shepherdr was last installed from another folder than the config's install folder",
                      outcome="held", kind="install", gate="source")
    if not same_path(rec.get("root"), s.home):
        raise Refused("Shepherdr was last installed under another root than this home", outcome="held",
                      kind="install", gate="source")
    return rec


# --- the pipeline's own code, and the hold patch ---

def pipeline_hash(repo, sha):
    """The hash a rehearsal is recorded under: the trees of tools and tools/sync at that commit."""
    parts = []
    for d in PIPELINE_CODE:
        ok, t, _ = git(repo, "rev-parse", "--verify", "--quiet", f"{sha}:{d}")
        parts.append(f"{d} {t if ok else '-'}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def patch_list_at(repo, sha):
    """(lines, why): the patch list at that commit, docs/specs/patches/<issue>.json or the old fork/patches.json of a commit
    from before (patches.read reads either). `why` says what is wrong (None when nothing is): unreadable, or laid out
    wrong, such as the old list kept beside the new folder by a rebase, which could hide a patch the folder lost."""
    try:
        lines, layout = patches.read(repo, at=sha)
    except (OSError, ValueError, KeyError, TypeError) as e:
        return [], f"its patch list can't be read ({type(e).__name__})"
    if layout:
        return lines, "its patch list is laid out wrong: " + "; ".join(layout)
    return lines, None


def carries_hold_patch(repo, sha):
    """The patch list at that commit, read and laid out right, names the hold patch's test."""
    data, why = patch_list_at(repo, sha)
    if why:
        return False

    def walk(v):
        if isinstance(v, str):
            return os.path.basename(v) == HOLD_PATCH_TEST
        if isinstance(v, dict):
            return any(walk(x) for x in v.values())
        if isinstance(v, list):
            return any(walk(x) for x in v)
        return False
    return walk(data)


def hold_paths(s):
    """The two files that hold the sync to other machines, where the installed shepherdr-task's base.sync_held reads
    them and `shepherdr doctor` takes them away (bin/shepherdr's hold_paths without HOLD_VAR): ~/.herdr/sync-hold
    and Shepherdr's state folder's sync-hold. A scratch root's, like the installer's --root, ignores SHEPHERDR_HOME
    and XDG_*. Refused (nothing moved) when the installed layout can't say."""
    v = probe(s, "holds", s.home, "live" if s.live else "root")
    paths = v.get("paths") if v else None
    if not (isinstance(paths, list) and len(paths) == 2 and all(isinstance(x, str) and os.path.isabs(x) for x in paths)):
        raise Refused("the installed shepherdr-task can't say where the sync hold goes; nothing moved", outcome="held",
                      kind="install", gate="hold")
    return paths


def hold_sync(s):
    """The run's own hold, in both files, before the install folder moves: the sync to other machines waits until
    health's doctor lets go of it, whatever the update does meanwhile (the hold patch keeps the installer off it).
    Shepherdr's own state, not an agent's. Refused when a file can't be written. A channel holds nothing: it syncs
    to no other machine (phase 1)."""
    for path in ([] if s.channel else hold_paths(s)):
        tmp = None
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".fork-sync-", dir=os.path.dirname(path))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(HOLD_LINE + "\n")
            os.replace(tmp, path)
        except OSError as e:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
            raise Refused(f"the sync hold can't be written ({e.strerror or type(e).__name__}); nothing moved",
                          outcome="held", kind="install", gate="hold")


# --- the agents' hook files: read, never written ---

SIMULATE = r'''
import json, os, sys, types
cand, share, copies = sys.argv[1:4]
mod = types.ModuleType("candidate_shepherdr")
mod.__file__ = cand
with open(cand, encoding="utf-8") as f:
    exec(compile(f.read(), cand, "exec"), mod.__dict__)


class R:
    """The installer's Run, with the agents' files at the copies and Shepherdr's own folder at the real path."""
    dry = False

    def __init__(self):
        self.notes = []

    def p(self, rel):
        return share if rel == mod.SHARE else os.path.join(copies, rel)

    def backup(self, rel, move=False):
        return None


mod.set_hooks(R(), {}, True)
print(json.dumps({"ok": True}))
'''


def hook_shas(s):
    """{file: sha256 or None} of the two agent hook files, read only."""
    out = {}
    for f in HOOK_FILES:
        try:
            with open(os.path.join(s.home, f), "rb") as h:
                out[f] = hashlib.sha256(h.read()).hexdigest()
        except FileNotFoundError:
            out[f] = None
        except OSError:
            out[f] = "unreadable"
    return out


def crossed_rename(repo, base, sha):
    """Whether sha is past upstream's 3.2.27 rename and base before it (its task CLI package is the older one)."""
    pkg = "mods/tasks/bin/"
    return bool(base and sha and git(repo, "cat-file", "-e", f"{base}:{pkg}{names.OLD}_task")[0]
                and git(repo, "cat-file", "-e", f"{sha}:{pkg}{names.NEW}_task")[0])


def kept_registrations(s, since):
    """The MCP registrations the rename's move changed since `since` (epoch seconds), as it kept them (dmalis/shepherdr
    #734: rename-backup/<run>/mcp-registrations.json under Shepherdr's state folder), oldest first: [row]. Only rows
    marked `changed`: a row the move kept but never changed (or an older backup without the mark) is left alone."""
    import importlib
    if gate.TASKS_BIN not in sys.path:
        sys.path.insert(0, gate.TASKS_BIN)
    layout = importlib.import_module(names.package(gate.TASKS_BIN) + ".layout")
    root = os.path.join(layout.Where(s.home, None if s.live else {}).roots["state"], "rename-backup")
    rows = []
    for run in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        path = os.path.join(root, run, "mcp-registrations.json")
        try:
            if os.path.getmtime(path) < since:
                continue
            with open(path, encoding="utf-8") as f:
                got = json.load(f)
        except (OSError, ValueError):
            continue
        # only what the move changed (its CLI removed the old one): never one it left alone, as a disabled Codex
        # server, which a replay would turn on again without its settings (the Assistant's check of #733)
        rows += [dict(r, _from=path) for r in got if isinstance(r, dict) and r.get("changed") is True
                 and r.get("agent") in ("claude", "codex")
                 and isinstance(r.get("put_back"), list) and r["put_back"][:1] == [r["agent"]]]
    return rows


def restore_labels(s):
    """Back before upstream's rename: each live terminal's task labels under the names the baseline reads (the
    review of #733: the move renamed them, so the older service lost its running workers). -> (ok, why)."""
    import importlib
    if gate.TASKS_BIN not in sys.path:
        sys.path.insert(0, gate.TASKS_BIN)
    rename = importlib.import_module(names.package(gate.TASKS_BIN) + ".rename")
    try:
        return rename.restore_old_labels(home=s.home)
    except Exception as e:      # never a reason to leave the rollback unreported: its health line says so
        return False, f"the task labels couldn't be given back ({type(e).__name__})"


WHAT = {"present": "nothing to do", "missing": "add it back from the backup", "unsure": "compare with the backup"}
WHO = {"claude": "Claude Code", "codex": "Codex"}


def registrations_now(s, p, rows, now=time.time):
    """The Assistant's call on #733: a rollback changes no MCP registration, and says as little as it can about them.
    Each one the move changed (the oldest row per server: the one from before it) -> [{agent, scope, name, state,
    what}], where state is present (as it was before the move), missing, or unsure (different, or its agent's list
    can't be read), and what is the state's own guidance, never a removal. No command, argument or config value goes
    in there: those can hold keys. The full before and after go in one owner-only file (0600) in the sync's state
    folder -> (entries, its path), or ([], None) with nothing changed."""
    seen, picked = set(), []
    for r in rows:
        key = (r["agent"], r.get("scope"), r.get("project"), r.get("name"))
        if key not in seen:
            seen.add(key)
            picked.append(r)
    if not picked:
        return [], None
    claude = codex = None
    entries, kept = [], []
    for r in picked:
        if r["agent"] == "claude":
            claude = _claude_servers(s) if claude is None else claude
            got = None if claude is None else claude["user"] if r.get("scope") == "user" else \
                claude["local"].get(r.get("project")) or {}
            here = None if got is None else got.get(r.get("name"), False)
            same = lambda now_, before: now_ == before
        else:
            codex = _codex_servers(s) if codex is None else codex
            here = None if codex is None else codex.get(r.get("name"), False)
            same = lambda now_, before: _codex_run(now_) == _codex_run(before)
        before = r.get("server")
        state_ = "missing" if here is False else \
            "present" if isinstance(here, dict) and isinstance(before, dict) and same(here, before) else "unsure"
        scope = str(r.get("scope") or "user")
        entries.append({"agent": r["agent"], "scope": scope, "name": str(r.get("name")), "state": state_,
                        "what": WHAT[state_]})
        kept.append({**{k: r.get(k) for k in ("agent", "scope", "project", "name")}, "state": state_,
                     # #739: what its agent's list shows now (None when missing or unread), never the planned add
                     "before": before, "after": here if isinstance(here, dict) else None,
                     "put_back": r.get("put_back")})
    os.makedirs(p.dir, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix=time.strftime("rollback-mcp-%Y%m%d-%H%M%S-", time.gmtime(now())),
                                suffix=".json", dir=p.dir)     # 0600: its rows can hold keys
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(kept, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    return entries, path


def _claude_servers(s):
    """{user: {name: server}, local: {project: {name: server}}} from Claude Code's own file, read only (as the rename
    reads it); None when it can't be read."""
    try:
        with open(os.path.join(s.home, ".claude.json"), encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        d = {}
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    servers = lambda v: v.get("mcpServers") if isinstance(v, dict) and isinstance(v.get("mcpServers"), dict) else {}
    projects = d.get("projects") if isinstance(d.get("projects"), dict) else {}
    return {"user": servers(d), "local": {proj: servers(v) for proj, v in projects.items()}}


def _codex_servers(s):
    """{name: server} from `codex mcp list --json` (Codex's own documented command, read only); None when it fails."""
    code, out, _ = run(["codex", "mcp", "list", "--json"], cwd=s.home, timeout=60)
    try:
        got = json.loads(out) if code == 0 else None
    except ValueError:
        return None
    if not isinstance(got, list):
        return None
    return {x.get("name"): x for x in got if isinstance(x, dict) and x.get("name")}


def _codex_run(server):
    """What makes a Codex registration the same: its command, arguments and environment, and whether it is enabled
    (#739: one turned off isn't as it was; Codex's default is on)."""
    tr = (server or {}).get("transport") or {}
    return (tr.get("command"), list(tr.get("args") or []), dict(tr.get("env") or {}),
            (server or {}).get("enabled", True) is not False)


def registrations_line(entries, shown=None):
    """Health's `mcp` line on a rollback across the rename: always ok (it changes nothing). Names each registration
    by agent, scope and name, its state and what to do, and the owner-only file with the before and after."""
    if not entries:
        return True, None
    return True, (f"the update's MCP registrations are left as they are; before and after are in {shown} "
                  "(owner-only): " + "; ".join(f"{WHO[e['agent']]}'s {e['name']} ({e['scope']}): {e['state']}, "
                                               f"{e['what']}" for e in entries))


def hooks_would_change(s, repo, sha):
    """The candidate's own rule, run on copies: [the files its update would write]. Raises Refused when it can't
    be told (the safe side)."""
    ok, text, _ = git(repo, "show", f"{sha}:bin/shepherdr")
    if not ok:
        raise Refused(f"bin/shepherdr can't be read at {sha[:12]}", outcome="held", kind="hooks", gate="hooks")
    scratch = tempfile.mkdtemp(prefix="fork-sync-hooks-")
    try:
        cand = os.path.join(scratch, "shepherdr.py")
        with open(cand, "w", encoding="utf-8") as f:
            f.write(text)
        copies = os.path.join(scratch, "home")
        before = {}
        for rel in HOOK_FILES:
            real = os.path.join(s.home, rel)
            dest = os.path.join(copies, rel)
            if os.path.isdir(os.path.dirname(real)):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
            try:
                with open(real, "rb") as h:
                    data = h.read()
            except FileNotFoundError:
                data = None
            except OSError:
                raise Refused(f"{HOOK_NAMES[rel]} can't be read", outcome="held", kind="hooks", gate="hooks")
            if data is not None:
                with open(dest, "wb") as h:
                    h.write(data)
            before[rel] = data
        code, out, _ = run([sys.executable, "-I", "-c", SIMULATE, cand, s.share, copies], timeout=120, cwd=scratch)
        if code != 0 or not json_line(out):
            raise Refused("the candidate's hook rule can't be run on copies", outcome="held", kind="hooks",
                          gate="hooks")
        changed = []
        for rel in HOOK_FILES:
            try:
                with open(os.path.join(copies, rel), "rb") as h:
                    after = h.read()
            except FileNotFoundError:
                after = None
            if after != before[rel]:
                changed.append(rel)
        return changed
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# --- Assistants and the scheduler (live only) ---

ASSISTANT_KEY = "/"     # "<space>/<role>": a before-picture of Assistants; one without it is an older list of terminals


def assistants(refresh=False, timeout=120):
    """This machine's live Assistants, each as "<space>/<role>" (#738: an Assistant the update carried over to a new
    terminal is the same space's Assistant, so never its terminal), or None when they can't be read. Other machines'
    aren't touched by an install here, so a link that drops meanwhile doesn't fail it."""
    code, out, _ = run([names.task(), "assistants", "--json"] + (["--refresh"] if refresh else []), timeout=timeout)
    rows = json_line(out) if code == 0 else None
    if not isinstance(rows, list):
        return None
    return sorted({f"{r.get('space') or r.get('folder') or r['target']}{ASSISTANT_KEY}{r.get('role') or 'assistant'}"
                   for r in rows if isinstance(r, dict) and r.get("target") and not r.get("route")})


def assistants_back(had, now_):
    """Every Assistant of the before-picture is listed again. An older picture names terminals, which an update may
    replace: then as many of this machine's Assistants as before."""
    if now_ is None:
        return False
    if all(ASSISTANT_KEY in x for x in had):
        return not (set(had) - set(now_))
    return len(now_) >= len(had)


def tasks_module(name):
    """One of this checkout's shepherdr-task modules (gate.TASKS_BIN), as kept_registrations loads layout."""
    import importlib
    if gate.TASKS_BIN not in sys.path:
        sys.path.insert(0, gate.TASKS_BIN)
    return importlib.import_module(names.package(gate.TASKS_BIN) + "." + name)


def scheduler_now(path, entry=None):
    """The scheduler's own record and whether its pid is a running scheduler: shepherdr-task's scheduler.record, the
    one check, which a channel's health asks too (channel_core.scheduler)."""
    return tasks_module("scheduler").record(path, entry=entry)


def scheduler_alive(pid, since=None):
    """Whether pid is a running shepherdr-task scheduler (shepherdr-task's scheduler.alive: its own command line, and
    begun no later than `since`, the second its record was written), never any process with `scheduler` in its words."""
    return tasks_module("scheduler").alive(pid, since)


def scheduler_line(s, since=None, sleep=time.sleep):
    """None once a running scheduler runs the installed shepherdr-task (.scheduler.json's pid is a live scheduler and its
    hash is the installed script_hash()), else why not, in fixed words. The scheduler re-execs only between rounds,
    after its round and a 15 s nap, so while it is running it is waited for up to scheduler_wait_s(): a long round (it
    starts and checks tasks) is still on the old code, not a failure. One that isn't running fails after
    health_wait_s() instead (time for one started again to come up), never past the ceiling. `since` (epoch seconds,
    the update's start) tells a re-exec from the old code."""
    want, store, entry = None, None, None
    start = clock()
    first, was_alive, dead_since = None, False, None
    while True:
        if want is None:
            v = probe(s, "scheduler")
            if v and v.get("hash") and v.get("store"):
                want, store, entry = v["hash"], v["store"], v.get("entry")
        now_ = scheduler_now(os.path.join(store, ".scheduler.json"), entry) if store else None
        if now_ and now_["ours"] and now_["hash"] == want:
            return None
        t = clock()
        if now_ is not None:
            first = now_ if first is None else first
            if now_["alive"]:
                was_alive, dead_since = True, None
            elif dead_since is None:
                dead_since = t
        if want is None and t - start >= health_wait_s():
            return "the installed shepherdr-task can't say its code's hash"
        if dead_since is not None and (t - dead_since >= health_wait_s() or t - start >= scheduler_wait_s()):
            if was_alive:
                return ("it ended after it re-execed onto the installed shepherdr-task" if now_["hash"] == want else
                        "it ended instead of re-execing onto the installed shepherdr-task")
            return "not running" + ("" if (first or {}).get("pid") else " (its .scheduler.json can't be read)")
        if dead_since is None and want is not None and t - start >= scheduler_wait_s():
            rewritten = (now_["hash"] != first["hash"] or
                         (since is not None and now_["mtime"] is not None and now_["mtime"] >= since))
            mins = f"{scheduler_wait_s() / 60:g} min"
            if rewritten:
                return f"it re-execed, but onto other code than the installed shepherdr-task (waited {mins})"
            return f"still on the old shepherdr-task after {mins}, though running: one long round, or stuck"
        step = min(2.0, max(0.05, max(health_wait_s(), scheduler_wait_s()) / 15))
        sleep(min(step, max(0.05, start + scheduler_wait_s() - t)))      # never far past the ceiling


WEB_INDEX = os.path.join("web", "dist", "index.html")
NO_BUILD = "FORK_REHEARSE_NO_BUILD"                # the rehearsal installed without a build: no web app to read


def web_check(s):
    return Check("web", lambda left: web_probe(s, left), health_wait_s, takes_left=True)


def web_probe(s, left=None):
    """The installed web app: its built page is in Shepherdr's folder and (live) the running service serves it, not
    its "isn't built" page. The service is asked on 127.0.0.1 with its own token, as the CLI asks it, each request cut
    to the time left of the check's wait (`left`). One that isn't up yet is a Pending (health.health asks again until
    the wait runs out), and so is one still on the old code with the update's word to start again (it does once nothing
    is under way: service/restart-when-free.ts); a wrong answer fails at once. None, or why not."""
    if s.live or os.environ.get(NO_BUILD) != "1":
        if not os.path.isfile(os.path.join(s.share, WEB_INDEX)):
            return "the built web app isn't installed (web/dist/index.html)"
    if not s.live:
        return None
    got = service_page(s, 5, deadline=None if left is None else clock() + left)
    return Pending(f"the service didn't come up (last: {got})") if isinstance(got, Pending) else got


RESTART_WORD = "restart-when-free"   # the installer's word to the running service (service/restart-when-free.ts MARKER)


def service_id(folder):
    """The start id the service's service.json names now, or None."""
    try:
        with open(os.path.join(folder, "service.json"), encoding="utf-8") as f:
            return (json.load(f) or {}).get("id")
    except (OSError, ValueError, AttributeError):
        return None


def service_page(s, timeout=5, deadline=None):
    """The running service serves the built page at / (live only), each request given at most `timeout` seconds and
    none past `deadline` (on install's clock). None, or why not: a Pending while it isn't up yet (no service.json,
    which it removes when it stops and writes once it serves; a connection refused, reset or timed out), a plain why
    for a wrong answer."""
    if deadline is not None and clock() >= deadline:
        return Pending("no time left")       # no request, not even the discovery, starts past the check's deadline
    v = probe(s, "service", s.home, "live", timeout=60 if deadline is None else max(0.1, deadline - clock()))
    if not v or not v.get("dir"):
        return "the installed shepherdr-task can't say where the service's files are"
    try:
        with open(os.path.join(v["dir"], "service.json"), encoding="utf-8") as f:
            info = json.load(f)
        port, sid = int(info["port"]), info["id"]
        with open(os.path.join(v["dir"], "token"), encoding="utf-8") as f:
            token = f.read().strip()
    except FileNotFoundError as e:
        if os.path.basename(e.filename or "") == "service.json":
            return Pending("no service.json yet")
        return "the service's port or token can't be read"
    except (OSError, ValueError, KeyError, TypeError):
        return "the service's port or token can't be read"
    if os.path.exists(os.path.join(v["dir"], RESTART_WORD)):
        return Pending("the service hasn't started again on the new install yet")
    import socket
    import urllib.error
    import urllib.request
    auth = {"Authorization": f"Bearer {token}"}

    def get(path):
        left = timeout if deadline is None else min(timeout, deadline - clock())
        if left <= 0:       # no request starts past the check's deadline
            raise TimeoutError("no time left")
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=auth)
        with urllib.request.urlopen(req, timeout=left) as res:
            return res.status, res.read(200_000)
    try:
        _, body = get("/api/health")
        if (json.loads(body) or {}).get("id") != sid:
            if service_id(v["dir"]) not in (None, sid):
                return Pending("the service started again meanwhile")    # a new start, between the read and the ask
            return f"another app answers on port {port}, not the Shepherdr service"
        code, page = get("/")
    except (OSError, ValueError, AttributeError) as e:
        if hasattr(e, "close"):
            e.close()                   # an HTTPError holds its response open
        reason = e.reason if isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError) else e
        if isinstance(reason, (ConnectionError, TimeoutError, socket.timeout)):   # socket.timeout: Python 3.9's
            return Pending(f"port {port}: {type(reason).__name__}")
        return f"the service doesn't serve the web app ({type(e).__name__})"
    if code != 200 or b"<html" not in page[:4000].lower():
        return "the service doesn't serve the built web app"
    return None


def tasks_answer(s, timeout=30):
    """The installed shepherdr-task answers: `shepherdr-task list` in a scratch store and folder of its own (what the trial
    covered for our merges, which skip it). Never the person's task lists, never hc. None, or why not."""
    entry = installed_names(s)[0]
    if not os.path.isfile(entry):
        return "the installed shepherdr-task isn't there"
    scratch = tempfile.mkdtemp(prefix="fork-sync-tasks-")
    try:
        folder = os.path.join(scratch, "folder")
        os.makedirs(folder)
        env = {k: v for k, v in os.environ.items() if not k.startswith((*names.task_prefixes(), "HC_"))}
        # both names: a rollback's health asks an older install's task CLI, which reads the old ones (names.py)
        for prefix in names.task_prefixes():
            env.update({prefix + "STORE": os.path.join(scratch, "store"), prefix + "SETTINGS": os.path.join(scratch, "settings.json")})
        env.update(SHEPHERDR_NO_MIGRATE="1")
        code, out, _ = run([sys.executable, entry, "list", "--folder", folder, "--json"], env=env, timeout=timeout,
                           cwd=scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    v = json_line(out) if code == 0 else None
    if not isinstance(v, dict) or not isinstance(v.get("tasks"), list):
        return f"shepherdr-task list didn't answer (exit {code})"
    return None


SCHEDULER_STEPS = (("not running", "not running"), ("it ended after", "ended after re-execing"),
                   ("it ended", "ended instead of re-execing"),
                   ("it re-execed", "re-execed onto other code"), ("still on the old", "still on the old code"),
                   ("the installed shepherdr-task", "code hash unread"))


def step_words(name, why):
    """A failed health line as the step the quarantine and the person's words name: `scheduler: <which>` says
    which of the scheduler's cases it was (scheduler_line), every other line its name."""
    if name == "scheduler":
        which = next((short for start, short in SCHEDULER_STEPS if (why or "").startswith(start)), None)
        return f"scheduler: {which}" if which else name
    return name


# --- asking for the update, and reading how it went ---

def task_json(run_key, folder):
    code, out, _ = run([names.task(), "show", run_key, "--folder", folder, "--json"], timeout=60)
    v = json_line(out) if code == 0 else None
    return v if isinstance(v, dict) else None


def may_ask(run_key, folder, env=None):
    """Whether update-shepherdr would take this run's ask: its terminal, open, and a run of a schedule the person let
    update. Checked before anything moves, so a refused ask never leaves the folder moved with nothing installed.
    The terminal check compares with the task's store key from `show --json` (`<folder slug>#<id>`), which shepherdr-task
    puts in a task's terminal as SHEPHERDR_BROWSER_TASK and compares with itself (`self_update.py`), never the short key."""
    env = os.environ if env is None else env
    t = task_json(run_key, folder)
    if not t:
        return f"run {run_key} can't be read with shepherdr-task show"
    key = t.get("key")
    if not isinstance(key, str) or not key:
        return f"run {run_key}'s key can't be read with shepherdr-task show, so its terminal can't be checked"
    if names.env("BROWSER_TASK", env) != key:
        return f"only run {run_key}'s own terminal can ask for the update"
    if t.get("state") == "done":
        return f"run {run_key} is done"
    if not t.get("automation"):
        return f"{run_key} isn't a schedule's run"
    code, out, _ = run([names.task(), "auto", "show", str(t["automation"]), "--folder", folder, "--json"], timeout=60)
    a = json_line(out) if code == 0 else None
    if not isinstance(a, dict) or not a.get("may_update"):
        return "the schedule may not update Shepherdr yet"
    return None


def updater(s):
    """What asks for the update. The real home: shepherdr-task. A scratch root never asks shepherdr-task (its runner updates
    this home's Shepherdr, whatever the root): it names its own updater with that CLI's update-shepherdr
    (FORK_SYNC_SCRATCH_UPDATER: the rehearsal's direct path, build task 6, or a test's fake), else nothing moves."""
    if s.live:
        return names.task()
    u = os.environ.get("FORK_SYNC_SCRATCH_UPDATER")
    if not u:
        raise Refused("a scratch root never asks shepherdr-task for the update (that would update this home's Shepherdr): "
                      "name its updater in FORK_SYNC_SCRATCH_UPDATER; nothing moved", outcome="held",
                      kind="pipeline", gate="updater")
    return u


def ask_update(s, run_key, folder):
    """`shepherdr-task update-shepherdr <run> --folder <space> --no-wait`, from the run's own terminal, with HOLD_VAR:
    the runner (self_update.clean_env) and the installer's hand_over keep it, so the hold patch keeps the update off
    the run's hold. Only this call sets it. Its exit code says little: the outcome is read from its state
    (read_outcome)."""
    if s.channel:
        return channel.ask_update(s, run_key, folder)
    run([updater(s), "update-shepherdr", run_key, "--folder", folder, "--no-wait"], timeout=120,
        env=dict(os.environ, **{HOLD_VAR: "1"}))


def ask_once(p, s, key, run_key, folder):
    """The ask recorded in st[key] ("rollback": a rollback's or recover's), then made, then marked sent. Recorded
    before it is made, so a call that dies after the ask never asks twice; marked `sent: false` until it is made, so
    a call that died in between is told apart from an ask the updater refused (never_sent). -> the ask."""
    # first, before the ask is recorded: the baseline's installer may be older than #848's fix, so current is moved
    # off a release that isn't healthy, or nothing is asked (held: a retry checks again)
    why = channel.off_unhealthy(s, run_key, folder) if s.channel else None
    if why:     # kept for finish (channel.unresolved): the phase is rolling-back
        raise Refused(channel.unresolved(p, channel.held_stopping(s, run_key, folder, why)), outcome="held",
                      kind="pipeline", gate=key)
    ask = {"task": run_key, "folder": folder, "asked": int(time.time() * 1000), "sent": False}
    with state.locked(p) as st:
        st.pop("unresolved", None)
        st[key] = dict(st.get(key) or {}, ask=ask)
    ask_update(s, run_key, folder)
    ask = dict(ask, sent=True)
    with state.locked(p) as st:
        st[key] = dict(st.get(key) or {}, ask=ask)
    return ask


def never_sent(s, ask, step, now=time.time):
    """dmalis/shepherdr#738: an ask whose call died between its record and the call. True when it was never marked
    sent (an older record has no `sent`: taken as made) and no update has begun since it; one that has is this one.
    An unmarked ask whose update's state can't be read is refused with `wait`, the phase as it was: read as
    sent, an older update would be taken for its failure; read as unsent, it could be asked twice. Only until
    UNKNOWN_AFTER_S after the ask, as read_outcome's unread state (#739 review): then it is "late", and the caller
    breaks, saying why, with nothing asked again.
    -> (unsent | "late", the state it read: read_outcome's first look, never read twice (#739); None when it read
    none)."""
    if not ask or ask.get("sent") is not False:
        return False, None
    u = update_status(s, ask["task"], ask["folder"])
    if u is None:
        if now() * 1000 - ask["asked"] >= UNKNOWN_AFTER_S * 1000:
            return "late", None
        raise Refused(f"the {step}'s update may not have been asked for, and its state can't be read: call {step} "
                      "again", outcome="wait", gate="resume")
    at = u.get("at")
    unsent = not isinstance(at, (int, float)) or at < ask["asked"]
    return unsent, None if unsent else u


def update_status(s, task, folder):
    """The task's shepherdr_update ({state, at, done_at, ...}), or None when it can't be read."""
    if s.channel:
        return channel.update_status(s, task, folder)
    code, out, _ = run([updater(s), "update-shepherdr", task, "--folder", folder, "--status", "--json"], timeout=60)
    v = json_line(out) if code == 0 else None
    return v if isinstance(v, dict) else None


def read_outcome(s, ask, now=time.time, sleep=time.sleep, first=None):
    """Polls the asking task's update state (Reading the outcome). -> ("ok" | "failed" | "unknown" | "wait",
    {state, at, done_at}). An update whose `at` is before the ask isn't this one: the ask was refused, so it failed.
    Running 40 minutes after its `at`: unknown. One call waits at most a shell call's share, then "wait".
    `first`: the state this call already read (never_sent's), its first look, never read again (#739). A read that
    fails is no outcome: it is read again until the call's share is up, then "wait" (`unread` in what it saw), the
    phase as it was; only past the 40 minutes (from the update's `at`, else the ask) is it unknown. An unknown's
    `why` says which."""
    began, u, seen = now(), first, {}
    while True:
        if u is None:
            u = update_status(s, ask["task"], ask["folder"])
        if u is None:
            since = seen.get("at") if isinstance(seen.get("at"), (int, float)) else ask["asked"]
            if now() - began >= gate.call_wait_s():
                if now() * 1000 - since >= UNKNOWN_AFTER_S * 1000:
                    return "unknown", dict(seen, why=f"its state can't be read {UNKNOWN_AFTER_S // 60} minutes after "
                                                     "it was asked for")
                return "wait", dict(seen, unread=True)
            sleep(max(0.0, update_poll_s()))
            continue
        # `started`: a channel runner's words on what it started again (channel_run.start_safe; Stable's has none)
        seen = {k: u.get(k) for k in ("state", "at", "done_at", "version", "started") if u.get(k) is not None}
        at = u.get("at")
        if not isinstance(at, (int, float)) or at < ask["asked"]:
            return "failed", dict(seen, state="not started")
        if u.get("state") in ("ok", "failed"):
            return u["state"], seen
        if u.get("state") != "running":
            return "unknown", dict(seen, why=f"its state reads {u.get('state')!r}")
        if now() * 1000 - at >= UNKNOWN_AFTER_S * 1000:
            return "unknown", dict(seen, why=f"it still runs {UNKNOWN_AFTER_S // 60} minutes after it began")
        if now() - began >= gate.call_wait_s():
            return "wait", seen
        u = None
        sleep(max(0.0, update_poll_s()))


def still(update, seen, again):
    """A "wait": the update still running, or its state not read just now (read_outcome's `unread`)."""
    how = "can't be read just now (one failed read is no outcome)" if seen.get("unread") else "is still running"
    return Refused(f"{update} {how}: call {again} again", outcome="wait", update=seen)


def no_outcome(got, seen):
    return "failed" if got == "failed" else f"has no outcome: {seen.get('why') or 'its state is unknown'}"


# --- moving the install folder ---

def fetch_candidate(s, sha):
    """The fork's main fetched into the install folder (its remote `fork` added the first time) and the commit
    there. Moves nothing. -> the fork's main as this fetch got it, or None when the fetch failed (the commit was
    there already): never an older FETCH_HEAD. A channel's checkout is cloned the first time."""
    if s.channel:
        channel.ensure_source(s)
    ok, url, _ = git(s.folder, "config", "--get", "remote.fork.url")
    if not ok:
        git(s.folder, "remote", "add", "fork", f"https://github.com/{state.REPO}.git")
    elif not re.match(rf"^(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/){re.escape(state.REPO)}"
                      r"(?:\.git)?/?$", url):
        raise Refused(f"the install folder's remote fork isn't {state.REPO}", outcome="held", kind="install",
                      gate="folder")
    fetched, _, _ = git(s.folder, "fetch", "--no-tags", "fork", "main", timeout=600)
    if not git(s.folder, "cat-file", "-e", f"{sha}^{{commit}}")[0]:
        raise Refused(f"{sha[:12]} isn't in the install folder after fetching the fork's main", outcome="held",
                      kind="install", gate="folder")
    if not fetched:
        return None
    ok, tip, _ = git(s.folder, "rev-parse", "--verify", "FETCH_HEAD^{commit}")
    return tip.strip() if ok and tip.strip() else None


def checkout(s, sha):
    ok, _, _ = git(s.folder, "checkout", "--quiet", "--detach", sha)
    return ok and rev(s.folder, "HEAD") == sha


# --- baseline ---

def read_baseline(s):
    """What is installed and where the install folder is, proven to agree, or a Refused hold (kind pipeline):
    installed.json's source is the install folder and its root the home, it is whole, the folder is clean and its
    HEAD's VERSION is the installed version. A channel's: channel.read_baseline."""
    if s.channel:
        return channel.read_baseline(s)
    rec = record(s)
    if rec is None:
        raise Refused(f"{s.p.show(s.record)} can't be read: is Shepherdr installed here?", outcome="held",
                      kind="pipeline", gate="baseline")
    head, branch, clean = folder_head(s)
    if not head:
        raise Refused("the install folder isn't a git checkout", outcome="held", kind="pipeline", gate="baseline")
    seen = {"sha": head, "branch": branch, "version": rec.get("version"), "source": s.p.show(s.folder),
            "at": rec.get("at"), "whole": rec.get("whole")}
    why = None
    if not same_path(rec.get("source"), s.folder):
        why = "Shepherdr was last installed from another folder than the config's install folder"
    elif not same_path(rec.get("root"), s.home):
        why = "Shepherdr was last installed under another root than this home"
    elif rec.get("whole") is not True:
        why = "the last install isn't whole"
    elif not clean:
        why = "the install folder has uncommitted changes"
    elif version_at(s.folder, head) != rec.get("version"):
        why = (f"the install folder's HEAD is version {version_at(s.folder, head) or 'unknown'}, but "
               f"{rec.get('version') or 'no version'} is installed: it moved after its last install")
    if why:
        raise Refused(why, outcome="held", kind="pipeline", gate="baseline", seen=seen)
    return seen


def baseline(p, run_key, folder, capture=False, live=True, hostname=None, adopt=None):
    """What is installed, proven to be the recorded baseline (the first run captures it). `adopt`: the person
    installed by hand and said so; the SHA they installed (as the held line showed it) becomes the baseline when it is
    what the install folder has and what installed.json says was built, whole and clean, on the fork's main (something
    this fork built), and the installed shepherdr-task answers."""
    s = site(p, live, hostname)
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        phase, have = st.get("phase"), st.get("baseline")
    if phase in state.MOVING:
        raise Refused(f"the phase is {phase}: the install folder may have moved; resume that first", outcome="stop")
    seen = read_baseline(s)
    if s.channel:
        # a release that failed is never the baseline, recorded or not (Codex's check of #848): held, saying what was
        # found; and Insiders' record is brought in line with the pipeline's (channel.settle_record): the quarantine's
        # releases unmarked, its passed installs noted, so the way back takes only a release that passed doctor
        with state.locked(p) as st:
            why = channel.failed_words(s, st, seen, have)
            channel.settle_record(p, st)
        if not why and (not have or identity(have) == identity(seen)) and not (have or {}).get("first"):
            # a baseline, first or saved (an older pipeline saved one at activation alone), only once doctor passed on
            # it (Codex's reviews); one that differs from the saved one is the adopt branch's, below
            why = channel.first_words(p, s, seen)
        if why:     # held, and a failed release at current stopped all the same (its runner's --status)
            raise Refused(channel.held_stopping(s, run_key, folder, why), outcome="held", kind="pipeline",
                          gate="baseline", seen=seen)
    if not have:
        if not capture and not s.channel:       # a channel's own record is the truth: taken as it is
            raise Refused("no baseline is recorded yet: the first run captures it (baseline --capture)",
                          outcome="stop")
        with state.locked(p) as st:
            state.owns_lease(st, run_key, folder)
            if st.get("baseline"):
                raise Refused("a baseline was recorded meanwhile", outcome="stop")
            st["baseline"] = dict(seen, captured=state.stamp())
        return {"baseline": seen, "captured": True}
    if adopt:
        return adopt_baseline(p, s, run_key, folder, have, seen, adopt)
    # `.get` on both sides: a channel with no healthy release has a baseline of no sha and no version (a failed first
    # install records it, and the next run sees the same), which is one baseline, not a missing key.
    if identity(have) != identity(seen):
        if s.channel:
            # the channel's own record is the one record (the Assistant's calls on #848): a release its installer
            # marked healthy is taken, and said, only when a recorded install run of this channel activated it and
            # passed doctor on it, and neither the quarantine nor the broken record says it failed (Insiders can mark
            # it before the pipeline saves its baseline); else held, saying what was found, never a guess that
            # someone installed it by hand
            with state.locked(p) as st:
                state.owns_lease(st, run_key, folder)
                take = channel.own_healthy(s, seen) and channel.passed_by_a_run(st, seen)
                if take:
                    st["baseline"] = dict(seen, captured=state.stamp(), adopted=True)
                why = None if take else channel.held_words(s, st, seen)
            if take:
                return {"baseline": seen, "captured": False, "adopted": True, "says": channel.adopted_words(s, seen)}
            if why:
                raise Refused(why, outcome="held", kind="pipeline", gate="baseline", seen=seen)
        raise Refused(mismatch(have, seen), outcome="held", kind="pipeline", gate="baseline", seen=seen)
    return {"baseline": seen, "captured": False}


def identity(b):
    """What a baseline is: its commit and version; with no commit, the healthy release a channel names (one whose
    commit this checkout can't resolve is still a healthy release, so never the empty first baseline)."""
    return (b.get("sha"), b.get("version"), None if b.get("sha") else b.get("release"))


def mismatch(have, seen):
    """Why the baseline step holds: what is seen is not what is recorded. A recorded first baseline (no healthy
    release) with one healthy now was installed by hand; a recorded one whose release isn't healthy any more is gone."""
    def words(b):
        if b.get("sha"):
            return f"{b['sha'][:12]} ({b.get('version')})"
        return f"the healthy release {b['release']}" if b.get("release") else "no healthy release"
    if not seen.get("sha") and not seen.get("release"):
        return f"the channel has no healthy release, but the baseline is {words(have)}: its release isn't healthy any more"
    return f"the install folder is at {words(seen)}, not the baseline {words(have)}: someone installed by hand"


def adopt_baseline(p, s, run_key, folder, have, seen, sha):
    if not have:
        raise Refused("no baseline is recorded yet: the first run captures it (baseline --capture)", outcome="stop")
    if seen["sha"] != sha:
        raise Refused(f"the install folder is at {seen['sha']}, not {sha}: nothing adopted", outcome="stop")
    if have.get("sha") == sha:
        return {"baseline": seen, "captured": False}
    try:
        tip = fetch_candidate(s, sha)    # the fork's main, by the install folder's remote `fork`: moves no checkout
    except Refused as e:
        raise Refused(f"{e.why}: nothing adopted", outcome="held", kind="pipeline", gate="baseline", seen=seen)
    if not tip:
        # the Assistant's check of #733: a failed fetch leaves an older FETCH_HEAD, which can't say what main is now
        raise Refused("the fork's main couldn't be fetched into the install folder: nothing adopted", outcome="held",
                      kind="pipeline", gate="baseline", seen=seen)
    if not is_ancestor(s.folder, sha, tip):
        raise Refused(f"{sha[:12]} isn't on the fork's main: only something this fork built becomes the baseline",
                      outcome="held", kind="pipeline", gate="baseline", seen=seen)
    build = (record(s) or {}).get("build")
    if build != sha:
        raise Refused(f"installed.json says the installed build is {str(build or 'unknown')[:12]}, not {sha[:12]}: "
                      "the checkout moved without its install", outcome="held", kind="pipeline", gate="baseline",
                      seen=seen)
    why = tasks_answer(s)
    if why:
        raise Refused(f"the hand install's shepherdr-task doesn't answer: {why}", outcome="held", kind="pipeline",
                      gate="baseline", seen=seen)
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        if (st.get("baseline") or {}).get("sha") != have.get("sha"):
            raise Refused("the baseline changed meanwhile", outcome="stop")
        st["baseline"] = dict(seen, adopted=state.stamp(), replaced=have.get("sha"))
    return {"baseline": seen, "captured": False, "adopted": True}


# --- install ---

OURS = "install-merged"     # Installing our own merges (tools/sync/merged.py)
PROMOTE = "promote"         # Stable moved up to an Insiders tag (tools/sync/promote.py): installs as ours does
SETTLED = (OURS, PROMOTE)   # the paths whose candidate settle (or promote) pinned


def policy(st, run_key):
    """The install policy this run's state asks for: "ours" (Installing our own merges: settle pinned main's tip,
    phase settled; no trial, no wait on main's checks, since this space's merges go in before CI reports) or
    "release" (a release sync: phase tried or merged, its trial and main's checks on that exact SHA). None: neither,
    nothing installs. A promote (Stable moved up to an Insiders tag) installs as ours does: its gates ran at promote."""
    r = st.get("run") or {}
    if r.get("key") != run_key:
        return None
    if r.get("path") in SETTLED:
        return "ours" if st.get("phase") == "settled" else None
    return "release" if st.get("phase") in ("tried", "merged") else None


def before_checks(s, st, repo, sha, run_key, folder, env=None, ours=False):
    """Install's checks, in order (Before anything moves). Each one that fails stops with nothing changed. Returns
    the before-pictures for health. `ours`: our merges' policy, which has no trial and no main's checks gate; a
    commit whose shipped files are a quarantined one's stays out like that one."""
    if s.channel:
        return channel.before_checks(s, st, repo, sha, run_key, folder, ours=ours)
    # 1 the machine: site() checked it
    updater(s)                                                    # a scratch root names its own updater, or stops
    installed_cli(s)                                                                                  # 2
    recorded_source(s)                                                                                  # 3
    base = (st.get("baseline") or {}).get("sha")
    head, _, clean = folder_head(s)                                                                     # 4
    if not clean:
        raise Refused("the install folder has uncommitted changes", outcome="held", kind="install", gate="folder")
    if not base or head != base:
        raise Refused(f"the install folder is at {str(head)[:12]}, not the baseline {str(base)[:12]}",
                      outcome="held", kind="install", gate="folder")
    q = state.quarantined(st, sha)                                                                      # 5
    if not q and ours:
        from . import merged
        q = merged.quarantined_like(st, repo, sha)
    if q:
        like = f" ships the same files as {q['like'][:12]}, which" if q.get("like") else ""
        raise Refused(f"{sha[:12]}{like} is quarantined (it failed at {q.get('step')})", outcome="held",
                      kind="install", gate="quarantine")
    if not ours:
        t = tree(repo, sha)
        if not t or not any(x.get("tree") == t for x in st.get("trials") or []):
            raise Refused(f"no trial passed on {sha[:12]}'s tree", outcome="held", kind="install", gate="trial")
    rel = (st.get("release") or {}).get("sha")
    if not rel or not is_ancestor(repo, rel, sha):
        raise Refused(f"{rel or 'the release'} is not an ancestor of {sha}", outcome="held", kind="install",
                      gate="ancestry")
    if not ours and not state.checks_passed(st, sha):
        raise Refused(f"main's checks haven't passed on {sha[:12]}", outcome="held", kind="install", gate="checks")
    triage_hold(s, repo, base, sha)                                       # a paused Triage's fixes wait (#235)
    h = pipeline_hash(repo, sha)                                          # the rehearsal gate (Installing our merges)
    if not state.rehearsal_passed(st, h):
        raise Refused(f"no rehearsal passed for the pipeline's code at {sha[:12]}", outcome="held", kind="install",
                      gate="rehearsal")
    changed = hooks_would_change(s, repo, sha)                                                          # 6
    if changed:
        raise Refused("the update would write " + " and ".join(HOOK_NAMES[f] for f in changed) +
                      ": the person runs that update themselves", outcome="held", kind="hooks", gate="hooks",
                      files=changed)
    _, why = patch_list_at(repo, sha)                                                                   # 7
    if why:
        raise Refused(f"{sha[:12]} doesn't carry the hold patch: {why}", outcome="held", kind="install",
                      gate="hold-patch")
    if not carries_hold_patch(repo, sha):
        raise Refused(f"{sha[:12]} doesn't carry the hold patch (its patch list names no {HOLD_PATCH_TEST})",
                      outcome="held", kind="install", gate="hold-patch")
    if s.live:
        why = may_ask(run_key, folder, env)
        if why:
            raise Refused(why, outcome="held", kind="permission", gate="permission")
    before = {"hooks": hook_shas(s), "record": record_hash(s)}                                          # 8
    if s.live:
        found = assistants()
        if found is None:
            raise Refused("the Assistants can't be read for health's before-picture", outcome="held",
                          kind="install", gate="assistants")
        before["assistants"] = found
    return before


def ensure_checks(p, repo, sha, now=time.time, sleep=time.sleep):
    """Main's checks on a candidate that no merge checked (main's tip): its push is what its first parent didn't
    have. Returns None once they passed, else the words of a wait (call again)."""
    with state.locked(p) as st:
        if state.checks_passed(st, sha):
            return None
    parent = rev(repo, f"{sha}^")
    result, got = gate.main_checks(p, repo, sha, parent, now=now, sleep=sleep)
    if result == "wait":
        return f"main's checks on {sha[:12]} are still running ({gate.checks_words(got)}): call install again"
    return None


def install(p, run_key, folder, repo, sha, live=True, hostname=None, env=None, now=time.time, sleep=time.sleep):
    """`install <sha>`: the checks, then the folder moved and the update asked for, then its outcome. Called again
    (phase installing) it reads the outcome of the update already asked for, never asking twice."""
    if not state.SHA.match(sha or ""):
        raise Refused("the candidate is named by its full SHA", outcome="stop")
    s = site(p, live, hostname)
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        phase, cand, ins = st.get("phase"), st.get("candidate"), dict(st.get("install") or {})
        r = st.get("run") or {}
        how = policy(st, run_key)
    if phase == "installing":
        if ins.get("sha") != sha:
            raise Refused(f"the install under way is {str(ins.get('sha'))[:12]}, not {sha[:12]}", outcome="stop")
        if not ins.get("ask"):
            from . import promote
            with state.locked(p) as st:            # Stable: the developer's yes is this run's own, or nothing moves
                promote.install_yes(p, st, run_key, sha)
            # a run died before its ask: whoever had the folder since, the checks that guard it run again
            why = resume_checks(s, ins, repo, run_key, folder, env)
            if why:
                raise Refused(f"the install stopped before its update was asked for, and now {why}: nothing was "
                              "asked; the person looks", outcome="unknown", gate="resume")
            try:
                hold_sync(s)                      # written before the phase was; written again before the folder moves
            except Refused as e:
                raise Refused(f"the install stopped before its update was asked for, and now {e.why}: nothing was "
                              "asked; the person looks", outcome="unknown", gate="resume")
            # #738 review: the run may have died before it set the timer; set again before anything moves
            return with_timer(arm_watchdog(p, repo, s.live), lambda: move_and_ask(
                p, s, run_key, folder, sha, base=ins.get("baseline"), now=now, sleep=sleep))
        return outcome(p, s, ins["ask"], now=now, sleep=sleep)
    if phase == "installed":
        raise Refused("the update already ended: run health", outcome="stop")
    if r.get("key") == run_key and r.get("path") in SETTLED and phase != "settled":
        raise Refused(f"the phase is {phase or 'none'}: our merges install from settle (phase settled)",
                      outcome="stop")
    if how is None:
        raise Refused(f"the phase is {phase or 'none'}: a candidate installs after its trial (and its merge)",
                      outcome="stop")
    if cand != sha:
        raise Refused(f"this run's candidate is {str(cand)[:12]}, not {sha[:12]}", outcome="stop")
    from . import promote
    with state.locked(p) as st:      # Stable: the developer's yes for this run and commit before any check runs
        promote.install_yes(p, st, run_key, sha)
    if how == "release":
        waiting = ensure_checks(p, repo, sha, now=now, sleep=sleep)
        if waiting:
            raise Refused(waiting, outcome="wait")
    with state.locked(p) as st:
        snap = json.loads(json.dumps(st))
    before = before_checks(s, snap, repo, sha, run_key, folder, env, ours=how == "ours")
    fetch_candidate(s, sha)
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        if st.get("phase") != phase or st.get("candidate") != sha:
            raise Refused("the state moved meanwhile", outcome="stop")
        from . import promote
        promote.install_yes(p, st, run_key, sha)   # Stable: the developer's yes for this run and commit, or held
        hold_sync(s)          # the run's own hold, before the phase says the folder may move: refused, nothing moved
        base = dict(st.get("baseline") or {})
        state.set_phase(st, "installing")
        st["install"] = {"sha": sha, "version": version_at(repo, sha), "baseline": base.get("sha"),
                         "base_version": base.get("version"), "at": state.stamp(), "before": before, "ask": None,
                         "update": None, "health": None}
        st["rollback"] = None
    return with_timer(arm_watchdog(p, repo, s.live), lambda: move_and_ask(
        p, s, run_key, folder, sha, base=before_base(snap), now=now, sleep=sleep))


def with_timer(timer, step):
    """The step's result, or its refusal, with the watchdog's timer as arm_watchdog left it (`timer`)."""
    try:
        got = step()
    except Refused as e:
        e.fields.setdefault("timer", timer)
        raise
    return dict(got, timer=timer) if isinstance(got, dict) else got


def arm_watchdog(p, repo, live):
    """dmalis/shepherdr#738: the phase is open, so the watchdog's timer is set before anything moves; if this run
    dies or stalls, the timer finishes the install with these same steps (tools/sync/watchdog.py). A timer that can't
    be set never stops the install (a machine whose user manager can't be reached would never install again): it is
    recorded, and the install's JSON line says it (`timer`), so the run's report tells the person that a stall now
    waits for the schedule's next run, as before the watchdog."""
    if p.channel:
        return None                       # a channel's runner ends on its own; its next run finishes an activation
    from . import watchdog                # it imports this module
    got = watchdog.arm(p, repo, live)
    with state.locked(p) as st:
        st["timer"] = {"at": state.stamp(), "set": got}
    return got


def before_base(st):
    return (st.get("baseline") or {}).get("sha")


def folder_at(s, *shas):
    """The install folder clean, its HEAD one of these SHAs (a checkout with changes would carry them along)."""
    head, _, clean = folder_head(s)
    if s.channel:
        return bool(clean and head)       # the channel's own checkout: nobody else's work is in it
    return bool(clean and head and head in [x for x in shas if x])


def resume_checks(s, ins, repo, run_key, folder, env=None):
    """Before a resumed install moves the folder: the updater, the CLI, the source, the folder clean at the
    baseline (or already at the candidate), the agents' hook files as install found them and still not ones the
    update would write, and (live) the ask allowed. None, or why not."""
    if s.channel:
        return channel.resume_checks(s, ins, repo, run_key, folder)
    try:
        updater(s)
        installed_cli(s)
        recorded_source(s)
    except Refused as e:
        return e.why
    if not folder_at(s, ins.get("baseline"), ins.get("sha")):
        return "the install folder is at neither the baseline nor the candidate, or has changes"
    was = (ins.get("before") or {}).get("hooks")
    if not was or hook_shas(s) != was:
        return "an agent's hook file changed since the install's checks"
    try:
        changed = hooks_would_change(s, repo, ins.get("sha"))
    except Refused as e:
        return e.why
    if changed:
        return "the update would write " + " and ".join(HOOK_NAMES[f] for f in changed)
    try:
        triage_hold(s, repo, ins.get("baseline"), ins.get("sha"))  # a pause since the checks holds it too (#235)
    except Refused as e:
        return e.why
    if s.live:
        return may_ask(run_key, folder, env)
    return None


def move_and_ask(p, s, run_key, folder, sha, base=None, now=time.time, sleep=time.sleep):
    """Phase installing, nothing asked yet: the folder to the candidate, then the ask, recorded at once."""
    if not folder_at(s, base, sha):
        raise Refused("the install folder changed before it moved (someone else's change): nothing was asked; the "
                      "person looks", outcome="unknown", gate="folder")
    if not checkout(s, sha):
        # HEAD may not have moved: the update wasn't asked for; the rollback finds HEAD at either SHA
        with state.locked(p) as st:
            st["install"] = dict(st.get("install") or {}, update={"state": "not started"}, failed="the checkout")
            state.set_phase(st, "installed")
        raise Refused(f"the install folder can't be checked out at {sha[:12]}: roll back", outcome="failed",
                      next="rollback")
    # recorded before it is made: a call that dies in between reads an update older than the ask as not started
    ask = {"task": run_key, "folder": folder, "asked": int(time.time() * 1000)}
    with state.locked(p) as st:
        st["install"] = dict(st.get("install") or {}, ask=ask)
    ask_update(s, run_key, folder)
    return outcome(p, s, ask, now=now, sleep=sleep)


def outcome(p, s, ask, now=time.time, sleep=time.sleep):
    got, seen = read_outcome(s, ask, now=now, sleep=sleep)
    if got == "wait":
        raise still("the update", seen, "install")
    if got == "unknown":
        with state.locked(p) as st:
            st["install"] = dict(st.get("install") or {}, update=seen)
        raise Refused(f"the update {no_outcome(got, seen)}", outcome="unknown", update=seen)
    with state.locked(p) as st:
        ins = dict(st.get("install") or {}, update=seen)
        if got == "failed":
            ins["failed"] = "the update"
            channel.unmark(p, ins.get("sha"))   # a channel's: at once, whatever happens next (#848)
        st["install"] = ins
        state.set_phase(st, "installed")
    if got == "failed":
        raise Refused("the update failed: health still runs (it may have half-landed), then rollback",
                      outcome="failed", next="health", update=seen)
    return {"update": "ok", "next": "health", "seen": seen}


# --- health ---

def health_result(s, repo_folder, sha, ins, update, candidate=True, sleep=time.sleep):
    """Health on `sha`: the site's ordered list of named checks, run to the first that fails (health.health): Stable's
    (`checks`) or a channel's (`channel.checks`). A Result: `ok`, `failed` (the check and its words), `record`."""
    cs = (channel.checks(s, sha, update, candidate) if getattr(s, "channel", None) else      # (a test's stand-in site has none)
          checks(s, repo_folder, sha, ins, update, candidate, sleep))
    if getattr(s, "live", False) and not getattr(s, "channel", None):
        ensure_owner(s)     # a channel's scheduler check runs --ensure itself (channel_core.scheduler)
    return run_checks(cs, sleep=sleep, clock=lambda: clock())


def ensure_owner(s):
    """Layer 5b's wiring: the installed `shepherdr-task scheduler --ensure` before health reads .scheduler.json, so the
    scheduler line reads the owner started on the installed code (with its switch off, --ensure is today's rule). Its
    own outcome is the scheduler line's to judge."""
    if getattr(s, "tasks_bin", None):      # (a test's stand-in site has none)
        run([sys.executable, names.task_entry(s.tasks_bin), "scheduler", "--ensure"], timeout=60)


def checks(s, repo_folder, sha, ins, update, candidate=True, sleep=time.sleep):
    """Stable's checks, in order, doctor last (it never runs on an install another check failed, nor on one whose update
    said it failed, so it can't let go of the sync hold). On the candidate the hooks check comes first: a changed hook
    file is the person's to look at, whatever else failed. The slow ones answer Pending until their wait (health_wait_s())
    runs out; the scheduler's waits inside, on its own ceilings (scheduler_line)."""
    started = (update or {}).get("at")
    out = []
    if candidate:
        out.append(Check("hooks", lambda: hooks_changed(s, ins)))
    out += [Check("record", lambda: record_problem(s, repo_folder, sha, started)),
            Check("files", lambda: installed_files_differ(s, repo_folder, sha, record(s) or {})),
            # what the trial covered, read in seconds (our merges skip the trial): the web app built and served, shepherdr-task
            web_check(s),
            Check("tasks", lambda left: Pending(why) if (why := tasks_answer(s, min(30, left))) else None, health_wait_s,
                  takes_left=True)]
    if s.live:
        had = ins.get("before", {}).get("assistants") or []
        since = started / 1000 if isinstance(started, (int, float)) else None
        out += [Check("assistants", lambda left: None if assistants_back(had, assistants(refresh=True, timeout=min(120, left)))
                      else Pending("an Assistant that ran before the update isn't listed"), health_wait_s, takes_left=True),
                Check("scheduler", lambda: scheduler_line(s, since, sleep))]
    if candidate and not s.live and os.environ.get(FORCE_HEALTH_FAIL) == "1":
        out.append(Check("forced", lambda: "told to fail (the rehearsal's test flag)"))
    elif candidate and ins.get("failed"):
        out.append(Check("doctor", lambda: f"not run: {ins['failed']} failed"))
    else:
        out.append(Check("doctor", lambda: doctor(s)))
    return out


def hooks_changed(s, ins):
    was = ins.get("before", {}).get("hooks") or {}
    now_h = hook_shas(s)
    changed = [f for f in HOOK_FILES if now_h.get(f) != was.get(f)]
    return ("changed: " + ", ".join(HOOK_NAMES[f] for f in changed)) if changed else None


def record_problem(s, repo_folder, sha, started):
    """installed.json is this update's: the candidate's version, from the install folder, written after the update
    began, whole. None, or why not."""
    rec = record(s) or {}
    at = stamp_epoch(rec.get("at"))
    if not rec:
        return "installed.json can't be read"
    if rec.get("version") != version_at(repo_folder, sha):
        return f"installed version {rec.get('version')}, not {version_at(repo_folder, sha)}"
    if not same_path(rec.get("source"), s.folder):
        return "installed from another folder"
    if not isinstance(started, (int, float)) or at is None or at < int(started / 1000):
        return "installed.json isn't from this update"
    if rec.get("whole") is not True:
        return "the install isn't whole"
    return None


def installed_files_differ(s, repo_folder, sha, rec):
    """Each file installed.json lists under Shepherdr's folder that comes from a tracked file has that file's content
    at the SHA (compared as git blob hashes). Built files are skipped. None, or why not."""
    ok, out, _ = git(repo_folder, "ls-tree", "-r", "-z", "--full-tree", sha)
    if not ok:
        return f"{sha[:12]}'s files can't be listed"
    blobs = {}
    for entry in out.split("\0"):
        meta, _, path = entry.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob":
            blobs[path] = parts[2]
    prefix = SHARE + "/"
    n = 0
    for rel in sorted((rec.get("files") or {})):
        if not rel.startswith(prefix):
            continue
        path = rel[len(prefix):]
        if path.startswith(BUILT) or path not in blobs:
            continue
        try:
            with open(os.path.join(s.home, rel), "rb") as f:
                data = f.read()
        except OSError:
            return f"{path} is missing"
        algo = hashlib.sha1 if len(blobs[path]) == 40 else hashlib.sha256
        if algo(b"blob %d\0" % len(data) + data).hexdigest() != blobs[path]:
            return f"{path} isn't {sha[:12]}'s"
        n += 1
    return None if n else "installed.json lists none of the commit's files"


def recovering(s):
    """Whether the 2026-12-04 incident's recovery hold is in the state folder beside the sync hold (docs/recovery.md):
    until its Jobs on, no doctor lets go of the sync hold, whichever release is installed (a rolled-back restored one
    too). Can't say where: held."""
    try:
        return os.path.exists(os.path.join(os.path.dirname(hold_paths(s)[1]), "recovery-hold"))
    except Refused:
        return True


def doctor(s):
    """`shepherdr doctor` (the installed one), without the hold variable: it lets go of the sync hold once the install
    is whole; with it while the incident's recovery holds (recovering). Its words stay private: only whether it
    passed comes back."""
    cli = os.path.join(s.share, "bin", "shepherdr")
    env = {k: v for k, v in os.environ.items() if k != "SHEPHERDR_KEEP_SYNC_HOLD"}
    if recovering(s):
        env[HOLD_VAR] = "1"   # the installer's own hold goes to its side file; sync-hold stays for `reconcile done`
    argv = [cli, "doctor"] + ([] if s.live else ["--root", s.home])
    code, _, _ = run(argv, env=env, timeout=600)
    return None if code == 0 else "shepherdr doctor didn't pass"


def health(p, run_key, folder, repo, sha, live=True, hostname=None, tag=None, sleep=time.sleep):
    """`health <sha>` on the candidate. Pass: the candidate is the baseline, its install is counted, and (live) its
    tag is pushed. Fail: roll back. The agent hook files changed: broken, both kept for the person."""
    s = site(p, live, hostname)
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        phase, ins = st.get("phase"), dict(st.get("install") or {})
    if phase != "installed" or ins.get("sha") != sha:
        raise Refused(f"health runs on the installed candidate (phase {phase or 'none'}, "
                      f"candidate {str(ins.get('sha'))[:12]})", outcome="stop")
    if ins.get("passed"):
        # health passed and only its tag is pending: never the lines (or doctor) again
        return passed(p, s, run_key, folder, repo, sha, ins.get("health") or [], live if tag is None else tag)
    res = health_result(s, s.folder, sha, ins, ins.get("update"), candidate=True, sleep=sleep)
    failed, words = res.failed, res.record
    if failed and failed[0] == "hooks":
        with state.locked(p) as st:
            st["install"] = dict(st.get("install") or {}, health=words, broken="hooks")
            quarantine(p, st, sha, "health: an agent's hook file changed")
            state.set_phase(st, "broken")
        raise Refused(f"an agent's hook file changed during the install ({failed[1]}): nothing undoes it; the person "
                      "looks", outcome="unknown", kind="hooks", alert=f"{failed[1]} during the Shepherdr install",
                      lines=words)
    if failed:
        with state.locked(p) as st:
            st["install"] = dict(st.get("install") or {}, health=words,
                                 failed=st.get("install", {}).get("failed") or f"health ({step_words(*failed)})")
            channel.unmark(p, sha)    # a channel's: at once, before the rollback or whatever happens next (#848)
        raise Refused(f"health failed at {failed[0]}: {failed[1]}", outcome="rollback", next="rollback", lines=words)
    with state.locked(p) as st:
        st["install"] = dict(st.get("install") or {}, health=words, passed=True)
        channel.passed(p, st, sha)     # a channel's: now a way back (Root.last_healthy takes only these, #848)
    return passed(p, s, run_key, folder, repo, sha, words, live if tag is None else tag)


def passed(p, s, run_key, folder, repo, sha, words, want_tag):
    """Health passed: the tag (live), then the candidate is the baseline. A tag that can't be pushed keeps the phase
    installed with the pass recorded, so the next health call (or run) retries only the tag."""
    rec = record(s) or {}
    if s.channel:
        rec = dict(rec, version=channel.version(s, sha), whole=True)
    pushed = None
    if want_tag:
        prefix = channel.tag_prefix(s.channel)
        pushed = push_tag(repo, sha, rec.get("version"), prefix)
        if not pushed:
            raise Refused(f"health passed, but the tag {prefix}-{rec.get('version')}-<n> couldn't be pushed: call health "
                          "again (it retries only the tag)", outcome="wait", next="health", lines=words)
    with state.locked(p) as st:
        held = [dict(h) for h in st.get("held") or []]
    # a held record whose release this healthy install carries is over: no 24-hour question about it any more
    over = [h.get("blocker") for h in held
            if state.SHA.match((h.get("release") or {}).get("sha") or "") and is_ancestor(repo, h["release"]["sha"], sha)]
    with state.locked(p) as st:
        before = (st.get("baseline") or {}).get("sha")
    from . import merged
    titles = merged.install_titles(repo, sha, before)       # what it brought, for CI's words to the person
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        for blocker in over:
            state.clear_held(st, blocker)
        st["install"] = dict(st.get("install") or {}, health=words, tag=pushed)
        st["baseline"] = {"sha": sha, "branch": None, "version": rec.get("version"), "source": s.p.show(s.folder),
                          "at": rec.get("at"), "whole": rec.get("whole"), "installed": state.stamp(), "tag": pushed}
        r = st.get("run") or {}
        st["installs"] = (st.get("installs") or [])[-(state.KEEP - 1):] + [
            {"sha": sha, "version": rec.get("version"), "at": state.stamp(), "tag": pushed,
             "run": r.get("key"), "path": r.get("path")}]
        if r.get("path") == PROMOTE:
            from . import promote
            promote.promoted(st, sha, "installed", tag_stable=pushed, installed=state.stamp())
        if r.get("path") == OURS:
            merged.track(st, sha, rec.get("version"), pushed, r.get("key"), titles)    # CI on main reports after it
        else:
            # a release sync's install passed main's checks before it went in: a point the person can go back to
            st["recovery"] = {"sha": sha, "version": rec.get("version"), "tag": pushed, "at": state.stamp()}
        state.set_phase(st, "healthy")
    return {"outcome": "installed", "version": rec.get("version"), "tag": pushed, "lines": words, "held_over": over}


def push_tag(repo, sha, version, prefix=channel.STABLE_TAG):
    """`<prefix>-<version>-<n>` on that commit (`ours-…` for Stable; a channel's own prefix, channel.tag_prefix, so it
    never takes a number from Stable's sequence), pushed to the fork: n is one more than the highest the fork has for
    that prefix and version, or the fork's existing one on this commit (a push that landed but said it failed). Only
    after health passed. None when it couldn't be pushed."""
    if not version:
        return None
    ok, out, _ = git(repo, "ls-remote", "--tags", "origin", f"refs/tags/{prefix}-{version}-*", timeout=120)
    if not ok:
        return None
    tags = [(m.group(1), int(m.group(2))) for m in
            re.finditer(rf"^([0-9a-f]+)\trefs/tags/{re.escape(prefix)}-{re.escape(version)}-(\d+)$", out, re.M)]
    mine = sorted(n for at, n in tags if at == sha)
    if mine:
        return f"{prefix}-{version}-{mine[0]}"
    name = f"{prefix}-{version}-{max((n for _, n in tags), default=0) + 1}"
    ok, _, _ = git(repo, "push", "--quiet", "origin", f"{sha}:refs/tags/{name}", timeout=300)
    return name if ok else None


# --- rollback ---

def rollback(p, run_key, folder, live=True, hostname=None, env=None, now=time.time, sleep=time.sleep,
             unattended=False):
    """`rollback`: back to the baseline, verified by health on it. Called again (phase rolling-back) it resumes: the
    checkout, the ask or the outcome, whichever comes next.

    unattended (the watchdog, dmalis/shepherdr#738): before the baseline's update is asked for, the baseline's own
    installer is run on copies of the agents' hook files, as install's check runs the candidate's; one it would write
    holds the rollback for the person, nothing moved. The watchdog never has an agent's settings written."""
    s = site(p, live, hostname)
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        phase, ins, rb = st.get("phase"), dict(st.get("install") or {}), dict(st.get("rollback") or {})
        cand, base = st.get("candidate"), dict(st.get("baseline") or {})
    if phase == "rolling-back" and rb.get("recover"):
        # a recover that died on the way (the walk resumes rolling-back with rollback): it goes on as a recover
        return recover(p, run_key, folder, live=live, hostname=hostname, env=env, now=now, sleep=sleep)
    if phase not in ("installing", "installed", "rolling-back") or not ins.get("sha") or ins.get("sha") != cand:
        raise Refused(f"nothing to roll back (phase {phase or 'none'})", outcome="stop")
    base_sha = ins.get("baseline") or base.get("sha")
    if s.channel and not base_sha and phase != "rolling-back":
        if ins.get("passed"):
            raise Refused("health passed on the candidate (its tag is pending): run health, not rollback",
                          outcome="stop")
        # no baseline was recorded, but the run's installer may have finished an earlier release itself: the channel's
        # own record, read again now, is what it runs, and the rollback goes back to that
        seen = channel.healthy_now(s, cand)
        if not seen:
            return channel.first_rollback(p, s, cand, ins)
        base_sha, base = seen["sha"], seen
        with state.locked(p) as st:
            state.owns_lease(st, run_key, folder)
            st["baseline"] = dict(seen, captured=state.stamp(), adopted=True)
    unsent, read = never_sent(s, rb.get("ask"), "rollback", now) if phase == "rolling-back" else (False, None)
    if unsent == "late":
        why = f"the rollback's update has no outcome: {LATE}"
        broken(p, cand, base_sha, "the rollback's update", why=why)
        raise Refused(why, outcome="broken")
    if unattended and (not rb.get("ask") or unsent):
        try:
            changed = hooks_would_change(s, s.folder, base_sha)
        except Refused as e:
            changed, why = None, e.why
        if changed or changed is None:
            words = " and ".join(HOOK_NAMES[f] for f in changed) if changed else None
            raise Refused((f"the baseline's update would write {words}" if words else
                           f"whether the baseline's update writes an agent's hook file can't be told ({why})") +
                          ": the person runs the rollback; nothing moved", outcome="held", kind="hooks", gate="hooks")
    if phase != "rolling-back":
        if ins.get("passed"):
            raise Refused("health passed on the candidate (its tag is pending): run health, not rollback",
                          outcome="stop")
        if phase == "installing" and ins.get("ask"):
            u = update_status(s, ins["ask"]["task"], ins["ask"]["folder"])
            if u is None or (u.get("state") == "running" and (u.get("at") or 0) >= ins["ask"]["asked"]):
                raise Refused("the candidate's update may still be running: install reads its outcome first",
                              outcome="stop")
        why = rollback_checks(s, run_key, folder, cand, base_sha, env)
        if why:
            # nothing switched: `current` stays on the candidate, which broken's quarantine unmarks (a channel's)
            broken(p, cand, base_sha, f"rollback refused: {why}")
            raise Refused(f"the rollback can't start: {why}; nothing moved", outcome="broken")
        with state.locked(p) as st:
            state.set_phase(st, "rolling-back")
            st["rollback"] = rb = {"sha": base_sha, "from": cand, "at": state.stamp(), "ask": None, "update": None}
    if not rb.get("ask"):
        if not folder_at(s, cand, base_sha):
            broken(p, cand, base_sha, "the install folder changed during the rollback")
            raise Refused("the install folder is at neither the candidate nor the baseline, or has changes: "
                          "someone else's change; nothing moved", outcome="broken")
        try:
            hold_sync(s)    # the install's hold stays through the rollback: the healthy baseline's doctor lets go
        except Refused:
            pass            # it is already there; never a reason to leave the failed candidate installed
        if not rb.get("down"):
            rb = dict(rb, down=fenced_down(p, s, cand, base_sha))
        if not checkout(s, base_sha):
            broken(p, cand, base_sha, "the rollback's checkout")
            raise Refused(f"the install folder can't be checked out at the baseline {base_sha[:12]}",
                          outcome="broken")
        rb = dict(rb, ask=ask_once(p, s, "rollback", run_key, folder))
    elif unsent:
        # dmalis/shepherdr#738: the ask was recorded, then its call died before it was made: an update older than the
        # ask isn't this one's failure. Made now, once, after rollback's own checks again
        why = rollback_checks(s, run_key, folder, cand, base_sha, env)
        if not why and not folder_at(s, base_sha):
            why = "the install folder isn't at the baseline it was checked out at"
        if why:
            raise Refused(f"the rollback stopped before its update was asked for, and now {why}: nothing was asked; "
                          "the person looks", outcome="unknown", gate="resume")
        rb = dict(rb, ask=ask_once(p, s, "rollback", run_key, folder))
    # never_sent's read, when it found this ask's update, is the first look: one more read failing there broke a
    # rollback whose update was still running (#739)
    got, seen = read_outcome(s, rb["ask"], now=now, sleep=sleep, first=read)
    if got == "wait":
        raise still("the rollback's update", seen, "rollback")
    with state.locked(p) as st:
        st["rollback"] = dict(st.get("rollback") or {}, update=seen)
    if got != "ok":
        why = f"the rollback's update {no_outcome(got, seen)}"
        if rb.get("down"):
            why += "; the store was taken back to the baseline's layout and its fence stays up (no owner starts)"
        broken(p, cand, base_sha, "the rollback's update", why=why)
        raise Refused(why, outcome="broken", update=seen)
    if rb.get("down") and not s.channel:
        down.finish(tasks_module)   # the tag changed: the journal gone and the fence lifted, before health's --ensure
    crossed = s.live and not s.channel and crossed_rename(s.folder, base_sha, cand)
    # back before upstream's rename: the running terminals' task labels as the baseline reads them, before its health
    labels = restore_labels(s) if crossed else None
    res = health_result(s, s.folder, base_sha, ins, seen, candidate=False, sleep=sleep)
    mcp, mcp_file = [], None
    if crossed:
        # the agents' MCP servers the move registered behind the new tool stay so: each named with its state, for the
        # person (the Assistant's call on #733); before and after only in an owner-only file
        try:
            since = calendar.timegm(time.strptime(str(ins.get("at")), "%Y-%m-%dT%H:%M:%SZ")) - 1
        except ValueError:
            since = 0
        mcp, mcp_file = registrations_now(s, p, kept_registrations(s, since))
        res = Result(list(res.lines) + [("labels", *labels),
                                       ("mcp", *registrations_line(mcp, mcp_file and p.show(mcp_file)))])
    failed, words = res.failed, res.record
    if failed:
        broken(p, cand, base_sha, f"health on the baseline ({step_words(*failed)})", health=words)
        said = f"health on the baseline failed at {failed[0]}: {failed[1]}"
        if s.channel:       # the fallback it activated failed doctor too: stopped by the installing runner (#846)
            said = channel.held_stopping(s, run_key, folder, said)
        with state.locked(p) as st:     # the hand-in tells it (gate.finish): the reason, and the task by its title
            st["rollback"] = dict(st.get("rollback") or {}, why=said, titles={"from": channel.title(s, cand)})
        raise Refused(said, outcome="broken", lines=words)
    # the words name the merged tasks, a channel's never a commit (channel.rolled_back_words)
    titles = {"from": channel.title(s, cand), "back": channel.title(s, base_sha)}
    with state.locked(p) as st:
        step = (st.get("install") or {}).get("failed") or "health"
        st["rollback"] = dict(st.get("rollback") or {}, health=words, **({"titles": titles} if titles else {}),
                              **({"mcp": mcp, "mcp_file": p.show(mcp_file)} if mcp else {}))
        quarantine(p, st, cand, step)
        channel.passed(p, st, base_sha)     # its health, doctor too, passed again just now
        if (st.get("run") or {}).get("path") == PROMOTE:
            from . import promote
            promote.promoted(st, cand, "rolled-back", step=step)
        state.set_phase(st, "rolled-back")
    return {"outcome": "rolled-back", "baseline": base_sha, "quarantined": cand, "lines": words,
            **({"mcp": mcp, "mcp_file": p.show(mcp_file)} if mcp else {}),
            "report": (channel.rolled_back_words(s.channel, titles, step) + " It is quarantined." if s.channel
                       else report(ins, base, step, titles))}


def stand_down(p, run_key, folder, live=True, hostname=None, sleep=time.sleep):
    """dmalis/shepherdr#738 review, the watchdog's: an install whose run stopped before anything moved (phase
    installing, no update asked, the install folder clean at the baseline and installed.json still the baseline's,
    from before this install began) has nothing to restore. Health on the baseline as it stands, its doctor letting go
    of the sync hold the install wrote: no update asked, nothing restarted, nothing quarantined (the candidate was
    never tried, and the next run may install it). Healthy, the phase is rolled-back with `untouched`. -> its result,
    or None when the install isn't untouched (rollback is then the step). Health failing on the untouched baseline is
    refused, nothing moved: the person looks."""
    s = site(p, live, hostname)
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        phase, ins, cand = st.get("phase"), dict(st.get("install") or {}), st.get("candidate")
        base = dict(st.get("baseline") or {})
    base_sha = ins.get("baseline") or base.get("sha")
    if phase != "installing" or ins.get("ask") or not ins.get("sha") or ins.get("sha") != cand or not base_sha:
        return None
    if not folder_at(s, base_sha):
        return None
    rec = record(s) or {}
    rec_at = stamp_epoch(rec.get("at"))
    if (rec.get("version") != version_at(s.folder, base_sha) or not same_path(rec.get("source"), s.folder)
            or rec.get("whole") is not True or rec_at is None):
        return None
    pictured = (ins.get("before") or {}).get("record")
    if pictured:
        # installed.json as install's before-picture saw it, byte for byte: no update has rewritten it since
        if record_hash(s) != pictured:
            return None
    else:
        # an install begun before the picture kept it: written before the phase opened (a second's resolution)
        try:
            if rec_at >= state.parse_stamp(ins.get("at")):
                return None
        except (TypeError, ValueError):
            return None
    res = health_result(s, s.folder, base_sha, ins, {"at": rec_at * 1000}, candidate=False, sleep=sleep)
    failed, words = res.failed, res.record
    if failed:
        raise Refused(f"the install stopped before anything moved, but health on the baseline failed at {failed[0]}: "
                      f"{failed[1]}; nothing moved, the person looks", outcome="unknown", gate="untouched",
                      lines=words)
    with state.locked(p) as st:
        state.owns_lease(st, run_key, folder)
        if st.get("phase") != "installing" or (st.get("install") or {}).get("ask"):
            raise Refused("the state moved meanwhile; nothing moved", outcome="stop")
        state.set_phase(st, "rolling-back")
        st["rollback"] = {"sha": base_sha, "from": cand, "at": state.stamp(), "ask": None, "update": None,
                          "untouched": True, "health": words}
        state.set_phase(st, "rolled-back")
    return {"outcome": "rolled-back", "baseline": base_sha, "untouched": True, "quarantined": None, "lines": words}


def fenced_down(p, s, cand, base_sha):
    """The fenced rollback's down steps (down.py), before the checkout: what moved, or None when the tag reads this
    store's layout (or nothing in it needs a step). One that stops is broken: with nothing moved, the fence is lifted
    and the service started again; after a swap, the fence and the journal stay for the person."""
    if s.channel or not s.live:
        # a channel's store: its own task (the archive's switch stays shut until then). A scratch root (the rehearsal)
        # keeps the real HOME, so the store this process's shepherdr_task names isn't the site's: never touched
        return None
    try:
        out = down.run(tasks_module, s.folder, base_sha, lambda: stop_writers(s),
                       why=f"rolling back to {base_sha[:12]}")
    except down.Stopped as e:
        if not e.moved and s.live:
            start_service()
        broken(p, cand, base_sha, "the rollback's down step", why=str(e))
        raise Refused(f"the rollback's down step stopped: {e}" + ("; nothing moved" if not e.moved else
                      "; its fence stays up and its journal is kept: the person looks"), outcome="broken")
    if out:
        with state.locked(p) as st:
            st["rollback"] = dict(st.get("rollback") or {}, down=out)
    return out


STOP_WAIT_S = 30        # a writer's wait to stop before it is killed (the fenced rollback's)


def _unit_up():
    if sys.platform == "darwin":
        return run(["launchctl", "print", f"gui/{os.getuid()}/dev.shepherdr.service"], timeout=10)[0] == 0
    return run(["systemctl", "--user", "is-active", "--quiet", "shepherdr.service"], timeout=10)[0] == 0


def start_service():
    if sys.platform == "darwin":
        plist = os.path.expanduser("~/Library/LaunchAgents/dev.shepherdr.service.plist")
        run(["launchctl", "bootstrap", f"gui/{os.getuid()}", plist], timeout=30)
    else:
        run(["systemctl", "--user", "start", "shepherdr.service"], timeout=30)


def stop_writers(s, sleep=time.sleep):
    """The fenced rollback's stop, never trusting a writer to stop (rebuild.md, "Which way"): the service's unit (the
    real home's) stopped and waited for; the owner's terminal killed, its pid waited for, then killed by signal.
    down.Stopped when either still runs."""
    def waited(alive):
        end = clock() + STOP_WAIT_S
        while alive() and clock() < end:
            sleep(0.5)
        return not alive()
    if s.live:
        if sys.platform == "darwin":
            run(["launchctl", "bootout", f"gui/{os.getuid()}/dev.shepherdr.service"], timeout=30)
        else:
            run(["systemctl", "--user", "stop", "shepherdr.service"], timeout=60)
        if not waited(_unit_up):
            raise down.Stopped("the Shepherdr service didn't stop")
    sched = tasks_module("scheduler")
    path = os.path.join(tasks_module("base").STORE, ".scheduler.json")
    pid = sched.record(path).get("pid")
    alive = lambda: sched.record(path)["alive"]   # noqa: E731
    if s.live:
        sched.run(["hc", "kill", sched.SCHEDULER])
    if not waited(alive) and isinstance(pid, int):
        try:
            os.kill(pid, 9)
        except OSError:
            pass
        if not waited(alive):
            raise down.Stopped(f"the task owner (pid {pid}) didn't stop")


def rollback_checks(s, run_key, folder, cand, base_sha, env=None):
    """Rollback's own checks before it moves anything: None, or why not."""
    if s.live and not s.channel and base_sha:
        try:
            down.plan(tasks_module, s.folder, base_sha)    # a layout with no down step: said before anything is fenced
        except down.Stopped as e:
            return str(e)
    if s.channel:
        if not folder_at(s, cand, base_sha):
            return "the channel's checkout has changes"
        if not base_sha or not git(s.folder, "cat-file", "-e", f"{base_sha}^{{commit}}")[0]:
            return "the baseline commit isn't in the channel's checkout"
        return channel.may_ask(s, run_key, folder, s.folder, base_sha) if s.live else None
    try:
        updater(s)
        installed_cli(s)
        recorded_source(s)
    except Refused as e:
        return e.why
    if not folder_at(s, cand, base_sha):
        return "the install folder is at neither the candidate nor the baseline, or has changes"
    if not base_sha or not git(s.folder, "cat-file", "-e", f"{base_sha}^{{commit}}")[0]:
        return "the baseline commit isn't in the install folder"
    if s.live:
        why = may_ask(run_key, folder, env)
        if why:
            return why
    return None


def quarantine(p, st, sha, step):
    """A commit that failed, quarantined (state.quarantine); a channel's release also stops being healthy at once
    (channel.unmark), so it is never run, taken as the baseline or fallen back to (dmalis/shepherdr#848)."""
    state.quarantine(st, sha, step)
    channel.unmark(p, sha)


def broken(p, cand, base_sha, step, health=None, why=None):
    """Unknown: rollback failed. Both SHAs quarantined; the lease stays; only the person clears the phase. `why`: the
    update's own words, in fixed words, for finish's alert (#739 review)."""
    with state.locked(p) as st:
        if cand:
            quarantine(p, st, cand, (st.get("install") or {}).get("failed") or step)
        if base_sha:
            quarantine(p, st, base_sha, step)
        st["rollback"] = dict(st.get("rollback") or {}, failed=step, **({"health": health} if health else {}),
                              **({"why": why} if why else {}))
        state.set_phase(st, "broken")


# --- recover: back to the recovery point after a healthy install (dmalis/shepherdr#619) ---

RECOVER_STEP = "its later use (recover)"     # the quarantine's step for the install the person went back from


def recover(p, run_key, folder, live=True, hostname=None, env=None, now=time.time, sleep=time.sleep, point=None,
            step=None):
    """`recover`: back to the recovery point (the newest install whose CI passed, st["recovery"]), after an install
    that passed health and broke later. Rollback's steps aimed at that SHA: its checks first (a refusal moves
    nothing and leaves the phase as it was), the install folder checked out at it, the update asked from the run's
    own terminal, health on it. Health passing makes it the baseline and quarantines the install it left; anything
    else is broken, as for rollback.

    `point` ({sha, version, tag}): another target than the recovery point, Stable's back to the install before its
    last promote (tools/sync/promote.py): its store goes to that tag's layout first by the rollback's fenced down
    steps, so the records written since are kept; `step` is what the quarantine of the install it left says. It starts no task: only the run's terminal and update-shepherdr, and health's
    tasks line lists a scratch store. Called again (phase rolling-back, a recover under way) it resumes, its checks
    and the sync hold again before anything moves.

    The run is any open run of a schedule that may update, from its own terminal: one whose finish let go of the
    lease too (a later break). A free lease is taken as the folder moves and let go once it is rolled back; another
    run's open lease refuses it. A done run can't ask for the update: refused, nothing moved."""
    s = site(p, live, hostname)
    with state.locked(p) as st:
        if st.get("lease"):
            state.owns_lease(st, run_key, folder)
        phase, rb = st.get("phase"), dict(st.get("rollback") or {})
        back = point is not None
        point, base = dict(point if back else st.get("recovery") or {}), dict(st.get("baseline") or {})
        bad = state.quarantined(st, point.get("sha"))
    resumed = phase == "rolling-back" and rb.get("recover")
    if resumed:
        with state.locked(p) as st:
            state.owns_lease(st, run_key, folder)
    else:
        if phase not in state.FINAL and phase is not None:
            raise Refused(f"the phase is {phase}: finish that first (preflight says where to resume); nothing moved",
                          outcome="stop")
        target, left = point.get("sha"), base.get("sha")
        if not state.SHA.match(target or ""):
            raise Refused("no recovery point is recorded (no install has passed CI yet); nothing moved",
                          outcome="stop", gate="recovery")
        if target == left:
            raise Refused(f"the recovery point {target[:12]} ({point.get('version')}) is already installed; "
                          "nothing moved", outcome="stop", gate="recovery")
        if bad:
            raise Refused(f"the recovery point {target[:12]} is quarantined (it failed at {bad.get('step')}); "
                          "nothing moved", outcome="stop", gate="quarantine")
        before = recover_checks(s, run_key, folder, left, target, env)
        with state.locked(p) as st:
            took = not st.get("lease")
            if took:
                st["lease"] = {"run": run_key, "folder": folder, "at": state.stamp()}
            state.owns_lease(st, run_key, folder)
            if st.get("phase") != phase or (st.get("baseline") or {}).get("sha") != left:
                raise Refused("the state moved meanwhile; nothing moved", outcome="stop")
            # the sync to other machines held before the folder moves (the last healthy doctor let go of it):
            # refused, nothing written or moved
            hold_sync(s)
            state.set_phase(st, "rolling-back")
            st["rollback"] = rb = {"sha": target, "from": left, "recover": True, "version": point.get("version"),
                                   "tag": point.get("tag"), "at": state.stamp(), "before": before, "ask": None,
                                   "update": None, "took_lease": run_key if took else None,
                                   **({"back": True, "step": step or RECOVER_STEP} if back else {})}
        arm_watchdog(p, os.getcwd(), s.live)
    target, left = rb["sha"], rb.get("from")
    unsent, read = never_sent(s, rb.get("ask"), "recover", now) if resumed else (False, None)
    if unsent == "late":
        why = f"the recover's update has no outcome: {LATE}"
        recover_broken(p, left, target, "the recover's update", why=why)
        raise Refused(why, outcome="broken")
    if not rb.get("ask"):
        if not folder_at(s, left, target):
            recover_broken(p, left, target, "the install folder changed during the recover")
            raise Refused("the install folder is at neither the installed commit nor the recovery point, or has "
                          "changes: someone else's change; nothing moved", outcome="broken")
        if resumed:
            # a recover that died before its ask: whoever had the folder or this terminal since, its checks again
            why = recover_resume_checks(s, run_key, folder, rb, env)
            if not why:
                try:
                    hold_sync(s)
                except Refused as e:
                    why = e.why
            if why:
                raise Refused(f"the recover stopped before its update was asked for, and now {why}: nothing was "
                              "asked; the person looks", outcome="unknown", gate="resume")
        if rb.get("back") and not rb.get("down"):
            # Stable's back (promote.py): the store to the older tag's layout first, the records written since kept
            rb = dict(rb, down=fenced_down(p, s, left, target))
        if not checkout(s, target):
            recover_broken(p, left, target, "the recover's checkout")
            raise Refused(f"the install folder can't be checked out at the recovery point {target[:12]}",
                          outcome="broken")
        rb = dict(rb, ask=ask_once(p, s, "rollback", run_key, folder))
    elif unsent:
        # dmalis/shepherdr#738: recorded, then the call died before it was made: made now, once, its checks again
        why = recover_resume_checks(s, run_key, folder, rb, env)
        if not why and not folder_at(s, target):
            why = "the install folder isn't at the recovery point it was checked out at"
        if not why:
            try:
                hold_sync(s)
            except Refused as e:
                why = e.why
        if why:
            raise Refused(f"the recover stopped before its update was asked for, and now {why}: nothing was "
                          "asked; the person looks", outcome="unknown", gate="resume")
        rb = dict(rb, ask=ask_once(p, s, "rollback", run_key, folder))
    got, seen = read_outcome(s, rb["ask"], now=now, sleep=sleep, first=read)     # as rollback's (#739)
    if got == "wait":
        raise still("the recover's update", seen, "recover")
    with state.locked(p) as st:
        st["rollback"] = dict(st.get("rollback") or {}, update=seen)
    if got != "ok":
        why = f"the recover's update {no_outcome(got, seen)}"
        if rb.get("down"):
            why += "; the store was taken back to that tag's layout and its fence stays up (no owner starts)"
        recover_broken(p, left, target, "the recover's update", why=why)
        raise Refused(why, outcome="broken", update=seen)
    if rb.get("down") and not s.channel:
        down.finish(tasks_module)   # the tag changed: the journal gone and the fence lifted, as rollback's
    was = (rb.get("before") or {}).get("hooks") or {}
    now_h = hook_shas(s)
    changed = [f for f in HOOK_FILES if now_h.get(f) != was.get(f)]
    if changed:
        # as install's health: a changed hook file is the person's to look at, and nothing undoes it
        words = ", ".join(HOOK_NAMES[f] for f in changed)
        recover_broken(p, left, target, "health on the recovery point: an agent's hook file changed",
                       health=[{"line": "hooks", "ok": False, "why": f"changed: {words}"}])
        raise Refused(f"an agent's hook file changed during the recover (changed: {words}): nothing undoes it; the "
                      "person looks", outcome="broken", kind="hooks",
                      alert=f"changed: {words} during the Shepherdr recover")
    res = health_result(s, s.folder, target, {"before": rb.get("before") or {}}, seen, candidate=False, sleep=sleep)
    failed, words = res.failed, res.record
    if failed:
        recover_broken(p, left, target, f"health on the recovery point ({step_words(*failed)})", health=words)
        raise Refused(f"health on the recovery point failed at {failed[0]}: {failed[1]}", outcome="broken",
                      lines=words)
    rec = record(s) or {}
    with state.locked(p) as st:
        st["rollback"] = dict(st.get("rollback") or {}, health=words)
        st["baseline"] = {"sha": target, "branch": None, "version": rec.get("version"), "source": s.p.show(s.folder),
                          "at": rec.get("at"), "whole": rec.get("whole"), "installed": state.stamp(),
                          "tag": rb.get("tag")}
        if left:
            quarantine(p, st, left, rb.get("step") or RECOVER_STEP)
        channel.passed(p, st, target)
        r = st.get("run") or {}
        st["installs"] = (st.get("installs") or [])[-(state.KEEP - 1):] + [
            {"sha": target, "version": rec.get("version"), "at": state.stamp(), "tag": rb.get("tag"),
             "run": run_key, "path": "back" if rb.get("back") else "recover"}]
        state.set_phase(st, "rolled-back")
        if rb.get("took_lease") == run_key and (st.get("lease") or {}).get("run") == run_key:
            state.release_lease(st, run_key, folder)    # it was free when the recover began: free again
    return {"outcome": "rolled-back", "baseline": target, "version": rec.get("version"), "tag": rb.get("tag"),
            "quarantined": left, "lines": words}


def recover_checks(s, run_key, folder, left, target, env=None):
    """Recover's checks before it moves anything, as install's and rollback's: the updater, the CLI and the recorded
    source; the install folder clean at the installed baseline; the recovery point's commit in it; its installer would
    write no agent's hook file (install's hooks check); (live) the ask allowed. Returns health's before-picture, or
    raises Refused with nothing moved."""
    updater(s)
    installed_cli(s)
    recorded_source(s)
    head, _, clean = folder_head(s)
    if not clean:
        raise Refused("the install folder has uncommitted changes; nothing moved", outcome="stop", gate="folder")
    if not left or head != left:
        raise Refused(f"the install folder is at {str(head)[:12]}, not the installed baseline {str(left)[:12]}: "
                      "someone moved it; nothing moved", outcome="stop", gate="folder")
    if not git(s.folder, "cat-file", "-e", f"{target}^{{commit}}")[0]:
        raise Refused(f"the recovery point {target[:12]} isn't in the install folder; nothing moved", outcome="stop",
                      gate="folder")
    changed = hooks_would_change(s, s.folder, target)
    if changed:
        raise Refused("the update would write " + " and ".join(HOOK_NAMES[f] for f in changed) +
                      ": the person runs that update themselves", outcome="held", kind="hooks", gate="hooks",
                      files=changed)
    if s.live:
        why = may_ask(run_key, folder, env)
        if why:
            raise Refused(why, outcome="held", kind="permission", gate="permission")
    before = {"hooks": hook_shas(s)}
    if s.live:
        # a broken install may not list its Assistants: then health checks only that they can be listed afterwards
        before["assistants"] = assistants() or []
    return before


def recover_resume_checks(s, run_key, folder, rb, env=None):
    """Before a resumed recover moves the folder or asks: the updater, the CLI and the source; the agents' hook files
    as its checks found them and still none its update would write; (live) the ask allowed from this terminal. None,
    or why not."""
    try:
        updater(s)
        installed_cli(s)
        recorded_source(s)
    except Refused as e:
        return e.why
    was = (rb.get("before") or {}).get("hooks")
    if not was or hook_shas(s) != was:
        return "an agent's hook file changed since the recover's checks"
    try:
        changed = hooks_would_change(s, s.folder, rb.get("sha"))
    except Refused as e:
        return e.why
    if changed:
        return "the update would write " + " and ".join(HOOK_NAMES[f] for f in changed)
    if s.live:
        return may_ask(run_key, folder, env)
    return None


def recover_broken(p, left, target, step, health=None, why=None):
    """The recover failed: as rollback's broken, both SHAs quarantined (the install it left and the recovery point),
    the lease kept, and only the person clears the phase."""
    with state.locked(p) as st:
        if left:
            quarantine(p, st, left, RECOVER_STEP)
        quarantine(p, st, target, step)
        st["rollback"] = dict(st.get("rollback") or {}, failed=step, **({"health": health} if health else {}),
                              **({"why": why} if why else {}))
        state.set_phase(st, "broken")


def report(ins, base, step, titles=None):
    """The pipeline issue's comment, in fixed words from the state (public-check still runs on it): the merged task
    by its title when the checkout has a public one, with the version and the commit."""
    task = (titles or {}).get("from")
    return (f"The install of {f'“{task}”, ' if task else ''}{ins.get('version') or 'the candidate'} "
            f"({str(ins.get('sha'))[:12]}) failed at {step}. "
            f"Rolled back to {ins.get('base_version') or base.get('version') or 'the baseline'} "
            f"({str(ins.get('baseline') or base.get('sha'))[:12]}), verified healthy. The failed commit is "
            "quarantined.")
