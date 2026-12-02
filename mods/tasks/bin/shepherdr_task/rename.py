"""Shepherdr's own names said "herdr-" until 3.2.27 (herdr-task, <herdr-news>, the label herdr.task, HERDR_*, ...): Herdr's
name, which made them look like Herdr's. From 3.2.27 they all say "shepherdr-". This moves a machine over, once, by itself:
the installer runs it on install and update (with agents=False: the service restarts right after), and shepherdr-task on
its first start after a sync brought the new copy (a machine that only runs tasks), then on each scheduler round until
nothing old is left.

What it changes, each step safe to run again, backed up first (state/rename-backup/<time>/) and logged
(state/rename.log, and the journal state/rename.json):

  ~/.local/bin/herdr-<tool>        removed (and old .bak copies). While an agent started before the update still runs
                                   (its permission hook and its commands name the old tool), each is a small stand-in
                                   that runs shepherdr-<tool> with its HERDR_* variables as SHEPHERDR_*; it goes once
                                   those agents have restarted.
  ~/.local/share/herdr/            (a task-only machine's synced tools) moved to ~/.local/share/shepherdr-tools/
  herdr-core's templates folder    the old names in our role instructions (also ones the person changed) rewritten
  Shepherdr's task store           pending news, sent news, kept messages: the old tags rewritten; a task's progress
                                   "by" mark; old argv words in task records
  live terminals (Shepherdr's      each herdr.* label set again as shepherdr.*; the old scheduler terminal
  herdr-core session)              (herdr-automations) ended, so shepherdr-automations takes over
  agent-browser                    the sessions named herdr-* closed (their profiles are kept: sign-ins stay)
  Claude Code and Codex            MCP servers the person put behind herdr-mcp (user and local scope) registered again
                                   behind shepherdr-mcp, through their own CLIs (`claude mcp remove|add-json`,
                                   `codex mcp remove|add`); a project's .mcp.json or .codex/config.toml in a space's
                                   folder gets the one word changed (left for the person to commit). One removed but
                                   not added again is put back as it was, or kept in state/rename-mcp-pending.json
                                   (owner-only) for the next run; the log names servers only (#734)

agents_pass() (the scheduler, every round while any is left): an agent started before the update is restarted on its
own conversation once it is idle (a task: `shepherdr-task switch --when-idle`; an Assistant: revive's restart), with a
note naming the new commands. leftovers() lists whatever old name of ours is still on this machine: `shepherdr doctor`,
the service's start and test/test_repo.py's check use it.

Standalone on purpose (like layout.py): the installer imports it from the source it installs. The old names live here,
in core/legacy-names.js (reading old session logs) and in the changelog only: test/test_repo.py checks that."""

import datetime
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager

TOOLS = ("task", "artifact", "secret", "browser", "desktop", "mcp")
OLD = "herdr"                 # the old prefix: herdr-<tool>, herdr.<label>, <herdr-<tag>>, HERDR_<VAR>
NEW = "shepherdr"
OLD_TOOLS_HOME = os.path.join(".local", "share", "herdr")
NEW_TOOLS_HOME = os.path.join(".local", "share", "shepherdr-tools")
OLD_SCHEDULER = "herdr-automations"
TEMPLATES = os.path.join(".config", "herdr-core", "templates")   # herdr-core's own folder: its name stays
NOTE = ("Shepherdr renamed its tools: herdr-task is now shepherdr-task (likewise herdr-artifact, herdr-secret, "
        "herdr-browser, herdr-desktop and herdr-mcp: shepherdr-artifact, shepherdr-secret, shepherdr-browser, "
        "shepherdr-desktop, shepherdr-mcp), its tags say shepherdr- (<shepherdr-news>, <shepherdr-github>, ...) and its "
        "labels shepherdr. (shepherdr.task, shepherdr.role, ...). Use only the new names from now on, also where your "
        "brief or instructions still show the old ones; everything else stays as it was. No reply needed.")

# Old names of ours, in text: a tool, a tag, a label, a variable (never herdr-core, the Herdr app or herdr.dev, nor a
# person's own folder that happens to start with herdr-, like ~/dev/herdr-projects)
_TOOL = re.compile(r"\b" + OLD + r"-(" + "|".join(TOOLS) + r"|automations)(?![\w-])")
# the repo's own check (test/test_repo.py) is stricter: in Shepherdr's code any herdr-<word> but Herdr's is ours
_TOOL_ANY = re.compile(r"\b" + OLD + r"-(?!core\b|core-|app\b|window-after)([a-z][a-z0-9-]*)")
_TAG = re.compile(r"(</?|&lt;/?)" + OLD + r"-(?!core\b|app\b)")
_LABEL = re.compile(r"\b" + OLD + r"\.(?!dev\b)(?=[a-z])")
_VAR = re.compile(r"\b" + OLD.upper() + r"_(?!APP_HOME|RELEASES_URL)(?=[A-Z])")
_TOOLS_DIR = re.compile(r"\.local/share/" + OLD + r"(?=/|\b)(?!-)")
_SNAKE = re.compile(r"\b" + OLD + r"_(task|artifact|secret)\b")


def modern(text, code=False):
    """`text` with every old name of ours in today's words. code: Shepherdr's own source, where every herdr-<word> but
    Herdr's own is ours; else (a person's files, Shepherdr's data) only the exact names: tools, tags, labels, variables."""
    if not isinstance(text, str) or OLD not in text.lower():
        return text
    text = _TAG.sub(r"\1" + NEW + "-", text)
    text = (_TOOL_ANY if code else _TOOL).sub(NEW + r"-\1", text)
    text = _LABEL.sub(NEW + ".", text)
    text = _VAR.sub(NEW.upper() + "_", text)
    text = _TOOLS_DIR.sub(".local/share/" + NEW + "-tools", text)
    return _SNAKE.sub(NEW + r"_\1", text)


def old_in(text, code=False):
    """Whether `text` names something of ours the old way (code: as modern's)."""
    return isinstance(text, str) and modern(text, code) != text


def test_world(env=None):
    env = os.environ if env is None else env
    return bool(env.get("SHEPHERDR_TASK_STORE") or env.get("SHEPHERDR_NO_MIGRATE") or env.get("SHEPHERDR_TASK_SETTINGS"))


# ---- where ----------------------------------------------------------------------------------------------------

