"""A channel's install under its own root (dmalis/shepherdr#848, docs/specs/channels.md "How Insiders installs").

bin/shepherdr hands `install`, `update`, `uninstall` and `doctor` to this module when it runs for a channel's root
(layout.enter chose one: `--channel insiders`, or code installed under the root). Stable's install is untouched.

- **Releases and a `current` link,** as Capistrano and most deploy tools do: the whole install goes into
  `<root>/releases/<id>` (id: the commit, or the files' own hash when the source isn't a clean checkout) and is marked
  complete (`.complete`), then `current` is pointed at it in one step (a new link at a temporary name renamed over
  it). `current` always names a whole release; before the first one completes, there is none and nothing runs.
- **Activation:** the service started on the new release and its health passed (it answers as this channel, with its
  session), then the release is marked healthy (`.healthy`). A failed health points `current` back at the last healthy
  release that also passed the pipeline's doctor (the record's `passed`) and starts the service there again; with
  none, current stays and the runner leaves the channel stopped (channel_run.start_safe).
- **The next run** removes a release never marked complete, and finishes one `current` names that never passed
  activation, or points `current` back at the last healthy one. The last three releases stay, and always `current`'s
  and the last healthy one.
- **Templates:** herdr-core reads one templates folder per account, so the channel's go there by its prefix
  (`insiders-worker.md`). Stable's rename pass rewrites old names in every template in that folder: before `current`
  moves, every `<prefix>*` file there, edited ones too, must come through that rewrite unchanged.
- **Nothing outside the root** but its unit and its templates: no hooks or MCP lines in the shared agent config, no
  rename migration, no ~/.local/bin links, no Herdr button, no tailnet share, no copy to other machines, no old data.

Phase 1 is Linux only (Insiders runs on the Linux dev machine): on a Mac the install is refused in words.
"""

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

from . import layout

RELEASES, CURRENT, COMPLETE, HEALTHY = "releases", "current", ".complete", ".healthy"
RECORD = "installed.json"
KEEP = 3
UNIT_DIR = os.path.join(".config", "systemd", "user")
# What bin/shepherdr links on the PATH for Stable, here as <root>/bin/<name> -> <root>/current/<path>
COMMANDS = {"shepherdr-task": "mods/tasks/bin/shepherdr-task", "shepherdr-artifact": "mods/artifacts/bin/shepherdr-artifact",
            "shepherdr-secret": "bin/shepherdr-secret", "shepherdr-browser": "bin/shepherdr-browser",
            "shepherdr-desktop": "bin/shepherdr-desktop", "shepherdr-mcp": "bin/shepherdr-mcp", "shepherdr": "bin/shepherdr"}


class Refused(Exception):
    pass


def say(*a):
    print(*a, flush=True)


class Root:
    """A channel's root and its install places, for one home (the real one, or a test's scratch --root)."""

    def __init__(self, root, home):
        self.root, self.home = root, home
        self.name = layout.marker(root)
        self.ch = layout.CHANNELS[self.name]
        self.releases = os.path.join(root, RELEASES)
        self.current = os.path.join(root, CURRENT)
        self.bin = os.path.join(root, "bin")
        self.record_path = os.path.join(root, RECORD)
        self.unit = os.path.join(home, UNIT_DIR, self.ch["unit"])
        real = os.path.realpath(home) == os.path.realpath(os.path.expanduser("~"))
        env = os.environ if real else {}
        self.templates = os.path.join(layout._abs(env.get("XDG_CONFIG_HOME")) or os.path.join(home, ".config"),
                                      "herdr-core", "templates")
        self.real = real

    def release(self, rid):
        return os.path.join(self.releases, rid)

    def current_id(self):
        try:
            return os.path.basename(os.readlink(self.current).rstrip("/"))
        except OSError:
            return None

    def record(self):
        try:
            with open(self.record_path) as f:
                r = json.load(f)
            return r if isinstance(r, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, rec):
        tmp = self.record_path + f".tmp-{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(rec, f, indent=1, sort_keys=True)
            f.write("\n")
        os.replace(tmp, self.record_path)

    def complete(self, rid):
        return os.path.isfile(os.path.join(self.release(rid), COMPLETE))

    def healthy(self, rid):
        return os.path.isfile(os.path.join(self.release(rid), HEALTHY))

    def ids(self):
        try:
            return sorted((d for d in os.listdir(self.releases) if not d.startswith(".")),
                          key=lambda d: os.path.getmtime(self.release(d)))
        except OSError:
            return []

    def last_healthy(self, but=None):
        """The newest release whole, marked healthy and passed doctor (the record's `passed`, which only the pipeline's
        doctor writes: tools/sync/channel.passed), other than `but`: activation alone is never a way back (#848)."""
        passed = self.record().get("passed") or []
        ok = [d for d in self.ids() if d != but and d in passed and self.complete(d) and self.healthy(d)]
        return ok[-1] if ok else None

    def way_back(self, but):
        """(release, None) to go back to: the last healthy one that knows the data's layout; or (None, why) when there
        is none, or the last healthy one is older than the data (a rollback never starts code on data it can't read)."""
        back = self.last_healthy(but=but)
        no = back and layout_problem(self, self.release(back))
        return (None, no) if no else (back, None)


