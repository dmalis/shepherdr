"""The start gate: scheduled starts and queues, a task's start, its worktree and its agent's launch flags."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
sys.path.insert(0, BIN)
import shepherdr_task.start_gate  # noqa: E402,F401  (loaded before any test patches launch: it takes launch's names when it is first imported)
from task_kit import Store


class RemoteInstall(unittest.TestCase):
    """shepherdr-task --on installs itself on the other machine first, never over a machine that holds its source."""

    def setUp(self):
        from unittest import mock
        import subprocess
        sys.path.insert(0, BIN)
        import shepherdr_task.cli as cli
        self.cli, self.store, self.ran, self.wrote = cli, tempfile.mkdtemp(), [], []
        self.source = False

        def run(argv, cwd=None, check=False):
            self.ran.append(argv)
            asks = argv[:2] == ["hc", "exec"] and argv[-1] == cli.HAS_SOURCE   # does that machine hold the source?
            return subprocess.CompletedProcess(argv, (0 if self.source else 1) if asks else 0, "" if asks else "{}", "")

        def write(argv, **kw):
            self.wrote.append(argv)
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        for name, value in (("run", run), ("STORE", self.store), ("sync_held", lambda: None), ("guard", lambda a: None),
                            ("install_secret", lambda m: None)):
            p = mock.patch.object(cli, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(cli.subprocess, "run", write)
        p.start()
        self.addCleanup(p.stop)

    def test_a_machine_without_the_source_gets_this_copy(self):
        self.cli.remote_run("vm", ["auto", "list", "--json"])
        self.assertEqual(self.wrote[0][:5], ["hc", "file", "write", "--on", "vm"])

    def test_a_machine_holding_the_source_is_never_written_to(self):
        self.source = True
        self.cli.remote_run("mini", ["auto", "list", "--json"])
        self.cli.remote_run("mini", ["auto", "list", "--json"])
        self.assertEqual(self.wrote, [])
        self.assertEqual(sum(1 for a in self.ran if a[-1] == self.cli.HAS_SOURCE), 1)  # asked once, then remembered
        self.assertEqual(self.ran[-1][-3:], ["auto", "list", "--json"])


class NewWorktrees(unittest.TestCase):
    """SHEP-74: a new task's worktree starts from its base fetched first (#574), on its own branch
    name or its folder's Branch names pattern (#570). Throwaway repos (a bare origin and a clone)
    and a throwaway settings file; hc and gh are never run."""

    def setUp(self):
        from unittest import mock
        import shutil
        sys.path.insert(0, BIN)
        import shepherdr_task.launch as launch
        import shepherdr_task.settings as settings
        from shepherdr_task.base import Fail
        self.launch, self.settings, self.Fail = launch, settings, Fail
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.origin, self.main, self.other = (os.path.join(self.root, x) for x in ("origin.git", "repo", "other"))
        self.git(self.root, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(self.root, "clone", "-q", self.origin, self.main)
        self.commit(self.main, "first")
        self.git(self.main, "push", "-q", "origin", "main")
        self.git(self.root, "clone", "-q", self.origin, self.other)
        self.settings_file = os.path.join(self.root, "shepherdr.json")
        for mod, name, value in ((launch, "WORKTREES", os.path.join(self.root, "wt")), (settings, "SETTINGS", self.settings_file)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.store = Store([])
        self.store.loc["folder"] = self.main

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, cwd, words):
        self.git(cwd, "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                 "commit", "-q", "--allow-empty", "-m", words)
        return self.git(cwd, "rev-parse", "HEAD")

    def task(self, title="Check base", **kw):
        t = {"id": len(self.store.data["tasks"]) + 1, "title": title, "mode": "worktree", "state": "todo", **kw}
        self.store.data["tasks"].append(t)
        return t

    def new_worktree(self, t=None):
        t = t or self.task()
        return t, self.launch.folder_for(self.store, t)

    def test_starts_from_the_remote_base_when_the_folder_is_behind(self):
        theirs = self.commit(self.other, "merged on GitHub")
        self.git(self.other, "push", "-q", "origin", "main")
        before = self.git(self.main, "rev-parse", "main")
        t, path = self.new_worktree()
        self.assertEqual(self.git(path, "rev-parse", "HEAD"), theirs)
        self.assertEqual(t["start"], theirs)
        self.assertEqual(t["base"], "main")
        self.assertEqual(self.git(self.main, "rev-parse", "main"), before)  # the folder's own checkout stays as it was
        # no upstream: the task's branch never tracks origin/main
        self.assertEqual(subprocess.run(["git", "-C", path, "rev-parse", "--abbrev-ref", "@{u}"], capture_output=True).returncode, 128)

    def test_keeps_the_local_base_when_it_has_work_of_its_own(self):
        mine = self.commit(self.main, "merged here, not pushed")
        _, path = self.new_worktree()
        self.assertEqual(self.git(path, "rev-parse", "HEAD"), mine)

    def test_offline_starts_from_the_local_base(self):
        self.git(self.main, "remote", "set-url", "origin", os.path.join(self.root, "gone.git"))
        here = self.git(self.main, "rev-parse", "main")
        _, path = self.new_worktree()
        self.assertEqual(self.git(path, "rev-parse", "HEAD"), here)

    def test_a_package_json_above_doesnt_reach_the_worktree(self):
        """#1132: Shepherdr's own package.json (type: module) sits above its worktrees folder; a repo with none of
        its own ran as ESM there, so its require() (tests, git hooks) failed. A plain one at the root stops Node."""
        import shutil
        wt = os.path.join(self.root, "wt")
        self.assertFalse(os.path.exists(os.path.join(wt, "package.json")))   # nothing above yet: nothing written
        _, first = self.new_worktree()
        self.assertFalse(os.path.exists(os.path.join(wt, "package.json")))
        with open(os.path.join(self.root, "package.json"), "w") as f:
            f.write('{"type": "module"}')
        _, path = self.new_worktree()
        with open(os.path.join(path, "hook.js"), "w") as f:
            f.write("const fs = require('fs'); console.log(typeof fs.readFileSync)")
        node = shutil.which("node")
        if node:
            out = subprocess.run([node, os.path.join(path, "hook.js")], capture_output=True, text=True)
            self.assertEqual((out.returncode, out.stdout.strip()), (0, "function"), out.stderr)
        with open(os.path.join(wt, "package.json")) as f:
            self.assertNotIn("type", json.load(f))
        # a person's own file there stays as it is
        with open(os.path.join(wt, "package.json"), "w") as f:
            f.write('{"type": "module", "mine": 1}')
        self.new_worktree()
        with open(os.path.join(wt, "package.json")) as f:
            self.assertEqual(json.load(f)["mine"], 1)

    def test_default_branch_name_stays(self):
        t, _ = self.new_worktree(self.task("Fix the login page"))
        self.assertEqual(t["branch"], "task/fix-the-login-page")  # SHEP-322: no number in it

    def write_settings(self, d):
        with open(self.settings_file, "w") as f:
            json.dump(d, f)

    def test_the_folders_pattern(self):
        self.write_settings({"everywhere": {"tasks": {"branch": "feat/{key}-{slug}"}},
                             "spaces": {"sp1": {"folder": self.main, "tasks": {"branch": "{key}"}}}})
        t, path = self.new_worktree(self.task("Fix login"))
        self.assertEqual(t["branch"], "SHEP-1")
        self.assertEqual(self.git(path, "rev-parse", "--abbrev-ref", "HEAD"), "SHEP-1")
        self.write_settings({"everywhere": {"tasks": {"branch": "feat/{key}-{slug}"}}})
        self.assertEqual(self.new_worktree(self.task("Fix login"))[0]["branch"], "feat/SHEP-2-fix-login")
        # SHEP-322: {slug} alone is fine: a name already taken gets -2
        self.write_settings({"everywhere": {"tasks": {"branch": "feat/{slug}"}}})
        self.assertEqual(self.new_worktree(self.task("Fix login"))[0]["branch"], "feat/fix-login")
        self.assertEqual(self.new_worktree(self.task("Fix login"))[0]["branch"], "feat/fix-login-2")
        # one that can't be used (nothing of the task in it: every task would share it) falls back to the default
        self.write_settings({"everywhere": {"tasks": {"branch": "feat/x"}}})
        self.assertEqual(self.new_worktree(self.task("Fix login"))[0]["branch"], "task/fix-login")

    def runs_so_far(self, title, n):
        """A schedule that ran n times: its done runs keep their branch names on their records (task/<slug>,
        -2, -3, ...), as the task list does."""
        slug = "task/" + title.lower().replace(" ", "-")
        for i in range(1, n + 1):
            self.task(title, state="done", branch=slug if i == 1 else f"{slug}-{i}")
        return slug

    def test_a_run_after_the_hundredth_gets_a_free_branch(self):
        """GitHub #378, #402: after 100 runs every suffix up to -100 was on a record, and the picker stopped there and
        handed out -100 again, though the previous run still had it checked out: git refused and the run never
        started. The next free name is found, however many runs came before."""
        slug = self.runs_so_far("Install each merge", 99)
        prev, prev_path = self.new_worktree(self.task("Install each merge"))
        self.assertEqual(prev["branch"], f"{slug}-100")
        prev["state"] = "done"  # done, its worktree still there
        t, path = self.new_worktree(self.task("Install each merge"))
        self.assertEqual(t["branch"], f"{slug}-101")
        self.assertEqual(self.git(path, "rev-parse", "--abbrev-ref", "HEAD"), f"{slug}-101")
        self.assertEqual(self.git(prev_path, "rev-parse", "--abbrev-ref", "HEAD"), f"{slug}-100")  # the old one as it was
        t["state"] = "done"
        self.assertEqual(self.new_worktree(self.task("Install each merge"))[0]["branch"], f"{slug}-102")

    def test_a_run_never_lands_on_an_old_runs_branch(self):
        """#402: the previous run's worktree gone but its branch still here: the next run starts on a new branch from
        the base, never on the old run's commits."""
        slug = self.runs_so_far("Install each merge", 99)
        old = self.commit(self.main, "old run's own work")
        self.git(self.main, "branch", f"{slug}-100")  # only a local branch, no task has it
        self.git(self.main, "reset", "-q", "--hard", "HEAD~1")
        self.git(self.other, "push", "-q", "origin", f"HEAD:refs/heads/{slug}-101")  # one only on the remote
        t, path = self.new_worktree(self.task("Install each merge"))
        self.assertEqual(t["branch"], f"{slug}-102")
        self.assertNotEqual(self.git(path, "rev-parse", "HEAD"), old)
        self.assertEqual(self.git(path, "rev-parse", "HEAD"), self.git(self.main, "rev-parse", "origin/main"))

    def test_a_failed_run_started_again_gets_a_free_branch(self):
        """#378: a run the capped picker gave the held -100 failed with it saved; starting it again (the person, or
        Run now) picks a free name instead of failing the same way."""
        slug = self.runs_so_far("Install each merge", 99)
        prev, prev_path = self.new_worktree(self.task("Install each merge"))
        prev["state"] = "done"
        failed = self.task("Install each merge", branch=f"{slug}-100", attention="Couldn't start: already used by worktree")
        _, path = self.new_worktree(failed)
        self.assertEqual(failed["branch"], f"{slug}-101")
        self.assertEqual(self.git(path, "rev-parse", "--abbrev-ref", "HEAD"), f"{slug}-101")
        self.assertEqual(self.git(prev_path, "rev-parse", "--abbrev-ref", "HEAD"), f"{slug}-100")

    def test_a_chosen_branch_is_kept_though_a_done_task_had_it(self):
        """A started task pointed at an existing branch a done task once had (#1443's adopt) keeps that branch: only a
        picked name is picked again."""
        self.git(self.main, "branch", "feature/login")
        self.task("Old login work", state="done", branch="feature/login")
        t = self.task("Login", state="running", mode="here")
        self.launch.set_branch(self.store, t, "feature/login")
        self.assertEqual((t["branch"], self.git(t["worktree"], "rev-parse", "--abbrev-ref", "HEAD")),
                         ("feature/login", "feature/login"))

    def test_two_merges_close_together_start_two_runs(self):
        """#402: two merges in one pass fire the schedule twice while the first run's worktree is new: both runs start,
        each on its own branch."""
        from shepherdr_task import automations
        self.runs_so_far("Install each merge", 99)
        self.store.new = lambda title, prompt, mode: self.task(title, prompt=prompt, mode=mode)
        self.store.data["automations"] = [{"id": 1, "title": "Install each merge", "prompt": "Install it",
                                            "space": "sp1", "mode": "worktree"}]
        a = self.store.data["automations"][0]

        def begin(s, t, argv, space, parent=None, hold=None, **kw):
            self.launch.folder_for(s, t)  # what the real begin does before its agent starts
            t["state"] = "running"
        for name, value in (("worker_argv", lambda s, t, space: ["claude"]), ("queue_reason", lambda s, t: None),
                            ("begin", begin), ("check_automatic_agent", lambda argv: None)):
            p = __import__("unittest").mock.patch.object(automations, name, value)
            p.start()
            self.addCleanup(p.stop)
        runs = [automations.fire(self.store, a, "merge:1"), automations.fire(self.store, a, "merge:2")]
        self.assertEqual([r.get("error") for r in a["runs"]], [None, None])
        self.assertEqual([(t["state"], t["branch"]) for t in runs],
                         [("running", "task/install-each-merge-100"), ("running", "task/install-each-merge-101")])

    def test_picking_a_name_asks_the_remote_once(self):
        """A run after many: one question to the remote for every name it might take, not one per name tried (a
        hundred network calls before a run could start)."""
        from unittest import mock
        self.runs_so_far("Install each merge", 120)
        self.git(self.other, "push", "-q", "origin", "HEAD:refs/heads/task/install-each-merge-121")  # only there
        real = self.launch.git_quick
        asked = []

        def counting(cwd, *args, **kw):
            if args and args[0] == "ls-remote":
                asked.append(args)
            return real(cwd, *args, **kw)
        with mock.patch.object(self.launch, "git_quick", counting):
            t = self.task("Install each merge")
            self.assertEqual(self.launch.branch_for(self.store, t), "task/install-each-merge-122")
        self.assertEqual(len(asked), 1, asked)

    def test_an_unreachable_remote_counts_what_git_last_fetched(self):
        slug = self.runs_so_far("Install each merge", 4)
        self.commit(self.other, "on the remote")
        self.git(self.other, "push", "-q", "origin", f"HEAD:refs/heads/{slug}-5")
        self.git(self.main, "fetch", "-q", "origin")
        self.git(self.main, "remote", "set-url", "origin", os.path.join(self.root, "gone.git"))
        self.assertEqual(self.launch.branch_for(self.store, self.task("Install each merge")), f"{slug}-6")

    def test_pattern_problems(self):
        problem = self.settings.branch_pattern_problem
        for ok in ("", "task/{n}-{slug}", "{key}", "users/me/{key}-{slug}", "feat/{slug}"):
            self.assertIsNone(problem(ok), ok)
        for bad in ("feat/x", "x/{n}/{bad}", "{n} x", "-{n}", "a..{n}", "{key}.lock"):
            self.assertIsNotNone(problem(bad), bad)

    def test_an_exact_branch(self):
        t = self.task("Fix login")
        self.launch.set_branch(self.store, t, "ABC-2137")
        _, path = self.new_worktree(t)
        self.assertEqual(t["branch"], "ABC-2137")
        self.assertEqual(self.git(path, "rev-parse", "--abbrev-ref", "HEAD"), "ABC-2137")
        self.assertTrue(path.endswith("/ABC-2137"))
        self.launch.set_branch(self.store, t, "ABC-2137")  # the same again: nothing to do
        with self.assertRaisesRegex(self.Fail, "can't change now"):
            self.launch.set_branch(self.store, t, "ABC-1")

    def test_an_exact_branch_is_refused_when_taken_or_invalid(self):
        set_branch, t = self.launch.set_branch, self.task()
        for bad in ("two words", "a..b", "-x", "x.lock"):
            with self.assertRaisesRegex(self.Fail, "isn't a valid branch name"):
                set_branch(self.store, t, bad)
        self.git(self.main, "branch", "here-already")
        with self.assertRaisesRegex(self.Fail, "already here"):
            set_branch(self.store, t, "here-already")
        self.git(self.other, "push", "-q", "origin", "HEAD:refs/heads/ABC-1")  # pushed by someone else, never fetched here
        with self.assertRaisesRegex(self.Fail, "origin already has"):
            set_branch(self.store, t, "ABC-1")
        set_branch(self.store, self.task(), "ABC-2")
        with self.assertRaisesRegex(self.Fail, 'the task "Check base" already uses it'):
            set_branch(self.store, t, "ABC-2")
        self.assertNotIn("branch", t)
        set_branch(self.store, t, "ABC-3")
        set_branch(self.store, t, "")  # back to the pattern
        self.assertNotIn("branch", t)
        with self.assertRaisesRegex(self.Fail, "in a worktree"):
            set_branch(self.store, self.task(mode="here"), "ABC-4")


class SetupBeforeTheAgent(unittest.TestCase):
    """#1197 (SHEP-272): Settings > Tasks > Before the agent starts (tasks.setup): a shell command run in each new
    worktree, in the agent's own terminal ahead of it; a failure holds the task with why and starts no agent.
    Throwaway repos and settings (NewWorktrees'); hc is never run."""

    setUp, git, commit, task, write_settings = (NewWorktrees.setUp, NewWorktrees.git, NewWorktrees.commit,
                                                NewWorktrees.task, NewWorktrees.write_settings)

    def begin(self, t, space="sp1"):
        """commands.begin with only the agent's start faked: what launch was given."""
        from cmdspace import commands
        got = {}
        from unittest import mock
        with mock.patch.object(commands, "launch", lambda s, t, argv, space, message=None, parent=None, setup=None, **kw: got.update(setup=setup) or {"address": "x"}), \
                mock.patch.object(commands, "brief", lambda *a: "brief"), mock.patch.object(commands, "parent_for", lambda p, sp: None):
            commands.begin(self.store, t, ["claude"], space)
        return got["setup"]

    def test_runs_in_a_new_worktree_only(self):
        self.write_settings({"spaces": {"sp1": {"folder": self.main, "tasks": {"setup": "  bun install  "}}}})
        t = self.task()
        self.assertEqual(self.begin(t), "bun install")
        self.assertTrue(os.path.isdir(t["worktree"]))
        # started again in the worktree it has: not again
        self.assertIsNone(self.begin(t))
        # its last setup failed: again
        t["setup_failed"] = {"code": 1}
        self.assertEqual(self.begin(t), "bun install")
        self.assertNotIn("setup_failed", t)
        # a task in the folder itself, or a space with none set: nothing
        self.assertIsNone(self.begin(self.task(mode="here")))
        self.write_settings({})
        self.assertIsNone(self.begin(self.task()))
        # Everywhere's applies to every space
        self.write_settings({"everywhere": {"tasks": {"setup": "make deps"}}})
        self.assertEqual(self.begin(self.task(), space="other"), "make deps")

    def wrapper(self, setup, check=0, ht_there=True):
        """SETUP_SH for real in sh: (exit code, its output, whether the agent ran, what _setup-failed got). check: the
        exit code of its `_launch-check` after the setup (dmalis/shepherdr#754); ht_there: its shepherdr-task exists."""
        d = tempfile.mkdtemp(dir=self.root)
        ht, called, ran = os.path.join(d, "ht"), os.path.join(d, "called"), os.path.join(d, "ran")
        self.checked = os.path.join(d, "checked")
        with open(ht, "w") as f:
            f.write(f'#!/bin/sh\nif [ "$1" = _launch-check ]; then echo "$@" > {self.checked}\n'
                    f'  [ {check} = 0 ] || echo "Stopped by Claude Code\'s plan limit since Sun 10:21. Its agent was not started." >&2\n'
                    f'  exit {check}; fi\necho "$@" > {called}\n')
        os.chmod(ht, 0o755 if ht_there else 0o644)
        log = os.path.join(d, "logs", "f-1.log")
        r = subprocess.run(["sh", "-c", self.launch.SETUP_SH, "shepherdr-setup", setup, log, ht, "SHEP-1", self.main, "run now", "id-1",
                            "sh", "-c", f"echo agent > {ran}"], capture_output=True, text=True, cwd=self.main, stdin=subprocess.DEVNULL)
        got = open(called).read().strip() if os.path.exists(called) else None
        return r.returncode, r.stdout, os.path.exists(ran), got, log

    def test_the_agent_starts_only_after_it_succeeds(self):
        code, out, ran, called, log = self.wrapper("echo linking deps; ls >/dev/null")
        self.assertEqual((code, ran, called), (0, True, None))
        self.assertIn("linking deps", out)
        self.assertIn("Setup done. Starting the agent.", out)
        self.assertIn("linking deps", open(log).read())
        self.assertFalse(os.path.exists(log + ".rc"))
        # dmalis/shepherdr#754: the launch gate read again after it, bound to this launch
        self.assertEqual(open(self.checked).read().strip(), f"_launch-check SHEP-1 --folder {self.main} --by run now --pressed id-1")

    def test_gate_a_stop_since_the_launch_holds_the_agent_after_its_setup(self):
        """dmalis/shepherdr#754: the gate, read again after a setup that took minutes, holds the agent and says why;
        a gate that can't run holds it too (fail closed)."""
        code, out, ran, called, _ = self.wrapper("echo linking deps", check=3)
        self.assertEqual((code, ran, called), (1, False, None))
        self.assertIn("plan limit", out)
        self.assertNotIn("Starting the agent", out)
        code, out, ran, _, _ = self.wrapper("echo linking deps", ht_there=False)
        self.assertEqual((code, ran), (1, False))
        self.assertIn("could not be read after the setup", out)

    def test_a_failure_holds_the_task_without_its_agent(self):
        code, out, ran, called, log = self.wrapper("echo missing bun >&2; exit 3")
        self.assertEqual((code, ran), (3, False))
        self.assertIn("Setup failed (exit 3), so the agent was not started.", out)
        self.assertEqual(called, f"_setup-failed SHEP-1 --folder {self.main} --code 3 --log {log}")
        self.assertIn("missing bun", open(log).read())  # stderr too

    def test_setup_failed_says_why(self):
        from cmdspace import commands
        import shepherdr_task.base as base
        from shepherdr_task.agents import task_status
        from unittest import mock
        log = os.path.join(self.root, "f-1.log")
        with open(log, "w") as f:
            f.write("resolving\n\x1b[31merror: lockfile had changes\x1b[0m\n\n")
        t = self.task(state="running", agents=[{"address": "t1", "at": base.now()}], attention_at=1)
        args = __import__("argparse").Namespace(id="SHEP-1", folder=self.main, code=1, log=log)
        with mock.patch.object(commands, "open_store", lambda a: self.store):
            commands.cmd_setup_failed(args)
        self.assertEqual(t["setup_failed"]["code"], 1)
        self.assertIn("setup before the agent failed (exit 1): error: lockfile had changes. The agent didn't start.", t["attention"])
        self.assertIn(log, t["attention"])
        self.assertEqual(task_status(t, [])[:2], ("needs", "attention"))
        # started again at once: not "already running"
        self.assertIsNone(commands.just_started(t))

    def test_the_wrapper_goes_before_the_agent_in_its_command(self):
        cmd = self.launch.setup_argv(self.store, {"id": 4}, "bun install", ["claude", "brief"])
        self.assertEqual(cmd[:5], ["sh", "-c", self.launch.SETUP_SH, "shepherdr-setup", "bun install"])
        self.assertTrue(cmd[5].endswith(os.path.join(".setup", "f-4.log")))
        self.assertEqual(cmd[-6:], ["SHEP-4", self.main, "", "", "claude", "brief"])  # by, pressed: none (#754)