class Ctx:
    """One run: the home it works on, its state folder, the backups, the log. hc/cli: how to run hc and the agents'
    CLIs (tests pass fakes); None: not at all."""

    def __init__(self, home=None, state=None, dry=False, hc=True, cli=True, session=None, env=None, store=None):
        self.home = home or os.path.expanduser("~")
        self.env = dict(os.environ if env is None else env)
        if state is None:
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from shepherdr_task import layout
            real = os.path.realpath(self.home) == os.path.realpath(os.path.expanduser("~"))
            w = layout.Where(self.home, None if real else {})   # a scratch home (a test, --root) never reads XDG_*
            state, store = w.roots["state"], store or self.env.get("SHEPHERDR_TASK_STORE") or w.path("tasks")
        self.store = store or os.path.join(state, "tasks")
        self.state = state
        self.dry = dry
        self.session = session or self.env.get("SHEPHERDR_SESSION") or "shepherdr"
        # The real hc and agent CLIs only for the person's real home, outside any test: hc reaches the live core by its
        # socket whatever HOME says, so a test's throwaway home would relabel the person's own agents (fakes, given as
        # functions, always run).
        live = self.real_home() and not test_world(self.env)
        # a throwaway core named on purpose (a try on a scratch home) is safe: never Shepherdr's or the Herdr app's
        throwaway = bool(session) and session not in ("shepherdr", "default", self.env.get("SHEPHERDR_GUARD_SESSION"))
        self.hc_on = hc if callable(hc) or live or throwaway else False
        self.cli_on = cli if callable(cli) or live else False
        self.changed = []      # what it did, in words
        self.left = []         # what's left, and why
        self.stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")

    def real_home(self):
        import pwd
        try:
            real = pwd.getpwuid(os.getuid()).pw_dir
        except KeyError:
            return False
        same = lambda x: bool(x) and os.path.realpath(x) == os.path.realpath(real)
        return same(self.home) and same(self.env.get("HOME") or real)

    def p(self, *rel):
        return os.path.join(self.home, *rel)

    def did(self, line):
        self.changed.append(line)

    def backup(self, path):
        """A copy of `path` (file, link or folder) under state/rename-backup/<time>/, by its place under home."""
        if self.dry or not os.path.lexists(path):
            return
        rel = os.path.relpath(path, self.home) if path.startswith(self.home + os.sep) else path.lstrip(os.sep)
        dest = os.path.join(self.state, "rename-backup", self.stamp, rel)
        n = 1
        while os.path.lexists(dest):   # backed up already in this run: keep both
            dest, n = os.path.join(self.state, "rename-backup", self.stamp, f"{rel}.{n}"), n + 1
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.islink(path):
            if not os.path.lexists(dest):
                os.symlink(os.readlink(path), dest)
        elif os.path.isdir(path):
            shutil.copytree(path, dest, symlinks=True, dirs_exist_ok=True)
        else:
            shutil.copy2(path, dest)

    def hc(self, *args, timeout=30):
        """hc in Shepherdr's own session: (code, stdout)."""
        if not self.hc_on:
            return 1, ""
        if callable(self.hc_on):
            return self.hc_on(*args)
        hc = shutil.which("hc") or self.p(".local", "bin", "hc")
        try:
            r = subprocess.run([hc, *args], env={**self.env, "HC_SESSION": self.session}, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout)
            return r.returncode, r.stdout
        except (OSError, subprocess.SubprocessError):
            return 1, ""

    def cli(self, argv, cwd=None, timeout=60):
        """An agent's own CLI (claude, codex, agent-browser): (code, stdout)."""
        if not self.cli_on:
            return 1, ""
        if callable(self.cli_on):
            return self.cli_on(argv, cwd)
        exe = shutil.which(argv[0], path=os.pathsep.join([self.env.get("PATH", ""), self.p(".local", "bin"),
                                                          "/opt/homebrew/bin", "/usr/local/bin"]))
        if not exe:
            return 127, ""
        try:
            r = subprocess.run([exe, *argv[1:]], cwd=cwd or self.home, env=self.env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout,
                               stdin=subprocess.DEVNULL)
            return r.returncode, r.stdout
        except (OSError, subprocess.SubprocessError):
            return 1, ""


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def _write(path, text):
    tmp = f"{path}.{NEW}-new.{os.getpid()}"
    st = os.stat(path) if os.path.exists(path) else None
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    if st:
        os.chmod(tmp, st.st_mode & 0o7777)
    os.replace(tmp, path)


@contextmanager
def _held(path, lock):
    """dmalis/shepherdr#734: `path` under the lock its writers take (`lock`), so a save confirmed meanwhile is read
    again here, never written over: they wait while this reads, changes and writes it."""
    with open(lock, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _list_lock(path):
    """The task store's own lock for one of its lists (store.lock_path)."""
    return os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".lock")


def _rewrite(c, path, what, lock=None):
    """The old names in one text file in today's words (backed up first). -> whether it changed. `lock`: the lock
    its writers take, held from the read to the write (#734)."""
    text = _read(path)
    if text is None or not old_in(text):
        return False
    if not c.dry:
        with _held(path, lock) if lock else _nothing():
            text = _read(path)   # again, under the lock
            if text is None or not old_in(text):
                return False
            c.backup(path)
            _write(path, modern(text))
    c.did(f"{what}: old names rewritten in {_short(c, path)}")
    return True


@contextmanager
def _nothing():
    yield


def _short(c, path):
    return "~/" + os.path.relpath(path, c.home) if path.startswith(c.home + os.sep) else path


# ---- the old agents (started before the update) ------------------------------------------------------------------

def _terminals(c):
    code, out = c.hc("ls", "--json")
    try:
        ts = (json.loads(out) or {}).get("terminals") if code == 0 else None
    except ValueError:
        ts = None
    full = []
    for t in ts or []:
        code, out = c.hc("get", str(t.get("address")), "--json")
        try:
            k = json.loads(out) if code == 0 else None
        except ValueError:
            k = None
        if isinstance(k, dict) and k.get("address"):
            full.append(k)
    return full


def started_before(k):
    """Whether terminal k (hc get) runs something started with the old names: its command, its template."""
    # SHEP-569: NOTE itself names the old tools, and an agent restarted by agents_pass carries it in its first
    # message, as a takeover's prompt quotes the task's old brief: without this, that agent looked started before and
    # was restarted again every round. So prose (a word with a line break: a prompt, a brief) and NOTE don't count;
    # the commands, hooks and settings Shepherdr passes are one line each.
    words = [str(a).replace(NOTE, "") for a in (k.get("argv") or []) + ((k.get("foreground") or {}).get("argv") or [])
             if "\n" not in str(a)]
    return any(old_in(w) for w in words) or old_in(str(k.get("template") or "")) or k.get("name") == OLD_SCHEDULER


def old_agents(c, terminals=None):
    """The live terminals in Shepherdr's session still running something started with the old names (not the old
    scheduler: that one just goes)."""
    ts = _terminals(c) if terminals is None else terminals
    return [k for k in ts if k.get("state") == "live" and k.get("name") != OLD_SCHEDULER and started_before(k)]


