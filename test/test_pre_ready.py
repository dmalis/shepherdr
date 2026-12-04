"""The pre-ready checks (dmalis/shepherdr#897): a repo's `tools/pre-ready` is the one list of the checks its pull
request must pass on GitHub anyway; ready runs it first (shepherdr_task/pre_ready.py) and refuses with its words, and
check.yml runs the same file. Real programs run in scratch folders; nothing here touches GitHub or the install."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from memory_ports import MemoryForge  # noqa: E402
from shepherdr_task import pre_ready  # noqa: E402

PY = sys.executable
SCRIPT = os.path.join(ROOT, pre_ready.FILE)


def the_list():
    """This repo's executable, as a module (it has no .py to import by)."""
    spec = importlib.util.spec_from_loader("pre_ready_list", importlib.machinery.SourceFileLoader("pre_ready_list", SCRIPT))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LIST = the_list()


def check(id, code, **more):
    """A check that runs a one-line Python program: it prints and exits as `code` says."""
    return {"id": id, "title": f"title of {id}", "run": [PY, "-c", code, *more.pop("args", [])], **more}


def put(root, rel, text, mode=None):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def git_repo(self):
        for cmd in (["init", "-q", "-b", "main"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "b"]):
            subprocess.run(["git", *cmd], cwd=self.root, check=True, capture_output=True)


class RunningChecks(Scratch):
    def run_checks(self, *checks, **kw):
        return LIST.run(list(checks), self.root, **kw)

    def test_passing_and_failing_checks_say_their_own_words(self):
        ran, _ = self.run_checks(check("small", "print('ok')"),
                                 check("size", "import sys; print('code 1210 over the ceiling 1084 by 126', file=sys.stderr); sys.exit(1)"))
        self.assertEqual([(r["id"], r["ok"]) for r in ran], [("small", True), ("size", False)])
        self.assertIn("code 1210 over the ceiling 1084 by 126", ran[1]["output"])

    def test_a_program_that_is_not_there_fails_naming_it(self):
        ran, _ = self.run_checks({"id": "gone", "title": "needs a tool", "run": ["no-such-tool-here", "--x"]})
        self.assertFalse(ran[0]["ok"])
        self.assertIn("no-such-tool-here", ran[0]["output"])

    def test_a_check_that_hangs_fails_and_is_stopped(self):
        ran, _ = self.run_checks(check("slow", "import time; time.sleep(30)"), timeout=1)
        self.assertFalse(ran[0]["ok"])
        self.assertIn("didn't finish", ran[0]["output"])

    def test_only_the_named_checks_run(self):
        ran, _ = self.run_checks(check("a", "import sys; sys.exit(1)"), check("b", "pass"), only=["b"])
        self.assertEqual([r["id"] for r in ran], ["b"])


class Values(Scratch):
    """The placeholders: {base}, {branch} and {title}."""

    def seen(self, **given):
        out = os.path.join(self.root, "argv.json")
        ran, _ = LIST.run([check("show", "import json, sys; json.dump(sys.argv[2:], open(sys.argv[1], 'w'))",
                                 args=[out, "--not-above", "{base}", "--pr={branch}", "--title={title}"])], self.root, **given)
        self.assertTrue(ran[0]["ok"], ran)
        with open(out) as f:
            return json.load(f)

    def test_values_go_into_the_arguments(self):
        self.assertEqual(self.seen(base="refs/heads/main", branch="task/x", title="Fix it"),
                         ["--not-above", "refs/heads/main", "--pr=task/x", "--title=Fix it"])

    def test_an_argument_with_no_value_is_left_out(self):
        self.assertEqual(self.seen(base="abc"), ["--not-above", "abc"])

    def test_a_check_that_needs_a_base_is_skipped_without_one_and_said(self):
        out = os.path.join(self.root, "ran")
        marker = "import sys; open(sys.argv[1], 'w').write('x')"
        for base in (None, "", "0" * 40):
            ran, skipped = LIST.run([check("needs", marker, args=[out, "{base}"], needs=["base"]),
                                     check("free", marker, args=[out + "-free"])], self.root, base=base)
            self.assertEqual(([r["id"] for r in ran], skipped), (["free"], ["needs"]))
        self.assertFalse(os.path.exists(out))
        self.assertTrue(os.path.exists(out + "-free"))


class Prepare(Scratch):
    """A check that needs something made first (the first screen's needs the built app) says how."""

    def test_prepare_runs_first_and_a_failing_one_fails_the_check(self):
        mark = os.path.join(self.root, "made")
        make = [[PY, "-c", "import sys; open(sys.argv[1], 'w').write('x')", mark]]
        ran, _ = LIST.run([check("built", "import os, sys; sys.exit(0 if os.path.exists(sys.argv[1]) else 1)", args=[mark], prepare=make)], self.root)
        self.assertTrue(ran[0]["ok"])
        ran, _ = LIST.run([check("built", "pass", prepare=[[PY, "-c", "import sys; print('no room on disk'); sys.exit(3)"]])], self.root)
        self.assertFalse(ran[0]["ok"])
        self.assertIn("no room on disk", ran[0]["output"])

    def test_without_prepare_a_built_tree_is_taken_as_it_is(self):
        """GitHub's own build job built it already: the same list, read without its prepare step."""
        mark = os.path.join(self.root, "made")
        ran, _ = LIST.run([check("built", "pass", prepare=[[PY, "-c", "import sys; open(sys.argv[1], 'w').write('x')", mark]])], self.root,
                          prepare=False)
        self.assertTrue(ran[0]["ok"])
        self.assertFalse(os.path.exists(mark))


def forge_with(*prs):
    """GitHub in memory with these pull requests of o/r, each open from task/fix-it into main unless it says else."""
    return MemoryForge(prs=[{"repo": "o/r", "number": 7, "state": "OPEN", "title": "Fix it", "headRefName": "task/fix-it",
                             "baseRefName": "main", **p} for p in prs])