class Preflight(unittest.TestCase):
    """Checks preflight before start (#1122): before a task's worker starts, the Start gate reads what its brief and
    settings need (a check command's program, Docker, Postgres, a socket it names, the boundary hiding one) and says at
    once what is missing and who provides it: kept on the task, in the start's answer and in the brief. Advice: the
    start goes ahead. Throwaway repos and settings (NewWorktrees'); hc is never run."""

    setUp, git, commit, task, write_settings = (NewWorktrees.setUp, NewWorktrees.git, NewWorktrees.commit,
                                                NewWorktrees.task, NewWorktrees.write_settings)

    def begin(self, t, walled=False, docker=None):
        """commands.begin with only the agent's start faked; Docker's socket and the boundary as given. -> its brief."""
        from cmdspace import commands
        from shepherdr_task import launch, start_preflight
        from unittest import mock
        got = {}
        run = os.path.join(self.root, "run")
        os.makedirs(run, exist_ok=True)
        with mock.patch.object(commands, "launch", lambda s, t, argv, space, message=None, **kw: got.update(brief=message) or {"address": "x"}), \
                mock.patch.object(commands, "parent_for", lambda p, sp: None), \
                mock.patch.object(launch, "wall_policy", lambda: ({}, "", walled)), \
                mock.patch.object(start_preflight, "SYSTEM_DOCKER", docker or os.path.join(run, "none.sock")), \
                mock.patch.object(start_preflight, "postgres_here", lambda folders=(): False), \
                mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": run, "DOCKER_HOST": ""}):
            a = commands.begin(self.store, t, ["claude"], "sp1")
        self.assertEqual(a["address"], "x", "the start goes ahead: advice, never a hold")
        return got["brief"]

    def whats(self, t):
        return [i["what"] for i in t.get("preflight") or []]

    def test_a_check_command_whose_program_is_missing_is_said_before_the_start(self):
        t = self.task(prompt="Fix it.\n\nHow to check: `nosuchtool-zq lint`, then `git status` and `make_mcp` stays.\n"
                             "Read `src/app.py` first.")
        brief = self.begin(t)
        self.assertEqual(self.whats(t), ["nosuchtool-zq"])
        [i] = t["preflight"]
        self.assertIn("isn't installed here", i["why"])
        self.assertIn("the person installs it", i["who"])
        self.assertIn("Missing before it starts", brief)
        self.assertIn("nosuchtool-zq", brief)
        self.assertIn(" ask SHEP-", brief)   # the one way to say a check can't run here

    def test_the_settings_setup_command_is_read_too(self):
        self.write_settings({"spaces": {"sp1": {"folder": self.main, "tasks": {"setup": "nosetup-zq install"}}}})
        t = self.task(prompt="Nothing to check.")
        self.begin(t)
        self.assertEqual(self.whats(t), ["nosetup-zq"])

    def test_docker_not_running_and_docker_the_boundary_hides(self):
        t = self.task(prompt="How to check: `git status`; the tests need Docker for postgres:17-alpine.")
        self.begin(t)
        self.assertEqual(self.whats(t), ["Docker", "Postgres"])
        self.assertIn("Docker isn't running here", t["preflight"][0]["why"])
        sock = os.path.join(self.root, "docker.sock")
        open(sock, "w").close()
        t2 = self.task(prompt="The tests need Docker.")
        self.begin(t2, docker=sock)
        self.assertNotIn("preflight", t2, "a Docker that answers here, for a worker outside the boundary: nothing")
        self.begin(t2, docker=sock, walled=True)
        self.assertEqual(self.whats(t2), ["Docker"])
        self.assertIn("execution boundary", t2["preflight"][0]["why"])
        self.assertIn("your Assistant runs that check outside the boundary", t2["preflight"][0]["who"])

    def test_a_socket_the_brief_names(self):
        gone = os.path.join(self.root, "svc", "api.sock")
        t = self.task(prompt=f"The checks talk to {gone} while they run.")
        self.begin(t)
        self.assertEqual(self.whats(t), [gone])
        self.assertIn("nothing listens there", t["preflight"][0]["why"])

    def test_nothing_missing_says_nothing(self):
        t = self.task(prompt="How to check: `git status`.", preflight=[{"what": "old", "why": "", "who": ""}])
        brief = self.begin(t)
        self.assertNotIn("preflight", t, "a start reads it fresh: an old one is gone")
        self.assertNotIn("Missing before it starts", brief)

    def test_the_start_answer_says_it(self):
        from cmdspace import commands
        from shepherdr_task import start_gate
        from unittest import mock
        import argparse
        t = self.task(prompt="How to check: `nosuchtool-zq lint`.")
        start_gate.preflight(self.store, t, ["claude"])
        said = []
        with mock.patch.object(start_gate, "say", lambda args, v, text=None: said.append((v, text))), \
                mock.patch.object(start_gate, "ensure_scheduler", lambda quiet=True: None):
            start_gate.told(argparse.Namespace(json=False), self.store, t, {"why": ""}, "machine busy", None, [],
                            ["claude"], "sp1")
        v, text = said[-1]
        self.assertIn("is queued (machine busy)", text)
        self.assertIn("Missing before it starts", text)
        self.assertIn("nosuchtool-zq", text)
        self.assertEqual([i["what"] for i in v["preflight"]], ["nosuchtool-zq"])
        self.assertIs(commands.begin, start_gate.begin)

    def test_a_research_task_in_a_worktree_is_told_how_its_artifact_is_reviewed(self):
        """A worktree task whose brief says it commits nothing: its brief says how its artifact's round is recorded,
        pinned by version, and that its worker starts that reviewer (Herdr starts reviewers only on a commit)."""
        from shepherdr_task import launch
        from unittest import mock
        t = self.task(prompt="Research only: change no files, commit nothing. Publish a page.", review_records=True)
        t2 = self.task(prompt="Fix the login. Never commit secrets, and no commit messages in French.")
        with mock.patch.object(launch, "review_limits", lambda s, t: (True, 1)), \
                mock.patch("shepherdr_task.review_records.brief_words", lambda *a: " Herdr starts your reviewer."):
            research, code = launch.closing_line(self.store, t), launch.closing_line(self.store, t2)
        self.assertIn("No commit of your own (a research task, its work an artifact): Herdr starts reviewers only on a "
                      "commit, so for an artifact you start yours yourself", research)
        self.assertIn("--proof <its id>", research)
        self.assertIn("pinned, never on a commit", research)
        self.assertNotIn("No commit of your own", code)


class TimeLeft(unittest.TestCase):
    """Every status gives the time left, a rough guess beats none (SHEP-13): the minutes show from
    the first one, one without --left asks for it, and every brief and template says so. In memory."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        from cmdspace import commands
        self.commands, self.said = commands, []
        self.store = Store([{"id": 7, "title": "Web client", "state": "running", "agents": []}])
        for name, value in (("open_store", lambda args, write=True, wait=None: self.store), ("view", lambda s, t, live=None, helpers=(): {}),
                            ("live_agents", lambda key: []), ("say", lambda args, data, text: self.said.append(text))):
            p = mock.patch.object(commands, name, value)
            p.start()
            self.addCleanup(p.stop)

    def status(self, left=None, done=None):
        import argparse
        self.commands.cmd_status(argparse.Namespace(id="SHEP-7", json=False, folder=None, text="Starting", done=done, left=left))
        return self.said[-1]

    def test_the_first_status_shows_its_minutes(self):
        from shepherdr_task.output import report_of
        self.status("20m", 0)
        self.assertEqual(report_of(self.store.find(7), "working")["left"], 20)

    def test_a_status_without_left_asks_for_it(self):
        self.assertIn("Add --left", self.status())
        self.assertNotIn("Add --left", self.status("20m"))

    def test_every_brief_and_template_says_always(self):
        from shepherdr_task import templates
        launch = open(os.path.join(BIN, "shepherdr_task", "launch.py")).read()
        for words in (templates.WORKER_MD, open(os.path.join(ROOT, "templates", "worker.md")).read(), launch):
            self.assertNotIn("real estimate", words)
            self.assertIn("rough guess beats none", words)
        self.assertIn(templates.WORKER_MD_BEFORE_LEFT, templates.OLD_WORKERS)  # an unedited old one gets today's

    def test_a_status_at_least_every_5_minutes_its_time_left_revised_honestly(self):
        """SHEP-214: the system prompt and the brief's footer both ask for a status at least every 5
        minutes and an honest --left each time; an unedited earlier template gets today's words."""
        from shepherdr_task import templates
        with open(os.path.join(BIN, "shepherdr_task", "launch.py")) as f:
            launch = f.read()
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            worker = f.read()
        for words in (templates.WORKER_MD, worker, launch):
            self.assertIn("at least every 5 minutes while you work", words)
            self.assertIn("revise it honestly", words)
            self.assertNotIn("update it at every step", words)
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            line = [x for x in f.read().splitlines() if x.startswith("- Say how it's going")]
        self.assertEqual(line, [x for x in templates.WORKER_MD.splitlines() if x.startswith("- Say how it's going")])
        self.assertIn(templates.WORKER_MD_BEFORE_OFTEN, templates.OLD_WORKERS)
        self.assertNotEqual(templates.WORKER_MD_BEFORE_OFTEN, templates.WORKER_MD)

    def test_the_time_left_comes_from_the_clock_in_agent_time(self):
        """SHEP-361: the system prompt and the brief's footer have the agent note the clock, work --left
        out from its own pace, in its own working time; an unedited earlier template gets today's words."""
        from shepherdr_task import templates
        with open(os.path.join(BIN, "shepherdr_task", "launch.py")) as f:
            launch = f.read()
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            worker = f.read()
        for words in (templates.WORKER_MD, worker, launch):
            self.assertIn("date +%s", words)
            self.assertIn("x (100 - done) / done", words)
            self.assertIn("never a person's", words)
            self.assertIn("by as much as you were off", words)
        self.assertIn("worked 12 min, 40% done: about 18m left", templates.WORKER_MD)
        self.assertIn(templates.WORKER_MD_BEFORE_CLOCK, templates.OLD_WORKERS)
        self.assertNotEqual(templates.WORKER_MD_BEFORE_CLOCK, templates.WORKER_MD)

    def test_titles_and_status_lines_fit_a_phone_row(self):
        """SHEP-370: a task's title and its agent's status line fit a phone's task row uncut: the Assistant, the
        worker's system prompt, its brief's footer and shepherdr-task's help all ask for at most ROW_MAX characters."""
        from shepherdr_task import templates
        from shepherdr_task.agents import ROW_MAX
        from shepherdr_task.cli import TITLE_HELP
        self.assertEqual(ROW_MAX, 30)
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            worker = f.read()
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            assistant = f.read()
        for words in (templates.WORKER_MD, worker):
            self.assertNotIn("at most 40 characters", words)
            self.assertIn("with what you're doing now (at most 30 characters, so a phone's task row shows it uncut", words)
            self.assertIn('at most 30 characters, as it shows uncut on a phone, e.g. "Needs a go for a screenshot"', words)
        with open(os.path.join(BIN, "shepherdr_task", "launch.py")) as f:
            self.assertIn("at most {ROW_MAX} characters", f.read())
        self.assertIn("Titles: at most 30 characters", assistant)
        self.assertIn('becomes "Call button in the message box"', assistant)
        self.assertIn("at most 30 characters", TITLE_HELP)
        # every example of a good title or status is within the limit
        for good in ("Call button in the message box", "Fetch last month's invoices", "Fix login redirect loop",
                     "Running the full tests", "Needs a go for a screenshot"):
            self.assertLessEqual(len(good), ROW_MAX)
        self.assertIn(templates.WORKER_MD_BEFORE_ROW, templates.OLD_WORKERS)
        self.assertNotEqual(templates.WORKER_MD_BEFORE_ROW, templates.WORKER_MD)


class FastOffIsSaid(unittest.TestCase):
    """SHEP-41: a worker with Fast off runs standard even when config.toml sets service_tier."""

    def test_codex_fast_on_and_off(self):
        sys.path.insert(0, BIN)
        from shepherdr_task.settings import argv_for
        off = argv_for({"agent": "codex", "model": "gpt-x", "fast": False})
        self.assertIn('service_tier="default"', off)
        self.assertNotIn('service_tier="fast"', off)
        self.assertIn('service_tier="fast"', argv_for({"agent": "codex", "fast": True}))
        self.assertIn('{"fastMode": false}', argv_for({"agent": "claude", "fast": False}))

    def test_codex_ultrafast(self):
        """SHEP-258: a role set to Codex's Ultrafast starts on that tier; Claude Code reads it as Fast."""
        sys.path.insert(0, BIN)
        from shepherdr_task.settings import argv_for
        a = argv_for({"agent": "codex", "model": "gpt-6.2-sol", "effort": "low", "fast": "ultrafast"})
        self.assertEqual(a, ["codex", "--no-daemon", "-m", "gpt-6.2-sol", "-c", 'model_reasoning_effort="low"',
                             "-c", 'service_tier="ultrafast"'])
        self.assertIn('service_tier="fast"', argv_for({"agent": "codex", "model": "gpt-6.2-astra", "fast": True}))
        self.assertIn('{"fastMode": true}', argv_for({"agent": "claude", "fast": "ultrafast"}))


class CompactAt(unittest.TestCase):
    """fork #219: Compact at, kept in a role's pick (worker, reviewer) or on a task, said at start with each CLI's own
    documented switch: Claude Code's --autocompact <tokens>, Codex's -c model_auto_compact_token_limit=<n>. A throwaway
    settings file; nothing starts an agent."""

    def setUp(self):
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import settings, takeover
        self.settings = settings
        d = tempfile.mkdtemp()
        import shutil
        self.addCleanup(shutil.rmtree, d, True)
        self.file = os.path.join(d, "settings.json")
        checks = os.path.join(d, "cli-check.json")
        with open(checks, "w") as f:
            json.dump({"machines": {"": {"claude": "ready", "codex": "ready"}}}, f)
        self.write({})
        for p in (mock.patch.object(settings, "SETTINGS", self.file), mock.patch.object(takeover, "CLI_CHECK", checks),
                  mock.patch.object(settings.shutil, "which", lambda name: f"/usr/bin/{name}")):
            p.start()
            self.addCleanup(p.stop)

    def write(self, everywhere):
        with open(self.file, "w") as f:
            json.dump({"everywhere": everywhere}, f)

    def test_each_cli_starts_with_its_own_switch(self):
        argv_for = self.settings.argv_for
        self.assertEqual(argv_for({"agent": "claude", "model": "opus", "effort": "high", "compact": 300000})[:7],
                         ["claude", "--model", "opus", "--effort", "high", "--autocompact", "300000"])
        self.assertEqual(argv_for({"agent": "codex", "model": "gpt-6.2-sol", "effort": "high", "compact": "300k"}),
                         ["codex", "--no-daemon", "-m", "gpt-6.2-sol", "-c", 'model_reasoning_effort="high"',
                          "-c", "model_auto_compact_token_limit=300000", "-c", 'service_tier="default"'])
        # none, or not a size: the CLI's own, nothing said
        for v in (None, 5000, "big", True):
            for agent in ("claude", "codex"):
                a = " ".join(argv_for({"agent": agent, "compact": v}))
                self.assertNotIn("autocompact", a)
                self.assertNotIn("model_auto_compact_token_limit", a)
        self.assertEqual(self.settings.argv_compact(argv_for({"agent": "codex", "compact": 400000})), 400000)
        self.assertEqual(self.settings.compact_words(1000000), "1M")

    def test_a_tasks_agent_takes_settings_then_its_own(self):
        self.write({"worker": {"agent": "claude", "model": "opus", "compact": 300000}})
        t = {"id": 1, "title": "x", "mode": "worktree"}
        s = Store([t])
        self.assertEqual(self.settings.worker_pick(s, t)["compact"], 300000)
        # another CLI for this task: the size goes along
        self.assertEqual(self.settings.worker_pick(s, {**t, "agent": "codex"})["compact"], 300000)
        self.settings.set_task(t, "compact", "400k")
        self.assertEqual(t["compact"], 400000)
        self.assertEqual(self.settings.worker_pick(s, t)["compact"], 400000)
        line = next(x for x in self.settings.task_settings(s, t) if x["label"] == "Agent")
        self.assertIn("compacts at 400k", line["text"])
        self.assertEqual(line["value"]["compact"], 400000)
        self.assertEqual(line["by"], "task")
        self.settings.set_task(t, "compact", "")
        self.assertNotIn("compact", t)
        with self.assertRaises(self.settings.Fail):
            self.settings.set_task(t, "compact", "10")

    def test_the_reviewer_command_says_it_and_a_worker_may_run_it(self):
        from unittest import mock
        from shepherdr_task import launch
        self.write({"reviewer": {"agent": "codex", "model": "gpt-6.2-sol", "effort": "high", "compact": 200000}})
        t = {"id": 1, "title": "x", "mode": "worktree", "set": {"review": "on"}}
        line = next(x for x in self.settings.task_settings(Store([t]), t, argv=["claude"]) if x["label"] == "Reviewer")
        cmd = line["value"]["command"]
        self.assertIn("-c model_auto_compact_token_limit=200000", cmd)
        self.assertEqual(line["value"]["compact"], 200000)
        # the task's own reviewer size wins
        self.settings.set_task(t, "reviewer.compact", "150k")
        line = next(x for x in self.settings.task_settings(Store([t]), t, argv=["claude"]) if x["label"] == "Reviewer")
        self.assertIn("model_auto_compact_token_limit=150000", line["value"]["command"])
        claude = self.settings.reviewer_command("claude", "opus", "high", compact=300000)
        self.assertIn("--autocompact 300000", claude)
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "demo#1"}):
            own = lambda c: launch.own_command("/x/shepherdr-task", c, True)  # noqa: E731
            self.assertTrue(own(f"hc run --bg --name demo-1-review -- {cmd} 'review'"))
            self.assertTrue(own(f"hc run --bg --name demo-1-review -- {claude} 'review'"))
            # nothing else rides along on the same switches
            self.assertFalse(own("hc run --bg --name demo-1-review -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash "
                                 "--strict-mcp-config --autocompact 30k 'review'"))
            self.assertFalse(own("hc run --bg --name demo-1-review -- codex --no-daemon --sandbox read-only --ask-for-approval never "
                                 "-c model_auto_compact_token_limit=300000;id 'review'"))
            # canonical ASCII sizes only: no leading zero, no Unicode digits, none past 10M
            for bad in ("0300000", "300000٠", "٣٠٠٠٠٠", "999999999"):
                self.assertFalse(own(f"hc run --bg --name demo-1-review -- codex --no-daemon --sandbox read-only "
                                     f"--ask-for-approval never -c model_auto_compact_token_limit={bad} 'review'"), bad)
        self.assertIsNone(self.settings.compact_of("٣٠٠٠٠٠"))

    def test_every_reviewer_command_settings_can_make_passes_the_workers_allowlist(self):
        # each saved choice (Settings › Agents saves fast: false for Standard), built by reviewer_command, then run the
        # way the brief says: the worker's allowlist takes it, and nothing past those exact switches
        import itertools
        from unittest import mock
        from shepherdr_task import launch
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "demo#1"}):
            own = lambda c: launch.own_command("/x/shepherdr-task", f"hc run --bg --name demo-1-review -- {c} 'review'", True)  # noqa: E731
            for who, model, effort, fast, compact in itertools.product(
                    ("codex", "claude"), (None, "gpt-6.2-sol", "opus"), (None, "high"), (None, False, True, "ultrafast"),
                    (None, 0, 150000, 300000, 10000000)):
                cmd = self.settings.reviewer_command(who, model, effort, None, fast, compact)
                self.assertTrue(own(cmd), cmd)
            base = "codex --no-daemon --sandbox read-only --ask-for-approval never"
            for bad in ('-c service_tier="flex"', "-c service_tier=fast", '-c service_tier="fast";id', "-c model_provider=x"):
                self.assertFalse(own(f"{base} {bad}"), bad)
            claude = "claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --strict-mcp-config"
            for bad in ('--settings {"fastMode":true}', '--settings \'{"fastMode": true, "hooks": {}}\'', "--settings /tmp/s.json"):
                self.assertFalse(own(f"{claude} {bad}"), bad)

    def test_default_is_the_clis_own_over_a_size_set_above(self):
        # a repo's Default (0) over Everywhere's size, and a task's own 0 over both
        with open(self.file, "w") as f:
            json.dump({"everywhere": {"worker": {"agent": "claude", "compact": 300000}}}, f)
        t = {"id": 1, "title": "x", "mode": "worktree"}
        s = Store([t])
        self.assertEqual(self.settings.worker_pick(s, t)["compact"], 300000)
        self.settings.set_task(t, "compact", "0")
        self.assertEqual(t["compact"], 0)
        self.assertNotIn("--autocompact", self.settings.worker_argv(s, t))
        self.settings.set_task(t, "compact", "")
        self.assertNotIn("compact", t)
        self.assertIn("--autocompact", self.settings.worker_argv(s, t))
        self.assertEqual(self.settings.compact_own(0), 0)
        self.assertIsNone(self.settings.compact_own(None))

    def test_said_once_over_extra_flags_and_a_saved_command(self):
        argv_for = self.settings.argv_for
        a = argv_for({"agent": "claude", "flags": ["--autocompact=200000", "--verbose"], "compact": 400000})
        self.assertEqual([x for x in a if "autocompact" in x], ["--autocompact"])
        self.assertIn("400000", a)
        self.assertIn("--verbose", a)
        x = argv_for({"agent": "codex", "flags": ["--config=model_auto_compact_token_limit=200000"], "compact": 300000})
        self.assertEqual([w for w in x if "model_auto_compact" in w], ["model_auto_compact_token_limit=300000"])
        # none picked: the person's own flag stays as it is
        self.assertIn("--autocompact=200000", argv_for({"agent": "claude", "flags": ["--autocompact=200000"]}))
        # a saved command (a legacy worker.argv) takes it too, its other words kept
        raw = argv_for({"argv": ["claude", "--verbose", "--autocompact", "200000"], "compact": 300000})
        self.assertEqual(raw, ["claude", "--verbose", "--autocompact", "300000"])

    def test_a_switch_keeps_the_size_it_ran_with(self):
        # picked in its chat (switch --argv), then switched to another CLI: the size goes along unless the task has its own
        from unittest import mock
        from cmdspace import commands
        t = {"id": 1, "title": "x", "mode": "worktree", "agents": [
            {"agent": "claude", "argv": ["claude", "--model", "opus", "--autocompact", "300000"], "at": 5, "address": "a"}]}
        s = Store([t])
        with mock.patch.object(commands, "require_task_cli", lambda *a, **k: None), \
                mock.patch.object(commands, "last_agent", lambda task: task["agents"][-1]):
            argv = commands.restart_argv(s, t, None, "codex", None)
            self.assertIn("model_auto_compact_token_limit=300000", argv)
            self.assertNotIn("--autocompact", argv)
            t["compact"] = 0
            self.assertNotIn("model_auto_compact_token_limit=300000", commands.restart_argv(s, t, None, "codex", None))


