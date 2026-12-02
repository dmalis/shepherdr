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
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import throwaway

ROOT = throwaway.ROOT
HERE = os.path.join(ROOT, "test")
FLOW = os.path.join(HERE, "flow")
START_LIMITS = ("start_load", "start_memory", "start_disk")   # harness.py's: every start limit off
SPACE = "sp1"
SETTLE_S = 20      # after a flow's change, how long its turns are counted: longer than the scheduler's 15 s round
LIMIT_S = 150      # how long a flow waits for its change to be seen or received before it says it never was
TRUST = ("Accessing workspace:\r\n\r\n Do you trust the files in this folder?\r\n\r\n ❯ 1. Yes, proceed\r\n"
         "   2. No, exit\r\n\r\n Enter to confirm · Esc to exit\r\n")


def now():
    return time.time() * 1000


def since(t0, t):
    return None if t is None else round(t - t0, 1)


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
    """The real web app in a headless Chrome (timing_screen.ts), through the throwaway's page: every message on the
    app's own socket and the frame after the app took it in. `wait` gives that frame: "seen", on screen."""
    WHEN = "drawn"

    def __init__(self, svc, chrome):
        super().__init__(svc, ["bun", os.path.join(HERE, "timing_screen.ts"), f"http://127.0.0.1:{svc.page_port}/",
                               chrome, svc.root])
        if not self.first(lambda m: m["type"] == "snapshot", 0, 60):
            raise RuntimeError("the web app in Chrome never got its snapshot (is web/dist built? `bun run build`)")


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
    back first on PATH: the shell's own start is so left out of a task start's figures."""

    def env(self, **more):
        gh = os.path.join(self.root, "gh")
        return super().env(SHELL="/bin/sh", SHEPHERDR_TASK_GH=os.path.join(self.bin, "gh"), FLOW_GH_DIR=gh,
                           FLOW_GH_REMOTE=os.path.join(self.root, "remote.git"), GIT_CONFIG_NOSYSTEM="1",
                           GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="T",
                           GIT_COMMITTER_EMAIL="t@example.invalid", **more)


class Rig:
    """A throwaway service, its page, a scratch GitHub-like repo and a space's Assistant, every agent a stand-in."""

    def __init__(self):
        import timing
        self.chrome = timing.chrome()
        if not self.chrome:
            raise RuntimeError("no headless Chrome for the web app: set SHEPHERDR_TEST_CHROME")
        if not os.path.isfile(os.path.join(ROOT, "web", "dist", "index.html")):
            raise RuntimeError("the web app isn't built: `bun run build` first")
        self.svc = Service(page=throwaway.free_port())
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
        self.settings({})
        self.page = self.screen = self.procs = None
        self.asks = 0
        self.workers = {}

    def settings(self, tasks):
        """The settings file: every start limit off, worktrees inside the rig, `tasks` over them."""
        with open(self.svc.settings, "w") as f:
            json.dump({"everywhere": {"machine": dict.fromkeys(START_LIMITS),
                                      "tasks": {"worktree_root": os.path.join(self.svc.root, "worktrees"), **tasks}}}, f)

    def __enter__(self):
        try:
            self.procs = Procs(self.svc.token)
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
            raise RuntimeError(f"{ref}'s worker never started: {self.svc.hc('ls').stdout[-800:]}")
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
        """Agent turns between two times, every agent's: a start in a terminal with a brief (its first turn, as
        timing_agent.py runs one) and each message typed in. A flow's window (its change until SETTLE_S after it)
        holds the turns it set off, the brief's of the agents it started included."""
        return sum(1 for e in self.log() if a <= e["at"] < b and (
            e["ev"] == "input" or (e["ev"] == "start" and in_terminal(e) and e.get("argv"))))

    def tell(self, term, ask):
        with open(os.path.join(self.logs, "do", term), "a") as f:
            f.write(json.dumps(ask) + "\n")

    def in_agent(self, term, argv):
        """Runs argv inside that agent's terminal, as it would. -> a function that waits for its "ran" event."""
        self.asks += 1
        ask_id = f"a{self.asks}"
        self.tell(term, {"run": argv, "id": ask_id})
        return lambda timeout=LIMIT_S: self.event(term, "ran", 0, timeout, lambda e: e["id"] == ask_id)

    def seen(self, test, after, timeout=LIMIT_S):
        """When the developer sees a change: -> {"seen": the frame the web app drew it in, "on the socket": when the
        message carrying it reached a page}, each in ms since `after`, None if not within the timeout."""
        sock = self.page.wait(test, after, timeout)
        drawn = self.screen.wait(test, after, timeout if sock is None else 30)
        return {"seen": since(after, drawn), "on the socket": since(after, sock)}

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

    def settle(self, t0):
        """Waits until SETTLE_S after t0 -> the agent turns from t0 until then."""
        time.sleep(max(0, t0 / 1000 + SETTLE_S - time.time()))
        return self.turns(t0, now())