class ReadyAsksIt(Scratch):
    """ready's side: it reads what GitHub's run will (the pull request's base, head branch and title, through the GitHub
    port), makes the merged tree and runs the list there by its own path, as CI does, and refuses with what the list
    printed. Where it can't tell what CI would say, it goes on and says why in one line. A repo has a bare origin."""

    class S:
        def __init__(self, folder):
            self.loc = {"folder": folder, "kind": "folder"}   # no GitHub repo of its own: a task's pull request names it

        def ref(self, t):
            return "SD-1"

    def git(self, *args, cwd=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd or self.root, check=True,
                              capture_output=True, text=True).stdout.strip()

    def setUp(self):
        super().setUp()
        self.origin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.origin, True)
        self.git("init", "-q", "--bare", "-b", "main", self.origin)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", self.origin)
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "task/fix-it")
        self.out = os.path.join(self.root, "argv.out")

    def list_on(self, branch, body):
        """The list, a python program, committed on `branch` (and pushed when it is main)."""
        here = self.git("rev-parse", "--abbrev-ref", "HEAD")
        self.git("checkout", "-q", branch)
        put(self.root, pre_ready.FILE, "#!/usr/bin/env python3\n" + body, 0o755)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "its list")
        if branch == "main":
            self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", here)

    def writes_argv(self):
        return f"import sys\nopen({self.out!r}, 'w').write('\\n'.join(sys.argv[1:]))\n"

    def said(self, forge=None, **task):
        """refusal() -> (the words that refuse, what it said on stderr, the task)."""
        t = {"branch": "task/fix-it", "title": "SD-1: Fix it", **task}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = pre_ready.refusal(self.S(self.root), t, self.root, forge or forge_with())
        return got, err.getvalue(), t

    def went_on(self, why, forge=None, **task):
        """Not refused, nothing run, and one line that says why -> the task."""
        got, err, t = self.said(forge, **task)
        self.assertIsNone(got)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn(why, err)
        self.assertIn("GitHub's run checks it", err)
        self.assertFalse(os.path.exists(self.out), "the list didn't run")
        self.assertNotIn("pre-ready-", self.git("worktree", "list"))
        return t

    def argv(self):
        with open(self.out) as f:
            return f.read().split("\n")

    def refusal(self, forge=None, **task):
        return self.said(forge, **task)[0]

    def test_a_repo_without_one_or_without_a_remote_is_unaffected(self):
        self.assertIsNone(self.refusal())
        self.list_on("task/fix-it", "raise SystemExit(1)\n")
        self.git("remote", "remove", "origin")   # nothing for GitHub's run to be matched to
        self.assertIsNone(self.refusal())

    def test_it_gets_the_fetched_base_commit_the_branch_and_the_title_and_passing_goes_on(self):
        self.list_on("task/fix-it", self.writes_argv())
        self.assertIsNone(self.refusal())
        self.assertEqual(self.argv(), ["--base", self.git("rev-parse", "origin/main"), "--branch", "task/fix-it", "--title", "Fix it"])

    def test_the_base_is_the_remote_s_commit_never_a_local_main_ahead_of_it_or_a_stale_tracking_ref(self):
        self.list_on("task/fix-it", self.writes_argv())
        clone = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, clone, True)
        self.git("clone", "-q", self.origin, clone + "/c")
        self.git("commit", "-q", "--allow-empty", "-m", "published since", cwd=clone + "/c")
        self.git("push", "-q", "origin", "main", cwd=clone + "/c")   # origin/main here is stale now
        self.git("checkout", "-q", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "never published")
        self.git("checkout", "-q", "task/fix-it")
        self.assertIsNone(self.refusal())
        self.assertEqual(self.argv()[1], self.git("--git-dir", self.origin, "rev-parse", "main"))
        self.assertNotEqual(self.argv()[1], self.git("rev-parse", "main"))

    def test_a_base_that_cannot_be_fetched_goes_on_and_says_why(self):
        self.list_on("task/fix-it", self.writes_argv())
        self.git("remote", "set-url", "origin", os.path.join(self.origin, "gone"))
        self.went_on("couldn't fetch main")

    def test_the_list_runs_by_its_own_path_in_the_merged_tree_as_ci_runs_it(self):
        """Not handed to python: whatever its first line names runs it, and its folder holds the merged files."""
        put(self.root, pre_ready.FILE, f"#!/bin/sh\nprintf '%s\\n' \"$0\" \"$(pwd -P)\" mine* theirs* > {self.out}\n", 0o755)
        put(self.root, "mine.txt", "x")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "a shell list")
        self.git("checkout", "-q", "main")
        put(self.root, "theirs.txt", "x")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "theirs")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "task/fix-it")
        self.assertIsNone(self.refusal())
        path, folder, *seen = self.argv()[:4]
        self.assertEqual(path, os.path.join(folder, pre_ready.FILE) if os.path.isabs(path) else pre_ready.FILE)
        self.assertNotEqual(folder, os.path.realpath(self.root))
        self.assertEqual(seen, ["mine.txt", "theirs.txt"])
        self.assertNotIn("pre-ready-", self.git("worktree", "list"))

    def test_an_open_pull_requests_own_base_branch_and_title_are_the_ones_checked(self):
        """Retargeted on GitHub, retitled, or one it took whose head is another branch."""
        self.git("push", "-q", "origin", "main:release")
        clone = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, clone, True)
        self.git("clone", "-q", "-b", "release", self.origin, clone + "/c")
        self.git("commit", "-q", "--allow-empty", "-m", "on release", cwd=clone + "/c")
        self.git("push", "-q", "origin", "release", cwd=clone + "/c")
        self.list_on("task/fix-it", self.writes_argv())
        forge = forge_with({"title": "Layer 3b: Rebuild", "headRefName": "layer-3b/rebuild", "baseRefName": "release"})
        self.assertIsNone(self.refusal(forge, pr={"number": 7, "repo": "o/r", "taken": True, "branch": "layer-3b/rebuild"}))
        self.assertEqual(self.argv(), ["--base", self.git("--git-dir", self.origin, "rev-parse", "release"),
                                       "--branch", "layer-3b/rebuild", "--title", "Layer 3b: Rebuild"])

    def test_a_pull_request_ready_would_adopt_is_the_one_checked(self):
        """Opened by hand or by its agent, the task not knowing it yet: ready adopts it after the push."""
        self.list_on("task/fix-it", self.writes_argv())
        with mock.patch("shepherdr_task.github.github", lambda s: "o/r"):
            self.assertIsNone(self.refusal(forge_with({"title": "Opened by hand"})))
            self.assertEqual(self.argv()[3:], ["task/fix-it", "--title", "Opened by hand"])
            self.assertIsNone(self.refusal(forge_with()))
            self.assertIsNone(self.refusal(MemoryForge()))   # none open: ready opens one with the task's own
            self.assertEqual(self.argv()[3:], ["task/fix-it", "--title", "Fix it"])

    def test_a_closed_pull_request_is_replaced_by_one_with_the_tasks_own(self):
        self.list_on("task/fix-it", self.writes_argv())
        for state in ("CLOSED", "MERGED"):
            self.assertIsNone(self.refusal(forge_with({"state": state, "title": "Old"}), pr={"number": 7, "repo": "o/r"}))
            self.assertEqual(self.argv()[3:], ["task/fix-it", "--title", "Fix it"])

    def test_a_pull_request_github_cannot_show_goes_on_and_says_why(self):
        self.list_on("task/fix-it", self.writes_argv())
        forge = forge_with({})
        forge.limited = True
        self.went_on("GitHub couldn't be asked about its pull request", forge, pr={"number": 7, "repo": "o/r"})

    def test_a_title_this_hand_in_changes_is_not_yet_the_one_githubs_run_reads(self):
        """ready edits the title after its push, so the run that push starts still reads the old one."""
        self.list_on("task/fix-it", self.writes_argv())
        pr = {"number": 7, "repo": "o/r"}
        self.went_on("title", forge_with({}), pr=pr, pr_title="Layer 3b: Better", pr_title_new=True)
        # the same title as GitHub has is no change
        self.assertIsNone(self.refusal(forge_with({"title": "Layer 3b: Better"}), pr=pr, pr_title="Layer 3b: Better", pr_title_new=True))
        self.assertEqual(self.argv()[-1], "Layer 3b: Better")
        # none opened yet: it opens with the new one
        os.remove(self.out)
        self.assertIsNone(self.refusal(pr_title="Layer 3b: Better", pr_title_new=True))
        self.assertEqual(self.argv()[-1], "Layer 3b: Better")

    def test_the_base_is_fetched_from_where_ready_pushes(self):
        """A push URL of its own: the pull request and its base are there, not where the remote fetches from."""
        pushed = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, pushed, True)
        self.git("clone", "-q", "--bare", self.origin, pushed + "/r.git")
        clone = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, clone, True)
        self.git("clone", "-q", pushed + "/r.git", clone + "/c")
        self.git("commit", "-q", "--allow-empty", "-m", "only there", cwd=clone + "/c")
        self.git("push", "-q", "origin", "main", cwd=clone + "/c")
        self.git("remote", "set-url", "--push", "origin", pushed + "/r.git")
        self.list_on("task/fix-it", self.writes_argv())
        self.assertIsNone(self.refusal())
        self.assertEqual(self.argv()[1], self.git("--git-dir", pushed + "/r.git", "rev-parse", "main"))

    def test_a_check_that_outlasts_the_deadline_is_stopped_whole_and_ready_goes_on(self):
        """This repo's own list, whose checks run in process groups of their own: none is left running."""
        pid = os.path.join(self.root, "pid.out")
        put(self.root, pre_ready.FILE, open(SCRIPT).read(), 0o755)
        put(self.root, "test/ratchet.py", f"import os, time\nopen({pid!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "a slow check")
        with mock.patch.object(pre_ready, "DEADLINE", 3, create=True):
            self.went_on("didn't finish")
        with open(pid) as f:
            child = int(f.read())
        for _ in range(50):
            try:
                with open(f"/proc/{child}/stat") as f:
                    if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                        break
            except OSError:
                break
            time.sleep(0.1)
        else:
            os.kill(child, 9)
            self.fail("the check's own command outlived ready's deadline")

    def test_an_error_inside_the_check_never_stops_ready(self):
        self.list_on("task/fix-it", "raise SystemExit(0)\n")
        os.chmod(os.path.join(self.root, pre_ready.FILE), 0o644)
        self.git("commit", "-q", "-am", "not executable")
        self.went_on("couldn't run pre-ready")
        with mock.patch.object(tempfile, "mkdtemp", side_effect=OSError(28, "No space left on device")):
            self.went_on("No space left on device")

    def test_output_that_is_not_utf8_keeps_its_numbers(self):
        self.list_on("task/fix-it", "import sys\nsys.stdout.buffer.write(b'\\xff\\xfe 99203 over\\n')\nraise SystemExit(1)\n")
        self.assertIn("99203 over", self.refusal())

    def test_a_branch_without_a_list_whose_base_is_gone_from_the_remote_has_nothing_to_check(self):
        """#389's repo: the base branch no longer exists on origin. With no list on the branch there is none to look for: as before."""
        self.git("remote", "set-url", "origin", os.path.join(self.origin, "gone"))
        self.assertIsNone(self.refusal())

    def test_a_list_that_main_has_and_the_branch_lacks_is_the_one_that_runs(self):
        self.list_on("main", "print('main has numbers: 99203 over'); raise SystemExit(1)\n")
        self.assertFalse(os.path.exists(os.path.join(self.root, pre_ready.FILE)))
        self.assertIn("main has numbers: 99203 over", self.refusal())

    def test_a_failure_refuses_with_its_numbers_and_nothing_is_handed_in(self):
        self.list_on("task/fix-it", "print('mods/tasks 43349 over its ceiling 43022')\nprint('delete code, the ceiling never rises')\nraise SystemExit(1)\n")
        said = self.refusal()
        self.assertIn("mods/tasks 43349 over its ceiling 43022", said)
        self.assertIn("delete code, the ceiling never rises", said)
        self.assertIn("Nothing was handed in", said)

    def test_a_long_output_carries_its_end(self):
        self.list_on("task/fix-it", "for i in range(3000):\n    print('line', i)\nraise SystemExit(1)\n")
        said = self.refusal()
        self.assertIn("line 2999", said)
        self.assertNotIn("line 3\n", said)

    def test_ready_asks_before_it_asks_for_a_review_round_s_worth_of_work(self):
        """The wiring: hand_in.cmd_ready refuses on it ahead of the vision and review refusals."""
        import inspect
        from shepherdr_task import hand_in
        src = inspect.getsource(hand_in.cmd_ready)
        self.assertIn("pre_ready.refusal(s, t, wt)", src)   # the real GitHub port by default
        self.assertIn("or sized or", src[src.index("refused = unmoved"):src.index("vision.ready_refusal(")])
        self.assertLess(src.index("or sized or"), src.index("review_records.refusal("))


class AtTheMerge(Scratch):
    """dmalis/shepherdr#934 (layer 8): two pull requests each passed the list against their own base and went over the
    ceiling together. The Merge gate's hold lets a merge go only on a run of the commit it merges on the base commit
    GitHub shows now; the scheduler runs it again, and a failure there is its worker's. ReadyAsksIt's scratch repo."""
    _r = ReadyAsksIt
    S, git, list_on, refusal, said, went_on = _r.S, _r.git, _r.list_on, _r.refusal, _r.said, _r.went_on

    def setUp(self):   # ReadyAsksIt's scratch repo with a bare origin (its own setUp calls super())
        Scratch.setUp(self)
        self.origin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.origin, True)
        self.git("init", "-q", "--bare", "-b", "main", self.origin)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", self.origin)
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "task/fix-it")
        self.out = os.path.join(self.root, "argv.out")
        self.forge = forge_with({})
    del _r
    # fails when the base commit it is merged with carries too-big (another task's merge since)
    BODY = ("import subprocess, sys\nbase = sys.argv[sys.argv.index('--base') + 1]\n"
            "big = subprocess.run(['git', 'cat-file', '-e', base + ':too-big']).returncode == 0\n"
            "print('mods/tasks 43349 over its ceiling 43022' if big else 'under')\nraise SystemExit(1 if big else 0)\n")

    def store(self, t):
        s = self.S(self.root)
        s.data, s.dirty = {"tasks": [t]}, False
        return s

    def another_merge(self):
        """Another task's change lands on GitHub's main: -> its new commit."""
        clone = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, clone, True)
        self.git("clone", "-q", self.origin, clone + "/c")
        put(clone + "/c", "too-big", "x")
        self.git("add", ".", cwd=clone + "/c")
        self.git("commit", "-q", "-m", "another task", cwd=clone + "/c")
        self.git("push", "-q", "origin", "main", cwd=clone + "/c")
        return self.git("--git-dir", self.origin, "rev-parse", "main")

    def test_a_merge_waits_for_its_checks_on_the_bases_newest_commit_and_a_failure_is_its_workers(self):
        self.list_on("task/fix-it", self.BODY)
        t = {"branch": "task/fix-it", "title": "SD-1: Fix it", "state": "ready", "pr": {"number": 7, "repo": "o/r"},
             "worktree": self.root, "auto_merge": "checks"}
        self.assertIsNone(pre_ready.refusal(self.S(self.root), t, self.root, self.forge), "ready: it passes against its base")
        head, base = self.git("rev-parse", "HEAD"), self.git("--git-dir", self.origin, "rev-parse", "main")
        self.assertIsNone(pre_ready.hold(t, head, base), "merged on the base it was checked on: go")
        newest = self.another_merge()
        said = pre_ready.hold(t, head, newest)
        self.assertTrue(pre_ready.waits(said), "main moved: it waits for a run there")
        self.assertEqual(t[pre_ready.OWED], {"head": head, "base": newest})
        s = self.store(t)
        pre_ready.run_owed(s, forge=self.forge)
        self.assertNotIn(pre_ready.OWED, t)
        said = pre_ready.hold(t, head, newest)
        self.assertFalse(pre_ready.waits(said), "a failure is no wait: its worker's")
        self.assertIn("mods/tasks 43349 over its ceiling 43022", said)
        self.assertIn("Rebase onto main", said)
        from shepherdr_task.merge_gate import merge_waits
        self.assertFalse(merge_waits(said))
        self.assertTrue(merge_waits(pre_ready.AGAIN))

    def merge_time_run(self, body):
        """Ready passes; main moves; the scheduler's run at the merge runs `body` instead. -> (task, head, newest)."""
        self.list_on("task/fix-it", "raise SystemExit(0)\n")
        t = {"branch": "task/fix-it", "title": "SD-1: Fix it", "state": "ready", "pr": {"number": 7, "repo": "o/r"},
             "worktree": self.root, "auto_merge": "checks"}
        self.assertIsNone(pre_ready.refusal(self.S(self.root), t, self.root, self.forge))
        head, newest = self.git("rev-parse", "HEAD"), self.another_merge()
        self.list_on("task/fix-it", body)
        head = self.git("rev-parse", "HEAD")
        self.assertTrue(pre_ready.waits(pre_ready.hold(t, head, newest)))
        pre_ready.run_owed(self.store(t), forge=self.forge)
        return t, head, newest

    def test_a_failure_that_prints_only_to_stderr_still_fails_with_its_words(self):
        """Review round 1: a list that exits non-zero printing nothing on stdout never clears the gate."""
        t, head, newest = self.merge_time_run("import sys\nsys.stderr.write('Traceback: boom on the new base')\nraise SystemExit(2)\n")
        said = pre_ready.hold(t, head, newest)
        self.assertFalse(pre_ready.waits(said))
        self.assertIn("Traceback: boom on the new base", said)

    def test_a_commit_made_while_it_runs_never_gets_its_answer(self):
        """Review round 1: the commit checked is pinned before the run; one made meanwhile gets no result, so its merge
        still waits for a run of its own."""
        t, head, newest = self.merge_time_run(f"import subprocess\nsubprocess.run(['git', '-C', {self.root!r}, '-c', 'user.name=t', "
                                              "'-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'meanwhile'])\n")
        later = self.git("rev-parse", "HEAD")
        self.assertNotEqual(later, head)
        self.assertTrue(pre_ready.waits(pre_ready.hold(t, later, newest)), "no answer given to it")

    def test_a_hand_in_ready_could_not_check_after_an_earlier_run_is_checked_before_its_merge(self):
        """Its title changes in this hand-in: nothing runs at ready, and the old run's answer isn't taken for this one."""
        self.list_on("task/fix-it", self.BODY)
        t = {"branch": "task/fix-it", "title": "SD-1: Fix it", "state": "ready", "pr": {"number": 7, "repo": "o/r"},
             "worktree": self.root, "auto_merge": "checks"}
        self.assertIsNone(pre_ready.refusal(self.S(self.root), t, self.root, self.forge))
        head, base = self.git("rev-parse", "HEAD"), self.git("--git-dir", self.origin, "rev-parse", "main")
        t.update(head=head, pr_title="Another", pr_title_new=True)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(pre_ready.refusal(self.S(self.root), t, self.root, self.forge))
        self.assertTrue(pre_ready.waits(pre_ready.hold(t, head, base)))
        # at the merge nothing is pushed: GitHub's title is the one read
        pre_ready.run_owed(self.store(t), forge=self.forge)
        self.assertIsNone(pre_ready.hold(t, head, base))

    def test_a_run_owed_that_cannot_be_made_now_is_tried_again(self):
        self.list_on("task/fix-it", self.BODY)
        t = {"branch": "task/fix-it", "title": "SD-1: Fix it", "state": "ready", "pr": {"number": 7, "repo": "o/r"},
             "worktree": self.root, "auto_merge": "checks"}
        self.assertIsNone(pre_ready.refusal(self.S(self.root), t, self.root, self.forge))
        head, newest = self.git("rev-parse", "HEAD"), self.another_merge()
        self.assertTrue(pre_ready.waits(pre_ready.hold(t, head, newest)))
        self.forge.limited = True
        pre_ready.run_owed(self.store(t), forge=self.forge)
        self.assertEqual(t[pre_ready.OWED], {"head": head, "base": newest})

    def test_a_task_from_before_or_a_repo_without_the_list_is_as_it_was(self):
        t = {"branch": "task/fix-it", "title": "SD-1: Fix it"}
        self.assertIsNone(pre_ready.refusal(self.S(self.root), t, self.root))
        self.assertNotIn(pre_ready.KEY, t)
        self.assertIsNone(pre_ready.hold(t, "a" * 40, "b" * 40))