class GitNeverAsksForAPassword(unittest.TestCase):
    """#1260: shepherdr-task's fetch or push to an HTTPS remote with no credential helper waited hours for a username
    on the terminal, and every shepherdr-task call for that folder hung. It fails at once and says why instead."""

    @unittest.skipUnless(sys.platform.startswith("linux"), "the controlling-terminal trick is Linux's")
    def test_fetch_from_a_remote_that_wants_a_password_fails_fast(self):
        import http.server
        import pty
        import threading

        class Refuse(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="x"')
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Refuse)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        repo = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "remote", "add", "origin", f"http://127.0.0.1:{srv.server_port}/r.git"], check=True)
        # A real terminal, as in the report: git would prompt on it and wait for an answer that never comes.
        main_fd, tty = pty.openpty()
        self.addCleanup(os.close, main_fd)
        tty_name = os.ttyname(tty)
        os.close(tty)

        def own_terminal():
            os.setsid()
            os.close(os.open(tty_name, os.O_RDWR))  # the first terminal a session leader opens becomes its own

        code = ("import sys, json; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
                "from shepherdr_task.base import git; print(json.dumps(git(sys.argv[2], 'fetch', 'origin')))")
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "SSH_ASKPASS", "GCM_INTERACTIVE")}
        env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        try:
            out = subprocess.run([sys.executable, "-c", code, BIN, repo], capture_output=True, text=True, env=env,
                                 preexec_fn=own_terminal, timeout=20)
        except subprocess.TimeoutExpired:
            self.fail("git waited for a password")
        ok, _, err = json.loads(out.stdout)
        self.assertFalse(ok)
        self.assertIn("git can't sign in to the remote", err)


class CleanEnv(unittest.TestCase):
    """SHEP-86: herdr-core's holder hands every terminal the environment it was started with, so a holder started from
    inside Claude Code would hand each agent that session's markers (transcripts off, no folder-trust prompt). A task's
    agent launched through launch() runs without them; the person's own Claude Code config stays. Fake values only:
    hc is never run, the launch's own argv runs for real with `env` as its agent."""
    MARKERS = {"CLAUDECODE": "1", "CLAUDE_PID": "4242", "CLAUDE_CODE_CHILD_SESSION": "1", "CLAUDE_CODE_SESSION_ID": "fake-session",
               "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_MESSAGING_SOCKET": "/tmp/fake.sock", "CLAUDE_CODE_MESSAGING_TOKEN": "fake-token"}
    KEPT = {"CLAUDE_CONFIG_DIR": "/tmp/fake-claude", "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_DISABLE_AUTOUPDATER": "1", "FAKE_OTHER": "x"}

    def agent_env(self, argv):
        """What the agent at the end of a launch argv sees, started from a parent environment with the markers."""
        out = subprocess.run(argv, env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], **self.MARKERS, **self.KEPT}, capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        return dict(l.split("=", 1) for l in out.stdout.splitlines() if "=" in l)

    def test_a_task_agent_starts_without_a_parent_claude_session(self):
        from types import SimpleNamespace
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.launch as L
        ran = []

        def run(argv, *a, **k):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps({"address": "t9"}), "")
        s = SimpleNamespace(key=lambda t: "dev#6", dirty=False)
        task = {"id": 6, "title": "fake", "agents": []}
        with mock.patch.object(L, "run", run), mock.patch.object(L, "folder_for", lambda s, t: "/tmp"), \
                mock.patch.object(L, "agent_name", lambda *a: "dev-6-fake"), mock.patch.object(L, "track", lambda *a: None), \
                mock.patch.object(L, "coordinator_tab", lambda a: None), mock.patch.object(L, "own_argv", lambda a, *_: a), \
                mock.patch.object(L, "in_shell", lambda a: a), mock.patch.object(L, "low_priority", lambda a, n: a):
            L.launch(s, task, ["env"], "sp1")
        hc = ran[0]
        self.assertEqual(hc[:2], ["hc", "run"])
        env = self.agent_env(hc[hc.index("--") + 1:])
        for k in self.MARKERS:
            self.assertNotIn(k, env)
        for k, v in self.KEPT.items():
            self.assertEqual(env.get(k), v)
        self.assertEqual(env.get("SHEPHERDR_BROWSER_TASK"), "dev#6")  # what the launch sets on purpose stays

    # ---- MCP Apps: a folder's own MCP servers behind shepherdr-mcp too ------------------------------------------
    def _fake_mcp(self, body):
        d = tempfile.mkdtemp()
        exe = os.path.join(d, "shepherdr-mcp")
        with open(exe, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(exe, 0o755)
        return d, exe

    def test_a_task_agent_starts_with_its_mcp_servers_wrapped(self):
        """launch() asks this machine's shepherdr-mcp --wrap, in the task's folder, and starts what it says, the first
        message still last (service/mcp/wrap.ts does the wrapping; its tests are wrap.test.ts)."""
        from types import SimpleNamespace
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.launch as L
        d, exe = self._fake_mcp('pwd > "$(dirname "$0")/cwd"; printf "%s\\n" "$@" > "$(dirname "$0")/args"\n'
                                'echo \'["claude","--mcp-config","/x/launch/a.json","--model","opus"]\'\n')
        folder = tempfile.mkdtemp()
        ran = []

        def run(argv, *a, **k):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps({"address": "t9"}), "")
        s = SimpleNamespace(key=lambda t: "dev#6", dirty=False)
        task = {"id": 6, "title": "fake", "agents": []}
        with mock.patch.dict(os.environ, {"SHEPHERDR_MCP": exe}), mock.patch.object(L, "run", run), \
                mock.patch.object(L, "folder_for", lambda s, t: folder), mock.patch.object(L, "agent_name", lambda *a: "dev-6-fake"), \
                mock.patch.object(L, "track", lambda *a: None), mock.patch.object(L, "coordinator_tab", lambda a: None), \
                mock.patch.object(L, "own_argv", lambda a, *_: a), mock.patch.object(L, "in_shell", lambda a: a), \
                mock.patch.object(L, "low_priority", lambda a, n: a), mock.patch.object(L, "clean_env", lambda a: a), \
                mock.patch.object(L, "guard_argv", lambda a: a):
            L.launch(s, task, ["claude", "--model", "opus"], "sp1", message="do the thing")
        hc = ran[0]
        self.assertEqual(hc[-6:], ["claude", "--mcp-config", "/x/launch/a.json", "--model", "opus", "do the thing"])
        with open(os.path.join(d, "args")) as f:
            self.assertEqual(f.read().splitlines(), ["--wrap", "--json", "--", "claude", "--model", "opus"])
        with open(os.path.join(d, "cwd")) as f:
            self.assertEqual(os.path.realpath(f.read().strip()), os.path.realpath(folder))

    def test_mcp_wrap_falls_back_to_the_command_as_it_was(self):
        sys.path.insert(0, BIN)
        import shepherdr_task.launch as L
        from unittest import mock
        argv = ["codex", "--no-daemon"]
        # no shepherdr-mcp on this machine (an old one, or not synced yet)
        with mock.patch.dict(os.environ, {"SHEPHERDR_MCP": "/nonexistent/shepherdr-mcp"}):
            self.assertEqual(L.mcp_wrap(argv, "/tmp"), argv)
        for body in ("exit 3\n", "echo not json\n", "echo '[]'\n", "echo '[1, 2]'\n", "echo '{\"a\": 1}'\n"):
            _, exe = self._fake_mcp(body)
            with mock.patch.dict(os.environ, {"SHEPHERDR_MCP": exe}):
                self.assertEqual(L.mcp_wrap(argv, "/tmp"), argv, body)

    def test_the_same_line_everywhere(self):
        """shepherdr-task and the service (core/clean-env.js), and restart.sh while it exists, clear the same names."""
        sys.path.insert(0, BIN)
        import shepherdr_task.launch as L
        js = subprocess.run(["sh", "-c", 'grep -o "export const CLEAN_ENV = .*" "$1"', "x", os.path.join(ROOT, "core", "clean-env.js")],
                            capture_output=True, text=True).stdout.strip()
        self.assertEqual(js.split("`")[1].replace("\\\\", "\\"), L.CLEAN_ENV)
        restart = os.path.join(ROOT, "mods", "coordinator", "restart.sh")
        if not os.path.isfile(restart):  # 3.2: the window's mods are gone
            return
        line = subprocess.run(["bash", "-c", 'eval "$(grep "^clean=" "$1")"; printf %s "$clean"', "x", restart], capture_output=True, text=True).stdout
        self.assertEqual(line, L.CLEAN_ENV)
        self.assertEqual(self.agent_env(["sh", "-c", line + ' exec env']).keys() & self.MARKERS.keys(), set())