# ---- the steps ---------------------------------------------------------------------------------------------------

def bridge_text(tool):
    return ("#!/bin/sh\n"
            f"# Shepherdr renamed {OLD}-{tool} to {NEW}-{tool} in 3.2.27. This stand-in lasts only while an agent started\n"
            f"# before then still runs (it passes that agent's {OLD.upper()}_* variables on as {NEW.upper()}_*); Shepherdr\n"
            "# removes it once those agents have restarted.\n"
            f"for v in $(env | sed -n 's/^{OLD.upper()}_\\([A-Za-z0-9_]*\\)=.*/\\1/p'); do\n"
            f"  eval \"[ -n \\\"\\${{{NEW.upper()}_$v+x}}\\\" ] || export {NEW.upper()}_$v=\\\"\\${OLD.upper()}_$v\\\"\"\n"
            "done\n"
            f"exec \"$(dirname \"$0\")/{NEW}-{tool}\" \"$@\"\n")


def is_bridge(path):
    return (_read(path) or "").startswith("#!/bin/sh\n# Shepherdr renamed ")


def step_bin(c, bridge):
    """~/.local/bin/herdr-<tool> (and its .bak and half-written copies): gone, or a stand-in while `bridge`."""
    bindir = c.p(".local", "bin")
    for tool in TOOLS:
        new = os.path.join(bindir, f"{NEW}-{tool}")
        for path in sorted(glob.glob(os.path.join(bindir, f"{OLD}-{tool}")) + glob.glob(os.path.join(bindir, f"{OLD}-{tool}.*"))):
            exact = os.path.basename(path) == f"{OLD}-{tool}"
            if exact and bridge and os.path.lexists(new):
                if is_bridge(path) and not os.path.islink(path):
                    continue
                if not c.dry:
                    c.backup(path)
                    os.remove(path)
                    with open(path, "w") as f:
                        f.write(bridge_text(tool))
                    os.chmod(path, 0o755)
                c.did(f"~/.local/bin/{OLD}-{tool}: a stand-in for {NEW}-{tool} until the agents started before the update restart")
                continue
            if exact and bridge and not os.path.lexists(new):
                c.left.append(f"~/.local/bin/{OLD}-{tool} kept: {NEW}-{tool} isn't here yet")
                continue
            if not c.dry:
                c.backup(path)
                os.remove(path)
            c.did(f"removed {_short(c, path)}")


def step_tools_home(c, bridge):
    """A task-only machine's synced tools: ~/.local/share/herdr -> ~/.local/share/shepherdr-tools (its old-named files
    there gone). While `bridge`, the old folder stays as a link to the new one (old agents' hooks name it)."""
    old, new = c.p(OLD_TOOLS_HOME), c.p(NEW_TOOLS_HOME)
    if os.path.isdir(old) and not os.path.islink(old):
        if not c.dry:
            c.backup(old)
            if not os.path.lexists(new):
                os.rename(old, new)
            else:
                # the new copy (a sync wrote it) wins; anything only the old one has comes along
                for top, dirs, files in os.walk(old):
                    for f in files:
                        src = os.path.join(top, f)
                        dest = os.path.join(new, os.path.relpath(src, old))
                        if not os.path.lexists(dest):
                            os.makedirs(os.path.dirname(dest), exist_ok=True)
                            shutil.copy2(src, dest, follow_symlinks=False)
                shutil.rmtree(old)
        c.did(f"moved ~/{OLD_TOOLS_HOME} to ~/{NEW_TOOLS_HOME}")
    if os.path.isdir(new) and not c.dry:
        for top, dirs, files in os.walk(new):
            for f in files:
                if re.match(OLD + r"-(" + "|".join(TOOLS) + r")\b", f):
                    p = os.path.join(top, f)
                    c.backup(p)
                    os.remove(p)
                    c.did(f"removed {_short(c, p)}")
    if bridge and os.path.isdir(new) and not os.path.lexists(old):
        if not c.dry:
            os.symlink(new, old)
        c.did(f"~/{OLD_TOOLS_HOME}: a link to ~/{NEW_TOOLS_HOME} until the agents started before the update restart")
    elif not bridge and os.path.islink(old):
        if not c.dry:
            os.remove(old)
        c.did(f"removed the link ~/{OLD_TOOLS_HOME}")


def step_templates(c, in_use):
    """Our role instructions in herdr-core's templates folder: the old names rewritten, also in ones the person changed
    (and the .new copies an install put beside them). A per-start template named the old way goes once nothing uses
    it."""
    d = c.p(TEMPLATES)
    if not os.path.isdir(d):
        return
    for name in sorted(os.listdir(d)):
        path = os.path.join(d, name)
        if not os.path.isfile(path) or name.endswith(".bak"):
            continue
        if name.startswith(OLD + "-") and name.endswith(".md"):
            if name[:-3] in in_use:
                c.left.append(f"template {name} kept: an agent started from it still runs")
                continue
            if not c.dry:
                c.backup(path)
                os.remove(path)
            c.did(f"removed the old per-start template {name}")
            continue
        if name.endswith((".md", ".md.new")):
            _rewrite(c, path, "role instructions")


# The store's messages on their way to agents, and the sent ones the overview reads: their tags and commands renamed.
# Nothing else there (a feedback draft, the reach map) is rewritten: those are words or names already said.
STORE_MESSAGES = (".news.json", ".held.json", ".newslog.json")


def step_store(c):
    """Shepherdr's task store: the old tags in its own files (pending, sent and kept news, the outbox), and in the
    task lists only what Shepherdr wrote there itself (a progress line's "by", an agent record's argv): never the
    person's titles or briefs."""
    if not os.path.isdir(c.store):
        return
    outbox = os.path.join(c.store, "outbox")
    for path in [os.path.join(c.store, n) for n in STORE_MESSAGES] + sorted(glob.glob(os.path.join(outbox, "*.json"))):
        if os.path.isfile(path):
            _rewrite(c, path, "task store", lock=path + ".lock" if path.endswith(".held.json") else None)
    for name in sorted(os.listdir(c.store)):
        path = os.path.join(c.store, name)
        if not os.path.isfile(path) or not name.endswith(".json") or name.startswith("."):
            continue
        text = _read(path)
        if text is None or OLD not in text:
            continue
        if c.dry:
            _store_marks(c, name, text)
            continue
        with _held(path, _list_lock(path)):   # #734: read again and written under the list's own lock
            _store_marks(c, name, _read(path), path)