# ---- the steps ------------------------------------------------------------------------------------

def point(r, rid, timeout=None):
    """current -> releases/<rid>, in one step: a new link at a temporary name renamed over it. Only once both the service
    and the scheduler are stopped and seen stopped (the real home), whoever moves it: a recovery that started a release
    included (#846's must-keep 1)."""
    from . import channel_run
    if r.real and (still := channel_run.stop_both(r.root, timeout=timeout, confirm=True)):
        raise Refused(f"current stays on {r.current_id()}: {still}: nothing was installed")
    tmp = os.path.join(r.root, f".{CURRENT}.new-{os.getpid()}")
    if os.path.lexists(tmp):
        os.remove(tmp)
    os.symlink(os.path.join(RELEASES, rid), tmp)
    os.replace(tmp, r.current)


def files_of(inst, src):
    """[(path under the release, source path)]: what Stable's installer puts in its own folder (share_items)."""
    pre = inst.SHARE + "/"
    return [(rel[len(pre):], path) for _g, rel, path in inst.share_items(src) if rel.startswith(pre)]


def release_id(inst, src, files):
    """The commit of a clean checkout; else a hash of the files themselves (a scratch copy, an edited checkout)."""
    commit, clean = inst.build_of(src)
    if commit and clean:
        return commit[:12]
    h = hashlib.sha256()
    for rel, path in sorted(files):
        h.update(rel.encode() + b"\0")
        with open(path, "rb") as f:
            h.update(hashlib.sha256(f.read()).digest())
    return "f" + h.hexdigest()[:11]