# ---- the flows ------------------------------------------------------------------------------------------------------

def task_start(rig, n):
    """The person taps Start on a task: the worker gets its brief (the last word of its argv); the page shows it
    working."""
    ref = rig.add(f"Start {n}")
    t0, e = rig.start(ref)
    seen = rig.seen(lambda s: (task_in(s, ref) or {}).get("state") == "working", t0)
    return {**seen, "received": since(t0, e["at"]), "turns": rig.settle(t0)}


def started(rig, title):
    ref = rig.add(title)
    rig.start(ref)
    return ref, rig.workers[ref]


def answer(rig, n):
    """A worker's typed ask (`shepherdr-task ask`), answered by its Assistant (`shepherdr-task answer`): the worker's
    `wait-for` returns the answer; the page's task row drops the ask. Also how long the ask took to reach the
    Assistant ("asked"), from the worker's ask returning to the Assistant's news."""
    ref, w = started(rig, f"Answer {n}")
    ran = rig.in_agent(w, rig.ht("ask", ref, "Which colour?", "--choice", "Red", "--choice", "Blue"))()
    wait = re.search(r"wait-for ([0-9a-f]+)", (ran or {}).get("out", ""))
    if not wait:
        raise RuntimeError(f"ask: {ran}")
    wait = wait.group(1)
    waited = rig.in_agent(w, rig.ht("wait-for", wait, "--timeout", str(LIMIT_S)))
    news = rig.event(rig.assistant, "input", ran["at"], LIMIT_S, lambda e: wait in e["text"])
    t0 = now()
    rig.in_agent(rig.assistant, rig.ht("answer", ref, "--wait", wait, "Red"))
    got = waited()
    seen = rig.seen(lambda s: task_in(s, ref) and not task_in(s, ref).get("typedAsk"), t0)
    ok = got and '"answered"' in got["out"]
    return {**seen, "received": since(t0, got["at"]) if ok else None,
            "asked": since(ran["at"], news and news["at"]), "turns": rig.settle(t0)}


def prompt(rig, n):
    """A worker's screen shows a trust prompt and its status says blocked, as Claude Code's does: the page shows its
    card. Nothing goes to an agent: only the person may answer it."""
    ref, w = started(rig, f"Prompt {n}")
    time.sleep(1)
    rig.tell(w, {"show": TRUST, "blocked": "permission"})
    t0 = rig.event(w, "shown", 0, 30)["at"]
    seen = rig.seen(lambda s: any(x.get("task") == ref or ref in str(x.get("chat", "")) for x in s.get("needs") or [])
                    or (task_in(s, ref) or {}).get("state") == "needs", t0)
    return {**seen, "turns": rig.settle(t0)}


def settings_change(rig, n):
    """The person changes a setting (Proof, for everything; a line of the Assistant's settings, where Must fix shows only
    while Review is on): the page shows the new value; the Assistant is told (<shepherdr-setting name="proof">, a
    turn)."""
    value = n % 2 == 1   # the rig starts at Proof's default, on
    t0 = now()
    st, body = rig.action({"type": "config", "place": "all", "key": "proof", "value": value})
    if st != 200 or not json.loads(body).get("ok"):
        raise RuntimeError(f"config: {st} {body[:300]}")
    seen = rig.seen(lambda s: ((s.get("config") or {}).get("all") or {}).get("proof") is value, t0)
    told = rig.event(rig.assistant, "input", t0, LIMIT_S, lambda e: 'shepherdr-setting name="proof"' in e["text"])
    return {**seen, "received": since(t0, told and told["at"]), "turns": rig.settle(t0)}


def reconnect(rig, n):
    """A page's socket drops; meanwhile a task is added; the page opens it again (dmalis/shepherdr#704's case): how
    long to the first snapshot on the socket, whether it already has the new task ("current"), and how long until the
    socket does ("current on the socket"). The socket's own figures: the web app's reconnect waits its own backoff,
    which the restart flow times on screen."""
    rig.page.say("drop")
    time.sleep(0.5)
    r = rig.task("add", f"Reconnect {n}", "--space", SPACE, "--json")
    ref = json.loads(r.stdout)["ref"]
    t0 = now()
    rig.page.say("open")
    first = rig.page.first(lambda m: m["type"] == "snapshot", t0)
    current = rig.page.wait(lambda s: task_in(s, ref), t0)
    return {"on the socket": since(t0, first and first["at"]), "current": bool(first and task_in(first["snapshot"], ref)),
            "current on the socket": since(t0, current), "turns": rig.settle(t0)}


