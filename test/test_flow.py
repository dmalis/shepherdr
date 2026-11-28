"""The flow check (fork/specs/never-stalls.md, "What we build now", step 1; "The checks every PR runs"): one task's
whole path through herdr-task and the service, on main and on this branch, which must agree.

The path, one deterministic run: an Assistant-like caller adds a task and starts it; a scheduler's round; its worker
sends a status, then another while the task list is busy (kept, and a round puts it on: "What we build now", 2(c)),
commits, records one review round and says ready; a round reads the pull request's checks, and a later
one tells the Assistant; the person's Accept merges it. Each run has its own scratch store, settings file, data folder,
git repo and remote, a fake hc (test/flow/hc: herdr-core's CLI, and the `hc connect` link the service speaks) and a
fake gh (test/flow/gh). Nothing real runs: no herdr-core, no agent, no GitHub. The service is the real one
(service/main.ts), on its own port, with its background work off; the rounds are herdr-task's own `tick`.

What is compared, step by step: each command's output and exit status, every message an agent receives and who it
went to (hc run's argv, hc send's text), the pull requests, the service snapshot's actions (`attention`) and task
rows, and its alerts (the agents' own and the bell's list).

Main is a `git archive` of the base: FLOW_BASE (a commit; CI passes the pull request's base), else the merge-base with
origin/main, else main. Its herdr-task and service run with this branch's test/flow. The branch must equal main except
for DIFFERENCES below, the one place a pull request lists what it changes on purpose (only the entries main's own
list lacks count: own_differences).

FLOW_REAL_CORE=1 runs the same path on throwaway real herdr-core sessions instead of the fake hc (docs/develop.md,
"The flow check"): by hand before ready, never in CI."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import ast
import fcntl
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLOW = os.path.join(ROOT, "test", "flow")
REAL_CORE = os.environ.get("FLOW_REAL_CORE") == "1"

# What this branch changes in the flow on purpose: {"<key>": "why"}, the key a failure names: "<step>.<field>" and on
# down to one fact ("ready.github.0.title"); a shorter key excuses everything under it. A field is one of a step's
# code, out, err, sends, agent, github, merged, actions, tasks or alerts; the steps are Flow.STEPS. Empty: the branch
# equals main.
DIFFERENCES = {
    "start.sends.0.argv.31": "Stalls 2d: herdr-task ask joins the worker's own commands that run without asking (launch.OWN)",
    "start.sends.0.argv.32": "Briefs that work as written (#441): a worktree task's brief says ready pushes its branch "
                             "and opens its pull request itself, never gh pr create. Stalls 2d: its closing line says "
                             "to ask the Assistant with herdr-task ask",
    "busy-status.out": "dmalis/shepherdr#474: a status kept behind a busy list says it was kept, nothing to rerun, never \"busy\"",
    "round.sends.0.text": "Stalls 2d: the Assistant's settings note gains the row on answering a wait (herdr-task answer)",
}

TITLE = "Fix the login"
# every start limit a machine has (herdr_task/machine.py HOLD), all off in a run's settings
START_LIMITS = ("start_load", "start_memory", "start_disk")
# observation data cut off mid-write (dmalis/shepherdr#488): the stall view reads it as nothing
TORN = '{"version": 1, "at": 1, "stalls": {"x#1": {"words": "went qu'
# the sync's record, where the stall view reads held installs (service/stalls.ts; fork/sync/state.py Paths)
SYNC_STATE = os.path.join(os.environ["HOME"], ".local", "state", "shepherdr-fork", "sync", "state.json")
# a news line waits 5 s for others of its moment (herdr_task/news.py NEWS_SETTLE_MS) before a round sends it
SETTLE = 5.5


def base_ref():
    """The commit main is taken from: FLOW_BASE, else the merge-base with origin/main, else main's. Never the commit
    itself (a run on main, by hand or GitHub's workflow_dispatch, would compare it with itself): its parent then."""
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()  # noqa: E731
    ref = os.environ.get("FLOW_BASE") or git("merge-base", "HEAD", "origin/main") or git("rev-parse", "-q", "--verify", "main")
    if ref and git("rev-parse", "-q", "--verify", ref + "^{commit}") == git("rev-parse", "HEAD"):
        ref = git("rev-parse", "-q", "--verify", "HEAD^")
    return ref or None


# The longest socket a run makes under its runtime folder: "/flr-<8>/" and herdr-core's
# "herdr-core/flow<pid, 7>x.holder.<8 hex>.sock"; a socket's path fits in 103 bytes on macOS (107 on Linux).
RUN_SOCKET_ROOM, SOCKET_MAX = 14 + 44, 103


def run_root():
    """Where a run's own sockets go: the temp folder the test run started with (a task's own TMPDIR, the one a
    reviewer's sandbox may write; home_guard moved TMPDIR into a longer folder of the run's), else tempfile's, when
    they fit under it; else /tmp (a long macOS TMPDIR)."""
    for d in (home_guard.SHARED_TMP, tempfile.gettempdir()):
        if d and os.path.isabs(d) and len(d) + RUN_SOCKET_ROOM <= SOCKET_MAX:
            return d
    return "/tmp"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Flow:
    """One run of the path on one tree. run() -> its transcript, a record per step."""

    STEPS = ("add", "start", "round", "status", "busy-status", "kept", "reviewed", "ready", "checks", "told-ready", "accept")
    # the section each step leads to, as the snapshot's task row says it
    WANT = {"add": "todo", "start": "working", "round": "working", "status": "working", "busy-status": "working",
            "kept": "working", "reviewed": "working", "ready": "working", "checks": "ready", "told-ready": "ready",
            "accept": "done"}
    # the status words the task row shows once the step is read
    SAYS = {"status": "Fixing the login", "busy-status": "Fixing the login", "kept": "Checking the fix"}

    def __init__(self, tree, name, steps=None, tasks=None):
        self.tree, self.name, self.steps = tree, name, steps or self.STEPS
        self.tasks_settings = tasks or {}  # more of Settings › Tasks for this run (a slice's case)
        self.raw = []  # Stalls 2d: what agents were sent, before normal() (a wait's id is checked as it is)
        self.records = {}  # the task's ask and wait after each of those steps, as kept
        # short: a throwaway core's socket lives under it
        self.root = tempfile.mkdtemp(prefix=f"fl{name[0]}-")
        d = lambda *p: os.path.join(self.root, *p)  # noqa: E731
        self.bin, self.hcdir, self.store, self.data, self.tmp = d("bin"), d("hc"), d("store"), d("data"), d("tmp")
        # a unique repo name (a task's worktree folder is named after it), the same in both runs (so is its tasks' prefix)
        self.repo, self.remote, self.trees = d(f"flowshop-{os.getpid()}"), d("remote.git"), d("worktrees")
        self.settings, self.mark = d("settings.json"), d("agent-started")
        for p in (self.bin, self.hcdir, self.store, self.data, self.tmp, self.repo, self.trees):
            os.makedirs(p)
        os.makedirs(d("state"))
        # the run's own sockets (the service's one-copy lock, a throwaway core's) live here: short and private, so a
        # long TMPDIR never sends the service to the shared /tmp/shepherdr-<uid> (service/paths.ts sockPath); a short
        # one (a task's) holds them, not a fixed /tmp. A Codex reviewer's sandbox still refuses unix sockets, though:
        # there this check stops at the service's lock, and its worker runs it
        self.run_dir = tempfile.mkdtemp(prefix="flr-", dir=run_root())
        self.session = f"flow{os.getpid()}{name[0]}"
        self.port = free_port()
        self.service = self.log = self.held = None
        self.assistant = "a1"
        self.sent, self.seen, self.heard = 0, set(), 0

    # ---- setting up ----------------------------------------------------------------------------------------------

    def env(self, **more):
        e = {"HOME": os.environ["HOME"], "PATH": f"{self.bin}:{os.environ.get('PATH', '/usr/bin:/bin')}", "LANG": "C.UTF-8",
             "TERM": "dumb", "TMPDIR": self.tmp, "TMP": self.tmp, "TEMP": self.tmp,
             "SHEPHERDR_SESSION": self.session, "HC_SESSION": self.session, "SHEPHERDR_NO_MIGRATE": "1",
             "HERDR_TASK_STORE": self.store, "HERDR_TASK_SETTINGS": self.settings, "HERDR_TASK_GH": os.path.join(self.bin, "gh"),
             "SHEPHERDR_DATA": self.data, "SHEPHERDR_PORT": str(self.port), "SHEPHERDR_WEB": "off", "SHEPHERDR_JOBS": "off",
             "FLOW_HC_DIR": self.hcdir, "FLOW_GH_DIR": self.hcdir, "FLOW_GH_REMOTE": self.remote,
             "GIT_AUTHOR_NAME": "Flow", "GIT_AUTHOR_EMAIL": "flow@example.invalid", "GIT_COMMITTER_NAME": "Flow",
             "GIT_COMMITTER_EMAIL": "flow@example.invalid", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
             # the run's own state and runtime folders (a throwaway core's too): never the live session's
             "XDG_STATE_HOME": os.path.join(self.root, "state"), "XDG_RUNTIME_DIR": self.run_dir}
        return {**e, **more}

    def hc(self, *args):
        """The throwaway core, its session named on the call (FLOW_REAL_CORE)."""
        return subprocess.run(["hc", *args], env=self.env(HC_SESSION=self.session), capture_output=True, text=True, timeout=60)

    def setup(self):
        for name in ("gh",) if REAL_CORE else ("hc", "gh"):
            shutil.copy(os.path.join(FLOW, name), os.path.join(self.bin, name))
            os.chmod(os.path.join(self.bin, name), 0o755)
        # herdr-task for the service and for anything herdr-task runs again by name: this tree's
        with open(os.path.join(self.bin, "herdr-task"), "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{FLOW}/ht.py" "{self.tree}" "$@"\n')
        os.chmod(os.path.join(self.bin, "herdr-task"), 0o755)
        # the task's agent, a script: herdr-task's own looks at it get a version; in a real core's terminal it leaves a
        # mark (so the run knows this stand-in started, never an installed CLI) and only waits
        for agent in ("claude", "codex"):
            with open(os.path.join(self.bin, agent), "w") as f:
                f.write(f'#!/bin/sh\n[ -t 0 ] && {{ echo "$0" > "{self.mark}"; exec sleep 600; }}\necho 1.0.0\n')
            os.chmod(os.path.join(self.bin, agent), 0o755)
        # the start limits off (Settings > Machines; herdr_task/machine.py HOLD): a busy host (GitHub's 4-core runner)
        # would queue the start, and the path would depend on the machine instead of the code
        with open(self.settings, "w") as f:
            json.dump({"everywhere": {"tasks": {"worktree_root": self.trees, "review_rounds": 1, "merge": "ask", "proof": False,
                                                **self.tasks_settings},
                                      "machine": dict.fromkeys(START_LIMITS)}}, f)
        # dmalis/shepherdr#488, the failure the stall view protects: its observation data unreadable (a torn stalls
        # snapshot here, a torn sync record in the home: FlowCheck.setUpClass) changes nothing else on the path
        os.makedirs(os.path.join(self.store, ".stall-view"))
        with open(os.path.join(self.store, ".stall-view", "stalls.json"), "w") as f:
            f.write(TORN)
        git = lambda *a, cwd=self.repo: subprocess.run(["git", *a], cwd=cwd, env=self.env(), check=True, capture_output=True)  # noqa: E731
        git("init", "-q", "--bare", "-b", "main", self.remote, cwd=self.root)
        git("init", "-q", "-b", "main")
        with open(os.path.join(self.repo, "login.txt"), "w") as f:
            f.write("login: broken\n")
        git("add", "-A")
        git("commit", "-q", "-m", "First")
        # its remote reads as GitHub's (so its tasks get worktrees and pull requests), and git sends it to the bare repo
        git("remote", "add", "origin", "https://github.com/flow/shop.git")
        git("config", f"url.{self.remote}.insteadOf", "https://github.com/flow/shop.git")
        git("push", "-q", "-u", "origin", "main")
        # the space's Assistant, which adds and starts the task: a live, idle terminal
        if REAL_CORE:
            # a script agent that keeps every message it is given
            r = self.hc("run", "--bg", "--json", "--keep", "--no-parent", "--no-notify", "--name", "flow-assistant", "--cwd", self.repo,
                        "--label", "herdr.role=coordinator", "--label", "herdr.coordinator.space=sp1", "--",
                        "sh", "-c", f'exec cat >> "{self.root}/assistant.log"')
            if r.returncode != 0:
                raise AssertionError(f"the throwaway core didn't start the Assistant: {r.stderr or r.stdout}")
            self.assistant = json.loads(r.stdout)["address"]
            self.seen.add(self.assistant)
            return
        with open(os.path.join(self.hcdir, "state.json"), "w") as f:
            json.dump({"next": 1, "terminals": {"a1": {
                "address": "a1", "name": "assistant", "state": "live", "status": {"state": "idle"}, "turn": 1, "status_ms": 0,
                "created_ms": 0, "cols": 80, "rows": 24, "cwd": self.repo, "argv": ["claude"], "parent": None,
                "labels": {"herdr.role": "coordinator", "herdr.coordinator.space": "sp1"}}}}, f)

    def start_service(self):
        self.log = open(os.path.join(self.root, "service.log"), "w")
        self.service = subprocess.Popen(["bun", "service/main.ts"], cwd=self.tree, env=self.env(), stdout=self.log,
                                        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        token = os.path.join(self.data, "token")
        until = time.time() + 30
        while time.time() < until:
            if self.service.poll() is not None:
                raise AssertionError(f"{self.name}'s service ended: {self.service_log()}")
            if os.path.exists(token) and self.look(quiet=True):
                return
            time.sleep(0.2)
        raise AssertionError(f"{self.name}'s service never answered: {self.service_log()}")

    def service_log(self):
        try:
            with open(os.path.join(self.root, "service.log")) as f:
                return f.read()[-3000:]
        except OSError:
            return ""

    def close(self):
        if self.service and self.service.poll() is None:
            self.service.terminate()
            try:
                self.service.wait(10)
            except subprocess.TimeoutExpired:
                self.service.kill()
                self.service.wait(10)
        if self.log:
            self.log.close()
        if self.held:
            self.held.close()
        if REAL_CORE:
            # only the throwaway session, named on the call
            self.hc("server", "stop")
        shutil.rmtree(self.root, True)
        shutil.rmtree(self.run_dir, True)

    # ---- the path ------------------------------------------------------------------------------------------------

    def ht(self, *args, cwd=None, terminal=None):
        env = self.env(**({"HC_TERMINAL_ID": terminal} if terminal else {}))
        p = subprocess.run([sys.executable, os.path.join(FLOW, "ht.py"), self.tree, *args], cwd=cwd or self.repo, env=env,
                           capture_output=True, text=True, timeout=120)
        return {"code": p.returncode, "out": p.stdout, "err": p.stderr}

    def task(self):
        for name in sorted(os.listdir(self.store)):
            if name.endswith(".json") and not name.startswith("."):
                with open(os.path.join(self.store, name)) as f:
                    d = json.load(f)
                for t in d.get("tasks", []) if isinstance(d, dict) else []:
                    if t.get("title") == TITLE:
                        return t
        return {}

    def hold_list(self):
        """The task's list locked from here, as the scheduler or a slow command holds it (store.py lock_path)."""
        [name] = [n for n in os.listdir(self.store) if n.endswith(".json") and not n.startswith(".")]
        held = open(os.path.join(self.store, f".{name}.lock"), "a")
        fcntl.flock(held, fcntl.LOCK_EX)
        return held

    def worker(self):
        agents = self.task().get("agents") or []
        return agents[-1]["address"] if agents else None

    def run(self):
        self.setup()
        self.start_service()
        out = []
        worktree = lambda: self.task().get("worktree") or self.repo  # noqa: E731
        for step in self.steps:
            if step == "add":
                r = self.ht("add", TITLE, "--space", "sp1", "--prompt", "The login page says broken. Make it say fixed.",
                            terminal=self.assistant)
            elif step == "start":
                r = self.ht("start", "1", terminal=self.assistant)
            elif step in ("round", "checks"):
                # the scheduler's round (the service's background work is off here): it notes the task working, then
                # reads its pull request's checks
                r = self.ht("tick")
            elif step == "status":
                r = self.ht("status", "1", "Fixing the login", "--done", "40", "--left", "10m", cwd=worktree(), terminal=self.worker())
            elif step == "busy-status":
                # another command holds the task list past status's wait (5 s): the line is kept, not shown yet. The
                # list stays held while the service is read, so nothing puts it on before the next step's round
                self.held = self.hold_list()
                r = self.ht("status", "1", "Checking the fix", "--done", "60", "--left", "5m", cwd=worktree(), terminal=self.worker())
            elif step == "kept":
                # the list free again: the next holder, a round, puts the kept line on its task
                fcntl.flock(self.held, fcntl.LOCK_UN)
                self.held.close()
                r = self.ht("tick")
            elif step == "reviewed":
                with open(os.path.join(worktree(), "login.txt"), "w") as f:
                    f.write("login: fixed\n")
                subprocess.run(["git", "commit", "-qam", "Fix the login"], cwd=worktree(), env=self.env(), check=True, capture_output=True)
                r = self.ht("reviewed", "1", "--report", "No findings", cwd=worktree(), terminal=self.worker())
            elif step == "ready":
                r = self.ht("ready", "1", "--summary", "The login page says fixed", cwd=worktree(), terminal=self.worker())
            elif step == "told-ready":
                # a later round, once the news line has settled: the Assistant is told
                time.sleep(SETTLE)
                r = self.ht("tick")
            elif step == "accept":
                r = self.ht("accept", "1", terminal=self.assistant)
            # Stalls 2d (fork/specs/typed-asks.md): a worker that rests without ready, its typed ask and the answer
            elif step == "quiet":
                # its agent started long enough ago to be past starting (agents.STARTING_MS): resting, it waits on a reply
                self.agent_up()
                self.age(200_000)
                r = self.ht("tick")
            elif step == "told-waiting":
                time.sleep(SETTLE)
                r = self.ht("tick")
            elif step == "ask":
                self.agent_up()
                self.age(200_000)
                r = self.ht("ask", "1", "Rename the flag or keep it?", "--choice", "Rename", "--choice", "Keep",
                            cwd=worktree(), terminal=self.worker())
            elif step in ("answer", "settle"):
                # the id as its Assistant has it: from the waiting news it was sent, never from the task list
                told = [re.search(r'event="waiting"[^>]* wait="([0-9a-f]+)"', x["text"]) for x in self.raw
                        if x["to"] == self.assistant]
                wait = ([m.group(1) for m in told if m] or ["none"])[-1]
                r = self.ht("answer", "1", "--wait", wait, *(["Rename it."] if step == "answer" else ["--settled"]),
                            terminal=self.assistant)
                r["wait"] = wait
            elif step == "after":
                r = self.ht("tick")
            if step in ("ask", "answer", "settle", "after"):
                t = self.task()
                r["record"] = {"ask": t.get("ask"), "wait": t.get("wait")}
                self.records[step] = json.loads(json.dumps(r["record"]))  # as kept, before normal()
            # a real core: the stand-in's own mark that it is what started (never an installed CLI)
            started = {"agent": self.started()} if REAL_CORE and step == "start" else {}
            out.append({"step": step, **r, "sends": self.sends(), **started, **self.github(), **self.settled(step)})
        return out

    def agent_up(self):
        """The fake core shows the worker's terminal running its agent, at rest (a real core's agent field)."""
        if REAL_CORE:
            return
        import fcntl
        state = os.path.join(self.hcdir, "state.json")
        with open(state + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with open(state) as f:
                d = json.load(f)
            d["terminals"][self.worker()]["agent"] = "claude"
            with open(state + ".tmp", "w") as f:
                json.dump(d, f, indent=1, sort_keys=True)
            os.replace(state + ".tmp", state)

    def age(self, ms):
        """Its task's agent started ms earlier than it did (the task list as a test's own file, rewritten whole)."""
        for name in sorted(os.listdir(self.store)):
            path = os.path.join(self.store, name)
            if not name.endswith(".json") or name.startswith("."):
                continue
            with open(path) as f:
                d = json.load(f)
            for t in d.get("tasks", []) if isinstance(d, dict) else []:
                if t.get("title") == TITLE:
                    for x in [t, *(t.get("agents") or [])]:
                        for k in ("started", "at"):
                            if isinstance(x.get(k), (int, float)):
                                x[k] -= ms
                    with open(path + ".flow", "w") as f:
                        json.dump(d, f)
                    os.replace(path + ".flow", path)
                    return

    def started(self):
        until = time.time() + 15
        while time.time() < until:
            try:
                with open(self.mark) as f:
                    return f.read().strip()
            except OSError:
                time.sleep(0.2)
        return None

    def sends(self):
        """Messages agents received since the last step: to whom, and its words (an hc send) or its argv and labels (a
        terminal started for it, its first message)."""
        if REAL_CORE:
            return self.real_sends()
        try:
            with open(os.path.join(self.hcdir, "sends.jsonl")) as f:
                lines = [json.loads(x) for x in f if x.strip()]
        except OSError:
            lines = []
        new, self.sent = lines[self.sent:], len(lines)
        self.raw += [{"to": x["to"], "text": x["text"]} for x in new if "text" in x]
        return [{"to": x["to"], **({"text": x["text"]} if "text" in x else
                                   {"argv": x.get("argv"), "labels": x.get("labels"), "parent": x.get("parent")})} for x in new]

    def real_sends(self):
        """On a real core: each terminal started since (hc ls), and what the Assistant's script was given."""
        out = []
        r = self.hc("ls", "--json")
        for t in json.loads(r.stdout or "{}").get("terminals", []) if r.returncode == 0 else []:
            if t["address"] not in self.seen:
                self.seen.add(t["address"])
                g = self.hc("get", t["address"], "--json")
                t = {**t, **(json.loads(g.stdout) if g.returncode == 0 and g.stdout.strip() else {})}
                labels = {k: v for k, v in (t.get("labels") or {}).items() if k.startswith("herdr.")}
                parent = "flow-assistant" if t.get("parent") == self.assistant else t.get("parent")
                out.append({"to": t.get("name") or t["address"], "argv": t.get("argv"), "labels": labels, "parent": parent})
        try:
            with open(os.path.join(self.root, "assistant.log"), encoding="utf-8", errors="replace") as f:
                heard = f.read()
        except OSError:
            heard = ""
        if heard[self.heard:].strip():
            out.append({"to": "flow-assistant", "text": heard[self.heard:].strip()})
        self.heard = len(heard)
        return out

    def github(self):
        """The pull requests as the fake gh keeps them, and whether the remote's main is the task's branch."""
        try:
            with open(os.path.join(self.hcdir, "gh.json")) as f:
                prs = json.load(f)["prs"]
        except (OSError, ValueError, KeyError):
            prs = []
        tip = lambda ref: subprocess.run(["git", "--git-dir", self.remote, "rev-parse", "-q", "--verify", ref],  # noqa: E731
                                         capture_output=True, text=True).stdout.strip()
        main = tip("refs/heads/main")
        return {"github": [{k: p[k] for k in ("number", "state", "head", "base", "title", "body")} for p in prs],
                "merged": any(p.get("merged") == main for p in prs)}

    # ---- the service's snapshot ----------------------------------------------------------------------------------

    def look(self, quiet=False):
        p = subprocess.run(["bun", os.path.join(FLOW, "snapshot.ts"), str(self.port), os.path.join(self.data, "token")],
                           capture_output=True, text=True, timeout=30, env=self.env())
        if p.returncode != 0:
            if quiet:
                return None
            raise AssertionError(f"no snapshot: {p.stderr}\n{self.service_log()}")
        return json.loads(p.stdout)

    def execs(self):
        """The service's reads through the fake core: (begun, come back). The core answers one at a time, in order."""
        begun = done = 0
        try:
            with open(os.path.join(self.hcdir, "calls.jsonl")) as f:
                for line in f:
                    if line.startswith('["connect", "machine.exec"'):
                        begun += 1
                    elif line.startswith('["connect-done", "machine.exec"'):
                        done += 1
        except OSError:
            pass
        return begun, done

    def fresh(self):
        """A snapshot read after this step was done. A page's socket gets the service's last one at once, and opening
        it (the first page after none) starts a read of the task lists: look, wait until that read has come back and
        the core is quiet, then look again. A real core's reads can't be seen: a pause stands in."""
        if REAL_CORE:
            self.look()
            time.sleep(1.5)
            return self.look()
        before = self.execs()[1]
        self.look()
        until = time.time() + 10
        while time.time() < until:
            now = self.execs()
            if now[1] > before and now[0] == now[1]:
                time.sleep(0.15)
                if self.execs() == now:
                    break
            time.sleep(0.05)
        return self.look()

    def settled(self, step):
        """The snapshot once the service has read this step (its task row in the section the step leads to, its
        status words in), or the last one after 15 s: what was shown, never waited on forever."""
        until, snap = time.time() + 15, None
        while time.time() < until:
            snap = self.fresh()
            rows = [t for t in snap.get("tasks") or [] if t.get("name") == TITLE]
            if rows and rows[0].get("state") == self.WANT.get(step, rows[0].get("state")) and self.SAYS.get(step, "") in json.dumps(rows[0]):
                break
            time.sleep(0.3)
        return project(snap or {})


def project(snap):
    """What the comparison reads of a snapshot: its actions, the task rows (the facts a page shows) and its alerts."""
    keep = ("id", "name", "state", "status", "needs", "line", "sub", "why", "pr", "summary", "review")
    tasks = [{k: t.get(k) for k in keep if k in t} for t in snap.get("tasks") or []]
    return {"actions": snap.get("attention") or [], "tasks": tasks,
            "alerts": {"agents": snap.get("alerts") or [], "inbox": [{k: v for k, v in a.items() if k not in ("at", "read")} for a in snap.get("inbox") or []]}}


def normal(value, flow):
    """A transcript with what differs between any two runs taken out: their scratch folders, trees, ports, times
    and commit ids."""
    marks = []
    for path, mark in ((flow.root, "<run>"), (os.path.realpath(flow.root), "<run>"), (flow.tree, "<tree>"),
                       (os.environ["HOME"], "<home>"), (flow.session, "<session>"), (str(flow.port), "<port>")):
        marks.append((path, mark))
        # a folder as a task list's slug names it (var-tmp-...-flowshop-1)
        marks.append((re.sub(r"[^A-Za-z0-9._-]+", "-", path.strip("/")).strip("-"), mark.replace(">", "-slug>")))
    marks.sort(key=lambda m: -len(m[0]))

    def words(s):
        for path, mark in marks:
            s = s.replace(path, mark)
        s = re.sub(r"\b[0-9a-f]{7,40}\b", "<sha>", s)
        # a time in ms or s, also inside a link's escapes (%3A1795…)
        s = re.sub(r"(?<!\d)\d{10,13}(?!\d)", "<t>", s)
        # a task's own temp folder (task_tmp.py: a random name under the store's .tmp)
        s = re.sub(r"/\.tmp/[A-Za-z0-9_]+", "/.tmp/<tmp>", s)
        s = re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", "<hh:mm>", s)
        # measured timings only (milliseconds, fractions of a second): a brief's own "5 min" or "10 s" stays as written
        return re.sub(r"\b(\d+(\.\d+)? ?ms|\d+\.\d+ ?s)\b", "<dur>", s)

    def walk(v):
        if isinstance(v, str):
            return words(v)
        if isinstance(v, bool) or v is None:
            return v
        if isinstance(v, (int, float)):
            return "<t>" if v >= 1e9 else v
        if isinstance(v, list):
            return [walk(x) for x in v]
        return {words(k): walk(x) for k, x in v.items()}
    return walk(value)


def unpack(ref, into):
    """The tree at ref, as git archive gives it, with this checkout's installed packages beside it."""
    os.makedirs(into)
    a = subprocess.Popen(["git", "archive", ref], cwd=ROOT, stdout=subprocess.PIPE)
    subprocess.run(["tar", "-x", "-C", into], stdin=a.stdout, check=True)
    a.stdout.close()
    if a.wait() != 0:
        raise AssertionError(f"git archive {ref} failed")
    for p in ("node_modules", os.path.join("web", "generated")):
        if os.path.isdir(os.path.join(ROOT, p)) and not os.path.exists(os.path.join(into, p)):
            os.symlink(os.path.join(ROOT, p), os.path.join(into, p))


def flatten(transcript):
    """{"<step>.<field>[.<key or index>...]": a leaf value}: one key per fact, so a DIFFERENCES entry excuses only what
    it names (a pull request's title, not its body too)."""
    out = {}

    def walk(path, v):
        if isinstance(v, dict) and v:
            for k, x in v.items():
                walk(f"{path}.{k}", x)
        elif isinstance(v, list) and v:
            for i, x in enumerate(v):
                walk(f"{path}.{i}", x)
        else:
            out[path] = v
    for e in transcript:
        for k, v in e.items():
            if k != "step":
                walk(f"{e['step']}.{k}", v)
    return out


def excused(key, own):
    """An entry names a fact, or everything under it ("ready.github" is every pull request's every field)."""
    return any(key == d or key.startswith(d + ".") for d in own)


def fact(flat, key):
    """One fact as compared: type-exact (true is not 1, 1 is not 1.0) and a missing one is not null."""
    return json.dumps(flat[key], sort_keys=True) if key in flat else "<absent>"


def broken(into):
    """This tree with one break: herdr-task starts a worker with no parent. Everything else is this tree's own,
    linked; only herdr-task's folder is a copy."""
    os.makedirs(into)
    for name in os.listdir(ROOT):
        if name not in (".git", "mods"):
            os.symlink(os.path.join(ROOT, name), os.path.join(into, name))
    shutil.copytree(os.path.join(ROOT, "mods"), os.path.join(into, "mods"), ignore=shutil.ignore_patterns("__pycache__"))
    launch = os.path.join(into, "mods", "tasks", "bin", "herdr_task", "launch.py")
    with open(launch) as f:
        s = f.read()
    was = 'rel = ["--parent", parent, "--outlive-parent"] if parent else ["--no-parent"]'
    if was not in s:
        raise AssertionError("the flow check's break no longer applies: herdr_task/launch.py starts a worker another way; "
                             "update broken() in test/test_flow.py")
    with open(launch, "w") as f:
        f.write(s.replace(was, 'rel = ["--no-parent"]'))
    return into


NEEDS = [x for x in ("bun", "git") + (("hc",) if REAL_CORE else ()) if not shutil.which(x)]

# Stalls 2d (fork/specs/typed-asks.md): each slice's own failure case, a run of its own (name: steps, Settings › Tasks)
CASES = {
    # the worker asks typed, its Assistant hears the wait's id and answers it by that id, the worker gets the answer
    "typed": (("add", "start", "round", "ask", "quiet", "told-waiting", "answer", "after"), None),
    # finding 7ba1845af7: a worker rests without ready, Shepherdr infers a reply wait and tells the Assistant. Main:
    # the Assistant's no-reply closes nothing, so at its hand-up time (Ask me after: now) it is the person's.
    "old-incident": (("add", "start", "round", "quiet", "told-waiting", "after"), {"ask_after": 0}),
    # the branch: the Assistant settles that exact wait by its id, typed, and it stays Shepherdr's, quiet
    "incident": (("add", "start", "round", "quiet", "told-waiting", "settle", "after"), {"ask_after": 0}),
}


@unittest.skipIf(NEEDS, f"the flow check needs {', '.join(NEEDS)}")
class FlowCheck(unittest.TestCase):
    """The one path on this branch: what each step must do, then that main did the same. Both run at once."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="flow-")
        cls.ref = base_ref()
        if not cls.ref:
            raise AssertionError("the flow check found no base to compare with: set FLOW_BASE to main's commit")
        main = os.path.join(cls.dir, "main")
        unpack(cls.ref, main)
        cls.runs, cls.logs, cls.raw, cls.records, errors = {}, {}, {}, {}, {}
        # dmalis/shepherdr#488: a torn sync record in the (throwaway) home, read by the branch's stall view only
        os.makedirs(os.path.dirname(SYNC_STATE), exist_ok=True)
        with open(SYNC_STATE, "w") as f:
            f.write(TORN)

        def one(name, tree):
            f = None
            try:
                steps, tasks = CASES.get(name, (("add", "start") if name == "break" else None, None))
                f = Flow(tree, name, steps, tasks)
                cls.runs[name] = normal(f.run(), f)
                cls.raw[name], cls.records[name] = f.raw, f.records
            except BaseException as e:  # noqa: BLE001: said below, with the service's log
                errors[name] = e
            finally:
                if f:
                    cls.logs[name] = f.service_log()
                    f.close()
        runs = [("branch", ROOT), ("main", main)]
        if not REAL_CORE:
            # the failure it protects: this tree with a worker that no longer reports to its Assistant
            runs.append(("break", broken(os.path.join(cls.dir, "break"))))
            # Stalls 2d's cases (CASES): the typed ask and answer on this branch, the stale-wait incident on both
            runs += [("typed", ROOT), ("incident", ROOT), ("old-incident", main)]

        both = [threading.Thread(target=one, args=x) for x in runs]
        for t in both:
            t.start()
        for t in both:
            t.join()
        for name, e in errors.items():
            raise AssertionError(f"the {name} run failed: {e}\n{cls.logs.get(name, '')}") from e

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, True)

    def step(self, name):
        return next(e for e in self.runs["branch"] if e["step"] == name)

    def said(self, name, *words, to=None):
        """The step's own words: exit 0, nothing on stderr, these words in its output."""
        e = self.step(name)
        self.assertEqual((e["code"], e["err"]), (0, ""), f"{name}: {e['out']}")
        for w in words:
            self.assertIn(w, e["out"], name)
        return e

    def row(self, name):
        [t] = [t for t in self.step(name)["tasks"] if t.get("name") == TITLE]
        return t

    def test_add(self):
        self.said("add", '"Fix the login" added (its key, for commands only: FLOW-1)')
        self.assertEqual(self.step("add")["sends"], [])
        self.assertEqual(self.row("add")["state"], "todo")
        self.assertEqual(self.step("add")["actions"]["actions"], [])

    def test_start(self):
        e = self.said("start", '"Fix the login" started: ', "(task/fix-the-login)")
        # the worker's first message is its brief, in its argv; then the scheduler, started by herdr-task
        worker = e["sends"][0]
        brief = worker["argv"][-1] if not REAL_CORE else " ".join(worker["argv"])
        for w in ('Your task, "Fix the login":', "The login page says broken. Make it say fixed.", "Review rounds: at most 1",
                  "herdr-task ready FLOW-1"):
            self.assertIn(w, brief)
        self.assertEqual(worker["labels"].get("herdr.task.space"), "sp1")
        # it reports to the Assistant that started it
        self.assertEqual(worker["parent"], "flow-assistant" if REAL_CORE else "a1")
        if REAL_CORE:
            self.assertEqual(e["agent"], "<run>/bin/claude", "the worker's terminal runs the stand-in")
        self.assertEqual(self.row("start")["state"], "working")

    def test_round_tells_the_assistant_its_settings(self):
        e = self.said("round")
        if not REAL_CORE:
            self.assertEqual([x["to"] for x in e["sends"]], ["a1"])
            self.assertTrue(e["sends"][0]["text"].startswith('<herdr-setting name="all">Your settings:'))

    def test_status(self):
        e = self.said("status", '"Fix the login": Fixing the login · 40% · ~10m left.')
        self.assertEqual(e["sends"], [])
        self.assertEqual(self.row("status").get("sub"), "Fixing the login")

    def test_a_status_behind_a_busy_list_is_kept_and_shows_after(self):
        """2(c): status under a busy task list exits 0 and says the line was kept; the next round puts it on."""
        e = self.said("busy-status", '"Fix the login": Checking the fix · 60% · ~5m left. Kept: it shows on the task once the '
                      "task list is free, within a minute. Nothing to rerun.")
        self.assertNotIn("busy", e["out"])
        self.assertEqual(e["sends"], [])
        self.assertEqual(self.row("busy-status").get("sub"), "Fixing the login", "not on the list while it's held")
        self.said("kept")
        self.assertEqual(self.row("kept").get("sub"), "Checking the fix")

    def test_one_review_round(self):
        e = self.said("reviewed", '"Fix the login": review round 1 of 1 recorded for commit <sha> (task/fix-the-login in ')
        self.assertEqual(e["sends"], [])
        self.assertEqual(self.row("reviewed").get("review"), "passed")

    def test_ready_opens_the_pull_request(self):
        e = self.said("ready", '"Fix the login" is ready: pull request #1, https://github.com/flow/shop/pull/1.')
        self.assertEqual(e["sends"], [])
        self.assertEqual([(p["number"], p["state"], p["head"], p["base"]) for p in e["github"]], [(1, "OPEN", "task/fix-the-login", "main")])
        # Working until a round reads its checks
        row = self.row("ready")
        self.assertEqual((row["state"], row.get("sub"), (row.get("pr") or {}).get("number"), row.get("summary")),
                         ("working", "Waiting for GitHub's checks", 1, "The login page says fixed"))
        self.assertEqual(e["actions"]["actions"], [])

    def test_checks_pass_and_it_waits_for_the_person(self):
        e = self.said("checks")
        self.assertEqual(self.row("checks")["state"], "ready")
        self.assertEqual([(a["kind"], a["owner"], a["task"], a["what"]) for a in e["actions"]["actions"]],
                         [("review", "you", "FLOW-1", "Ready for review")])
        self.assertEqual([(a["topic"], a["title"], a["body"]) for a in e["alerts"]["inbox"]],
                         [("ready", "Task · Fix the login · Ready for review", "The login page says fixed")])

    def test_the_assistant_is_told_it_is_ready(self):
        e = self.said("told-ready")
        if not REAL_CORE:
            self.assertEqual(e["sends"], [{"to": "a1", "text": '<herdr-news task="FLOW-1" event="ready">"Fix the login" is ready · '
                                           "The login page says fixed</herdr-news>"}])

    def test_accept_merges(self):
        e = self.said("accept", '"Fix the login" accepted: pull request #1 merged; done.')
        self.assertEqual(e["sends"], [])
        self.assertEqual([(p["number"], p["state"]) for p in e["github"]], [(1, "MERGED")])
        self.assertTrue(e["merged"], "the remote's main is the task's commit")
        self.assertEqual(self.row("accept")["state"], "done")
        self.assertEqual(e["actions"]["actions"], [])
        self.assertEqual([a["title"] for a in e["alerts"]["inbox"] if a.get("topic") == "done"], ["Task · Fix the login · Done and merged"])

    def test_no_agent_alerts(self):
        for name in Flow.STEPS:
            self.assertEqual(self.step(name)["alerts"]["agents"], [], name)

    @unittest.skipIf(REAL_CORE, "the break runs on the fakes only")
    def test_a_worker_without_its_assistant_fails_it(self):
        """The failure this check protects: a herdr-task whose worker starts with no parent (it no longer reports to
        its Assistant) differs from this branch exactly there, so the comparison with main would name it."""
        branch, broke = flatten(self.runs["branch"][:2]), flatten(self.runs["break"])
        differ = sorted(k for k in set(branch) | set(broke) if fact(branch, k) != fact(broke, k))
        self.assertEqual(differ, ["start.sends.0.parent"])

    # ---- Stalls 2d (fork/specs/typed-asks.md): CASES ----------------------------------------------------------------

    def at(self, run, name):
        return next(e for e in self.runs[run] if e["step"] == name)

    def waits(self, run, name):
        """The step's wait actions: (owner, up, what, has a deadline)."""
        return [(a["owner"], a.get("up"), a.get("what"), "deadline" in a)
                for a in self.at(run, name)["actions"]["actions"] if a["kind"] == "wait"]

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_typed_ask_and_its_answer(self):
        """The worker asks typed, its Assistant hears the wait's id, answers by it, the worker gets the answer as typed
        news, and the wait is Shepherdr's, quiet, with no deadline left. One id end to end, as kept."""
        ask = self.at("typed", "ask")
        self.assertEqual((ask["code"], ask["err"]), (0, ""), ask["out"])
        self.assertIn("asked your Assistant (wait <sha>). End your turn now", ask["out"])
        rec = self.records["typed"]
        aid = rec["ask"]["ask"]["id"]
        self.assertRegex(aid, r"^[0-9a-f]{16}$")
        self.assertEqual((rec["ask"]["wait"]["id"], rec["ask"]["wait"]["kind"], rec["ask"]["wait"]["typed"], rec["ask"]["wait"]["why"]),
                         (aid, "reply", True, "Rename the flag or keep it?"))
        told = [x["text"] for x in self.raw["typed"] if x["to"] == "a1" and "herdr-news" in x["text"]]
        self.assertEqual(told, [f'<herdr-news task="FLOW-1" event="waiting" needs="reply" wait="{aid}" ask="typed">"Fix the login" '
                                f"is waiting: Rename the flag or keep it? · Choices: Rename / Keep · Answer with herdr-task "
                                f'answer FLOW-1 --wait {aid} "‹the answer›", or --settled</herdr-news>'])
        self.assertEqual(self.waits("typed", "told-waiting"), [("shepherdr", None, "Rename the flag or keep it?", True)])
        answer = self.at("typed", "answer")
        self.assertEqual((answer["code"], answer["err"], answer["wait"]), (0, "", "<sha>"), answer["out"])
        self.assertEqual(rec["answer"]["wait"]["id"], aid, "the answer named the wait the ask opened")
        self.assertIn("answered; sent to its agent.", answer["out"])
        got = [x["text"] for x in self.raw["typed"] if x["to"] != "a1"]
        self.assertEqual(got, [f'<herdr-answer task="FLOW-1" wait="{aid}">Rename it.</herdr-answer>'])
        self.assertEqual((rec["answer"]["ask"]["outcome"]["how"], rec["answer"]["wait"]["answer"]["how"]), ("answered", "answered"))
        for name in ("answer", "after"):
            self.assertEqual(self.waits("typed", name), [("shepherdr", None, "Rename the flag or keep it?", False)], name)
        self.assertEqual(rec["after"]["wait"]["id"], aid, "a round after keeps the same wait, answered")
        self.assertEqual([x for x in self.at("typed", "after")["sends"]], [], "nothing is told twice")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_the_stale_wait_incident(self):
        """Finding 7ba1845af7: a worker rests without ready, Shepherdr infers a reply wait and tells its Assistant. On
        main a no-reply closes nothing, and at its hand-up time it is the person's; on this branch the Assistant
        settles that exact wait by its id, and it stays Shepherdr's, quiet, with nothing sent to the worker."""
        for run in ("old-incident", "incident"):
            told = [x["text"] for x in self.raw[run] if x["to"] == "a1" and "herdr-news" in x["text"]]
            self.assertEqual(len(told), 1, run)
            self.assertIn('event="waiting" needs="reply" wait="', told[0], run)
            self.assertEqual(self.waits(run, "told-waiting"), [("you", "deadline", "Waits for your reply", True)], run)
        # main: the no-reply (nothing Shepherdr can bind to the wait) leaves it the person's
        self.assertEqual(self.waits("old-incident", "after"), [("you", "deadline", "Waits for your reply", True)])
        settle = self.at("incident", "settle")
        self.assertEqual((settle["code"], settle["err"]), (0, ""), settle["out"])
        self.assertIn("settled. It stays with Shepherdr, quiet, until its agent moves on; nothing was sent.", settle["out"])
        wid = self.records["incident"]["settle"]["wait"]["id"]
        self.assertIn(f'wait="{wid}"', told[0], "the news named the wait the answer settled")
        for name in ("settle", "after"):
            self.assertEqual(self.waits("incident", name), [("shepherdr", None, "Waits for your reply", False)], name)
        self.assertEqual([x for x in self.raw["incident"] if x["to"] != "a1"], [], "an inferred wait's worker asked nothing: told nothing")

    def test_branch_equals_main(self):
        branch, main = flatten(self.runs["branch"]), flatten(self.runs["main"])
        own = own_differences(os.path.join(self.dir, "main"))
        keys = sorted(set(branch) | set(main))
        for key in keys:
            if excused(key, own):
                continue
            with self.subTest(key):
                self.assertEqual(fact(branch, key), fact(main, key), f"{key} differs from main ({self.ref[:12]}); "
                                 "list it in DIFFERENCES with why, if the change is meant")
        for d in own:
            self.assertTrue(any(excused(k, [d]) and fact(branch, k) != fact(main, k) for k in keys),
                            f"{d} is listed in DIFFERENCES but equals main: drop it")


def own_differences(main):
    """This branch's own DIFFERENCES: the entries main's list doesn't have word for word. One a merged pull request
    left behind is main's already, so it neither excuses a new change nor fails the next pull request; a branch that
    changes the same field again rewords its why."""
    try:
        with open(os.path.join(main, "test", "test_flow.py")) as f:
            tree = ast.parse(f.read())
        theirs = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                      and any(getattr(t, "id", None) == "DIFFERENCES" for t in n.targets))
    except (OSError, StopIteration, ValueError, SyntaxError):
        theirs = {}
    return {k: v for k, v in DIFFERENCES.items() if theirs.get(k) != v}


class TheComparison(unittest.TestCase):
    """How two runs' facts are told apart, and which main they are compared with: no flow run needed."""

    def test_a_fact_is_type_exact(self):
        self.assertNotEqual(fact({"k": True}, "k"), fact({"k": 1}, "k"))
        self.assertNotEqual(fact({"k": 1}, "k"), fact({"k": 1.0}, "k"))
        self.assertEqual(fact({"k": {"a": 1, "b": 2}}, "k"), fact({"k": {"b": 2, "a": 1}}, "k"))

    def test_a_missing_fact_is_not_null(self):
        self.assertNotEqual(fact({}, "k"), fact({"k": None}, "k"))

    def test_the_base_is_never_the_commit_itself(self):
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        parent = subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD^"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        if not head:
            self.skipTest("not a git checkout")
        with unittest.mock.patch.dict(os.environ, {"FLOW_BASE": head}):
            self.assertEqual(base_ref(), parent or None)

    def test_a_busy_host_never_holds_the_start(self):
        """A run's settings turn off every start limit herdr-task has (a busy CI runner once queued the start: main's
        Check run 46182907242), so a limit added later is turned off here too."""
        sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
        import herdr_task.machine as machine
        self.assertEqual(sorted(machine.HOLD), sorted(START_LIMITS))
        flow = Flow(ROOT, "limits")
        try:
            flow.setup()
            with open(flow.settings) as f:
                given = json.load(f)["everywhere"]["machine"]
        finally:
            flow.close()
        self.assertEqual(machine.hold_limits(given), dict.fromkeys(START_LIMITS))
        # the most loaded, fullest machine still has room
        full = {"cores": 4, "load": 400.0, "cpu": 10000, "memory": 100, "disk": 100, "disks": []}
        self.assertIsNone(machine.hold_reason(full, given))


if __name__ == "__main__":
    unittest.main()