class ThePullRequestAsGithubWillSeeIt(Scratch):
    """`--pr`: the head branch and title the ratchet is told are the pull request's own when it stays open, and the task's when
    this hand-in opens a new one in place of a closed or merged one."""

    def gh(self, state):
        path = os.path.join(self.root, f"gh-{state}")
        put(self.root, os.path.basename(path), "#!/bin/sh\necho '{\"state\":\"%s\",\"title\":\"Layer 3b: Rebuild\",\"headRefName\":\"layer-3b/rebuild\"}'\n" % state, 0o755)
        return path

    def test_an_open_one_is_its_own_in_both_directions(self):
        self.assertEqual(LIST.pull_request(self.gh("OPEN"), 7, "flow/shop", "task/fix-it", "Fix it"), ("layer-3b/rebuild", "Layer 3b: Rebuild", None))

    def test_a_closed_or_merged_one_is_replaced_by_one_with_the_task_s_own(self):
        for state in ("CLOSED", "MERGED"):
            self.assertEqual(LIST.pull_request(self.gh(state), 7, "flow/shop", "task/fix-it", "Fix it"), ("task/fix-it", "Fix it", None))

    def test_one_that_cannot_be_read_says_why_and_stops_the_run(self):
        put(self.root, "gh-down", "#!/bin/sh\necho 'HTTP 503' >&2\nexit 1\n", 0o755)
        gone = os.path.join(self.root, "gh-down")
        self.assertEqual(LIST.pull_request(gone, 7, "flow/shop", "task/fix-it", "Fix it"), (None, None, "HTTP 503"))
        import contextlib
        import io
        from unittest import mock
        out = io.StringIO()
        with mock.patch.object(LIST, "ROOT", self.root), contextlib.redirect_stdout(out):
            code = LIST.main(["--pr", "7", "--repo", "flow/shop", "--gh", gone, "--branch", "task/fix-it", "--title", "Fix it"])
        self.assertEqual(code, 1)
        self.assertIn("couldn't read pull request #7 from GitHub (HTTP 503)", out.getvalue())