class CodexAsksOnTheCard(unittest.TestCase):
    """SHEP-91: a Codex worker's PermissionRequest hook (`shepherdr-task _allow`) allows its own commands, and hands anything
    else to the chat's card (ask-hook.sh, marked SHEPHERDR_ASK_CHAINED), waiting as long as the card does."""

    def run_allow(self, command, hook, home=None, auto_review=False):
        app = tempfile.mkdtemp()   # Shepherdr's own folder (SHARE) for this run
        if hook is not None:
            os.makedirs(os.path.join(app, "hooks"))
            with open(os.path.join(app, "hooks", "ask-hook.sh"), "w") as f:
                f.write(hook)
        code = ("import sys, types, argparse; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
                "from shepherdr_task.launch import cmd_allow; cmd_allow(argparse.Namespace(command='/x/shepherdr-task', auto_review=sys.argv[2] == '1'))")
        req = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "turn_id": "t1"})
        # its own SHARE and HOME: else cmd_allow would run this checkout's hooks/ask-hook.sh, or fall back to
        # ~/.local/share/shepherdr-tools/ask's copy, and the real one files a real card for this test and waits on it forever (SHEP-147)
        env = {**os.environ, "SHEPHERDR_SHARE": app, "HOME": home or app}
        env.pop("SHEPHERDR_ASK_CHAINED", None)
        return subprocess.run([sys.executable, "-c", code, BIN, "1" if auto_review else "0"], input=req, capture_output=True, text=True, env=env)

    def test_its_own_command_never_asks(self):
        out = self.run_allow("/x/shepherdr-task status SHEP-1 hi", 'echo "should not run"')
        self.assertEqual(json.loads(out.stdout)["hookSpecificOutput"]["decision"], {"behavior": "allow"}, out.stderr)

    def test_anything_else_goes_to_the_card(self):
        card = ('[ "$SHEPHERDR_ASK_CHAINED" = 1 ] || exit 0; grep -q "rm -rf build" || exit 0; '
                'echo \'{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"deny","message":"no"}}}\'')
        out = self.run_allow("rm -rf build", card)
        self.assertEqual(json.loads(out.stdout)["hookSpecificOutput"]["decision"], {"behavior": "deny", "message": "no"}, out.stderr)
        # no card answer (answered in the terminal, or no chat hook installed): no decision, Codex asks itself
        self.assertEqual(self.run_allow("rm -rf build", "exit 0").stdout, "")
        self.assertEqual(self.run_allow("rm -rf build", None).stdout, "")

    def test_approve_for_me_leaves_the_rest_to_codex_review(self):
        """#1464: a worker on Codex's Approve for me. Codex runs this hook before its own review (checked on 0.163.0:
        no decision here, its review then allowed a plain network call and refused sending a file out), so the card
        is never asked; its own commands are still allowed at once."""
        card = 'echo \'{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"deny","message":"card"}}}\''
        self.assertEqual(self.run_allow("curl -sI https://example.com", card, auto_review=True).stdout, "")
        out = self.run_allow("/x/shepherdr-task status SHEP-1 hi", card, auto_review=True)
        self.assertEqual(json.loads(out.stdout)["hookSpecificOutput"]["decision"], {"behavior": "allow"}, out.stderr)
        sys.path.insert(0, BIN)
        from shepherdr_task import launch, settings, flags
        argv = launch.own_argv(settings.argv_for({"agent": "codex", "perm": "approve"}))
        hook = next(a for a in argv if a.startswith("hooks.PermissionRequest="))
        self.assertIn("--approve-for-me", argv)
        self.assertNotIn("workspace-write", argv)
        standard = launch.own_argv(["codex", "-s", "workspace-write"])
        self.assertEqual(hook, next(a for a in standard if a.startswith("hooks.PermissionRequest=")))
        self.assertTrue(launch.codex_auto_review(argv))
        self.assertFalse(launch.codex_auto_review(standard))
        # read back, and carried across: Claude's nearest is its auto mode
        self.assertEqual(settings.argv_perm(argv), "approve")
        self.assertEqual(settings.perm_across("approve", "claude"), "auto")
        self.assertEqual(settings.perm_across("approve", "codex"), "approve")
        # it's a permission pick, not an extra flag
        for bad in ("--approve-for-me", "-c approvals_reviewer=auto_review"):
            with self.assertRaises(Exception) as e:
                flags.parse("codex", bad)
            self.assertIn("Approve for me", str(e.exception))
        # the command Codex runs, as written: no decision, no card
        env = {**os.environ, "SHEPHERDR_SHARE": tempfile.mkdtemp(), "HOME": tempfile.mkdtemp(), "SHEPHERDR_TASK_CODEX_AUTO_REVIEW": "1"}
        import shlex
        r = subprocess.run(shlex.split(launch.codex_ask_command()),
                           input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "curl x"}}), capture_output=True, text=True, env=env)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def test_without_an_app_hook_the_synced_copy_answers(self):
        """SHEP-147: a machine that only runs tasks has no install of its own; cmd_allow falls back to the copy a sync left in
        ~/.local/share/shepherdr-tools/ask. It is HOME's own: a test's HOME, never the person's real one."""
        home = tempfile.mkdtemp()
        ask = os.path.join(home, ".local", "share", "shepherdr-tools", "ask")
        os.makedirs(ask)
        with open(os.path.join(ask, "ask-hook.sh"), "w") as f:
            f.write('[ "$SHEPHERDR_ASK_CHAINED" = 1 ] || exit 0; '
                    'echo \'{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"deny","message":"synced"}}}\'')
        out = self.run_allow("rm -rf build", None, home=home)
        self.assertEqual(json.loads(out.stdout)["hookSpecificOutput"]["decision"]["message"], "synced", out.stderr)
        # neither: nothing answers, and no other home's copy is asked
        self.assertEqual(self.run_allow("rm -rf build", None, home=tempfile.mkdtemp()).stdout, "")
        # this run itself: a throwaway HOME, so no test can reach the real copy (test/home_guard.py)
        self.assertNotEqual(os.path.realpath(os.path.expanduser("~")), home_guard.REAL)

    def test_a_claude_worker_asks_on_the_card_too(self):
        # SHEP-139: a Claude worker's question tool (AskUserQuestion) reached the card only where ~/.claude/settings.json
        # had Herdr's hook: a machine that only runs tasks (synced shepherdr-task, no Herdr app) showed just "Open terminal".
        # Its launch now carries the same hook as Codex's, in its --settings, once, beside what was there.
        sys.path.insert(0, BIN)
        from shepherdr_task import launch
        argv = launch.own_argv(["claude", "--settings", json.dumps({"fastMode": False, "hooks": {"Stop": [{"hooks": []}]}}), "go"])
        st = json.loads(argv[argv.index("--settings") + 1])
        [entry] = st["hooks"]["PermissionRequest"]
        self.assertIn(" _allow --command ", entry["hooks"][0]["command"])
        # dmalis/shepherdr#670: a day, as ask-hook.sh waits for Claude (at 30 minutes only its terminal could answer)
        self.assertEqual(entry["hooks"][0]["timeout"], 86400)
        self.assertFalse(st["fastMode"])
        self.assertIn("Stop", st["hooks"])
        # resumed (its argv given again): still one hook, and its allow rules not repeated
        again = launch.own_argv(argv)
        st2 = json.loads(again[again.index("--settings") + 1])
        self.assertEqual(len(st2["hooks"]["PermissionRequest"]), 1)
        self.assertEqual(st2["permissions"]["allow"], st["permissions"]["allow"])
        # dmalis/shepherdr#670: resumed with an older launch's 30 minutes, it waits a day too
        st["hooks"]["PermissionRequest"][0]["hooks"][0]["timeout"] = 1800
        old = launch.own_argv(argv[:argv.index("--settings") + 1] + [json.dumps(st)] + argv[argv.index("--settings") + 2:])
        [entry] = json.loads(old[old.index("--settings") + 1])["hooks"]["PermissionRequest"]
        self.assertEqual(entry["hooks"][0]["timeout"], 86400)
        # no --settings of its own: one is added
        plain = launch.own_argv(["claude", "go"])
        self.assertIn("PermissionRequest", json.loads(plain[2])["hooks"])

    def _task_tmp_root(self):
        """A temp folders' root of its own (task_tmp.roots()), with one task folder in it, and a worktree beside."""
        from unittest import mock
        sys.path.insert(0, BIN)
        from shepherdr_task import task_tmp
        root = tempfile.mkdtemp()
        tmp, other, tree = os.path.join(root, "abc123"), os.path.join(root, "zz9xy0"), tempfile.mkdtemp()
        os.mkdir(tmp)
        os.mkdir(other)
        p = mock.patch.object(task_tmp, "roots", lambda: [root])
        p.start()
        self.addCleanup(p.stop)
        return root, tmp, other, tree

    @staticmethod
    def _allowed(argv):
        return json.loads(argv[argv.index("--settings") + 1]).get("permissions", {}).get("allow", [])

    def test_a_claude_worker_reads_and_writes_its_temp_folder_without_asking(self):
        # dmalis/shepherdr#528: a worker reading its own proof page or screenshots in its task temp folder stopped on
        # Claude Code's "Read outside the working directories" prompt until the person answered. Its --settings now
        # allows Read and Edit of that one folder, as Claude Code writes an absolute path (//path), never --add-dir
        # (whose trust screen would hold every start: dmalis/shepherdr#212).
        sys.path.insert(0, BIN)
        from shepherdr_task import launch
        root, tmp, other, tree = self._task_tmp_root()
        mine = [f"Read(/{tmp}/**)", f"Edit(/{tmp}/**)"]
        argv = launch.own_argv(["claude", "--model", "opus", "go"], tree, tmp)
        self.assertNotIn("--add-dir", argv)
        self.assertTrue(mine[0].startswith("Read(//"))
        for r in mine:
            self.assertEqual(self._allowed(argv).count(r), 1)
        # resumed (a resume's argv carries its last --settings): once each, still its own commands too
        again = launch.own_argv(launch.resume_argv(argv, "11111111-2222-3333-4444-555555555555", tree), tree, tmp)
        self.assertEqual(again[-2:], ["--resume", "11111111-2222-3333-4444-555555555555"])
        self.assertEqual(self._allowed(again), self._allowed(argv))
        self.assertTrue(any(r.startswith("Bash(") for r in self._allowed(again)))
        # restarted with a new temp folder (the old one swept): the new one only, the old one never stays allowed
        moved = self._allowed(launch.own_argv(argv, tree, other))
        self.assertIn(f"Read(/{other}/**)", moved)
        self.assertFalse(any(tmp in r for r in moved))
        # none for a temp folder Shepherdr didn't make, or one in its worktree; none outside the temp root; none for Codex
        inside = os.path.join(tree, "abc123")
        os.mkdir(inside)
        stray = os.path.join(tempfile.mkdtemp(), "abc123")
        os.mkdir(stray)
        for bad in (None, inside, stray, os.path.join(root, "not-a-task-folder")):
            self.assertFalse(any(r.startswith(("Read(", "Edit(")) for r in self._allowed(launch.own_argv(["claude", "go"], tree, bad))), bad)
        self.assertNotIn(tmp, " ".join(launch.own_argv(argv, tree, None)), "a start with no temp folder drops the old rule")
        self.assertNotIn(tmp, " ".join(launch.own_argv(["codex", "-s", "workspace-write"], tree, tmp)))
        # someone's own rule on a path like it, outside the temp root, stays theirs
        theirs = f"Read(/{stray}/**)"
        kept = launch.own_argv(["claude", "--settings", json.dumps({"permissions": {"allow": [theirs]}}), "go"], tree, tmp)
        self.assertIn(theirs, self._allowed(kept))

    def test_a_temp_folder_under_a_path_with_a_space_gets_its_rules_too(self):
        # an install of its own (SHEPHERDR_HOME) may sit under "My Shepherdr": its temp folders are made there
        from unittest import mock
        sys.path.insert(0, BIN)
        from shepherdr_task import launch, task_tmp
        root = os.path.join(tempfile.mkdtemp(), "My Shepherdr", ".shep-tmp")
        tmp, tree = os.path.join(root, "abc123"), tempfile.mkdtemp()
        os.makedirs(tmp)
        with mock.patch.object(task_tmp, "roots", lambda: [root]):
            argv = launch.own_argv(["claude", "go"], tree, tmp)
            self.assertIn(f"Read(/{tmp}/**)", self._allowed(argv))
            self.assertIn(f"Edit(/{tmp}/**)", self._allowed(argv))
            self.assertTrue(launch._tmp_rule(f"Read(/{tmp}/**)"))
            # never a path with a glob character or a parenthesis in it
            odd = os.path.join(tempfile.mkdtemp(), "a*(b)")
            os.makedirs(os.path.join(odd, "abc123"))
            with mock.patch.object(task_tmp, "roots", lambda: [odd]):
                self.assertEqual(launch.tmp_rules(os.path.join(odd, "abc123"), tree), [])

    def test_a_carried_over_claude_worker_gets_its_temp_folder_rules(self):
        # dmalis/shepherdr#528: carry-over (carry_over.py) resumes a worker from its saved argv, not through launch():
        # one started before the rules gets them there; a reviewer, a helper and an Assistant don't
        sys.path.insert(0, BIN)
        from shepherdr_task import carry_over
        root, tmp, other, tree = self._task_tmp_root()
        wrap = ["env", "SHEPHERDR_BROWSER_TASK=dev#6", f"TMPDIR={tmp}", "sh", "-c", "take", "shepherdr-tmp", tmp]
        k = {"argv": [*wrap, "claude", "--model", "sonnet", "the brief"], "labels": {"shepherdr.task": "dev#6"}, "cwd": tree}
        argv, _ = carry_over.resume_command(k, {"session": "S1", "kind": "claude"})
        self.assertEqual(argv[:len(wrap)], wrap)
        self.assertEqual(argv[-2:], ["--resume", "S1"])
        self.assertIn(f"Read(/{tmp}/**)", self._allowed(argv))
        # started with them already: its own --settings carried, the rules once each
        again, _ = carry_over.resume_command({**k, "argv": argv}, {"session": "S2", "kind": "claude"})
        self.assertEqual(self._allowed(again).count(f"Edit(/{tmp}/**)"), 1)
        for lb in ({"shepherdr.task": "dev#6", "shepherdr.role": "reviewer"}, {"shepherdr.task": "dev#6", "shepherdr.role": "helper"}):
            argv, _ = carry_over.resume_command({**k, "labels": lb}, {"session": "S1", "kind": "claude"})
            self.assertNotIn("--settings", argv, lb)
        # an Assistant: no temp folder rules, only its question hook's day (dmalis/shepherdr#670)
        argv, _ = carry_over.resume_command({**k, "labels": {}}, {"session": "S1", "kind": "claude"})
        self.assertEqual(self._allowed(argv), [])

    def test_a_carried_over_claude_agent_waits_a_day_on_its_question(self):
        # dmalis/shepherdr#670: carry-over resumes from the saved argv: a worker launched with its hook's 30 minutes
        # and an Assistant launched with none of its own both wait a day from then on; a reviewer keeps its own
        sys.path.insert(0, BIN)
        from shepherdr_task import carry_over, launch
        allow = {"type": "command", "command": "/x/python3 /x/shepherdr-task _allow --command /x/shepherdr-task", "timeout": 1800}
        old = json.dumps({"fastMode": False, "hooks": {"PermissionRequest": [{"hooks": [allow]}], "Stop": [{"hooks": []}]}})
        worker = {"argv": ["claude", "--settings", old, "the brief"], "labels": {"shepherdr.task": "dev#6"}}
        argv, _ = carry_over.resume_command(worker, {"session": "S1", "kind": "claude"})
        st = json.loads(argv[argv.index("--settings") + 1])
        self.assertEqual([h["timeout"] for e in st["hooks"]["PermissionRequest"] for h in e["hooks"]], [86400])
        self.assertIn("_allow", st["hooks"]["PermissionRequest"][0]["hooks"][0]["command"])
        self.assertEqual((st["fastMode"], list(st["hooks"])), (False, ["PermissionRequest", "Stop"]))
        assistant = {"argv": ["sh", "-c", "x", "claude", "--model", "opus", "--settings", '{"fastMode":true}'], "labels": {}}
        argv, _ = carry_over.resume_command(assistant, {"session": "S2", "kind": "claude"})
        st = json.loads(argv[argv.index("--settings") + 1])
        self.assertTrue(st["fastMode"])
        self.assertEqual(st["hooks"]["PermissionRequest"], [{"hooks": [{"type": "command", "command": launch.ASK_WAIT_COMMAND, "timeout": 86400}]}])
        # resumed again: still one
        again, _ = carry_over.resume_command({**assistant, "argv": argv}, {"session": "S3", "kind": "claude"})
        self.assertEqual(len(json.loads(again[again.index("--settings") + 1])["hooks"]["PermissionRequest"]), 1)
        reviewer = {**worker, "labels": {"shepherdr.task": "dev#6", "shepherdr.role": "reviewer"}}
        argv, _ = carry_over.resume_command(reviewer, {"session": "S4", "kind": "claude"})
        self.assertEqual(json.loads(argv[argv.index("--settings") + 1]), json.loads(old))
        # a task worker restarted from an Assistant-style argv (the service's argvFor) keeps only its own hook
        mixed = json.dumps({"hooks": {"PermissionRequest": [{"hooks": [{"type": "command", "command": launch.ASK_WAIT_COMMAND, "timeout": 86400}]}]}})
        own = launch.own_argv(["claude", "--settings", mixed, "go"])
        [entry] = json.loads(own[own.index("--settings") + 1])["hooks"]["PermissionRequest"]
        self.assertIn(" _allow --command ", entry["hooks"][0]["command"])

    def test_launch_gives_a_claude_worker_its_temp_folder_on_start_resume_and_restart(self):
        # dmalis/shepherdr#528: every start of a task's Claude worker goes through launch(): a first start, a resume
        # (a carried-over or revived session) and a restart on another model or effort (shepherdr-task switch)
        from types import SimpleNamespace
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.launch as L
        from shepherdr_task import settings
        root, tmp, other, tree = self._task_tmp_root()
        ran = []

        def run(argv, *a, **k):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps({"address": "t9"}), "")
        s = SimpleNamespace(key=lambda t: "dev#6", dirty=False)
        task = {"id": 6, "title": "fake", "agents": []}
        with mock.patch.object(L, "run", run), mock.patch.object(L, "folder_for", lambda s, t: tree), \
                mock.patch.object(L.task_tmp, "ensure", lambda s, t: tmp), mock.patch.object(L, "mcp_wrap", lambda a, f: a), \
                mock.patch.object(L, "agent_name", lambda *a: "dev-6-fake"), mock.patch.object(L, "track", lambda *a: None), \
                mock.patch.object(L, "coordinator_tab", lambda a: None), mock.patch.object(L, "in_shell", lambda a: a), \
                mock.patch.object(L, "low_priority", lambda a, n: a), mock.patch.object(L, "clean_env", lambda a: a), \
                mock.patch.object(L, "guard_argv", lambda a: a):
            first = settings.argv_for({"agent": "claude", "model": "opus", "effort": "high", "perm": "auto"})
            L.launch(s, task, first, "sp1", message="the brief")
            started = ran[-1][ran[-1].index("claude"):]
            L.launch(s, task, first, "sp1", resume=L.resume_argv(started[:-1], "S1", tree))
            resumed = ran[-1][ran[-1].index("claude"):]
            # a restart on another effort: the service's argvFor keeps the live --settings, shepherdr-task switch starts it
            L.launch(s, task, settings.argv_for({"agent": "claude", "model": "sonnet", "effort": "low", "perm": "auto"}), "sp1")
            restarted = ran[-1][ran[-1].index("claude"):]
            L.launch(s, task, first, "sp1", role="reviewer")
            reviewer = ran[-1][ran[-1].index("claude"):]
        for argv in (started, resumed, restarted):
            self.assertIn(f"Read(/{tmp}/**)", self._allowed(argv), argv)
            self.assertIn(f"Edit(/{tmp}/**)", self._allowed(argv), argv)
        self.assertIn(f"TMPDIR={tmp}", ran[0])
        # dmalis/shepherdr#560: oh-my-zsh's update prompt never holds an agent's start, a worker's or a reviewer's
        self.assertTrue(all("DISABLE_AUTO_UPDATE=true" in argv for argv in ran), ran)
        self.assertIn("--resume", resumed)
        self.assertIn("low", restarted)
        self.assertNotIn(tmp, " ".join(reviewer), "a reviewer keeps its own launch settings (settings.reviewer_command)")

    def test_the_card_hook_where_only_tasks_run(self):
        # no Shepherdr install here: the copy a sync left in ~/.local/share/shepherdr-tools/ask is the card's hook
        home = tempfile.mkdtemp()
        os.makedirs(os.path.join(home, ".local", "share", "shepherdr-tools", "ask"))
        hook = os.path.join(home, ".local", "share", "shepherdr-tools", "ask", "ask-hook.sh")
        with open(hook, "w") as f:
            f.write("exit 0\n")
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
                "from shepherdr_task.launch import ask_hook; print(ask_hook())")
        env = {**os.environ, "HOME": home, "SHEPHERDR_SHARE": os.path.join(home, "none")}
        out = subprocess.run([sys.executable, "-c", code, BIN], capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), hook, out.stderr)
        # Shepherdr's own install has one: that one first
        own = os.path.join(home, "share", "hooks", "ask-hook.sh")
        os.makedirs(os.path.dirname(own))
        open(own, "w").close()
        out = subprocess.run([sys.executable, "-c", code, BIN], capture_output=True, text=True, env={**env, "SHEPHERDR_SHARE": os.path.join(home, "share")})
        self.assertEqual(out.stdout.strip(), own, out.stderr)

    def test_the_install_folder_is_found_from_where_shepherdr_task_lives(self):
        """3.2: the hook, the install record and the rest of Shepherdr's own folder are beside this shepherdr-task
        (<SHARE>/mods/tasks/bin/shepherdr_task): in a checkout the repo, installed ~/.local/share/shepherdr; a lone
        zipapp (a sync's copy in ~/.local/bin) has none beside it and looks in ~/.local/share/shepherdr."""
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
                "from shepherdr_task import base, launch; print(base.SHARE); print(launch.ask_hook())")
        env = {k: v for k, v in os.environ.items() if k != "SHEPHERDR_SHARE"}
        out = subprocess.run([sys.executable, "-c", code, BIN], capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.split(), [ROOT, os.path.join(ROOT, "hooks", "ask-hook.sh")], out.stderr)
        home = tempfile.mkdtemp()
        zipped = os.path.join(home, ".local", "bin", "shepherdr-task")
        os.makedirs(os.path.dirname(zipped))
        sys.path.insert(0, BIN)
        from shepherdr_task import base
        with open(zipped, "wb") as f:
            f.write(base.bundle())
        code = "import sys; sys.path.insert(0, sys.argv[1]); from shepherdr_task import base; print(base.SHARE)"
        out = subprocess.run([sys.executable, "-c", code, zipped], capture_output=True, text=True, env={**env, "HOME": home})
        self.assertEqual(out.stdout.strip(), os.path.join(home, ".local", "share", "shepherdr"), out.stderr)

    def test_a_sync_takes_the_card_hook_along(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import machines
        app = tempfile.mkdtemp()
        os.makedirs(os.path.join(app, "hooks"))
        for name in ("ask-hook.sh", "ask-end.py"):
            with open(os.path.join(app, "hooks", name), "w") as f:
                f.write(f"# {name}\n")
        from unittest import mock
        with mock.patch.object(machines, "SHARE", app):
            files = {f["path"]: f for f in machines.manifest()["files"]}
        self.assertEqual(files[".local/share/shepherdr-tools/ask/ask-hook.sh"]["data"], b"# ask-hook.sh\n")
        self.assertEqual(files[".local/share/shepherdr-tools/ask/ask-hook.sh"]["mode"], 0o755)
        self.assertIn(".local/share/shepherdr-tools/ask/ask-end.py", files)

    def test_a_sync_takes_the_browser_and_the_desktop_along(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import machines
        from unittest import mock
        here = tempfile.mkdtemp()
        for name in ("shepherdr-browser", "shepherdr-desktop"):
            with open(os.path.join(here, name), "w") as f:
                f.write(f"#!/bin/sh\n# {name}\n")
        real = lambda rel: os.path.join(here, os.path.basename(rel)) if os.path.basename(rel) in ("shepherdr-browser", "shepherdr-desktop") else None  # noqa: E731
        with mock.patch.object(machines, "_real", real):
            files = {f["path"]: f for f in machines.manifest()["files"]}
        for name in ("shepherdr-browser", "shepherdr-desktop"):
            self.assertEqual(files[f".local/bin/{name}"]["data"], f"#!/bin/sh\n# {name}\n".encode())
            self.assertEqual(files[f".local/bin/{name}"]["mode"], 0o755)
        with mock.patch.object(machines, "_real", lambda rel: None):  # a machine without them passes none on
            self.assertFalse([f for f in machines.manifest()["files"] if "shepherdr-desktop" in f["path"] or "shepherdr-browser" in f["path"]])

    def test_a_sync_takes_herdr_mcp_along(self):
        """MCP Apps on other machines: shepherdr-mcp's launcher and its one-file build go where the other tools go, from
        Shepherdr's install (web/dist) or from a copy a sync left (beside it); a launcher without its build ships none."""
        sys.path.insert(0, BIN)
        from shepherdr_task import machines
        from unittest import mock
        for shape in ("installed", "synced", "none"):
            root = tempfile.mkdtemp()
            os.makedirs(os.path.join(root, "bin"))
            launcher = os.path.join(root, "bin", "shepherdr-mcp")
            with open(launcher, "w") as f:
                f.write("#!/bin/sh\n# shepherdr-mcp\n")
            js = {"installed": os.path.join(root, "web", "dist", "shepherdr-mcp.mjs"), "synced": os.path.join(root, "shepherdr-mcp.mjs")}.get(shape)
            if js:
                os.makedirs(os.path.dirname(js), exist_ok=True)
                with open(js, "w") as f:
                    f.write("// the gateway\n")
            real = lambda rel, launcher=launcher: launcher if rel == ".local/bin/shepherdr-mcp" else None  # noqa: E731
            with mock.patch.object(machines, "_real", real), mock.patch.object(machines, "HOME", tempfile.mkdtemp()):
                m = machines.manifest()
            files = {f["path"]: f for f in m["files"]}
            links = {x["path"]: x["target"] for x in m["links"]}
            if shape == "none":
                self.assertFalse([p for p in files if "mcp" in p])
                self.assertNotIn(".local/bin/shepherdr-mcp", links)
                continue
            self.assertEqual(files[".local/share/shepherdr-tools/mcp/bin/shepherdr-mcp"]["data"], b"#!/bin/sh\n# shepherdr-mcp\n")
            self.assertEqual(files[".local/share/shepherdr-tools/mcp/bin/shepherdr-mcp"]["mode"], 0o755)
            self.assertEqual(files[".local/share/shepherdr-tools/mcp/shepherdr-mcp.mjs"]["data"], b"// the gateway\n")
            self.assertEqual(links[".local/bin/shepherdr-mcp"], ".local/share/shepherdr-tools/mcp/bin/shepherdr-mcp")

    def test_its_desktop_never_asks_as_its_browser(self):
        """3.2: a worker's shepherdr-desktop commands are its own, as shepherdr-browser's: by bare name or the path on PATH, in
        Claude's allow rules and in the hook's answer; not where there is none, and nothing chained."""
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import launch
        which = lambda n: {"shepherdr-browser": "/b/shepherdr-browser", "shepherdr-desktop": "/b/shepherdr-desktop"}.get(n)  # noqa: E731
        own = lambda c: launch.own_command("/x/shepherdr-task", c)  # noqa: E731
        with mock.patch.object(launch.shutil, "which", which), mock.patch.object(launch, "browser_path", lambda: "/b/shepherdr-browser"), \
                mock.patch.object(launch, "desktop_path", lambda: "/b/shepherdr-desktop"):
            for c in ("shepherdr-desktop snapshot", "/b/shepherdr-desktop click @e3", "shepherdr-desktop hands 'a sign-in code'", "shepherdr-browser snapshot -i"):
                self.assertTrue(own(c), c)
            for c in ("shepherdr-desktop", "/elsewhere/shepherdr-desktop snapshot", "shepherdr-desktop snapshot && rm -rf build"):
                self.assertFalse(own(c), c)
            self.assertEqual(launch.tool_name("/b/shepherdr-desktop", "/x/shepherdr-task"), "@shepherdr-desktop")
            rules = launch.own_rules("/x/shepherdr-task")
            for r in ("Bash(/b/shepherdr-desktop:*)", "Bash(shepherdr-desktop:*)", "Bash(/b/shepherdr-browser:*)"):
                self.assertIn(r, rules)
        with mock.patch.object(launch.shutil, "which", which), mock.patch.object(launch, "browser_path", lambda: "/b/shepherdr-browser"), \
                mock.patch.object(launch, "desktop_path", lambda: None):
            self.assertFalse(own("shepherdr-desktop snapshot"))
            self.assertFalse([r for r in launch.own_rules("/x/shepherdr-task") if "shepherdr-desktop" in r])
        self.assertIn("shepherdr-desktop's (your desktop)", open(os.path.join(BIN, "shepherdr_task", "launch.py")).read())

    def test_codex_waits_as_long_as_the_card(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import launch
        argv = launch.own_argv(["codex", "--sandbox", "workspace-write"])
        self.assertIn(f"timeout={launch.ASK_TIMEOUT}", argv[2])
        self.assertEqual(launch.ASK_TIMEOUT, 1800)

    def test_full_access_codex_skips_its_trust_screens_in_the_task_folder(self):
        """SHEP-569: a Full access Codex stopped on "Trust this folder?" and "Hooks need review" in a task's folder.
        It gets Codex's documented -c projects trust (the worktree and its repo's main folder) and
        --dangerously-bypass-hook-trust; other modes keep both screens for the person."""
        sys.path.insert(0, BIN)
        from shepherdr_task import launch, settings
        repo = os.path.realpath(tempfile.mkdtemp(prefix="trust-repo-"))
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "x"], check=True)
        wt = os.path.join(os.path.realpath(tempfile.mkdtemp(prefix="trust-wt-")), "task-a")
        subprocess.run(["git", "-C", repo, "worktree", "add", "-q", wt], check=True)
        full = launch.own_argv(settings.argv_for({"agent": "codex", "perm": "full"}), wt)
        self.assertNotIn("--dangerously-bypass-hook-trust", full)   # dmalis/shepherdr#736: hook trust stays the person's
        trust = next(a for a in full if a.startswith("projects="))
        self.assertEqual(trust, "projects={" + json.dumps(wt) + '={trust_level="trusted"},' + json.dumps(repo)
                         + '={trust_level="trusted"}}')
        self.assertEqual(full[0], "codex")
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", full)
        for perm in ("auto", "approve", "read-only"):
            other = launch.own_argv(settings.argv_for({"agent": "codex", "perm": perm}), wt)
            self.assertNotIn("--dangerously-bypass-hook-trust", other)
            self.assertFalse([a for a in other if a.startswith("projects=")])
        self.assertNotIn("--dangerously-bypass-hook-trust", launch.own_argv(["codex", "--yolo"]))   # no folder: nothing

    def test_a_codex_workers_proof_and_commits_never_ask(self):
        """#866: Codex's sandbox can't write Shepherdr's stores nor git's data, so a Codex worker runs its proof and
        commits escalated: its own hook allows exactly those (not a Claude worker's, nor anything chained or riskier)."""
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import launch
        with mock.patch.object(launch.shutil, "which", lambda n: None):
            own = lambda c, sb=True: launch.own_command("/x/shepherdr-task", c, sb)  # noqa: E731
            for c in ("shepherdr-artifact publish /tmp/p --title 'X · Proof'", "shepherdr-artifact guide", "shepherdr-artifact update a-1 /tmp/p",
                      "git add calc.py", "git commit -m 'Fix add'", "/x/shepherdr-task ready SHEP-1 --summary hi"):
                self.assertTrue(own(c), c)
            for c in ("shepherdr-artifact publish /tmp/p --custom", "shepherdr-artifact rm a-1", "git push", "git -c core.hooksPath=/tmp commit",
                      "git -C /elsewhere commit -m x", "git add . && git commit -m x", "git commit -m \"$(id)\"", "rm -rf build"):
                self.assertFalse(own(c), c)
            self.assertFalse(own("git commit -m x", False))
            self.assertFalse(own("shepherdr-artifact publish /tmp/p", False))
        # its review: the reviewer the brief's Reviewer line gives, read-only, and its own helpers only
        from shepherdr_task.settings import reviewer_command
        rv = reviewer_command("codex", folder=tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "demo#1"}):
            own = lambda c, sb=True: launch.own_command("/x/shepherdr-task", c, sb)  # noqa: E731
            yes = [f"hc run --bg --name demo-1-review --label \"shepherdr.task=$SHEPHERDR_BROWSER_TASK\" --label shepherdr.role=reviewer "
                   f"--label shepherdr.agent=codex -- {rv} 'Review it: \"ok\" & $x'",
                   "hc run --bg --name demo-1-review -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --strict-mcp-config --model opus 'review'",
                   f"hc run --bg --name demo-1-review -- {reviewer_command('claude', 'opus', 'high')} 'review'",
                   "hc wait demo-1-review --timeout 600", "hc read demo-1-review --lines 400", "hc kill demo-1-review"]
            no = ["hc run --bg --name demo-1-review -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --dangerously-skip-permissions x",
                  "hc run --bg --name demo-1-review -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash,Edit x",
                  "hc run --bg --name demo-1-review -- claude --permission-mode plan x",
                  "hc run --bg --name demo-1-review -- env \"CLAUDE_CONFIG_DIR=$HOME\" claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash x",
                  "hc run --bg --name demo-1-review -- codex --no-daemon --sandbox read-only --ask-for-approval never "
                  "-c sandbox_mode=\"danger-full-access\" x",
                  "hc run --bg --name demo-1-review -- sh -c 'rm -rf /'", "hc run --bg --name x -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash x",
                  "hc kill t15q", "hc send demo-1-review hi", "hc keys t15q enter", "hc keys demo-1-review --text 'rm -rf /'",
                  # its trust or sign-in screen is the person's to answer (AGENTS.md "Nothing that risks a ban")
                  "hc keys demo-1-review enter", "hc keys demo-1-review down enter",
                  # #1458: only its own templates folder, never another
                  "hc run --bg --name demo-1-review -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --strict-mcp-config --add-dir=/ x",
                  "hc run --bg --name demo-1-review -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --strict-mcp-config --add-dir= x",
                  "hc run --bg --name demo-1-review -- claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --strict-mcp-config --add-dir /etc x"]
            for c in yes:
                self.assertTrue(own(c), c)
            for c in no:
                self.assertFalse(own(c), c)
            self.assertFalse(own(yes[3], False))
        argv = launch.own_argv(["codex", "-s", "workspace-write"])
        self.assertIn(" _allow --command ", argv[2])
        self.assertIn(" --sandboxed", argv[2])
        claude = json.loads(launch.own_argv(["claude", "go"])[2])["hooks"]["PermissionRequest"][0]["hooks"][0]["command"]
        self.assertNotIn("--sandboxed", claude)

    def test_a_tool_by_its_full_path_is_the_same_tool(self):
        """#1098: a Codex worker's `/…/hc read <its reviewer>` asked (and hung on the card) where the bare `hc read`
        ran at once. A tool written by its full path, or shepherdr-task by its bare name when PATH's is this one, matches."""
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import launch
        d = tempfile.mkdtemp()
        tools = {}
        for name in ("hc", "shepherdr-artifact", "shepherdr-task"):
            tools[name] = os.path.join(d, name)
            open(tools[name], "w").close()
        os.symlink(tools["hc"], os.path.join(d, "hc-link"))
        with mock.patch.object(launch.shutil, "which", lambda n: tools.get(n)), \
                mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "demo#1"}):
            own = lambda c, sb=True: launch.own_command(tools["shepherdr-task"], c, sb)  # noqa: E731
            for c in (f"{d}/hc read demo-1-review --lines 400", f"{d}/hc-link wait demo-1-review --timeout 600",
                      "hc get demo-1-review --json", f"{d}/shepherdr-artifact publish /tmp/p", "shepherdr-task status SHEP-1 hi",
                      f"{d}/shepherdr-task ready SHEP-1 --summary hi"):
                self.assertTrue(own(c), c)
            for c in ("/tmp/evil/hc read demo-1-review", f"{d}/hc send demo-1-review hi", "/tmp/evil/shepherdr-task status x",
                      f"{d}/hc read t15q", "/tmp/x/git commit -m x"):
                self.assertFalse(own(c), c)
            # shepherdr-task on PATH that isn't this one: its bare name isn't this launch's
            self.assertFalse(launch.own_command("/elsewhere/shepherdr-task", "shepherdr-task status SHEP-1 hi", True))

    def test_a_codex_worker_leaves_project_and_hook_trust_to_the_person(self):
        sys.path.insert(0, BIN)
        from shepherdr_task import launch
        argv = launch.own_argv(["codex", "-s", "workspace-write"], "/untrusted/worktree")
        self.assertTrue(any(arg.startswith("hooks.PermissionRequest=") for arg in argv))
        self.assertFalse(any(arg.startswith(("projects=", "hooks.state=")) for arg in argv))
        self.assertNotIn("--dangerously-bypass-hook-trust", argv)

    def test_a_claude_worker_never_compacts_while_idle(self):
        """#1021: a Ready Claude worker flipped to Working about hourly: Claude Code's idle compaction is a turn."""
        sys.path.insert(0, BIN)
        from shepherdr_task import launch
        st = json.loads(launch.own_argv(["claude", "go"])[2])
        self.assertIs(st["idleCompaction"], False)
        mine = launch.own_argv(["claude", "--settings", json.dumps({"idleCompaction": True}), "go"])
        self.assertIs(json.loads(mine[2])["idleCompaction"], True)  # the person's own argv says otherwise: theirs