def _store_marks(c, name, text, path=None):
    """One task list's own marks (a progress line's "by", an agent record's argv) renamed; written when `path`."""
    if text is None or OLD not in text:
        return
    try:
        d = json.loads(text)
    except ValueError:
        return
    changed = False
    for t in (d.get("tasks") or []) if isinstance(d, dict) else []:
        if not isinstance(t, dict):
            continue
        if isinstance(t.get("progress"), dict) and t["progress"].get("by") == OLD:
            t["progress"]["by"], changed = NEW, True
        for a in t.get("agents") or []:
            if isinstance(a, dict) and isinstance(a.get("argv"), list) and any(old_in(str(x)) for x in a["argv"]):
                a["argv"], changed = [modern(x) if isinstance(x, str) else x for x in a["argv"]], True
    if changed:
        if path and not c.dry:
            c.backup(path)
            if not _save_list(c, name, path, d):
                return
        c.did(f"task store: Shepherdr's own marks in {name} renamed")


def _save_list(c, name, path, d):
    """#734: a task list saved the store's way (store.Open.commit): the next revision and a new operation id, written
    through a synced temp file and confirmed on disk (durable.replace). -> whether it was confirmed."""
    import uuid
    from . import durable
    rev = d.get("revision")
    d["revision"] = (rev if type(rev) is int and rev > 0 else 0) + 1
    d["operation_id"] = uuid.uuid4().hex
    home = os.path.realpath(c.home)
    try:
        durable.replace(path, json.dumps(d, indent=2, ensure_ascii=False) + "\n",
                        home if os.path.realpath(path).startswith(home + os.sep) else None)
    except durable.Failed as e:
        c.left.append(f"task store: {name} was {'written but not confirmed on disk' if e.replaced else 'not written'} "
                      f"({e.err}): `{NEW}-task rename` tries again")
        return False
    return True


def step_labels(c, terminals):
    """Each live terminal's herdr.* labels set again as shepherdr.* (one call per terminal), the old ones removed."""
    for k in terminals:
        labels = k.get("labels") or {}
        old = {n: v for n, v in labels.items() if n.startswith(OLD + ".")}
        if not old:
            continue
        sets = [f"{NEW}.{n[len(OLD) + 1:]}={v}" for n, v in old.items() if (NEW + "." + n[len(OLD) + 1:]) not in labels]
        sets += [f"{n}=" for n in old]
        if c.dry or c.hc("label", k["address"], *sets)[0] == 0:
            c.did(f"terminal {k['address']}{' (' + k['name'] + ')' if k.get('name') else ''}: {len(old)} label(s) renamed")
        else:
            c.left.append(f"terminal {k['address']}: its labels couldn't be renamed")


def step_scheduler(c, terminals):
    """The old scheduler terminal (herdr-automations): ended and removed; the new one starts as shepherdr-automations."""
    k = next((k for k in terminals if k.get("name") == OLD_SCHEDULER), None)
    if not k:
        return
    if not c.dry:
        if k.get("state") == "live":
            c.hc("kill", k["address"])
        for _ in range(3):
            if c.hc("rm", k["address"])[0] == 0:
                break
            time.sleep(1)
    c.did(f"ended the old scheduler terminal {OLD_SCHEDULER}")


def step_browsers(c):
    """agent-browser's sessions named the old way: closed (their profiles, and so the sign-ins, are kept)."""
    code, out = c.cli(["agent-browser", "session", "list"], timeout=20)
    if code != 0:
        return
    for name in re.findall(r"^\s*(" + OLD + r"-[\w.-]+)\s*$", out, re.M):
        if c.dry or c.cli(["agent-browser", "--session", name, "close"], timeout=30)[0] == 0:
            c.did(f"closed the old browser session {name}")
        else:
            c.left.append(f"browser session {name} couldn't be closed")


def _mcp_old(cmd):
    return isinstance(cmd, str) and os.path.basename(cmd) == f"{OLD}-mcp"


def _mcp_new(cmd):
    return os.path.join(os.path.dirname(cmd), f"{NEW}-mcp") if os.path.dirname(cmd) else f"{NEW}-mcp"