class ThisRepo(unittest.TestCase):
    """This repo's own list: the two size checks, the same ones check.yml names, in a file both read."""

    def test_the_size_checks_are_there_as_check_yml_ran_them(self):
        got = {c["id"]: c for c in LIST.CHECKS}
        self.assertEqual(got["ratchet-ceiling"]["run"], ["python3", "test/ratchet.py", "--not-above", "{base}", "--pr={branch}", "--title={title}"])
        self.assertEqual(got["ratchet-ceiling"]["needs"], ["base"])
        self.assertEqual(got["ratchet-counts"]["run"], ["python3", "test/ratchet.py"])
        self.assertEqual(got["first-screen"]["run"], ["bun", "web/first-screen.ts"])
        self.assertIn(["bun", "run", "build"], got["first-screen"]["prepare"])

    def test_it_is_an_executable_file(self):
        self.assertTrue(os.stat(SCRIPT).st_mode & stat.S_IXUSR)

    def test_check_yml_runs_the_list_and_keeps_no_copy_of_its_commands(self):
        with open(os.path.join(ROOT, ".github", "workflows", "check.yml")) as f:
            yml = f.read()
        self.assertEqual(re.findall(r"run: tools/pre-ready(.*)", yml),
                         [" --only first-screen --prepare-only", " --only first-screen --no-prepare",
                          ' --only ratchet-ceiling --only ratchet-counts --no-prepare --base "$RATCHET_BASE" --branch "$RATCHET_BRANCH" --title "$RATCHET_TITLE"'])
        for copy in ("test/ratchet.py --not-above", "bun web/first-screen.ts"):
            self.assertNotIn(copy, yml)


