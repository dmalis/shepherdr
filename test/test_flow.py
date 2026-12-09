"""The flow check (docs/specs/never-stalls.md, "What we build now", step 1; "The checks every PR runs"): one task's
whole path through shepherdr-task and the service, on main and on this branch, which must agree.

The path, one deterministic run: an Assistant-like caller adds a task and starts it; a scheduler's round; its worker
sends a status, then another while the task list is busy (kept, and a round puts it on: "What we build now", 2(c)),
commits, records one review round and says ready; a round reads the pull request's checks, and a later
one tells the Assistant; the person's Accept merges it. Each run has its own scratch store, settings file, data folder,
git repo and remote, a fake hc (test/flow/hc: herdr-core's CLI, and the `hc connect` link the service speaks) and a
fake gh (test/flow/gh). Nothing real runs: no herdr-core, no agent, no GitHub. The service is the real one
(service/main.ts), on its own port, with its background work off; the rounds are shepherdr-task's own `tick`.

What is compared, step by step: each command's output and exit status, every message an agent receives and who it
went to (hc run's argv, hc send's text), the pull requests, the service snapshot's actions (`attention`) and task
rows, and its alerts (the agents' own and the bell's list).

Main is a `git archive` of the base: FLOW_BASE (a commit; CI passes the pull request's base), else the merge-base with
origin/main, else main. Its shepherdr-task and service run with this branch's test/flow. The branch must equal main except
for DIFFERENCES (a file per pull request in test/flow/differences/), the one place a pull request lists what it
changes on purpose (only the entries main's copy of the same file lacks count: own_differences).

FLOW_REAL_CORE=1 runs the same path on throwaway real herdr-core sessions instead of the fake hc (docs/develop.md,
"The flow check"): by hand before ready, never in CI."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)
import harness  # the throwaway Shepherdr each run is (test/harness.py)

import ast
import contextlib
import fcntl
import json
import os
import re
import select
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
sys.path.insert(0, FLOW)
import clock  # noqa: E402  (a run's own clock: test/flow/clock.py)
import whole  # noqa: E402  (its files read and written whole: test/flow/whole.py)

sys.path.remove(FLOW)
# a slow runner on purpose (Flow.run, Flow.settled): seconds each step, and each step's read, starts late
SLOW = float(os.environ.get("FLOW_SLOW") or 0)
# how long a run waits for its service to answer, or for one snapshot, before it fails (#585: was 30 s and 10 s, which a
# loaded runner can take with forty services starting at once)
SLOW_LIMIT = 120
# how long a step waits for the service's read of the task lists to come back before its run fails: a read stuck this
# long is broken, not slow (one core shared with twelve busy loops took more than 120 s before a first read began)
READ_LIMIT = 600
# FLOW_CASE=<name>[,<name>]: only those runs (FlowCheck's names: branch, main, typed, ...), to try one by hand; every
# run when unset. A test that reads a run not chosen is skipped (NotRun), never failed
CHOSEN = [n.strip() for n in (os.environ.get("FLOW_CASE") or "").split(",") if n.strip()]


def chosen(runs, names=None):
    """The runs FLOW_CASE chose, in their order: all of them when it names none. A name no run has fails, with the names
    there are, so a typo never runs nothing."""
    names = CHOSEN if names is None else names
    if not names:
        return runs
    unknown = [n for n in names if n not in [name for name, _ in runs]]
    if unknown:
        raise AssertionError(f"FLOW_CASE names no run {', '.join(unknown)}: the runs are {', '.join(n for n, _ in runs)}")
    return [r for r in runs if r[0] in names]


def once_more_on_timeout(attempt, say, finished=list):
    """attempt() once; if it raises subprocess.TimeoutExpired (a step's command ran past its limit), say(error) and
    attempt() once more, whose outcome stands. Any other failure, and a second timeout, raise at once; so does a say()
    that raises (the first attempt's clean-up failed: nothing more is started). finished() is the latest attempt's
    steps as (name, exit code): the retry must end the steps the first attempt had finished as it did, else the
    timeout hid a failure (the retry's results are the ones the tests read) and the run fails, naming both.
    Each flow run is its own throwaway Shepherdr (its own folders, service and core), so a second attempt starts clean.

    Why a retry and not a longer limit (#1185): a tick takes ~9 s (at most ~14 s) with sixteen runs at once on four
    cores, on the commit before the one that failed and on it alike; the ones that failed ran past 120 s, about 8.5 times
    the slowest tick measured, and the same commit passed when its check was run again, as pull requests on 7 December
    did before it. A limit that covers that is no limit, and why a tick stalls there is not known. Only a timeout is
    run again: a run that fails any other way is a real failure and says so the first time."""
    try:
        return attempt()
    except subprocess.TimeoutExpired as e:
        first = list(finished())
        say(e)
        result = attempt()
        for was, now in zip(first, finished()):
            if was != now:
                raise AssertionError(f"the first attempt timed out after its {was[0]} step ended with exit code {was[1]} and "
                                     f"the retry's with {now[1]}: a retry may not hide a failure") from e
        return result


class NotRun(dict):
    """A run's results when FLOW_CASE chose some: one not chosen skips the test that reads it."""
    def __missing__(self, name):
        raise unittest.SkipTest(f"the {name} run wasn't chosen (FLOW_CASE)")

# What a branch changes in the flow on purpose: one file per pull request in test/flow/differences/ (<its issue>.json,
# {"<key>": "why"}), so tasks built side by side never edit the same lines. The key is the one a failure names:
# "<step>.<field>" and on down to one fact ("ready.github.0.title"); a shorter key excuses everything under it. A
# field is one of a step's code, out, err, sends, agent, github, merged, actions, tasks or alerts; the steps are
# Flow.STEPS. None: the branch equals main.
DIFFERENCES_DIR = ("test", "flow", "differences")
# where a tree from before the differences folder kept its list: the DIFFERENCES dict in its test/test_flow.py
IN_FILE = "test_flow.py"


def read_difference_files(tree):
    """A tree's DIFFERENCES file by file: {"<file name>": {"<key>": "why"}}, its differences folder's files, and (a
    tree from before that folder) the DIFFERENCES dict in its test/test_flow.py under IN_FILE. A folder file that isn't
    JSON fails the run."""
    out = {}
    try:
        with open(os.path.join(tree, "test", "test_flow.py")) as f:
            parsed = ast.parse(f.read())
        old = next((ast.literal_eval(n.value) for n in parsed.body if isinstance(n, ast.Assign)
                    and any(getattr(t, "id", None) == "DIFFERENCES" for t in n.targets)
                    and isinstance(n.value, ast.Dict)), {})
        if old:
            out[IN_FILE] = old
    except (OSError, ValueError, SyntaxError):
        pass
    folder = os.path.join(tree, *DIFFERENCES_DIR)
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json"):
            with open(os.path.join(folder, name)) as f:
                out[name] = json.load(f)
    return out


def fold(files):
    """Every file's entries in one dict, for what needs only the keys (and a why to quote)."""
    out = {}
    for entries in files.values():
        out.update(entries)
    return out


def read_differences(tree):
    """A tree's DIFFERENCES in one dict (read_difference_files, folded)."""
    return fold(read_difference_files(tree))


DIFFERENCE_FILES = read_difference_files(ROOT)
DIFFERENCES = fold(DIFFERENCE_FILES)

TITLE = "Fix the login"
# Stalls 4b: what a worker said as it rested without ready, as one did live (it asks nothing)
STATEMENT = "The check passes now.\n\nAlready fixed, to close: #287 #288"
# every start limit a machine has (shepherdr_task/machine.py HOLD), all off in a run's settings
START_LIMITS = harness.START_LIMITS
# observation data cut off mid-write (dmalis/shepherdr#488): the stall view reads it as nothing
TORN = '{"version": 1, "at": 1, "stalls": {"x#1": {"words": "went qu'
# the sync's record, where the stall view reads held installs (service/stalls.ts; tools/sync/state.py Paths)
SYNC_STATE = os.path.join(os.environ["HOME"], ".local", "state", "shepherdr-fork", "sync", "state.json")
# a news line waits 5 s for others of its moment (shepherdr_task/news.py NEWS_SETTLE_MS) before a round sends it
SETTLE = 5.5


def base_ref():
    """The commit main is taken from: FLOW_BASE, else the merge-base with origin/main, else main's. Never the commit
    itself (a run on main, by hand or GitHub's workflow_dispatch, would compare it with itself): its parent then."""
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()  # noqa: E731
    ref = os.environ.get("FLOW_BASE") or git("merge-base", "HEAD", "origin/main") or git("rev-parse", "-q", "--verify", "main")
    if ref and git("rev-parse", "-q", "--verify", ref + "^{commit}") == git("rev-parse", "HEAD"):
        ref = git("rev-parse", "-q", "--verify", "HEAD^")
    return ref or None


with open(os.path.join(ROOT, "test", "agent-menu-screens.json")) as _f:
    # never-stalls 4a: a reviewer's findings, then Codex's own rate-limit menu open under them (the shared screens)
    MENU_SCREEN = "\n".join(json.load(_f)["screens"][0]["text"])
# and once the person answered it in its terminal: its prompt back
ANSWERED_SCREEN = "• Keeping the current model.\n\n› \n\n  gpt-6.2-sol high · 80% context left"
REVIEWER = "flow-1-review"
# A3 (#327, e84d70ba69): check rows as GitHub lists them (test/flow/gh's checks.json): the required one, an optional one
# red or running, and the fork's fork-check, red in a run started long before ready's edit
_RUN = lambda n: f"https://github.com/flow/shop/actions/runs/{n}/job/{n}"  # noqa: E731
CHECK_OK = {"__typename": "CheckRun", "name": "check", "workflowName": "Check", "status": "COMPLETED", "conclusion": "SUCCESS",
            "startedAt": "2026-01-01T00:00:00Z", "detailsUrl": _RUN(1)}
LINT_RED = {**CHECK_OK, "name": "lint", "workflowName": "Lint", "conclusion": "FAILURE", "detailsUrl": _RUN(2)}
LINT_RUNS = {**LINT_RED, "status": "IN_PROGRESS", "conclusion": ""}
FORK_CHECK_RED = {**CHECK_OK, "name": "fork-check", "workflowName": "Fork check", "conclusion": "FAILURE", "detailsUrl": _RUN(3)}
# the steps on the fake core only: a reviewer the test makes there, its screen what hc read shows
FAKE_ONLY = ("menu", "menu-answered")


class Flow(harness.Throwaway):
    """One run of the path on one tree, in a throwaway Shepherdr of its own (test/harness.py: its store, settings,
    data, folders, session, and the stand-ins for hc, gh and the agents). run() -> its transcript, a record per step."""

    STEPS = tuple(s for s in ("add", "start", "round", "status", "busy-status", "kept", "menu", "menu-answered", "reviewed",
                              "ready", "checks", "told-ready", "accept") if not (REAL_CORE and s in FAKE_ONLY))
    # the section each step leads to, as the snapshot's task row says it
    WANT = {"add": "todo", "start": "working", "round": "working", "status": "working", "busy-status": "working",
            "kept": "working", "menu": "need", "menu-answered": "working", "reviewed": "working", "ready": "working",
            "checks": "ready", "told-ready": "ready", "accept": "done"}
    # the status words the task row shows once the step is read
    SAYS = {"status": "Fixing the login", "busy-status": "Fixing the login", "kept": "Checking the fix"}
    # a case's own (section, words) for a step that leads elsewhere than the path's (run: {step: ...}): read once shown,
    # never at the 15 s cap, past Herdr's 20 s grace on a busy runner (agents.GRACE_MS: "back to its agent to fix"
    # turns "Working again")
    BACK = ("working", "back to its agent to fix")
    READS = {"red-tick": {"checks": BACK}, "red-accept": {"checks": BACK}, "old-red-accept": {"checks": BACK},
             "old-red-tick": {"checks": ("done", "")},
             # #5: the final check's refusal rests its worker; the task reads Needs you once Herdr sees it quiet
             "final-unsaid": {"ready-refused": ("needs", "")},
             # #558: main waited at the first final check's must-fix; now only once the bound is reached, the wait Herdr
             # opened saying why
             "old-final-again": {"ready-refused": ("needs", "")},
             "final-bound": {"ready-refused": ("needs", ""), "told-waiting": ("needs", "")}}

    # A1 (#260, #352, #385): the repo a case's run sets up, other than the plain one (Flow.world); A3 (#327, finding
    # e84d70ba69): the checks GitHub shows (test/flow/gh's checks.json); A4 (#298): issue, its brief names its issue
    WORLDS =("fork", "unpushed", "archived", "red-optional", "running-optional", "edit", "issue")

    def __init__(self, tree, name, steps=None, tasks=None, world=None):
        # its sockets (the service's one-copy lock, a throwaway core's) go in the harness's short runtime folder, so a
        # long TMPDIR never sends the service to the shared /tmp/shepherdr-<uid> (service/paths.ts sockPath). A Codex
        # reviewer's sandbox still refuses unix sockets, though: there this check stops at the service's lock, and its
        # worker runs it
        # a session of its own: branch and break, fork and fork-auto, ... start with the same letter
        super().__init__(tree, name, real_core=REAL_CORE, session=f"flow{os.getpid()}{name[0]}{next(harness._count)}")
        self.steps = steps or self.STEPS
        self.tasks_settings = tasks or {}  # more of Settings › Tasks for this run (a slice's case)
        assert world in (None, *self.WORLDS), world
        self.world = world
        self.raw = []  # Stalls 2d: what agents were sent, before normal() (a wait's id is checked as it is)
        self.records = {}  # the task's ask and wait after each of those steps, as kept
        d = lambda *p: os.path.join(self.root, *p)  # noqa: E731
        # a unique repo name (a task's worktree folder is named after it), the same in both runs (so is its tasks' prefix)
        self.repo, self.remote, self.trees = d(f"flowshop-{os.getpid()}"), d("remote.git"), d("worktrees")
        for p in (self.repo, self.trees):
            os.makedirs(p)
        self.gh_remote = self.remote
        self.service = self.log = self.held = None
        self.assistant = "a1"
        self.sent, self.seen, self.heard = 0, set(), 0
        self.resting = False  # agent_up(): the case rests its worker on purpose
        self.at = None  # the step it is on (a run that fails says where)
        self.listener = None  # its core's socket (core_answers())

    # ---- its clock -----------------------------------------------------------------------------------------------
    # dmalis/shepherdr#585: a run's time moves 1 s at each step and never on its own (test/flow/clock.py), shepherdr-task's
    # and the service's alike, so what a step shows never depends on how fast the machine ran it or read it. A real
    # core keeps the real clock: its own times (an agent's status change) are real.

    def step_clock(self):
        if not REAL_CORE:
            clock.step(self.hcdir)

    def wait(self, seconds):
        """Time the scenario lets pass: the run's clock moves on that much at once (a real core's: a real sleep)."""
        if REAL_CORE:
            time.sleep(seconds)
        else:
            clock.forward(self.hcdir, seconds * 1000)

    def now(self):
        """The run's time, in ms: what the test writes into the task list, the logs and GitHub's checks."""
        return clock.now(self.hcdir)

    # ---- setting up ----------------------------------------------------------------------------------------------

    def core_answers(self):
        """#585: the fake core's socket answers, as a live core's does. shepherdr-task's session tracker (`_track`, its own
        process, on the real clock) asks hc only while a core listens there (base.core_listening): with none it counted
        the core gone and ended the worker after 60 real seconds (CORE_GONE_GRACE), mid-path on a slow runner (a round's
        logs_found). Every connection is taken and closed: nothing speaks on it, the fake hc answers the calls."""
        if REAL_CORE:
            return
        path = self.socket()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(path)
        self.listener.listen(64)

        def answer(s):
            while True:
                try:
                    s.accept()[0].close()
                except OSError:
                    return
        threading.Thread(target=answer, args=(self.listener,), daemon=True).start()

    def setup(self):
        self.step_clock()  # on the real time, until the first step
        self.core_answers()
        # the start limits off (Settings > Machines; shepherdr_task/machine.py HOLD): a busy host (GitHub's 4-core runner)
        # would queue the start, and the path would depend on the machine instead of the code
        with open(self.settings, "w") as f:
            # review_records off on the one path main also runs (dmalis/shepherdr#4): its own case is CASES "records"
            json.dump({"everywhere": {"tasks": {"worktree_root": self.trees, "review_rounds": 1, "merge": "ask", "proof": False, "decides": "person",
                                                "review_records": False, **self.tasks_settings},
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
        self.set_world(git)
        # the space's Assistant, which adds and starts the task: a live, idle terminal
        if REAL_CORE:
            # a script agent that keeps every message it is given
            r = self.hc("run", "--bg", "--json", "--keep", "--no-parent", "--no-notify", "--name", "flow-assistant", "--cwd", self.repo,
                        "--label", self.label("role") + "=coordinator", "--label", self.label("coordinator.space") + "=sp1", "--",
                        "sh", "-c", f'exec cat >> "{self.root}/assistant.log"')
            if r.returncode != 0:
                raise AssertionError(f"the throwaway core didn't start the Assistant: {r.stderr or r.stdout}")
            self.assistant = json.loads(r.stdout)["address"]
            self.seen.add(self.assistant)
            return
        whole.write(os.path.join(self.hcdir, "state.json"), {"next": 1, "terminals": {"a1": {
                "address": "a1", "name": "assistant", "state": "live", "status": {"state": "idle"}, "turn": 1, "status_ms": 0,
                "created_ms": 0, "cols": 80, "rows": 24, "cwd": self.repo, "argv": ["claude"], "parent": None,
                "labels": {self.label("role"): "coordinator", self.label("coordinator.space"): "sp1"}}}})

    def label(self, name):
        """A Shepherdr label as this run's tree names it: shepherdr.<name>, herdr.<name> before 3.2.27 (rename.py)."""
        return ("herdr." if self.before_rename() else "shepherdr.") + name  # old name on purpose: main before 3.2.27

    def set_world(self, git):
        """A1's repos (WORLDS). fork (#352): origin is the person's fork, and a remote named upstream its parent, which gh
        picks when no repo is named. unpushed (#260): the person's main holds a commit of theirs GitHub doesn't have
        yet, which a task's branch starts from. archived (#385): GitHub says the repo is archived, and refuses pushes."""
        if self.world == "fork":
            git("remote", "add", "upstream", "https://github.com/up/shop.git")
        elif self.world == "unpushed":
            with open(os.path.join(self.repo, "draft.txt"), "w") as f:
                f.write("the person's own draft, not published\n")
            git("add", "draft.txt")
            git("commit", "-q", "-m", "Owner's draft")
        elif self.world == "archived":
            hook = os.path.join(self.remote, "hooks", "pre-receive")
            with open(hook, "w") as f:
                f.write("#!/bin/sh\necho 'This repository was archived so it is read-only.' >&2\nexit 1\n")
            os.chmod(hook, 0o755)
        elif self.world == "red-optional":
            # #327: the base requires `check` only; an optional `lint` already failed at the pull request's head
            self.set_checks([CHECK_OK, LINT_RED], ["check"])
        elif self.world == "running-optional":
            # and one that runs, never red: the merge setting decides, as before
            self.set_checks([CHECK_OK, LINT_RUNS], ["check"])
        elif self.world == "edit":
            # e84d70ba69: the repo's fork-check runs on `edited`, it is required, and its last run at the head failed
            os.makedirs(os.path.join(self.repo, ".github", "workflows"))
            with open(os.path.join(self.repo, ".github", "workflows", "fork-check.yml"), "w") as f:
                f.write("name: Fork check\non:\n  pull_request:\n    types: [opened, synchronize, reopened, edited]\n"
                        "jobs:\n  fork-check:\n    runs-on: ubuntu-latest\n    steps:\n      - run: true\n")
            git("add", "-A")
            git("commit", "-q", "-m", "Fork check")
            git("push", "-q", "origin", "main")
            self.set_checks([CHECK_OK, FORK_CHECK_RED], ["check", "fork-check"])

    def set_checks(self, rows, required):
        """What GitHub shows for the pull request's checks from now on (test/flow/gh's checks.json)."""
        whole.write(os.path.join(self.hcdir, "checks.json"), {"rows": rows, "required": required})

    def env(self, **more):
        world = {"fork": {"FLOW_GH_PARENT": "up/shop"}, "archived": {"FLOW_GH_ARCHIVED": "1"}}.get(getattr(self, "world", None), {})
        return super().env(**{**world, **more})

    def remote_log(self):
        """The subjects on the remote's main, newest first: what GitHub's main holds."""
        r = subprocess.run(["git", "--git-dir", self.remote, "log", "--format=%s", "refs/heads/main"], capture_output=True, text=True)
        return r.stdout.split("\n")[:-1] if r.returncode == 0 else []

    def start_service(self, tries=5):
        self.log = open(os.path.join(self.root, "service.log"), "w")
        # the run's clock in the service (test/flow/clock.ts), on main's tree too
        self.service = subprocess.Popen(["bun", "--preload", os.path.join(FLOW, "clock.ts"), "service/main.ts"], cwd=self.tree,
                                        env=self.env(), stdout=self.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        token = os.path.join(self.data, "token")
        # #585: a limit that fails the run is for what never comes, not for a slow machine: forty services start at once
        until = time.time() + SLOW_LIMIT
        while time.time() < until:
            if self.service.poll() is not None:
                # its port was free when picked (harness.free_port) and taken before the service bound it: every run
                # picks one at once, and a busy machine has other listeners. Again on a new one (feedback a807692cb2)
                if "EADDRINUSE" in self.service_log() and tries > 1:
                    self.log.close()
                    self.port = harness.free_port()
                    return self.start_service(tries - 1)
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
        try:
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
            if self.listener:
                try:
                    self.listener.shutdown(socket.SHUT_RDWR)  # wakes its accept()
                except OSError:
                    pass
                self.listener.close()
        finally:
            # what it started ended, a real core stopped (only the throwaway session, named on the call), the folders
            # removed
            super().close()

    # ---- the path ------------------------------------------------------------------------------------------------

    def ht(self, *args, cwd=None, terminal=None):
        return super().ht(*args, cwd=cwd or self.repo, terminal=terminal)

    def task(self):
        return next((t for t in self.tasks() if t.get("title") == TITLE), {})

    def later(self, change):
        """A4: time moved on for the task in its list (locked, as the scheduler holds it): its pull request is looked at
        again on the next tick, and change(task) moves its own clocks."""
        held = self.hold_list()
        try:
            [name] = [n for n in os.listdir(self.store) if n.endswith(".json") and not n.startswith(".")]
            path = os.path.join(self.store, name)
            with open(path) as f:
                d = json.load(f)
            for t in d.get("tasks", []):
                if t.get("title") == TITLE:
                    (t.get("pr") or {})["checked"] = 0
                    change(t)
            with open(path + ".tmp", "w") as f:
                json.dump(d, f)
            os.replace(path + ".tmp", path)
        finally:
            held.close()

    @contextlib.contextmanager
    def gh_json(self):
        """A4: the fake GitHub's pull requests, changed under its lock (test/flow/gh)."""
        lock = open(os.path.join(self.hcdir, "gh.json.lock"), "a")
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(os.path.join(self.hcdir, "gh.json")) as f:
                d = json.load(f)
            yield d
            with open(os.path.join(self.hcdir, "gh.json.tmp"), "w") as f:
                json.dump(d, f, indent=1, sort_keys=True)
            os.replace(os.path.join(self.hcdir, "gh.json.tmp"), os.path.join(self.hcdir, "gh.json"))
        finally:
            lock.close()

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
        out = self.out = []  # the steps finished so far: a run that times out has them too (once_more_on_timeout)
        worktree = lambda: self.task().get("worktree") or self.repo  # noqa: E731
        for step in self.steps:
            self.at = step
            self.step_clock()
            time.sleep(SLOW)  # FLOW_SLOW: a slow runner, its time lost inside the step
            if step == "add":
                r = self.ht("add", TITLE, "--space", "sp1", "--prompt", "The login page says broken. Make it say fixed."
                            + ("\n\nIssues: #12\n\nLike #99 did, keep the page's title." if self.world == "issue" else ""),
                            terminal=self.assistant)
            elif step == "start":
                if self.name in OLD_PATH:
                    # dmalis/shepherdr#730: a task briefed before it (its old brief kept), which keeps Final check and the
                    # risk line until it finishes; a task briefed since takes landing.py (test_landing.py)
                    self.later(lambda t: t.setdefault("brief_review", {"on": True}))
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
            elif step == "menu":
                # never-stalls 4a, the failure it protects: the worker's Codex reviewer ended its turn on its own
                # rate-limit menu, and the worker waits for it
                self.reviewer(MENU_SCREEN)
                r = self.ht("wait-for", REVIEWER, "--timeout", "5", cwd=worktree(), terminal=self.worker())
            elif step == "menu-answered":
                # the person answered it in its terminal: its prompt is back, and nothing else happens
                self.reviewer(ANSWERED_SCREEN)
                r = {"code": 0, "out": "", "err": ""}
            elif step == "reviewed":
                with open(os.path.join(worktree(), "login.txt"), "w") as f:
                    f.write("login: fixed\n")
                subprocess.run(["git", "commit", "-qam", "Fix the login"], cwd=worktree(), env=self.env(), check=True, capture_output=True)
                r = self.ht("reviewed", "1", "--report", "No findings", cwd=worktree(), terminal=self.worker())
            # dmalis/shepherdr#4, #255 (CASES "records"): Herdr starts the reviewer and records its own answer
            elif step in ("review-start", "review-fix", "review-fix-again"):
                self.commit(worktree(), {"review-start": "login: fixed\n", "review-fix": "login: fixed, on retry too\n",
                                         "review-fix-again": "login: fixed, on retry and after a restart\n"}[step])
                r = self.ht("reviewed", "1", cwd=worktree(), terminal=self.worker())
            # dmalis/shepherdr#558 (CASES "final-again", "final-bound"): the second final check, of the first one's fix
            elif step in ("review-final-again", "review-final-clear"):
                self.review_answer("1. major: a restart still says broken.\nRisky change: no\nVerdict: must fix"
                                   if step == "review-final-again" else
                                   "Nothing at or above major.\nRisky change: no\nVerdict: nothing to fix")
                r = self.ht("reviewed", "1", cwd=worktree(), terminal=self.worker())
            elif step == "review-blocked":
                # its reviewer still on its first turn (its start screen, or at work): no round
                r = self.ht("reviewed", "1", cwd=worktree(), terminal=self.worker())
            elif step in ("review-done", "review-fixed"):
                # its turn ended: its own Codex log says must fix, its worker says "No findings"
                self.review_answer("1. major: the login still says broken on retry.\nVerdict: must fix" if step == "review-done"
                                   else "Nothing at or above major.\nVerdict: nothing to fix")
                r = self.ht("reviewed", "1", *(["--report", "No findings"] if step == "review-done" else []),
                            cwd=worktree(), terminal=self.worker())
            # dmalis/shepherdr#266, #5 (CASES "risk", "final-check"): its reviewer's risk line, and the final check's must-fix
            elif step in ("review-risky", "review-final-found"):
                self.review_answer("Nothing at or above major.\nRisky change: yes, it changes how people sign in\n"
                                   "Verdict: nothing to fix" if step == "review-risky"
                                   else "1. major: retry still says broken.\nRisky change: no\nVerdict: must fix")
                r = self.ht("reviewed", "1", cwd=worktree(), terminal=self.worker())
            # round 1's must-fix findings on #266/#5 (CASES "risk-undecided", "final-unsaid", "final-dispute")
            elif step in ("review-undecided", "review-final-unsaid"):
                self.review_answer("Nothing at or above major.\nRisky change: no idea whether this signs people out\n"
                                   "Verdict: nothing to fix" if step == "review-undecided"
                                   else "1. major: retry deletes the saved login.")
                r = self.ht("reviewed", "1", cwd=worktree(), terminal=self.worker())
            elif step == "review-dispute":
                r = self.ht("reviewed", "1", "--report", "Retry never reaches that path", cwd=worktree(), terminal=self.worker())
            elif step == "ready-refused":
                r = self.ht("ready", "1", "--summary", "The login page says fixed", cwd=worktree(), terminal=self.worker())
            elif step in ("ready", "ready-again"):
                r = self.ht("ready", "1", "--summary", "The login page says fixed", cwd=worktree(), terminal=self.worker())
            elif step == "ready-issue":
                # A4 (feedback a76d11cd87): refused for naming no issue, the worker names it as the refusal said
                r = self.ht("ready", "1", "--summary", "The login page says fixed", "--issue", "7", cwd=worktree(),
                            terminal=self.worker())
            elif step == "edit-once":
                open(os.path.join(self.hcdir, "edit-fails-once"), "w").close()  # #576: only the next edit refused
            elif step in ("edit-down", "edit-up", "limit-down", "limit-up"):
                # A4 (#298): GitHub refuses description edits (test/flow/gh's edit-fails), or reads past its request
                # limit (limited), then takes them again; the limit's reset is Herdr's own wait, gone (ghbudget)
                flag = os.path.join(self.hcdir, "edit-fails" if step.startswith("edit") else "limited")
                if step.endswith("-down"):
                    open(flag, "w").close()
                elif os.path.exists(flag):
                    os.remove(flag)
                    if step == "limit-up" and os.path.exists(os.path.join(self.store, ".github-budget.json")):
                        os.remove(os.path.join(self.store, ".github-budget.json"))
                r = {"code": 0, "out": "", "err": ""}
            elif step in ("queue-on", "queue-drop"):
                # A4: the base's merge queue (test/flow/gh's queue file); then the queue drops it for a timeout, after
                # tick.QUEUE_GRACE (moved on in the task's list), merges going straight through from then on
                if step == "queue-on":
                    open(os.path.join(self.hcdir, "queue"), "w").close()
                else:
                    open(os.path.join(self.hcdir, "queue-dropped"), "w").close()
                    os.remove(os.path.join(self.hcdir, "queue"))
                    self.later(lambda t: t.get("merge_queued") and t.update(merge_queued=t["merge_queued"] - 5 * 60000))
                r = {"code": 0, "out": "", "err": ""}
            elif step in ("body-unlink-by-hand", "body-link-by-hand"):
                # A4 round 5: someone edits the description on GitHub: takes its Part of lines out (kept aside), or puts
                # them back (Part of #7 when none were taken out)
                kept = os.path.join(self.hcdir, "body-kept")
                with self.gh_json() as d:
                    p = d["prs"][0]
                    if step == "body-unlink-by-hand":
                        with open(kept, "w") as f:
                            f.write(p["body"])
                        p["body"] = "\n".join(x for x in p["body"].split("\n") if not x.startswith("Part of #"))
                    elif os.path.exists(kept):
                        with open(kept) as f:
                            p["body"] = f.read()
                    else:
                        p["body"] = "Part of #7\n\n" + p["body"]
                r = {"code": 0, "out": "", "err": ""}
            elif step == "close-by-hand":
                # A4 round 5 (#326): the person closes its pull request on GitHub, unmerged
                with self.gh_json() as d:
                    d["prs"][0]["state"] = "CLOSED"
                r = {"code": 0, "out": "", "err": ""}
            elif step == "accept-closed":
                # ... and accepts the task: closed, nothing merged; a commit only its branch holds stays
                tree = worktree()
                r = self.ht("accept", "1")   # the person's own Accept (#730: never an agent's)
                has = subprocess.run(["git", "-C", self.repo, "rev-parse", "-q", "--verify", "refs/heads/task/fix-the-login"],
                                     capture_output=True, text=True)
                r["kept"] = {"worktree": os.path.isdir(tree), "branch": has.returncode == 0}
            elif step == "rebase-edit":
                # A4 final check (#326): its agent pauses a rebase at `edit` and commits there (a detached HEAD)
                g = dict(self.env(), GIT_SEQUENCE_EDITOR="sed -i 1s/^pick/edit/")
                subprocess.run(["git", "rebase", "-q", "-i", "HEAD~1"], cwd=worktree(), env=g, check=True, capture_output=True)
                self.commit(worktree(), "login: fixed mid rebase\n")
                r = {"code": 0, "out": "", "err": ""}
            elif step == "ready-body-plain":
                # A4 round 5: its agent's own description, naming no issue
                r = self.ht("ready", "1", "--summary", "The login page says fixed", "--pr-body", "The login page says fixed.",
                            cwd=worktree(), terminal=self.worker())
            elif step == "merge-cmd":
                r = self.ht("merge", "1")
            elif step in ("queue-merges", "queue-merges-again", "queue-by-hand"):
                # A4 round 2: GitHub's merge queue merges what is still in it, with no call from Herdr; round 3: someone
                # queues it on GitHub (an agent's gh pr merge, GitHub's button), Herdr not told
                lock = open(os.path.join(self.hcdir, "gh.json.lock"), "a")
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    with open(os.path.join(self.hcdir, "gh.json")) as f:
                        d = json.load(f)
                    for p in d["prs"]:
                        if step == "queue-by-hand" and p["state"] == "OPEN":
                            p["queued"] = True
                        elif p.get("queued") and p["state"] == "OPEN":
                            subprocess.run(["git", "--git-dir", self.remote, "update-ref", f"refs/heads/{p['base']}", p["sha"]],
                                           check=True)
                            p["state"], p["merged"], p["queued"] = "MERGED", p["sha"], False
                    with open(os.path.join(self.hcdir, "gh.json.tmp"), "w") as f:
                        json.dump(d, f, indent=1, sort_keys=True)
                    os.replace(os.path.join(self.hcdir, "gh.json.tmp"), os.path.join(self.hcdir, "gh.json"))
                finally:
                    lock.close()
                r = {"code": 0, "out": "", "err": ""}
            elif step in ("push-by-hand", "commit-reviewed"):
                # A4 round 4: its agent commits again; pushes it itself (Herdr not told), or has it reviewed for ready
                self.commit(worktree(), "login: fixed, on retry too\n")
                if step == "push-by-hand":
                    p = subprocess.run(["git", "push", "-q", "origin", "HEAD:task/fix-the-login"], cwd=worktree(), env=self.env(),
                                       capture_output=True, text=True)
                    r = {"code": p.returncode, "out": "", "err": p.stderr.strip()}
                else:
                    r = self.ht("reviewed", "1", "--report", "No findings", cwd=worktree(), terminal=self.worker())
            elif step == "require-on":
                # A4 round 2: the person turns tasks.issue_required on while its pull request is open
                with open(self.settings) as f:
                    d = json.load(f)
                d["everywhere"]["tasks"]["issue_required"] = True
                with open(self.settings + ".tmp", "w") as f:
                    json.dump(d, f)
                os.replace(self.settings + ".tmp", self.settings)
                r = {"code": 0, "out": "", "err": ""}
            elif step == "ready-unlink":
                # A4 round 2: ready naming no issue (--issue ""), refused where the repo requires one
                r = self.ht("ready", "1", "--summary", "The login page says fixed", "--issue", "", cwd=worktree(),
                            terminal=self.worker())
            elif step == "ready-issue-again":
                r = self.ht("ready", "1", "--summary", "The login page says fixed", "--issue", "7", cwd=worktree(),
                            terminal=self.worker())
            elif step == "look-task":
                # A4: what the last tick did: the task's merge fields, and which merge calls GitHub got so far
                calls = whole.rows(os.path.join(self.hcdir, "gh-calls.jsonl"))
                t = self.task()
                r = {"code": 0, "err": "", "out": json.dumps({
                    "auto_merge": t.get("auto_merge"), "merge_queued": bool(t.get("merge_queued")), "attention": t.get("attention"),
                    "queue_reads": sum(1 for c in calls if any("isInMergeQueue" in x for x in c)),
                    "merges": sum(1 for c in calls if c[:2] == ["pr", "merge"])})}
            elif step.startswith("look-queue"):
                # #576: the queue as the task list and the fake GitHub keep it, and the queue's calls in order
                r = {"code": 0, "err": "", "out": json.dumps(self.queue_state())}
            elif step == "follow-up-recorded":
                # #558: its deciding side moved a must-fix to follow-up #9 on its newest commit (the review it records)
                head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=worktree(), capture_output=True, text=True).stdout.strip()
                ms = int(time.time() * 1000)
                self.edit_task(lambda t: t.update(review_follow_up={"issue": "#9", "head": head, "on": head, "words": "",
                                                                     "by": "assistant", "at": ms}))
                r = {"code": 0, "out": "", "err": ""}
            elif step in ("tick-again", "tick-again-2"):
                self.later(lambda t: None)  # the scheduler's next look at its pull request
                r = self.ht("tick")
            elif step == "ready-body-link":
                # A4 final check: the agent's own description links the issue (the task names none), its edit refused
                r = self.ht("ready", "1", "--summary", "The login page says fixed", "--pr-body",
                            "Part of #7\n\nThe login page says fixed.", cwd=worktree(), terminal=self.worker())
            elif step == "rm":
                # A4 (#326): the person deletes the task; its branch holds a commit that is nowhere else
                tree = worktree()
                r = self.ht("rm", "1", terminal=self.assistant)
                has = subprocess.run(["git", "-C", self.repo, "rev-parse", "-q", "--verify", "refs/heads/task/fix-the-login"],
                                     capture_output=True, text=True)
                r["kept"] = {"worktree": os.path.isdir(tree), "branch": has.returncode == 0}
            elif step == "rebase":
                # A1 (#260): the worker does what ready's refusal said, word for word: its own commits onto the remote's base
                said = next(e["out"] + e["err"] for e in reversed(out) if e["step"] == "ready")
                m = re.search(r"`(git rebase --onto [^`]+)`", said)
                p = subprocess.run(m.group(1).split() if m else ["false"], cwd=worktree(), env=self.env(), capture_output=True, text=True)
                r = {"code": p.returncode, "out": m.group(1) if m else "", "err": ""}
            elif step == "pr-by-hand":
                # e84d70ba69: its agent opened the pull request itself; ready then gives its description (--pr-body)
                subprocess.run(["git", "push", "-q", "-u", "origin", "task/fix-the-login"], cwd=worktree(), env=self.env(),
                               check=True, capture_output=True)
                p = subprocess.run([sys.executable, os.path.join(FLOW, "gh"), "pr", "create", "--head", "task/fix-the-login", "--base",
                                    "main", "--title", TITLE, "--body", "Opened by its agent."], cwd=worktree(), env=self.env(),
                                   capture_output=True, text=True)
                r = {"code": p.returncode, "out": p.stdout.strip(), "err": p.stderr.strip()}
            elif step == "ready-body":
                # ready edits the description: GitHub starts fork-check again (`edited`), its old red run still listed
                r = self.ht("ready", "1", "--summary", "The login page says fixed", "--pr-body", "The login page says fixed.",
                            cwd=worktree(), terminal=self.worker())
            elif step == "rerun-passes":
                # GitHub lists the run the edit started, and it passed
                self.set_checks([CHECK_OK, {**FORK_CHECK_RED, "conclusion": "SUCCESS", "startedAt": time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now() / 1000)), "detailsUrl": "https://github.com/flow/shop/actions/runs/9/job/9"}],
                    ["check", "fork-check"])
                r = {"code": 0, "out": "", "err": ""}
            elif step == "told-ready":
                # a later round, once the news line has settled: the Assistant is told
                self.wait(SETTLE)
                r = self.ht("tick")
            elif step == "accept":
                r = self.ht("accept", "1")   # the person's own Accept, their shell or the app (#730: an agent's is refused)
            # Stalls 2d (docs/specs/typed-asks.md): a worker that rests without ready, its typed ask and the answer
            elif step == "quiet":
                # its agent started long enough ago to be past starting (agents.STARTING_MS): resting, it waits on a reply
                self.agent_up()
                self.age(200_000)
                r = self.ht("tick")
            elif step == "said":
                # Stalls 4b: it rests without ready on a plain statement, its last words asking nothing
                self.agent_up()
                self.age(200_000)
                self.last_words(STATEMENT)
                r = self.ht("tick")
            elif step in ("told-waiting", "told-on-it", "told-back"):
                self.wait(SETTLE)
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
            # feedback 5e26511521: its worker asked typed while a conflict it was on stood (its fresh status line: "on
            # it") and its Assistant was in a long turn (news waits for its rest), then the conflict was shown, the
            # Assistant came back and handed it over, and the worker rested again
            elif step == "conflict-on-it":
                self.worker_turn("working", self.assistant)
                ms = self.now()
                self.edit_task(lambda t: (t.update(attention="It conflicts with the base branch.", attention_at=ms - 600_000,
                                                   progress={"text": "Asked the Assistant", "at": ms, "set": ms, "left": 1_800_000}),
                                          t["ask"].update(at=t["ask"]["at"] - 60_000)))
                r = self.ht("tick")
            elif step == "conflict-shown":
                # its status line too old to count as on it (agents.ON_IT_MS)
                self.edit_task(lambda t: t["progress"].update(at=t["progress"]["at"] - 2_400_000, set=t["progress"]["set"] - 2_400_000))
                r = self.ht("tick")
            elif step == "assistant-free":
                self.worker_turn("idle", self.assistant)
                self.wait(SETTLE)
                r = self.ht("tick")
            elif step == "handed-conflict":
                self.wrote_to_worker('<hc from="a1">Your PR conflicts with main. Merge origin/main, then continue.</hc>')
                self.worker_turn("working")
                r = self.ht("tick")
            elif step == "conflict-fixed":
                self.edit_task(lambda t: (t.pop("attention", None), t.pop("attention_at", None)))
                r = self.ht("tick")
            elif step == "back-at-rest":
                self.worker_turn("idle")
                r = self.ht("tick")
            elif step == "answer-ask":
                # the id of the typed ask as its Assistant has it: from the last ask="typed" line it was sent
                told = [m.group(1) for x in self.raw if x["to"] == self.assistant
                        for m in re.finditer(r'wait="([0-9a-f]+)" ask="typed"', x["text"])]
                wait = (told or ["none"])[-1]
                r = self.ht("answer", "1", "--wait", wait, "Herdr's merges only.", terminal=self.assistant)
                r["wait"] = wait
            # dmalis/shepherdr#533: main moves twice while its worker is mid-turn, the second move leaving the collision
            elif step == "collide":
                self.agent_up()
                self.worker_turn("working")
                self.commit(worktree(), "login: fixed\n")
                self.push_main("login.txt", "login: mended\n", "Mend the login (#7)")
                r = self.ht("tick")
            elif step == "collide-again":
                self.push_main("readme.txt", "Read me\n", "Add a readme (#8)")
                r = self.ht("tick")
            elif step in ("rests", "rests-again"):
                self.worker_turn("idle")
                r = self.ht("tick")
            # feedback b0a66147cb: Accept's merge sets off a schedule whose check is down (it failed a round before)
            elif step == "schedule":
                r = self.ht("auto", "add", "Install", "--on", "merged", "--prompt", "Install what was merged.",
                            "--check", "no-such-check-command-469", terminal=self.assistant)
                self.edit_list(lambda d: d["automations"][0].update(
                    check_failing={"since": self.now() - 3_600_000, "message": "it wasn't found"}))
            elif step in ("looked", "scheduled", "scheduled-again"):
                # the scheduler's own round, which runs schedules and their checks (a tick doesn't); its first only looks
                r = self.ht("scheduler", "--once")
            elif step == "fixed":
                # its check works again; the wait it set is over (as a later round would find it)
                r = self.ht("auto", "edit", "1", "--check", "echo go", terminal=self.assistant)
                self.edit_list(lambda d: (d["automations"][0].get("retry") or {}).update(at=0))
            if step in ("schedule", "scheduled", "fixed", "scheduled-again"):
                r["record"] = self.schedule_record()
                self.records[step] = json.loads(json.dumps(r["record"]))
            if step in ("ask", "answer", "settle", "after", "conflict-on-it", "conflict-shown", "handed-conflict",
                        "conflict-fixed", "back-at-rest", "answer-ask"):
                t = self.task()
                r["record"] = {"ask": t.get("ask"), "wait": t.get("wait")}
                self.records[step] = json.loads(json.dumps(r["record"]))  # as kept, before normal()
            # its worker at work from its start, at rest once its ready went through, and at work again on any message
            # sent to it (a failing check, an answer), as a real agent is (worker_at: never the runner's clock); a ready
            # refused, or one whose merge went back to it, leaves it at work on that, unless its words say to end its turn
            # (#5's final check, out of rounds): then it rests, as a real agent does, and the task is the person's
            sends = self.sends()
            if step == "start":
                self.worker_at("working")
            elif step.startswith("ready") and r["code"] == 0 and "is ready" in r["out"]:
                self.worker_at("idle")
            elif step.startswith("ready") and r["code"] != 0 and "end your turn" in r["out"] + r["err"]:
                self.worker_at("idle")
            elif step.startswith("ready") and r["code"] != 0 and not self.resting:
                # A4: a refused ready after one that went through (its worker at rest since): the worker ran it in a
                # turn and works on what it says, as a real agent does; at rest, a runner past STARTING_MS read "needs"
                self.worker_at("working")
            if step != "start" and not self.resting and any(x["to"] == self.worker() and "text" in x for x in sends):
                self.worker_at("working")
            # a real core: the stand-in's own mark that it is what started (never an installed CLI)
            started = {"agent": self.started()} if REAL_CORE and step == "start" else {}
            touched = {"touched": self.touched()} if step in FAKE_ONLY else {}
            out.append({"step": step, **r, "sends": sends, **started, **touched, **self.github(), **self.settled(step),
                        **({"remote": self.remote_log()} if self.world else {})})
        return out

    def commit(self, wt, words):
        with open(os.path.join(wt, "login.txt"), "w") as f:
            f.write(words)
        subprocess.run(["git", "commit", "-qam", "Fix the login"], cwd=wt, env=self.env(), check=True, capture_output=True)

    def review_answer(self, words):
        """The reviewer Herdr started ended its first turn with these words: its own Claude Code log (found by the launch
        id its prompt opens with, in its worktree's projects folder) and the fake core's turn 1."""
        import datetime
        import uuid
        row = self.task()["review_launches"][-1]
        term = whole.read(os.path.join(self.hcdir, "state.json"))["terminals"][row["address"]]
        prompt = term["argv"][-1]
        now = datetime.datetime.fromtimestamp(self.now() / 1000, datetime.timezone.utc)
        stamp = now.isoformat().replace("+00:00", "Z")
        if row.get("agent") == "codex":
            # the CLI its brief named (here Codex, the other CLI): a Codex 0.172 rollout, its AGENTS.md item first
            folder = os.path.join(os.environ["HOME"], ".codex", "sessions", f"{now:%Y}", f"{now:%m}", f"{now:%d}")
            say = lambda role, text, kind: {"type": "response_item", "timestamp": stamp, "payload": {   # noqa: E731
                "type": "message", "role": role, "content": [{"type": kind, "text": text}]}}
            rows = [{"type": "session_meta", "timestamp": stamp, "payload": {"timestamp": stamp, "cwd": row["cwd"], "source": "cli"}},
                    {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                    say("user", f"# AGENTS.md instructions for {row['cwd']}\n\n<INSTRUCTIONS>x</INSTRUCTIONS>", "input_text"),
                    say("user", prompt, "input_text"), say("assistant", words, "output_text"),
                    {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1", "last_agent_message": words}}]
            name = f"rollout-{now:%Y-%m-%dT%H-%M-%S}-{uuid.uuid4()}.jsonl"
        else:
            folder = os.path.join(os.environ["HOME"], ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", row["cwd"]))
            mid = "msg_" + uuid.uuid4().hex
            rows = [{"type": "user", "timestamp": stamp, "message": {"role": "user", "content": prompt}},
                    {"type": "assistant", "message": {"id": mid, "role": "assistant", "stop_reason": "tool_use",
                                                      "content": [{"type": "tool_use", "name": "Read", "input": {}}]}},
                    {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "login: fixed"}]}},
                    {"type": "assistant", "message": {"id": mid + "2", "role": "assistant", "stop_reason": "end_turn",
                                                      "content": [{"type": "text", "text": words}]}}]
            name = f"{uuid.uuid4()}.jsonl"
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w") as f:
            f.writelines(json.dumps(x) + "\n" for x in rows)
        os.utime(os.path.join(folder, name), (now.timestamp(),) * 2)  # written at the run's time, as its rows say
        with open(os.path.join(self.hcdir, "state.json.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with open(os.path.join(self.hcdir, "state.json")) as f:
                s = json.load(f)
            s["terminals"][row["address"]].update(turn=1, status={"state": "idle", "app": "codex"})
            with open(os.path.join(self.hcdir, "state.json.tmp"), "w") as f:
                json.dump(s, f, indent=1, sort_keys=True)
            os.replace(os.path.join(self.hcdir, "state.json.tmp"), os.path.join(self.hcdir, "state.json"))

    def agent_up(self):
        """The fake core shows the worker's terminal running its agent, at rest (a real core's agent field): the case's
        own rest, kept until its end (run() never sets it to work again)."""
        self.resting = True
        self.worker_at("idle")

    def worker_at(self, status):
        """The fake core shows the worker's terminal running its agent with this status (a real core's agent field and
        status): "working" from its start, at work on its brief; "idle" once it rests (it said ready, or agent_up()). Never
        the clock: a terminal with no agent reads as starting for its first 90 s only (agents.STARTING_MS), then resting,
        and its session tracker (`shepherdr-task _track`) marks it ended after 60 s (a round's logs_found). The path's runs
        all go at once, so a busy runner crossed those at a different step in each run (main's red after A3, 160 s)."""
        if REAL_CORE:
            return
        state = os.path.join(self.hcdir, "state.json")
        with open(state + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with open(state) as f:
                d = json.load(f)
            d["terminals"][self.worker()].update(agent="claude", status={"state": status})
            with open(state + ".tmp", "w") as f:
                json.dump(d, f, indent=1, sort_keys=True)
            os.replace(state + ".tmp", state)

    def worker_turn(self, state, address=None):
        """The fake core shows the worker (or address: another terminal, its Assistant) mid-turn ("working") or at rest ("idle")."""
        state_file = os.path.join(self.hcdir, "state.json")
        with open(state_file + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with open(state_file) as f:
                d = json.load(f)
            d["terminals"][address or self.worker()]["status"] = {"state": state}
            with open(state_file + ".tmp", "w") as f:
                json.dump(d, f, indent=1, sort_keys=True)
            os.replace(state_file + ".tmp", state_file)

    def push_main(self, name, text, subject):
        """Another task's merge lands on GitHub's main (from a clone of its own), and Herdr marks the others on main
        base_moved, as finish() does."""
        other = os.path.join(self.root, "other")
        git = lambda *a, cwd=other: subprocess.run(["git", *a], cwd=cwd, env=self.env(), check=True, capture_output=True)  # noqa: E731
        if not os.path.isdir(other):
            git("clone", "-q", self.remote, other, cwd=self.root)
        with open(os.path.join(other, name), "w") as f:
            f.write(text)
        git("add", "-A")
        git("-c", "user.name=Flow", "-c", "user.email=flow@example.com", "commit", "-q", "-m", subject)
        git("push", "-q", "origin", "HEAD:main")
        for name in sorted(os.listdir(self.store)):
            path = os.path.join(self.store, name)
            if not name.endswith(".json") or name.startswith("."):
                continue
            with open(path) as f:
                d = json.load(f)
            for t in d.get("tasks", []) if isinstance(d, dict) else []:
                if t.get("title") == TITLE:
                    t["base_moved"] = self.now()
                    with open(path + ".flow", "w") as f:
                        json.dump(d, f)
                    os.replace(path + ".flow", path)
                    return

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

    def last_words(self, text):
        """Its worker's session log ends on its own message `text` (Claude Code's form), kept as its agent's log."""
        log = os.path.join(self.root, "worker-session.jsonl")
        with open(log, "w") as f:
            f.write(json.dumps({"type": "assistant", "timestamp": "2026-11-29T12:00:00Z",
                                "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}) + "\n")
        os.utime(log, (self.now() / 1000,) * 2)  # written at the run's time (shepherdr-task reads a log's file time)
        for name in sorted(os.listdir(self.store)):
            path = os.path.join(self.store, name)
            if not name.endswith(".json") or name.startswith("."):
                continue
            with open(path) as f:
                d = json.load(f)
            for t in d.get("tasks", []) if isinstance(d, dict) else []:
                if t.get("title") == TITLE and t.get("agents"):
                    t["agents"][-1]["log"] = log
                    with open(path + ".flow", "w") as f:
                        json.dump(d, f)
                    os.replace(path + ".flow", path)
                    return

    def edit_task(self, change):
        """Its task changed by change(t), the task list rewritten whole (as age() does)."""
        for name in sorted(os.listdir(self.store)):
            path = os.path.join(self.store, name)
            if not name.endswith(".json") or name.startswith("."):
                continue
            with open(path) as f:
                d = json.load(f)
            for t in d.get("tasks", []) if isinstance(d, dict) else []:
                if t.get("title") == TITLE:
                    change(t)
                    with open(path + ".flow", "w") as f:
                        json.dump(d, f)
                    os.replace(path + ".flow", path)
                    return

    def wrote_to_worker(self, text):
        """Someone (its Assistant) wrote to the worker now: a message row in its session log, kept as its agent's log.
        Now is the run's time, to the millisecond as Claude Code writes it, and the log's file time with it (#585: a
        second ahead, or a real-time file, read as a message after the next step's)."""
        log = os.path.join(self.root, "worker-session.jsonl")
        ms = self.now()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ms / 1000)) + f".{ms % 1000:03d}Z"
        with open(log, "a") as f:
            f.write(json.dumps({"type": "user", "timestamp": stamp, "message": {"role": "user", "content": text}}) + "\n")
        os.utime(log, (ms / 1000, ms / 1000))
        self.edit_task(lambda t: t["agents"][-1].update(log=log))

    def edit_list(self, change):
        """The repo's task list changed by change(d), rewritten whole (as age() does)."""
        for name in sorted(os.listdir(self.store)):
            path = os.path.join(self.store, name)
            if name.endswith(".json") and not name.startswith("."):
                with open(path) as f:
                    d = json.load(f)
                if isinstance(d, dict) and d.get("automations"):
                    change(d)
                    with open(path + ".flow", "w") as f:
                        json.dump(d, f)
                    os.replace(path + ".flow", path)
                    return

    def schedule_record(self):
        """The schedule as kept: what waits for its check again, its last run, and the runs it started."""
        for name in sorted(os.listdir(self.store)):
            if name.endswith(".json") and not name.startswith("."):
                with open(os.path.join(self.store, name)) as f:
                    d = json.load(f)
                for a in d.get("automations") or [] if isinstance(d, dict) else []:
                    last = (a.get("runs") or [{}])[-1]
                    return {"retry": [w[0] for w in (a.get("retry") or {}).get("whys") or []],
                            "last": {k: last.get(k) for k in ("why", "nothing", "check_failed") if k in last},
                            "started": [t.get("prompt") for t in self.tasks() if t.get("title") == "Install"]}
        return {}

    def reviewer(self, screen):
        """The worker's Codex reviewer on the fake core (a child, labelled as shepherdr-task starts one), its turn ended and
        this its screen: made on the first call, its screen changed after."""
        with open(os.path.join(self.hcdir, "state.json.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with open(os.path.join(self.hcdir, "state.json")) as f:
                s = json.load(f)
            worker = s["terminals"][self.worker()]
            t = s["terminals"].setdefault("r1", {
                "address": "r1", "name": REVIEWER, "state": "live", "status": {"state": "idle", "app": "codex"}, "turn": 1,
                "status_ms": 0, "created_ms": 0, "cols": 80, "rows": 24, "cwd": worker.get("cwd", ""), "argv": ["codex"],
                "agent": "codex", "parent": worker["address"],
                "labels": {self.label("role"): "reviewer", self.label("task"): worker["labels"].get(self.label("task"), ""),
                           self.label("agent"): "codex"}})
            t["screen"] = screen
            with open(os.path.join(self.hcdir, "state.json.tmp"), "w") as f:
                json.dump(s, f, indent=1, sort_keys=True)
            os.replace(os.path.join(self.hcdir, "state.json.tmp"), os.path.join(self.hcdir, "state.json"))

    def touched(self):
        """Every call that named the reviewer other than a look (get, read, wait, ls; the link's own terminal.get and
        .list): a key, a send, an interrupt or a kill would show, from shepherdr-task's CLI or the service's link."""
        calls = whole.rows(os.path.join(self.hcdir, "calls.jsonl"))
        looks =("get", "read", "wait", "ls", "connect", "connect-done", "terminal.get", "terminal.list", "terminal.read", "events.subscribe", "hello",
                 "rpc.discover", "machine.list", "machine.exec", "server.status", "doc.get", "doc.set")
        names = lambda c: any(x in ("r1", REVIEWER) for x in re.findall(r'[\w.-]+', json.dumps(c[1:])))  # noqa: E731
        return [c for c in calls if isinstance(c, list) and c and (c[1] if c[0] == "connect" and len(c) > 1 else c[0]) not in looks and names(c)]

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
            lines = whole.rows(os.path.join(self.hcdir, "sends.jsonl"))
        except OSError:
            lines = []
        new, self.sent = lines[self.sent:], len(lines)
        self.raw += [{"to": x["to"], "text": _today(x["text"])} for x in new if "text" in x]  # main before 3.2.27: in today's names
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

    def queue_state(self):
        """#576: the task's queue fields as its list keeps them, the pull requests in the fake GitHub's merge queue, and
        GitHub's calls that change a queue or a description, in order (merge, dequeue, no-auto, body)."""
        calls = whole.rows(os.path.join(self.hcdir, "gh-calls.jsonl"))
        with open(os.path.join(self.hcdir, "gh.json")) as f:
            prs = json.load(f)["prs"]
        what = lambda c: ("merge" if c[:2] == ["pr", "merge"] else "body" if c[:2] == ["pr", "edit"] and "--body" in c  # noqa: E731
                          else "dequeue" if any("dequeuePullRequest" in x for x in c)
                          else "no-auto" if any("disablePullRequestAutoMerge" in x for x in c) else None)
        t = self.task()
        owed = t.get("dequeue_owed")
        return {"state": t.get("state"), "owed": sorted(owed) if isinstance(owed, dict) else owed,
                "merge_queued": bool(t.get("merge_queued")), "auto_merge": t.get("auto_merge"),
                "pushed": (t.get("pushed") or {}).get("sha"),
                "prs": [{"number": p["number"], "state": p["state"], "queued": bool(p.get("queued")), "sha": p["sha"],
                         "body": p["body"]} for p in prs],
                "calls": [w for w in map(what, calls) if w]}

    # ---- the service's snapshot ----------------------------------------------------------------------------------

    def look(self, quiet=False):
        p = subprocess.run(["bun", os.path.join(FLOW, "snapshot.ts"), str(self.port), os.path.join(self.data, "token"),
                            str(SLOW_LIMIT)], capture_output=True, text=True, timeout=SLOW_LIMIT + 30, env=self.env())
        # bdb2c39efe: a line without its end was cut off (snapshot.ts exits only once it is out): never half a snapshot
        if p.returncode != 0 or not p.stdout.endswith("\n"):
            if quiet:
                return None
            raise AssertionError(f"no snapshot{' (cut off)' if p.returncode == 0 else ''}: {p.stderr}\n{self.service_log()}")
        return json.loads(p.stdout)

    def reads(self):
        """The service's reads through the fake core: how many began, how many came back, how many reads of the task lists
        began, and how each that came back ended, in order (the core answers one at a time: the n-th that began is the
        n-th that ended, and it runs a read as it logs its start: one that began after a step read what the step wrote).
        A last line still being written isn't counted until it is whole (the next pass)."""
        begun, done, lists_begun, lists = 0, 0, 0, []
        try:
            got = whole.lines(os.path.join(self.hcdir, "calls.jsonl"))
        except OSError:
            got = []
        for line in got:
            if line.startswith('["connect", "machine.exec"'):
                begun += 1
                lists_begun += bool(json.loads(line)[2].get("lists"))
            elif line.startswith('["connect-done", "machine.exec"'):
                done += 1
                end = json.loads(line)[2]
                if end.get("lists"):
                    lists.append(end)
        return begun, done, lists_begun, lists

    @staticmethod
    def read_failed(read):
        """Why a read of the task lists didn't give the service its lists, or None: it failed, or came back after the
        service had stopped waiting. Its seconds count from when the service sent it, as the service's limit does (#665:
        from when the core began it, one queued behind a slow call passed); the core hears it a moment after the
        service's timer starts, so one within half a second of the limit may have been given up on too."""
        if "error" in read:
            return read["error"]
        if read.get("code") != 0:
            return f"it exited {read.get('code')}"
        if read["s"] >= read["limit"] - 0.5:
            queued = f" ({read['queued']} s of it behind other calls)" if read.get("queued") else ""
            return (f"it came back after {read['s']} s{queued}, "
                    f"{'past' if read['s'] >= read['limit'] else 'too near'} the service's {read['limit']} s")
        return None

    def fresh(self):
        """A snapshot the service built from a whole read of the task lists that began after this step (#585). A page
        opening (the first after none) starts one: the page stays open (snapshot.ts follow) until a read of the lists
        that began since has come back whole and nothing else is out. Then it probes: once the probe is answered the
        service has taken that read's answer (its link answers in order), and any read it started from there has begun
        (the fake core logged it). A new one is waited for the same way; with none, the page takes the snapshot. A read
        that failed, or hasn't come back within READ_LIMIT, fails the run at this step: before, the snapshot from before
        the step was read as this step's. A real core's reads can't be seen: a pause stands in.
        With the snapshot, whether it is current (#665): that last read found nothing the service didn't hold (the fake
        core's "news"), so the service had applied every read before it, and the store hasn't changed since. A read
        with news may have been given up on after the core answered it (its time counts from the service's send, which
        the core sees only when the request reaches it), so its snapshot proves nothing until a later read finds none."""
        if REAL_CORE:
            self.look()
            time.sleep(1.5)
            return self.look(), True
        since = self.reads()[2]  # the reads of the lists begun so far: before this step's look, some from before the step
        page = subprocess.Popen(["bun", os.path.join(FLOW, "snapshot.ts"), str(self.port), os.path.join(self.data, "token"),
                                 str(SLOW_LIMIT), "follow"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=self.env())
        def tell(line):
            try:
                page.stdin.write(line + "\n")
                page.stdin.flush()
            except BrokenPipeError:  # it ended: say why, not where the pipe broke
                page.wait()
                raise AssertionError(f"{self.name}, at its {self.at} step: the look ended (exit {page.returncode}): "
                                     f"{page.stderr.read()}\n{self.service_log()}") from None
        try:
            self.line(page)  # it joined: its read is asked for
            until = time.time() + READ_LIMIT
            while True:
                begun, done, _, lists = self.reads()
                if len(lists) > since and begun == done:
                    why = self.read_failed(lists[-1])
                    if why:
                        raise AssertionError(f"{self.name}, at its {self.at} step: the service's read of the task lists "
                                             f"failed: {why}\n{self.service_log()}")
                    tell("probe")
                    self.line(page)
                    if self.reads()[2] == len(lists):  # no read of the lists began since that answer was taken
                        tell("take")
                        return json.loads(self.line(page)), lists[-1].get("news") is False
                    continue
                if time.time() >= until:
                    raise AssertionError(f"{self.name}, at its {self.at} step: the service's read of the task lists hadn't "
                                         f"come back after {READ_LIMIT} s (began, came back: {(begun, done)}; reads of "
                                         f"the lists since the step: {lists[since:]})")
                time.sleep(0.05)
        finally:
            if page.poll() is None:
                page.kill()
            page.wait()
            for f in (page.stdin, page.stdout, page.stderr):
                f.close()

    def line(self, page):
        """The next line a following snapshot.ts prints (its own limit is SLOW_LIMIT)."""
        ready, _, _ = select.select([page.stdout], [], [], SLOW_LIMIT + 30)
        out = page.stdout.readline() if ready else ""
        if not out.endswith("\n"):  # none, or cut off (bdb2c39efe)
            page.kill()
            raise AssertionError(f"{self.name}, at its {self.at} step: no snapshot{' (cut off)' if out else ''}: "
                                 f"{page.stderr.read()}\n{self.service_log()}")
        return out

    def settled(self, step):
        """The snapshot once the service has read this step (its task row in the section the step leads to, its
        status words in), or the last one after 15 s and three whole reads: what was shown, never waited on forever.
        FLOW_SLOW=<s> starts each read that much later, as a slow runner does (#585): the run's clock stands still
        meanwhile, so it reads the same. Only a current snapshot counts (#665, fresh): the step's own read usually has
        news, so the look after it shows the service applied it; with none current by the end, the step fails, as the
        row from before the step could stand in for its own."""
        time.sleep(SLOW)
        until, snap, reads, current = time.time() + 15, None, 0, False
        while reads < 3 or time.time() < until:
            (snap, current), reads = self.fresh(), reads + 1
            rows = [t for t in snap.get("tasks") or [] if t.get("name") == TITLE]
            want, says = (self.READS.get(self.name) or {}).get(step) or (self.WANT.get(step), self.SAYS.get(step, ""))
            if current and rows and rows[0].get("state") == (want or rows[0].get("state")) and says in json.dumps(rows[0]):
                break
            time.sleep(0.3)
        if not current:
            raise AssertionError(f"{self.name}, at its {self.at} step: the service never showed it had applied its read of "
                                 f"the task lists: in {reads} looks, each last read found lists it didn't hold "
                                 f"({self.reads()[3][-3:]})\n{self.service_log()}")
        return project(snap or {})


def project(snap):
    """What the comparison reads of a snapshot: its actions, the task rows (the facts a page shows) and its alerts."""
    keep = ("id", "name", "state", "status", "needs", "line", "sub", "why", "pr", "summary", "review")
    tasks = [{k: t.get(k) for k in keep if k in t} for t in snap.get("tasks") or []]
    return {"actions": snap.get("attention") or [], "tasks": tasks,
            "alerts": {"agents": snap.get("alerts") or [], "inbox": [{k: v for k, v in a.items() if k not in ("at", "read")} for a in snap.get("inbox") or []]}}


PKG_BIN = os.path.join(ROOT, "mods", "tasks", "bin")   # this tree's shepherdr_task (_today)


def _today(s):
    """Words in Shepherdr's names since 3.2.27: its tools, tags, labels, variables (rename.modern) and the templates'
    own name for it (templates.our_name). A no-op on words that already say them."""
    if PKG_BIN not in sys.path:
        sys.path.insert(0, PKG_BIN)
    from shepherdr_task import rename, templates
    return templates.our_name(rename.modern(s, code=True))


def normal(value, flow):
    """A transcript with what differs between any two runs taken out: their scratch folders, trees, ports, times
    and commit ids."""
    marks = []
    for path, mark in ((flow.root, "<run>"), (os.path.realpath(flow.root), "<run>"), (flow.tree, "<tree>"),
                       (os.environ["HOME"], "<home>"), (flow.session, "<session>")):
        marks.append((path, mark))
        # a folder as a task list's slug names it (var-tmp-...-flowshop-1)
        marks.append((re.sub(r"[^A-Za-z0-9._-]+", "-", path.strip("/")).strip("-"), mark.replace(">", "-slug>")))
    marks.sort(key=lambda m: -len(m[0]))
    port = re.compile(r"(?<![0-9A-Za-z])" + re.escape(str(flow.port)) + r"(?![0-9A-Za-z])")

    def words(s):
        for path, mark in marks:
            s = s.replace(path, mark)
        # 3.2.27 renamed Shepherdr's own herdr- names (rename.py): main from before it says the same in the older ones
        s = _today(s)
        s = re.sub(r"\b[0-9a-f]{7,40}\b", "<sha>", s)
        # the port last, and only as a whole token: a commit id (or a time) that holds its digits is already gone, and
        # one that is still there never has them cut out of it (dmalis/shepherdr#868)
        s = port.sub("<port>", s)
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


def pkg_dir(tree):
    """shepherdr-task's package folder in a tree: shepherdr_task, or a tree's from before 3.2.27 (rename.py)."""
    new = os.path.join(tree, "mods", "tasks", "bin", "shepherdr_task")
    old = os.path.join(tree, "mods", "tasks", "bin", "herdr_task")  # old name on purpose: main before 3.2.27
    return old if not os.path.isdir(new) and os.path.isdir(old) else new


def broken(into, module="launch.py", was='rel = ["--parent", parent, "--outlive-parent"] if parent else ["--no-parent"]',
           now='rel = ["--no-parent"]', how="starts a worker another way"):
    """This tree with one break (by default: shepherdr-task starts a worker with no parent). Everything else is this
    tree's own, linked; only shepherdr-task's folder is a copy."""
    os.makedirs(into)
    for name in os.listdir(ROOT):
        if name not in (".git", "mods"):
            os.symlink(os.path.join(ROOT, name), os.path.join(into, name))
    shutil.copytree(os.path.join(ROOT, "mods"), os.path.join(into, "mods"), ignore=shutil.ignore_patterns("__pycache__"))
    path = os.path.join(into, "mods", "tasks", "bin", "shepherdr_task", module)
    with open(path) as f:
        s = f.read()
    if was not in s:
        raise AssertionError(f"the flow check's break no longer applies: shepherdr_task/{module} {how}; "
                             "update broken() or its caller in test/test_flow.py")
    with open(path, "w") as f:
        f.write(s.replace(was, now))
    return into


def dropping(into):
    """This tree with feedback b0a66147cb back: a failed check in a row drops what it was asked about."""
    return broken(into, "schedule_gate.py", "\n                keep_for_retry(a, whys, first)\n", "\n                pass  # the flow check's break: dropped\n",
                  "keeps a failed check's reasons another way")


NEEDS = [x for x in ("bun", "git") + (("hc",) if REAL_CORE else ()) if not shutil.which(x)]

# Stalls 2d (docs/specs/typed-asks.md): each slice's own failure case, a run of its own (name: steps, Settings › Tasks)
CASES = {
    # the worker asks typed, its Assistant hears the wait's id and answers it by that id, the worker gets the answer
    "typed": (("add", "start", "round", "ask", "quiet", "told-waiting", "answer", "after"), None),
    # finding 7ba1845af7: a worker rests without ready, Shepherdr infers a reply wait and tells the Assistant. Main:
    # the Assistant's no-reply closes nothing, so at its Late after time (now) it is late, still Shepherdr's (#883).
    "old-incident": (("add", "start", "round", "quiet", "told-waiting", "after"), {"ask_after": 0}),
    # the branch: the Assistant settles that exact wait by its id, typed, and it stays Shepherdr's, quiet
    "incident": (("add", "start", "round", "quiet", "told-waiting", "settle", "after"), {"ask_after": 0}),
    # Stalls 4b: a worker rests without ready on a plain statement. Before 4b: Shepherdr's until its hand-up time (Ask
    # me after: now), then the person's; since: its Assistant is told the same, and it stays Shepherdr's, quiet
    "old-statement": (("add", "start", "round", "said", "told-waiting", "after"), {"ask_after": 0}),
    "statement": (("add", "start", "round", "said", "told-waiting", "after"), {"ask_after": 0}),
    # feedback 5e26511521: the worker asks typed while a conflict it is on stands and its Assistant is in a long turn,
    # the conflict is shown, the Assistant comes back, hands the conflict over and the worker rests again. Main: the
    # ask's held line is dropped once the conflict's wait takes its place, the message about the conflict ends it and
    # the answer is refused; the branch: told beside the conflict, back under its id, answered by it
    "old-hidden-ask": (("add", "start", "round", "ask", "conflict-on-it", "told-on-it", "conflict-shown", "assistant-free",
                        "handed-conflict", "conflict-fixed", "back-at-rest", "told-back", "answer-ask", "after"), None),
    "hidden-ask": (("add", "start", "round", "ask", "conflict-on-it", "told-on-it", "conflict-shown", "assistant-free",
                    "handed-conflict", "conflict-fixed", "back-at-rest", "told-back", "answer-ask", "after"), None),
    # A1: safe push. Each failure on main ("old-…"), then this branch on the same repo through ready, the tick, an
    # immediate merge and Accept. #352: a fork's clone (origin the person's fork, upstream its parent)
    "old-fork": (("add", "start", "round", "reviewed", "ready"), None, "fork"),
    "fork": (("add", "start", "round", "reviewed", "ready", "checks", "accept"), None, "fork"),
    "fork-auto": (("add", "start", "round", "reviewed", "ready"), {"merge": "auto"}, "fork"),
    # #260: the person's main holds a commit of theirs GitHub doesn't have
    "old-unpushed": (("add", "start", "round", "reviewed", "ready", "checks", "accept"), None, "unpushed"),
    "unpushed": (("add", "start", "round", "reviewed", "ready", "rebase", "ready-again", "checks", "accept"), None, "unpushed"),
    "unpushed-auto": (("add", "start", "round", "reviewed", "ready", "rebase", "ready-again"), {"merge": "auto"}, "unpushed"),
    "unpushed-tick": (("add", "start", "round", "reviewed", "ready", "rebase", "ready-again", "checks"), {"merge": "checks"}, "unpushed"),
    # #385: GitHub says the repo is archived and refuses its pushes
    "old-archived": (("add", "start", "round", "reviewed", "ready"), None, "archived"),
    "archived": (("add", "start", "round", "reviewed", "ready", "accept"), None, "archived"),
    # dmalis/shepherdr#4, #255: Herdr starts the reviewer and records its own words on the commit it read: blocked
    # before its first turn is no round, its must-fix verdict stands against the worker's "No findings", ready refuses
    # that commit, and the fix (a new head) gets its own round before ready takes it
    "records": (("add", "start", "round", "review-start", "review-blocked", "review-done", "ready-refused", "review-fix",
                 "review-fixed", "ready"), {"review_records": True, "review_rounds": 2}),
    # dmalis/shepherdr#266: its reviewer marks the change risky: with Merge on its own, ready opens the pull request
    # and the task waits for the person's Accept instead of merging (before: merged at ready)
    "risk": (("add", "start", "round", "review-start", "review-risky", "ready"),
             {"review_records": True, "review_rounds": 1, "merge": "auto"}),
    # round 1's findings: "Risky change: no idea…" read as a no merged on its own; a final check with no verdict line
    # passed ready; a dispute once the rounds were used spent the final check on the same must-fix commit
    "risk-undecided": (("add", "start", "round", "review-start", "review-undecided", "ready"),
                       {"review_records": True, "review_rounds": 1, "merge": "auto"}),
    "final-unsaid": (("add", "start", "round", "review-start", "review-done", "review-fix", "review-final-unsaid",
                      "ready-refused"), {"review_records": True, "review_rounds": 1, "final_check": True}),
    "final-dispute": (("add", "start", "round", "review-start", "review-done", "review-dispute"),
                      {"review_records": True, "review_rounds": 1, "final_check": True}),
    # dmalis/shepherdr#5, #558: Final check on, its one round used on a must-fix: the fix gets a final check. Its
    # must-fix no longer waits: the worker's next reviewed has its fix checked once more (before, "old-final-again":
    # the task waited for a round added by hand, and that reviewed was refused). Clear, it merges on its own; a
    # must-fix there too, the task waits once, the findings in its wait
    "final-again": (("add", "start", "round", "review-start", "review-done", "review-fix", "review-final-found",
                     "ready-refused", "review-fix-again", "review-final-clear", "ready"),
                    {"review_records": True, "review_rounds": 1, "final_check": True, "merge": "auto"}),
    "final-bound": (("add", "start", "round", "review-start", "review-done", "review-fix", "review-final-found",
                     "review-fix-again", "review-final-again", "ready-refused", "quiet", "told-waiting"),
                    {"review_records": True, "review_rounds": 1, "final_check": True}),
}
# dmalis/shepherdr#730: the cases of the old path (Final check, the risk line), run as a task briefed before it
OLD_PATH = ("risk", "risk-undecided", "final-unsaid", "final-dispute", "final-again", "old-final-again", "final-bound",
            "issue-risky-by-hand", "follow-up-refused")
# main up to the fix of the first final check's must-fix: there it stopped
CASES["old-final-again"] = (CASES["final-again"][0][:9], CASES["final-again"][1])
# feedback b0a66147cb: Accept's merge sets off a schedule whose check is down. Before, the merge was dropped; now it is
# kept, checked again, and a run names it once the check works (dropping() puts the old code back to compare)
DROPPED = ("add", "start", "round", "reviewed", "ready", "checks", "schedule", "looked", "accept", "scheduled", "fixed", "scheduled-again")
CASES.update({"kept-merge": (DROPPED, None), "dropped-merge": (DROPPED, None)})
# the cases' runs and the tree each runs on: this branch's, or main's ("old-…")
SAFE_PUSH = ("old-fork", "fork", "fork-auto", "old-unpushed", "unpushed", "unpushed-auto", "unpushed-tick", "old-archived", "archived")
# A3: one merge guard. #327: an optional check red at the head, through an immediate merge (Merge on its own), the tick
# (Merge once checks pass) and Accept; one that runs, never red, merges as before. e84d70ba69: ready --pr-body's edit
# starts a red required check again. Each failure on main ("old-…"), then this branch
REVIEWED = ("add", "start", "round", "reviewed")
CASES.update({
    "old-red-auto": (REVIEWED + ("ready",), {"merge": "auto"}, "red-optional"),
    "red-auto": (REVIEWED + ("ready",), {"merge": "auto"}, "red-optional"),
    "old-red-tick": (REVIEWED + ("ready", "checks"), {"merge": "checks"}, "red-optional"),
    "red-tick": (REVIEWED + ("ready", "checks"), {"merge": "checks"}, "red-optional"),
    "old-red-accept": (REVIEWED + ("ready", "checks", "accept"), None, "red-optional"),
    "red-accept": (REVIEWED + ("ready", "checks", "accept"), None, "red-optional"),
    "running-auto": (REVIEWED + ("ready",), {"merge": "auto"}, "running-optional"),
    "old-edit": (REVIEWED + ("pr-by-hand", "ready-body", "rerun-passes", "checks"), {"merge": "auto"}, "edit"),
    "edit": (REVIEWED + ("pr-by-hand", "ready-body", "rerun-passes", "checks"), {"merge": "auto"}, "edit"),
})
MERGE_GUARD = ("old-red-auto", "red-auto", "old-red-tick", "red-tick", "old-red-accept", "red-accept", "running-auto", "old-edit", "edit")
# dmalis/shepherdr#533: main moves twice while the worker is mid-turn, the second move leaving the collision as it was.
# Main typed the same heads-up twice, mid-turn; this branch says it once, at the worker's turn end
MOVED = ("add", "start", "round", "collide", "collide-again", "rests", "rests-again")
CASES.update({"old-moved": (MOVED, None), "moved": (MOVED, None)})
# A4 (#298, #347): a brief whose Issues line names #12, through an immediate merge (Merge on its own), the tick (Merge
# once checks pass) and Accept: its pull request says Part of #12 and merges. Feedback a76d11cd87: a repo that requires
# it refuses a pull request naming no issue, nothing pushed, then ready --issue 7 opens it and Accept merges. #326: Delete
# keeps a branch whose commit is nowhere else (main, before it, deleted both: "old-delete")
CASES.update({
    "issue-auto": (REVIEWED + ("ready",), {"merge": "auto"}, "issue"),
    "issue-tick": (REVIEWED + ("ready", "checks"), {"merge": "checks"}, "issue"),
    "issue-accept": (REVIEWED + ("ready", "checks", "accept"), None, "issue"),
    "issue-required": (REVIEWED + ("ready-refused", "ready-issue", "checks", "accept"), {"issue_required": True}),
    # The issue link's failures (review findings, final check, rounds 2-4), on the Assistant's simpler rule: ready adds the
    # lines and reads them back, or fails (the task stays Working, nothing of Herdr's queued); Herdr's own merges read
    # them first. Each ends unmerged.
    # its pull request opened naming none; ready --issue 7 can't edit its description (GitHub down): ready fails, Accept is
    # refused, the tick merges nothing; ready again once GitHub takes edits adds it (it waits for the person's Accept)
    "issue-edit-fails": (REVIEWED + ("ready", "edit-down", "ready-issue", "accept", "edit-up", "checks", "ready-issue-again"), None),
    # final check: GitHub's request limit on ready's first read of its open pull request; and an agent's own --pr-body
    # naming #7 whose edit GitHub refused: ready fails, nothing merges it unlinked
    "issue-limited": (REVIEWED + ("ready", "limit-down", "ready-issue", "limit-up", "checks"), {"merge": "checks"}),
    "issue-body-fails": (REVIEWED + ("ready", "edit-down", "ready-body-link", "accept", "edit-up", "checks"), None),
    # the merge queue: queued at ready; ready --issue 7 under a request limit fails; the queue drops it (a timeout): the
    # tick queues nothing again for a task its failed ready left Working
    "issue-queue": (REVIEWED + ("queue-on", "ready", "limit-down", "ready-issue", "limit-up", "edit-down", "queue-drop", "checks",
                                "edit-up", "tick-again", "look-task"), {"merge": "auto"}),
    # round 2: queued at ready, ready --issue 7 at the same commit can't edit: ready takes it out of GitHub's queue, which
    # merges nothing; nothing puts it back
    "issue-queued-edit": (REVIEWED + ("queue-on", "ready", "edit-down", "ready-issue", "queue-merges", "edit-up", "tick-again",
                                      "look-task"), {"merge": "auto"}),
    # round 2: ready --issue 7 failed (dmalis/shepherdr#635: nothing of it kept), then the repo requires an issue and ready
    # --issue "" is refused; the same ready --issue 7 again adds it
    "issue-unlink-refused": (REVIEWED + ("ready", "edit-down", "ready-issue", "require-on", "ready-unlink", "accept", "edit-up",
                                         "checks", "ready-issue-again"), None),
    # round 3: queued on GitHub by hand (Herdr not told) after ready --issue 7 failed: Herdr's tick and Accept never merge
    # or queue it (a merge made outside Herdr is outside it, as for any Working task)
    "issue-queued-by-hand": (REVIEWED + ("ready", "edit-down", "ready-issue", "queue-by-hand", "accept", "tick-again", "edit-up",
                                         "tick-again-2", "look-task"), None),
    # round 3: Accept queued it (Ask), then ready --issue 7 couldn't edit: out of the queue, Accept's merge not carried on
    "issue-accepted-queue": (REVIEWED + ("ready", "queue-on", "accept", "edit-down", "ready-issue", "queue-merges", "edit-up",
                                         "tick-again", "queue-merges-again"), None),
    # round 4: ready --issue 7 failed, then its agent pushes a new commit itself and queues it: as above, Herdr never merges it
    "issue-pushed-by-hand": (REVIEWED + ("ready", "edit-down", "ready-issue", "push-by-hand", "queue-by-hand", "tick-again",
                                         "edit-up", "tick-again-2", "look-task"), None),
    # round 4: Accept queued it, a reviewed new commit, then ready --issue 7 pushes it (out of the queue) while edits fail:
    # no dequeue record carried on, nothing queues it again
    "issue-accepted-new-head": (REVIEWED + ("ready", "queue-on", "accept", "commit-reviewed", "edit-down", "ready-issue",
                                            "queue-merges", "edit-up", "tick-again", "queue-merges-again"), None),
    # round 4: its reviewer said risky; its agent opened and queued the pull request itself, and ready --issue 7's edit
    # failed: out of the queue, never made a merge of Herdr's; ready again once edits work keeps the risk hold
    "issue-risky-by-hand": (("add", "start", "round", "review-start", "review-risky", "pr-by-hand", "queue-by-hand",
                             "edit-down", "ready-issue", "queue-merges", "edit-up", "tick-again", "ready-issue-again",
                             "queue-merges-again"), {"review_records": True, "review_rounds": 1, "merge": "auto"}),
    # round 5: Merge on its own queued it; ready --issue 7 under GitHub's request limit couldn't even look at the queue:
    # once the limit resets the tick takes it out (the dequeue it owed), so the queue merges nothing unlinked
    "issue-limited-queued": (REVIEWED + ("queue-on", "ready", "limit-down", "ready-issue", "limit-up", "tick-again",
                                         "queue-merges"), {"merge": "auto"}),
    # round 5, the repo requires an issue: the agent's --pr-body was the only Part of #7 and its edit failed; a plain
    # --pr-body after it is refused and must keep #7, so `shepherdr-task merge` waits
    "issue-required-body": (REVIEWED + ("pr-by-hand", "edit-down", "ready-body-link", "ready-body-plain", "edit-up",
                                        "merge-cmd"), {"issue_required": True}),
    # round 5: the repo comes to require an issue; its only link was put on GitHub by hand, so ready passes; taken out
    # after ready, Accept waits
    "issue-required-by-hand": (REVIEWED + ("ready", "require-on", "body-link-by-hand", "ready-again",
                                           "body-unlink-by-hand", "accept"), None),
    # round 5: accepted into the merge queue, its link then taken out by hand and the queue drops it (a timeout): the
    # requeue waits for the link, never a failure; put back, the tick queues it again (the Accept kept) and it merges
    "issue-queue-timeout": (REVIEWED + ("ready", "queue-on", "accept", "body-unlink-by-hand", "queue-drop", "checks",
                                        "look-task", "body-link-by-hand", "tick-again", "queue-merges"), None, "issue"),
    # round 5 (#326): a commit after ready, then its pull request closed on GitHub: Accept closes the task unmerged and
    # keeps the worktree and branch that alone hold that commit
    "closed-accept": (REVIEWED + ("ready", "commit-reviewed", "close-by-hand", "accept-closed"), None),
    # final check (#326): a rebase paused at edit with a commit on its detached HEAD, then Accept on the closed pull
    # request: the worktree stays
    "closed-rebase": (REVIEWED + ("ready", "close-by-hand", "rebase-edit", "accept-closed"), None),
    # final check: the repo requires an issue, ready refused one naming none; `shepherdr-task merge` must not merge it
    "issue-required-merge": (REVIEWED + ("pr-by-hand", "ready-refused", "merge-cmd"), {"issue_required": True}),
    "old-delete": (REVIEWED + ("rm",), None),
    "delete": (REVIEWED + ("rm",), None),
})
ISSUE_LINK = ("issue-auto", "issue-tick", "issue-accept", "issue-required", "issue-edit-fails", "issue-limited", "issue-body-fails", "issue-queue",
              "issue-queued-edit", "issue-unlink-refused", "issue-queued-by-hand", "issue-accepted-queue", "issue-pushed-by-hand",
              "issue-accepted-new-head", "issue-risky-by-hand", "issue-limited-queued", "issue-required-body",
              "issue-required-by-hand", "issue-queue-timeout", "closed-accept", "closed-rebase", "issue-required-merge",
              "old-delete",
              "delete")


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
        kept = NotRun if CHOSEN else dict
        cls.runs, cls.logs, cls.raw, cls.records, errors = kept(), kept(), kept(), kept(), {}
        # dmalis/shepherdr#488: a torn sync record in the (throwaway) home, read by the branch's stall view only
        os.makedirs(os.path.dirname(SYNC_STATE), exist_ok=True)
        with open(SYNC_STATE, "w") as f:
            f.write(TORN)

        def one(name, tree):
            flows, cleanup = [], []

            def attempt():
                f = None
                try:
                    steps, tasks, *world = CASES.get(name, (("add", "start") if name == "break" else None, None))
                    f = Flow(tree, name, steps, tasks, *world)
                    flows.append(f)
                    cls.runs[name] = normal(f.run(), f)
                    cls.raw[name], cls.records[name] = f.raw, f.records
                finally:
                    if f:
                        cls.logs[name] = f.service_log()
                        try:
                            f.close()
                        except BaseException as e:  # noqa: BLE001: a clean-up that failed fails the check too (#530)
                            cleanup.append(e)

            def say(e):  # a timeout is run again once, and said, so the log shows how often it happens (#1185)
                if cleanup:  # not after a clean-up that failed: that run's folders and processes may be left
                    raise AssertionError(f"the {name} run timed out ({e}) and its clean-up failed: {cleanup[-1]}") from cleanup[-1]
                print(f"flow check: the {name} run timed out at its {flows[-1].at if flows else 'first'} step ({e}); running it once more\n"
                      f"  its output so far: {(e.stdout or b'')[-400:]!r} {(e.stderr or b'')[-400:]!r}", file=sys.stderr, flush=True)
            try:
                once_more_on_timeout(attempt, say, lambda: [(x["step"], x["code"]) for x in flows[-1].out] if flows else [])
            except BaseException as e:  # noqa: BLE001: said below, with the service's log
                errors[name] = (flows[-1].at if flows else None, e)
            if cleanup:
                errors.setdefault(name, ("clean-up", cleanup[-1]))
        runs = [("branch", ROOT), ("main", main)]
        if not REAL_CORE:
            # the failure it protects: this tree with a worker that no longer reports to its Assistant
            runs.append(("break", broken(os.path.join(cls.dir, "break"))))
            # Stalls 2d's cases (CASES): the typed ask and answer on this branch, the stale-wait incident on both
            runs += [("typed", ROOT), ("incident", ROOT), ("old-incident", main), ("records", ROOT)]
            # #883: main from before it hands a wait to the person at its deadline (once merged, main is this)
            with open(os.path.join(main, "web", "shared", "needs-words.ts")) as f:
                cls.before_883 = "NOT_RUNNING" not in f.read()
            # Stalls 4b's case on this tree, and on main while main is from before it (once merged, main is this)
            with open(os.path.join(pkg_dir(main), "wait_record.py")) as f:
                cls.before_4b = "def statement(" not in f.read()
            runs += [("statement", ROOT)] + ([("old-statement", main)] if cls.before_4b else [])
            # feedback 5e26511521's case on this tree, and on main while main is from before it
            with open(os.path.join(pkg_dir(main), "wait_record.py")) as f:
                cls.before_hidden = "def hide(" not in f.read()
            runs += [("hidden-ask", ROOT)] + ([("old-hidden-ask", main)] if cls.before_hidden else [])
            runs += [(n, ROOT) for n in ("risk", "risk-undecided", "final-unsaid", "final-dispute")]   # #266, #5
            # #558: the second final check on this tree, and the stall it fixes on main while main is from before it
            cls.before_558 = not os.path.exists(os.path.join(pkg_dir(main), "review_decide.py"))
            runs += [("final-again", ROOT), ("final-bound", ROOT)] + ([("old-final-again", main)] if cls.before_558 else [])
            # feedback b0a66147cb: this tree, and this tree with the merge dropped again (main has the fix once merged)
            runs += [("kept-merge", ROOT), ("dropped-merge", dropping(os.path.join(cls.dir, "dropped")))]
            # A1's cases on this tree, and each failure on main while main is from before it (once merged, main is this)
            with open(os.path.join(pkg_dir(main), "github.py")) as f:
                cls.before_a1 = "def unpublished(" not in f.read()
            runs += [(name, main if name.startswith("old-") else ROOT) for name in SAFE_PUSH
                     if cls.before_a1 or not name.startswith("old-")]
            # A3's cases on this tree, and each failure on main while main is from before it
            cls.before_a3 = not os.path.exists(os.path.join(pkg_dir(main), "merge_guard.py"))
            runs += [(name, main if name.startswith("old-") else ROOT) for name in MERGE_GUARD
                     if cls.before_a3 or not name.startswith("old-")]
            # #533's case on this tree, and on main while main is from before it
            cls.before_533 = not os.path.exists(os.path.join(pkg_dir(main), "heads_up.py"))
            runs += [("moved", ROOT)] + ([("old-moved", main)] if cls.before_533 else [])
            # A4's cases on this tree, and Delete's failure on main while main is from before it
            cls.before_a4 = not os.path.exists(os.path.join(pkg_dir(main), "keep_work.py"))
            runs += [(name, main if name.startswith("old-") else ROOT) for name in ISSUE_LINK
                     if cls.before_a4 or not name.startswith("old-")]
        runs = chosen(runs)

        # the compared pair first, on their own: every other case beside them on a 2-core runner once pushed
        # "menu-answered" past core's STARTING_MS (90 s from the start: "Waits for your reply"). Each run's clock now
        # keeps that from happening (#585); the pair still goes first, the quickest to compare.
        # The rest a few per core at a time: all ~90 at once on that runner pushed one tick past its 120 s (A4)
        gate = threading.BoundedSemaphore(int(os.environ.get("FLOW_AT_ONCE") or max(8, 4 * (len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 2))))

        def gated(*x):
            with gate:
                one(*x)
        for run, batch in ((one, runs[:2]), (gated, runs[2:])):
            both = [threading.Thread(target=run, args=x) for x in batch]
            for t in both:
                t.start()
            for t in both:
                t.join()
        # #585: every run that failed, each with the step it was on, what went wrong and its service's log, so a failure
        # that stops every case here (unittest then counts only the other classes' tests) says where it came from
        if errors:
            said = [f"the {name} run failed{f' at its {at} step' if at else ' before its first step'}: "
                    f"{type(e).__name__}: {e}\n{cls.logs.get(name, '')}" for name, (at, e) in errors.items()]
            raise AssertionError(f"{len(errors)} of {len(runs)} runs failed:\n\n" + "\n\n".join(said)) \
                from next(iter(errors.values()))[1]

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
        # the worker's first message is its brief, in its argv; then the scheduler, started by shepherdr-task
        worker = e["sends"][0]
        brief = worker["argv"][-1] if not REAL_CORE else " ".join(worker["argv"])
        for w in ('Your task, "Fix the login":', "The login page says broken. Make it say fixed.", "Review rounds: at most 1",
                  "shepherdr-task ready FLOW-1"):
            self.assertIn(w, brief)
        self.assertEqual(worker["labels"].get("shepherdr.task.space"), "sp1")
        # it reports to the Assistant that started it
        self.assertEqual(worker["parent"], "flow-assistant" if REAL_CORE else "a1")
        if REAL_CORE:
            self.assertEqual(e["agent"], "<run>/bin/claude", "the worker's terminal runs the stand-in")
        self.assertEqual(self.row("start")["state"], "working")

    def test_round_tells_the_assistant_its_settings(self):
        e = self.said("round")
        if not REAL_CORE:
            self.assertEqual([x["to"] for x in e["sends"]], ["a1"])
            self.assertTrue(e["sends"][0]["text"].startswith('<shepherdr-setting name="all">Your settings:'))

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
        # dmalis/shepherdr#775: the worker's own "No findings" is no verdict, so the list never calls it passed
        self.assertIsNone(self.row("reviewed").get("review"))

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
        self.assertEqual([(a["topic"], a["title"], a["body"]) for a in e["alerts"]["inbox"] if a.get("topic") == "ready"],
                         [("ready", "Task · Fix the login · Ready for review", "The login page says fixed")])

    def test_the_assistant_is_told_it_is_ready(self):
        e = self.said("told-ready")
        if not REAL_CORE:
            self.assertEqual(e["sends"], [{"to": "a1", "text": '<shepherdr-news task="FLOW-1" event="ready">"Fix the login" is ready · '
                                           "The login page says fixed</shepherdr-news>"}])

    def test_accept_merges(self):
        e = self.said("accept", '"Fix the login" accepted: pull request #1 merged; done.')
        self.assertEqual(e["sends"], [])
        self.assertEqual([(p["number"], p["state"]) for p in e["github"]], [(1, "MERGED")])
        self.assertTrue(e["merged"], "the remote's main is the task's commit")
        self.assertEqual(self.row("accept")["state"], "done")
        self.assertEqual(e["actions"]["actions"], [])
        self.assertEqual([a["title"] for a in e["alerts"]["inbox"] if a.get("topic") == "done"], ["Task · Fix the login · Done and merged"])

    @unittest.skipIf(REAL_CORE, "the reviewer is made on the fake core")
    def test_a_reviewer_on_its_own_menu(self):
        """never-stalls 4a: the worker's wait-for says its reviewer waits on its own menu, the person's to answer, and
        never to end it; the task is a red Needs you item naming who waits, on what and in which terminal, with one
        alert; nothing presses a key in it, sends to it or ends it; answered in its terminal, all of it clears."""
        e = self.step("menu")
        got = json.loads(e["out"])
        # #562: its exit code and stderr say why it returned (its turn ended on the menu), and that it waited
        self.assertEqual((e["code"], got["why"]), (0, "done"), e["err"])
        start, why = e["err"].strip().split("\n")
        self.assertTrue(start.startswith(f"wait-for: waiting until {REVIEWER}'s turn ends"), start)
        self.assertTrue(why.startswith(f"wait-for: done: {REVIEWER}'s turn ended (turn 1)"), why)
        self.assertIn("it waits on its own menu, the person's to answer", why)
        self.assertEqual(got["menu"], "rate-limit")
        self.assertTrue(got["note"].startswith(f"Herdr: {REVIEWER} waits on Codex's own rate-limit menu."), got["note"])
        self.assertIn("don't end it with `hc kill`", got["note"])
        self.assertEqual((e["sends"], e["touched"]), ([], []))
        title = "A reviewer of Fix login waits on Codex's rate-limit menu".replace("Fix login", TITLE)
        self.assertEqual([(a["owner"], a["kind"], a["task"], a["what"]) for a in e["actions"]["actions"]], [("you", "prompt", "FLOW-1", title)])
        self.assertEqual(self.row("menu").get("sub"), "A reviewer waits on Codex's rate-limit menu")
        # one alert, the bell's, the same as main's plain dialog card but for its words
        self.assertEqual([(a["topic"], a["title"], a["body"]) for a in e["alerts"]["inbox"]], [("needs", f"Task · {TITLE} · Needs you", title)])
        gone = self.said("menu-answered")
        self.assertEqual((gone["sends"], gone["touched"], gone["actions"]["actions"]), ([], [], []))
        self.assertEqual(self.row("menu-answered")["state"], "working")

    def test_no_agent_alerts(self):
        for name in Flow.STEPS:
            if name != "menu":  # its alert: test_a_reviewer_on_its_own_menu
                self.assertEqual(self.step(name)["alerts"]["agents"], [], name)

    @unittest.skipIf(REAL_CORE, "the stand-in worker is the fake core's")
    def test_no_round_finds_a_lost_log(self):
        """No agent ends on the way, so no round reports a lost log (tick's lost_logs_pass: logs_found). Its session
        tracker (shepherdr-task _track) ends a worker whose terminal shows no agent for 60 s, or whose core stays away 60 s,
        on the wall clock: the stand-in worker had no agent (worker_at), and the fake core no socket (core_answers()), so
        a slow runner printed the line mid-path (#585)."""
        for run in ("branch", "main"):  # the compared path, Done only at its last step
            for e in self.runs[run]:
                self.assertNotIn("logs_found", e["out"], f"{run} {e['step']}")

    @unittest.skipIf(REAL_CORE, "the break runs on the fakes only")
    def test_a_worker_without_its_assistant_fails_it(self):
        """The failure this check protects: a shepherdr-task whose worker starts with no parent (it no longer reports to
        its Assistant) differs from this branch exactly there, so the comparison with main would name it."""
        branch, broke = flatten(self.runs["branch"][:2]), flatten(self.runs["break"])
        differ = sorted(k for k in set(branch) | set(broke) if fact(branch, k) != fact(broke, k))
        self.assertEqual(differ, ["start.sends.0.parent"])

    # ---- Stalls 2d (docs/specs/typed-asks.md): CASES ----------------------------------------------------------------

    def at(self, run, name):
        return next(e for e in self.runs[run] if e["step"] == name)

    def waits(self, run, name):
        """The step's wait actions: (owner, up, what, has a deadline)."""
        return [(a["owner"], a.get("up"), a.get("what"), "deadline" in a)
                for a in self.at(run, name)["actions"]["actions"] if a["kind"] == "wait"]

    def late(self, run, name):
        """#883: the step's wait actions that are late (past Late after, still Shepherdr's)."""
        return [bool(a.get("late")) for a in self.at(run, name)["actions"]["actions"] if a["kind"] == "wait"]

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_typed_ask_and_its_answer(self):
        """The worker asks typed, its Assistant hears the wait's id, answers by it, the worker gets the answer as typed
        news, and the wait is Shepherdr's, quiet, with no deadline left. One id end to end, as kept."""
        ask = self.at("typed", "ask")
        self.assertEqual((ask["code"], ask["err"]), (0, ""), ask["out"])
        self.assertIn("asked your Assistant (wait <sha>): queued, it goes once your Assistant can take it", ask["out"])
        self.assertIn("End your turn now", ask["out"])
        rec = self.records["typed"]
        aid = rec["ask"]["ask"]["id"]
        self.assertRegex(aid, r"^[0-9a-f]{16}$")
        self.assertEqual((rec["ask"]["wait"]["id"], rec["ask"]["wait"]["kind"], rec["ask"]["wait"]["typed"], rec["ask"]["wait"]["why"]),
                         (aid, "reply", True, "Rename the flag or keep it?"))
        told = [x["text"] for x in self.raw["typed"] if x["to"] == "a1" and "shepherdr-news" in x["text"]]
        self.assertEqual(told, [f'<shepherdr-news task="FLOW-1" event="waiting" needs="reply" wait="{aid}" ask="typed">"Fix the login" '
                                f"is waiting: Rename the flag or keep it? · Choices: Rename / Keep · Review: 1 of 1 round "
                                f"left; no final check · Answer with shepherdr-task "
                                f'answer FLOW-1 --wait {aid} "‹the answer›", or --settled</shepherdr-news>'])
        self.assertEqual(self.waits("typed", "told-waiting"), [("shepherdr", None, "Rename the flag or keep it?", True)])
        answer = self.at("typed", "answer")
        self.assertEqual((answer["code"], answer["err"], answer["wait"]), (0, "", "<sha>"), answer["out"])
        self.assertEqual(rec["answer"]["wait"]["id"], aid, "the answer named the wait the ask opened")
        self.assertIn("answered; sent to its agent.", answer["out"])
        got = [x["text"] for x in self.raw["typed"] if x["to"] != "a1"]
        self.assertEqual(got, [f'<shepherdr-answer task="FLOW-1" wait="{aid}">Rename it.</shepherdr-answer>'])
        self.assertEqual((rec["answer"]["ask"]["outcome"]["how"], rec["answer"]["wait"]["answer"]["how"]), ("answered", "answered"))
        for name in ("answer", "after"):
            self.assertEqual(self.waits("typed", name), [("shepherdr", None, "Rename the flag or keep it?", False)], name)
        self.assertEqual(rec["after"]["wait"]["id"], aid, "a round after keeps the same wait, answered")
        self.assertEqual([x for x in self.at("typed", "after")["sends"]], [], "nothing is told twice")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_the_stale_wait_incident(self):
        """Finding 7ba1845af7: a worker rests without ready, Shepherdr infers a reply wait and tells its Assistant. On
        main a no-reply closes nothing, and at its Late after time it is late, still Shepherdr's, never the person's
        (#883); on this branch the Assistant settles that exact wait by its id, and it stays Shepherdr's, quiet, with
        nothing sent to the worker."""
        # at its deadline (Late after: now): the person's on main from before #883, late and Shepherdr's since
        due = [("you", "deadline", "Waits for your reply", True)] if self.before_883 else [("shepherdr", None, "Waits for your reply", True)]
        for run in ("old-incident", "incident"):
            told = [x["text"] for x in self.raw[run] if x["to"] == "a1" and "shepherdr-news" in x["text"]]
            self.assertEqual(len(told), 1, run)
            self.assertIn('event="waiting" needs="reply" wait="', told[0], run)
            ours = run == "incident" or not self.before_883
            self.assertEqual(self.waits(run, "told-waiting"), due if not ours else [("shepherdr", None, "Waits for your reply", True)], run)
            if ours:
                self.assertEqual(self.late(run, "told-waiting"), [True], run)
        # the no-reply (nothing Shepherdr can bind to the wait) leaves it open: late, Shepherdr's still (#883)
        self.assertEqual(self.waits("old-incident", "after"), due)
        settle = self.at("incident", "settle")
        self.assertEqual((settle["code"], settle["err"]), (0, ""), settle["out"])
        self.assertIn("settled. It stays with Shepherdr, quiet, until its agent moves on; nothing was sent.", settle["out"])
        wid = self.records["incident"]["settle"]["wait"]["id"]
        self.assertIn(f'wait="{wid}"', told[0], "the news named the wait the answer settled")
        for name in ("settle", "after"):
            self.assertEqual(self.waits("incident", name), [("shepherdr", None, "Waits for your reply", False)], name)
            self.assertEqual(self.late("incident", name), [False], name)
        self.assertEqual([x for x in self.raw["incident"] if x["to"] != "a1"], [], "an inferred wait's worker asked nothing: told nothing")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_typed_ask_outlives_a_conflict(self):
        """Feedback 5e26511521: a worker asks typed while a conflict it is on stands, and its Assistant is in a long turn
        (news waits for its rest). On main the ask's held line is dropped once the conflict's wait takes the ask's
        place, so the Assistant hears only the conflict; its message about the conflict then ends the ask unanswered,
        and an answer by the ask's id is refused. Here the question is told beside the conflict, comes back under its
        id once the conflict is over, and is answered by that id."""
        def told(run, step):
            return [x for e in [self.at(run, step)] for s in e["sends"] if s.get("to") == "a1" for x in s["text"].split("\n")]
        typed = lambda lines: [x for x in lines if 'ask="typed"' in x]
        rec = self.records["hidden-ask"]
        aid = rec["ask"]["ask"]["id"]
        if self.before_hidden:
            old = self.records["old-hidden-ask"]
            self.assertEqual(told("old-hidden-ask", "told-on-it"), [], "its Assistant in a long turn: nothing goes yet")
            shown = told("old-hidden-ask", "assistant-free")
            self.assertEqual((len(shown), typed(shown)), (1, []), f"main: only the conflict: {shown}")
            self.assertEqual(old["conflict-fixed"]["ask"]["outcome"]["how"], "moved-on", "main: the conflict's message ended it")
            refused = self.at("old-hidden-ask", "answer-ask")
            self.assertEqual(refused["code"], 1, refused["out"])
            self.assertIn("is over or was replaced: nothing sent", refused["err"])
        self.assertEqual(told("hidden-ask", "told-on-it"), [], "its Assistant in a long turn: nothing goes yet")
        shown = told("hidden-ask", "assistant-free")
        [again] = typed(shown)
        self.assertEqual(len(shown), 2, shown)
        self.assertIn("It conflicts with the base branch.", shown[0])
        self.assertIn('wait="<sha>" ask="typed">"Fix the login" is waiting: Rename the flag or keep it? · Choices: Rename / Keep', again)
        self.assertIn("Still open, while it also waits on: It conflicts with the base branch.", again)
        self.assertEqual((rec["conflict-shown"]["wait"]["kind"], rec["conflict-shown"]["ask"].get("outcome")), ("attention", None))
        for step in ("handed-conflict", "conflict-fixed"):
            self.assertIsNone(rec[step]["ask"].get("outcome"), f"{step}: the message about the conflict is no answer")
        for step in ("conflict-fixed", "back-at-rest"):
            w = rec[step]["wait"]
            self.assertEqual((w["id"], w.get("typed"), w.get("outcome")), (aid, True, None), step)
        self.assertEqual(len(typed(told("hidden-ask", "told-back"))), 1, "told again once it is the task's wait again")
        answer = self.at("hidden-ask", "answer-ask")
        self.assertEqual((answer["code"], answer["err"]), (0, ""), answer["out"])
        self.assertEqual(rec["answer-ask"]["ask"]["outcome"]["how"], "answered")
        got = [x["text"] for x in self.raw["hidden-ask"] if x["to"] != "a1" and "shepherdr-answer" in x["text"]]
        self.assertEqual(got, [f'<shepherdr-answer task="FLOW-1" wait="{aid}">Herdr\'s merges only.</shepherdr-answer>'])

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_statement_is_never_the_person_s(self):
        """Stalls 4b: a worker rests without ready on words that ask nothing. Its Assistant is told the same waiting
        line on main and here; on main its hand-up time makes it the person's (a false red), here it stays Shepherdr's,
        quiet, with no deadline, and its record says why."""
        for run in ("old-statement", "statement") if self.before_4b else ("statement",):
            told = [x["text"] for x in self.raw[run] if x["to"] == "a1" and "shepherdr-news" in x["text"]]
            self.assertEqual(len(told), 1, run)
            self.assertIn('event="waiting" needs="reply" wait="', told[0], run)
            self.assertIn("is waiting: Already fixed, to close: #287 #288", told[0], run)
        if self.before_4b:
            for name in ("told-waiting", "after"):
                self.assertEqual([w[:2] + w[3:] for w in self.waits("old-statement", name)], [("you", "deadline", True)], name)
        for name in ("told-waiting", "after"):
            self.assertEqual([w[:2] + w[3:] for w in self.waits("statement", name)], [("shepherdr", None, False)], name)
        self.assertTrue(self.records["statement"]["after"]["wait"].get("statement"), "its record says it asks nothing")
        self.assertEqual([x for x in self.raw["statement"] if x["to"] != "a1"], [], "its worker asked nothing: told nothing")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_merge_behind_a_failed_check_is_kept(self):
        """Feedback b0a66147cb: Accept merges while a schedule's check is down. The break (dropping(): the old code) drops
        the merge, so nothing installs it once the check works; the branch keeps it, and the first round after the
        check works again starts one run naming it."""
        for run in ("dropped-merge", "kept-merge"):
            for name in ("schedule", "accept", "scheduled", "fixed", "scheduled-again"):
                e = self.at(run, name)
                self.assertEqual(e["code"], 0, f"{run} {name}: {e['out']} {e['err']}")
            self.assertEqual(self.at(run, "accept")["github"][0]["state"], "MERGED", run)
            last = self.records[run]["scheduled"]["last"]
            self.assertEqual(last.get("why"), "merged: FLOW-1", (run, self.records[run]))
            self.assertIn("wasn't found", last.get("check_failed") or "", run)
        old, new = self.records["dropped-merge"], self.records["kept-merge"]
        self.assertEqual((old["scheduled"]["retry"], old["scheduled-again"]["started"]), ([], []), "the old code drops it")
        self.assertEqual((new["scheduled"]["retry"], new["scheduled"]["started"]), (["merged: FLOW-1"], []))
        [prompt] = new["scheduled-again"]["started"]
        self.assertIn('the task "Fix the login" was merged', prompt)
        self.assertEqual(new["scheduled-again"]["retry"], [])
    # ---- A1: safe push (CASES: SAFE_PUSH) -------------------------------------------------------------------------

    def ran(self, run, name, code=0):
        e = self.at(run, name)
        self.assertEqual(e["code"], code, f"{run} {name}: {e['out']} {e['err']}")
        return e

    def state(self, run, name):
        return next(t for t in self.at(run, name)["tasks"] if t.get("name") == TITLE)["state"]

    @unittest.skipIf(REAL_CORE, "the A1 cases run on the fakes only")
    def test_a_fork_opens_and_merges_its_pull_request_on_the_fork(self):
        """#352: in a fork's clone gh picks the parent (its remote named upstream) when no repo is named. Main opened the
        pull request there and failed; this branch asks GitHub about the remote it pushes to, the fork, and its pull
        request opens, passes its checks (the tick), merges at Accept, and merges at once with Merge on its own."""
        if self.before_a1:
            old = self.ran("old-fork", "ready", 1)
            self.assertIn("is ready, but: Couldn't open a pull request: pull request create failed: GraphQL: Head sha can't be blank", old["out"])
            self.assertEqual(old["github"], [])
        ready = self.ran("fork", "ready")
        self.assertIn('"Fix the login" is ready: pull request #1, https://github.com/flow/shop/pull/1.', ready["out"])
        self.assertEqual(self.state("fork", "checks"), "ready")
        self.assertIn("pull request #1 merged; done.", self.ran("fork", "accept")["out"])
        self.assertEqual(self.at("fork", "accept")["remote"], ["Fix the login", "First"])
        auto = self.ran("fork-auto", "ready")
        self.assertIn("Merged; done.", auto["out"])
        self.assertEqual([(p["number"], p["state"]) for p in auto["github"]], [(1, "MERGED")])
        self.assertEqual(auto["remote"], ["Fix the login", "First"])

    @unittest.skipIf(REAL_CORE, "the A1 cases run on the fakes only")
    def test_ready_never_publishes_the_persons_unpushed_base_commits(self):
        """#260: the person's main holds a commit GitHub doesn't have, and the task's branch started from it. Main pushed
        it with the task's branch and Accept merged it onto GitHub's main. This branch refuses ready, the task still
        Working and nothing pushed; the rebase its words name moves only the task's commit, and then ready opens the
        pull request, and Accept, the tick (Merge once checks pass) and an immediate merge each land only that commit."""
        if self.before_a1:
            self.ran("old-unpushed", "ready")
            self.assertEqual(self.at("old-unpushed", "accept")["remote"], ["Fix the login", "Owner's draft", "First"])
        for run in ("unpushed", "unpushed-auto", "unpushed-tick"):
            refused = self.ran(run, "ready", 1)
            self.assertIn("task/fix-the-login holds 1 commit of main that isn't on origin yet (<sha> Owner's draft): its pull "
                          "request would publish and merge it too. Nothing was pushed.", refused["err"], run)
            self.assertIn("`git rebase --onto origin/main <sha>`", refused["err"], run)
            self.assertEqual((refused["github"], refused["remote"], self.state(run, "ready")), ([], ["First"], "working"), run)
            self.ran(run, "rebase")
            self.ran(run, "ready-again")
        self.assertEqual(self.state("unpushed", "checks"), "ready")
        self.assertIn("pull request #1 merged; done.", self.ran("unpushed", "accept")["out"])
        self.assertIn("Merged; done.", self.at("unpushed-auto", "ready-again")["out"])
        self.assertEqual(self.state("unpushed-tick", "checks"), "done")
        for run, step in (("unpushed", "accept"), ("unpushed-auto", "ready-again"), ("unpushed-tick", "checks")):
            self.assertEqual(self.at(run, step)["remote"], ["Fix the login", "First"], run)

    @unittest.skipIf(REAL_CORE, "the A1 cases run on the fakes only")
    def test_an_archived_repo_is_ready_and_merges_here(self):
        """#385: GitHub refuses pushes to an archived repo. Main said "is ready, but" and left the task for the person;
        this branch sees the repo archived, says so, pushes nothing, and the task is Ready and merges here at Accept."""
        if self.before_a1:
            old = self.ran("old-archived", "ready", 1)
            self.assertIn("is ready, but: Couldn't push task/fix-the-login: remote: This repository was archived", old["out"])
        ready = self.ran("archived", "ready")
        self.assertIn('"Fix the login" is ready. Its GitHub repo flow/shop is archived (read-only), so nothing was pushed and no '
                      "pull request opened: it merges here, in this folder.", ready["out"])
        self.assertEqual((ready["github"], self.state("archived", "ready")), ([], "ready"))
        accept = self.ran("archived", "accept")
        self.assertIn('"Fix the login" accepted: merged into main; done.', accept["out"])
        self.assertEqual(accept["remote"], ["First"], "nothing went to the archived repo")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_the_reviewer_owns_its_verdict(self):
        """dmalis/shepherdr#4, #255: `reviewed` starts the reviewer as the worker's child on its HEAD; blocked before its
        first turn it is no round; its own must-fix words are the round, on the commit it read, whatever the worker
        says; ready refuses that commit; the fix gets its own round, with the last one's findings, before ready."""
        run = lambda name: self.at("records", name)  # noqa: E731
        start = run("review-start")
        self.assertEqual((start["code"], start["err"]), (0, ""), start["out"])
        self.assertIn("started your reviewer flow-1-review on commit <sha> (round 1 of 2, not recorded yet)", start["out"])
        [rv] = start["sends"]
        self.assertEqual((rv["to"], rv["parent"], rv["labels"]["shepherdr.role"], rv["labels"]["shepherdr.review"]),
                         ("t3", self.worker_of("records"), "reviewer", "rv-<sha>"), "the worker's own child, its launch id labelled")
        self.assertTrue(rv["argv"][-1].startswith(f"Review {rv['labels']['shepherdr.review']} of \"Fix the login\" at commit <sha>."))
        self.assertIn("The login page says broken. Make it say fixed.", rv["argv"][-1])
        blocked = run("review-blocked")
        self.assertEqual(blocked["code"], 0, blocked["out"])
        self.assertIn("hasn't finished its first answer yet", blocked["out"])
        self.assertEqual(blocked["sends"], [])
        done = run("review-done")
        self.assertEqual((done["code"], done["err"]), (0, ""), done["out"])
        self.assertIn("review round 1 of 2 recorded for commit <sha>, from your reviewer's own log", done["out"])
        self.assertIn("Its verdict: must fix", done["out"])
        self.assertIn("the login still says broken on retry", done["out"])
        self.assertEqual(self.row_of("records", "review-done").get("review"), "changes")
        refused = run("ready-refused")
        self.assertNotEqual(refused["code"], 0, refused["out"])
        self.assertIn("Your reviewer found what must be fixed on <sha> (its verdict: must fix)", refused["out"] + refused["err"])
        self.assertEqual(refused["github"], [], "no pull request for that commit")
        fix = run("review-fix")
        self.assertIn("(round 2 of 2, not recorded yet)", fix["out"])
        [rv2] = fix["sends"]
        # dmalis/shepherdr#578: every earlier round, with the commit it read and its verdict; with Later review rounds on
        # (#1149, the default) round 1's reviewer is resumed and gets its own findings back to check each is fixed
        self.assertIn("You continue your review of this task's change, read-only: round 2 of 2.", rv2["argv"][-1])
        self.assertIn("Your own findings in round 1, on commit <sha>, verdict: must fix:\n1. major: the "
                      "login still says broken on retry.", rv2["argv"][-1])
        self.assertIn("review round 2 of 2 recorded", run("review-fixed")["out"])
        self.assertEqual(self.row_of("records", "review-fixed").get("review"), "passed")
        ready = run("ready")
        self.assertEqual((ready["code"], ready["err"]), (0, ""), ready["out"])
        self.assertIn("is ready: pull request #1", ready["out"])

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_risky_change_waits_for_the_person(self):
        """dmalis/shepherdr#266: its reviewer's "Risky change: yes" holds Merge on its own: ready opens the pull request,
        nothing merges, and the card says why."""
        done = self.ran("risk", "review-risky")
        self.assertIn("Risky change: yes (it changes how people sign in): an automatic merge waits for the person.", done["out"])
        ready = self.ran("risk", "ready")
        self.assertIn("is ready: pull request #1", ready["out"])
        self.assertIn("its reviewer marked it a risky change: it changes how people sign in.", ready["out"])
        self.assertIn("It won't merge on its own", ready["out"])
        self.assertEqual([p.get("state") for p in ready["github"]], ["OPEN"], "opened, never merged")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_final_checks_fix_is_checked_again_and_merges(self):
        """dmalis/shepherdr#5, #558: all rounds used on a must-fix, the fix gets a final check; its must-fix no longer
        waits for a round added by hand: the worker's next reviewed has the fix checked once more, only what changed,
        and clear, it merges on its own. Main stopped at the first final check's must-fix."""
        if self.before_558:
            old = self.at("old-final-again", "ready-refused")
            self.assertIn("The final check found what must be fixed on <sha>", old["out"] + old["err"])
            self.assertEqual(self.state("old-final-again", "ready-refused"), "needs", "main: Needs you")
            stuck = self.at("old-final-again", "review-fix-again")
            self.assertNotEqual(stuck["code"], 0)
            self.assertIn("no more review on its own", stuck["out"] + stuck["err"])
            self.assertEqual(stuck["sends"], [], "main: no reviewer for the fix")
        fix = self.ran("final-again", "review-fix")
        self.assertIn("(the final check (1 of 2): one more round after all 1, of your last fix, not recorded yet)", fix["out"])
        [rv] = fix["sends"]
        self.assertIn("the final check (1 of 2)", rv["argv"][-1])
        found = self.ran("final-again", "review-final-found")
        self.assertIn("the final check (1 of 2, one more round after all 1) recorded", found["out"])
        self.assertIn("The final check found what must be fixed: fix it and commit, then run", found["out"])
        self.assertNotIn("question tool", found["out"])
        refused = self.at("final-again", "ready-refused")
        self.assertNotEqual(refused["code"], 0, refused["out"])
        said = refused["out"] + refused["err"]
        self.assertIn("Herdr runs a final check of your fix (2 of 2, the last", said)
        self.assertNotIn("end your turn", said)
        self.assertEqual(refused["github"], [], "no pull request for that commit")
        self.assertEqual(self.state("final-again", "ready-refused"), "working", "not Needs you")
        again = self.ran("final-again", "review-fix-again")
        self.assertIn("(the final check (2 of 2, the last)", again["out"])
        [rv] = again["sends"]
        self.assertIn("1. major: retry still says broken.", rv["argv"][-1], "against the first final check's findings")
        self.assertIn("the final check (2 of 2, the last, one more round after all 1) recorded",
                      self.ran("final-again", "review-final-clear")["out"])
        ready = self.ran("final-again", "ready")
        self.assertIn("is ready: pull request #1", ready["out"])
        self.assertTrue(ready["merged"], "Merge on its own: merged, nobody asked for a round")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_the_second_final_checks_must_fix_waits_once_with_its_findings(self):
        """#558: the bound reached (two final checks) and a must-fix remains: the task waits once, for whoever decides
        its questions, the findings in its wait; ready's refusal after keeps that same wait."""
        found = self.ran("final-bound", "review-final-again")
        self.assertIn("The last final check found what must be fixed", found["out"])
        self.assertIn("to whoever decides for this task (wait <sha>)", found["out"])   # its id, as normal() keeps it
        self.assertIn("Don't ask for a round yourself", found["out"])
        refused = self.at("final-bound", "ready-refused")
        self.assertNotEqual(refused["code"], 0, refused["out"])
        self.assertIn("(wait <sha>)", refused["out"] + refused["err"])
        # once: one typed wait for the whole run (test_review_risk checks it is the same id)
        waits = {a.get("id") for e in self.runs["final-bound"] for a in e["actions"]["actions"] if a["kind"] == "wait"}
        self.assertLessEqual(len(waits), 1, waits)
        self.assertEqual(self.state("final-bound", "ready-refused"), "needs", "Needs you")
        # round 1's finding 5: today the person decides: handed up at once, the person's card, its own words
        for step in ("ready-refused", "told-waiting"):
            [(owner, up, what, _)] = self.waits("final-bound", step)
            self.assertEqual((owner, up), ("you", "asked"), step)
            self.assertTrue(what.startswith("Review is used up: the last final check found a must-fix"), what)
        told = [x["text"] for e in self.runs["final-bound"] for x in e["sends"]
                if str(x.get("text") or "").startswith("<shepherdr-news") and 'ask="typed"' in x["text"]]
        self.assertTrue(told, [x.get("text", "")[:200] for e in self.runs["final-bound"] for x in e["sends"]])
        self.assertIn("1. major: a restart still says broken.", told[-1], "the findings in the wait")
        self.assertIn("Choices: Add a review round / Move it to a follow-up issue", told[-1])

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_an_undecided_risk_line_waits_for_the_person(self):
        """Round 1's finding 2: "Risky change: no idea whether…" was read as a no, and Merge on its own merged it."""
        ready = self.ran("risk-undecided", "ready")
        self.assertIn("its reviewer gave no risk line", ready["out"])
        self.assertEqual([p.get("state") for p in ready["github"]], ["OPEN"], "opened, never merged")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_final_check_with_no_verdict_waits_for_the_person(self):
        """Round 1's finding 7: a final check whose answer had no verdict line passed ready."""
        said = self.ran("final-unsaid", "review-final-unsaid")
        self.assertIn("The final check ended with no verdict line", said["out"])
        refused = self.at("final-unsaid", "ready-refused")
        self.assertNotEqual(refused["code"], 0, refused["out"])
        self.assertEqual(refused["github"], [], "no pull request")
        self.assertEqual(self.state("final-unsaid", "ready-refused"), "needs", "Needs you")

    @unittest.skipIf(REAL_CORE, "the slice cases run on the fakes only")
    def test_a_dispute_after_all_rounds_is_the_persons(self):
        """Round 1's finding 5: once the rounds were used, a dispute (--report) on the same must-fix commit started the
        final check on it."""
        d = self.ran("final-dispute", "review-dispute")
        self.assertEqual(d["sends"], [], "no reviewer started")
        self.assertIn("Must-fix disputed", d["out"])   # #558: for whoever decides, never a round it asks for

    def worker_of(self, run):
        return next(x["to"] for e in self.runs[run] if e["step"] == "start" for x in e["sends"] if "argv" in x)

    def row_of(self, run, name):
        [t] = [t for t in self.at(run, name)["tasks"] if t.get("name") == TITLE]
        return t

    # ---- A3: one merge guard (CASES: MERGE_GUARD) -----------------------------------------------------------------

    def sub(self, run, name):
        return next(t for t in self.at(run, name)["tasks"] if t.get("name") == TITLE).get("sub")

    @unittest.skipIf(REAL_CORE, "the A3 cases run on the fakes only")
    def test_a_red_optional_check_holds_every_merge(self):
        """#327: the base requires `check` only, and an optional `lint` already failed at the pull request's head. Main
        merged it anyway, by itself at ready (Merge on its own), at the tick (Merge once checks pass), and at Accept
        even while its card said lint went back to its agent; main went red. This branch merges it on none of these
        paths: each says "Checks failing: lint." and it goes back to its agent, its pull request still open."""
        if self.before_a3:
            self.assertIn("Merged; done.", self.ran("old-red-auto", "ready")["out"])
            self.assertTrue(self.at("old-red-auto", "ready")["merged"])
            self.assertEqual((self.state("old-red-tick", "checks"), self.at("old-red-tick", "checks")["merged"]), ("done", True))
            self.assertEqual(self.sub("old-red-accept", "checks"), "“lint” failed · back to its agent to fix")
            self.assertIn("pull request #1 merged; done.", self.ran("old-red-accept", "accept")["out"])
        auto = self.ran("red-auto", "ready", 1)
        self.assertIn("is ready, but: merging it failed: Checks failing: lint.", auto["out"])
        self.assertEqual(self.sub("red-tick", "checks"), "“lint” failed · back to its agent to fix")
        accept = self.ran("red-accept", "accept", 1)
        self.assertIn("Checks failing: lint. Its agent (", accept["err"])
        for run, step in (("red-auto", "ready"), ("red-tick", "checks"), ("red-accept", "accept")):
            e = self.at(run, step)
            self.assertEqual(([(p["number"], p["state"]) for p in e["github"]], e["merged"], self.state(run, step)),
                             ([(1, "OPEN")], False, "working"), run)

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_its_pull_request_names_its_issue_on_every_merge_path(self):
        """#298, #347: the brief's Issues line names #12 (and #99 only in passing). Main opened the pull request with no
        link, and the install had to find or file one after the merge. This branch's says Part of #12, never #99, and
        merges by itself at ready, at the tick and at Accept."""
        for run, step in (("issue-auto", "ready"), ("issue-tick", "checks"), ("issue-accept", "accept")):
            e = self.ran(run, step)
            [pr] = e["github"]
            self.assertIn("Part of #12\n", pr["body"], run)
            self.assertNotIn("#99", pr["body"], run)
            self.assertEqual((e["merged"], self.state(run, step)), (True, "done"), run)
        # the plain path names no issue: its description is as before
        self.assertNotIn("Part of", self.step("ready")["github"][0]["body"])

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_repo_that_requires_an_issue_refuses_one_naming_none(self):
        """Feedback a76d11cd87: a pull request naming no issue stopped the install, whose agent opened one by hand. With
        tasks.issue_required on, ready refuses it before anything is pushed, saying how to name one; ready --issue 7
        then opens it with Part of #7, and Accept merges it."""
        e = self.ran("issue-required", "ready-refused", 1)
        self.assertIn("names none. Name it: run ready again with --issue <its number>", e["err"] + e["out"])
        self.assertEqual((e["github"], self.state("issue-required", "ready-refused")), ([], "working"))
        e = self.ran("issue-required", "ready-issue")
        self.assertIn("Part of #7\n", e["github"][0]["body"])
        e = self.ran("issue-required", "accept")
        self.assertEqual((e["merged"], self.state("issue-required", "accept")), (True, "done"))

    def steps_of(self, run):
        return json.dumps([(x["step"], x["code"], x["out"], x["err"], [p["body"] for p in x["github"]], x["merged"])
                           for x in self.runs[run]][-6:], indent=1)

    def unlinked(self, run, step="ready-issue"):
        """Ready couldn't make GitHub show Part of #7: it failed, plainly, and the task stays Working."""
        e = self.ran(run, step, 1)
        self.assertIn("Couldn't add Part of #7 to pull request #1's description", e["err"], self.steps_of(run))
        self.assertIn("so it isn't Ready: nothing of Herdr's merges or queues it. Run ready again", e["err"])
        self.assertEqual(self.state(run, step), "working")
        return e

    def open_unlinked(self, e, run):
        self.assertEqual([(p["number"], p["state"]) for p in e["github"]], [(1, "OPEN")], self.steps_of(run))
        self.assertFalse(e["merged"], self.steps_of(run))
        self.assertNotIn("Part of", e["github"][0]["body"])

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_link_github_refuses_fails_ready_and_nothing_merges(self):
        """Review finding (A4): ready --issue couldn't edit the open pull request's description, said so, and Accept merged
        it unlinked. Now ready fails and the task stays Working: Accept is refused, the tick merges nothing; ready again,
        once GitHub takes edits, adds the line and reads it back (and it waits for the person's Accept)."""
        self.unlinked("issue-edit-fails")
        e = self.ran("issue-edit-fails", "accept", 1)
        self.assertIn("only a Ready task can be accepted", e["err"])
        self.open_unlinked(self.ran("issue-edit-fails", "checks"), "issue-edit-fails")
        e = self.ran("issue-edit-fails", "ready-issue-again")
        self.assertIn("is ready: pull request #1", e["out"])
        self.assertIn("Part of #7\n", e["github"][0]["body"], self.steps_of("issue-edit-fails"))
        self.assertEqual([(p["number"], p["state"]) for p in e["github"]], [(1, "OPEN")])

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_request_limit_on_its_first_read_never_merges_it_unlinked(self):
        """Final check (A4): GitHub's request limit on ready's first read of its open pull request kept the link from
        being added or checked, ready went on as Ready, and once the limit reset it merged without Part of #7. Now ready
        fails, and nothing merges it after the reset."""
        e = self.ran("issue-limited", "ready-issue", 1)
        self.assertIn("Couldn't add Part of #7", e["err"], self.steps_of("issue-limited"))
        self.assertEqual(self.state("issue-limited", "ready-issue"), "working")
        self.open_unlinked(self.ran("issue-limited", "checks"), "issue-limited")

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_an_agent_s_own_link_must_reach_github_before_it_merges(self):
        """Final check (A4): the agent's --pr-body said Part of #7 for a task that names none, GitHub refused the edit,
        and Accept merged it unlinked. Now its link is the task's too: ready fails, Accept is refused, nothing merges."""
        self.unlinked("issue-body-fails", "ready-body-link")
        self.ran("issue-body-fails", "accept", 1)
        e = self.ran("issue-body-fails", "checks")
        self.assertEqual([(p["number"], p["state"]) for p in e["github"]], [(1, "OPEN")], self.steps_of("issue-body-fails"))
        self.assertFalse(e["merged"])

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_the_queue_s_requeue_waits_for_the_link_too(self):
        """A4: queued at ready, then ready --issue 7 under a request limit failed; GitHub's merge queue dropped it (a
        timeout): the tick queues nothing again (no requeue after an outage), and nothing merges it unlinked."""
        self.ran("issue-queue", "ready-issue", 1)
        self.open_unlinked(self.ran("issue-queue", "tick-again"), "issue-queue")
        seen = json.loads(self.ran("issue-queue", "look-task")["out"])
        self.assertEqual(seen["merges"], 1, seen)  # ready's, which queued it: none since
        self.assertEqual((seen["auto_merge"], seen["merge_queued"]), (None, False), seen)

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_queued_pull_request_leaves_the_queue_when_ready_can_t_link_it(self):
        """Review round 2 (A4): queued at ready, then ready --issue 7 at the same commit couldn't edit its description;
        GitHub's queue entry stayed and the queue merged it unlinked. Now the failed ready takes it out, and nothing
        queues it again."""
        self.unlinked("issue-queued-edit")
        self.open_unlinked(self.ran("issue-queued-edit", "queue-merges"), "issue-queued-edit")
        self.open_unlinked(self.ran("issue-queued-edit", "tick-again"), "issue-queued-edit")
        seen = json.loads(self.ran("issue-queued-edit", "look-task")["out"])
        self.assertEqual((seen["merges"], seen["auto_merge"], seen["merge_queued"]), (1, None, False), seen)

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_refused_ready_never_drops_the_issue(self):
        """Review round 2 (A4): #7 not on its pull request yet, the repo then requires an issue, and ready --issue "" was
        refused but kept no issues: Accept then merged it unlinked. Now a refused ready keeps nothing (dmalis/shepherdr#635:
        not even the --issue 7 whose edit GitHub refused): Accept stays refused, nothing merges, and the same ready
        --issue 7 again adds it."""
        self.unlinked("issue-unlink-refused")
        e = self.ran("issue-unlink-refused", "ready-unlink", 1)
        self.assertIn("this task names none", e["out"] + e["err"])
        self.ran("issue-unlink-refused", "accept", 1)
        self.open_unlinked(self.ran("issue-unlink-refused", "checks"), "issue-unlink-refused")
        e = self.ran("issue-unlink-refused", "ready-issue-again")
        self.assertIn("Part of #7\n", e["github"][0]["body"], self.steps_of("issue-unlink-refused"))
        self.assertEqual([(p["number"], p["state"]) for p in e["github"]], [(1, "OPEN")])

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_pull_request_queued_by_hand_is_never_merged_by_herdr_unlinked(self):
        """Review round 3 (A4): ready --issue 7 failed, then someone queued its pull request on GitHub (Herdr not told).
        Herdr's own paths never merge or queue it: Accept is refused, and the tick asks GitHub for no merge."""
        self.unlinked("issue-queued-by-hand")
        self.ran("issue-queued-by-hand", "accept", 1)
        self.open_unlinked(self.ran("issue-queued-by-hand", "tick-again-2"), "issue-queued-by-hand")
        seen = json.loads(self.ran("issue-queued-by-hand", "look-task")["out"])
        self.assertEqual((seen["merges"], seen["auto_merge"]), (0, None), seen)

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_an_accepted_pull_request_ready_can_t_link_leaves_the_queue(self):
        """Review round 3 (A4): Accept queued it, then ready --issue 7 couldn't edit: out of GitHub's queue, and the
        Accept's merge isn't carried on (nothing queues it again after an outage)."""
        self.unlinked("issue-accepted-queue")
        self.open_unlinked(self.ran("issue-accepted-queue", "queue-merges"), "issue-accepted-queue")
        self.open_unlinked(self.ran("issue-accepted-queue", "queue-merges-again"), "issue-accepted-queue")

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_new_head_queued_by_hand_is_never_merged_by_herdr_unlinked(self):
        """Review round 4 (A4): ready --issue 7 failed, then its agent pushed a new commit itself and queued it: the tick
        went past its link. Now Herdr's tick asks GitHub for no merge of a task its failed ready left Working."""
        self.unlinked("issue-pushed-by-hand")
        self.open_unlinked(self.ran("issue-pushed-by-hand", "tick-again-2"), "issue-pushed-by-hand")
        seen = json.loads(self.ran("issue-pushed-by-hand", "look-task")["out"])
        self.assertEqual((seen["merges"], seen["auto_merge"]), (0, None), seen)

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_an_accepted_pull_request_pushed_again_is_never_requeued_unlinked(self):
        """Review round 4 (A4): Accept queued it; ready --issue 7 pushed a reviewed new commit (out of the queue) while
        edits failed. No dequeue record is carried on: ready fails, and nothing queues or merges it."""
        self.unlinked("issue-accepted-new-head")
        self.open_unlinked(self.ran("issue-accepted-new-head", "queue-merges"), "issue-accepted-new-head")
        self.open_unlinked(self.ran("issue-accepted-new-head", "queue-merges-again"), "issue-accepted-new-head")

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_risky_change_queued_by_hand_never_merges(self):
        """Review round 4 (A4): its reviewer said risky; its agent opened and queued the pull request itself, and ready
        --issue 7's edit failed: taking it out of the queue made it Herdr's merge, past the risk. Now the failed ready
        takes it out and records nothing; ready again adds the link and the risk still waits for the person."""
        self.unlinked("issue-risky-by-hand")
        self.open_unlinked(self.ran("issue-risky-by-hand", "queue-merges"), "issue-risky-by-hand")
        e = self.ran("issue-risky-by-hand", "ready-issue-again")
        self.assertIn("risky change", e["out"])
        e = self.ran("issue-risky-by-hand", "queue-merges-again")
        self.assertIn("Part of #7\n", e["github"][0]["body"], self.steps_of("issue-risky-by-hand"))
        self.assertEqual([(p["number"], p["state"]) for p in e["github"]], [(1, "OPEN")], self.steps_of("issue-risky-by-hand"))
        self.assertFalse(e["merged"])

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_dequeue_the_request_limit_blocked_is_owed_until_done(self):
        """Review round 5 (A4): queued by Merge on its own, then ready --issue 7 under GitHub's request limit, which
        also refused the queue lookup: ready cleared its queue record, and after the reset GitHub's queue merged it
        unlinked. Now that dequeue is owed: the tick takes it out once GitHub answers, and nothing merges it."""
        e = self.ran("issue-limited-queued", "ready-issue", 1)
        self.assertIn("Herdr takes it out once GitHub answers", e["err"], self.steps_of("issue-limited-queued"))
        self.open_unlinked(self.ran("issue-limited-queued", "queue-merges"), "issue-limited-queued")

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_refused_ready_keeps_the_description_that_named_the_issue(self):
        """Review round 5 (A4), the repo requires an issue: the agent's --pr-body was the only Part of #7, GitHub refused
        its edit; a plain --pr-body was then refused, but saved, and `shepherdr-task merge` merged it naming nothing. Now a
        refused ready keeps the description it had, and the merge waits for #7."""
        self.unlinked("issue-required-body", "ready-body-link")
        e = self.ran("issue-required-body", "ready-body-plain", 1)
        self.assertIn("this task names none", e["out"] + e["err"])
        e = self.at("issue-required-body", "merge-cmd")
        self.open_unlinked(e, "issue-required-body")

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_required_issue_holds_the_merge_on_github_s_description(self):
        """Review round 5 (A4), the repo requires an issue: its only link was put on GitHub by hand, so ready passed;
        taken out after ready, Accept merged it naming no issue. Now Herdr's merge reads the description: it waits."""
        self.ran("issue-required-by-hand", "ready-again")
        e = self.ran("issue-required-by-hand", "accept")
        self.assertIn("it merges once its pull request names its issue on GitHub", e["out"], self.steps_of("issue-required-by-hand"))
        self.open_unlinked(e, "issue-required-by-hand")

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_a_queue_timeout_waits_for_the_link_and_keeps_the_accept(self):
        """Review round 5 (A4): accepted into the merge queue, its link taken out by hand, then the queue dropped it (a
        timeout): the held requeue counted as a failure, and once the link was back it stayed open for good. Now it is
        a wait: the Accept stays, and the tick merges it once GitHub shows the line."""
        e = self.ran("issue-queue-timeout", "checks")
        self.assertFalse(e["merged"], self.steps_of("issue-queue-timeout"))
        look = json.loads(self.ran("issue-queue-timeout", "look-task")["out"])
        self.assertEqual((look["attention"], look["auto_merge"] is not None), (None, True), self.steps_of("issue-queue-timeout"))
        e = self.ran("issue-queue-timeout", "queue-merges")
        self.assertIn("Part of #12\n", e["github"][0]["body"], self.steps_of("issue-queue-timeout"))
        self.assertTrue(e["merged"], self.steps_of("issue-queue-timeout"))

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_accepting_a_closed_pull_request_keeps_a_later_commit(self):
        """Review round 5 (#326, on main too): a commit after ready, its pull request closed on GitHub, then Accept: the
        task closed unmerged and removed the worktree and branch, the later commit nowhere else. Now both stay."""
        e = self.ran("closed-accept", "accept-closed")
        self.assertEqual((self.state("closed-accept", "accept-closed"), e["kept"]), ("done", {"worktree": True, "branch": True}),
                         self.steps_of("closed-accept"))

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_accepting_a_closed_pull_request_mid_rebase_keeps_the_worktree(self):
        """Final check (#326): a rebase paused at `edit`, a commit on its detached HEAD, then Accept on the closed pull
        request: the clean worktree went, and that commit with it. Now it stays."""
        e = self.ran("closed-rebase", "accept-closed")
        self.assertTrue(e["kept"]["worktree"], self.steps_of("closed-rebase"))
        self.assertIn("was closed on GitHub, so nothing merged; done. Its worktree ", e["out"])
        self.assertIn(" and branch were kept: a rebase is under way there.", e["out"])

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_herdr_task_merge_after_a_refused_ready_never_merges_it_unlinked(self):
        """Final check: the repo requires an issue; ready refused a pull request naming none, then `shepherdr-task merge`
        adopted and merged it. The merge reads the setting itself now: it waits while GitHub's description names none."""
        self.ran("issue-required-merge", "ready-refused", 1)
        e = self.at("issue-required-merge", "merge-cmd")
        self.assertIn("names no issue on GitHub", e["out"] + e["err"], self.steps_of("issue-required-merge"))
        self.open_unlinked(e, "issue-required-merge")

    @unittest.skipIf(REAL_CORE, "the A4 cases run on the fakes only")
    def test_delete_keeps_a_branch_whose_work_is_nowhere_else(self):
        """#326: Delete says "Its branch and files are left alone". Main (3.2.22's cleanup) removed the clean worktree and
        then its branch, the reviewed commit nowhere else; this branch keeps both and says why."""
        if self.before_a4:
            self.assertEqual(self.ran("old-delete", "rm")["kept"], {"worktree": False, "branch": False})
        e = self.ran("delete", "rm")
        self.assertEqual(e["kept"], {"worktree": True, "branch": True})
        self.assertIn("its branch has 1 commit not pushed or merged", e["out"])

    @unittest.skipIf(REAL_CORE, "the A3 cases run on the fakes only")
    def test_a_running_optional_check_follows_the_setting(self):
        """#327 keeps #1221's rule for a check that runs and was never red: Merge on its own merges without it."""
        e = self.ran("running-auto", "ready")
        self.assertIn("Merged; done.", e["out"])
        self.assertEqual(([(p["number"], p["state"]) for p in e["github"]], e["merged"]), ([(1, "MERGED")], True))

    @unittest.skipIf(REAL_CORE, "the A3 cases run on the fakes only")
    def test_a_check_the_description_edit_restarts_is_a_wait(self):
        """Finding e84d70ba69: the repo's required fork-check runs on `edited`; its last run at the head failed, and
        ready --pr-body edits the description, so GitHub runs it again. Main read the old red run in the same ready:
        "merging it failed: Checks failing: fork-check.", back to its agent, and it stayed there once the new run
        passed. This branch waits on it as running, and merges once GitHub lists the new run green."""
        if self.before_a3:
            old = self.ran("old-edit", "ready-body", 1)
            self.assertIn("merging it failed: Checks failing: fork-check.", old["out"])
            self.assertEqual((self.state("old-edit", "checks"), self.at("old-edit", "checks")["merged"]), ("working", False))
        e = self.ran("edit", "ready-body")
        self.assertIn("Merging it waits: Checks are still running.", e["out"])
        self.assertEqual(([(p["state"], p["body"]) for p in e["github"]], self.state("edit", "ready-body")),
                         ([("OPEN", "The login page says fixed.")], "working"))
        self.assertEqual(e["sends"], [], "nothing goes back to its agent")
        done = self.ran("edit", "checks")
        self.assertEqual((self.state("edit", "checks"), done["merged"]), ("done", True))

    # ---- One heads-up per main move (#533; CASES: MOVED) ---------------------------------------------------------

    def heads_ups(self, run, name):
        return [x["text"] for x in self.at(run, name)["sends"] if "Heads-up from Herdr" in (x.get("text") or "")]

    @unittest.skipIf(REAL_CORE, "the #533 case runs on the fakes only")
    def test_one_move_of_main_is_one_heads_up_at_the_turn_end(self):
        """#533: "Mend the login" collides with the worker's branch, then "Add a readme" merges without touching it,
        both while the worker is mid-turn. Main typed the same heads-up at each move, mid-turn, both naming the older
        main. This branch says nothing mid-turn and one heads-up at its turn end, naming the newest commit."""
        if self.before_533:
            first, again = self.heads_ups("old-moved", "collide"), self.heads_ups("old-moved", "collide-again")
            self.assertEqual(len(first), 1)
            self.assertEqual(again, first, "main: the same words again for a move that left the collision")
            self.assertNotIn("Add a readme", again[0])
        for step in ("collide", "collide-again"):
            self.ran("moved", step)
            self.assertEqual(self.heads_ups("moved", step), [], f"{step}: nothing typed mid-turn")
        [said] = self.heads_ups("moved", "rests")
        self.assertIn("main moved on to <sha> Add a readme (#8), and now conflicts with your branch task/fix-the-login", said)
        self.assertIn("Files that collide with origin/main: login.txt.", said)
        self.assertIn("Mend the login (#7)", said)
        self.assertEqual(self.heads_ups("moved", "rests-again"), [])

    def test_branch_equals_main(self):
        branch, main = flatten(self.runs["branch"]), flatten(self.runs["main"])
        files = read_difference_files(os.path.join(self.dir, "main"))
        theirs, own = fold(files), own_differences(os.path.join(self.dir, "main"), files)
        keys = sorted(set(branch) | set(main))
        for key in keys:
            if excused(key, own):
                continue
            with self.subTest(key):
                self.assertEqual(fact(branch, key), fact(main, key), differs(key, self.ref, theirs))
        # an entry that differs nowhere is dropped, on the fake core's run: the real core's skips the fake-only steps
        # (FAKE_ONLY) and what they leave in later steps (a bell entry), so an entry for them can't show there
        for d in own if not REAL_CORE else ():
            self.assertTrue(any(excused(k, [d]) and fact(branch, k) != fact(main, k) for k in keys),
                            f"{d} is listed in DIFFERENCES but equals main: drop it")


# dmalis/shepherdr#576: Ready's merge queue state after GitHub fails part-way, each case a run of its own (one test
# each, selectable alone). Merge on its own, links optional, the base with a merge queue. QUEUE_OWED: queued at ready;
# ready --issue 7 under GitHub's request limit owes the dequeue; GitHub back, ready --issue "" at the same commit (no
# issue line to add) queues it again; a later tick. FOLLOW_UP_REFUSED: queued at ready, then a must-fix moved to a
# follow-up and ready --issue 7 at the same commit while GitHub refuses that one description edit (only that one: it
# takes the next); then ready again.
QUEUE_OWED = REVIEWED + ("queue-on", "ready", "look-queue-queued", "limit-down", "ready-issue", "look-queue-owed",
                         "limit-up", "ready-unlink", "look-queue-requeued", "tick-again", "look-queue-ticked")
FOLLOW_UP_REFUSED = REVIEWED + ("queue-on", "ready", "follow-up-recorded", "look-queue-queued", "edit-once", "ready-issue",
                                "look-queue-refused", "ready-issue-again", "look-queue-again")


@unittest.skipIf(NEEDS, f"the flow check needs {', '.join(NEEDS)}")
@unittest.skipIf(REAL_CORE, "the #576 cases run on the fakes only")
class QueueAfterAFailure(unittest.TestCase):
    """#576 on this branch. FLOW_ON_BASE=1 runs the same cases and assertions on main (base_ref(), as git archive gives
    it) with this branch's fakes: a before-check by hand, where each case fails at its first wrong state."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="flow-576-")
        cls.tree = ROOT
        if os.environ.get("FLOW_ON_BASE") == "1":
            cls.tree = os.path.join(cls.dir, "main")
            unpack(base_ref(), cls.tree)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, True)

    def run_case(self, name, steps):
        f = Flow(self.tree, name, steps, {"merge": "auto"})
        try:
            out = f.run()
        except BaseException as e:
            raise AssertionError(f"the {name} run failed: {e}\n{f.service_log()}") from e
        finally:
            f.close()
        self.runs = {e["step"]: e for e in out}
        self.trail = json.dumps([(e["step"], e["code"], e["out"][-400:], e["err"][-600:]) for e in out], indent=1)
        return self.runs

    def ran(self, step, code=0):
        e = self.runs[step]
        self.assertEqual(e["code"], code, f"{step}: {e['out']} {e['err']}\n{self.trail}")
        return e

    def queue(self, step):
        return json.loads(self.ran(step)["out"])

    def test_a_successful_ready_survives_the_next_tick(self):
        """A failed ready owed the dequeue (GitHub's request limit); ready --issue "" at the same commit, before any tick,
        settled it before it queued the pull request again; the next tick leaves the new entry, and the task's marker
        agrees with GitHub's queue throughout."""
        self.run_case("queue-owed", QUEUE_OWED)
        q = self.queue("look-queue-queued")
        self.assertEqual(([p["queued"] for p in q["prs"]], q["merge_queued"], q["calls"]), ([True], True, ["body", "merge"]), self.trail)  # #730: its landing record first
        # the GitHub path reached: the issue-link ready failed on the limit, and the dequeue it couldn't do is owed
        e = self.ran("ready-issue", 1)
        self.assertIn("Couldn't add Part of #7 to pull request #1's description", e["err"], self.trail)
        self.assertIn("Herdr takes it out once GitHub answers", e["err"], self.trail)
        q = self.queue("look-queue-owed")
        self.assertEqual((q["state"], bool(q["owed"]), q["merge_queued"], q["auto_merge"]), ("running", True, False, None), q)
        self.assertEqual(([p["queued"] for p in q["prs"]], q["calls"]), ([True], ["body", "merge"]), q)  # still in GitHub's queue
        # GitHub back: the same commit, naming no issue (none to add), Merge on its own
        e = self.ran("ready-unlink")
        self.assertIn("is ready: pull request #1", e["out"], self.trail)
        q = self.queue("look-queue-requeued")
        self.assertFalse(q["owed"], q)  # settled by this ready
        self.assertEqual(q["calls"], ["body", "merge", "dequeue", "merge"], q)  # the old entry out before the new request
        self.assertEqual(([(p["number"], p["state"], p["queued"]) for p in q["prs"]], q["merge_queued"], q["state"]),
                         ([(1, "OPEN", True)], True, "ready"), q)
        queued_at = q["prs"][0]["sha"]
        self.assertEqual(queued_at, q["pushed"], q)
        # the next tick leaves the new entry: no dequeue, no second queue request, the same commit queued
        self.ran("tick-again")
        q = self.queue("look-queue-ticked")
        self.assertEqual(q["calls"], ["body", "merge", "dequeue", "merge"], q)
        self.assertEqual(([(p["number"], p["state"], p["queued"], p["sha"]) for p in q["prs"]], q["merge_queued"], q["owed"]),
                         ([(1, "OPEN", True, queued_at)], True, None), q)

    def test_a_refused_follow_up_edit_takes_it_out_of_the_queue(self):
        """Queued at ready, a must-fix moved to a follow-up, then ready --issue 7 at the same commit while GitHub refuses
        that description edit alone: ready fails on that refusal and keeps nothing of that hand-in (dmalis/shepherdr#635:
        Working until a ready goes through), out of GitHub's queue, and nothing asks for a merge; ready again writes both
        lines first."""
        self.run_case("follow-up-refused", FOLLOW_UP_REFUSED)
        q = self.queue("look-queue-queued")
        self.assertEqual(([p["queued"] for p in q["prs"]], q["merge_queued"], q["calls"]), ([True], True, ["merge"]), self.trail)
        e = self.ran("ready-issue", 1)
        self.assertIn("Couldn't add the follow-up line to pull request #1 (GitHub refused the edit)", e["err"], self.trail)
        q = self.queue("look-queue-refused")
        self.assertEqual(q["calls"], ["merge", "body", "dequeue"], q)  # the GitHub path reached: the edit refused
        self.assertNotIn("Part of #7", q["prs"][0]["body"], q)
        # out of GitHub's queue (nothing owed: GitHub took it out), no merge asked; dmalis/shepherdr#635: nothing of that
        # hand-in kept (its card says what its description says), and Working until a ready goes through
        self.assertEqual(([(p["number"], p["queued"]) for p in q["prs"]], q["owed"]), ([(1, False)], None), q)
        self.assertEqual((q["state"], q["merge_queued"], q["auto_merge"]), ("running", False, None), q)
        self.assertEqual(q["calls"].count("merge"), 1, q)  # no merge asked on that failed hand-in
        self.assertIn("This hand-in wasn't saved", e["err"], self.trail)
        e = self.ran("ready-issue-again")
        self.assertIn("is ready: pull request #1", e["out"], self.trail)
        q = self.queue("look-queue-again")
        [pr] = q["prs"]
        self.assertIn("Part of #7", pr["body"], q)
        self.assertIn("Must-fix moved to a follow-up: #9.", pr["body"], q)
        # the refused hand-in: its one edit (follow-up and Part of #7 lines) refused, then out of the queue, with no edit
        # of its own between; this one: the description first, then queued again under Merge on its own
        self.assertEqual(q["calls"], ["merge", "body", "dequeue", "body", "merge"], q)
        self.assertEqual((pr["number"], pr["queued"], q["merge_queued"]), (1, True, True), q)


def own_differences(main, theirs=None, ours=None):
    """This branch's own DIFFERENCES, one rule whatever the file names (dmalis/shepherdr#521): each file is read on its
    own, and an entry is the branch's when main's copy of that same file doesn't have it word for word (a file new on
    this branch has none). One a merged pull request left behind is main's already, so it neither excuses a new change
    nor fails the next pull request; a branch that changes the same field again rewords its why, or names it in its
    own file. A main from before the folder kept its list in test_flow.py (IN_FILE): an entry that list has word for
    word is main's too. theirs and ours are file-by-file lists (read_difference_files): main's and this branch's."""
    theirs = read_difference_files(main) if theirs is None else theirs
    ours = DIFFERENCE_FILES if ours is None else ours
    old = theirs.get(IN_FILE, {})
    return {k: v for name, entries in sorted(ours.items()) for k, v in entries.items()
            if _today(theirs.get(name, {}).get(k) or "") != v and _today(old.get(k) or "") != v}  # main before 3.2.27: in its older names


def differs(key, ref, theirs):
    """The failure's words for a fact that differs from main. When main's own DIFFERENCES already lists it (this list
    has it word for word, or not at all), that entry is a merged pull request's: it excuses nothing now, and this
    branch rewords it."""
    where = f"{key} differs from main ({(ref or '')[:12]}); "
    listed = [d for d in theirs if excused(key, [d])]
    if listed:
        d = listed[0]
        return (where + f"main's DIFFERENCES already lists {d}, from a merged pull request (\"{theirs[d]}\"), so that "
                "entry is main's and doesn't excuse this branch's change. If this branch changes it again on purpose, "
                "reword that entry's reason in DIFFERENCES, or name it in this branch's own differences file, to say "
                "why this branch does")
    return where + "list it in DIFFERENCES with why, if the change is meant"


class TheComparison(unittest.TestCase):
    """How two runs' facts are told apart, and which main they are compared with: no flow run needed."""

    def test_the_port_is_a_whole_token_and_a_commit_id_holding_its_digits_is_still_a_commit_id(self):
        """dmalis/shepherdr#868: two runs differ in their port, so the port is taken out of a transcript, and a commit id
        that happens to hold its digits became "179618<port>27" in the run that had them: 32 comparisons failed with
        nothing wrong. Commit ids go first, and the port goes only where it stands alone."""
        f = Flow.__new__(Flow)
        f.root, f.tree, f.session, f.port = "/scratch/run", "/scratch/run/tree", "flow-s", 43211
        sha = "17961843211a27"
        said = {"url": "http://127.0.0.1:43211/api/ws", "wait": f"(wait {sha})", "log": f"at {sha}: serving on 43211, not 432110",
                "ref": "tip=1796184321127", sha: "key"}
        self.assertEqual(normal(said, f), {
            "url": "http://127.0.0.1:<port>/api/ws", "wait": "(wait <sha>)", "log": "at <sha>: serving on <port>, not 432110",
            "ref": "tip=<sha>", "<sha>": "key"})
        # the same run on another port reads the same, which is what the comparison needs
        g = Flow.__new__(Flow)
        g.root, g.tree, g.session, g.port = f.root, f.tree, f.session, 51987
        self.assertEqual(normal({"url": "http://127.0.0.1:51987/api/ws", "wait": "(wait 17961851987a27)"}, g),
                         normal({"url": "http://127.0.0.1:43211/api/ws", "wait": f"(wait {sha})"}, f))

    def test_differences_are_one_file_per_pull_request(self):
        """Tasks built side by side each add their own file, so none conflicts with another on rebase; a main from
        before the folder still has its list in test_flow.py, and both count."""
        with tempfile.TemporaryDirectory() as old, tempfile.TemporaryDirectory() as new:
            os.makedirs(os.path.join(old, "test"))
            with open(os.path.join(old, "test", "test_flow.py"), "w") as f:
                f.write('DIFFERENCES = {\n    "busy-status.out": "an old why",\n}\n')
            self.assertEqual(read_differences(old), {"busy-status.out": "an old why"})
            folder = os.path.join(new, *DIFFERENCES_DIR)
            os.makedirs(folder)
            os.makedirs(os.path.join(new, "test"), exist_ok=True)
            for n, entry in (("1.json", {"a.out": "one"}), ("2.json", {"b.err": "two"})):
                with open(os.path.join(folder, n), "w") as f:
                    json.dump(entry, f)
            self.assertEqual(read_differences(new), {"a.out": "one", "b.err": "two"})
            self.assertEqual(read_difference_files(new), {"1.json": {"a.out": "one"}, "2.json": {"b.err": "two"}})
            self.assertEqual(read_difference_files(old), {IN_FILE: {"busy-status.out": "an old why"}})
        self.assertEqual(sorted(DIFFERENCES), sorted(read_differences(ROOT)), "this branch's, from its folder")

    def test_a_key_main_lists_already_says_so(self):
        """A branch that changes a field main's DIFFERENCES already lists (a merged pull request's entry, carried
        word for word) is told the entry is main's and to reword its reason, not to list it again."""
        theirs = {"start.sends.0.argv.32": "an older pull request's why"}
        files = {"reviewer-sockets.json": theirs}
        self.assertEqual(own_differences("/nowhere", files, files), {})
        words = differs("start.sends.0.argv.32", "abcdef1234567890", theirs)
        self.assertIn("main's DIFFERENCES already lists start.sends.0.argv.32", words)
        self.assertIn("an older pull request's why", words)
        self.assertIn("reword that entry's reason", words)
        self.assertIn("(abcdef123456)", words)
        # a shorter key of main's covers it too; one main doesn't list gets the plain words
        self.assertIn("already lists start.sends", differs("start.sends.0.argv.3", "x", {"start.sends": "why"}))
        self.assertIn("list it in DIFFERENCES with why", differs("ready.out", "x", theirs))

    def test_a_new_file_counts_whatever_its_name(self):
        """dmalis/shepherdr#521: a branch's new file naming a key main already lists in another file is the branch's
        own whether its name sorts before main's file or after it (folded by name, "0" lost to main's "m" and "z"
        replaced it). Each file is read on its own, from a real folder on disk."""
        key, mains = "start.sends.0.argv.32", "middle.json"
        for name in ("0-before.json", "z-after.json"):
            with self.subTest(name), tempfile.TemporaryDirectory() as main, tempfile.TemporaryDirectory() as branch:
                for tree, files in ((main, {mains: {key: "main's why"}}),
                                    (branch, {mains: {key: "main's why"}, name: {key: "this branch's why"}})):
                    folder = os.path.join(tree, *DIFFERENCES_DIR)
                    os.makedirs(folder)
                    for n, entry in files.items():
                        with open(os.path.join(folder, n), "w") as f:
                            json.dump(entry, f)
                own = own_differences(main, ours=read_difference_files(branch))
                self.assertEqual(own, {key: "this branch's why"})
                self.assertTrue(excused(key, own))

    def test_own_entries_by_file(self):
        """The other cases of the one rule: an entry main's same file has word for word is main's; one reworded there,
        or added to a file main has, is the branch's; a main from before the folder (its list in test_flow.py) owns
        what that list has word for word, wherever the branch keeps it now."""
        theirs = {"438.json": {"a.out": "why a", "b.out": "why b"}}
        ours = {"438.json": {"a.out": "why a", "b.out": "why b, reworded", "c.out": "why c"}}
        self.assertEqual(own_differences("/nowhere", theirs, ours), {"b.out": "why b, reworded", "c.out": "why c"})
        # the same key and why moved to another file is that file's, so it counts (and fails as equal to main if so)
        self.assertEqual(own_differences("/nowhere", theirs, {"9.json": {"a.out": "why a"}}), {"a.out": "why a"})
        old = {IN_FILE: {"a.out": "why a", "b.out": "why b"}}
        self.assertEqual(own_differences("/nowhere", old, {"438.json": {"a.out": "why a", "b.out": "new"}}), {"b.out": "new"})
        self.assertEqual(own_differences("/nowhere", {}, ours), fold(ours))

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
        """A run's settings turn off every start limit shepherdr-task has (a busy CI runner once queued the start: main's
        Check run 46182907242), so a limit added later is turned off here too."""
        sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
        import shepherdr_task.machine as machine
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


class TheClock(unittest.TestCase):
    """#585: a run's clock (test/flow/clock.py) moves only at each step, by its STEP_MS, and shepherdr-task and the service
    both keep it; without it, the real clock."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="flow-clock-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_it_moves_only_at_a_step(self):
        self.assertIsNone(clock.read(self.dir))
        with unittest.mock.patch.object(clock.time, "time", return_value=1_000_000.0):
            self.assertEqual(clock.now(self.dir), 1_000_000_000, "no clock: the real one")
            clock.step(self.dir)
            self.assertEqual(clock.now(self.dir), 1_000_000_000, "on the real time at its first step")
        with unittest.mock.patch.object(clock.time, "time", return_value=1_000_500.0):
            self.assertEqual(clock.now(self.dir), 1_000_000_000, "still however long a step and its reads take")
            clock.step(self.dir)
            clock.step(self.dir)
            self.assertEqual(clock.now(self.dir), 1_000_000_000 + 2 * clock.STEP_MS, "STEP_MS a step, never the real time")

    def test_wait_for_counts_its_wait_on_it(self):
        """Four cores shared with four busy loops: a wait-for took a real second, and its last line read "after 1 s"
        where main's read "after 0 s" (menu.err). How long it waits stays on the real clock."""
        with open(os.path.join(self.dir, clock.NAME), "w") as f:
            json.dump({"at": 1_000_000_000}, f)
        tree = os.path.join(self.dir, "tree")
        shutil.copytree(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task"),
                        os.path.join(tree, "mods", "tasks", "bin", "shepherdr_task"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        with open(os.path.join(tree, "mods", "tasks", "bin", "shepherdr-task"), "w") as f:
            f.write("import time\nfrom shepherdr_task import helper_wait as w\n"
                    "print(w.time.monotonic(), w.wait_for.__defaults__ == (time.monotonic, time.sleep))\n")
        p = subprocess.run([sys.executable, os.path.join(FLOW, "ht.py"), tree],
                           env={**os.environ, "FLOW_HC_DIR": self.dir}, capture_output=True, text=True)
        self.assertEqual(p.stdout.split(), ["1000000.0", "True"], p.stderr)

    @unittest.skipIf(not shutil.which("bun"), "the service's clock needs bun")
    def test_herdr_task_and_the_service_keep_it(self):
        with open(os.path.join(self.dir, clock.NAME), "w") as f:
            json.dump({"at": 1_000_000_000}, f)
        env = {**os.environ, "FLOW_HC_DIR": self.dir}
        # the service: Date.now() through the preload
        js = os.path.join(self.dir, "now.ts")
        with open(js, "w") as f:
            f.write("console.log(Date.now());\n")
        p = subprocess.run(["bun", "--preload", os.path.join(FLOW, "clock.ts"), js], env=env, capture_output=True, text=True)
        self.assertEqual(int(p.stdout.strip()), 1_000_000_000, p.stderr)
        # shepherdr-task: base.now through ht.py, in a tree whose shepherdr-task prints it
        tree = os.path.join(self.dir, "tree")
        pkg = os.path.join(tree, "mods", "tasks", "bin", "shepherdr_task")
        os.makedirs(pkg)
        for name in ("base.py", "layout.py", "github_ssh.py", "__init__.py"):
            shutil.copy(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", name), pkg)
        with open(os.path.join(tree, "mods", "tasks", "bin", "shepherdr-task"), "w") as f:
            f.write("from shepherdr_task.base import now\nprint(now())\n")
        p = subprocess.run([sys.executable, os.path.join(FLOW, "ht.py"), tree], env=env, capture_output=True, text=True)
        self.assertEqual(int(p.stdout.strip() or 0), 1_000_000_000, p.stderr)
        # without a clock: the real one, in both
        os.remove(os.path.join(self.dir, clock.NAME))
        p = subprocess.run([sys.executable, os.path.join(FLOW, "ht.py"), tree], env=env, capture_output=True, text=True)
        self.assertGreater(int(p.stdout.strip() or 0), 1_700_000_000_000, p.stderr)
        p = subprocess.run(["bun", "--preload", os.path.join(FLOW, "clock.ts"), js], env=env, capture_output=True, text=True)
        self.assertGreater(int(p.stdout.strip() or 0), 1_700_000_000_000, p.stderr)


class TheRunFiles(unittest.TestCase):
    """#585: a run's JSON files are read only once whole (test/flow/whole.py). Another task's run once failed its setup
    on a state file read while it was written; the fakes took half a file for none (no terminals, one passing check)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="flow-files-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def half_then_whole(self, name, data):
        """The file half written now, and whole 0.2 s later, as a writer in place leaves it meanwhile."""
        path = os.path.join(self.dir, name)
        text = json.dumps(data)
        with open(path, "w") as f:
            f.write(text[:len(text) // 2])
        later = threading.Timer(0.2, whole.write, (path, data))
        later.start()
        self.addCleanup(later.join)
        return path

    def fake(self, name, env):
        """test/flow's stand-in by that name, loaded as a module with its run folder in env."""
        import importlib.machinery
        import importlib.util
        with unittest.mock.patch.dict(os.environ, env), unittest.mock.patch.object(sys, "path", [FLOW, *sys.path]):
            loader = importlib.machinery.SourceFileLoader(f"flow_{name}", os.path.join(FLOW, name))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            module = importlib.util.module_from_spec(spec)
            loader.exec_module(module)
        return module

    def test_a_half_written_file_is_read_once_whole(self):
        path = self.half_then_whole("state.json", {"terminals": {"a1": {"address": "a1"}}})
        self.assertEqual(whole.read(path), {"terminals": {"a1": {"address": "a1"}}})

    def test_the_fakes_never_take_half_a_file_for_none(self):
        red = {"rows": [{"__typename": "CheckRun", "name": "lint", "status": "COMPLETED", "conclusion": "FAILURE"}], "required": ["lint"]}
        self.half_then_whole("checks.json", red)
        gh = self.fake("gh", {"FLOW_GH_DIR": self.dir})
        self.assertEqual(gh.checks(), (red["rows"], ["lint"]), "the red check, not the one passing check of no file")
        self.half_then_whole("state.json", {"next": 2, "terminals": {"a1": {"address": "a1"}}})
        hc = self.fake("hc", {"FLOW_HC_DIR": self.dir})
        self.assertEqual(list(hc.read_state()["terminals"]), ["a1"], "the Assistant's terminal, not none")

    def test_a_write_is_whole_at_once(self):
        path = os.path.join(self.dir, "gh.json")
        a, b = {"prs": [{"n": i} for i in range(2000)]}, {"prs": [{"m": i} for i in range(3000)]}
        whole.write(path, a)
        writer = threading.Thread(target=lambda: [whole.write(path, (a, b)[i % 2]) for i in range(200)])
        writer.start()
        seen = []
        while writer.is_alive():
            with open(path) as f:
                seen.append(json.load(f))  # a plain read: never half a file
        writer.join()
        self.assertTrue(seen and all(x in (a, b) for x in seen))

    def test_no_file_or_a_broken_one(self):
        path = os.path.join(self.dir, "docs.json")
        self.assertEqual(whole.read(path, {}), {}, "no file: the default")
        with self.assertRaises(FileNotFoundError):
            whole.read(path)
        with open(path, "w") as f:
            f.write("{")
        with unittest.mock.patch.object(whole, "WAIT_S", 0.1), self.assertRaises(ValueError):
            whole.read(path, {})  # broken for good: a failure, never the default


class TheReads(unittest.TestCase):
    """#585's final check: a step's snapshot comes from a read of the task lists that began after the step and gave the
    service its lists. A read that failed, or came back after the service stopped waiting, fails the step; it was
    counted as come back, and the row from before the step passed as this step's."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="flow-reads-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_the_fake_core_says_how_each_read_ended(self):
        asks = [{"jsonrpc": "2.0", "id": 1, "method": "machine.exec",
                 "params": {"argv": ["sh", "-c", "printf ok # @@shepherdr-task-list@@"], "timeout": 60}},
                {"jsonrpc": "2.0", "id": 2, "method": "machine.exec",
                 "params": {"argv": ["sh", "-c", "true # @@shepherdr-task-list@@"], "on": "elsewhere"}},
                {"jsonrpc": "2.0", "id": 3, "method": "machine.exec", "params": {"argv": ["sh", "-c", "exit 3"], "timeout": 20}}]
        p = subprocess.run([sys.executable, os.path.join(FLOW, "hc"), "connect"], input="".join(json.dumps(a) + "\n" for a in asks),
                           capture_output=True, text=True, timeout=30, env={**os.environ, "FLOW_HC_DIR": self.dir})
        self.assertEqual([("result" in json.loads(x), "error" in json.loads(x)) for x in p.stdout.splitlines()],
                         [(True, False), (False, True), (True, False)], p.stderr)
        f = Flow.__new__(Flow)
        f.hcdir = self.dir
        begun, done, lists_begun, lists = f.reads()
        self.assertEqual((begun, done, lists_begun), (3, 3, 2))
        self.assertEqual([{k: v for k, v in r.items() if k not in ("s", "queued")} for r in lists],
                         [{"code": 0, "lists": True, "limit": 65, "news": True},
                          {"error": "no such machine", "lists": True, "limit": 65}],
                         "only the reads of the task lists, each with how it ended and the service's limit")
        self.assertIsNone(Flow.read_failed(lists[0]))
        self.assertEqual(Flow.read_failed(lists[1]), "no such machine")
        self.assertEqual(Flow.read_failed({"code": 2, "s": 0.1, "limit": 65}), "it exited 2")
        self.assertIn("past the service's 65 s", Flow.read_failed({"code": 0, "s": 70.0, "limit": 65}))

    def test_a_half_written_line_waits_for_the_next_pass(self):
        # #747: reads() parsed a line the fake core was still writing (JSONDecodeError: Unterminated string) and failed
        # a pull request's check: a line without its newline isn't whole yet, and is counted once it is
        calls = os.path.join(self.dir, "calls.jsonl")
        began = json.dumps(["connect", "machine.exec", {"argv": ["sh", "-c"], "lists": True}]) + "\n"
        ended = json.dumps(["connect-done", "machine.exec", {"code": 0, "lists": True, "s": 0.1, "limit": 65}]) + "\n"
        half = len(ended) // 2
        with open(calls, "w") as out:
            out.write(began + ended[:half])
        f = Flow.__new__(Flow)
        f.hcdir = self.dir
        self.assertEqual(f.reads(), (1, 0, 1, []), "only the whole line")
        with open(calls, "a") as out:
            out.write(ended[half:])
        self.assertEqual(f.reads(), (1, 1, 1, [{"code": 0, "lists": True, "s": 0.1, "limit": 65}]), "both, once it is whole")
        # the other logs' readers skip it the same way, and a whole line that is broken still fails
        with open(calls, "a") as out:
            out.write(began[:half])
        self.assertEqual(len(whole.rows(calls)), 2)
        with open(calls, "a") as out:
            out.write("not json\n")
        with self.assertRaises(ValueError):
            whole.rows(calls)

    def test_the_fakes_write_each_line_in_one_call(self):
        # a line bigger than any buffer (a long brief sent to an agent) still goes out in one write, under the log's lock
        log = os.path.join(self.dir, "sends.jsonl")
        entry = {"to": "w1", "text": "x" * 200_000}
        real = os.write
        with unittest.mock.patch("os.write", side_effect=real) as writes:
            whole.append(log, entry, sort_keys=True)
            whole.append(log, entry, sort_keys=True)
        self.assertEqual(writes.call_count, 2, "one write per line")
        self.assertEqual(whole.rows(log), [entry, entry])

    def step(self, ended, out_before=False, again=False, slow_baseline=False):
        """fresh() on a stand-in page (its first snapshot, "probed" to each probe, then the one it takes) while the
        service's read of the task lists ends this way 0.2 s after the page opens (after fresh() took its baseline, as
        the step's read begins after the step: #665); out_before: one more, begun before the step, came back whole
        meanwhile; again: the read's answer started one more read, logged by the time the first probe is answered;
        slow_baseline: fresh()'s baseline takes 0.4 s, as on a slow runner. The probes the page answered are counted
        in its folder's probes file."""
        f = Flow.__new__(Flow)
        f.hcdir, f.data, f.port, f.name, f.at = self.dir, self.dir, 1, "case", "reviewed"
        f.env = lambda: dict(os.environ)
        f.service_log = lambda: "(its log)"
        calls = os.path.join(self.dir, "calls.jsonl")
        with open(calls, "w") as out:
            out.write(json.dumps(["connect", "machine.exec", {"argv": ["sh", "-c"], "lists": True}]) + "\n")
            out.write(json.dumps(["connect-done", "machine.exec", {"code": 0, "lists": True, "s": 0.1, "limit": 65}]) + "\n")
            if out_before:
                out.write(json.dumps(["connect", "machine.exec", {"argv": ["sh", "-c"], "lists": True}]) + "\n")

        def read_ends():
            with open(calls, "a") as out:
                if out_before:
                    out.write(json.dumps(["connect-done", "machine.exec", {"code": 0, "lists": True, "s": 0.1, "limit": 65}]) + "\n")
                    return
                out.write(json.dumps(["connect", "machine.exec", {"argv": ["sh", "-c"], "lists": True}]) + "\n")
                if ended:
                    out.write(json.dumps(["connect-done", "machine.exec", {"lists": True, "limit": 65, **ended}]) + "\n")
        later = threading.Timer(0.2, read_ends)
        self.addCleanup(lambda: later.is_alive() and later.join())
        if slow_baseline:
            reads = f.reads
            calls_made = []

            def slow_reads():
                if not calls_made:
                    time.sleep(0.4)
                calls_made.append(1)
                return reads()
            f.reads = slow_reads
        more = json.dumps(["connect", "machine.exec", {"argv": ["sh", "-c"], "lists": True}]) + "\n" + json.dumps(
            ["connect-done", "machine.exec", {"code": 0, "lists": True, "s": 0.1, "limit": 65}])
        if again:
            with open(os.path.join(self.dir, "again"), "w") as out:
                out.write(more + "\n")
        page = ('echo \'{"tasks": ["before"]}\'; while read c; do case "$c" in '
                f'probe) echo . >> "{self.dir}/probes"; [ -f "{self.dir}/again" ] && cat "{self.dir}/again" >> "{calls}" '
                f'&& rm "{self.dir}/again"; echo probed;; '
                'take) echo \'{"tasks": ["after"]}\'; exit;; esac; done')
        real = subprocess.Popen

        def open_page(argv, **kw):
            later.start()  # the page opens after fresh() took its baseline: the read it starts begins after it
            return real(["sh", "-c", page], **kw)
        with unittest.mock.patch.object(subprocess, "Popen", open_page), \
                unittest.mock.patch.object(sys.modules[__name__], "READ_LIMIT", 2):
            snap, self.current = f.fresh()
            return snap

    def probes(self):
        with open(os.path.join(self.dir, "probes")) as f:
            return len(f.read().split())

    def test_a_whole_read_gives_the_snapshot_built_after_it(self):
        self.assertEqual(self.step({"code": 0, "s": 0.1}), {"tasks": ["after"]})
        self.assertEqual(self.probes(), 1)

    def test_a_read_its_answer_started_is_waited_for(self):
        """One core shared with twelve busy loops: the service took the read's answer late, and the read it then
        started was the one its snapshot came from; the snapshot before it lacked the reviewed step's review."""
        self.assertEqual(self.step({"code": 0, "s": 0.1}, again=True), {"tasks": ["after"]})
        self.assertEqual(self.probes(), 2, "probed again once that read came back")

    def test_a_failed_read_fails_its_step(self):
        with self.assertRaisesRegex(AssertionError, r"case, at its reviewed step: .* failed: the call timed out"):
            self.step({"error": "the call timed out", "s": 0.1})

    def test_a_read_the_service_gave_up_on_fails_its_step(self):
        with self.assertRaisesRegex(AssertionError, r"reviewed step: .* failed: it came back after 66.0 s"):
            self.step({"code": 0, "s": 66.0})

    def test_a_read_begun_before_the_step_is_not_its_read(self):
        """It read the lists as they were before the step, however late it came back (one starved core: the reviewed
        step's row without its review, the before-step read taken for the step's)."""
        with self.assertRaisesRegex(AssertionError, r"reviewed step: the service's read of the task lists hadn't come back"):
            self.step(None, out_before=True)

    def test_a_read_that_never_comes_back_fails_its_step(self):
        with self.assertRaisesRegex(AssertionError, r"reviewed step: the service's read of the task lists hadn't come back"):
            self.step(None)

    def test_a_read_queued_behind_a_slow_call_counts_from_its_send(self):
        """#665: the service's limit starts when it sends a read; the fake core timed it from when it began it. A read
        queued behind a slow call ran out of the service's time while logged as whole and in time, and the row from
        before the step passed. Forced: both sent at once, the first 6.2 s long, the read's limit 6 s (its timeout 1)."""
        asks = [{"jsonrpc": "2.0", "id": 1, "method": "machine.exec", "params": {"argv": ["sh", "-c", "sleep 6.2"], "timeout": 30}},
                {"jsonrpc": "2.0", "id": 2, "method": "machine.exec",
                 "params": {"argv": ["sh", "-c", "printf ok # @@shepherdr-task-list@@"], "timeout": 1}}]
        p = subprocess.run([sys.executable, os.path.join(FLOW, "hc"), "connect"], input="".join(json.dumps(a) + "\n" for a in asks),
                           capture_output=True, text=True, timeout=60, env={**os.environ, "FLOW_HC_DIR": self.dir})
        self.assertEqual(['"result"' in x for x in p.stdout.splitlines()], [True, True], p.stderr)
        f = Flow.__new__(Flow)
        f.hcdir = self.dir
        (read,) = f.reads()[3]
        self.assertEqual((read["code"], read["limit"]), (0, 6))
        self.assertGreaterEqual(read["s"], 6.2, "its seconds count from when the service sent it")
        self.assertGreaterEqual(read["queued"], 6.1, "most of them behind the slow call")
        self.assertRegex(Flow.read_failed(read), r"came back after [\d.]+ s \([\d.]+ s of it behind other calls\), past the service's 6 s")
        with self.assertRaisesRegex(AssertionError, r"case, at its reviewed step: the service's read of the task lists failed: "
                                                    r"it came back after"):
            self.step({k: v for k, v in read.items() if k != "lists"})

    def test_the_fake_core_says_whether_a_read_had_news_for_the_service(self):
        """#665: the core can't see when the service sent a read, so a read the service gave up on before it reached the
        core passes as in time. What the service applied shows in its next read's arguments (the lists it holds, with
        their stamps): forced, one read the service gave up on, the same read again, then one after it applied that."""
        script = 'printf "a.json\\t1:5\\n{}\\n@@shepherdr-task-list@@\\n"  # @@shepherdr-task-list@@'
        held = ["a.json\t1:5\tx"]

        def ask(n, have):
            return {"jsonrpc": "2.0", "id": n, "method": "machine.exec", "params": {"argv": ["sh", "-c", script, "sh", "py", *have]}}
        asks = [ask(1, []), ask(2, []), ask(3, held), ask(4, ["a.json\t1:4\tx"])]
        p = subprocess.run([sys.executable, os.path.join(FLOW, "hc"), "connect"], input="".join(json.dumps(a) + "\n" for a in asks),
                           capture_output=True, text=True, timeout=30, env={**os.environ, "FLOW_HC_DIR": self.dir})
        self.assertEqual(len(p.stdout.splitlines()), 4, p.stderr)
        f = Flow.__new__(Flow)
        f.hcdir = self.dir
        self.assertEqual([r["news"] for r in f.reads()[3]], [True, True, False, True],
                         "news until the service holds the list as the store has it, and again once the store moves on")

    def test_a_read_with_news_gives_a_snapshot_not_yet_current(self):
        self.assertEqual(self.step({"code": 0, "s": 0.1, "news": True}), {"tasks": ["after"]})
        self.assertFalse(self.current)
        self.step({"code": 0, "s": 0.1, "news": False})
        self.assertTrue(self.current, "the service already held what the store has: it applied every read before")

    def settle(self, looks):
        """settled() on these (snapshot, current) looks in turn, the run's clock and waits stood still: the snapshot
        it returned, and how many looks it took."""
        f = Flow.__new__(Flow)
        f.hcdir, f.name, f.at = self.dir, "case", "reviewed"
        f.service_log = lambda: "(its log)"
        given = iter(looks)
        taken = []
        f.fresh = lambda: (taken.append(1), next(given))[1]
        clock = iter(range(0, 10 ** 6, 10))
        with unittest.mock.patch.object(time, "sleep", lambda s: None), \
                unittest.mock.patch.object(time, "time", lambda: next(clock)):
            return f.settled("a step no case names"), len(taken)

    def test_a_step_settles_only_on_a_current_snapshot(self):
        """#665: the step's own read came back to the core in time, but the service had given up on it; its snapshot
        still showed the row from before the step. The look after it found the same news again."""
        row = lambda says: {"tasks": [{"name": TITLE, "state": "working", "status": says}]}
        snap, looks = self.settle([(row("before"), False), (row("after"), False), (row("after"), True), (row("later"), True)])
        self.assertEqual((snap["tasks"][0]["status"], looks), ("after", 3))

    def test_a_step_with_no_current_snapshot_fails(self):
        with self.assertRaisesRegex(AssertionError, r"case, at its reviewed step: the service never showed it had applied"):
            self.settle([({"tasks": []}, False)] * 50)

    def test_a_read_near_the_limit_may_have_been_given_up_on(self):
        self.assertIn("too near the service's 65 s", Flow.read_failed({"code": 0, "s": 64.6, "limit": 65}))
        self.assertIsNone(Flow.read_failed({"code": 0, "s": 64.4, "limit": 65}))

    def test_the_steps_read_is_started_after_the_baseline(self):
        """#665: the stand-in read started 0.2 s after step() began, before fresh() took its baseline: on a slow runner
        the baseline already counted it, and the step waited for a read that never came. Forced: a 0.4 s baseline."""
        self.assertEqual(self.step({"code": 0, "s": 0.1}, slow_baseline=True), {"tasks": ["after"]})

    @unittest.skipIf(not shutil.which("bun"), "snapshot.ts needs bun")
    def test_a_big_snapshot_read_late_comes_whole(self):
        """bdb2c39efe: snapshot.ts exited right after printing, and a pipe holds 64 KB: a bigger snapshot a busy test
        read late was cut there, and setUpClass failed on half a snapshot. A stand-in service socket sends 1 MB."""
        server = os.path.join(self.dir, "service.ts")
        with open(server, "w") as f:
            f.write('const big = { tasks: Array.from({ length: 20000 }, (_, i) => ({ id: i, sub: "x".repeat(40) })) };\n'
                    'const s = Bun.serve({ port: 0, hostname: "127.0.0.1", fetch: (req, s) => (s.upgrade(req) ? undefined : '
                    'new Response("no", { status: 400 })), websocket: { open(ws) { ws.send(JSON.stringify({ type: "snapshot", '
                    'snapshot: big })); }, message() {} } });\nconsole.log(s.port);\n')
        token = os.path.join(self.dir, "token")
        with open(token, "w") as f:
            f.write("t")
        srv = subprocess.Popen(["bun", server], stdout=subprocess.PIPE, text=True)
        self.addCleanup(srv.wait)
        self.addCleanup(srv.kill)
        port = srv.stdout.readline().strip()
        look = subprocess.Popen(["bun", os.path.join(FLOW, "snapshot.ts"), port, token, "20"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        time.sleep(1.5)  # read late, as a busy test does
        out, err = look.communicate(timeout=30)
        self.assertEqual(look.returncode, 0, err)
        self.assertEqual(len(json.loads(out)["tasks"]), 20000, f"{len(out)} bytes")

    def following(self, opened, message):
        """A following snapshot.ts on a stand-in service: `opened` and `message` are the bodies of its socket's open(ws)
        and message(ws, m) (m parsed), with snap(n) a whole snapshot {n}. It answers pings as service/live.ts does,
        after `message`. The look, past its first snapshot."""
        server = os.path.join(self.dir, "service.ts")
        with open(server, "w") as f:
            f.write('const snap = (n) => JSON.stringify({ type: "snapshot", snapshot: { n } });\n'
                    'const s = Bun.serve({ port: 0, hostname: "127.0.0.1", fetch: (req, s) => (s.upgrade(req) ? undefined : '
                    f'new Response("{{}}")), websocket: {{ open(ws) {{ {opened} }}, message(ws, raw) {{ const m = JSON.parse('
                    f'String(raw)); {message}; if (m.type === "ping") ws.send(JSON.stringify({{ type: "pong", at: m.at ?? null }})); '
                    '} } });\nconsole.log(s.port);\n')
        token = os.path.join(self.dir, "token")
        with open(token, "w") as f:
            f.write("t")
        srv = subprocess.Popen(["bun", server], stdout=subprocess.PIPE, text=True)
        self.addCleanup(srv.wait)
        self.addCleanup(srv.kill)
        port = srv.stdout.readline().strip()
        look = subprocess.Popen(["bun", os.path.join(FLOW, "snapshot.ts"), port, token, "20", "follow"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(look.wait)
        self.addCleanup(look.kill)
        self.assertEqual(json.loads(look.stdout.readline()), {"n": "first"})
        return look

    def take(self, look):
        """The look probes, then takes: the snapshot it printed."""
        look.stdin.write("probe\n")
        look.stdin.flush()
        self.assertEqual(look.stdout.readline(), "probed\n", look.poll() is not None and look.stderr.read())
        look.stdin.write("take\n")
        look.stdin.flush()
        out = look.stdout.readline()
        self.assertTrue(out, look.poll() is not None and look.stderr.read())
        return json.loads(out)

    @unittest.skipIf(not shutil.which("bun"), "snapshot.ts needs bun")
    def test_a_resync_takes_its_own_reply_not_one_in_flight(self):
        """#665: "take" waited for the next whole snapshot after its resync, and one the service had sent before it read
        the resync (a change it couldn't send as a patch) passed as the reply. Forced: the stand-in sends one in flight
        just before it answers the page's first message after the first snapshot."""
        look = self.following('ws.send(snap("first"))',
                              'if (!globalThis.flew) { globalThis.flew = true; ws.send(snap("in flight")); } '
                              'if (m.type === "resync") ws.send(snap("asked"))')
        self.assertEqual(self.take(look), {"n": "asked"})

    @unittest.skipIf(not shutil.which("bun"), "snapshot.ts needs bun")
    def test_a_following_look_gives_only_the_snapshot_it_asked_for(self):
        """One core shared with twelve busy loops: a change the service couldn't send as a patch came as a whole
        snapshot, the look took it for its answer and ended, and the step's probe met a broken pipe. A stand-in service
        sends one unasked between the first and the one asked for."""
        look = self.following('ws.send(snap("first")); setTimeout(() => ws.send(snap("unasked")), 100)',
                              'if (m.type === "resync") ws.send(snap("asked"))')
        time.sleep(0.5)  # the unasked one has come
        self.assertEqual(self.take(look), {"n": "asked"})


class OneCase(unittest.TestCase):
    """FLOW_CASE=<name>[,<name>] runs only those of FlowCheck's runs, to try one by hand (a task once wrote its own script
    for it); unset, every run."""
    runs = [("branch", "/b"), ("main", "/m"), ("typed", "/b")]

    def test_unset_runs_every_case(self):
        self.assertEqual(chosen(self.runs, []), self.runs)

    def test_named_cases_run_alone_in_their_order(self):
        self.assertEqual(chosen(self.runs, ["typed", "branch"]), [("branch", "/b"), ("typed", "/b")])

    def test_a_name_no_run_has_fails(self):
        with self.assertRaisesRegex(AssertionError, r"FLOW_CASE names no run tpyed: the runs are branch, main, typed"):
            chosen(self.runs, ["tpyed"])

    def test_a_test_reading_a_run_not_chosen_is_skipped(self):
        ran = NotRun(branch=[1])
        self.assertEqual(ran["branch"], [1])
        self.assertIsNone(ran.get("main"))
        with self.assertRaisesRegex(unittest.SkipTest, r"the main run wasn't chosen \(FLOW_CASE\)"):
            ran["main"]


class OneRetryOnATimeout(unittest.TestCase):
    """#1185: a run whose step's command timed out is run once more; nothing else is."""

    def attempts(self, *outcomes, steps=(), say=None):
        """once_more_on_timeout over attempts that end as outcomes say (an exception to raise, or a value to return), the
        steps each had finished (steps: one list per attempt): (the value or error it ends in, how many attempts ran,
        what was said)"""
        said, ran = [], []

        def attempt():
            o = outcomes[len(ran)]
            ran.append(o)
            if isinstance(o, BaseException):
                raise o
            return o

        def tell(e):
            said.append(e)
            if say:
                say(e)
        try:
            end = once_more_on_timeout(attempt, tell, lambda: steps[len(ran) - 1] if steps else [])
        except BaseException as e:  # noqa: BLE001
            end = e
        return end, len(ran), said

    def timeout(self):
        return subprocess.TimeoutExpired(["shepherdr-task", "tick"], 120)

    def test_a_run_that_passes_runs_once_and_says_nothing(self):
        self.assertEqual(self.attempts("ok"), ("ok", 1, []))

    def test_a_timeout_runs_it_once_more_and_says_so(self):
        first = self.timeout()
        self.assertEqual(self.attempts(first, "ok"), ("ok", 2, [first]))

    def test_a_second_timeout_fails_the_run(self):
        first, second = self.timeout(), self.timeout()
        self.assertEqual(self.attempts(first, second), (second, 2, [first]))

    def test_any_other_failure_fails_at_once(self):
        wrong = AssertionError("the delete run found the card missing")
        self.assertEqual(self.attempts(wrong, "ok"), (wrong, 1, []))

    def test_a_retry_may_not_hide_a_step_that_had_failed(self):
        """#1185's review: the first attempt's round ended exit 1 and its next step timed out; the retry's round passed
        and the tests read only the retry's results"""
        first = self.timeout()
        end, ran, said = self.attempts(first, "ok", steps=[[("add", 0), ("round", 1)], [("add", 0), ("round", 0), ("checks", 0)]])
        self.assertIsInstance(end, AssertionError)
        self.assertRegex(str(end), r"round step ended with exit code 1 and the retry's with 0")
        self.assertEqual((ran, said), (2, [first]))

    def test_a_retry_that_ends_its_steps_as_the_first_did_stands(self):
        first = self.timeout()
        self.assertEqual(self.attempts(first, "ok", steps=[[("add", 0), ("round", 1)], [("add", 0), ("round", 1), ("checks", 0)]]),
                         ("ok", 2, [first]))

    def test_a_clean_up_that_failed_stops_the_retry(self):
        def failed(e):
            raise AssertionError("clean-up failed")
        first = self.timeout()
        end, ran, said = self.attempts(first, "ok", say=failed)
        self.assertEqual((str(end), ran), ("clean-up failed", 1))

    def test_a_failure_after_a_timeout_is_the_second_ones(self):
        first, wrong = self.timeout(), AssertionError("it never answered")
        self.assertEqual(self.attempts(first, wrong), (wrong, 2, [first]))


class AfterTheMerge(unittest.TestCase):
    """The install after Accept's merge (tools/pipeline issues, the "Install each merge" run): each failure B2 fixed,
    as a case. The flow's path ends at the merge, so these replay its next step on test/tools/test_issues.py's scratch
    repo and fake gh: the merged pull request names no issue."""

    def scenario(self):
        sys.path.insert(0, os.path.join(ROOT, "test", "tools"))
        import test_issues
        world = test_issues.Owners("test_owner_of")
        world.setUp()
        self.addCleanup(world.doCleanups)
        return world

    def test_a_fix_to_a_patchs_own_files_finds_its_issue(self):
        """#403: a fix to start_after.py (a carried patch's file) was listed as unlinked and an issue opened by hand."""
        gh, out = self.scenario().run_prs(61)
        self.assertEqual((out["inferred"], out["unlinked"]), ([{"pr": 61, "issues": [12, 17]}], []))
        self.assertTrue(gh.prs[61]["body"].endswith("Part of #12\nPart of #17\n"))

    def test_a_skills_only_merge_ships_nothing(self):
        """#375: a .claude/skills change was counted as Shepherdr code and would get a patch issue."""
        _, out = self.scenario().run_prs(64)
        self.assertEqual(out["unlinked"], [])

    def test_red_ci_names_the_merge_never_a_count_of_installs(self):
        """Feedback 0a72ec49c3: "CI on main failed after 18 installs of 3.2.22, 3.2.25" read like 18 failed installs."""
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        from sync import merged
        g = {"state": "red", "by": "b" * 40, "title": "A3: one merge guard", "pr": 537, "merged": 1795955600}
        said = merged.red_words((("check", "b" * 40),), [("1" * 40, {"names": {"check": g}, "version": "3.2.22"})] * 18,
                                None)
        self.assertTrue(said.startswith("Main has been red since “A3: one merge guard” (#537) merged at "), said)
        self.assertNotIn("installs of", said)


class SnapshotReadWhole(unittest.TestCase):
    """bdb2c39efe: test/flow/snapshot.ts exited the moment it wrote, and a snapshot bigger than a pipe holds, read late
    by a busy test, came out cut ("Unterminated string" in Flow.look). Here a stand-in for the service's /api/ws sends
    one snapshot of 2 MB, and the output is read slowly, as a loaded machine would."""

    def serve(self, message):
        """A one-connection WebSocket server on a free port that sends `message` as one text frame, then waits for the
        client to go. Its port."""
        import base64
        import hashlib
        import socket
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        self.addCleanup(srv.close)

        def answer():
            conn, _ = srv.accept()
            with conn:
                head = b""
                while b"\r\n\r\n" not in head:
                    head += conn.recv(4096)
                key = re.search(rb"(?i)sec-websocket-key:\s*(\S+)", head).group(1)
                accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
                conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                             b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n")
                body = message.encode()
                conn.sendall(b"\x81\x7f" + len(body).to_bytes(8, "big") + body)
                with contextlib.suppress(OSError):
                    while conn.recv(4096):
                        pass
        threading.Thread(target=answer, daemon=True).start()
        return srv.getsockname()[1]

    def test_a_snapshot_bigger_than_a_pipe_is_printed_whole(self):
        snapshot = {"tasks": [{"id": f"T-{i}", "title": "x" * 1000} for i in range(2000)]}
        port = self.serve(json.dumps({"type": "snapshot", "snapshot": snapshot}))
        with tempfile.TemporaryDirectory() as tmp:
            token = os.path.join(tmp, "token")
            with open(token, "w") as f:
                f.write("t\n")
            with subprocess.Popen(["bun", os.path.join(FLOW, "snapshot.ts"), str(port), token],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
                # one deadline for the slow read and the exit: a script that keeps its stdout open is killed, which
                # ends the read
                deadline = threading.Timer(30, p.kill)
                deadline.start()
                self.addCleanup(deadline.cancel)
                time.sleep(1)  # the script has written what the pipe holds, and tried the rest
                out = b""
                while chunk := p.stdout.read1(16384):
                    out += chunk
                    time.sleep(0.002)
                code = p.wait()
                deadline.cancel()
                err = p.stderr.read().decode()
        self.assertEqual(code, 0, err)
        self.assertGreater(len(out), 2_000_000)
        self.assertEqual(json.loads(out), snapshot)


if __name__ == "__main__":
    unittest.main()
