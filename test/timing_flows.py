"""The timing harness's flows (test/timing.py): one throwaway real service on its own herdr-core session, the real web
app in a headless Chrome (test/timing_screen.ts) and a page on its WebSocket (test/timing_page.ts), and stand-in agents
in that core's terminals (test/timing_agent.py), with today's code everywhere: this checkout's service, shepherdr-task,
scheduler and built web app. Nothing is patched; only the agents are stand-ins, and GitHub is the flow check's fake gh
(test/flow/gh).

A Rig is that set-up. Each flow is a function rig -> one sample, a dict of milliseconds from its change:
  "seen"           to the frame the web app drew it in (None: it never came within the flow's limit)
  "on the socket"  to the message carrying it reaching a page's WebSocket
  "received"       to the agent having it (absent: that flow has nothing for an agent)
  "turns"          the agent turns it cost: a brief started and each message typed in, every agent's, from the change
                   until SETTLE_S after
plus what that flow names of its own. `idle()` counts what the rig does while nothing changes."""
import ctypes
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

import throwaway
import timing
import timing_tasks

ROOT = throwaway.ROOT
HERE = os.path.join(ROOT, "test")
FLOW = os.path.join(HERE, "flow")
START_LIMITS = ("start_load", "start_memory", "start_disk")   # harness.py's: every start limit off
SPACE = "sp1"
SETTLE_S = 20      # a flow ends once no agent took a turn for this long: longer than the scheduler's 15 s round
LIMIT_S = 150      # how long a flow waits for its change to be seen or received before it says it never was
TRUST = ("Accessing workspace:\r\n\r\n Do you trust the files in this folder?\r\n\r\n ❯ 1. Yes, proceed\r\n"
         "   2. No, exit\r\n\r\n Enter to confirm · Esc to exit\r\n")


def now():
    return time.time() * 1000


# A figure the browser could not give (it failed, or its look held before the change), or a pair that is not whole: not
# a slow screen, so it is no "never": figures() leaves it out of the percentiles and counts it apart.
UNMEASURED = timing.UNMEASURED


def within(t, t0, limit_s):
    """A time (ms since the epoch) the flow waited for -> the same time if it came within `limit_s` seconds of `t0`, else
    None (it never came in time). An integer and a float count alike (the page's JSON gives either); None, a failure
    (UNMEASURED) and anything not a number are kept as they are."""
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        return t
    return t if t - t0 <= limit_s * 1000 else None


def since(t0, t):
    return t if t is None or t == UNMEASURED else round(t - t0, 1)


def gap(socket, seen):
    """How long after the message reached a page's socket the screen drew it, from this one sample's own pair (the
    difference of two separately ranked p95s is not any attempt's gap). Without both of a pair (one never came, or the
    browser failed) there is no gap: UNMEASURED, counted apart. The figure that never came shows in its own row."""
    if socket is None or seen is None or UNMEASURED in (socket, seen):
        return UNMEASURED
    return round(seen - socket, 1)


class FlowFailed(RuntimeError):
    """A flow that could not finish, with what it had measured by then (`got`): the figure it never had is None, so
    its percentiles count the attempt as the slowest (timing.figures), never drop it."""

    def __init__(self, why, got):
        super().__init__(why)
        self.got = got


def js(v):
    """A value written into a look's JavaScript."""
    return json.dumps(v)


def is_turn(e):
    """An agent turn: a start in a terminal with a brief (its first turn, as timing_agent.py runs one) or a message
    typed in."""
    return e["ev"] == "input" or (e["ev"] == "start" and in_terminal(e) and bool(e.get("argv")))


def names_any(text, words):
    """Whether `text` names one of `words` as a whole word ("T-1" is not named by "T-12")."""
    return any(re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text or "") for w in words if w)


def turns_of(log, flow, until=None):
    """How many turns `flow` caused (its_turns)."""
    return len(its_turns(log, flow, until))


def turns_each(log, flows):
    """Each flow's turns, a turn counted once: one that several flows could claim (two settings changes both named by
    a late notice) goes to the latest of them that it came after."""
    sets = [its_turns(log, f) for f in flows]
    owner = {}
    for n, got in enumerate(sets):
        for i in got:
            if i not in owner or flows[n]["after"] >= flows[owner[i]]["after"]:
                owner[i] = n
    return [sum(1 for i in got if owner[i] == n) for n, got in enumerate(sets)]


def its_turns(log, flow, until=None):
    """The agent turns a flow caused, from its log of every agent's events. `flow` is what turns() gave: {"after": its
    change (ms), "about": the words that name its task (its id, its title), "terms": its agents' terminals, "within":
    when to stop counting (ms: a flow named only by a notice's words, which a later change's notice shares, counts only
    its own window)}. A turn is
    the flow's when its agent is one of the flow's (its worker, or an agent whose brief names the task: its reviewer)
    or its message names the task (in one of "to"'s terminals, when the flow names its notice's recipients), at or after the change, however late; a flow with no task to name ("about" empty)
    counts every turn from its change until it went quiet ("quiet")."""
    after, words = flow["after"], flow["about"]
    within = flow.get("within")
    until = within if until is None else until if within is None else min(until, within)
    if not words:
        return {i for i, e in enumerate(log) if after <= e["at"] < flow["quiet"] and is_turn(e)}
    terms = set(flow.get("terms") or ())
    terms |= {e["term"] for e in log if e["ev"] == "start" and in_terminal(e) and e.get("argv") and e["at"] >= after
              and names_any(e["argv"][-1], words)}
    to = set(flow.get("to") or ())   # a notice's recipients: its words count only there
    return {i for i, e in enumerate(log) if e["at"] >= after and (until is None or e["at"] < until) and is_turn(e)
            and (e["term"] in terms or (names_any(e.get("text", ""), words) and (not to or e["term"] in to)))}


class Page:
    """A page's WebSocket (timing_page.ts): every message, when it came, its size and the snapshot after it. `wait`
    gives when the message came: "on the socket"."""
    WHEN = "at"

    def __init__(self, svc, argv=None):
        argv = argv or ["bun", os.path.join(HERE, "timing_page.ts"), str(svc.port), svc.token_file()]
        self.p = subprocess.Popen(argv, cwd=ROOT, env=svc.env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  start_new_session=True)
        self.msgs = []
        self.cond = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            m = json.loads(line)
            with self.cond:
                self.msgs.append(m)
                self.cond.notify_all()

    def wait(self, test, after, timeout=LIMIT_S):
        """The first message at or after `after` (ms) that passes test(its snapshot) (test(the message) for one with
        none) -> its arrival time, or None by the timeout."""
        m = self.first(lambda m: test(m["snapshot"] if "snapshot" in m else m), after, timeout)
        return m and m[self.WHEN]

    def first(self, test, after, timeout=LIMIT_S):
        until, i = time.time() + timeout, 0
        with self.cond:
            while True:
                for m in self.msgs[i:]:
                    if m["at"] >= after and test(m):
                        return m
                i = len(self.msgs)
                left = until - time.time()
                if left <= 0:
                    return None
                self.cond.wait(left)

    def snapshot(self):
        with self.cond:
            return next((m["snapshot"] for m in reversed(self.msgs) if "snapshot" in m), None)

    def say(self, word):
        self.p.stdin.write(word + "\n")
        self.p.stdin.flush()

    def bytes_between(self, a, b):
        with self.cond:
            return sum(m.get("bytes", 0) for m in self.msgs if a <= m["at"] < b)

    def kinds_between(self, a, b):
        """{message type: [how many, bytes]} between two times (ms)."""
        out = {}
        with self.cond:
            for m in self.msgs:
                if a <= m["at"] < b and "bytes" in m:
                    c = out.setdefault(m["type"], [0, 0])
                    c[0] += 1
                    c[1] += m["bytes"]
        return out

    def close(self):
        throwaway.stop_group(self.p, 5)