class CodexTrustsTaskFolders(unittest.TestCase):
    """dmalis/shepherdr#784: Settings › Agents › Trust task folders (agents.codex_trust_tasks, off by default). On, a
    Codex worker or reviewer started in a task's own worktree gets Codex's documented `-c projects=` trust for that
    folder's real path, for that run only; never a --here task's folder, the repo's main folder or a parent."""

    def setUp(self):
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import codex_trust, launch, review_records, settings
        self.mock, self.trust, self.launch, self.records, self.settings = mock, codex_trust, launch, review_records, settings
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="trust-"))
        self.repo = os.path.join(self.dir, "repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "x"], check=True)
        self.wt = os.path.join(self.dir, "worktrees", "task-a")
        subprocess.run(["git", "-C", self.repo, "worktree", "add", "-q", self.wt], check=True)
        # the task records its worktree through a link: the trust names the real folder
        self.link = os.path.join(self.dir, "link")
        os.symlink(os.path.join(self.dir, "worktrees"), self.link)
        self.file = os.path.join(self.dir, "settings.json")
        p = mock.patch.object(settings, "SETTINGS", self.file)
        p.start()
        self.addCleanup(p.stop)

    def set(self, everywhere=None, sp1=None, sp1_folder=None):
        d = {}
        if everywhere is not None:
            d["everywhere"] = {"agents": {"codex_trust_tasks": everywhere}}
        if sp1 is not None:
            d["spaces"] = {"sp1": {"folder": sp1_folder or os.path.join(self.dir, "elsewhere"),
                                   "agents": {"codex_trust_tasks": sp1}}}
        with open(self.file, "w") as f:
            json.dump(d, f)

    def S(self, kind="repo", tasks=()):
        class S:
            loc = {"folder": self.repo, "kind": kind}
            data = {"tasks": list(tasks)}
            dirty = False
            key = ref = name = lambda self, t: "X-1"
        return S()

    def task(self, mode="worktree"):
        """a task in the worktree Herdr made for it (folder_for's worktree_made), recorded through a link"""
        wt = os.path.join(self.link, "task-a")
        return {"id": 1, "title": "x", "mode": mode, "agents": [], **({"worktree": wt, "worktree_made": wt} if mode == "worktree" else {})}

    def trusts(self, argv):
        return [argv[i + 1] for i, a in enumerate(argv) if a == "-c" and i + 1 < len(argv) and argv[i + 1].startswith("projects=")]

    def worker_argv(self, task, space="sp2", argv=("codex", "-s", "workspace-write"), s=None):
        """the hc run launch() makes for a worker, as it would start it"""
        seen = []

        def run(cmd, *a, **kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"address": "t1"}), "")
        m = self.mock
        with m.patch.object(self.launch, "run", run), m.patch.object(self.launch, "track", lambda *a: None), \
                m.patch.object(self.launch, "agent_name", lambda *a: "x-1"), \
                m.patch.object(self.launch.task_tmp, "ensure", lambda *a: None), \
                m.patch.dict(os.environ, {"SHEPHERDR_MCP": os.path.join(self.dir, "no-mcp")}):
            self.launch.launch(s or self.S(), task, list(argv), space)
        return seen[-1]

    def want(self):
        return "projects={" + json.dumps(self.wt) + '={trust_level="trusted"}}'

    def test_on_a_codex_worker_trusts_its_own_worktree_only(self):
        self.set(everywhere=True)
        got = self.trusts(self.worker_argv(self.task()))
        self.assertEqual(got, [self.want()])
        self.assertNotIn(self.repo, got[0])
        self.assertNotIn(self.link, got[0])

    def test_off_by_default_and_off_nothing_is_added(self):
        # no key anywhere (upstream's DEFAULTS have none): off
        self.assertNotIn("codex_trust_tasks", self.settings.DEFAULTS["agents"])
        self.assertEqual(self.trusts(self.worker_argv(self.task())), [])
        self.set(everywhere=False)
        self.assertEqual(self.trusts(self.worker_argv(self.task())), [])

    def test_a_here_task_never_gets_it(self):
        self.set(everywhere=True)
        self.assertEqual(self.trusts(self.worker_argv(self.task("here"))), [])
        # nor any folder that isn't the task's own worktree (its repo, the worktrees' parent)
        for other in (self.repo, os.path.dirname(self.wt)):
            self.assertEqual(self.trust.argv_for(["codex"], self.task(), other, True), ["codex"])

    def test_a_space_s_own_value_wins(self):
        self.set(everywhere=True, sp1=False)
        self.assertEqual(self.trusts(self.worker_argv(self.task(), "sp1")), [])
        self.assertEqual(self.trusts(self.worker_argv(self.task(), "sp2")), [self.want()])
        self.set(everywhere=False, sp1=True)
        self.assertEqual(self.trusts(self.worker_argv(self.task(), "sp1")), [self.want()])

    def test_a_space_without_its_own_value_follows_everywhere_only(self):
        """as its Settings page shows it ("Same as Everything"): never the value of another space on the same folder"""
        self.set(everywhere=False, sp1=True, sp1_folder=self.repo)
        self.assertEqual(self.trusts(self.worker_argv(self.task(), "sp2")), [])
        self.assertIs(self.trust.on("sp2"), False)
        self.assertIs(self.trust.on("vm/sp1"), True)  # a remote space's id, as labels name it

    def test_an_adopted_worktree_never_gets_it(self):
        """--branch on a started task takes a worktree it didn't make (launch.adopt_branch): not trusted"""
        self.set(everywhere=True)
        t = {"id": 1, "title": "x", "mode": "here", "agents": [], "state": "working"}
        self.launch.adopt_branch(self.S(tasks=[t]), t, "task-a")
        self.assertEqual(os.path.realpath(t["worktree"]), self.wt)
        self.assertNotIn("worktree_made", t)
        self.assertEqual(self.trusts(self.worker_argv(t)), [])
        # nor a task from before #784 that never recorded one, or one whose record names another folder
        old = self.task()
        old.pop("worktree_made")
        self.assertEqual(self.trusts(self.worker_argv(old)), [])
        other = dict(self.task(), worktree_made=self.repo)
        self.assertEqual(self.trusts(self.worker_argv(other)), [])

    def test_a_worktree_herdr_makes_gets_it(self):
        """folder_for makes it and records it as worktree_made; the worker started there is trusted"""
        self.set(everywhere=True)
        root = os.path.join(self.dir, "made")
        t = {"id": 2, "title": "y", "mode": "worktree", "agents": [], "state": "todo"}
        with self.mock.patch.object(self.launch, "WORKTREES", root):
            got = self.trusts(self.worker_argv(t, s=self.S(tasks=[t])))
        self.assertTrue(os.path.realpath(t["worktree"]).startswith(os.path.realpath(root) + os.sep))
        self.assertEqual(t["worktree_made"], t["worktree"])
        self.assertEqual(t["worktree_own"]["path"], t["worktree"])   # #1029: made here, so the boundary's own too
        self.assertTrue(self.launch.own_checkout(t["worktree_own"], t["worktree"]))
        self.assertEqual(got, ["projects={" + json.dumps(os.path.realpath(t["worktree"])) + '={trust_level="trusted"}}'])

    def test_any_folder_name_is_valid_toml_for_codex(self):
        """Codex reads -c's value as TOML: a name with an emoji, a quote or a backslash names the same folder"""
        import tomllib
        wt = os.path.join(self.dir, 'wt 🚀 "q" \\b', "task-b")
        subprocess.run(["git", "-C", self.repo, "worktree", "add", "-q", wt], check=True)
        t = {"id": 3, "mode": "worktree", "worktree": wt, "worktree_made": wt}
        got = self.trusts(self.trust.argv_for(["codex"], t, wt, True))
        self.assertEqual(len(got), 1)
        self.assertEqual(tomllib.loads(got[0]), {"projects": {os.path.realpath(wt): {"trust_level": "trusted"}}})
        self.assertIsNone(self.trust.toml_str("bad \udcff name"))  # not UTF-8: no trust rather than a wrong one

    def test_the_reviewer_herdr_starts_carries_it(self):
        """review_records.start's own hc run: the Codex reviewer's argv has the trust with the switch on, none off"""
        from shepherdr_task import review_issues

        class Started(Exception):
            pass

        def started(on):
            self.set(everywhere=on)
            seen = []

            def run(cmd, *a, **kw):
                if cmd[0] == "hc":
                    seen.append(cmd)
                    raise Started()
                return subprocess.run(cmd, *a, capture_output=True, text=True, **{k: v for k, v in kw.items() if k == "env"})
            m, rr = self.mock, self.records
            t = dict(self.task(), state="working", space="sp2")
            with m.patch.object(rr, "run", run), m.patch.object(rr, "hc_json", lambda *a: None), \
                    m.patch.object(rr, "last_round", lambda *a, **k: None), m.patch.object(rr, "fork_of", lambda *a: True), \
                    m.patch.object(rr, "prompt_for", lambda *a, **k: "review"), \
                    m.patch.object(review_issues, "write", lambda *a, **k: (None, None)), self.assertRaises(Started):
                rr.start(self.S(), t, t["worktree"], "abc", 1, 1, reviewer={"agent": "codex", "command": "codex --sandbox read-only"})
            argv = seen[0][seen[0].index("--") + 1:]
            return argv

        on = started(True)
        self.assertEqual(on, ["codex", "-c", self.want(), "--sandbox", "read-only", "review"])
        self.assertEqual(started(False), ["codex", "--sandbox", "read-only", "review"])

    def test_a_codex_reviewer_gets_it_after_its_codex_word(self):
        self.set(everywhere=True)
        rv = ["env", "PATH=/n/bin:/usr/bin", "/n/bin/codex", "--sandbox", "read-only", "-c", 'model="x"']
        got = self.trust.trusted(self.S(), self.task(), rv, self.wt, "sp2")
        self.assertEqual(got, rv[:3] + ["-c", self.want()] + rv[3:])
        # a Claude reviewer, or the switch off: as it was
        claude = ["env", "PATH=/n/bin", "claude", "--permission-mode", "dontAsk"]
        self.assertEqual(self.trust.trusted(self.S(), self.task(), claude, self.wt, "sp2"), claude)
        self.set(everywhere=False)
        self.assertEqual(self.trust.trusted(self.S(), self.task(), rv, self.wt, "sp2"), rv)

    def test_full_access_keeps_its_own_trust_once(self):
        """upstream's codex_full_trust trusts the worktree and the main folder; a second -c projects= would replace it"""
        self.set(everywhere=True)
        full = self.settings.argv_for({"agent": "codex", "perm": "full"})
        got = self.trusts(self.worker_argv(self.task(), argv=[a for a in full if a != "--no-daemon"]))
        self.assertEqual(len(got), 1)
        self.assertIn(json.dumps(self.repo), got[0])

    def test_the_seams_it_hooks(self):
        """pins the two places it is called from, after upstream's own argv is built (launch.launch, review_records.start)"""
        import inspect
        src = inspect.getsource(self.launch.launch)
        self.assertLess(src.index("own_argv(cmd, own_worktree(s, task), tmp)"),   # #1061: confirmed or moved first
                        src.index("codex_trust.trusted(s, task, cmd, folder_for(s, task), space)"))
        src = inspect.getsource(self.records.start)
        self.assertLess(src.index('argv = expand(rv["command"])'), src.index('codex_trust.trusted(s, t, argv, wt, t.get("space"))'))
        self.assertIn("wt", inspect.signature(self.records.start).parameters)
        self.assertEqual(list(inspect.signature(self.launch.folder_for).parameters), ["s", "task", "away"])
        # folder_for records each worktree it makes; one it finds registered keeps the mark only if the task had it
        # (#1029, Codex 5: test_task_delivery's reuse test); adopt_branch, which takes one, never does
        src = inspect.getsource(self.launch.folder_for)
        self.assertEqual(src.count("worktree_made=path"), 1)
        self.assertNotIn("worktree_made", inspect.getsource(self.launch.adopt_branch))


class CodexGuardianRollout(unittest.TestCase):
    """GitHub #1201: a Codex process holds its approval reviewer's ("guardian") rollout open beside its own (and
    its spawned helpers'). The task's recorded session and the Assistant's saved resume record (shepherdr.resume) must
    name its own conversation, whichever file it opened first."""

    OWN, GUARDIAN, HELPER = ("00000000-0000-0000-0000-00000000000" + c for c in "cab")

    def setUp(self):
        sys.path.insert(0, BIN)
        import shepherdr_task.sessions as sessions
        import shepherdr_task.revive as revive
        self.sessions, self.revive = sessions, revive
        sessions._table["at"] = None
        self.addCleanup(lambda: sessions._table.update(at=None, children={}))
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d))

        def rollout(n, sid, source):
            f = os.path.join(d, f"rollout-2026-11-21T10-00-0{n}-{sid}.jsonl")
            with open(f, "w") as out:
                out.write(json.dumps({"timestamp": "2026-11-21T10:00:00.000Z", "type": "session_meta",
                                      "payload": {"id": sid, "cwd": "/w", "originator": "codex-tui", "source": source}}) + "\n")
            return f
        self.guardian = rollout(1, self.GUARDIAN, {"subagent": {"other": "guardian"}})
        self.helper = rollout(2, self.HELPER, {"subagent": {"thread_spawn": {"parent_thread_id": self.OWN, "depth": 1}}})
        self.own = rollout(3, self.OWN, "cli")

    def holding(self, files):
        code = "import sys,time\nfs=[open(p) for p in sys.argv[1:]]\nprint(1,flush=True)\ntime.sleep(30)"
        p = subprocess.Popen([sys.executable, "-c", code, *files], stdout=subprocess.PIPE)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        p.stdout.readline()
        return p.pid

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "reads /proc")
    def test_session_is_its_own_never_the_guardians(self):
        for order in ([self.guardian, self.helper, self.own], [self.own, self.guardian], [self.helper, self.own]):
            self.assertEqual(self.sessions.session_of(self.holding(order)), (self.OWN, self.own), order)
        # its own not written yet: nothing, rather than the guardian
        self.assertEqual(self.sessions.session_of(self.holding([self.guardian, self.helper])), (None, None))

    def test_through_lsof_as_on_macos(self):
        from unittest import mock
        from types import SimpleNamespace
        out = "p4242\n" + "".join(f"f{i}\nn{f}\n" for i, f in enumerate([self.guardian, self.helper, self.own]))
        real_isdir = os.path.isdir
        for on_path in (True, False):
            with self.subTest(on_path=on_path):
                lsof = "/custom/bin/lsof" if on_path else "/usr/sbin/lsof"
                tools = {"/usr/sbin/lsof": "/usr/sbin/lsof", **({"lsof": lsof} if on_path else {})}
                with mock.patch.object(self.sessions.os.path, "isdir", lambda p: False if p.startswith("/proc") else real_isdir(p)), \
                        mock.patch.object(self.sessions.shutil, "which", tools.get), \
                        mock.patch.object(self.sessions, "run", lambda args, **kw: SimpleNamespace(stdout=out if args[0] == lsof else "")):
                    self.assertEqual(self.sessions.session_of(4242), (self.OWN, self.own))

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "reads /proc")
    def test_the_assistants_resume_record_names_its_own_session(self):
        pid = self.holding([self.guardian, self.own])
        k = {"address": "t1", "pid": 1, "cwd": "/w", "argv": ["codex", "resume", self.OWN],
             "foreground": {"pid": pid, "argv": ["codex", "resume", self.OWN], "cwd": "/w"}}
        rec = self.revive.record_of(k)
        self.assertEqual((rec["session"], rec["log"]), (self.OWN, self.own))
        self.assertEqual(self.revive.resume_argv(rec["kind"], rec["argv"], rec["session"]), ["codex", "resume", self.OWN])

    def test_a_rollout_with_no_meta_yet_still_counts(self):
        empty = os.path.join(os.path.dirname(self.own), f"rollout-2026-11-21T10-00-04-{self.OWN}.jsonl")
        open(empty, "w").close()
        self.assertFalse(self.sessions.subagent_rollout(empty))
        self.assertFalse(self.sessions.subagent_rollout(self.own))
        self.assertTrue(self.sessions.subagent_rollout(self.guardian))
        self.assertTrue(self.sessions.subagent_rollout(self.helper))


class ClaudeConfigDir(unittest.TestCase):
    """GitHub #1120: an agent run with its own CLAUDE_CONFIG_DIR (a profile per folder, a dev container's /app/claude)
    keeps its session file and log there; shepherdr-task reads the folder from the process's environment (/proc, else
    ps -E on macOS) and finds them, never only ~/.claude."""
    SID = "11111111-2222-3333-4444-555555555555"

    def setUp(self):
        sys.path.insert(0, BIN)
        import shepherdr_task.sessions as sessions
        self.sessions = sessions
        sessions._table["at"] = None
        self.addCleanup(lambda: sessions._table.update(at=None, children={}))
        self.root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root))
        self.cfg = os.path.join(self.root, "app_claude")
        os.makedirs(os.path.join(self.cfg, "projects", "-w"))
        os.makedirs(os.path.join(self.cfg, "sessions"))
        self.log = os.path.join(self.cfg, "projects", "-w", self.SID + ".jsonl")
        open(self.log, "w").close()
        from unittest import mock
        p = mock.patch.object(sessions, "HOME", os.path.join(self.root, "home"))
        p.start()
        self.addCleanup(p.stop)

    def name_session(self, pid):
        with open(os.path.join(self.cfg, "sessions", f"{pid}.json"), "w") as f:
            json.dump({"pid": pid, "sessionId": self.SID}, f)

    @unittest.skipUnless(os.path.isfile("/proc/self/environ"), "reads /proc")
    def test_the_session_in_the_processs_own_config_dir(self):
        p = subprocess.Popen([sys.executable, "-c", "import time\nprint(1,flush=True)\ntime.sleep(30)"], stdout=subprocess.PIPE,
                             env={**os.environ, "CLAUDE_CONFIG_DIR": self.cfg})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        p.stdout.readline()
        self.name_session(p.pid)
        self.assertEqual(self.sessions.own_claude_dir(p.pid), self.cfg)
        self.assertEqual(self.sessions.session_of(p.pid), (self.SID, self.log))

    def test_through_ps_as_on_macos(self):
        from unittest import mock
        from types import SimpleNamespace
        self.name_session(4242)
        real_isdir = os.path.isdir
        seen = []

        def run(args, **kw):
            seen.append(args)
            return SimpleNamespace(stdout=f"claude --model x HOME=/x CLAUDE_CONFIG_DIR={self.cfg} TERM=y\n" if args[0] == "ps" else "")
        with mock.patch.object(self.sessions.os.path, "isdir", lambda p: False if p.startswith("/proc") else real_isdir(p)), \
                mock.patch.object(self.sessions.shutil, "which", lambda n: "/bin/" + n), \
                mock.patch.object(self.sessions, "run", run):
            self.assertEqual(self.sessions.session_of(4242), (self.SID, self.log))
        self.assertIn(["ps", "-wwE", "-o", "command=", "-p", "4242"], seen)

    def test_a_log_by_session_in_shepherdr_tasks_own_config_dir(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.cfg}):
            self.assertEqual(self.sessions.log_by_session("claude", self.SID), self.log)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": ""}):
            self.assertIsNone(self.sessions.log_by_session("claude", self.SID))


class ProcessTable(unittest.TestCase):
    """GitHub #1013: finding an agent's session walked its process tree with a `pgrep -P` per process (each one
    reading every process), per agent, per task, from every tracker and list. One read of the process table now
    serves a pass: no process started on Linux, one `ps` on macOS."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.sessions as sessions
        self.sessions, self.mock = sessions, mock
        sessions._table["at"] = None
        self.addCleanup(lambda: sessions._table.update(at=None, children={}))

    def test_a_real_tree_from_one_read(self):
        import signal
        tree = subprocess.Popen(["sh", "-c", "sh -c 'sleep 30 & wait' & sleep 30 & wait"], start_new_session=True)
        self.addCleanup(lambda: (os.killpg(tree.pid, signal.SIGKILL), tree.wait()))
        import time
        time.sleep(0.3)
        ran, reads = [], []
        real, real_run = self.sessions._read_table, self.sessions.run
        # #1108: logged, then run for real (macOS reads its table with ps: a stub returning None broke it there)
        with self.mock.patch.object(self.sessions, "run", lambda args, **kw: ran.append(args) or real_run(args, **kw)), \
                self.mock.patch.object(self.sessions, "_read_table", lambda: reads.append(1) or real()):
            under = self.sessions.kids(tree.pid)
            for _ in range(20):   # a pass's other agents and session lookups share the same read
                self.sessions.kids(tree.pid)
                self.sessions.session_of(tree.pid)
        self.assertEqual(len(under), 3, under)   # the inner sh and both sleeps
        if os.path.isdir("/proc/self"):
            self.assertEqual(ran, [])   # nothing started: no pgrep, no ps
        self.assertEqual(len(reads), 1)
        # the next pass (TABLE_FOR later) reads it again, so new processes show
        self.sessions._table["at"] -= self.sessions.TABLE_FOR + 1
        with self.mock.patch.object(self.sessions, "_read_table", lambda: reads.append(1) or real()):
            self.sessions.kids(tree.pid)
        self.assertEqual(len(reads), 2)

    def test_macos_reads_one_ps(self):
        from types import SimpleNamespace
        ps = "  1     0\n 13     1\n 10     1\n 11    10\n 12    11\n 99    98\n"
        ran = []
        real_isdir = os.path.isdir
        with self.mock.patch.object(self.sessions.os.path, "isdir", lambda p: False if p == "/proc/self" else real_isdir(p)), \
                self.mock.patch.object(self.sessions, "run", lambda args, **kw: ran.append(args) or SimpleNamespace(stdout=ps)):
            self.assertEqual(self.sessions.kids(10), ["11", "12"])
            # as the pgrep walk gave them: a child, all under it, then its next sibling by pid
            self.assertEqual(self.sessions.kids(1), ["10", "11", "12", "13"])
            self.assertEqual(self.sessions.kids(99), [])
        self.assertEqual(ran, [["ps", "-axo", "pid=,ppid="]])

    def test_a_name_with_brackets_and_spaces(self):
        """/proc/<pid>/stat's name can hold ") " itself: the parent is read after its last bracket."""
        with tempfile.TemporaryDirectory() as d:
            exe = os.path.join(d, "a) b (c")
            os.symlink("/bin/sleep", exe)
            p = subprocess.Popen([exe, "30"])
            self.addCleanup(lambda: (p.kill(), p.wait()))
            import time
            time.sleep(0.2)
            if not os.path.isdir("/proc/self"):
                self.skipTest("no /proc")
            self.assertIn(str(p.pid), self.sessions.kids(os.getpid()))