def step_mcp(c, folders=()):
    """MCP servers behind herdr-mcp, registered again behind shepherdr-mcp through each agent's own CLI. Claude Code:
    user and local scope (read from its config, changed only with `claude mcp remove` and `claude mcp add-json`).
    Codex: `codex mcp list --json`, then `codex mcp remove` and `codex mcp add` (one with more than a command, its
    args and env can't be made again by the CLI: said, left for the person). A space folder's own .mcp.json and
    .codex/config.toml: the one word changed in the file, left for the person to commit."""
    cj = _read(c.p(".claude.json"))
    try:
        claude = json.loads(cj) if cj else {}
    except ValueError:
        claude = {}
    found = [("user", None, n, s) for n, s in (claude.get("mcpServers") or {}).items()]
    for proj, pd in (claude.get("projects") or {}).items():
        if isinstance(pd, dict):
            found += [("local", proj, n, s) for n, s in (pd.get("mcpServers") or {}).items()]
    for scope, proj, name, s in found:
        if not isinstance(s, dict) or not _mcp_old(s.get("command")):
            continue
        if scope == "local" and not os.path.isdir(proj):
            continue
        new = {**s, "command": _mcp_new(s["command"])}
        where = f"Claude Code's {name} ({scope}{' in ' + _short(c, proj) if proj else ''})"
        if c.dry:
            c.did(f"{where}: would go behind {NEW}-mcp")
            continue
        row = {"agent": "claude", "scope": scope, "project": proj, "name": name, "server": s,
               "put_back": ["claude", "mcp", "add-json", name, json.dumps(s), "-s", scope],
               "put_new": ["claude", "mcp", "add-json", name, json.dumps(new), "-s", scope]}
        _keep_registrations(c, [row])
        # the review of #733: pending, and changed for a rollback, before the remove: a run killed during it, or a
        # remove that did its work and still reported an error (a timeout), is never lost
        _pend(c, row)
        _mark_changed(c, row)
        r1 = c.cli(["claude", "mcp", "remove", name, "-s", scope], cwd=proj)
        removed = r1[0] == 0 or _registered(c, row) is not True
        if not removed:
            _mark_changed(c, row, False)    # still there as it was: nothing for a rollback or a retry
            _unpend(c, row)
        r2 = c.cli(row["put_new"], cwd=proj) if removed else (1, "")
        if r2[0] == 0:
            _unpend(c, row)
            c.did(f"{where}: now behind {NEW}-mcp")
        elif removed:
            _add_failed(c, row, where)
        else:
            c.left.append(f"{where} still runs {OLD}-mcp (claude mcp couldn't change it): change its command to {NEW}-mcp")
    code, out = c.cli(["codex", "mcp", "list", "--json"])
    try:
        servers = json.loads(out) if code == 0 and out.strip() else []
    except ValueError:
        servers = []
    for s in servers if isinstance(servers, list) else []:
        tr = (s or {}).get("transport") or {}
        if not _mcp_old(tr.get("command")):
            continue
        name = s.get("name")
        extra = {k for k, v in s.items() if v not in (None, [], {}, False) and k not in ("name", "enabled", "transport", "auth_status", "startup_timeout_sec", "tool_timeout_sec")}
        extra |= {k for k, v in tr.items() if v not in (None, [], {}) and k not in ("type", "command", "args", "env")}
        where = f"Codex's {name}"
        if extra or s.get("enabled") is False or s.get("startup_timeout_sec") or s.get("tool_timeout_sec"):
            c.left.append(f"{where} still runs {OLD}-mcp and has settings `codex mcp add` can't set again: change its command to {NEW}-mcp")
            continue
        if c.dry:
            c.did(f"{where}: would go behind {NEW}-mcp")
            continue
        envs = [x for k, v in (tr.get("env") or {}).items() for x in ("--env", f"{k}={v}")]
        row = {"agent": "codex", "name": name, "server": s,
               "put_back": ["codex", "mcp", "add", str(name), *envs, "--", tr["command"], *(tr.get("args") or [])],
               "put_new": ["codex", "mcp", "add", str(name), *envs, "--", _mcp_new(tr["command"]), *(tr.get("args") or [])]}
        _keep_registrations(c, [row])
        # the review of #733: pending, and changed for a rollback, before the remove: a run killed during it, or a
        # remove that did its work and still reported an error (a timeout), is never lost
        _pend(c, row)
        _mark_changed(c, row)
        r1 = c.cli(["codex", "mcp", "remove", name])
        removed = r1[0] == 0 or _registered(c, row) is not True
        if not removed:
            _mark_changed(c, row, False)    # still there as it was: nothing for a rollback or a retry
            _unpend(c, row)
        r2 = c.cli(row["put_new"]) if removed else (1, "")
        if r2[0] == 0:
            _unpend(c, row)
            c.did(f"{where}: now behind {NEW}-mcp")
        elif removed:
            _add_failed(c, row, where)
        else:
            c.left.append(f"{where} still runs {OLD}-mcp (codex mcp couldn't change it): change its command to {NEW}-mcp")
    # what was registered when this pass began, by agent, scope, project and name (a user and a local server may share
    # a name): a pending row still registered there needs no retry
    _retry_pending(c, {_row_key({"agent": "claude", "scope": sc, "project": pr, "name": n}) for sc, pr, n, _ in found}
                   | {_row_key({"agent": "codex", "name": (s or {}).get("name")})
                      for s in (servers if isinstance(servers, list) else []) if isinstance(s, dict)})
    for folder in folders:
        if os.path.realpath(folder) == os.path.realpath(c.home):
            continue   # the home folder's .codex/config.toml is Codex's own config: never written (its CLI did that above)
        for rel in (".mcp.json", os.path.join(".codex", "config.toml")):
            path = os.path.join(folder, rel)
            text = _read(path)
            if text and re.search(r"[\"'/]" + OLD + r"-mcp[\"']", text):
                if not c.dry:
                    c.backup(path)
                    _write(path, re.sub(r"([\"'/])" + OLD + r"-mcp([\"'])", r"\1" + NEW + r"-mcp\2", text))
                c.did(f"{_short(c, path)}: its MCP servers now go behind {NEW}-mcp (commit that change in that repo)")


def _registrations_file(c):
    return os.path.join(c.state, "rename-backup", c.stamp, "mcp-registrations.json")


PENDING = "rename-mcp-pending.json"


def _add_failed(c, row, where):
    """The review of #733: its CLI removed the old registration but couldn't add it behind the new tool. Put back as it
    was at once (still the old tool: a later run changes it again); if that fails too, kept in the state folder's
    pending list (owner-only), which every run tries again and leftovers (doctor) names. The log gets the server's
    name only: its settings can hold a key."""
    if c.cli(row["put_back"], cwd=row.get("project"))[0] == 0:
        _mark_changed(c, row, False)
        _unpend(c, row)
        c.left.append(f"{where} couldn't go behind {NEW}-mcp, so it is registered again as it was: `{NEW}-task rename` tries again")
        return
    c.left.append(f"{where} was removed and couldn't be registered again: kept in Shepherdr's state folder, "
                  f"`{NEW}-task rename` tries again")


def _registered(c, row):
    """Whether `row`'s registration is there now (its agent, scope, project and name): True, False, or None when its
    agent's list can't be read."""
    if row["agent"] == "claude":
        try:
            d = json.loads(_read(c.p(".claude.json")) or "{}")
        except ValueError:
            return None
        servers = d.get("mcpServers") if row.get("scope") == "user" else \
            ((d.get("projects") or {}).get(row.get("project")) or {}).get("mcpServers")
        return isinstance(servers, dict) and row.get("name") in servers
    code, out = c.cli(["codex", "mcp", "list", "--json"])
    try:
        servers = json.loads(out) if code == 0 else None
    except ValueError:
        servers = None
    if not isinstance(servers, list):
        return None
    return any(isinstance(s, dict) and s.get("name") == row.get("name") for s in servers)


def _pend(c, row):
    """The review of #733: `row` on the pending list (owner-only) before its CLI removes anything, so a run killed
    after the remove leaves it there for the next run (and leftovers) to see."""
    if c.dry:
        return
    _save_registrations(c, lambda had: [r for r in had if _row_key(r) != _row_key(row)] + [row],
                        os.path.join(c.state, PENDING))
    c.pended = getattr(c, "pended", set()) | {_row_key(row)}


def _unpend(c, row):
    if c.dry:
        return
    _save_registrations(c, lambda had: [r for r in had if _row_key(r) != _row_key(row)], os.path.join(c.state, PENDING))


def _retry_pending(c, registered):
    """The pending registrations added again behind the new tool. One still registered when this pass began (its
    agent, scope, project and name: a rollback put it back, or the run was killed before its remove) needs nothing
    from here: the pass itself moved it."""
    path = os.path.join(c.state, PENDING)
    rows = _pending(path)
    if not rows or c.dry:
        return
    keep, now = [], getattr(c, "pended", set())
    for r in rows:
        where = f"{'Claude Code' if r.get('agent') == 'claude' else 'Codex'}'s {r.get('name')}"
        if _row_key(r) in now:
            keep.append(r)      # left by this very pass (said already): the next run tries it
            continue
        if _row_key(r) in registered:
            continue
        if c.cli([str(x) for x in r["put_new"]], cwd=r.get("project"))[0] == 0:
            c.did(f"{where}: registered again, behind {NEW}-mcp")
        else:
            keep.append(r)
            c.left.append(f"{where} is still waiting to be registered again: `{NEW}-task rename` tries again")
    _save_registrations(c, lambda had: keep, path)