class Screen(Page):
    """The real web app in a headless Chrome (timing_screen.ts), through the throwaway's page. What the developer sees
    is a look: a check of the page itself, run on every frame until it holds; `drawn(look)` gives the frame that
    painted it. Its messages are the app's own socket's ("at": when each came)."""

    def __init__(self, svc, chrome):
        super().__init__(svc, ["bun", os.path.join(HERE, "timing_screen.ts"), f"http://127.0.0.1:{svc.page_port}/?pane=tasks",
                               chrome, svc.root])   # the Tasks pane open, as its link opens it
        self.n = 0
        if not self.first(lambda m: m["type"] == "snapshot", 0, 60):
            raise RuntimeError("the web app in Chrome never got its snapshot (is web/dist built? `bun run build`)")

    def dead(self):
        """Whether Chrome (its program) has ended: a look that never comes is then no slow screen."""
        return self.p.poll() is not None

    def look(self, expr):
        """Starts a look: `expr`, JavaScript over the page (timing_screen.ts's helpers: __row, __ring, __text). -> its
        id. Started before the change, so the frame it reports is the first to show it."""
        self.n += 1
        i = f"look{self.n}"
        self.say(json.dumps({"look": i, "js": expr}))
        return i

    def drawn(self, look, timeout=LIMIT_S):
        """-> when the frame that first showed `look` was drawn (ms since the epoch), or None by the timeout."""
        m = self.first(lambda m: m["type"] == "look" and m["id"] == look, 0, timeout)
        return m and m["drawn"]

    def eval(self, expr, timeout=20):
        """-> the value of `expr` in the page now (JSON), or None."""
        self.n += 1
        i = f"eval{self.n}"
        self.say(json.dumps({"eval": i, "js": expr}))
        m = self.first(lambda m: m["type"] == "eval" and m["id"] == i, 0, timeout)
        return m and m["value"]

    def until(self, expr, timeout=30):
        """Waits until `expr` holds in the page (a set-up step, not timed) -> whether it did."""
        return self.drawn(self.look(expr), timeout) is not None


def in_terminal(e):
    """A stand-in's start in a terminal of the core (an agent), not shepherdr-task's look at the agent program
    (`claude --help`, `codex login status`), which runs outside any terminal."""
    return not e["term"].startswith("pid")


def tasks_of(snap):
    return [t for t in (snap or {}).get("tasks") or [] if isinstance(t, dict)]


def task_in(snap, ref):
    return next((t for t in tasks_of(snap) if t.get("id") == ref), None)


class Procs:
    """Every program the throwaway starts (its mark, throwaway.MARK), seen by looking at /proc every 5 ms: a program
    that starts and ends between two looks is missed, so counts are at least these. Linux only."""

    def __init__(self, token):
        if not os.path.isfile("/proc/self/environ"):
            raise RuntimeError("the timing harness counts programs from /proc: it runs on Linux only")
        self.tag = f"{throwaway.MARK}={token}".encode()
        self.seen = {}        # (pid, start tick) -> (when first seen, its name, its parent's name)
        self.stop = False
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while not self.stop:
            for name in os.listdir("/proc"):
                if not name.isdigit():
                    continue
                try:
                    with open(f"/proc/{name}/stat", "rb") as f:
                        fields = f.read().rsplit(b")", 1)[1].split()
                    start, parent = fields[19], fields[1].decode()
                    key = (int(name), start)
                    if key in self.seen:
                        continue
                    with open(f"/proc/{name}/environ", "rb") as f:
                        if self.tag not in f.read().split(b"\0"):
                            self.seen[key] = None
                            continue
                    with open(f"/proc/{name}/cmdline", "rb") as f:
                        argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
                    self.seen[key] = (now(), what(argv), self.name_of(parent))
                except (OSError, IndexError):
                    continue
            time.sleep(0.005)

    @staticmethod
    def name_of(pid):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                return what([a.decode(errors="replace") for a in f.read().split(b"\0") if a])
        except OSError:
            return "?"

    def between(self, a, b):
        """{program: how many started} between two times (ms)."""
        out = {}
        for v in list(self.seen.values()):
            if v and a <= v[0] < b:
                out[v[1]] = out.get(v[1], 0) + 1
        return out

    def parents(self, a, b):
        """{program: {the program that started it: how many}} between two times (ms)."""
        out = {}
        for v in list(self.seen.values()):
            if v and a <= v[0] < b:
                out.setdefault(v[1], {})
                out[v[1]][v[2]] = out[v[1]].get(v[2], 0) + 1
        return out


class StoreWatch:
    """The task store's own reads and saves, counted by the kernel (inotify, Linux only): a task list opened is a read
    (with the file's size then: the bytes it can take to read), one moved into place is a save. Procs sees only the
    programs a read starts; the service's own process reads the lists too, and this is the count that has those. Only the
    task lists count, as the store itself says which files are one (its `is_task_list`, asked of the files as they are
    when a count is asked for): not the lock files, the half-written copies or the scheduler's own files."""
    IN_ACCESS, IN_MODIFY, IN_MOVED_TO, IN_OPEN = 0x1, 0x2, 0x80, 0x20
    HEAD = struct.Struct("iIII")

    def __init__(self, folder):
        libc = ctypes.CDLL(None, use_errno=True)
        self.fd = libc.inotify_init1(os.O_CLOEXEC)
        if self.fd < 0 or libc.inotify_add_watch(self.fd, folder.encode(), self.IN_OPEN | self.IN_MOVED_TO) < 0:
            raise RuntimeError(f"inotify on {folder}: {os.strerror(ctypes.get_errno())}")
        self.folder = folder
        self.events = []      # (when, "open" | "save", file name, the file's size at the time)
        self.stop = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        import select
        while not self.stop:
            if not select.select([self.fd], [], [], 0.2)[0]:
                continue
            buf, at, i = os.read(self.fd, 65536), now(), 0
            while i + self.HEAD.size <= len(buf):
                _, mask, _, n = self.HEAD.unpack_from(buf, i)
                name = buf[i + self.HEAD.size:i + self.HEAD.size + n].rstrip(b"\0").decode(errors="replace")
                i += self.HEAD.size + n
                if name.endswith(".json"):
                    try:
                        size = os.stat(os.path.join(self.folder, name)).st_size
                    except OSError:
                        size = 0
                    self.events.append((at, "save" if mask & self.IN_MOVED_TO else "open", name, size))

    def between(self, a, b):
        """{"reads": task lists opened, "read bytes": their sizes together, "saves": task lists saved} between two times
        (ms)."""
        store = timing_tasks.store_code()
        window = [e for e in list(self.events) if a <= e[0] < b]      # before the look below, which opens files too
        lists = {n for n in {e[2] for e in window}
                 if store.is_task_list(store.read_list(os.path.join(self.folder, n)))}
        got = [e for e in window if e[2] in lists]
        return {"reads": sum(1 for e in got if e[1] == "open"), "read bytes": sum(e[3] for e in got if e[1] == "open"),
                "saves": sum(1 for e in got if e[1] == "save")}


def what(argv):
    """A program's short name: hc's and shepherdr-task's own command named, a python3 -c by its first words."""
    if not argv:
        return "?"
    names = [os.path.basename(a) for a in argv[:3]]
    if names[0] in ("python3", "python") or names[0].startswith("python3."):
        if len(argv) > 2 and argv[1] == "-c":
            return "python3 -c " + " ".join(argv[2].split())[:48]
        if len(argv) > 2 and os.path.basename(argv[1]) == "shepherdr-task":
            return f"shepherdr-task {argv[2]}"
        return f"python3 {names[1] if len(names) > 1 else ''}".strip()
    if names[0] in ("hc", "herdr-core") and len(argv) > 1:
        return f"hc {argv[1]}"
    if names[0] == "git" and len(argv) > 1:
        return "git " + next((a for a in argv[1:] if not a.startswith("-") and "/" not in a), "")
    return names[0]


class Service(throwaway.Service):
    """The throwaway service with /bin/sh as the person's shell and the flow check's fake GitHub. shepherdr-task starts
    an agent inside $SHELL -ic (launch.in_shell), and the person's own shell profile would put the installed agents
    back first on PATH: the shell's own start is so left out of a task start's figures.
    `tap_log` (set by a Rig made with tap=True): the service reaches herdr-core through test/timing_tap.py, which counts
    every list-read poll's bytes, both ways, into that file; every other hc call runs the real hc as it is."""

    tap_log = None

    def env(self, **more):
        gh = os.path.join(self.root, "gh")
        if self.tap_log:
            more = {"SHEPHERDR_HC": os.path.join(self.bin, "hc-tap"), "TIMING_TAP_LOG": self.tap_log,
                    "TIMING_REAL_HC": shutil.which("hc", path=throwaway.unguarded(os.environ.get("PATH", "/usr/bin:/bin"))), **more}
        return super().env(SHELL="/bin/sh", SHEPHERDR_TASK_GH=os.path.join(self.bin, "gh"), FLOW_GH_DIR=gh,
                           FLOW_GH_REMOTE=os.path.join(self.root, "remote.git"), GIT_CONFIG_NOSYSTEM="1",
                           GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="T",
                           GIT_COMMITTER_EMAIL="t@example.invalid", **more)