def write_release(r, rid, files):
    """The whole release under releases/<rid>, marked complete last. Returns whether it was written (False: already
    complete)."""
    d = r.release(rid)
    if r.complete(rid):
        return False
    if os.path.lexists(d):
        shutil.rmtree(d)
    for rel, path in files:
        dest = os.path.join(d, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(path, dest)
    with open(os.path.join(d, COMPLETE), "w") as f:
        f.write(f"{int(time.time())}\n")
    return True


def template_files(r, src):
    """{name in herdr-core's folder: text}: the channel's own role templates, each by its prefix, and where one names
    another (a worker's "~/.config/herdr-core/templates/reviewer.md") it names the channel's own."""
    tdir = os.path.join(src, "templates")
    files = [f for f in sorted(os.listdir(tdir)) if f.endswith(".md")] if os.path.isdir(tdir) else []
    out = {}
    for f in files:
        with open(os.path.join(tdir, f), encoding="utf-8") as fh:
            text = fh.read()
        for g in files:
            text = text.replace(f"herdr-core/templates/{g}", f"herdr-core/templates/{r.ch['templates']}{g}")
        out[r.ch["templates"] + f] = text
    return out


def rename_safe(text):
    """Whether Stable's rename pass (rename.modern, both of its modes) leaves this template as it is."""
    from . import rename
    return rename.modern(text) == text and rename.modern(text, code=True) == text


def templates_problem(r, new):
    """Why the channel's templates aren't safe from Stable's rename pass, or None: the new ones, and every file of the
    prefix already in herdr-core's folder, edited ones too."""
    bad = [n for n, t in new.items() if not rename_safe(t)]
    try:
        names = os.listdir(r.templates)
    except OSError:
        names = []
    for n in sorted(names):
        p = os.path.join(r.templates, n)
        if n.startswith(r.ch["templates"]) and os.path.isfile(p) and n not in new:
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    if not rename_safe(f.read()):
                        bad.append(n)
            except OSError:
                pass
    return (f"{', '.join(bad)} would be rewritten by Stable's rename pass (an old command name in it): "
            "nothing was switched") if bad else None


def put_templates(r, new):
    """The channel's templates in herdr-core's folder: one the person changed since the last install stays, the new one
    beside it as .new (as Stable's installer does)."""
    os.makedirs(r.templates, exist_ok=True)
    rec = r.record().get("templates") or {}
    out = {}
    for name, text in new.items():
        p = os.path.join(r.templates, name)
        data = text.encode()
        try:
            with open(p, "rb") as f:
                cur = f.read()
        except OSError:
            cur = None
        if cur is not None and cur != data and rec.get(name) and hashlib.sha256(cur).hexdigest() != rec[name]:
            with open(p + ".new", "wb") as f:
                f.write(data)
            out[name] = rec[name]
            continue
        if cur != data:
            tmp = p + f".tmp-{os.getpid()}"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, p)
        out[name] = hashlib.sha256(data).hexdigest()
    return out


def command_text(r, rel):
    """A channel's command: its root bound (a plain shell still gets the channel's own places, never Stable's; another
    SHEPHERDR_ROOT is refused, as choose_root refuses it), then the release current names, so a switch moves every
    command at once."""
    q = lambda p: "'" + p.replace("'", "'\\''") + "'"
    return (f"#!/bin/sh\n# Shepherdr {r.name.capitalize()}'s own command (written by its install)\n"
            f"case \"${{SHEPHERDR_ROOT:-}}\" in ''|{q(r.root)}) ;; *) echo \"SHEPHERDR_ROOT is $SHEPHERDR_ROOT, but this "
            f"is Shepherdr {r.name.capitalize()}'s command for {r.root}: refused\" >&2; exit 2 ;; esac\n"
            f"SHEPHERDR_ROOT={q(r.root)}; export SHEPHERDR_ROOT\n"
            f"exec {q(os.path.join(r.current, rel))} \"$@\"\n")


def link_commands(r):
    """<root>/bin/<name>: each command as command_text writes it, replaced in one rename."""
    os.makedirs(r.bin, exist_ok=True)
    for name, rel in COMMANDS.items():
        p = os.path.join(r.bin, name)
        text = command_text(r, rel)
        try:
            if not os.path.islink(p):
                with open(p) as f:
                    if f.read() == text:
                        continue
        except OSError:
            pass
        tmp = p + f".new-{os.getpid()}"
        if os.path.lexists(tmp):
            os.remove(tmp)
        with open(tmp, "w") as f:
            f.write(text)
        os.chmod(tmp, 0o755)
        os.replace(tmp, p)


def unit_text(inst, r, bun):
    """The channel's user service: the stock unit's form, its own name, root, session and port."""
    main = os.path.join(r.current, "service", "main.ts")
    tools = ["hc", "gh", "git", "node", "agent-browser", "claude", "codex", "python3", "pw-record", "pw-play", "jq"]
    found = [inst.tool_dir(t, p) for t in tools for p in [shutil.which(t)] if p]
    path = ":".join(dict.fromkeys([r.bin, os.path.dirname(bun), *found, "/usr/local/bin", "/usr/bin", "/bin"]))
    env = {"PATH": path, layout.ROOT_VAR: r.root, "SHEPHERDR_SESSION": r.ch["session"], "HC_SESSION": r.ch["session"],
           "HERDR_APP_HOME": os.path.join(r.root, "herdr-app"), "SHEPHERDR_PORT": str(r.ch["port"])}
    lines = "".join(f"Environment={k}={v}\n" for k, v in env.items())
    return (f"[Unit]\nDescription={'Shepherdr ' + r.name.capitalize()}: background work and the web app\n"
            f"After=network-online.target\n\n[Service]\nExecStart={bun} {main}\n{lines}Restart=always\nRestartSec=2\n\n"
            "[Install]\nWantedBy=default.target\n")