def _pending(path):
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get("agent") in ("claude", "codex")
            and isinstance(r.get("put_new"), list) and r["put_new"][:1] == [r["agent"]]] if isinstance(rows, list) else []


def _row_key(r):
    return (r.get("agent"), r.get("scope"), r.get("project"), r.get("name"))


def _keep_registrations(c, rows):
    """dmalis/shepherdr#734: an MCP registration about to change, with the agent CLI's own command that puts it back,
    in this run's backup folder (mcp-registrations.json, added to), before its CLI changes it. Only one the move goes
    on to change: one it leaves alone (a disabled Codex server, one with settings `codex mcp add` can't set, a gone
    project's) is never listed. `changed` turns true just before its CLI removes the old registration (_mark_changed):
    a rollback names only those, with whether each is present, missing or unsure, and changes none of them.
    A project's .mcp.json and .codex/config.toml are backed up as files (c.backup)."""
    if c.dry or not rows:
        return
    _save_registrations(c, lambda had: had + [dict(r, changed=False) for r in rows])


def _mark_changed(c, row, changed=True):
    """The registration `row` is being changed by the move, so a rollback lists it for the person (False: it was put
    back as it was, or is still there unchanged)."""
    if c.dry:
        return
    _save_registrations(c, lambda had: [dict(r, changed=changed) if isinstance(r, dict) and _row_key(r) == _row_key(row)
                                        else r for r in had])


def _save_registrations(c, change, path=None):
    """This run's mcp-registrations.json (or `path`) as change(its rows), written owner-only and synced."""
    path = path or _registrations_file(c)
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    if folder != c.state:
        os.chmod(folder, 0o700)     # a server's env can hold a key: only the owner reads this run's backup
    try:
        with open(path, encoding="utf-8") as f:
            had = json.load(f)
    except (OSError, ValueError):
        had = []
    rows = change(had if isinstance(had, list) else [])
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # owner-only from its first byte
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(rows, indent=2) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def restore_old_labels(home=None, state=None, hc=True, env=None, session=None):
    """dmalis/shepherdr#734: back on a build from before the rename (the fork's rollback), each live terminal's
    shepherdr.* labels set again under their old herdr.* names, kept beside the new ones (an update later moves them
    again, as step_labels does now), so the older build still finds its running workers and their tasks. hc off (a
    scratch root, a test without a fake): nothing to do. -> (ok, why)."""
    c = Ctx(home, state, False, hc, False, session, env)
    if not c.hc_on:
        return True, None
    code, out = c.hc("ls", "--json")
    try:
        listed = [str(t.get("address")) for t in (json.loads(out) or {}).get("terminals") or []
                  if isinstance(t, dict) and t.get("address")] if code == 0 else None
    except (ValueError, AttributeError):
        listed = None
    if listed is None:
        return False, "the terminals couldn't be listed to give their task labels back"
    bad, unread, read = [], [], []
    for address in listed:
        k = None
        for _ in range(3):      # the review of #733: one that can't be read is never taken as one without labels
            code, out = c.hc("get", address, "--json")
            try:
                k = json.loads(out) if code == 0 else None
            except ValueError:
                k = None
            if isinstance(k, dict) and k.get("address"):
                break
            k = None
        if k is None:
            now = _listed(c)
            if now is not None and address not in [str(t.get("address")) for t in now]:
                continue        # a list that worked says it's gone: nothing of it to find
            unread.append(address)      # still listed, or the list failed: never taken as gone
        else:
            read.append(k)
    for k in read:
        labels = k.get("labels") or {}
        sets = [f"{OLD}.{n[len(NEW) + 1:]}={v}" for n, v in labels.items()
                if n.startswith(NEW + ".") and v not in (None, "") and f"{OLD}.{n[len(NEW) + 1:]}" not in labels]
        if sets and c.hc("label", k["address"], *sets)[0] != 0:
            bad.append(str(k["address"]))
    if bad or unread:
        return False, "these terminals' task labels couldn't be given back: " + ", ".join(bad + unread)
    return True, None


def _listed(c):
    """The live terminals, or None when hc couldn't list them."""
    code, out = c.hc("ls", "--json")
    if code != 0:
        return None
    try:
        return [t for t in (json.loads(out) or {}).get("terminals") or [] if isinstance(t, dict)]
    except (ValueError, AttributeError):
        return None


def space_folders(c):
    """The folders of this machine's task lists (each space's), for their own MCP files."""
    out = []
    if os.path.isdir(c.store):
        for name in os.listdir(c.store):
            if name.endswith(".json") and not name.startswith("."):
                try:
                    with open(os.path.join(c.store, name)) as f:
                        folder = (json.load(f) or {}).get("folder")
                except (OSError, ValueError, AttributeError):
                    continue
                if isinstance(folder, str) and os.path.isdir(folder):
                    out.append(folder)
    return sorted(set(out))


# ---- the run -----------------------------------------------------------------------------------------------------

def migrate(home=None, state=None, dry=False, hc=True, cli=True, env=None, session=None, store=None):
    """The move, as far as it can go now. -> {changed: [...], left: [...], waiting: n (agents started before it)}."""
    from .layout import is_root
    if is_root():   # a channel's root has no old names (dmalis/shepherdr#848)
        return {"changed": [], "left": [], "waiting": 0}
    c = Ctx(home, state, dry, hc, cli, session, env, store)
    terminals = _terminals(c)
    waiting = old_agents(c, terminals)
    bridge = bool(waiting)
    step_bin(c, bridge)
    step_tools_home(c, bridge)
    step_templates(c, {str(k.get("template")) for k in waiting if k.get("template")})
    step_store(c)
    step_labels(c, terminals)
    step_scheduler(c, terminals)
    if not waiting:
        step_browsers(c)
    step_mcp(c, space_folders(c))
    res = {"changed": c.changed, "left": c.left, "waiting": len(waiting), "at": int(time.time() * 1000),
           "restart": restartable(c, terminals)}
    if not dry:
        _journal(c, res)
    return res