def wire_between(log, a, b):
    """The tap's log (timing_tap.py: a line per poll with "at", "on", "request", "response") -> its polls with `a` <= at
    <= `b`, summed, in all and by machine."""
    out = {"polls": 0, "request bytes": 0, "response bytes": 0, "by machine": {}}
    try:
        rows = [json.loads(x) for x in open(log).read().splitlines() if x.strip()]
    except OSError:
        rows = []
    for r in rows:
        if not a <= r["at"] <= b:
            continue
        m = out["by machine"].setdefault(r["on"], {"polls": 0, "request bytes": 0, "response bytes": 0})
        for t in (out, m):
            t["polls"] += 1
            t["request bytes"] += r["request"]
            t["response bytes"] += r["response"]
    return out


class Rig:
    """A throwaway service, its page, a scratch GitHub-like repo and a space's Assistant, every agent a stand-in."""

    def __init__(self, tree=ROOT, tap=False):
        """`tree`: the code it runs: this checkout, or a fresh install's folder (fresh_install). `tap`: count the service's
        list-read polls to herdr-core in bytes, both ways (wire()); off by default, since it puts one more program on the
        link, which the other flows' timings should not carry."""
        import timing
        self.chrome = timing.chrome()
        if not self.chrome:
            raise RuntimeError("no headless Chrome for the web app: set SHEPHERDR_TEST_CHROME")
        if not os.path.isfile(os.path.join(tree, "web", "dist", "index.html")):
            raise RuntimeError("the web app isn't built: `bun run build` first")
        self.svc = Service(tree=tree, page=throwaway.free_port())
        s = self.svc
        # the task lists where the service's own watch looks (where().tasks under SHEPHERDR_HOME), as on an install
        s.store = os.path.join(s.shep, "data", "tasks")
        os.makedirs(s.store)
        os.makedirs(os.path.join(s.root, "gh"))
        self.logs = os.path.join(s.root, "agents")
        os.makedirs(os.path.join(self.logs, "do"))
        for agent in ("claude", "codex"):
            p = os.path.join(s.bin, agent)
            with open(p, "w") as f:
                # its own Claude Code folder: its session logs, read as a real agent's, never the account's ~/.claude
                f.write(f'#!/bin/sh\nCLAUDE_CONFIG_DIR="{os.path.join(s.root, "claude")}" exec "{sys.executable}" '
                        f'"{os.path.join(HERE, "timing_agent.py")}" "{self.logs}" "$@"\n')
            os.chmod(p, 0o755)
        for name in ("gh", "whole.py"):
            shutil.copy(os.path.join(FLOW, name), os.path.join(s.bin, name))
        os.chmod(os.path.join(s.bin, "gh"), 0o755)
        self.tap = tap
        if tap:
            s.tap_log = os.path.join(s.root, "tap.jsonl")
            real = shutil.which("hc", path=throwaway.unguarded(os.environ.get("PATH", "/usr/bin:/bin")))
            if not real:
                raise RuntimeError("no hc on PATH: the wire count has nothing to tap")
            wrapper = os.path.join(s.bin, "hc-tap")
            with open(wrapper, "w") as f:
                f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(HERE, "timing_tap.py")}" "$@"\n')
            os.chmod(wrapper, 0o755)
        self.settings({})
        self.page = self.screen = self.procs = self.store = None
        self.asks = 0
        self.workers = {}

    def wire(self, a, b):
        """The service's list-read polls (core/tasklists.js's reader, one `machine.exec` each) that came back between `a`
        and `b` (ms since the epoch), as they went over the link to herdr-core, whole frames counted, both ways: {"polls",
        "request bytes", "response bytes", "by machine": {name: {"polls", "request bytes", "response bytes"}}}. Without a
        tap there is no sample: {"no sample": True, "why"}. A poll is counted when its answer arrives; the one that
        was on its way at `a` or at `b` falls in the window it ended in."""
        if not self.tap:
            return {"no sample": True, "why": "this rig has no tap on the service's link to herdr-core"}
        return wire_between(self.svc.tap_log, a, b)

    def settings(self, tasks):
        """The settings file: every start limit off, worktrees inside the rig, `tasks` over them."""
        with open(self.svc.settings, "w") as f:
            json.dump({"everywhere": {"machine": dict.fromkeys(START_LIMITS),
                                      "tasks": {"worktree_root": os.path.join(self.svc.root, "worktrees"), **tasks}}}, f)

    def __enter__(self):
        try:
            self.procs = Procs(self.svc.token)
            self.store = StoreWatch(self.svc.store)
            self.svc.start()
            self.repo = self._repo()
            self.page = Page(self.svc)
            self.screen = Screen(self.svc, self.chrome)
            self.assistant = self.run_agent("assistant", {"shepherdr.role": "coordinator",
                                                          "shepherdr.coordinator.space": SPACE})
            # its first turn, as a person's first message gives it: Shepherdr tells an Assistant its settings only
            # after one (assistant_settings.settings_pass), the whole block once
            t0 = now()
            self.svc.hc("send", self.assistant, "Hello")
            # the scheduler, as on the machine that serves the web app, where it always runs (scheduler.ensure_scheduler:
            # elsewhere only while a task is at work); started as it starts it
            r = self.svc.hc("run", "--bg", "--json", "--keep", "--no-parent", "--no-notify", "--name",
                            "shepherdr-automations", "--cwd", self.svc.root, "--", *self.ht("scheduler"))
            if r.returncode != 0:
                raise RuntimeError(f"the scheduler: {r.stderr or r.stdout}")
            if not self.event(self.assistant, "input", t0, 60, lambda e: "shepherdr-setting" in e["text"]):
                raise RuntimeError("the Assistant was never told its settings")
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.procs:
            self.procs.stop = True
        if self.store:
            self.store.stop = True
        for p in (self.page, self.screen):
            if p:
                p.close()
        self.svc.close()

    # ---- set-up --------------------------------------------------------------------------------------------------

    def git(self, *a, cwd=None):
        return subprocess.run(["git", *a], cwd=cwd or self.repo, env=self.svc.env(), check=True, capture_output=True,
                              text=True).stdout

    def _repo(self):
        """A scratch repo whose origin reads as github.com/flow/shop: pushes go to a bare repo here, which the fake gh
        merges into (harness.Throwaway.repo's)."""
        self.repo = path = os.path.join(self.svc.root, f"timing-{os.getpid()}")
        os.makedirs(path)
        self.git("init", "-q", "-b", "main")
        with open(os.path.join(path, "README"), "w") as f:
            f.write("a scratch repo\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "First")
        remote = os.path.join(self.svc.root, "remote.git")
        self.git("init", "-q", "--bare", "-b", "main", remote, cwd=self.svc.root)
        self.git("remote", "add", "origin", "https://github.com/flow/shop.git")
        self.git("config", f"url.{remote}.insteadOf", "https://github.com/flow/shop.git")
        self.git("push", "-q", "-u", "origin", "main")
        return path

    def run_agent(self, name, labels):
        """A stand-in agent in a terminal of the throwaway core. -> its terminal id, once it runs."""
        argv = ["run", "--bg", "--json", "--name", name, "--cwd", self.repo]
        for k, v in labels.items():
            argv += ["--label", f"{k}={v}"]
        r = self.svc.hc(*argv, "--", "claude")
        if r.returncode != 0:
            raise RuntimeError(f"hc run: {r.stderr or r.stdout}")
        term = json.loads(r.stdout)["address"]
        if not self.event(term, "start", 0, 20):
            raise RuntimeError(f"the stand-in agent {name} never started")
        return term

    def add(self, title, *more):
        """A new task, once the page lists it (the person taps what they see). -> its id, as the page shows it."""
        r = self.task("add", title, "--space", SPACE, *more, "--json")
        if r.returncode != 0:
            raise RuntimeError(f"add: {r.stderr or r.stdout}")
        ref = json.loads(r.stdout)["ref"]
        if not self.page.wait(lambda s: task_in(s, ref), 0, 60):
            raise RuntimeError(f"the page never listed {ref}")
        return ref

    def start(self, ref):
        """Starts a task as the page's Start does. -> (when, the worker's terminal), once its stand-in runs."""
        known = {e["term"] for e in self.log()}
        t0 = now()
        st, body = self.action({"type": "task-start", "chat": f"{ref}/worker", "now": True})
        if st != 200 or not json.loads(body).get("ok"):
            raise RuntimeError(f"task-start {ref}: {st} {body[:300]}")
        e = self.event(None, "start", t0, LIMIT_S, lambda e: in_terminal(e) and e["term"] not in known)
        if not e:
            raise FlowFailed(f"{ref}'s worker never started: {self.svc.hc('ls').stdout[-800:]}", {"received": None})
        self.workers[ref] = e["term"]
        return t0, e

    # ---- the agents' side ----------------------------------------------------------------------------------------

    def event(self, term, ev, after, timeout=LIMIT_S, test=lambda e: True):
        """The first event `ev` (of that agent, or any) at or after `after` -> it, or None by the timeout."""
        until = time.time() + timeout
        while True:
            for e in self.log(term):
                if e["ev"] == ev and e["at"] >= after and test(e):
                    return e
            if time.time() > until:
                return None
            time.sleep(0.01)

    def log(self, term=None):
        out = []
        for name in os.listdir(self.logs):
            if name.endswith(".jsonl") and (term is None or name == f"{term}.jsonl"):
                with open(os.path.join(self.logs, name)) as f:
                    out += [json.loads(x) for x in f if x.strip()]
        return sorted(out, key=lambda e: e["at"])

    def turns(self, a, b):
        """Every agent turn between two times (ms), whoever caused it: the idle count's."""
        return sum(1 for e in self.log() if a <= e["at"] < b and is_turn(e))

    def tell(self, term, ask):
        with open(os.path.join(self.logs, "do", term), "a") as f:
            f.write(json.dumps(ask) + "\n")

    def in_agent(self, term, argv):
        """Runs argv inside that agent's terminal, as it would. -> a function that waits for its "ran" event."""
        self.asks += 1
        ask_id = f"a{self.asks}"
        self.tell(term, {"run": argv, "id": ask_id})
        return lambda timeout=LIMIT_S: self.event(term, "ran", 0, timeout, lambda e: e["id"] == ask_id)

    def seen(self, test, after, look, timeout=LIMIT_S):
        """When the developer sees a change: -> {"seen": the frame the web app first showed it in (`look`, a
        Screen.look started before the change), "on the socket": when the message carrying it reached a page (`test`
        on its snapshot), "screen after socket": the screen's own wait after the socket's, of this one change}, each
        in ms since `after`, None if not within the timeout. A browser that failed gives "seen" and the gap as
        UNMEASURED and says why ("screen error"): the page's and the agent's figures are kept (`drawn`)."""
        sock = self.page.wait(test, after, timeout)
        drawn, why = self.drawn(look, max(1, timeout - (now() - after) / 1000), after)   # both watched to after + timeout
        out = {"seen": since(after, drawn), "on the socket": since(after, sock)}
        out["screen after socket"] = gap(out["on the socket"], out["seen"])
        return {**out, "screen error": why} if why else out

    def watch(self, expr):
        """A look on the screen (Screen.look), started before the change -> its id, or None if the browser failed: the
        flow goes on, its screen figure unmeasured, so the worker's action and timings are not lost."""
        try:
            return self.screen.look(expr)
        except Exception:
            return None

    def drawn(self, look, timeout=LIMIT_S, after=None):
        """-> (when the browser drew `look`, ms since the epoch: None if not within the timeout, UNMEASURED if the
        browser failed; why it failed, or None). Never raises for the browser: what the worker did stays measured."""
        if look is None:
            return UNMEASURED, "the browser failed before the change: its look was never started"
        try:
            drawn = self.screen.drawn(look, timeout)
            if drawn is None and not self.screen.dead():
                print(f"    (not on screen; the rows say: {self.screen.eval(SAY_ROWS)})", file=sys.stderr)
        except Exception as e:
            return UNMEASURED, f"the browser failed: {str(e)[-300:]}"
        if drawn is None and self.screen.dead():
            return UNMEASURED, "Chrome ended before it drew the change"
        elif drawn is not None and after is not None and drawn < after - 20:
            return UNMEASURED, f"the screen showed it before the change: its look is wrong ({look})"
        return drawn, None

    def tidy(self, expr, until=None):
        """A step on the screen after the change that only puts it back (closes a dialog): a browser that fails here
        leaves what was measured as it is."""
        try:
            self.screen.eval(expr)
            if until:
                self.screen.until(until)
        except Exception:
            pass

    def ht(self, *args):
        """shepherdr-task's argv, as an agent's terminal runs it (the service's wrapper of this checkout's)."""
        return [os.path.join(self.svc.bin, "shepherdr-task"), *args]

    def task(self, *args, timeout=120):
        """This checkout's shepherdr-task, as the person's shell runs it."""
        return subprocess.run(self.ht(*args), cwd=self.repo, env=self.svc.env(), capture_output=True, text=True,
                              timeout=timeout)

    def action(self, body):
        """POST /api/action, as the page sends one. -> (status, body)."""
        with open(self.svc.token_file()) as f:
            token = f.read().strip()
        req = urllib.request.Request(f"http://127.0.0.1:{self.svc.port}/api/action", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {token}", "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def restart_service(self):
        """Ends the service and starts it again as Service.start does (its core and agents stay). -> when it started."""
        s = self.svc
        throwaway.stop_group(s.service)
        t0 = now()
        s.service = subprocess.Popen(["bun", "service/main.ts"], cwd=s.tree, env=s.env(), stdout=s.log,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        return t0

    def settle(self, t0, about=(), terms=(), to=(), within=False):
        """Waits until no agent took a turn for SETTLE_S (at most 2 * SETTLE_S after t0), so the next flow starts on a quiet
        rig. -> the flow's turns, to count once the whole run is over (turns_of): a turn that comes late still goes
        to the flow that caused it. `within`: a flow named only by a notice's words counts only to the end of this wait."""
        while True:
            last = max([t0] + [e["at"] for e in self.log() if e["at"] >= t0 and is_turn(e)])
            wake = max(last / 1000 + SETTLE_S, t0 / 1000 + SETTLE_S)
            if time.time() >= wake or time.time() > t0 / 1000 + 2 * SETTLE_S:
                break
            time.sleep(min(1.0, max(0.05, wake - time.time())))
        flow = {"after": t0, "about": [w for w in about if w], "terms": [t for t in terms if t], "to": [t for t in to if t],
                "quiet": now()}
        return {**flow, "within": flow["quiet"]} if within else flow


SAY_PAGE = "location.search + ' | ' + document.body.innerText.replace(/\\s+/g, ' ').slice(0, 700)"
# what the screen's rows say, when a look never held (a flow's own diagnosis)
SAY_ROWS = "[...document.querySelectorAll('[data-task-row]')].map(r => r.innerText.replace(/\\s+/g, ' ')).slice(0, 12)"


# ---- the flows ------------------------------------------------------------------------------------------------------

AT_WORK = "/^(Working|Idle)/.test(__ring({}) || '')"   # a row's status icon says it works (or its agent rests)


def task_start(rig, n):
    """The person taps Start on a task: the worker gets its brief (the last word of its argv); its row's status icon
    says it works."""
    title = f"Start {n}"
    ref = rig.add(title)
    look = rig.watch(AT_WORK.format(js(title)))
    t0, e = rig.start(ref)
    seen = rig.seen(lambda s: (task_in(s, ref) or {}).get("state") == "working", t0, look)
    return {**seen, "received": since(t0, e["at"]), "turns": rig.settle(t0, [ref, title], [e["term"]])}


def started(rig, title):
    """A started task, the setup of a flow that times something else: a start that fails fails its setup."""
    ref = rig.add(title)
    try:
        rig.start(ref)
    except FlowFailed as e:
        raise RuntimeError(f"setup: {e}") from e
    return ref, rig.workers[ref]


def answer(rig, n):
    """A worker's typed ask (`shepherdr-task ask`), answered by its Assistant (`shepherdr-task answer`): the worker's
    `wait-for` returns the answer; the task's row no longer shows the ask. Also how long the ask took to reach the
    Assistant ("asked"), from the worker's ask returning to the Assistant's news."""
    title = f"Answer {n}"
    ref, w = started(rig, title)
    ran = rig.in_agent(w, rig.ht("ask", ref, "Which colour?", "--choice", "Red", "--choice", "Blue"))()
    wait = re.search(r"wait-for ([0-9a-f]+)", (ran or {}).get("out", ""))
    if not wait:
        raise RuntimeError(f"ask: {ran}")
    wait = wait.group(1)
    waited = rig.in_agent(w, rig.ht("wait-for", wait, "--timeout", str(LIMIT_S)))
    news = rig.event(rig.assistant, "input", ran["at"], LIMIT_S, lambda e: wait in e["text"])
    asking = f"(__text({js(title)}) || '').includes('Which colour')"
    if not rig.screen.until(asking, LIMIT_S):
        raise RuntimeError(f"{title}'s row never showed its ask: {rig.screen.eval(f'[__ring({js(title)}), __text({js(title)})]')}")
    look = rig.watch(f"__row({js(title)}) !== null && !{asking}")
    t0 = now()
    rig.in_agent(rig.assistant, rig.ht("answer", ref, "--wait", wait, "Red"))
    got = waited()
    seen = rig.seen(lambda s: task_in(s, ref) and not task_in(s, ref).get("typedAsk"), t0, look)
    ok = got and '"answered"' in got["out"]
    return {**seen, "received": since(t0, got["at"]) if ok else None,
            "asked": since(ran["at"], news and news["at"]), "turns": rig.settle(ran["at"], [ref, title, wait], [w])}


def prompt(rig, n):
    """A worker's screen shows a trust prompt and its status says blocked, as Claude Code's does: its row's status
    icon says Needs you. Nothing goes to an agent: only the person may answer it."""
    title = f"Prompt {n}"
    ref, w = started(rig, title)
    time.sleep(1)
    look = rig.watch(f"(__ring({js(title)}) || '').startsWith('Needs you')")
    rig.tell(w, {"show": TRUST, "blocked": "permission"})
    t0 = rig.event(w, "shown", 0, 30)["at"]
    seen = rig.seen(lambda s: any(x.get("task") == ref or ref in str(x.get("chat", "")) for x in s.get("needs") or [])
                    or (task_in(s, ref) or {}).get("state") == "needs", t0, look)
    return {**seen, "turns": rig.settle(t0, [ref, title], [w])}


# the app's Settings, opened as the list's Settings row opens it, and closed with Esc
OPEN_SETTINGS = ("(() => { const x = [...document.querySelectorAll('button')]"
                 ".find(b => b.textContent.trim() === 'Settings'); x && x.click(); return !!x })()")
SETTINGS_TASKS = ("(() => { const d = document.querySelector('[role=dialog]'); const x = d && [...d.querySelectorAll('button')]"
                  ".find(b => b.textContent.trim() === 'Tasks'); x && x.click(); return !!x })()")
PROOF = "document.querySelector('[role=switch][aria-label=\"Proof\"]')"
CLOSE = "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))"


def settings_change(rig, n):
    """The person changes a setting (Proof, for everything; a line of the Assistant's settings, where Must fix shows only
    while Review is on) with Settings open: its switch shows the new value; the Assistant is told
    (<shepherdr-setting name="proof">, a turn)."""
    value = n % 2 == 1   # the rig starts at Proof's default, on
    told_as = f'name="proof" value="{"on" if value else "off"}"'    # the notice of this change (assistant_settings)
    rig.screen.eval(OPEN_SETTINGS)
    rig.screen.until("!!document.querySelector('[role=dialog]')")
    rig.screen.eval(SETTINGS_TASKS)
    if not rig.screen.until(f"{PROOF} !== null"):
        raise RuntimeError("Settings never showed its Proof switch")
    look = rig.watch(f"{PROOF}?.getAttribute('aria-checked') === {js(str(value).lower())}")
    t0 = now()
    st, body = rig.action({"type": "config", "place": "all", "key": "proof", "value": value})
    if st != 200 or not json.loads(body).get("ok"):
        raise FlowFailed(f"config: {st} {body[:300]}", {"seen": None, "on the socket": None, "received": None})
    seen = rig.seen(lambda s: ((s.get("config") or {}).get("all") or {}).get("proof") is value, t0, look)
    told = rig.event(rig.assistant, "input", t0, LIMIT_S, lambda e: names_any(e["text"], [told_as]))
    rig.tidy(CLOSE, "!document.querySelector('[role=dialog]')")
    # the notice of Proof off names no task: a later change's (another flow's setup, the next sample) is not this one's
    return {**seen, "received": since(t0, told and told["at"]),
            "turns": rig.settle(t0, [told_as], [], to=[rig.assistant], within=True)}


def reconnect(rig, n):
    """The network goes away (the web app's socket closes and can't open again; a page's socket too); meanwhile a task
    is added; the network comes back (dmalis/shepherdr#704's case). "seen": until the web app, reconnecting on its
    own, shows the new task's row; the page's socket: how long to its first snapshot, whether that already has the new
    task ("current"), and how long until the socket does ("current on the socket")."""
    title = f"Reconnect {n}"
    rig.page.say("drop")
    rig.screen.eval("(window.__away = true, __closeSockets(), true)")
    time.sleep(0.5)
    r = rig.task("add", title, "--space", SPACE, "--json")
    ref = json.loads(r.stdout)["ref"]
    look = rig.watch(f"__row({js(title)}) !== null")
    t0 = now()
    rig.tidy("(window.__away = false, true)")
    rig.page.say("open")
    first = rig.page.first(lambda m: m["type"] == "snapshot", t0)
    current = rig.page.wait(lambda s: task_in(s, ref), t0)
    drawn, why = rig.drawn(look, after=t0)
    out = {"seen": since(t0, drawn), "on the socket": since(t0, first and first["at"]),
           "current": bool(first and task_in(first["snapshot"], ref)), "current on the socket": since(t0, current),
           "turns": rig.settle(t0, [ref, title], [])}
    return {**out, "screen error": why} if why else out


def restart(rig, n):
    """The service restarts (an install's last step): how long until the install's own check passes ("healthy":
    tools/sync/install.py's web check, its probe and retries, run against the throwaway), until /api/state answers
    ("answers"), and until the web app, reconnecting on its own, shows the list live again ("seen": a frame after its
    new socket's first message, no "Last known" on the page)."""
    t0 = rig.restart_service()
    look = rig.watch(f"(window.__lastMessage || 0) > {t0} && !document.body.innerText.includes('Last known')")
    health = {}
    threading.Thread(target=lambda: health.update(why=web_served(rig.svc), at=now()), daemon=True).start()
    answered = None
    while now() - t0 < LIMIT_S * 1000:
        if rig.svc.get("/api/state", quiet=True) is not None:
            answered = now()
            break
        time.sleep(0.02)
    first = rig.page.first(lambda m: m["type"] == "snapshot", t0)
    drawn, why = rig.drawn(look, after=t0)
    while "at" not in health and now() - t0 < LIMIT_S * 1000:
        time.sleep(0.02)
    out = {"seen": since(t0, drawn), "on the socket": since(t0, first and first["at"]),
           "healthy": since(t0, health.get("at")) if "at" in health and not health.get("why") else None,
           "answers": since(t0, answered), "turns": rig.settle(t0)}
    if why:
        out["screen error"] = why
    if health.get("why") or "at" not in health:
        raise FlowFailed(f"the install's check: {health.get('why', 'never ended')}", out)
    return out


def web_served(svc):
    """tools/sync/install.py's web check against the throwaway, run by tools/sync/health.py as the install runs it: its
    retries and deadline. Its probe (the installed shepherdr-task saying where the service's files are) answers the
    throwaway's folder instead: the real one would name the live service's. -> None, or why not."""
    from unittest import mock
    sys.path.insert(0, ROOT)
    from tools.sync import health, install
    s = type("Install", (), {"live": True, "share": ROOT, "home": None})()   # home: only the probe reads it
    with mock.patch.object(install, "probe", lambda *a: {"dir": svc.data}):
        got = health.health([install.web_check(s)])
    return (got.failed or (None, None))[1]


def commit_in(rig, w, n):
    """The worker commits a change in its worktree (its own terminal's folder). Its words differ every time: a file a
    merged task left (a task that completes) with the same words would be no change."""
    got = rig.in_agent(w, ["sh", "-c", f"echo {n} {time.time()} > change-{n}.txt && git add -A && git commit -qm 'Change {n}'"])()
    if not got or got["code"] != 0:
        raise RuntimeError(f"commit: {got}")


def open_task(rig, ref):
    """The screen opens a task's thread by its link (?task=<id>), as a shared link or a notification opens it: a tap
    on a stand-in's row opens its Start dialog instead (the app sees no agent of its own on it)."""
    t = now()
    rig.screen.eval(f"(location.href = '/?task=' + encodeURIComponent({js(ref)}), true)")
    if not rig.screen.first(lambda m: m["type"] == "snapshot", t, 60):
        raise RuntimeError(f"{ref}'s thread never loaded: {rig.screen.eval(SAY_PAGE)}")


def close_task(rig):
    """Back to the Tasks list, by its link."""
    t = now()
    try:
        rig.screen.eval("(location.href = '/?pane=tasks', true)")
        rig.screen.first(lambda m: m["type"] == "snapshot", t, 60)
        rig.screen.until("document.querySelectorAll('[data-task-row]').length > 0")
    except Exception:    # the browser failed after the change: what the worker did stays measured
        pass


# the task's thread's line of what runs in the background (web/plugins/chat/jobs.tsx), its words
JOBS = "(document.querySelector('.jobs')?.innerText || '')"


def review(rig, n):
    """One review round as the worker runs it, with its task open on the screen: `shepherdr-task reviewed` starts the
    reviewer, which gets its prompt ("received"; its size: "prompt chars"); the task's thread shows it running in the
    background ("seen"). The reviewer works until the harness ends its turn with a verdict of known words (in its
    session log, as Claude Code writes one). Then the worker's `wait-for` returns ("result woken"), and it runs
    `reviewed` again, as a worker does, which records the round from the reviewer's log and prints its words: "result
    received" when that output has the verdict's own mark. The thread shows the reviewer done ("reviewer done seen").
    That is not the verdict: the app draws no mark of a verdict itself, so when the developer sees it is not measured.
    The worker's wait is 90 s (LIMITS)."""
    title = f"Review {n}"
    ref, w = started(rig, title)
    commit_in(rig, w, n)
    open_task(rig, ref)
    known = {e["term"] for e in rig.log()}
    hold = os.path.join(rig.logs, "hold")
    open(hold, "w").close()      # the reviewer stays at its review (timing_agent.py)
    look = rig.watch(f"/review/i.test({JOBS}) && !/finished|\\bdone\\b/i.test({JOBS})")
    try:
        t0 = now()
        ran = rig.in_agent(w, rig.ht("reviewed", ref))
        rv = rig.event(None, "start", t0, LIMIT_S, lambda e: in_terminal(e) and e["term"] not in known)
    finally:
        os.remove(hold)
    seen = rig.seen(lambda s: (task_in(s, ref) or {}).get("subagents"), t0, look)
    ran = ran()
    name = re.search(r"wait-for (\S+)", (ran or {}).get("out", "") + (ran or {}).get("err", ""))
    out = {**seen, "received": since(t0, rv and rv["at"]),
           "prompt chars": len(rv["argv"][-1]) if rv and rv["argv"] else None,
           "result woken": None, "result received": None, "reviewer done seen": None, "reviewer done on the socket": None,
           "reviewer done screen after socket": UNMEASURED}   # a review that ends early has no pair: not the slowest
    turns = lambda: rig.settle(t0, [ref, title], [w, rv and rv["term"]])
    if not rv or not name:
        close_task(rig)
        raise FlowFailed(f"reviewed: {ran}", {**out, "turns": turns()})
    try:
        return reviewed_round(rig, n, ref, w, rv, name.group(1), out, turns)
    except FlowFailed:
        raise
    except Exception as e:   # after the change: the attempt stays, as far as it got
        close_task(rig)
        raise FlowFailed(f"review: {e}", {**out, "turns": turns()}) from e


def reviewed_round(rig, n, ref, w, rv, wait, out, turns):
    """review's second half: the reviewer gives its verdict; the worker hears it."""
    waited = rig.in_agent(w, rig.ht("wait-for", wait, "--timeout", str(LIMITS["review"]["result woken"] // 1000)))
    time.sleep(2)
    mark = f"timing mark {n}-{random.randrange(1 << 30):x}"
    # one job's line says its state ("done"), several say "finished"; an ended one may also leave the line
    finished = rig.watch(f"!/review/i.test({JOBS}) || /finished|\\bdone\\b/i.test({JOBS})")
    rig.tell(rv["term"], {"done": True, "say": f"Must fix:\n\n- **Blocker.** {mark}: a finding the harness made.\n\nVerdict: must fix"})
    t1 = rig.event(rv["term"], "done", 0, 30)["at"]
    woke = waited()
    recorded = rig.in_agent(w, rig.ht("reviewed", ref))() if woke and woke["code"] == 0 else None
    said = (recorded or {}).get("out", "") + (recorded or {}).get("err", "")
    rig.tell(rv["term"], {"exit": 0})
    shown = rig.seen(lambda s: any(x.get("ended") for x in (task_in(s, ref) or {}).get("subagents") or []), t1, finished)
    out.update({"result woken": since(t1, woke["at"] if woke and woke["code"] == 0 else None),
                "result received": since(t1, recorded["at"]) if mark in said and "must fix" in said.lower() else None,
                "reviewer done seen": shown["seen"], "reviewer done on the socket": shown["on the socket"],
                "reviewer done screen after socket": shown["screen after socket"],
                **({"screen error": shown["screen error"]} if shown.get("screen error") else {})})
    close_task(rig)
    out["turns"] = turns()
    if out["result received"] is None:
        raise FlowFailed(f"the worker never got the reviewer's verdict: {said[-600:]}", out)
    return out


def check(rig, n):
    """A pull request's check fails on GitHub (the fake gh's checks.json): the task's row says its check failed
    ("seen"); its worker gets <shepherdr-github> news ("received"). The task said ready first, so its pull request is
    open and passing."""
    title = f"Check {n}"
    ref, w = started(rig, title)
    commit_in(rig, w, n)
    ready = rig.in_agent(w, rig.ht("ready", ref, "--summary", "A change", "--vision", "1. none\n2. no\n3. no"))()
    if not ready or ready["code"] != 0:
        raise RuntimeError(f"ready: {ready}")
    if not rig.page.wait(lambda s: ((task_in(s, ref) or {}).get("pr") or {}).get("checks") == "passed", 0):
        raise RuntimeError(f"{ref}'s pull request never showed as passing")
    look = rig.watch(f"/fail/i.test((__ring({js(title)}) || '') + ' ' + (__text({js(title)}) || ''))")
    checks = os.path.join(rig.svc.root, "gh", "checks.json")
    t0 = now()
    with open(checks + ".tmp", "w") as f:
        json.dump({"rows": [{"__typename": "CheckRun", "name": "check", "status": "COMPLETED", "conclusion": "FAILURE"}],
                   "required": ["check"]}, f)
    os.replace(checks + ".tmp", checks)
    seen = rig.seen(lambda s: ((task_in(s, ref) or {}).get("pr") or {}).get("checks") == "failed", t0, look)
    told = rig.event(w, "input", t0, LIMIT_S, lambda e: "shepherdr-github" in e["text"])
    turns = rig.settle(t0, [ref, title], [w])
    os.remove(checks)
    rig.task("stop", ref)   # its pull request stays; a stopped task gets no more news of it
    return {**seen, "received": since(t0, told and told["at"]), "turns": turns}


# a figure watched for less than LIMIT_S, ms: its "never" shows this deadline
def complete(rig, n):
    """A task completes, the whole way a person takes it (the fresh-install flow's, and a baseline of its own): the task
    is added, started, its worker commits and says `ready` (no review, no proof), and its checks pass; merging when
    they do, the task is done. Each step's own wait, from the one before: "added on the socket" (the page's socket has
    the task), "worker received" (the brief), "ready command" (`shepherdr-task ready` returns: it opens the pull
    request), "done on the socket" (from ready's end: the pull request merged and the task done), and "total" from the
    add to done. The work between (the worker's own edits) is a commit here, so none of it is measured."""
    title = f"Complete {n}"
    t0 = now()
    out = {"added on the socket": None, "worker received": None, "ready command": None, "done on the socket": None,
           "total": None}
    ref = w = None
    try:
        ref = rig.add(title)
        added = rig.page.wait(lambda s: task_in(s, ref), t0)
        out["added on the socket"] = since(t0, added)
        t1, e = rig.start(ref)
        w = rig.workers[ref]
        out["worker received"] = since(t1, e["at"])
        commit_in(rig, w, n)
        t2 = now()
        ready = rig.in_agent(w, rig.ht("ready", ref, "--summary", "A change", "--vision", "1. none\n2. no\n3. no"))()
        out["ready command"] = since(t2, ready and ready["at"])
    except FlowFailed as e:
        raise FlowFailed(str(e), {**out, **(e.got or {}), "turns": _turns(rig, t0, ref, title, w)}) from e
    except Exception as e:      # each step it got through stays measured, the ones after it count as the slowest
        raise FlowFailed(f"{type(e).__name__}: {e}", {**out, "turns": _turns(rig, t0, ref, title, w)}) from e
    if not ready or ready["code"] != 0:
        raise FlowFailed(f"ready: {ready}", {**out, "turns": rig.settle(t0, [ref, title], [w])})
    t3 = ready["at"]
    done = rig.page.wait(lambda s: (task_in(s, ref) or {}).get("state") == "done", t3)
    out.update({"done on the socket": since(t3, done), "total": since(t0, done)})
    out["turns"] = rig.settle(t0, [ref, title], [w])
    if done is None:
        raise FlowFailed(f"{ref} never showed as done: {task_in(rig.page.snapshot() or {}, ref)}", out)
    return out


def _turns(rig, t0, ref, title, w):
    """The agent turns of a flow that failed on the way (what it had cost so far), None if they can't be counted."""
    try:
        return rig.settle(t0, [x for x in (ref, title) if x], [w] if w else [])
    except Exception:
        return None


PAUSED = 3        # the working tasks "pause everything" stops
STOP_LIMIT_S = 90  # how long the rows are watched for showing the stop


def pause_everything(rig, n):
    """The person's pause everything, as the commands make it today: every schedule of the space stops (`auto pause
    --space --all`) and each working task is stopped (`stop`: its agent is interrupted, and the task says why it
    stopped). A space of PAUSED tasks at work, each agent held in a turn (the hold file: a turn that does not end by
    itself), a one-hour schedule, and STARTING_MS (the 90 s a task counts as just started) gone by. From the first
    command's start: "commands done" (all PAUSED + 1 commands, one after another, returned), "paused on the socket" (the
    page's socket shows the schedule off), "interrupts reached" (the last agent's terminal took its interrupt) and
    "rows show stopped" (the web app's rows, drawn: every task's status icon says Paused, what a stopped task's row shows;
    None if one still says anything else after STOP_LIMIT_S).
    The turns it costs agents are the count (0 if nothing wrote to any of them)."""
    name = f"Look around {n}"
    r = rig.task("auto", "add", name, "--space", SPACE, "--when", "every 1h", "--prompt", "look around", "--json")
    if r.returncode != 0:
        raise RuntimeError(f"auto add: {r.stderr or r.stdout}")
    hold = os.path.join(rig.logs, "hold")
    open(hold, "w").close()
    try:
        workers = [started(rig, f"Pause {n}.{k}") for k in range(PAUSED)]
    finally:
        os.remove(hold)
    time.sleep(95)    # core/tasks.js's STARTING_MS: a task started less than 90 s ago reads Working whatever it does
    titles = [f"Pause {n}.{k}" for k in range(PAUSED)]
    look = rig.watch("[" + ", ".join(js(t) for t in titles) + "].every(t => (__ring(t) || '') === 'Paused')")
    t0 = now()
    cmds = [("auto", "pause", "--space", SPACE, "--all")] + [("stop", ref) for ref, _ in workers]
    codes = [rig.task(*c).returncode for c in cmds]
    ended = now()
    paused = rig.page.wait(lambda s: any(a["name"] == name and not a["on"] for v in (s.get("automations") or {}).values()
                                         for a in v), t0)
    reached = [rig.event(w, "interrupt", t0, 30) for _, w in workers]
    stopped, why = rig.drawn(look, max(1, STOP_LIMIT_S - (now() - t0) / 1000), t0)    # the deadline is from the first command
    stopped = within(stopped, t0, STOP_LIMIT_S)    # a frame past the deadline is no sample
    out = {"commands done": since(t0, ended), "paused on the socket": since(t0, paused),
           "interrupts reached": since(t0, max(e["at"] for e in reached)) if all(reached) else None,
           "rows show stopped": since(t0, stopped),
           **({"screen error": why} if why else {}),
           "turns": rig.settle(t0, [], [w for _, w in workers])}
    for _, w in workers:
        rig.tell(w, {"exit": 0})
    if any(codes) or not all(reached) or paused is None or stopped is None:
        raise FlowFailed(f"pause everything: commands {codes}, interrupts {[bool(e) for e in reached]}, schedule off on "
                         f"the socket {paused is not None}, every row drawn stopped {stopped is not None}", out)
    return out


ROUNDS = 3


def review_rounds(rig, n):
    """A task's review rounds one after another (ROUNDS, the setting's own maximum), no screen: each round the worker
    commits and runs `reviewed`, which starts the reviewer with its prompt; the reviewer ends its turn with a verdict of
    known words, and the worker's `wait-for` and a second `reviewed` take the result. Per round k: "round k received"
    (the reviewer has its prompt), "round k prompt chars" (its size: it grows with what came before), "round k result
    received" (from the verdict to the worker's second `reviewed` printing it). The screen's own wait is the review
    flow's; this one is what a round costs the agents, and the prompt a later round starts with."""
    title = f"Rounds {n}"
    ref, w = started(rig, title)
    t_start, out, terms = now(), {}, [w]
    hold = os.path.join(rig.logs, "hold")
    for k in range(1, ROUNDS + 1):
        out.update({f"round {k} received": None, f"round {k} prompt chars": None, f"round {k} result received": None})
    try:
        for k in range(1, ROUNDS + 1):
            commit_in(rig, w, k)
            known = {e["term"] for e in rig.log()}
            open(hold, "w").close()      # the reviewer stays at its review (timing_agent.py)
            try:
                t0 = now()
                ran = rig.in_agent(w, rig.ht("reviewed", ref))
                rv = rig.event(None, "start", t0, LIMIT_S, lambda e: in_terminal(e) and e["term"] not in known)
            finally:
                os.remove(hold)
            ran = ran()
            said = (ran or {}).get("out", "") + (ran or {}).get("err", "")
            name = re.search(r"wait-for (\S+)", said)
            if not rv or not name:
                raise RuntimeError(f"round {k}: reviewed: {said[-400:]}")
            terms.append(rv["term"])
            out[f"round {k} received"] = since(t0, rv["at"])
            out[f"round {k} prompt chars"] = len(rv["argv"][-1]) if rv["argv"] else None
            waited = rig.in_agent(w, rig.ht("wait-for", name.group(1), "--timeout", "90"))
            time.sleep(1)
            mark = f"timing mark {n}-{k}-{random.randrange(1 << 30):x}"
            rig.tell(rv["term"], {"done": True, "say": f"Must fix:\n\n- **Blocker.** {mark}: a finding.\n\nVerdict: must fix"})
            t1 = rig.event(rv["term"], "done", 0, 30)["at"]
            woke = waited()
            recorded = rig.in_agent(w, rig.ht("reviewed", ref))() if woke and woke["code"] == 0 else None
            text = (recorded or {}).get("out", "") + (recorded or {}).get("err", "")
            rig.tell(rv["term"], {"exit": 0})
            if mark in text and "must fix" in text.lower():
                out[f"round {k} result received"] = since(t1, recorded["at"])
            else:
                raise RuntimeError(f"round {k}: the worker never got the verdict: {text[-400:]}")
    except Exception as e:     # after the first change: the attempt stays, as far as it got
        raise FlowFailed(f"review rounds: {e}", {**out, "turns": rig.settle(t_start, [ref, title], terms)}) from e
    out["turns"] = rig.settle(t_start, [ref, title], terms)
    return out


def fresh_install(runs, say=print):
    """A fresh install, the way a person gets Shepherdr (install.sh --root <scratch> --yes --no-hooks, into a folder
    of its own, never the real home), then its service started from that folder and a task taken the whole way
    (complete): per run, "install" (install.sh's own time), "service up" (from the service started to the rig's web app
    answering and its Assistant told its settings: everything up to the first flow), the complete flow's own figures,
    and "reached done" (whether the task got to done). Every attempted install is one sample: a step that failed leaves
    what the steps before it measured, and every figure it never reached counts as the slowest (timing.figures), never
    dropped. -> (its samples, its failures), as timing.run_flow."""
    import timing
    samples, failed = [], []
    for n in range(runs):
        root = tempfile.mkdtemp(prefix="shep-fresh-")
        got = {name: None for name in FRESH if name != "turns"}
        got["reached done"] = False
        why = None
        try:
            t0 = now()
            r = subprocess.run([os.path.join(ROOT, "install.sh"), "--root", root, "--yes", "--no-hooks"], cwd=ROOT,
                               capture_output=True, text=True, timeout=300)
            got["install"] = since(t0, now()) if r.returncode == 0 else None
            if r.returncode != 0:
                raise RuntimeError(f"install.sh: {(r.stderr or r.stdout)[-300:]}")
            t1 = now()
            with Rig(tree=os.path.join(root, ".local", "share", "shepherdr")) as rig:
                got["service up"] = since(t1, now())
                rig.settings(NEEDS["task completes"])
                time.sleep(SETTLE_S)
                try:
                    got.update(complete(rig, n))
                    got["reached done"] = True
                except FlowFailed as e:
                    why = str(e)
                    got.update(e.got or {})
                except Exception as e:      # a step after the install's: the attempt stays, as far as it got
                    why = f"{type(e).__name__}: {e}"
                if isinstance(got.get("turns"), dict):
                    timing.counted([[got]], rig.log())
        except Exception as e:
            why = why or str(e)
        got["load"] = round(os.getloadavg()[0], 1)
        if why:
            failed.append(f"failed: {why[-400:]}")
        samples.append(got)
        say(f"  fresh install {n + 1}/{runs}: {failed[-1] if why else got}")
        shutil.rmtree(root, True)
    return samples, failed


def scheduler_on_list(tasks, size, runs=10, active=3, window=45, say=print):
    """The real scheduler against a big list with tasks at work (the scheduler skips a list with none): a rig, `active`
    tasks started, the list of their folder made `tasks` and `size` big (timing_tasks.inflate, under the store's lock),
    then over `window` seconds with nothing else running the lock's held share (the scheduler's and the service's
    own; timing_tasks.LockWatch), the lists read and saved (StoreWatch) and the programs started; then `runs` of `show`
    and `edit` of an active task, the person's commands with the scheduler running. -> {"list bytes", "tasks", "active",
    "lock held": %, "reads", "read bytes", "saves", "programs", "show", "edit", "load"}."""
    with Rig() as rig:
        refs = [started(rig, f"Active {k}")[0] for k in range(active)]
        path = timing_tasks.list_files(rig.svc.store)[0]
        out = {"tasks": tasks, "active": active, "list bytes": timing_tasks.inflate(path, tasks, size)}
        time.sleep(SETTLE_S)
        lock = timing_tasks.store_code().lock_path(path)
        load = [os.getloadavg()[0]]
        with timing_tasks.LockWatch(lock) as watch:
            a = now()
            time.sleep(window)
            b = now()
        out.update({"seconds": window, "lock held": watch.share(), **rig.store.between(a, b),
                    "programs": sum(rig.procs.between(a, b).values()), "turns": rig.turns(a, b)})
        say(f"    the scheduler on {out['list bytes']} bytes: {out}")
        for name, cmd in (("show", ("show", refs[0], "--json")), ("edit", ("edit", refs[0], "--title", None))):
            def one(cmd=cmd, k=[0]):
                k[0] += 1
                t0 = time.perf_counter()
                r = rig.task(*[f"Active edited {k[0]}" if c is None else c for c in cmd])
                if r.returncode != 0:
                    raise RuntimeError(r.stderr)
                return (time.perf_counter() - t0) * 1000
            vals, bad, loads, tries = timing_tasks.timed_each(runs, one)
            out[name] = {**timing_tasks.summary(vals, loads), "attempts": tries, **({"failed": bad} if bad else {})}
            say(f"    {name}: { {k: v for k, v in out[name].items() if k not in ('samples', 'attempts')} }")
        load.append(os.getloadavg()[0])
        out["load"] = [round(min(load), 1), round(max(load), 1)]
        states = []
        for ref in refs:        # the tasks at work stayed at work, so the window measured what it says
            r = rig.task("show", ref, "--json")
            try:
                states.append(json.loads(r.stdout).get("state"))
            except ValueError:
                states.append(None)
        out["active tasks' states after"] = states
        return out


LIMITS = {"review": {"result woken": 90_000, "result received": 90_000}}  # the worker's wait-for --timeout 90

FLOWS = {"task start": task_start, "answer": answer, "prompt": prompt, "review": review, "check": check,
         "settings change": settings_change, "reconnect": reconnect, "restart": restart,
         "task completes": complete, "pause everything": pause_everything, "review rounds": review_rounds}
# the figures each flow gives: one every attempt failed to reach in setup still says "no sample" (timing.figures)
SEEN = ("seen", "on the socket", "screen after socket")
FIGURES = {"task start": SEEN + ("received", "turns"),
           "answer": SEEN + ("received", "asked", "turns"),
           "prompt": SEEN + ("turns",),
           "review": SEEN + ("received", "prompt chars", "result woken", "result received", "reviewer done seen",
                             "reviewer done on the socket", "reviewer done screen after socket", "turns"),
           "check": SEEN + ("received", "turns"),
           "settings change": SEEN + ("received", "turns"),
           "reconnect": ("seen", "on the socket", "current", "current on the socket", "turns"),
           "restart": ("seen", "on the socket", "healthy", "answers", "turns"),
           "task completes": ("added on the socket", "worker received", "ready command", "done on the socket", "total", "turns"),
           "pause everything": ("commands done", "paused on the socket", "interrupts reached",
                                "rows show stopped", "turns"),
           "review rounds": tuple(f"round {k} {w}" for k in range(1, ROUNDS + 1)
                                  for w in ("received", "prompt chars", "result received")) + ("turns",)}
# a fresh install's own figures, and those of the flow it ends with
FRESH = ("install", "service up", "reached done") + FIGURES["task completes"]
# what a flow needs set first (the settings file's tasks section), else none of these
NEEDS = {"review": {"review": True, "review_rounds": 3, "proof": False},
         "check": {"proof": False, "merge": "ask"},
         "task completes": {"review": False, "proof": False, "merge": "checks"},
         "review rounds": {"review": True, "review_rounds": ROUNDS, "proof": False}}


BIG_TASKS = 220
BIG_BYTES = 1_000_000


def big_list(rig, tasks=None, size=None):
    """The big-list fixture (upstream's 900 KB list re-read per tab; a big list that hung status, dmalis/shepherdr#820):
    a second folder whose task list holds BIG_TASKS done tasks and about BIG_BYTES, made by `add` once and copied, as
    a busy project's year of tasks. -> the list file's size in bytes."""
    folder = os.path.join(rig.svc.root, f"big-{os.getpid()}")
    os.makedirs(folder)
    r = subprocess.run(rig.ht("add", "The first of many", "--space", SPACE, "--folder", folder, "--json"), cwd=folder,
                       env=rig.svc.env(), capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"add: {r.stderr or r.stdout}")
    path = next(p for p in timing_tasks.list_files(rig.svc.store) if folder in open(p).read())
    return timing_tasks.inflate(path, tasks or BIG_TASKS, size or BIG_BYTES)


def idle(rig, seconds=60):
    """Nothing changes: the programs the rig starts, the task lists read and saved, one page's bytes and the machine's
    load. First with the page open (the web app in Chrome and a page on its socket, the bytes counted on that one),
    then with no page at all (both gone), then with the page open and one task at work (its agent mid-turn). -> {"page
    open": {...}, "no page": {...}, "task at work": {...}}, each {"seconds", "programs": {name: count}, "from", "bytes",
    "messages", "turns", "tasks at work" (how many: none, none, one), "store": {"reads", "read bytes", "saves"},
    "wire" (the service's list-read polls to herdr-core, both directions, from a Rig made with tap=True: Rig.wire),
    "load": [at its start, at its end]}. Run it on a rig no flow has used, so the count is the tasks it names. The programs
    are what /proc shows (Procs): a read the service makes in its own process is not one, so the lists' own count is the
    kernel's (StoreWatch). "bytes" is the one page's incoming socket traffic, none with no page: the traffic of the
    machine's own (hc exec output, git, gh) is not counted, and "read bytes" is the lists' sizes at each open, the most
    a read can take."""
    out = {}
    held = None
    for case in ("page open", "no page", "task at work"):
        if case == "no page":
            rig.page.say("drop")
            rig.screen.say("drop")
        elif case == "task at work":
            t = now()
            rig.page.say("open")
            rig.screen.say("open")
            rig.page.first(lambda m: m["type"] == "snapshot", t)
            rig.screen.first(lambda m: m["type"] == "snapshot", t)
            hold = os.path.join(rig.logs, "hold")
            open(hold, "w").close()        # its agent stays at its brief until the harness ends the turn
            try:
                held = started(rig, "At work")[1]
            finally:
                os.remove(hold)
        time.sleep(3)
        a, load = now(), os.getloadavg()[0]
        time.sleep(seconds)
        b = now()
        progs = rig.procs.between(a, b)
        out[case] = {"seconds": seconds, "tasks at work": 1 if held else 0, "programs": progs,
                     # the service's own list reads, each one program on the machine (core/tasklists.js's reader)
                     "service list reads": sum(c for p, c in progs.items() if p.startswith("python3 -c import hashlib")),
                     "from": rig.procs.parents(a, b), "bytes": rig.page.bytes_between(a, b),
                     "messages": rig.page.kinds_between(a, b),
                     "turns": rig.turns(a, b), "store": rig.store.between(a, b), "wire": rig.wire(a, b),
                     "load": [round(load, 1), round(os.getloadavg()[0], 1)]}
    rig.tell(held, {"done": True})
    rig.tell(held, {"exit": 0})
    return out