class CodexSandbox(unittest.TestCase):
    """SHEP-227 (#998, #1024): Codex's bwrap sandbox refused on this host (Ubuntu's AppArmor user-namespace limit) is
    found once, by a real `codex sandbox -- true` (here a fake codex), said with the fix for this host, never loosened."""

    def setUp(self):
        sys.dont_write_bytecode = True
        sys.path.insert(0, BIN)
        import shepherdr_task.sandbox as sandbox
        self.sandbox = sandbox
        self.dir = tempfile.mkdtemp()
        self.calls = os.path.join(self.dir, "calls")
        self.codex = os.path.join(self.dir, "codex")
        self.userns = os.path.join(self.dir, "userns")
        with open(self.userns, "w") as f:
            f.write("1\n")
        self.fake("echo 'bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted' >&2; exit 1")
        self.saved = {k: getattr(sandbox, k) for k in ("CACHE", "USERNS_SYSCTL", "APPARMOR_D")}
        sandbox.CACHE = os.path.join(self.dir, "state", "codex-sandbox.json")
        sandbox.USERNS_SYSCTL = self.userns
        sandbox.APPARMOR_D = os.path.join(self.dir, "apparmor.d")
        self.path = os.environ.get("PATH", "")
        os.environ["PATH"] = self.dir + os.pathsep + self.path

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(self.sandbox, k, v)
        os.environ["PATH"] = self.path
        sys.path.remove(BIN)

    def fake(self, body):
        with open(self.codex, "w") as f:
            f.write(f"#!/bin/sh\necho \"$*\" >> {self.calls}\n{body}\n")
        os.chmod(self.codex, 0o755)

    def probes(self):
        try:
            with open(self.calls) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def test_a_probe_that_did_not_answer_is_not_kept(self):
        """#1108: a probe that timed out (a busy machine) or couldn't start says nothing now and is asked again next
        time, never kept as "it starts" for a week."""
        self.fake("sleep 5")
        saved = self.sandbox.PROBE_TIMEOUT
        self.sandbox.PROBE_TIMEOUT = 0.2
        self.addCleanup(setattr, self.sandbox, "PROBE_TIMEOUT", saved)
        if os.uname().sysname != "Linux":
            self.skipTest("Linux only")
        self.assertIsNone(self.sandbox.check())
        self.assertFalse(os.path.exists(self.sandbox.CACHE))
        self.fake("echo 'bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted' >&2; exit 1")
        self.assertIn("RTM_NEWADDR", self.sandbox.check()["error"])
        self.assertEqual(len(self.probes()), 2)

    @unittest.skipUnless(sys.platform.startswith("linux"), "bwrap is Linux's")
    def test_found_once_and_said_with_the_fix(self):
        b = self.sandbox.check()
        self.assertEqual(b["error"], "bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted")
        self.assertTrue(b["userns"])
        self.assertEqual(self.probes(), ["sandbox -- true"])
        # asked once: kept until something it depends on changes
        self.assertEqual(self.sandbox.check(), b)
        self.assertEqual(len(self.probes()), 1)
        text = self.sandbox.notice(b)
        self.assertIn("AppArmor blocks it", text)
        self.assertIn("flags=(unconfined)", text)
        self.assertIn("apparmor_parser -r", text)
        self.assertIn("The sandbox stays on and nothing was changed", text)
        # the person adds the profile: asked again, and it starts now
        os.makedirs(self.sandbox.APPARMOR_D)
        with open(os.path.join(self.sandbox.APPARMOR_D, self.sandbox.PROFILE), "w") as f:
            f.write("profile x {}\n")
        self.fake("exit 0")
        self.assertIsNone(self.sandbox.check())
        self.assertEqual(len(self.probes()), 2)

    @unittest.skipUnless(sys.platform.startswith("linux"), "bwrap is Linux's")
    def test_without_apparmor_its_own_words(self):
        with open(self.userns, "w") as f:
            f.write("0\n")
        b = self.sandbox.check()
        self.assertFalse(b["userns"])
        self.assertNotIn("apparmor_parser", self.sandbox.notice(b))
        self.assertIn("user namespace", self.sandbox.notice(b))

    @unittest.skipUnless(sys.platform.startswith("linux"), "bwrap is Linux's")
    def test_other_failures_say_nothing(self):
        """Only bwrap's own refusal counts: an older Codex without `sandbox`, or a slow one, is no word."""
        self.fake("echo \"error: unrecognized subcommand 'sandbox'\" >&2; exit 2")
        self.assertIsNone(self.sandbox.check(fresh=True))

    def test_which_commands_run_in_the_sandbox(self):
        sb = self.sandbox.sandboxed
        self.assertTrue(sb(["codex", "--no-daemon", "-s", "workspace-write", "-a", "on-request"]))
        self.assertTrue(sb(["codex", "--no-daemon", "--sandbox", "read-only"]))
        self.assertFalse(sb(["codex", "--dangerously-bypass-approvals-and-sandbox"]))
        self.assertFalse(sb(["codex", "-s", "danger-full-access"]))
        self.assertFalse(sb(["claude", "--model", "opus"]))
        self.assertFalse(sb(None))


class DetachedActions(unittest.TestCase):
    """#1211: the window stops a command at 30 s, and an Accept waiting on GitHub's squash merge took 72 s, so it was
    killed half done. From the window an action here runs as its own job (`shepherdr-task --detach`) answering within the
    wait; still running, PENDING with machine "", followed with `shepherdr-task _job` (core/pending.js). Real processes,
    a throwaway TMPDIR for the jobs' files and a slow stand-in for shepherdr-task."""

    def setUp(self):
        import shutil
        self.dir = tempfile.mkdtemp(prefix="shepherdr-detach-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.env = dict(os.environ, TMPDIR=self.dir, SHEPHERDR_TASK_ACTION_WAIT="0.5", PYTHONDONTWRITEBYTECODE="1")
        self.slow = os.path.join(self.dir, "slow-shepherdr-task")
        with open(self.slow, "w") as f:
            f.write('#!/bin/sh\nsleep 2\necho "{\\"id\\": 1, \\"state\\": \\"done\\", \\"args\\": \\"$*\\"}"\n')
        os.chmod(self.slow, 0o755)

    def py(self, code, *argv):
        return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {BIN!r}); {code}", *argv],
                              env=self.env, capture_output=True, text=True, timeout=30)

    def test_a_slow_action_is_pending_then_followed_to_its_result(self):
        r = self.py("from shepherdr_task import link; r = link.local_action(['accept', '1', '--json'], sys.argv[1]); "
                    "print(r.returncode); print(r.stdout, end='')", self.slow)
        code, _, out = r.stdout.partition("\n")
        self.assertEqual(int(code), 75, r.stderr)
        job = json.loads(out)
        self.assertEqual(job["machine"], "")
        self.assertIn(f"shepherdr-task _job {job['pending']}", job["error"])
        # the caller is gone (the window stopped it): the action carries on, and _job gives its real result
        self.env["SHEPHERDR_TASK_ACTION_WAIT"] = "10"
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "_job", job["pending"], "--json"],
                           env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"id": 1, "state": "done", "args": "accept 1 --json"})

    def test_a_quick_action_answers_as_itself(self):
        folder = os.path.join(self.dir, "folder")
        os.makedirs(folder)
        self.env["SHEPHERDR_TASK_ACTION_WAIT"] = "20"
        self.env["SHEPHERDR_TASK_STORE"] = os.path.join(self.dir, "store")
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "--detach", "star", "99", "--json", "--folder", folder],
                           env=self.env, capture_output=True, text=True, timeout=30)
        plain = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "star", "99", "--json", "--folder", folder],
                               env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stdout), (plain.returncode, plain.stdout))
        self.assertNotEqual(r.returncode, 0)

    def test_an_unknown_job_says_so(self):
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "_job", "nope", "--json"],
                           env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 1)
        self.assertIn("No action nope here", json.loads(r.stdout)["error"])


class LinkActions(unittest.TestCase):
    """SHEP-227 (#1055, #1016): the person's action on another machine runs there as its own hc terminal (a dropped
    link doesn't end it) and its result is read back across a reconnect; still running, it's "pending" with a job to
    follow; a link that never comes back gets words that say what may have happened. hc is faked: a script of answers."""

    LOST = '{"error":{"kind":"unavailable","message":"lost the line to vmb during the call"}}'
    DOWN = '{"error":{"kind":"unavailable","message":"vmb is unreachable: cannot reach it"}}'

    def setUp(self):
        sys.dont_write_bytecode = True
        sys.path.insert(0, BIN)
        import shepherdr_task.link as link
        self.link = link
        self.calls = []
        self.saved = (link.run, link.time.sleep)
        link.time.sleep = lambda s: None
        os.environ["SHEPHERDR_TASK_ACTION_WAIT"] = "5"

    def tearDown(self):
        self.link.run, self.link.time.sleep = self.saved
        os.environ.pop("SHEPHERDR_TASK_ACTION_WAIT", None)
        sys.path.remove(BIN)

    def hc(self, starts, polls):
        """Fake hc: `hc run` answers from starts, `hc exec` (the poll) from polls; each (code, stdout, stderr)."""
        def run(argv, **k):
            self.calls.append(argv[1])
            seq = starts if argv[1] == "run" else polls
            code, out, err = seq.pop(0) if len(seq) > 1 else seq[0]
            return subprocess.CompletedProcess(argv, code, out, err)
        self.link.run = run

    def test_a_drop_mid_action_is_waited_out(self):
        result = json.dumps({"rc": 0, "out": '{"id": 1, "state": "done"}\n', "err": ""})
        self.hc([(0, '{"address":"vmb/t3"}', "")], [(0, "running\n", ""), (5, "", self.LOST), (5, "", self.LOST),
                                                     (0, "running\n", ""), (0, "done\n" + result, "")])
        r = self.link.action("vmb", ["accept", "1", "--json"])
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, {"id": 1, "state": "done"}))
        self.assertEqual(self.calls.count("run"), 1)   # started once, never again

    def test_its_own_failure_is_its_own(self):
        result = json.dumps({"rc": 1, "out": '{"error": "SHEP-1 is done. Reopen it first."}\n', "err": ""})
        self.hc([(0, "{}", "")], [(0, "done\n" + result, "")])
        r = self.link.action("vmb", ["start", "1", "--json"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("Reopen it first", r.stdout)

    def test_still_running_is_pending_with_its_job(self):
        self.hc([(0, "{}", "")], [(0, "running\n", "")])
        os.environ["SHEPHERDR_TASK_ACTION_WAIT"] = "0.05"
        r = self.link.action("vmb", ["accept", "1", "--json"])
        out = json.loads(r.stdout)
        self.assertEqual((r.returncode, out["machine"]), (self.link.PENDING, "vmb"))
        self.assertIn(f"_job {out['pending']}", out["error"])
        self.assertIn("slow to answer", out["error"])

    def test_a_start_cut_off_starts_once_the_machine_says_it_never_began(self):
        result = json.dumps({"rc": 0, "out": "{}", "err": ""})
        self.hc([(5, "", self.LOST), (0, "{}", "")], [(5, "", self.LOST), (0, "none\n", ""), (0, "none\n", ""),
                                                      (0, "running\n", ""), (0, "done\n" + result, "")])
        r = self.link.action("vmb", ["edit", "1", "--title", "x", "--json"])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.calls.count("run"), 2)

    def test_a_start_cut_off_that_had_begun_runs_once(self):
        result = json.dumps({"rc": 0, "out": "{}", "err": ""})
        self.hc([(5, "", self.LOST)], [(0, "running\n", ""), (0, "done\n" + result, "")])
        self.assertEqual(self.link.action("vmb", ["merge", "1", "--json"]).returncode, 0)
        self.assertEqual(self.calls.count("run"), 1)

    def test_a_link_that_never_comes_back_says_what_may_have_happened(self):
        os.environ["SHEPHERDR_TASK_ACTION_WAIT"] = "0.05"
        self.hc([(5, "", self.DOWN)], [(5, "", self.DOWN)])
        r = self.link.action("vmb", ["accept", "1"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("Can't reach vmb", r.stderr)
        self.assertIn("nothing was run there", r.stderr)
        self.hc([(5, "", self.LOST)], [(5, "", self.DOWN)])
        r = self.link.action("vmb", ["accept", "1", "--json"])
        self.assertIn("it may have run there", json.loads(r.stdout)["error"])
        # started, then the link went: it keeps running there, followed later with its job
        self.hc([(0, "{}", "")], [(5, "", self.LOST)])
        r = self.link.action("vmb", ["accept", "1", "--json"])
        self.assertEqual(r.returncode, self.link.PENDING)
        self.assertIn("its link dropped", json.loads(r.stdout)["error"])

    def test_a_late_poll_gets_only_the_time_left(self):
        """#1108: each poll may take its whole --timeout there: one started near the deadline gets only what is left,
        so the answer comes before the window's 30 s, never a full 15 s poll past a 25 s deadline."""
        clock = [0.0]
        saved = self.link.time.monotonic
        self.link.time.monotonic = lambda: clock[0]
        self.addCleanup(setattr, self.link.time, "monotonic", saved)
        self.link.time.sleep = lambda s: clock.__setitem__(0, clock[0] + s)
        os.environ["SHEPHERDR_TASK_ACTION_WAIT"] = "25"
        ends = []

        def run(argv, **k):
            if argv[1] == "run":
                return subprocess.CompletedProcess(argv, 0, "{}", "")
            t = int(argv[argv.index("--timeout") + 1])
            ends.append(clock[0] + t)
            clock[0] += t   # a slow machine: every poll takes all it is given
            return subprocess.CompletedProcess(argv, 0, "running\n", "")
        self.link.run = run
        r = self.link.action("vmb", ["accept", "1", "--json"])
        self.assertEqual(r.returncode, self.link.PENDING)
        self.assertLessEqual(max(ends), 26)
        self.assertLessEqual(clock[0], 26)

    def test_seen_running_then_the_link_goes_is_pending(self):
        """#1108: a start whose reply was lost, then seen running there, is known to have started: the deadline says
        pending (follow its job), never "it may have run there" (exit 1)."""
        os.environ["SHEPHERDR_TASK_ACTION_WAIT"] = "0.05"
        self.hc([(5, "", self.LOST)], [(0, "running\n", ""), (5, "", self.LOST)])
        r = self.link.action("vmb", ["accept", "1", "--json"])
        self.assertEqual(r.returncode, self.link.PENDING)
        self.assertIn("pending", json.loads(r.stdout))

    def test_a_job_started_twice_runs_once(self):
        """#1108: a start whose reply was lost may have begun there; started again with the same job, it runs nothing
        (the first one claimed the job's files)."""
        with tempfile.TemporaryDirectory() as d:
            prog = os.path.join(d, "fake-shepherdr-task")
            with open(prog, "w") as f:
                f.write('#!/bin/sh\necho ran >> "$TMPDIR/count"; echo "{}"\n')
            os.chmod(prog, 0o755)
            env = dict(os.environ, TMPDIR=d)
            for _ in range(2):
                subprocess.run(["sh", "-c", self.link.RUN, "sh", "job1", prog, "accept", "1"], env=env, check=True)
            with open(os.path.join(d, "count")) as f:
                self.assertEqual(f.read(), "ran\n")
            out = subprocess.run(["python3", "-c", self.link.POLL, "job1"], env=env, capture_output=True, text=True).stdout
            self.assertEqual(json.loads(out.split("\n", 1)[1])["rc"], 0)

    def test_hc_refusing_is_said_as_it_was(self):
        self.hc([(4, "", '{"error":{"kind":"machine_unknown","message":"unknown machine \\"vmb\\""}}')], [(0, "", "")])
        r = self.link.action("vmb", ["accept", "1"])
        self.assertEqual(r.returncode, 4)
        self.assertEqual(self.calls, ["run"])

    def test_reads_run_again_once_the_link_is_back(self):
        answers = [(5, "", self.LOST), (5, "", self.DOWN), (0, "[]", "")]
        r = self.link.again("vmb", ["list"], lambda: subprocess.CompletedProcess([], *answers.pop(0)))
        self.assertEqual((r.returncode, r.stdout), (0, "[]"))
        self.assertFalse(self.link.lost(subprocess.CompletedProcess([], 1, "", "shepherdr-task: no such task")))


class CodexBatch278(unittest.TestCase):
    """SHEP-278: #1219 a task switched to Codex keeps the space's permission; #1228 the reviewer finds a Codex only
    the person's shell has (nvm: with its node); #1190 an old Codex is named, not started; #1227 nothing automatic is
    pasted into a Codex mid-turn and its input box is checked after a send; #1093 a Codex job ends on Codex's own
    word that its command ended, and ready names what it waits on. Fake CLIs and logs in temp folders; hc is faked."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        from shepherdr_task import settings, launch, news, agents
        self.settings, self.launch, self.news, self.agents, self.mock = settings, launch, news, agents, mock
        self.dir = tempfile.mkdtemp()
        settings._cli.clear()
        settings._codex_old.clear()

    def patch(self, obj, name, value):
        p = self.mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def script(self, path, body):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(body)
        os.chmod(path, 0o755)
        return path

    # ---- #1219 -----------------------------------------------------------------------------------
    def worker(self, worker, task_agent="codex"):
        with open(os.path.join(self.dir, "settings.json"), "w") as f:
            json.dump({"everywhere": {"worker": worker}}, f)
        self.patch(self.settings, "SETTINGS", os.path.join(self.dir, "settings.json"))
        return self.settings.worker_argv(Store([]), {"id": 1, "title": "x", "agent": task_agent})

    def test_switch_to_codex_keeps_full_access(self):
        argv = self.worker({"agent": "claude", "perm": "bypassPermissions"})
        self.assertEqual(argv[0], "codex")
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", argv)
        self.assertNotIn("workspace-write", argv)

    def test_switch_carries_each_mode_to_its_nearest(self):
        self.assertEqual(self.worker({"agent": "claude", "perm": "plan"})[-4:], ["-s", "read-only", "-a", "on-request"])
        self.assertIn("--dangerously-skip-permissions", self.worker({"agent": "codex", "perm": "full"}, "claude"))
        # a custom argv's mode is read off it
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", self.worker({"argv": ["claude", "--dangerously-skip-permissions"]}))
        # Claude's Ask has no Codex match: Codex's own default (Auto)
        self.assertEqual(self.worker({"agent": "claude", "perm": "manual"})[-4:], ["-s", "workspace-write", "-a", "on-request"])
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", self.settings.argv_for({"agent": "codex", "perm": "bypassPermissions"}))

    # ---- SHEP-565: Settings' Codex permission ------------------------------------------------------
    def worker_with(self, worker, agents, task=None):
        with open(os.path.join(self.dir, "settings.json"), "w") as f:
            json.dump({"everywhere": {"worker": worker, "agents": agents}}, f)
        self.patch(self.settings, "SETTINGS", os.path.join(self.dir, "settings.json"))
        return self.settings.worker_argv(Store([]), {"id": 1, "title": "x", "agent": "codex", **(task or {})})

    def test_codex_permission_unset_keeps_auto(self):
        self.assertEqual(self.worker_with({"agent": "claude"}, {})[-4:], ["-s", "workspace-write", "-a", "on-request"])

    def test_codex_permission_full_starts_codex_without_asking(self):
        argv = self.worker_with({"agent": "claude"}, {"codex_perm": "full"})
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", argv)
        self.assertNotIn("on-request", argv)
        # Settings' Task agent is Codex itself, with no mode picked
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", self.worker_with({"agent": "codex"}, {"codex_perm": "full"}))

    def test_a_picked_mode_beats_the_codex_permission(self):
        self.assertEqual(self.worker_with({"agent": "claude"}, {"codex_perm": "full"}, {"perm": "read-only"})[-4:],
                         ["-s", "read-only", "-a", "on-request"])
        self.assertEqual(self.worker_with({"agent": "codex", "perm": "auto"}, {"codex_perm": "full"})[-4:],
                         ["-s", "workspace-write", "-a", "on-request"])
        # Claude Code is untouched
        self.assertNotIn("--dangerously-skip-permissions", self.worker_with({"agent": "claude"}, {"codex_perm": "full"}, {"agent": "claude"}))

    def test_a_bad_codex_permission_is_ignored(self):
        self.assertEqual(self.worker_with({"agent": "claude"}, {"codex_perm": "yolo"})[-4:], ["-s", "workspace-write", "-a", "on-request"])

    # ---- #1228 -----------------------------------------------------------------------------------
    def nvm(self, help_text="Usage: codex [OPTIONS]\n      --no-daemon\n"):
        """A Codex as npm installs it under nvm: a node script beside its node, found only by the person's shell."""
        bin_dir = os.path.join(self.dir, ".nvm", "versions", "node", "v22", "bin")
        self.script(os.path.join(bin_dir, "node"), '#!/bin/sh\n# stands in for node: runs the script it is given\nshift 0\nexec sh "$@"\n')
        self.script(os.path.join(bin_dir, "codex"), "#!/usr/bin/env node\n" + (
            'case "$1" in --help) printf %s "' + help_text + '";; --version) echo codex-cli 0.144.5;; *) echo codex-started "$@";; esac\n'))
        shell = self.script(os.path.join(self.dir, "fake-shell"),
                            f'#!/bin/sh\n# the person\'s interactive shell: nvm\'s folder on its PATH\nPATH="{bin_dir}:$PATH"; export PATH\nshift\nexec /bin/sh -c "$@"\n')
        self.patch(self.settings.shutil, "which", lambda name: None)
        self.patch(os, "environ", dict(os.environ, SHELL=shell))
        return bin_dir

    def test_reviewer_command_brings_nvm_s_folder(self):
        bin_dir = self.nvm()
        cmd = self.settings.reviewer_command("codex")
        self.assertTrue(cmd.startswith(f'env "PATH={bin_dir}:$PATH" ' + self.settings.TASK_TMP + 'codex --no-daemon --sandbox read-only'), cmd)
        # as hc run starts it: a bare PATH. The brief's command starts; the bare name doesn't.
        bare = {"PATH": "/usr/bin:/bin", "HOME": self.dir}
        ok = subprocess.run(["sh", "-c", cmd.replace("--sandbox", "x --sandbox", 1).split(" --no-daemon")[0] + " --version"],
                            env=bare, capture_output=True, text=True)
        self.assertEqual(ok.stdout.strip(), "codex-cli 0.144.5", ok.stderr)
        bad = subprocess.run(["sh", "-c", "codex --version"], env=bare, capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)

    def test_claude_in_the_system_folders_needs_nothing(self):
        self.patch(self.settings.shutil, "which", lambda name: f"/usr/bin/{name}")
        self.assertEqual(self.settings.reviewer_command("claude"),
                         'env ${CLAUDE_CONFIG_DIR:+"CLAUDE_CONFIG_DIR=$CLAUDE_CONFIG_DIR"} ' + self.settings.TASK_TMP + 'claude --permission-mode dontAsk --tools=Read,Grep,Glob,Bash --strict-mcp-config '
                         # dmalis/shepherdr#212: a read rule for its templates folder, not --add-dir
                         + shlex.quote(self.settings.REVIEW_TEMPLATES_READ))

    # ---- #1131 #1181 -----------------------------------------------------------------------------
    def test_a_claude_reviewer_gets_the_workers_profile_never_plan_mode(self):
        """#1131: hc run gives the reviewer hc's environment, so the brief's command carries the worker's own
        CLAUDE_CONFIG_DIR, expanded by the worker's shell; none when the worker has none (an empty one is not ~/.claude).
        #1181: read-only without plan mode, the prompt after its tools never taken as one."""
        bin_dir = os.path.join(self.dir, "claudebin")
        self.script(os.path.join(bin_dir, "claude"), '#!/bin/sh\necho "dir=${CLAUDE_CONFIG_DIR-unset}"; for a in "$@"; do echo "arg=$a"; done\n')
        self.patch(self.settings.shutil, "which", lambda name: os.path.join(bin_dir, name))
        cmd = self.settings.reviewer_command("claude", "opus", "high") + ' "review it"'
        self.assertNotIn("plan", cmd)
        for given, want in (({"CLAUDE_CONFIG_DIR": "/app/my claude"}, "dir=/app/my claude"), ({}, "dir=unset")):
            out = subprocess.run(["sh", "-c", cmd], env={"PATH": "/usr/bin:/bin", "HOME": self.dir, **given}, capture_output=True, text=True).stdout
            self.assertEqual(out.splitlines()[0], want, out)
            self.assertIn("arg=--tools=Read,Grep,Glob,Bash", out)
            self.assertEqual(out.splitlines()[-1], "arg=review it")
            # #1458: it can read its own instructions (templates/reviewer.md), outside the task's folder; #212: by a
            # read rule, the one word kept whole
            self.assertIn("arg=" + self.settings.REVIEW_TEMPLATES_READ, out)

    def test_a_codex_worker_s_review_run_is_still_its_own(self):
        bin_dir = self.nvm()
        self.patch(os, "environ", dict(os.environ, SHEPHERDR_BROWSER_TASK="x-1"))
        run = ('hc run --bg --name x-1-review --label "shepherdr.task=$SHEPHERDR_BROWSER_TASK" --label shepherdr.role=reviewer '
               '--label shepherdr.agent=codex -- ' + self.settings.reviewer_command("codex") + ' "review it"')
        self.assertTrue(self.launch.own_command("/x/shepherdr-task", run, sandboxed=True))
        # another folder first on its PATH is not the brief's reviewer
        self.assertFalse(self.launch.own_command("/x/shepherdr-task", run.replace(bin_dir, "/tmp/evil"), sandboxed=True))

    # ---- #1190 -----------------------------------------------------------------------------------
    def test_an_old_codex_is_named_not_started(self):
        self.nvm(help_text="Usage: codex [OPTIONS]\n      --sandbox\n")
        old = self.settings.codex_too_old()
        self.assertIn("codex-cli 0.144.5", old)
        words = self.settings.codex_update_words(old)
        self.assertIn("Update it", words)
        self.assertIn("npm install -g @openai/codex@latest", words)
        t = {"id": 1, "title": "x", "mode": "here", "agents": []}

        class S:
            loc = {"folder": self.dir, "kind": "folder"}
            key = ref = lambda self, t: "X-1"
        with self.assertRaises(self.settings.Fail) as e:
            self.launch.launch(S(), t, ["codex", "--no-daemon"], "sp1")
        self.assertIn("too old", str(e.exception))

    def test_an_old_codex_never_reviews(self):
        self.nvm(help_text="Usage: codex [OPTIONS]\n")
        self.patch(self.settings, "cli_here", lambda kind: "ready")
        with open(os.path.join(self.dir, "settings.json"), "w") as f:
            json.dump({"everywhere": {"tasks": {"review_rounds": 2}, "reviewer": {"agent": "codex"}}}, f)
        self.patch(self.settings, "SETTINGS", os.path.join(self.dir, "settings.json"))
        t = {"id": 1, "title": "x", "mode": "worktree"}
        r = next(x for x in self.settings.task_settings(Store([t]), t, argv=["claude"]) if x["label"] == "Reviewer")
        self.assertEqual(r["value"]["agent"], "claude")
        self.assertIn("Codex here is too old", r["text"])

    def test_a_new_codex_passes(self):
        self.nvm()
        self.assertIsNone(self.settings.codex_too_old())

    # ---- #1227 -----------------------------------------------------------------------------------
    def fake_hc(self, k, screens):
        sent = []
        self.patch(self.news, "hc_json", lambda *a: k)
        self.patch(self.news, "typing", lambda *a, **kw: None)
        self.patch(self.news.time, "sleep", lambda s: None)
        self.patch(self.news, "guard", lambda a: None)
        it = iter(screens)

        def run(args, **kw):
            sent.append(args[1:])
            from types import SimpleNamespace
            return SimpleNamespace(returncode=0, stdout=next(it, screens[-1]) if args[1] == "read" else "", stderr="")
        self.patch(self.news, "run", run)
        self.patch(self.news.subprocess, "run", lambda args, **kw: (sent.append(args[1:]), run(args))[1])
        return sent

    CODEX = {"state": "live", "labels": {"shepherdr.agent": "codex"}, "status": {"app": "codex", "state": "working"}}

    # ---- AGENTS.md "Nothing that risks a ban": no key of Shepherdr's own, news only to an idle agent ----------------
    CLAUDE = {"state": "live", "labels": {"shepherdr.agent": "claude"}, "status": {"app": "claude-code", "state": "working"}}
    # Claude Code 2.1.330's real screen right after a message went in mid-turn (45 columns)
    QUEUED_2_1_330 = ("❯ what number now?\n  ⎿  Queued · ctrl+enter to send now\n✻ Skedaddling… (19s · ↓ 162 tokens)\n"
                      "─────────────────────────────────────────────\n❯ Press up to edit queued messages\n"
                      "─────────────────────────────────────────────\n  ⏵⏵ bypass permissions on · esc to interrupt")
    WORKING = "✻ Skedaddling… (19s)\n──────\n❯ \n──────\n  ⏵⏵ bypass permissions on · esc to interrupt"

    def test_news_waits_for_a_working_claude_to_be_idle(self):
        sent = self.fake_hc(self.CLAUDE, [self.QUEUED_2_1_330])
        self.assertFalse(self.news.news_send("t9", "SHEP-1 is ready"))
        self.assertEqual(sent, [])
        held = []
        self.patch(self.news, "hold", lambda *a: held.append(a))
        self.assertEqual(self.news.send_or_hold("t9", "SHEP-1 is ready", how="news"), "held")
        self.assertEqual(held, [("t9", "SHEP-1 is ready", "news")])
        # idle: herdr-core's send alone, no key after it
        sent = self.fake_hc(dict(self.CLAUDE, status={"app": "claude-code", "state": "idle"}), [self.QUEUED_2_1_330])
        self.assertTrue(self.news.news_send("t9", "SHEP-1 is ready"))
        self.assertIn(["send", "t9", "SHEP-1 is ready"], sent)
        self.assertFalse([a for a in sent if a[0] != "send"])

    def test_nothing_is_pasted_into_a_working_codex(self):
        sent = self.fake_hc(self.CODEX, [""])
        self.assertFalse(self.news.news_send("t9", "Change of plan: stop"))
        held = []
        self.patch(self.news, "hold", lambda *a: held.append(a))
        self.assertEqual(self.news.send_or_hold("t9", "Change of plan: stop"), "held")
        self.assertEqual(sent, [])
        self.assertEqual(held, [("t9", "Change of plan: stop", "send")])

    def test_a_send_to_codex_presses_nothing_after_it(self):
        # a draft it left ("tab to queue") or one still in its box: no Tab or Enter of ours
        for screen in ["• Ran tests\n\n› hange of plan: stop\n  tab to queue message", "› hange of plan: stop\n  ? for shortcuts"]:
            sent = self.fake_hc(dict(self.CODEX, status={"app": "codex", "state": "idle"}), [screen])
            self.assertTrue(self.news.news_send("t9", "Change of plan: stop"))
            self.assertTrue(self.news.plain_send("t9", "Change of plan: stop"))
            self.assertFalse([a for a in sent if a[0] == "keys"])

    # ---- SHEP-329: the person's reply goes now, herdr-core's send alone ------------------------------------------
    def test_the_persons_reply_to_a_working_claude_presses_no_key(self):
        sent = self.fake_hc(self.CLAUDE, [self.QUEUED_2_1_330])
        self.assertEqual(self.news.person_send("t9", "Change of plan: stop"), "sent")
        self.assertEqual(sent, [["send", "t9", "Change of plan: stop"]])

    def test_the_persons_reply_goes_to_a_working_codex_now(self):
        held = []
        self.patch(self.news, "hold", lambda *a: held.append(a))
        sent = self.fake_hc(self.CODEX, ["› hange of plan: stop\n  tab to queue message"])
        self.assertEqual(self.news.person_send("t9", "Change of plan: stop"), "sent")
        self.assertEqual(held, [])
        self.assertEqual(sent, [["send", "t9", "Change of plan: stop"]])

    def test_the_persons_reply_waits_only_while_they_write_in_its_box(self):
        held = []
        self.fake_hc(self.CLAUDE, [self.WORKING])
        self.patch(self.news, "typing", lambda *a, **kw: "its box")
        self.patch(self.news, "hold", lambda *a: held.append(a))
        self.assertEqual(self.news.person_send("t9", "Change of plan: stop"), "held")
        self.assertEqual(held, [("t9", "Change of plan: stop")])

    # ---- #1093 #1143 -----------------------------------------------------------------------------
    def log(self, items):
        path = os.path.join(self.dir, "rollout.jsonl")
        with open(path, "w") as f:
            for i, d in enumerate(items):
                f.write(json.dumps(dict(d, timestamp=f"2026-11-20T10:00:{i:02d}Z")) + "\n")
        self.agents._bg_cache.clear()
        self.patch(self.agents, "now", lambda: 1_794_996_000_000 + 60_000)
        return path

    def call(self, cid, script):
        return {"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": cid, "name": "exec", "input": script}}

    def out(self, cid, *results):
        return {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": cid, "output":
                [{"type": "input_text", "text": "Script completed\nOutput:\n"}] + [{"type": "input_text", "text": json.dumps(r)} for r in results]}}

    def completed(self, pid, status="completed"):
        return {"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "process_id": str(pid),
                "command": ["/bin/bash", "-lc", "x"], "source": "unified_exec_startup", "status": status, "exit_code": 0}}}

    def test_codex_s_own_word_ends_a_job_its_polls_never_matched(self):
        """A real shape (Codex 0.167): a CI watcher polled in batches, never seen to exit by a poll, then Codex's own
        item_completed for its process id. Before: it counted forever."""
        log = self.log([
            self.call("c1", 'text(await tools.exec_command({cmd:"gh pr checks 1035 --watch --interval 10","yield_time_ms":1000}));\n'
                            'text(await tools.exec_command({cmd:"npm test","yield_time_ms":1000}));\n'),
            self.out("c1", {"session_id": 95493, "output": "pending"}, {"session_id": 4711, "output": "..."}),
            self.call("c2", 'text(await tools.write_stdin({session_id:95493,chars:""}));\n'),
            self.out("c2", {"session_id": 95493, "output": "pending"}),
        ])
        self.assertEqual(sorted(self.agents.background_jobs(log)[0]), ["codex:4711", "codex:95493"])
        self.assertEqual(self.agents.job_names(log, ["codex:95493", "codex:4711"]),
                         ["`gh pr checks 1035 --watch --interval 10`", "`npm test`"])
        log = self.log([*[json.loads(x) for x in open(log)], self.completed(95493), self.completed(4711, "failed"),
                        # a poll's answer written just after its end never brings it back
                        self.out("c2", {"session_id": 95493, "output": "pending"})])
        jobs, ended = self.agents.background_jobs(log)
        self.assertEqual(jobs, {})
        self.assertGreater(ended, 0)

    def test_a_poll_of_a_process_codex_no_longer_knows_ends_it(self):
        """#1143: a batch polled two jobs read back already; Codex answered "Unknown process id" for one: it ended."""
        start = [self.call("c1", 'text(await tools.exec_command({cmd:"sleep 100"}));\ntext(await tools.exec_command({cmd:"npm test"}));\n'),
                 self.out("c1", {"session_id": 11, "output": ""}, {"session_id": 12, "output": ""})]
        self.assertEqual(sorted(self.agents.background_jobs(self.log(start))[0]), ["codex:11", "codex:12"])
        gone = {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c2", "output":
                [{"type": "input_text", "text": "Script failed\nError: Unknown process id 11"}]}}
        log = self.log([*start, self.call("c2", 'text(await tools.write_stdin({session_id:11,chars:""}));\n'), gone])
        self.assertEqual(sorted(self.agents.background_jobs(log)[0]), ["codex:12"])

    def test_ready_names_its_jobs_and_skips_codex_s_ended_ones(self):
        log = self.log([self.call("c1", 'text(await tools.exec_command({cmd:"python3 -m http.server 8000"}));\n'),
                        self.out("c1", {"session_id": 7, "output": ""})])
        task = {"id": 1, "agents": [{"address": "t1", "log": log}]}
        k = {"address": "t1", "foreground": {"pid": 100}}
        self.patch(self.agents, "agent_log", lambda t, a=None: log)
        self.patch(self.agents, "codex_working", lambda k: True)
        jobs, _ = self.agents.own_jobs(task, k)
        self.assertEqual(self.agents.job_names(log, list(jobs)), ["`python3 -m http.server 8000`"])
        self.patch(self.agents, "codex_working", lambda k: False)  # nothing of its own runs under it any more
        self.assertEqual(self.agents.own_jobs(task, k)[0], {})