def _journal(c, res):
    os.makedirs(c.state, exist_ok=True)
    path = os.path.join(c.state, "rename.json")
    try:
        with open(path) as f:
            j = json.load(f)
    except (OSError, ValueError):
        j = {}
    j.update({"last": res["at"], "waiting": res["waiting"], "left": res["left"], "restart": res["restart"]})
    if res["changed"]:
        j["changed_at"] = res["at"]
    if not res["waiting"] and not res["left"]:
        j.setdefault("done", res["at"])
    with open(path + ".tmp", "w") as f:
        json.dump(j, f, indent=2)
    os.replace(path + ".tmp", path)
    if res["changed"] or res["left"]:
        with open(os.path.join(c.state, "rename.log"), "a") as f:
            at = time.strftime("%Y-%m-%d %H:%M:%S")
            for line in res["changed"]:
                f.write(f"{at} changed: {line}\n")
            for line in res["left"]:
                f.write(f"{at} left: {line}\n")


def pending(home=None, state=None):
    """Whether this machine may still have something to move (cheap: the journal and ~/.local/bin only)."""
    c = Ctx(home, state, hc=False, cli=False)
    try:
        with open(os.path.join(c.state, "rename.json")) as f:
            j = json.load(f)
    except (OSError, ValueError):
        return True
    if j.get("waiting") or j.get("left"):
        return True
    return bool(_old_bins(c)) or os.path.lexists(c.p(OLD_TOOLS_HOME))


def _old_bins(c):
    """~/.local/bin's old helpers of ours (never herdr-core, nor anything else named herdr-)."""
    return sorted(p for p in glob.glob(c.p(".local", "bin", f"{OLD}-*"))
                  if re.match(OLD + r"-(" + "|".join(TOOLS) + r")(\.|$)", os.path.basename(p)))


def ensure(home=None, first_only=False, every_s=60):
    """shepherdr-task's start (first_only: only when this machine never ran it) and the scheduler's round (at most once
    a minute while anything may be left): the move. Never in a test's world, never fails the command."""
    from .layout import is_root
    if test_world() or is_root():   # a channel's root has no old names (dmalis/shepherdr#848)
        return None
    try:
        c = Ctx(home, hc=False, cli=False)
        if not c.real_home():
            return None   # only ever the person's own home (a test's throwaway one: nothing)
        try:
            with open(os.path.join(c.state, "rename.json")) as f:
                j = json.load(f)
            last = j.get("last") or 0
        except (OSError, ValueError):
            j, last = {}, None
        if first_only and last is not None:
            return None
        # each minute while an agent started before the update may still be restarted; else 6-hourly (an old agent of
        # a done, stopped or archived task is never restarted: its stand-ins go once it ends)
        if last and time.time() * 1000 - last < (every_s if j.get("restart") else 6 * 3600) * 1000:
            return None
        if not pending(home):
            return None
        import fcntl
        os.makedirs(c.state, exist_ok=True)
        with open(os.path.join(c.state, "rename.lock"), "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return None   # another shepherdr-task (or the installer) is moving it now
            return migrate(home)
    except Exception:   # anything: the next run tries again, and `shepherdr doctor` says what's left
        return None


def leftovers(home=None, state=None, hc=True, cli=True, env=None, session=None, store=None):
    """Every old name of ours still on this machine, in words ([] once the move is whole). Read-only."""
    c = Ctx(home, state, True, hc, cli, session, env, store)
    out = []
    terminals = _terminals(c)
    waiting = old_agents(c, terminals)
    in_use = {str(k.get("template")) for k in waiting if k.get("template")}
    for path in _old_bins(c):
        if True:
            out.append(f"{_short(c, path)}" + (" (a stand-in until older agents restart)" if is_bridge(path) else ""))
    if os.path.lexists(c.p(OLD_TOOLS_HOME)):
        out.append(f"~/{OLD_TOOLS_HOME}" + (" (a stand-in link until older agents restart)" if os.path.islink(c.p(OLD_TOOLS_HOME)) else ""))
    d = c.p(TEMPLATES)
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if name.endswith(".bak"):
            continue
        if name.startswith(OLD + "-") or (name.endswith((".md", ".md.new")) and old_in(_read(os.path.join(d, name)) or "")):
            out.append(f"herdr-core template {name}" + (" (kept as a stand-in until older agents restart)" if name[:-3] in in_use else ""))
    for k in terminals:
        if any(n.startswith(OLD + ".") for n in (k.get("labels") or {})) or k.get("name") == OLD_SCHEDULER:
            out.append(f"terminal {k['address']}{' (' + k['name'] + ')' if k.get('name') else ''}: old labels or name")
    n = len(waiting)
    if n:
        out.append(f"{n} agent(s) started before the rename, restarted once idle")
    cj = _read(c.p(".claude.json"))
    try:
        claude = json.loads(cj) if cj else {}
    except ValueError:
        claude = {}
    scopes = [(None, claude.get("mcpServers"))] + [(p, (d or {}).get("mcpServers")) for p, d in (claude.get("projects") or {}).items() if isinstance(d, dict)]
    for proj, servers in scopes:
        for name, s in (servers or {}).items():
            if isinstance(s, dict) and _mcp_old(s.get("command")):
                out.append(f"Claude Code's MCP server {name}{' in ' + _short(c, proj) if proj else ''} runs {OLD}-mcp")
    code, so = c.cli(["codex", "mcp", "list", "--json"])
    try:
        servers = json.loads(so) if code == 0 and so.strip() else []
    except ValueError:
        servers = []
    out += [f"Codex's MCP server {s.get('name')} runs {OLD}-mcp" for s in servers if isinstance(servers, list) and isinstance(s, dict)
            and _mcp_old(((s.get("transport") or {}).get("command")))]
    out += [f"{'Claude Code' if r['agent'] == 'claude' else 'Codex'}'s MCP server {r.get('name')} was removed by the "
            f"update and waits to be registered again (`{NEW}-task rename`)" for r in _pending(os.path.join(c.state, PENDING))]
    code, so = c.cli(["agent-browser", "session", "list"], timeout=20)
    if code == 0:
        wait = " (kept as a stand-in until older agents restart)" if n else ""
        out += [f"browser session {s}{wait}" for s in re.findall(r"^\s*(" + OLD + r"-[\w.-]+)\s*$", so, re.M)]
    return out


# ---- the agents started before the update (the scheduler's round) -----------------------------------------------

def agents_pass(home=None):
    """Each agent started with the old names, restarted on its own conversation once idle, with NOTE. -> [lines]."""
    from .layout import is_root
    if test_world() or is_root():   # a channel's root has no old names (dmalis/shepherdr#848)
        return []
    try:
        with open(os.path.join(Ctx(home, hc=False, cli=False).state, "rename.json")) as f:
            if not json.load(f).get("restart"):
                return []   # none to restart (the last run said so; an older journal without it: none either)
    except (OSError, ValueError, Exception):
        return []
    from .agents import agent_running
    from .base import ENTRY, run
    from .revive import is_assistant
    c = Ctx(home)
    out = []
    tried = _tried(c)
    for k in old_agents(c):
        state = ((k.get("status") or {}).get("state"))
        if state in ("working", "blocked") or not agent_running(k):
            continue
        labels = k.get("labels") or {}
        key = labels.get(f"{NEW}.task") or labels.get(f"{OLD}.task")
        role = labels.get(f"{NEW}.role") or labels.get(f"{OLD}.role")
        if key and role not in ("reviewer", "helper"):
            # SHEP-569: one try per task, ever: a restart that failed (or whose agent exited at start) is
            # reported once here and in rename.log, never tried again round after round
            if key in tried:
                continue
            ref = _task_ref(c, key)
            if not ref:
                continue   # never a done, accepted, stopped or archived task's: switch would start it again
            _try(c, tried, key)
            r = run([sys.executable, ENTRY, "switch", ref[0], "--folder", ref[1], "--when-idle", "--note", NOTE])
            out.append(f"{key}: {'restarted on its conversation' if r.returncode == 0 else 'not restarted (not tried again; restart it yourself): ' + (r.stderr or '').strip()[:200]}")
        elif not key and is_assistant(k):
            if k["address"] in tried:
                continue
            _try(c, tried, k["address"])
            # an Assistant: started again beside itself on its own conversation, NOTE its first message, as the app's
            # own restart does (service/restart.sh: same tab and chat, the old one ends)
            why = []
            ok = restart_assistant_resumed(c, k, why=why)
            out.append(f"Assistant {k['address']}: {'restarted on its conversation' if ok else 'not restarted (not tried again)' + (': ' + why[-1] if why else '')}")
    if out:
        with open(os.path.join(c.state, "rename.log"), "a") as f:
            for line in out:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} agents: {line}\n")
    return out