def restart(rig, n):
    """The service restarts (an install's last step): how long until the install's own check would pass ("healthy":
    fork/sync/install.py's service_page: its service.json written, /api/health answering with that id, / serving the
    built app), until /api/state answers ("answers"), and until the web app, reconnecting on its own, draws a whole
    snapshot again ("seen")."""
    t0 = rig.restart_service()
    answered = healthy = None
    while now() - t0 < LIMIT_S * 1000 and not (answered and healthy):
        if not answered and rig.svc.get("/api/state", quiet=True) is not None:
            answered = now()
        if not healthy and service_page_ok(rig.svc):
            healthy = now()
        time.sleep(0.02)
    first = rig.page.first(lambda m: m["type"] == "snapshot", t0)
    drawn = rig.screen.first(lambda m: m["type"] == "snapshot", t0)
    return {"seen": since(t0, drawn and drawn["drawn"]), "on the socket": since(t0, first and first["at"]),
            "healthy": since(t0, healthy), "answers": since(t0, answered), "turns": rig.settle(t0)}


def service_page_ok(svc):
    """The install's check of a restarted service (fork/sync/install.py's service_page), against the throwaway."""
    try:
        with open(os.path.join(svc.data, "service.json"), encoding="utf-8") as f:
            info = json.load(f)
        auth = {"Authorization": f"Bearer {open(svc.token_file()).read().strip()}"}
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/health", headers=auth), timeout=5) as r:
            if (json.loads(r.read(200_000)) or {}).get("id") != info["id"]:
                return False
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{info['port']}/", headers=auth), timeout=5) as r:
            return r.status == 200 and b"<html" in r.read(4000).lower()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def commit_in(rig, w, n):
    """The worker commits a change in its worktree (its own terminal's folder)."""
    got = rig.in_agent(w, ["sh", "-c", f"echo {n} > change-{n}.txt && git add -A && git commit -qm 'Change {n}'"])()
    if not got or got["code"] != 0:
        raise RuntimeError(f"commit: {got}")


def review(rig, n):
    """One review round as the worker runs it: `shepherdr-task reviewed` starts the reviewer, which gets its prompt
    ("received"; its size: "prompt chars"); the page shows it under the task ("seen"). The reviewer works until the
    harness ends its turn with a verdict of known words (in its session log, as Claude Code writes one). Then the
    worker's `wait-for` returns ("result woken"), and it runs `reviewed` again, as a worker does, which records the
    round from the reviewer's log and prints its words: "result received" when that output has the verdict's own
    mark; the page shows the task's review as changes asked ("result seen")."""
    ref, w = started(rig, f"Review {n}")
    commit_in(rig, w, n)
    known = {e["term"] for e in rig.log()}
    hold = os.path.join(rig.logs, "hold")
    open(hold, "w").close()      # the reviewer stays at its review (timing_agent.py)
    try:
        t0 = now()
        ran = rig.in_agent(w, rig.ht("reviewed", ref))
        rv = rig.event(None, "start", t0, LIMIT_S, lambda e: in_terminal(e) and e["term"] not in known)
    finally:
        os.remove(hold)
    seen = rig.seen(lambda s: (task_in(s, ref) or {}).get("subagents"), t0)
    ran = ran()
    name = re.search(r"wait-for (\S+)", (ran or {}).get("out", "") + (ran or {}).get("err", ""))
    out = {**seen, "received": since(t0, rv and rv["at"]),
           "prompt chars": len(rv["argv"][-1]) if rv and rv["argv"] else None}
    if not rv or not name:
        raise RuntimeError(f"reviewed: {ran}")
    waited = rig.in_agent(w, rig.ht("wait-for", name.group(1), "--timeout", "90"))
    time.sleep(2)
    mark = f"timing mark {n}-{random.randrange(1 << 30):x}"
    rig.tell(rv["term"], {"done": True, "say": f"Must fix:\n\n- **Blocker.** {mark}: a finding the harness made.\n\nVerdict: must fix"})
    t1 = rig.event(rv["term"], "done", 0, 30)["at"]
    woke = waited()
    recorded = rig.in_agent(w, rig.ht("reviewed", ref))() if woke and woke["code"] == 0 else None
    said = (recorded or {}).get("out", "") + (recorded or {}).get("err", "")
    shown = rig.seen(lambda s: (task_in(s, ref) or {}).get("review") == "changes", t1)
    out.update({"result woken": since(t1, woke["at"] if woke and woke["code"] == 0 else None),
                "result received": since(t1, recorded["at"]) if mark in said and "must fix" in said.lower() else None,
                "result seen": shown["seen"], "result on the socket": shown["on the socket"]})
    rig.tell(rv["term"], {"exit": 0})
    out["turns"] = rig.settle(t0)
    if out["result received"] is None:
        raise RuntimeError(f"the worker never got the reviewer's verdict: {said[-600:]}")
    return out