class ExtraFlags(unittest.TestCase):
    """#1222: a task (and a space) carries extra launch flags for its agent's CLI, such as --advisor opus: only real
    Claude Code or Codex flags, none Shepherdr sets itself; kept one word each so launch, resume, switch and restart
    keep them whole. A real task list on disk, a throwaway git repo and settings file; nothing is started."""

    def setUp(self):
        import argparse
        import contextlib
        import io
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        from cmdspace import commands
        import shepherdr_task.flags as flags
        import shepherdr_task.settings as settings
        import shepherdr_task.store as store
        from shepherdr_task.base import Fail
        self.commands, self.flags, self.settings, self.store_mod, self.Fail = commands, flags, settings, store, Fail
        self.argparse, self.io, self.redirect = argparse, io, contextlib.redirect_stdout
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "app")
        os.makedirs(self.folder)
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder], check=True)
        subprocess.run(["git", "-C", self.folder, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "base"], check=True)
        self.settings_file = os.path.join(self.tmp, "settings.json")
        # the installed CLIs' --help is never asked unless a test says so
        for p in (mock.patch.object(store, "STORE", os.path.join(self.tmp, "tasks")),
                  mock.patch.object(settings, "SETTINGS", self.settings_file),
                  mock.patch.object(commands, "caller_space", lambda: "sp1"),
                  mock.patch.object(commands, "default_space", lambda: "sp1"),
                  mock.patch.object(commands, "live_agents", lambda key: []),
                  mock.patch.dict(flags._help, {"claude": {}, "codex": {}}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def run_cmd(self, fn, **kw):
        base = dict(folder=self.folder, json=True, id=None, title=None, prompt=None, prompt_file=None, here=False,
                    worktree=False, after=None, space=None, at=None, in_=None, agent=None, model=None, effort=None,
                    flags=None, argv=None, parent=None, now=False, base=None, start_notes=None, finish_notes=None, set=None)
        out = self.io.StringIO()
        with self.redirect(out):
            fn(self.argparse.Namespace(**{**base, **kw}))
        return json.loads(out.getvalue())

    def space_settings(self, **tasks):
        with open(self.settings_file, "w") as f:
            json.dump({"spaces": {"sp1": {"folder": self.folder, "tasks": tasks}}}, f)

    def with_task(self, n, fn):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return fn(s, s.find(n))

    def argv(self, n, agent=None):
        return self.with_task(n, lambda s, t: self.settings.worker_argv(s, t, "sp1", agent))

    def test_only_real_flags_none_of_shepherdrs_own(self):
        P = self.flags.parse
        self.assertEqual(P("claude", "--advisor opus"), ["--advisor=opus"])
        self.assertEqual(P("claude", ["-n", "my task", "--add-dir", "/a", "/b c", "--debug", "--verbose"]),
                         ["--name=my task", "--add-dir=/a", "--add-dir=/b c", "--debug", "--verbose"])
        self.assertEqual(P("codex", "-c model_verbosity=high -i a.png --search"),
                         ["--config=model_verbosity=high", "--image=a.png", "--search"])
        refused = {("claude", "--model opus"): "--model can't be an extra flag", ("claude", "--resume"): "resumes the task's own session",
                   ("claude", "-p"): "--print can't", ("claude", "--permission-mode plan"): "permission mode",
                   ("claude", "--settings {}"): "own --settings", ("claude", "--output-format json"): "only works with --print",
                   ("claude", "--worktree"): "its own worktree", ("claude", "--advisor"): "--advisor needs a value",
                   ("claude", "--verbose=1"): "takes no value", ("claude", "--no-such-flag"): "Claude Code has no --no-such-flag flag",
                   ("claude", "hello"): "isn't a flag", ("codex", "-m o3"): "--model can't", ("codex", "-c model_reasoning_effort=high"): "-c model_reasoning_effort",
                   ("codex", "--full-auto"): "sandbox and approvals", ("codex", "--advisor opus"): "Codex has no --advisor flag",
                   ("codex", "--no-daemon"): "passes it already", ("codex", "-C /x"): "task's folder"}
        for (agent, words), why in refused.items():
            with self.assertRaises(self.Fail, msg=words) as e:
                P(agent, words)
            self.assertIn(why, str(e.exception), words)

    def test_a_newer_cli_flag_from_its_own_help(self):
        """A flag newer than the tables passes when the installed CLI's --help lists it."""
        from unittest import mock
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir)
        with open(os.path.join(bin_dir, "claude"), "w") as f:
            f.write("#!/bin/sh\ncat <<'X'\nOptions:\n  --brand-new <thing>      Something new\n  -z, --zap                Zap\nX\n")
        os.chmod(os.path.join(bin_dir, "claude"), 0o755)
        self.flags._help.pop("claude")
        with mock.patch.dict(os.environ, {"PATH": bin_dir + os.pathsep + os.environ["PATH"]}):
            self.assertEqual(self.flags.parse("claude", "--brand-new x --zap"), ["--brand-new=x", "--zap"])

    def test_task_flags_reach_the_agent_and_stay_through_resume(self):
        from shepherdr_task import launch, revive
        self.run_cmd(self.commands.cmd_add, title="Advised", model="sonnet", flags="--advisor opus")
        argv = self.argv(1)
        self.assertEqual(argv[:2], ["claude", "--advisor=opus"])
        self.assertIn("--model", argv)
        # resume (switch, a crash's recovery) keeps the one word, and the session id stays the session id
        self.assertEqual(launch.resume_argv(argv, "abc", self.folder)[-2:], ["--resume", "abc"])
        self.assertIn("--advisor=opus", launch.resume_argv(argv, "abc", self.folder))
        kind, base = revive.base_argv(argv + ["--resume", "abc", "the first message"])
        self.assertEqual(base, argv)
        # the brief's Settings block says them where model and effort show
        block = self.with_task(1, lambda s, t: self.settings.settings_block(s, t, "sp1"))
        self.assertIn("- Agent: claude, model sonnet, extra flags --advisor=opus (set by the assistant for this task)", block)

    def test_refused_on_add_and_edit_with_the_reason(self):
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_add, title="Bad", flags="--model opus")
        self.assertIn("use --model", str(e.exception))
        self.run_cmd(self.commands.cmd_add, title="Fine")
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_edit, id="1", set=["flags=--print"])
        self.run_cmd(self.commands.cmd_edit, id="1", set=["flags=--advisor sonnet --verbose"])
        self.assertEqual(self.argv(1)[1:3], ["--advisor=sonnet", "--verbose"])
        self.run_cmd(self.commands.cmd_edit, id="1", set=["flags="])
        self.assertNotIn("--advisor=sonnet", self.argv(1))

    def test_a_space_default_per_cli_and_the_tasks_own_wins(self):
        self.space_settings(claude_flags=["--advisor=opus"], codex_flags=["--search"])
        self.run_cmd(self.commands.cmd_add, title="Plain")
        self.assertEqual(self.argv(1)[:2], ["claude", "--advisor=opus"])
        # the other CLI gets its own space default, never Claude Code's flags
        codex = self.argv(1, "codex")
        self.assertEqual(codex[:3], ["codex", "--no-daemon", "--search"])
        self.assertNotIn("--advisor=opus", codex)
        self.run_cmd(self.commands.cmd_edit, id="1", flags="--verbose")
        self.assertEqual(self.argv(1)[1:2], ["--verbose"])
        self.assertNotIn("--advisor=opus", self.argv(1))
        self.run_cmd(self.commands.cmd_edit, id="1", set=["flags=none"])
        self.assertEqual(self.argv(1)[1], "--settings")
        # a codex task checks its flags against Codex
        self.run_cmd(self.commands.cmd_add, title="Codex one", agent="codex", flags="--search")
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_add, title="Wrong CLI", agent="codex", flags="--advisor opus")

    def test_a_bad_setting_never_breaks_the_launch(self):
        """A settings file edited by hand: what no longer passes is left out, the agent still starts."""
        self.space_settings(claude_flags=["--model=opus", "--advisor=opus", "a prompt"])
        self.run_cmd(self.commands.cmd_add, title="Plain")
        argv = self.argv(1)
        self.assertEqual(argv[:2], ["claude", "--advisor=opus"])
        self.assertEqual(argv.count("--model"), 0)
        self.assertNotIn("a prompt", argv)

    def test_edit_starts_the_next_agent_on_the_new_flags(self):
        self.run_cmd(self.commands.cmd_add, title="Plain")
        before = self.with_task(1, lambda s, t: t.get("pick_at"))
        self.run_cmd(self.commands.cmd_edit, id="1", flags="--verbose")
        self.assertTrue(self.with_task(1, lambda s, t: t.get("pick_at")) and self.with_task(1, lambda s, t: t.get("pick_at")) != before)

    def test_the_check_command(self):
        import argparse
        out = self.io.StringIO()
        with self.redirect(out):
            self.flags.cmd_flags(argparse.Namespace(agent="claude", json=True, words=["--", "--advisor opus"]))
        self.assertEqual(json.loads(out.getvalue())["flags"], ["--advisor=opus"])


# ---- Shepherdr 3.2 (SHEP-292): its own herdr-core session, Stopped, Stop, schedules, the new task commands ----