def _tried(c):
    """The task keys and Assistant addresses agents_pass already restarted (or tried to), from state/rename.json."""
    try:
        with open(os.path.join(c.state, "rename.json")) as f:
            return set((json.load(f) or {}).get("tried") or [])
    except (OSError, ValueError, AttributeError, TypeError):
        return set()


def _try(c, tried, who):
    """Remembers `who` in state/rename.json before its one restart (so a crash midway never makes it twice)."""
    tried.add(who)
    path = os.path.join(c.state, "rename.json")
    try:
        with open(path) as f:
            j = json.load(f)
    except (OSError, ValueError):
        j = {}
    if not isinstance(j, dict):
        j = {}
    j["tried"] = sorted(tried)
    _write(path, json.dumps(j, indent=2) + "\n")


def restart_assistant_resumed(c, k, why=None):
    """An idle Assistant restarted on its own conversation (its shepherdr.resume record) with NOTE first, through
    service/restart.sh beside the installed service. -> whether it did. why: a list the reason it didn't goes on.
    dmalis/shepherdr#754: its provider's stop holds it, read here and again by restart.sh right before its start
    (SHEPHERDR_RESTART_GATE: shepherdr-task _log-stop there; one that can't be read holds it too)."""
    from .revive import read_record, resume_argv
    rec = read_record(k) or {}
    labels = k.get("labels") or {}
    if not rec.get("session") or rec.get("kind") not in ("claude", "codex") or not isinstance(rec.get("argv"), list):
        return False
    from .launch_gate import log_stop
    held = log_stop(rec["kind"], rec.get("log"))
    if held:
        (why if why is not None else []).append(held)
        return False  # only the person starts it again
    script = c.p(".local", "share", NEW, "service", "restart.sh")
    if not os.path.isfile(script):
        return False
    argv = resume_argv(rec["kind"], [modern(str(a)) for a in rec["argv"]], rec["session"], NOTE)
    env = {**c.env, "HC_SESSION": c.session, f"{NEW.upper()}_RESTART_RESUME": "1", f"{NEW.upper()}_RESTART_WHEN_IDLE": "1",
           f"{NEW.upper()}_RESTART_CHAT": labels.get(f"{NEW}.chat") or "", f"{NEW.upper()}_RESTART_GATE": "1",
           f"{NEW.upper()}_RESTART_GATE_KIND": rec["kind"], f"{NEW.upper()}_RESTART_GATE_LOG": rec.get("log") or ""}
    try:
        r = subprocess.run(["bash", script, k["address"], json.dumps(argv)], env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=120, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    if r.returncode != 0 and why is not None and (r.stderr or "").strip():
        why.append(r.stderr.strip().splitlines()[-1][:200])
    return r.returncode == 0 and bool(r.stdout.strip())


def at_work(t):
    """Whether a task is one people still have going: Working, or Ready and not yet accepted. Never one that is done,
    accepted, stopped by the person or archived (or not started): restarting its agent (switch) would bring it back."""
    return (isinstance(t, dict) and t.get("state") in ("running", "ready") and not t.get("archived")
            and not t.get("stopped_by") and not t.get("accepted_at"))


def _task_ref(c, key):
    """(id, folder) for a task key slug#id from its list on this machine, only while that task is at work (at_work)."""
    slug, _, n = str(key).partition("#")
    try:
        with open(os.path.join(c.store, slug + ".json")) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    t = next((t for t in d.get("tasks") or [] if isinstance(t, dict) and str(t.get("id")) == n), None)
    return (n, d.get("folder")) if d.get("folder") and n and at_work(t) else None


def restartable(c, terminals=None):
    """How many old agents agents_pass may still restart: a task's at work, or an Assistant, not tried yet."""
    from .revive import is_assistant
    tried = _tried(c)
    n = 0
    for k in old_agents(c, terminals):
        labels = k.get("labels") or {}
        key = labels.get(f"{NEW}.task") or labels.get(f"{OLD}.task")
        role = labels.get(f"{NEW}.role") or labels.get(f"{OLD}.role")
        if (key or k.get("address")) in tried:
            continue
        n += bool(_task_ref(c, key) and role not in ("reviewer", "helper")) if key else bool(is_assistant(k))
    return n


def cmd_rename(a):
    if a.check:
        left = leftovers()
        if a.json:
            print(json.dumps({"left": left}))
        else:
            print("\n".join(left) if left else f"Nothing named the old way ({OLD}-) is left here.")
        sys.exit(1 if left else 0)
    res = migrate(dry=a.dry_run)
    if a.json:
        print(json.dumps(res))
        return
    for line in res["changed"]:
        print(("would: " if a.dry_run else "") + line)
    for line in res["left"]:
        print("left: " + line)
    if res["waiting"]:
        print(f"{res['waiting']} agent(s) started before the rename keep a stand-in for the old commands until they restart (once idle).")
    if not (res["changed"] or res["left"] or res["waiting"]):
        print("Nothing to move: this machine already uses only the shepherdr- names.")