def systemctl(*a):
    return subprocess.run(["systemctl", "--user", *a], capture_output=True, text=True)


def service(r, action):
    """start, stop or restart the channel's service: only on the real home (a scratch root only gets the files)."""
    if not r.real:
        return True
    if action in ("start", "restart"):
        systemctl("daemon-reload")
        systemctl("enable", r.ch["unit"])
    return systemctl(action, r.ch["unit"]).returncode == 0


def answers(r, wait=30):
    """(ok, why): the channel's service on 127.0.0.1:<port> says it is this channel, in its own session, connected to
    its own core (the service checks the core's id before it connects) with its jobs on (they keep the scheduler
    going). The wait is a deadline on the clock: each request is cut to what is left of it, and none starts past it."""
    url = f"http://127.0.0.1:{r.ch['port']}/api/channel"
    why = "no answer"
    end = time.monotonic() + wait
    while (left := end - time.monotonic()) > 0:
        try:
            with urllib.request.urlopen(url, timeout=min(2, left)) as resp:
                j = json.loads(resp.read().decode())
            if j.get("channel") == r.name and j.get("session") == r.ch["session"]:
                if j.get("core") is True and j.get("jobs") is True:
                    return True, None
                why = f"its service answers, but {'its jobs are off' if j.get('core') else 'not on its own core'}"
            else:
                why = f"port {r.ch['port']} answers as {j.get('channel') or 'another Shepherdr'} ({j.get('session')})"
        except Exception as e:  # noqa: BLE001 (not up yet, refused, another app)
            why = f"no answer on port {r.ch['port']} ({e.__class__.__name__})"
        time.sleep(min(0.5, max(0.0, end - time.monotonic())))
    return False, why


def health(r, rid):
    """(ok, why) for the release current names: its files whole, its commands linked, and on the real home its service
    answering as this channel on its own core, then its scheduler running, or not needed yet (channel_core.scheduler)."""
    if r.current_id() != rid or not r.complete(rid):
        return False, f"current doesn't name the whole release {rid}"
    for name, rel in COMMANDS.items():
        if not os.path.exists(os.path.join(r.bin, name)):
            return False, f"{name} isn't linked in {r.bin}"
    if not r.real:
        return True, None
    ok, why = answers(r)
    if not ok:
        return ok, why
    from . import channel_core
    ok, words = channel_core.scheduler(r.root, home=r.home)
    return (True, None) if ok else (False, words)


def activate(r, rid):
    """The service on the release current names, then its health: marked healthy, or current pointed back at the last
    healthy release and the service started there again. -> (ok, why)."""
    service(r, "restart")
    ok, why = health(r, rid)
    if ok:
        with open(os.path.join(r.release(rid), HEALTHY), "w") as f:
            f.write(f"{int(time.time())}\n")
        rec = r.record()
        rec["healthy"] = rid
        rec.setdefault("first", rid)
        r.save(rec)
        return True, None
    back, no = r.way_back(rid)
    if back:
        point(r, back)
        service(r, "restart")
        return False, f"{why}: current is back on {back}"
    return False, f"{why}; current stays on {rid}: {no}" if no else why