class OwnSession(unittest.TestCase):
    """3.2: Shepherdr's agents, tasks and scheduler live in a herdr-core session of their own (HC_SESSION), never the
    default one the Herdr app shows. Every hc shepherdr-task runs is in it; any other session (a test's) is refused."""

    SNIPPET = ("import json, os, sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
               "from shepherdr_task import base; base.real_home = lambda: os.environ['HOME'];"
               "out = {'session': base.SESSION, 'hc': os.environ.get('HC_SESSION'), 'id': os.environ.get('HC_TERMINAL_ID'),"
               " 'foreign': base.FOREIGN_TERMINAL, 'why': base.not_real()};\n"
               "try:\n base.guard(['hc', 'ls']); out['guard'] = None\n"
               "except base.Fail as e:\n out['guard'] = str(e)\n"
               "print(json.dumps(out))")

    def base(self, **more):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HC_", "SHEPHERDR_SESSION"))}
        r = subprocess.run([sys.executable, "-c", self.SNIPPET, BIN], env={**env, **more}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_a_plain_shell_lands_in_shepherdrs_session(self):
        got = self.base()
        self.assertEqual((got["session"], got["hc"], got["why"], got["guard"]), ("shepherdr", "shepherdr", None, None))

    def test_the_herdr_apps_terminal_is_nobody_here(self):
        """Called from a terminal of the default session: the calls go to Shepherdr's, and that terminal's id is dropped
        (it would name another session's terminal as the caller)."""
        got = self.base(HC_SESSION="default", HC_TERMINAL_SOCKET="/run/user/1/herdr-core/default.sock", HC_TERMINAL_ID="t5")
        self.assertEqual((got["hc"], got["id"], got["foreign"], got["guard"]), ("shepherdr", None, True, None))
        got = self.base(HC_TERMINAL_SOCKET="/run/user/1/herdr-core/default.sock", HC_TERMINAL_ID="t5")  # hc sets no HC_SESSION there
        self.assertEqual((got["hc"], got["id"], got["foreign"]), ("shepherdr", None, True))

    def test_an_agent_inside_stays_itself(self):
        got = self.base(HC_SESSION="shepherdr", HC_TERMINAL_SOCKET="/run/user/1/herdr-core/shepherdr.sock", HC_TERMINAL_ID="t5")
        self.assertEqual((got["hc"], got["id"], got["foreign"], got["guard"]), ("shepherdr", "t5", False, None))

    def test_any_other_session_is_refused(self):
        got = self.base(HC_SESSION="shep292-test-9", HC_TERMINAL_ID="t5")
        self.assertEqual((got["hc"], got["id"]), ("shep292-test-9", "t5"))  # left as it was
        self.assertIn("HC_SESSION is shep292-test-9, not Shepherdr's own (shepherdr)", got["why"])
        self.assertIn("refusing to run hc", got["guard"])
        got = self.base(HC_SOCKET="/tmp/x/other.sock")
        self.assertIn("HC_SOCKET is /tmp/x/other.sock", got["guard"])

    def test_a_socket_the_config_pins_is_shepherdrs_own(self):
        """#1507: herdr-core's config pins one socket for every session (`socket = ".../default/default.sock"`): Shepherdr's
        core listens there, and its task terminals carry that socket. Their own shepherdr-task calls go through; without the
        pin the same terminal is refused, saying the machine is wrong, not the agent."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        sock = os.path.join(tmp, "state", "default", "default.sock")
        os.makedirs(os.path.join(tmp, "herdr-core"))
        cfg = os.path.join(tmp, "herdr-core", "config.toml")
        with open(cfg, "w") as f:
            f.write(f'socket = "{sock}"\n')
        vm = dict(XDG_CONFIG_HOME=tmp, HC_SESSION="shepherdr", SHEPHERDR_GUARD_SESSION="shepherdr", HC_SOCKET=sock,
                  HC_TERMINAL_SOCKET=sock, HC_TERMINAL_ID="t5")
        got = self.base(**vm)
        self.assertEqual((got["hc"], got["id"], got["foreign"], got["why"], got["guard"]), ("shepherdr", "t5", False, None, None))
        os.remove(cfg)
        got = self.base(**vm)
        self.assertIn('herdr-core session "default"\'s socket, not Shepherdr\'s own (shepherdr.sock)', got["guard"])
        self.assertIn("the machine needs a fix, not you", got["guard"])
        self.assertIn("shepherdr-task machines sync", got["guard"])
        got = self.base(HC_SOCKET="/tmp/x/other.sock", SHEPHERDR_GUARD_SESSION="")  # a shell, not a task's terminal
        self.assertIn("This shell's environment is wrong: unset HC_SOCKET", got["guard"])

    def test_a_task_agents_own_commands_share_one_check(self):
        """#1507: reviewed went through while status, ready and feedback were refused. All four make the same check first."""
        code = ("import argparse, json, os, sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
                "from shepherdr_task import base, commands, feedback; out = {}\n"
                "for name, fn in (('status', commands.cmd_status), ('ready', commands.cmd_ready), ('reviewed', commands.cmd_reviewed),"
                " ('feedback', feedback.cmd_feedback)):\n"
                " try:\n  fn(argparse.Namespace()); out[name] = None\n"
                " except base.Fail as e:\n  out[name] = str(e)\n"
                " except Exception as e:\n  out[name] = 'past the check: ' + type(e).__name__\n"
                "print(json.dumps(out))")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HC_", "SHEPHERDR_SESSION"))}
        r = subprocess.run([sys.executable, "-c", code, BIN], env={**env, "HC_SOCKET": "/tmp/x/other.sock"}, capture_output=True, text=True)
        got = json.loads(r.stdout)
        self.assertEqual(len(set(got.values())), 1, got)
        self.assertTrue(got["reviewed"].startswith("refusing to run shepherdr-task: HC_SOCKET is /tmp/x/other.sock"), got)
        r = subprocess.run([sys.executable, "-c", code, BIN], env=env, capture_output=True, text=True)
        self.assertTrue(all(not (v or "").startswith("refusing") for v in json.loads(r.stdout).values()), r.stdout)

    def test_a_tests_own_session_by_name(self):
        got = self.base(SHEPHERDR_SESSION="shep292-test-9")
        self.assertEqual((got["session"], got["hc"], got["guard"]), ("shep292-test-9", "shep292-test-9", None))
        got = self.base(SHEPHERDR_SESSION="shep292-test-9", HC_SESSION="shep292-test-9")
        self.assertIsNone(got["guard"])
        got = self.base(SHEPHERDR_SESSION="shep292-test-9", HC_SESSION="shepherdr")
        self.assertIn("refusing to run hc", got["guard"])

    def test_the_scheduler_and_every_hc_call_are_in_it(self):
        """A real shepherdr-task run with a fake hc that notes its session: the scheduler it keeps is started in Shepherdr's."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        store, folder, fakebin, log = (os.path.join(tmp, n) for n in ("store", "app", "bin", "hc.log"))
        for d in (store, folder, fakebin):
            os.makedirs(d)
        with open(os.path.join(store, "app.json"), "w") as f:
            json.dump({"version": 1, "folder": folder, "kind": "folder", "name": "app", "slug": "app", "prefix": "APP", "next": 2,
                       "tasks": [{"id": 1, "title": "x", "state": "queued", "mode": "here", "agents": [], "created": 1}]}, f)
        with open(os.path.join(fakebin, "hc"), "w") as f:
            f.write('#!/bin/sh\necho "${HC_SESSION-unset}|${HC_TERMINAL_ID-none}|$*" >> "%s"\ncase "$1" in run) echo \'{"address":"t1"}\' ;; *) exit 3 ;; esac\n' % log)
        os.chmod(os.path.join(fakebin, "hc"), 0o755)
        b = ("import sys, runpy; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
             "import shepherdr_task.base as base; base.not_real = lambda: None;"
             "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("HC_")}, "SHEPHERDR_TASK_STORE": store,
               "PATH": fakebin + os.pathsep + "/usr/bin:/bin", "HC_TERMINAL_SOCKET": "/run/user/1/herdr-core/default.sock", "HC_TERMINAL_ID": "t77"}
        r = subprocess.run([sys.executable, "-c", b, BIN, os.path.join(BIN, "shepherdr-task"), "scheduler", "--ensure", "--json"],
                           capture_output=True, text=True, env=env, cwd=folder)
        self.assertEqual(json.loads(r.stdout)["started"], True, r.stderr)
        with open(log) as f:
            calls = [ln.rstrip("\n").split("|", 2) for ln in f]
        self.assertTrue(calls and all(c[0] == "shepherdr" and c[1] == "none" for c in calls), calls)
        self.assertTrue(any(c[2].startswith("run --bg --json --keep --no-parent --no-notify --name shepherdr-automations") for c in calls), calls)

    def test_a_scheduler_left_in_the_default_session_makes_way(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.automations as au
        import shepherdr_task.base as base
        asked = []
        with mock.patch.object(base, "FOREIGN_TERMINAL", True), \
                mock.patch.object(au, "ensure_scheduler", lambda quiet=False: (asked.append(1), {"running": True, "started": True, "note": "Started the scheduler."})[1]):
            import argparse, contextlib, io
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                au.cmd_scheduler(argparse.Namespace(ensure=False, once=False, json=False))
        self.assertEqual(asked, [1])
        self.assertIn("outside Shepherdr's own herdr-core session (shepherdr)", out.getvalue())

    def test_a_link_to_another_session_there_is_refused(self):
        """--on <machine>: its link must lead to Shepherdr's own session there (hc machine add --session shepherdr)."""
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.cli as cli
        ran = []

        def run(args, **kw):
            ran.append(args)
            out = json.dumps({"machines": [{"name": "vm", "target": "vm.example", "session": self.there}]}) if args[:3] == ["hc", "machine", "ls"] else ""
            return subprocess.CompletedProcess(args, 0 if args[:3] == ["hc", "machine", "ls"] or "shepherdr-task" in " ".join(args) else 1, out, "")
        store = tempfile.mkdtemp()
        with mock.patch.object(cli, "run", run), mock.patch.object(cli, "STORE", store), mock.patch.object(cli, "sync_held", lambda: None), \
                mock.patch.object(cli, "guard", lambda a: None), mock.patch.object(cli, "install_secret", lambda m: None), \
                mock.patch.object(cli.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, b"", b"")):
            self.there = None  # added without --session: the default session there
            with self.assertRaises(cli.Fail) as e:
                cli.remote_run("vm", ["list", "--json"])
            self.assertIn("hc machine add vm.example --name vm --session shepherdr", str(e.exception))
            self.there = "shepherdr"
            cli.remote_run("vm", ["list", "--json"])
            self.assertEqual(ran[-1][:4], ["hc", "exec", "--on", "vm"])

    def test_adopt_adds_the_default_sessions_machines(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.machines as machines
        state = tempfile.mkdtemp()
        os.makedirs(os.path.join(state, "herdr-core", "default"))
        with open(os.path.join(state, "herdr-core", "default", "machines.json"), "w") as f:
            json.dump([{"name": "mini", "target": "mini.example"}, {"name": "box", "target": "fly ssh console -a x -C", "via": True},
                       {"name": "old", "target": "old.example"}, {"name": "tmp", "target": "t.example", "temporary": True}], f)
        ran = []
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}), \
                mock.patch.object(machines, "hc_json", lambda *a: {"machines": [{"name": "old", "session": None}]}), \
                mock.patch.object(machines, "run", lambda args, **k: (ran.append(args), subprocess.CompletedProcess(args, 0, "{}", ""))[1]):
            self.assertEqual([x["state"] for x in machines.adopt(dry=True)], ["would-add", "would-add", "wrong-session"])
            self.assertEqual(ran, [])
            got = machines.adopt()
        self.assertEqual([(x["name"], x["state"]) for x in got], [("mini", "added"), ("box", "added"), ("old", "wrong-session")])
        self.assertEqual(ran, [["hc", "machine", "add", "mini.example", "--name", "mini", "--session", "shepherdr", "--json"],
                               ["hc", "machine", "add", "--via", "fly ssh console -a x -C", "--name", "box", "--session", "shepherdr", "--json"]])


class CommandLineWords(unittest.TestCase):
    """The real shepherdr-task on a throwaway Shepherdr (test/harness.py), its own argument parsing included: what an agent
    types means what it says. A repeated --after keeps every one (#386); add --json gives the key commands take (#366);
    status --done is a percent (feedback e36a360f8c); feedback --show, or --key alone, shows one problem in full and
    never sends it again (fec2b4e882)."""

    def setUp(self):
        import harness
        self.th = harness.Throwaway(name="cli")
        self.addCleanup(self.th.close)
        self.repo = self.th.repo("cliwords")
        self.a = self.th.add_assistant("sp1", cwd=self.repo)

    def ht(self, *args, terminal=None):
        r = self.th.ht(*args, cwd=self.repo, terminal=terminal or self.a)
        self.assertEqual(r["code"], 0, r["err"] + r["out"])
        return json.loads(r["out"]) if "--json" in args else r["out"]

    def test_a_repeated_after_keeps_every_one_and_add_gives_its_key(self):
        first = self.ht("add", "First", "--space", "sp1", "--here", "--json")
        second = self.ht("add", "Second", "--space", "sp1", "--here", "--json")
        self.assertEqual((first["ref"], first["id"]), (f"{first['prefix']}-1", 1))  # #366: the key commands take
        v = self.ht("add", "Waits", "--space", "sp1", "--here", "--after", "First", "--after", second["ref"], "--json")
        self.assertEqual((v["after"], v["state"]), ([1, 2], "todo"))  # dmalis/shepherdr#1176: added, it waits for its start
        v = self.ht("edit", v["ref"], "--after", "Second", "--json")
        self.assertEqual((v["after"], v["after_dropped"]),
                         ([2], 'No longer waits for "First" (edit --add-after adds one and keeps the rest).'))
        v = self.ht("edit", v["ref"], "--add-after", "First", "--json")
        self.assertEqual((v["after"], v.get("after_dropped")), ([2, 1], None))
        # both at once: what it no longer waits for is read from the list as saved
        v = self.ht("edit", v["ref"], "--after", "Second", "--add-after", "First", "--json")
        self.assertEqual((v["after"], v.get("after_dropped")), ([2, 1], None))

    def test_status_done_is_a_percent(self):
        v = self.ht("add", "Work", "--space", "sp1", "--here", "--json")
        self.ht("start", v["ref"])
        w = self.th.tasks()[0]["agents"][-1]["address"]
        for given, kept in (("40", 40), ("40%", 40), ("3/8", 37)):
            self.ht("status", v["ref"], "Working", "--done", given, terminal=w)
            self.assertEqual(self.th.tasks()[0]["progress"]["done"], kept, given)
        r = self.th.ht("status", v["ref"], "Working", "--done", "five", cwd=self.repo, terminal=w)
        self.assertEqual(r["code"], 2)
        self.assertIn("isn't a percent", r["err"])
        self.assertIn("percent from 0 to 100", self.th.ht("status", "--help", cwd=self.repo)["out"])

    def test_feedback_key_alone_shows_the_row_and_sends_nothing(self):
        details = "Goal: read one row. " + "x" * 400 + " End."
        row = {"id": "abc1234567", "line": "A problem", "state": "told", "at": 1, "space": "sp1", "fix": "Show it",
               "kind": "confusing", "reports": [{"at": 1, "line": "A problem", "details": details, "from": {"task": "Some task"}}]}
        with open(os.path.join(self.th.store, ".feedback.json"), "w") as f:
            json.dump({"problems": {"abc1234567": row}}, f)
        v = self.ht("add", "Work", "--space", "sp1", "--here", "--json")
        self.th.terminal("w1", labels={"shepherdr.task": v["key"]})
        before = len(self.th.sends())
        for args in (("--key", "abc1234567"), ("--show", "abc1234567")):
            got = self.ht("feedback", *args, "--json", terminal="w1")
            self.assertEqual((got["key"], got["reports"][0]["details"], got["fix"]), ("abc1234567", details, "Show it"))
            self.assertNotIn("sent", got)
            text = self.ht("feedback", *args, terminal="w1")
            self.assertIn(" End.", text)
            self.assertIn('Report from "Some task"', text)
        self.assertEqual(len(self.th.sends()), before, "nothing sent to the Assistant again")
        with open(os.path.join(self.th.store, ".feedback.json")) as f:
            self.assertEqual(json.load(f)["problems"]["abc1234567"], row, "read only")


class FullAccessAsksOnlyItsQuestions(unittest.TestCase):
    """dmalis/shepherdr#847 (layer 11): Claude Code ignores the developer's CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS
    while any PermissionRequest hook is set (code.claude.com/docs/en/permission-modes; reproduced with Claude Code
    2.1.336). Every Claude agent Shepherdr starts carries its question hook in its own launch settings (the person's
    settings file no longer holds one): Full access only a PreToolUse hook on its question tool, so its questions keep
    their card; every other mode the PermissionRequest hook, so its prompts keep reaching Needs you. Checked on each
    start path: a worker's start, resume, restart and carry-over, an Assistant's start, restart and carry-over."""

    MODES = ("manual", "auto", "acceptEdits", "plan", "bypassPermissions")

    @staticmethod
    def hooks(argv):
        return json.loads(argv[argv.index("--settings") + 1]).get("hooks", {})

    def assertAsks(self, argv, full, who):
        """argv carries Shepherdr's question hook as its mode wants it, and only that one."""
        hooks = self.hooks(argv)
        ours = lambda c: " _allow --command " in c or "SHEPHERDR_ASK_CHAINED=1 " in c   # noqa: E731
        asks = [h["command"] for e in hooks.get("PermissionRequest", []) for h in e["hooks"]]
        pre = [(e.get("matcher"), h["command"], h["timeout"]) for e in hooks.get("PreToolUse", []) for h in e["hooks"]]
        if full:
            self.assertEqual(asks, [], f"{who}: no PermissionRequest hook switches the developer's variable off")
            self.assertEqual([(m, ours(c), t) for m, c, t in pre], [("AskUserQuestion", True, 86400)], who)
        else:
            self.assertEqual([ours(c) for c in asks], [True], who)
            self.assertEqual(pre, [], who)

    def test_a_workers_start_resume_and_restart_in_each_mode(self):
        from types import SimpleNamespace
        from unittest import mock
        import shepherdr_task.launch as L
        from shepherdr_task import settings
        tree, tmp, ran = tempfile.mkdtemp(), tempfile.mkdtemp(), []

        def run(argv, *a, **k):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps({"address": "t9"}), "")
        s = SimpleNamespace(key=lambda t: "dev#6", dirty=False)
        task = {"id": 6, "title": "fake", "agents": []}
        with mock.patch.object(L, "run", run), mock.patch.object(L, "folder_for", lambda s, t: tree), \
                mock.patch.object(L.task_tmp, "ensure", lambda s, t: tmp), mock.patch.object(L, "mcp_wrap", lambda a, f: a), \
                mock.patch.object(L, "agent_name", lambda *a: "dev-6-fake"), mock.patch.object(L, "track", lambda *a: None), \
                mock.patch.object(L, "coordinator_tab", lambda a: None), mock.patch.object(L, "in_shell", lambda a: a), \
                mock.patch.object(L, "low_priority", lambda a, n: a), mock.patch.object(L, "clean_env", lambda a: a), \
                mock.patch.object(L, "guard_argv", lambda a: a):
            for mode in self.MODES:
                first = settings.argv_for({"agent": "claude", "model": "opus", "perm": mode})
                L.launch(s, task, first, "sp1", message="the brief")
                started = ran[-1][ran[-1].index("claude"):-1]
                L.launch(s, task, first, "sp1", resume=L.resume_argv(started, "S1", tree))
                resumed = ran[-1][ran[-1].index("claude"):]
                for who, argv in (("start", started), ("resume", resumed)):
                    self.assertAsks(argv, mode == "bypassPermissions", f"{mode} {who}")
                # switched to the other side of Full access (shepherdr-task switch: the live --settings kept)
                other = "auto" if mode == "bypassPermissions" else "bypassPermissions"
                L.launch(s, task, [*settings.argv_for({"agent": "claude", "perm": other}), "--settings",
                                   started[started.index("--settings") + 1]], "sp1")
                self.assertAsks(ran[-1][ran[-1].index("claude"):], other == "bypassPermissions", f"{mode} -> {other}")

    def test_a_carried_over_worker_and_assistant_in_each_mode(self):
        from shepherdr_task import carry_over, launch, settings
        for mode in self.MODES:
            full = mode == "bypassPermissions"
            argv = launch.own_argv(settings.argv_for({"agent": "claude", "model": "opus", "perm": mode}))
            worker = {"argv": ["env", "X=1", *argv, "the brief"], "labels": {"shepherdr.task": "dev#6"}}
            again, _ = carry_over.resume_command(worker, {"session": "S1", "kind": "claude"})
            self.assertAsks(again, full, f"{mode} worker")
            assistant = {"argv": ["sh", "-c", "x", *settings.argv_for({"agent": "claude", "perm": mode})], "labels": {}}
            again, _ = carry_over.resume_command(assistant, {"session": "S2", "kind": "claude"})
            self.assertAsks(again, full, f"{mode} Assistant")
            # resumed again: still one, the same
            twice, _ = carry_over.resume_command({**assistant, "argv": again}, {"session": "S3", "kind": "claude"})
            self.assertEqual(self.hooks(twice), self.hooks(again), mode)
        # started before this change, with its PermissionRequest hook, in Full access: resumed without it
        allow = {"type": "command", "command": "/x/python3 /x/shepherdr-task _allow --command /x/shepherdr-task", "timeout": 86400}
        mine = {"hooks": [{"type": "command", "command": "my-own-hook"}]}
        old = json.dumps({"fastMode": True, "hooks": {"PermissionRequest": [{"hooks": [allow]}], "Stop": [mine]}})
        worker = {"argv": ["claude", "--dangerously-skip-permissions", "--settings", old], "labels": {"shepherdr.task": "dev#6"}}
        again, _ = carry_over.resume_command(worker, {"session": "S4", "kind": "claude"})
        self.assertAsks(again, True, "an older Full access worker")
        st = json.loads(again[again.index("--settings") + 1])
        self.assertEqual((st["fastMode"], st["hooks"]["Stop"]), (True, [mine]), "the rest of its settings kept")

    def test_an_assistants_start_and_restart_in_each_mode(self):
        # every Assistant start (the service's, through vision start's eval) and restart (revive) runs assistant_ask_wait
        from shepherdr_task import launch, settings
        for mode in self.MODES:
            argv = ["sh", "-c", "x", "shepherdr", *settings.argv_for({"agent": "claude", "model": "opus", "perm": mode})]
            out = launch.assistant_ask_wait(argv)
            self.assertEqual(out[:4], argv[:4])
            self.assertAsks(out, mode == "bypassPermissions", mode)
            self.assertEqual(launch.assistant_ask_wait(out), out, f"{mode}: once")
        # Codex never gets Claude's hooks
        codex = settings.argv_for({"agent": "codex", "perm": "full"})
        self.assertEqual(launch.assistant_ask_wait(codex), codex)

    def test_a_reviewer_is_refused_never_asked(self):
        # don't-ask mode never runs a PermissionRequest hook (reproduced: a refused Bash call ran none), so a reviewer
        # carries no question hook and never needed the settings file's copy
        from shepherdr_task import settings
        argv = shlex.split(settings.reviewer_command("claude", model="opus", effort="high", fast=True))   # a shell line
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        if "--settings" in argv:
            self.assertNotIn("ask-hook", argv[argv.index("--settings") + 1])
            self.assertNotIn("_allow", argv[argv.index("--settings") + 1])

    def test_an_agents_start_keeps_the_developers_variable(self):
        # the launch's clean line drops a parent session's markers, never the developer's own Claude Code config
        from shepherdr_task import launch
        env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "CLAUDECODE": "1", "CLAUDE_CODE_CHILD_SESSION": "1",
               "CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS": "1", "CLAUDE_CODE_USE_BEDROCK": "1"}
        out = subprocess.run(launch.clean_env(["env"]), env=env, stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout
        names = {line.split("=", 1)[0] for line in out.splitlines()}
        self.assertIn("CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS", names)
        self.assertIn("CLAUDE_CODE_USE_BEDROCK", names)
        self.assertFalse({"CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION"} & names)

    def test_a_full_access_workers_question_reaches_its_card_where_only_tasks_run(self):
        # the review of #847: a machine that only runs tasks has no Shepherdr install, only the hook a sync left in
        # ~/.local/share/shepherdr-tools/ask; the Full access worker's own question hook (its _allow) finds that one
        import shutil
        import time
        from shepherdr_task import launch, settings
        home = tempfile.mkdtemp()
        ask = os.path.join(home, ".local", "share", "shepherdr-tools", "ask")
        os.makedirs(ask)
        for name in ("ask-hook.sh", "ask-end.py"):
            shutil.copy(os.path.join(ROOT, "hooks", name), ask)
        fake = os.path.join(home, "bin")
        os.makedirs(fake)
        with open(os.path.join(fake, "hc"), "w") as f:
            f.write('#!/bin/sh\n[ "$1" = get ] || exit 1\necho \'{"state": "live", "status": "working", "argv": ["claude"]}\'\n')
        os.chmod(os.path.join(fake, "hc"), 0o755)
        app = os.path.join(home, "app")
        argv = launch.own_argv(settings.argv_for({"agent": "claude", "perm": "bypassPermissions"}))
        [entry] = self.hooks(argv)["PreToolUse"]
        self.assertEqual(entry["matcher"], "AskUserQuestion")
        env = {"HOME": home, "PATH": f"{fake}:{os.environ['PATH']}", "SHEPHERDR_SHARE": os.path.join(home, "none"),
               "HC_TERMINAL_ID": "t9", "HERDR_APP_HOME": app}
        question = {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion", "cwd": home, "transcript_path": "",
                    "tool_input": {"questions": [{"question": "Which one?", "header": "Pick", "multiSelect": False,
                                                  "options": [{"label": "A", "description": "a"}, {"label": "B", "description": "b"}]}]}}
        p = subprocess.Popen(["sh", "-c", entry["hooks"][0]["command"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=env)
        p.stdin.write(json.dumps(question).encode())
        p.stdin.close()
        req, end, waiting = os.path.join(app, "data", "chat-asks", "req"), time.time() + 15, []
        # a card is a finished <id>.json: the hook writes <id>.json.tmp first, which no reader counts
        while time.time() < end and not waiting:
            time.sleep(0.05)
            waiting = [n for n in os.listdir(req) if n.endswith(".json")] if os.path.isdir(req) else []
        self.assertEqual(len(waiting), 1, "the question waits on its card (and so under Needs you)")
        picked = {**question["tool_input"], "answers": {"Which one?": "B"}}
        ans = os.path.join(app, "data", "chat-asks", "ans", waiting[0])
        with open(ans + ".tmp", "w") as f:   # in place at once, as the app answers: the hook never takes half of it
            json.dump({"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                              "decision": {"behavior": "allow", "updatedInput": picked}}}, f)
        os.replace(ans + ".tmp", ans)
        p.wait(timeout=15)
        with p.stdout, p.stderr:
            out, err = p.stdout.read(), p.stderr.read()
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(json.loads(out), {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                                                  "updatedInput": picked}})