def check(rig, n):
    """A pull request's check fails on GitHub (the fake gh's checks.json): the page's task row shows it failed
    ("seen"); its worker gets <shepherdr-github> news ("received"). The task said ready first, so its pull request is
    open and passing."""
    ref, w = started(rig, f"Check {n}")
    commit_in(rig, w, n)
    ready = rig.in_agent(w, rig.ht("ready", ref, "--summary", "A change", "--vision", "1. none\n2. no\n3. no"))()
    if not ready or ready["code"] != 0:
        raise RuntimeError(f"ready: {ready}")
    if not rig.page.wait(lambda s: ((task_in(s, ref) or {}).get("pr") or {}).get("checks") == "passed", 0):
        raise RuntimeError(f"{ref}'s pull request never showed as passing")
    checks = os.path.join(rig.svc.root, "gh", "checks.json")
    t0 = now()
    with open(checks + ".tmp", "w") as f:
        json.dump({"rows": [{"__typename": "CheckRun", "name": "check", "status": "COMPLETED", "conclusion": "FAILURE"}],
                   "required": ["check"]}, f)
    os.replace(checks + ".tmp", checks)
    seen = rig.seen(lambda s: ((task_in(s, ref) or {}).get("pr") or {}).get("checks") == "failed", t0)
    told = rig.event(w, "input", t0, LIMIT_S, lambda e: "shepherdr-github" in e["text"])
    turns = rig.settle(t0)
    os.remove(checks)
    rig.task("stop", ref)   # its pull request stays; a stopped task gets no more news of it
    return {**seen, "received": since(t0, told and told["at"]), "turns": turns}


FLOWS = {"task start": task_start, "answer": answer, "prompt": prompt, "review": review, "check": check,
         "settings change": settings_change, "reconnect": reconnect, "restart": restart}
# what a flow needs set first (the settings file's tasks section), else none of these
NEEDS = {"review": {"review": True, "review_rounds": 3, "proof": False},
         "check": {"proof": False, "merge": "ask"}}


BIG_TASKS = 220
BIG_BYTES = 1_000_000


def big_list(rig):
    """The big-list fixture (upstream's 900 KB list re-read per tab; a big list that hung status, dmalis/shepherdr#820):
    a second folder whose task list holds BIG_TASKS done tasks and about BIG_BYTES, made by `add` once and copied, as
    a busy project's year of tasks. -> the list file's size in bytes."""
    import fcntl
    folder = os.path.join(rig.svc.root, f"big-{os.getpid()}")
    os.makedirs(folder)
    r = subprocess.run(rig.ht("add", "The first of many", "--space", SPACE, "--folder", folder, "--json"), cwd=folder,
                       env=rig.svc.env(), capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"add: {r.stderr or r.stdout}")
    path = next(os.path.join(rig.svc.store, f) for f in os.listdir(rig.svc.store)
                if f.endswith(".json") and folder in open(os.path.join(rig.svc.store, f)).read())
    lock = os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".lock")
    with open(lock, "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        with open(path) as f:
            d = json.load(f)
        one = d["tasks"][0]
        words = "A paragraph of a brief, as a busy project's tasks carry them. " * 70
        d["tasks"] = [{**one, "id": i + 1, "title": f"Done task {i + 1}", "prompt": words, "state": "done",
                       "done_at": one.get("created")} for i in range(BIG_TASKS)]
        d["next"] = BIG_TASKS + 1
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, separators=(",", ":"))
        os.replace(tmp, path)
    return os.path.getsize(path)


def idle(rig, seconds=60):
    """Nothing changes: the programs the rig starts and the bytes the page gets, first with the page open, then with
    no page. -> {"page open": {...}, "no page": {...}}, each {"seconds", "programs": {name: count}, "bytes"}."""
    out = {}
    for case in ("page open", "no page"):
        if case == "no page":
            rig.page.say("drop")
        time.sleep(3)
        a = now()
        time.sleep(seconds)
        b = now()
        out[case] = {"seconds": seconds, "programs": rig.procs.between(a, b),
                     "from": rig.procs.parents(a, b), "bytes": rig.page.bytes_between(a, b),
                     "messages": rig.page.kinds_between(a, b),
                     "turns": rig.turns(a, b)}
    rig.page.say("open")
    rig.page.first(lambda m: m["type"] == "snapshot", now() - 10)
    return out
