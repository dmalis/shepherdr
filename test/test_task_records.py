"""The task records: the lists on disk and what a task keeps."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)


class ReadOnlyStore(unittest.TestCase):
    """#841: in a read-only sandbox (a Codex reviewer's) show and list read the task list (write="try");
    a change is refused with a clear message, never a traceback."""

    def test_reads_without_a_writable_lock(self):
        import builtins
        import errno
        from unittest import mock
        sys.path.insert(0, BIN)
        from shepherdr_task import store
        d = tempfile.mkdtemp()
        folder = os.path.join(d, "proj")
        os.makedirs(folder)
        loc = {"folder": folder, "kind": "folder", "name": "proj", "common": None}
        with mock.patch.object(store, "STORE", os.path.join(d, "tasks")):
            with store.Store(loc) as s:
                s.data["tasks"].append({"id": 1, "title": "x", "state": "running"})
                s.dirty = True
            real = builtins.open

            def ro(path, mode="r", *a, **k):
                if any(c in mode for c in "wax+"):
                    raise OSError(errno.EROFS, "Read-only file system", path)
                return real(path, mode, *a, **k)
            # the list is read in the store, its lock opened in durable (layer 5's one lock)
            with mock.patch.object(store, "open", ro, create=True), mock.patch.object(store.durable, "open", ro, create=True):
                for write in ("try", False):
                    with store.Store(loc, write=write) as s:
                        self.assertEqual([t["id"] for t in s.data["tasks"]], [1])
                        s.dirty = True  # what show learns is kept only where it can be
                with self.assertRaises(store.Fail) as e:
                    with store.Store(loc):
                        pass
                self.assertIn("read-only", str(e.exception))


class RepoSettings(unittest.TestCase):
    """SHEP-335: the settings that shape a task are the repo's it works in, whichever space started it: Everywhere,
    then the repo (settings.json "repos"), then the task's own --set. A throwaway settings file; no hc."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.settings as settings
        self.settings = settings
        self.dir = tempfile.mkdtemp()
        self.file = os.path.join(self.dir, "settings.json")
        p = mock.patch.object(settings, "SETTINGS", self.file)
        p.start()
        self.addCleanup(p.stop)
        self.repo = os.path.join(self.dir, "shop")
        self.store = types.SimpleNamespace(loc={"folder": self.repo, "kind": "repo"})

    def write(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)

    def merge(self, task):
        return next(x for x in self.settings.task_settings(self.store, task) if x["label"] == "Merge")

    def test_everywhere_then_the_repo_then_the_task(self):
        self.write({"everywhere": {"tasks": {"merge": "checks", "proof": False}},
                    "repos": {self.repo: {"tasks": {"merge": "auto"}}}, "spaces": {"sproot": {"folder": "/", "name": "root"}}})
        # started by root (its folder is /), it works in the shop repo: the shop repo's Merge
        t = {"id": "SHOP-1", "mode": "worktree", "space": "sproot"}
        m = self.merge(t)
        self.assertEqual((m["value"], m["by"], m["from"]), ("auto", "repo", "repo"))
        self.assertIn("(this repo's setting)", self.settings.settings_block(self.store, t, argv=["claude"]))
        self.assertEqual(self.settings.merge_policy(self.store, t), "auto")
        # Everywhere's where the repo sets nothing
        proof = next(x for x in self.settings.task_settings(self.store, t) if x["label"] == "Proof")
        self.assertEqual((proof["value"], proof["by"]), (False, "all"))
        # the task's own --set wins
        self.settings.set_task(t, "merge", "ask me first")
        self.assertEqual((self.merge(t)["value"], self.merge(t)["by"]), ("ask", "task"))
        # another repo of the same space gets Everywhere's
        other = types.SimpleNamespace(loc={"folder": os.path.join(self.dir, "blog"), "kind": "repo"})
        self.assertEqual(self.settings.merge_policy(other, {"space": "sproot"}), "checks")

    def test_a_space_on_the_repo_no_longer_sets_its_tasks_once_moved(self):
        self.write({"repos": {self.repo: {"tasks": {"merge": "checks"}}},
                    "spaces": {"sp1": {"folder": self.repo, "tasks": {"merge": "auto"}, "worker": {"agent": "codex"}}}})
        self.assertEqual(self.settings.merge_policy(self.store, {"space": "sp1"}), "checks")
        self.assertEqual(self.settings.worker_pick(self.store, {"space": "sp1"})["agent"], "claude")

    def test_a_file_not_moved_yet_reads_the_space_on_the_repo(self):
        """Before the update moves them: a space whose folder is the repo still gives its tasks its values, as before."""
        self.write({"spaces": {"sp1": {"folder": self.repo, "tasks": {"merge": "auto"}}, "sproot": {"folder": "/", "tasks": {"merge": "checks"}}}})
        m = self.merge({"space": "sproot", "mode": "worktree"})
        self.assertEqual((m["value"], m["by"]), ("auto", "repo"))

    def test_a_spaces_own_settings_stay_the_spaces(self):
        """What is about the space (Suggested replies) comes from the space that started the task, not the repo."""
        self.write({"spaces": {"sproot": {"folder": "/", "agents": {"suggestions": False}}},
                    "repos": {self.repo: {"tasks": {"merge": "auto"}}}})
        sug = next(x for x in self.settings.task_settings(self.store, {"space": "sproot"}) if x["label"] == "Suggested replies")
        self.assertEqual((sug["value"], sug["by"], sug["from"]), (False, "space", "space"))

    def test_sources(self):
        self.write({"everywhere": {"tasks": {"proof": False}}, "machines": {"local": {"tasks": {"must_fix": "minor"}}},
                    "repos": {self.repo: {"tasks": {"merge": "auto"}, "worker": {"agent": "codex"}}}})
        src = self.settings.setting_sources(self.store)
        self.assertEqual(src["tasks.merge"], "repo")
        self.assertEqual(src["tasks.proof"], "Everywhere")
        self.assertEqual(src["tasks.must_fix"], "machine")
        self.assertEqual(src["tasks.review_rounds"], "default")
        self.assertEqual(src["worker"], "repo")
        # show: every line says where it comes from, the defaults too
        block = self.settings.settings_block(self.store, {"mode": "worktree"}, argv=["claude"], sources=True)
        self.assertIn("- Review: off (Herdr's default)", block)
        self.assertIn("(this repo's setting)", block)
        self.assertIn("(your setting everywhere)", block)

    def test_config_show_and_add_say_where_from(self):
        """The real CLI on a scratch repo, a fake hc (refusing) first on PATH: config lists each value's source, add says
        what the new task got from its repo; show's lines mark every value's source."""
        tmp = self.dir
        os.makedirs(os.path.join(tmp, "bin"))
        with open(os.path.join(tmp, "bin", "hc"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(tmp, "bin", "hc"), 0o755)
        repo = os.path.realpath(os.path.join(tmp, "repo-shep335-cli"))
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "i"], check=True)
        self.write({"everywhere": {"tasks": {"merge": "checks"}}, "repos": {repo: {"tasks": {"merge": "auto"}}},
                    "spaces": {"sproot": {"folder": "/", "name": "root"}}})
        env = {"HOME": os.environ["HOME"], "PATH": f"{tmp}/bin:/usr/bin:/bin", "HC_SESSION": "t335", "SHEPHERDR_SESSION": "t335",
               "SHEPHERDR_TASK_STORE": os.path.join(tmp, "store"), "SHEPHERDR_TASK_SETTINGS": self.file, "SHEPHERDR_NO_MIGRATE": "1"}
        cli = [sys.executable, os.path.join(BIN, "shepherdr-task")]

        def run(*args):
            p = subprocess.run(cli + list(args), capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout
        conf = json.loads(run("config", "--folder", repo, "--json"))
        self.assertEqual(conf["settings"]["tasks"]["merge"], "auto")
        self.assertEqual(conf["from"]["tasks.merge"], "repo")
        self.assertIn('tasks.merge: "auto" (repo)', run("config", "--folder", repo))
        added = run("add", "Try it", "--folder", repo, "--space", "sproot")
        self.assertIn("Its settings: Merge right away (an older setting, kept) (this repo's setting).", added)
        # show asks hc (refused on a test's HOME): its lines are settings_block(sources=True), its JSON task_settings
        lists = [f for f in os.listdir(os.path.join(tmp, "store")) if f.endswith(".json") and not f.startswith(".")]
        with open(os.path.join(tmp, "store", lists[0])) as f:
            t = json.load(f)["tasks"][0]
        store = types.SimpleNamespace(loc={"folder": repo, "kind": "repo"})
        self.assertIn("- Merge: right away (an older setting, kept): once you say ready, Shepherdr merges it, waiting only on checks its base branch requires (this repo's setting)",
                      self.settings.settings_block(store, t, argv=["claude"], sources=True))
        rows = {x["label"]: x for x in self.settings.task_settings(store, t, argv=["claude"])}
        self.assertEqual((rows["Merge"]["from"], rows["Review"]["from"]), ("repo", "default"))


class ConfirmedSavesCli(unittest.TestCase):
    """dmalis/shepherdr#599 through shepherdr-task's real commands in a throwaway Shepherdr (test/harness.py), with one
    save made to fail by test/flow/ht_fault.py: one refusal, exit 1, its JSON "error" kept, and no success said."""

    def setUp(self):
        import harness
        self.th = harness.Throwaway(name="save", settings={"tasks": {"merge": "auto", "proof": False}})
        self.addCleanup(self.th.close)
        self.repo = self.th.repo("saves", github=True)
        self.a = self.th.add_assistant("sp1", cwd=self.repo)
        self.log = os.path.join(self.th.root, "steps.log")

    def ht(self, *args, cwd=None, terminal=None, **fault):
        env = self.th.env(FAULT_LOG=self.log, **({"HC_TERMINAL_ID": terminal} if terminal else {}),
                          **{f"FAULT_{k.upper()}": str(v) for k, v in fault.items()})
        if os.path.exists(self.log):
            os.remove(self.log)
        p = subprocess.run([sys.executable, os.path.join(ROOT, "test", "flow", "ht_fault.py"), ROOT, *args],
                           cwd=cwd or self.repo, env=env, capture_output=True, text=True, timeout=120)
        return p

    def faulted(self):
        with open(self.log) as f:
            return [line.split()[1] for line in f if line.startswith("FAULT ")]

    def lists(self):
        return [os.path.join(self.th.store, n) for n in os.listdir(self.th.store) if n.endswith(".json") and not n.startswith(".")]

    def test_one_refusal_in_text_and_json_and_the_list_as_readers_see_it(self):
        p = self.ht("add", "Lost", "--here", "--json", step="replace")
        self.assertEqual(self.faulted(), ["replace"])
        self.assertEqual(p.returncode, 1, p.stderr)
        [line] = p.stdout.splitlines()
        said = json.loads(line)
        self.assertEqual(said["saved"], False)
        self.assertTrue(said["error"].startswith("Not saved: the task list for saves couldn't be written"), said)
        self.assertEqual(self.th.tasks(), [])
        p = self.ht("add", "Lost", "--here", step="temp-write")
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertTrue(p.stderr.startswith("shepherdr-task: Not saved: "), p.stderr)
        self.assertEqual(p.stderr.count("Not saved"), 1)
        # after the rename: in place, not confirmed, with its revision and operation
        p = self.ht("add", "Shown", "--here", "--json", step="dir-sync")
        self.assertEqual(p.returncode, 1, p.stderr)
        [line] = p.stdout.splitlines()
        said = json.loads(line)
        self.assertTrue(said["error"].startswith("Save not confirmed: "), said)
        [path] = self.lists()
        with open(path) as f:
            d = json.load(f)
        self.assertEqual([t["title"] for t in d["tasks"]], ["Shown"])
        self.assertEqual((said["saved"], said["revision"], said["operation_id"]), (None, d["revision"], d["operation_id"]))
        # free of faults: said as before, the next revision on
        p = self.ht("add", "Kept", "--here", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["title"], "Kept")
        with open(path) as f:
            self.assertEqual(json.load(f)["revision"], d["revision"] + 1)

    def test_a_queue_only_save_that_fails_is_the_one_answer(self):
        """unarchive changes nothing here; its exit saves only a status line kept while the list was busy."""
        import fcntl
        self.assertEqual(self.th.ht("add", "Queue", "--here", cwd=self.repo, terminal=self.a)["code"], 0)
        r = self.th.ht("start", "1", cwd=self.repo, terminal=self.a)
        self.assertEqual(r["code"], 0, r["err"])
        [path] = self.lists()
        held = open(os.path.join(self.th.store, "." + os.path.basename(path) + ".lock"), "a")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX)
        r = self.th.ht("status", "1", "Kept aside", "--done", "50", "--left", "5m", cwd=self.repo)
        self.assertEqual(r["code"], 0, r["err"])
        self.assertIn("Kept:", r["out"])
        fcntl.flock(held, fcntl.LOCK_UN)
        for json_mode in (True, False):
            p = self.ht("unarchive", "1", *(["--json"] if json_mode else []), step="replace")
            self.assertEqual(self.faulted(), ["replace"])
            self.assertEqual(p.returncode, 1)
            if json_mode:
                [line] = p.stdout.splitlines()
                self.assertTrue(json.loads(line)["error"].startswith("Not saved: "))
            else:
                self.assertEqual(p.stdout, "")
                self.assertNotIn("isn't archived", p.stderr)
            self.assertNotIn("progress", self.th.tasks()[0])
        p = self.ht("unarchive", "1")
        self.assertEqual((p.returncode, p.stdout.strip()), (0, '"Queue" isn\'t archived.'))
        self.assertEqual(self.th.tasks()[0]["progress"]["text"], "Kept aside")
        progress = os.path.join(self.th.store, "." + os.path.basename(path) + ".progress")
        self.assertEqual(os.listdir(progress), [])

    def started(self, title="Ship it"):
        r = self.th.ht("add", title, "--prompt", "Do it.", "--json", cwd=self.repo, terminal=self.a)
        self.assertEqual(r["code"], 0, r["err"])
        n = str(json.loads(r["out"])["id"])
        r = self.th.ht("start", n, cwd=self.repo, terminal=self.a)
        self.assertEqual(r["code"], 0, r["err"])
        [t] = [t for t in self.th.tasks() if str(t["id"]) == n]
        self.assertEqual(t["mode"], "worktree")
        return t

    def test_ready_closing_alone_says_done_only_once_saved(self):
        """Nothing to merge and Merge right away: ready closes it on its own, said inside the list's open (an early
        return), its save on the way out. That save failing is the only answer, and it says apart what the command
        already did outside the list (its worktree tidied away)."""
        for json_mode in (True, False, None):
            t = self.started(f"Nothing needed {json_mode}")
            p = self.ht("ready", str(t["id"]), "--summary", "Nothing was needed", *(["--json"] if json_mode else []),
                        cwd=t["worktree"], **({} if json_mode is None else {"step": "replace", "text": "closed_alone"}))
            now = next(x for x in self.th.tasks() if x["id"] == t["id"])
            if json_mode is None:  # no fault: said as before
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertTrue(p.stdout.strip())
                self.assertEqual((now["state"], now.get("closed_alone")), ("done", "auto"))
                continue
            self.assertEqual(self.faulted(), ["replace"])
            self.assertEqual(p.returncode, 1, p.stderr)
            if json_mode:
                [line] = p.stdout.splitlines()
                err = json.loads(line)["error"]
            else:
                self.assertEqual(p.stdout, "", "no success said")
                self.assertEqual(p.stderr.count("shepherdr-task: "), 1, p.stderr)
                err = p.stderr
            self.assertIn("Not saved: ", err)
            self.assertIn("still stands", err)
            self.assertNotIn("closed_alone", now)
            self.assertEqual(now["state"], "running")

    def test_a_save_before_the_push_that_fails_pushes_nothing(self):
        t = self.started()
        with open(os.path.join(t["worktree"], "it.txt"), "w") as f:
            f.write("done\n")
        subprocess.run(["git", "add", "-A"], cwd=t["worktree"], env=self.th.env(), check=True)
        subprocess.run(["git", "commit", "-qm", "Ship it"], cwd=t["worktree"], env=self.th.env(), check=True)
        mine = subprocess.run(["git", "rev-parse", "HEAD"], cwd=t["worktree"], capture_output=True, text=True,
                              check=True).stdout.strip()

        def on_remote():
            """The remote's branches, and whether the task's commit is on any of them."""
            heads = subprocess.run(["git", "ls-remote", "--heads", self.th.gh_remote], capture_output=True, text=True,
                                   env=self.th.env(), check=True).stdout
            self.assertIn("refs/heads/main", heads)
            has = subprocess.run(["git", "--git-dir", self.th.gh_remote, "cat-file", "-e", f"{mine}^{{commit}}"],
                                 capture_output=True).returncode == 0
            return heads, has
        p = self.ht("ready", "1", "--summary", "Shipped", "--json", cwd=t["worktree"], step="replace", stack="released")
        self.assertEqual(self.faulted(), ["replace"], "the save before the list is let go for the push")
        self.assertEqual(p.returncode, 1, p.stderr)
        [line] = p.stdout.splitlines()
        self.assertTrue(json.loads(line)["error"].startswith("Not saved: "), line)
        heads, has = on_remote()
        self.assertNotIn(t["branch"], heads, "nothing pushed")
        self.assertFalse(has, "nothing pushed")
        calls = os.path.join(self.th.hcdir, "gh-calls.jsonl")
        gh = open(calls).read() if os.path.exists(calls) else ""
        self.assertNotIn('"create"', gh, "no pull request opened")
        self.assertNotIn('"merge"', gh, "nothing merged")
        self.assertEqual(self.th.tasks()[0]["state"], "running")
        # the fault gone: ready hands it in, and Merge on its own puts it on the remote
        p = self.ht("ready", "1", "--summary", "Shipped", "--json", cwd=t["worktree"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(on_remote()[1], p.stdout)
        self.assertEqual(self.th.tasks()[0]["state"], "done")


class TaskListSaveSeams(unittest.TestCase):
    """dmalis/shepherdr#599's seams in upstream's code: what the confirmed save relies on, so a release that moves one
    fails here, naming it."""

    def source(self, name):
        with open(os.path.join(BIN, "shepherdr_task", name)) as f:
            return f.read()

    def test_the_hooks_are_where_the_patch_put_them(self):
        import inspect
        sys.path.insert(0, BIN)
        import shepherdr_task.store as store
        from shepherdr_task.base import Fail
        for name in ("save", "released", "take_progress", "take_lock", "__enter__", "__exit__"):
            self.assertTrue(callable(getattr(store.Store, name)), name)
        self.assertEqual(list(inspect.signature(store.Store.__init__).parameters), ["self", "loc", "write", "wait"])
        self.assertTrue(issubclass(store.Busy, Fail), "status's fallback catches Busy as a refusal it can keep aside")
        # say() is where success is said; cli.main is where a save's failure becomes the one refusal
        self.assertIn("if not durable.held(line):", self.source("output.py"))
        cli = self.source("cli.py")
        self.assertLess(cli.index("except durable.SaveError as e:"), cli.index("    except Fail as e:\n        return _refused"))
        # the scheduler's round: one folder's failed save ends its turn, never the round
        self.assertIn("except (Exception, SaveError) as e:  # SHEP-423", self.source("automations.py"))
        self.assertIn("one bad list never stops the rest", self.source("automations.py"))
        # saves go through durable; nothing else in Store writes the list with a bare rename
        src = inspect.getsource(store.Store.save) + inspect.getsource(store.Store.commit)
        self.assertIn("durable.replace(self.path", src)
        self.assertNotIn("os.replace", src)


class JsonOnly(unittest.TestCase):
    """#1169 (docs/specs/cli-output.md): add, start, show and list with --json print one JSON value on stdout and nothing
    else, its strings escaped (a prompt's newline is never raw), a warning on stderr; the help says so, list's names
    its shape, and show's names its worker's terminal."""

    PROMPT = "Line one\nLine two\twith a tab, a bell \x07 and a carriage return\r\nend"

    @classmethod
    def setUpClass(cls):
        import harness
        cls.th = harness.Throwaway(name="json", settings={"tasks": {"merge": "auto", "proof": False}})
        cls.repo = cls.th.repo("jsonly")

    @classmethod
    def tearDownClass(cls):
        cls.th.close()

    def ht(self, *args):
        r = self.th.ht(*args, cwd=self.repo)
        self.assertEqual(r["code"], 0, r["err"])
        return r

    def only_json(self, out):
        """stdout as jq reads it: one strict JSON value, nothing before or after."""
        return json.JSONDecoder(strict=True).decode(out)

    def test_a_prompt_with_control_characters_comes_back_escaped(self):
        added = self.only_json(self.ht("add", "Control", "--prompt", self.PROMPT, "--json")["out"])
        self.assertEqual(added["prompt"], self.PROMPT)
        shown = self.only_json(self.ht("show", added["ref"], "--json")["out"])
        self.assertEqual(shown["prompt"], self.PROMPT)
        self.assertIsNone(shown["terminal"], "no worker started yet")
        listed = self.only_json(self.ht("list", "--json")["out"])
        self.assertIn(self.PROMPT, [t["prompt"] for t in listed["tasks"]])

    def test_the_size_warning_goes_to_stderr_and_stdout_stays_json(self):
        big = os.path.join(self.th.root, "big-prompt.txt")
        with open(big, "w") as f:
            f.write("x" * (4 * 1024 * 1024 + 1024))   # past the list's 4 MB bound
        r = self.ht("add", "Big", "--prompt-file", big, "--json")
        self.assertIn("past its 4 MB bound", r["err"])
        self.assertEqual(self.only_json(r["out"])["title"], "Big")
        r = self.ht("add", "After it", "--prompt", self.PROMPT, "--json")
        self.assertIn("past its 4 MB bound", r["err"])
        self.assertEqual(self.only_json(r["out"])["prompt"], self.PROMPT)
        r = self.ht("list", "--json")
        self.assertEqual({t["title"] for t in self.only_json(r["out"])["tasks"]} >= {"Big", "After it"}, True)

    def test_each_json_help_says_stdout_is_only_json(self):
        for verb in ("add", "start", "show", "list"):
            out = " ".join(self.ht(verb, "--help")["out"].split())
            self.assertIn("only JSON on stdout", out, verb)
            self.assertIn("warnings go to stderr", out, verb)
            self.assertIn("never through echo", out, verb)

    def test_list_help_names_its_shape(self):
        out = " ".join(self.ht("list", "--help")["out"].split())
        self.assertIn("an object {folder, name, kind, tasks: [...], archived, not_shown}", out)
        self.assertIn("with --all, a list of those, one per folder", out)

    def test_show_help_names_the_terminal_field(self):
        out = " ".join(self.ht("show", "--help")["out"].split())
        self.assertIn('"terminal"', out)


class WorkerTerminal(unittest.TestCase):
    """#1169: a task's view names its worker's terminal at the top: the last worker started, reviewers never."""

    def view(self, task):
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import output

        class S:
            write, loc, prefix = False, {"folder": "/f"}, "X"
            key = ref = lambda self, t: "X-7"
        with mock.patch.object(output, "waiting_for", lambda s, t: []), mock.patch.object(output, "waiting_ext", lambda t: []):
            return output.view(S(), task)

    def task(self, **more):
        return {"id": 7, "title": "Fix it", "prompt": "", "mode": "here", "state": "todo", "created": 1, "agents": [], **more}

    def test_none_before_a_start(self):
        self.assertIsNone(self.view(self.task())["terminal"])

    def test_the_last_worker_started(self):
        t = self.task(state="done", agents=[{"address": "t1", "agent": "claude", "at": 1}, {"address": "t9", "agent": "codex", "at": 2}],
                      reviewers=[{"address": "t12", "agent": "codex", "at": 3}])
        self.assertEqual(self.view(t)["terminal"], "t9")


class RemoteTerminal(unittest.TestCase):
    """#1169: read from another machine (--on), show's and each listed task's worker terminal carry its name first."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.cli as cli
        self.cli, self.answer = cli, ""
        for p in (mock.patch.object(cli, "remote_run", lambda m, argv: subprocess.CompletedProcess(argv, 0, self.answer, "")),
                  mock.patch.object(cli, "name_tabs", lambda pairs: [])):
            p.start()
            self.addCleanup(p.stop)

    def remote(self, argv, answer):
        from unittest import mock
        import io
        self.answer = json.dumps(answer)
        with mock.patch.object(sys, "stdout", io.StringIO()) as out:
            self.cli.remote("vm-b", argv)
        return json.loads(out.getvalue())

    def group(self):
        return {"folder": "/w", "name": "w", "kind": "repo", "archived": 0,
                "tasks": [{"ref": "W-1", "terminal": "t7"}, {"ref": "W-2", "terminal": None}]}

    def test_show(self):
        self.assertEqual(self.remote(["show", "W-1", "--json"], {"ref": "W-1", "terminal": "t7"})["terminal"], "vm-b/t7")

    def test_list_and_list_all(self):
        got = self.remote(["list", "--json"], self.group())
        self.assertEqual([t["terminal"] for t in got["tasks"]], ["vm-b/t7", None])
        got = self.remote(["list", "--all", "--json"], [self.group()])
        self.assertEqual([t["terminal"] for t in got[0]["tasks"]], ["vm-b/t7", None])