def recover(r):
    """The next run's start: a release never marked complete is removed; one current names that never passed
    activation is finished (its health again), else current goes back to the last healthy one. One the pipeline found
    failed (the record's `failed`, its mark taken away: tools/sync/channel.unmark) is never finished, so never started
    again: current goes back from it as from an incomplete one, or stays on it when there is no way back
    (dmalis/shepherdr#848)."""
    guard(r)        # first of all, before a build that can fail: the fallback's mark is enforced from the first run on
    notes = []
    cur = r.current_id()
    for rid in r.ids():
        if not r.complete(rid) and rid != cur:
            shutil.rmtree(r.release(rid), ignore_errors=True)
            notes.append(f"removed the incomplete release {rid}")
    gone = bool(cur) and cur in (r.record().get("failed") or [])     # a list of ids (#901 wrote one id, which `in` matches too)
    if cur and r.complete(cur) and not r.healthy(cur) and not gone:
        ok, why = activate(r, cur)
        notes.append(f"finished the release {cur}" if ok else f"the release {cur} didn't pass ({why})")
    elif cur and not r.healthy(cur):
        back, no = r.way_back(cur)
        what = "a release that failed" if gone else "an incomplete release"
        if back:
            point(r, back)
            service(r, "restart")
            notes.append(f"current named {what}: back on {back}")
        elif no:
            notes.append(f"current names {what}, {cur}, and it stays: {no}")
    return notes


def prune(r):
    keep = set(r.ids()[-KEEP:]) | {r.current_id(), r.last_healthy()}
    for rid in r.ids():
        if rid not in keep:
            shutil.rmtree(r.release(rid), ignore_errors=True)


def layout_problem(r, src):
    """The data's layout is newer than the candidate knows (rollback to an older commit): refused before anything
    moves."""
    data = layout.Where(home=r.home, env={layout.ROOT_VAR: r.root}).layout()
    try:
        with open(os.path.join(src, "mods", "tasks", "bin", "shepherdr_task", "layout.py")) as f:
            text = f.read()
        knows = int(text.split("\nLAYOUT = ", 1)[1].split()[0])
    except (OSError, IndexError, ValueError):
        return f"{src} has no layout.py: not a Shepherdr that knows channels"
    if "ROOT_VAR" not in text:
        return f"{src} is older than channels (no SHEPHERDR_ROOT): never installed into a channel's root"
    if data > knows:
        return f"this channel's data is on layout {data}, newer than {src} knows ({knows}): refused, nothing moved"
    return None


# ---- the commands ---------------------------------------------------------------------------------

def guard(r):
    """The boot guard, a drop-in beside the unit (an older installer's rollback rewrites the unit, never this): the
    service doesn't start at boot while `current` carries the pipeline's `.failed` mark. Written by the installing runner
    before any installer runs (channel_run.cmd_child) and by the installer itself, as its first write."""
    os.makedirs(r.unit + ".d", exist_ok=True)
    open(os.path.join(r.unit + ".d", "failed-release.conf"), "w").write(f"[Unit]\nConditionPathExists=!{r.current}/.failed\n")