class TheRatchetOver(Scratch):
    """The real list on the real ratchet, in a scratch repo whose main has a lower ceiling than its branch."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, "test"))
        shutil.copy(os.path.join(ROOT, "test", "ratchet.py"), os.path.join(self.root, "test", "ratchet.py"))
        ceiling = {"ceiling": {t: {"code": 10, "duplicated": 0} for t in ("mods/tasks", "service", "core", "web", "total")}}
        put(self.root, "test/ratchet.json", json.dumps(ceiling))
        put(self.root, "service/a.ts", "export const a = 1\n" * 3)
        put(self.root, pre_ready.FILE, open(SCRIPT).read(), 0o755)
        self.origin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.origin, True)
        for cmd in (["init", "-q", "--bare", "-b", "main", self.origin], ["init", "-q", "-b", "main"], ["add", "."],
                    ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base"], ["remote", "add", "origin", self.origin],
                    ["push", "-q", "origin", "main"], ["checkout", "-q", "-b", "task/x"]):
            subprocess.run(["git", *cmd], cwd=self.root, check=True, capture_output=True)

    def ask(self):
        """As ready does, after the work is committed: a clean copy holds committed work only, as GitHub's checkout does."""
        for cmd in (["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "work"]):
            subprocess.run(["git", *cmd], cwd=self.root, check=True, capture_output=True)
        return pre_ready.refusal(ReadyAsksIt.S(self.root), {"branch": "task/x", "title": "Fix it"}, self.root)

    def test_a_ceiling_above_main_s_refuses_with_the_check_s_own_words(self):
        with open(os.path.join(self.root, "test", "ratchet.json")) as f:
            data = json.load(f)
        data["ceiling"]["total"]["code"] = 140
        put(self.root, "test/ratchet.json", json.dumps(data))
        said = self.ask()
        self.assertIn("The code-size ceiling was not raised", said)
        self.assertIn("the ceiling is raised by", said)

    def test_counts_over_the_ceiling_refuse_with_the_numbers(self):
        put(self.root, "service/b.ts", "".join(f"export const v{i} = {i}\n" for i in range(40)))
        said = self.ask()
        self.assertIn("The code is not above the code-size ceiling", said)
        self.assertIn("Above the ceiling by", said)

    def test_below_both_the_two_ratchet_checks_pass(self):
        r = subprocess.run([os.path.join(self.root, pre_ready.FILE), "--base", "refs/heads/main", "--branch", "task/x", "--title", "Fix it",
                            "--only", "ratchet-ceiling", "--only", "ratchet-counts"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("ok: The code-size ceiling was not raised", r.stdout)


class TheListsWords(Scratch):
    """What the list prints, as a caller that keeps only the end of it reads it."""

    def main(self, *checks, args=()):
        import contextlib
        import io
        from unittest import mock
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(LIST, "CHECKS", list(checks)), mock.patch.object(LIST, "ROOT", self.root), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = LIST.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_each_failed_check_s_numbers_come_last_whatever_another_one_printed_after_them(self):
        code, out, _ = self.main(
            check("ratchet", "print('numbers: 99203 over the ceiling 99186'); print('delete code, the ceiling never rises'); raise SystemExit(1)"),
            check("build", "print('\\n'.join('build error %d' % i for i in range(65))); raise SystemExit(1)"))
        self.assertEqual(code, 1)
        last = "\n".join(out.strip().splitlines()[-100:])
        self.assertIn("numbers: 99203 over the ceiling 99186", last)
        self.assertIn("delete code, the ceiling never rises", last)
        self.assertIn("build error 64", last)

    def test_a_check_skipped_for_want_of_a_base_is_said_on_stderr_and_passing_still_exits_0(self):
        code, out, err = self.main(check("needs", "pass", needs=["base"]), check("free", "pass"))
        self.assertEqual(code, 0)
        self.assertIn("not run, with no base to compare with: needs", err)
        self.assertNotIn("not run", out)

    def test_steps_prints_githubs_calls_and_the_bases_it_runs_for(self):
        code, out, _ = self.main(args=["--steps"])
        self.assertEqual((code, json.loads(out)), (0, {"bases": LIST.BASES, "calls": LIST.STEPS}))

    def test_a_program_missing_here_is_no_failure_and_exits_127_naming_it_last(self):
        code, out, _ = self.main({"id": "gone", "title": "needs a tool", "run": ["no-such-tool-here", "--x"]}, check("free", "pass"))
        self.assertEqual(code, 127)
        self.assertNotIn("FAILED", out)
        self.assertEqual(out.strip().splitlines()[-1], "couldn't run no-such-tool-here --x on this machine")

    def test_a_tree_that_could_not_be_made_here_is_no_failure_either(self):
        """A prepare command failing (a package download): the check wasn't made, so it didn't fail."""
        code, out, _ = self.main(check("built", "raise SystemExit(1)", prepare=[[PY, "-c", "raise SystemExit(1)"]]))
        self.assertEqual(code, 127)
        self.assertNotIn("FAILED", out)

    def test_a_failure_beside_a_missing_program_still_fails(self):
        code, out, _ = self.main({"id": "gone", "title": "t", "run": ["no-such-tool-here"]}, check("bad", "raise SystemExit(1)"))
        self.assertEqual(code, 1)
        self.assertIn("FAILED: title of bad", out)

    def test_prepare_only_makes_the_tree_and_runs_no_check(self):
        mark = os.path.join(self.root, "made")
        code, out, _ = self.main(check("built", "raise SystemExit(1)", prepare=[[PY, "-c", "import sys; open(sys.argv[1], 'w').write('x')", mark]]),
                                 check("other", "raise SystemExit(1)"), args=["--prepare-only"])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(mark))
        self.assertIn("Made ready for: title of built", out)


class Merged(Scratch):
    """GitHub checks a pull request as a clean checkout of it merged with its base: so does `--merged`."""

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=self.root, check=True,
                              capture_output=True, text=True).stdout

    def commit(self, name, text="x\n"):
        put(self.root, name, text)
        self.git("add", ".")
        self.git("commit", "-q", "-m", name)

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        self.commit("base.txt")
        self.git("checkout", "-q", "-b", "task")
        self.commit("mine.txt")
        self.git("checkout", "-q", "main")
        self.commit("theirs.txt")
        self.git("checkout", "-q", "task")

    def files(self, path):
        return sorted(f for f in os.listdir(path) if f.endswith(".txt"))

    def test_a_branch_behind_its_base_is_checked_with_the_base_in_it_and_left_as_it_was(self):
        path, why = LIST.snapshot(self.root, "main")
        self.assertEqual((self.files(path), why), (["base.txt", "mine.txt", "theirs.txt"], None))
        self.assertEqual(self.files(self.root), ["base.txt", "mine.txt"])
        LIST.drop(self.root, path)
        self.assertFalse(os.path.exists(path))
        self.assertNotIn("pre-ready-", self.git("worktree", "list"))

    def test_only_what_is_committed_is_in_it_as_on_github(self):
        put(self.root, "untracked.txt", "x\n")
        for base in ("main", None, "", "0" * 40):
            path, _ = LIST.snapshot(self.root, base)
            self.assertEqual(self.files(path)[:2], ["base.txt", "mine.txt"])
            self.assertNotIn("untracked.txt", self.files(path))
            self.assertEqual("theirs.txt" in self.files(path), base == "main")
            LIST.drop(self.root, path)

    def test_a_base_in_it_already_is_not_merged_again(self):
        self.git("merge", "-q", "--no-edit", "main")
        head = self.git("rev-parse", "HEAD")
        path, _ = LIST.snapshot(self.root, "main")
        self.assertEqual(subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True).stdout, head)
        LIST.drop(self.root, path)

    def test_what_cannot_be_made_is_said_and_leaves_no_scratch_copy(self):
        self.git("checkout", "-q", "main")
        self.commit("clash.txt", "theirs\n")
        self.git("checkout", "-q", "task")
        self.commit("clash.txt", "mine\n")
        for base in ("main", "no-such-ref"):
            path, why = LIST.snapshot(self.root, base)
            self.assertIsNone(path)
            self.assertTrue(why.startswith("git "), why)
        self.assertNotIn("pre-ready-", self.git("worktree", "list"))

    def run_merged(self, base):
        import contextlib
        import io
        from unittest import mock
        out = io.StringIO()
        with mock.patch.object(LIST, "ROOT", self.root), contextlib.redirect_stdout(out):
            code = LIST.main(["--merged", "--base", base])
        return code, out.getvalue()

    def test_the_merged_trees_own_list_runs_in_a_clean_copy_and_says_which_tree_it_was(self):
        """The base changed the list after the branch left it (its first-screen command, say): ready runs the base's version,
        not the branch's, though the branch's is the one in the folder it was started from."""
        self.root = tempfile.mkdtemp()   # a repo of its own: the list is in the common ancestor, passing
        self.addCleanup(shutil.rmtree, self.root, True)
        self.git("init", "-q", "-b", "main")
        put(self.root, pre_ready.FILE, "#!/usr/bin/env python3\nprint('the old list')\n", 0o755)
        self.commit("base.txt")
        self.git("checkout", "-q", "-b", "task")
        self.commit("mine.txt")
        self.git("checkout", "-q", "main")
        put(self.root, pre_ready.FILE, "#!/usr/bin/env python3\nimport glob\nprint(\"the base's list sees\", *sorted(glob.glob('*.txt')))\nraise SystemExit(3)\n", 0o755)
        self.commit("theirs.txt")
        self.git("checkout", "-q", "task")
        put(self.root, "untracked.txt", "x\n")
        code, out = self.run_merged("main")
        self.assertEqual(code, 3)
        self.assertIn("the base's list sees base.txt mine.txt theirs.txt", out)
        self.assertNotIn("the old list", out)
        self.assertEqual(out.strip().splitlines()[-1], "(checked on this branch merged with main, in a clean copy, as GitHub does)")

    def test_a_tree_that_cannot_be_made_is_a_refusal_not_a_pass(self):
        code, out = self.run_merged("no-such-ref")
        self.assertEqual(code, 1)
        self.assertIn("couldn't make the merged tree", out)


class ReadyCommand(unittest.TestCase):
    """The real `shepherdr-task ready` in a throwaway Shepherdr (test/harness.py), in a repo that keeps this repo's own list
    and ratchet, a stand-in for bun that says what the first screen weighs: it refuses for each check, goes on when they
    pass, and a repo without a list is handed in as before."""

    CEILING = {"ceiling": {t: {"code": 10, "duplicated": 0} for t in ("mods/tasks", "service", "core", "web", "total")}}

    def setUp(self):
        import harness
        self.th = harness.Throwaway(name="presized", settings={"tasks": {"merge": "auto", "proof": False}})
        self.addCleanup(self.th.close)
        put(self.th.bin, "bun", "#!/bin/sh\n[ \"$1\" = web/first-screen.ts ] && [ -e web/over ] && { echo 'the first screen is 3.1 kB over its budget'; exit 1; }\nexit 0\n", 0o755)
        self.n = 0

    def repo(self, with_list=True):
        self.n += 1
        repo = self.th.repo(f"sized{self.n}", github=True)
        if with_list:
            put(repo, "test/ratchet.py", open(os.path.join(ROOT, "test", "ratchet.py")).read())
            put(repo, "test/ratchet.json", json.dumps(self.CEILING))
            put(repo, "service/a.ts", "export const a = 1\n" * 3)
            put(repo, "web/first-screen.ts", "// stood in for by the bun on PATH\n")
            put(repo, pre_ready.FILE, open(SCRIPT).read(), 0o755)
        if with_list:
            self.git(repo, "add", "-A")
            self.git(repo, "commit", "-q", "-m", "its checks")
            self.git(repo, "push", "-q", "origin", "main")
        return repo

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.th.env(), check=True, capture_output=True, text=True).stdout

    def task(self, repo):
        a = self.th.add_assistant(f"sp{self.n}", address=f"a{self.n}", cwd=repo)
        r = self.th.ht("add", "Sized", "--prompt", "Do it.", "--json", cwd=repo, terminal=a)
        self.assertEqual(r["code"], 0, r["err"])
        r = self.th.ht("start", "1", cwd=repo, terminal=a)
        self.assertEqual(r["code"], 0, r["err"])
        return self.th.tasks()[0]["worktree"]

    def commit(self, wt, files):
        for name, text in files.items():
            put(wt, name, text)
        self.git(wt, "add", "-A")
        self.git(wt, "commit", "-q", "-m", "Work")

    def ready(self, wt):
        return self.th.ht("ready", "1", "--summary", "Shipped", "--json", cwd=wt)

    def on_remote(self, branch):
        return branch in self.git(self.th.gh_remote, "branch", "--list", branch)

    def refused(self, wt, *words):
        r = self.ready(wt)
        self.assertNotEqual(r["code"], 0, r["out"])
        for w in words:
            self.assertIn(w, r["out"] + r["err"])
        self.assertIn("Nothing was handed in", r["out"] + r["err"])
        [t] = self.th.tasks()
        self.assertEqual(t["state"], "running")
        self.assertFalse(self.on_remote(t["branch"]), "nothing pushed")
        return t

    def test_a_ceiling_raised_is_refused_with_the_ratchets_words(self):
        wt = self.task(self.repo())
        self.commit(wt, {"test/ratchet.json": json.dumps({"ceiling": {t: {"code": 140, "duplicated": 0} for t in self.CEILING["ceiling"]}})})
        self.refused(wt, "The code-size ceiling was not raised", "the ceiling is raised by")

    def test_counts_over_the_ceiling_are_refused_with_the_numbers(self):
        wt = self.task(self.repo())
        self.commit(wt, {"service/b.ts": "".join(f"export const v{i} = {i}\n" for i in range(40))})
        self.refused(wt, "The code is not above the code-size ceiling", "Above the ceiling by")

    def test_a_first_screen_over_its_budget_is_refused_with_its_words(self):
        wt = self.task(self.repo())
        self.commit(wt, {"web/over": ""})
        self.refused(wt, "The first screen's script is under its budget", "the first screen is 3.1 kB over its budget")

    def test_two_changes_each_under_the_ceiling_and_together_over_it_are_refused_on_the_merged_tree(self):
        repo = self.repo()
        wt = self.task(repo)
        self.commit(wt, {"service/mine.ts": "export const m = 1\n" * 6})   # 9 lines of 10: passes alone
        self.commit(repo, {"service/theirs.ts": "export const t = 1\n" * 6})
        self.git(repo, "push", "-q", "origin", "main")
        self.refused(wt, "Above the ceiling by", "in a clean copy, as GitHub does")

    def test_a_branch_under_every_check_is_handed_in(self):
        wt = self.task(self.repo())
        self.commit(wt, {"service/b.ts": "export const b = 1\n" * 2})
        r = self.ready(wt)
        self.assertEqual(r["code"], 0, r["err"])
        self.assertTrue(self.on_remote(self.th.tasks()[0]["branch"]) or self.th.tasks()[0]["state"] == "done", r["out"])

    def test_the_base_is_the_one_github_has_never_a_local_main_ahead_of_it(self):
        repo = self.repo()
        wt = self.task(repo)
        self.commit(wt, {"service/mine.ts": "export const m = 1\n" * 6})   # 9 of 10 lines
        self.commit(repo, {"service/theirs.ts": "export const t = 1\n" * 6})   # on local main only, never pushed
        r = self.ready(wt)
        self.assertEqual(r["code"], 0, r["out"] + r["err"])

    def test_a_list_that_main_gained_after_the_task_branched_is_the_one_that_runs(self):
        repo = self.repo(with_list=False)   # the task starts from a main without it
        wt = self.task(repo)
        self.commit(wt, {"service/b.ts": "".join(f"export const v{i} = {i}\n" for i in range(40))})
        for name, text in (("test/ratchet.py", open(os.path.join(ROOT, "test", "ratchet.py")).read()),
                           ("test/ratchet.json", json.dumps(self.CEILING)), (pre_ready.FILE, open(SCRIPT).read())):
            put(repo, name, text, 0o755 if name == pre_ready.FILE else None)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "its checks")
        self.git(repo, "push", "-q", "origin", "main")
        self.assertFalse(os.path.exists(os.path.join(wt, pre_ready.FILE)))
        self.refused(wt, "The code is not above the code-size ceiling", "Above the ceiling by")

    def test_a_base_that_cannot_be_fetched_is_said_and_never_refuses(self):
        wt = self.task(self.repo())
        self.commit(wt, {"service/b.ts": "export const b = 1\n"})
        os.rename(self.th.gh_remote, self.th.gh_remote + ".away")
        try:
            r = self.ready(wt)
        finally:
            os.rename(self.th.gh_remote + ".away", self.th.gh_remote)
        self.assertIn("couldn't fetch main", r["err"])
        self.assertIn("GitHub's run checks it", r["err"])
        self.assertNotIn("Nothing was handed in", r["out"] + r["err"])
        [t] = self.th.tasks()
        self.assertTrue(any("couldn't fetch main" in line for line in t.get("unproven") or []), t.get("unproven"))

    def test_an_untracked_file_is_no_part_of_what_github_checks(self):
        wt = self.task(self.repo())
        self.commit(wt, {"service/b.ts": "export const b = 1\n" * 2})
        put(wt, "service/scratch.ts", "".join(f"export const v{i} = {i}\n" for i in range(40)))   # never committed
        r = self.ready(wt)
        self.assertEqual(r["code"], 0, r["out"] + r["err"])

    def test_a_repo_without_a_list_is_handed_in_as_before(self):
        wt = self.task(self.repo(with_list=False))
        self.commit(wt, {"service/b.ts": "".join(f"export const v{i} = {i}\n" for i in range(40))})
        r = self.ready(wt)
        self.assertEqual(r["code"], 0, r["err"])
        self.assertNotIn("pre-ready", r["out"] + r["err"])


if __name__ == "__main__":
    unittest.main()