def install(inst, a, home):
    """`shepherdr install|update --channel <name>`: a release of the source, current switched to it, activated."""
    if sys.platform == "darwin":
        raise Refused("Insiders runs on Linux only for now (phase 1): nothing was installed")
    root = layout.root()
    r = Root(root, home)
    src = inst.find_source(a.source, None)
    no = layout_problem(r, src)
    if no:
        raise Refused(no)
    say(f"Shepherdr {r.name.capitalize()} {'update' if a.cmd == 'update' else 'install'} from {src}")
    say(f"  into {root}{' (dry run: nothing is written)' if a.dry_run else ''}")
    for n in recover(r) if not a.dry_run else []:
        say(f"  - {n}")
    run = inst.Run(home, a.dry_run)
    inst.build_web(run, src, r.real, a)
    files = files_of(inst, src)
    rid = release_id(inst, src, files)
    if rid in (r.record().get("failed") or []):       # never started again, whatever asks (#846's must-keep 2)
        raise Refused(f"release {rid} failed on this channel and is never started again: nothing was installed")
    new = template_files(r, src)
    no = templates_problem(r, new)
    if no:
        raise Refused(no)
    if a.dry_run:
        say(f"  would install the release {rid} ({len(files)} files) and point current at it")
        return 0
    os.makedirs(r.releases, exist_ok=True)
    wrote = write_release(r, rid, files)
    say(f"  release {rid}: {'written' if wrote else 'already whole'}")
    rec = r.record()
    rec.update({"channel": r.name, "source": src, "at": int(time.time())})
    rec["templates"] = put_templates(r, new)
    r.save(rec)
    no = templates_problem(r, {})   # an edited one already there, checked again right before the switch
    if no:
        raise Refused(no)
    bun = inst.bun_path()
    if not bun:
        raise Refused("the service needs bun (https://bun.sh): install it, then run this again; nothing was switched")
    os.makedirs(os.path.dirname(r.unit), exist_ok=True)
    text = unit_text(inst, r, bun)
    tmp = r.unit + f".tmp-{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, r.unit)
    point(r, rid)
    link_commands(r)
    for d in ("config", "data", "state", "cache"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    layout.migrate(home=home, env={layout.ROOT_VAR: root})   # its folders on this layout from the start: nothing moves
    ok, why = activate(r, rid)
    prune(r)
    for n in run.notes:
        say(f"  - {n}")
    if not ok:
        say(f"  ✗ not healthy: {why}")
        return 1
    say(f"  done: current is {rid}. Next: `{os.path.join(r.bin, 'shepherdr')} doctor`")
    return 0


def uninstall(inst, a, home):
    """Removes the channel's install: its service and unit, releases, current, commands and templates. Its data
    (config, data, state, cache) and marker stay, as Stable's uninstall keeps the person's data, and so does a template
    the person edited (its hash isn't the one the install wrote, as Stable's uninstall tells them apart)."""
    r = Root(layout.root(), home)
    gone = [r.unit, os.path.join(r.unit + ".d", "failed-release.conf"), r.current, r.bin, r.releases, r.record_path]
    wrote = r.record().get("templates") or {}
    kept = []
    for n, digest in sorted(wrote.items()):
        p = os.path.join(r.templates, n)
        try:
            with open(p, "rb") as f:
                same = hashlib.sha256(f.read()).hexdigest() == digest
        except OSError:
            continue
        (gone.append(p) if same else kept.append(n))
        if os.path.lexists(p + ".new"):
            gone.append(p + ".new")
    if a.dry_run:
        for p in gone:
            if os.path.lexists(p):
                say(f"  remove  {p}")
        return 0
    if r.real:
        systemctl("disable", "--now", r.ch["unit"])
    for p in gone:
        if os.path.islink(p) or os.path.isfile(p):
            os.remove(p)
        elif os.path.isdir(p):
            shutil.rmtree(p)
    with contextlib.suppress(OSError):
        os.rmdir(r.unit + ".d")     # only when ours was all it held: the person's own overrides stay
    if r.real:
        systemctl("daemon-reload")
    say(f"Shepherdr {r.name.capitalize()} uninstalled from {r.root}. Its data folders and your own changes stay.")
    for n in kept:
        say(f"  kept {n}: you changed it ({r.templates})")
    return 0


def doctor(inst, a, home):
    """The channel's install checked: its marker, a whole release in current, its commands, its unit's lines, its
    templates safe from the rename pass, and on the real home its service answering as this channel. No tailnet share is
    looked for (a channel's service is on 127.0.0.1 only in phase 1)."""
    r = Root(layout.root(), home)
    bad = []
    cur = r.current_id()
    if not cur or not r.complete(cur):
        bad.append("no whole release installed (current names none)")
    elif not r.healthy(cur):
        bad.append(f"the release {cur} never passed its health: run the install again")
    for name in COMMANDS:
        if not os.path.exists(os.path.join(r.bin, name)):
            bad.append(f"{name} isn't linked in {r.bin}")
    try:
        with open(r.unit) as f:
            unit = f.read()
    except OSError:
        unit = ""
    for k, v in ((layout.ROOT_VAR, r.root), ("SHEPHERDR_SESSION", r.ch["session"]), ("SHEPHERDR_PORT", str(r.ch["port"]))):
        if f"Environment={k}={v}\n" not in unit:
            bad.append(f"its unit {r.unit} doesn't set {k}={v}")
    no = templates_problem(r, {})
    if no:
        bad.append(no)
    if r.real and not bad:
        ok, why = answers(r, wait=5)
        if not ok:
            bad.append(f"its service: {why}")
    say(f"Shepherdr {r.name.capitalize()} at {r.root}: " + ("whole" if not bad else "not whole"))
    for b in bad:
        say(f"  ✗ {b}")
    if cur:
        say(f"  release {cur}")
    return 1 if bad else 0
