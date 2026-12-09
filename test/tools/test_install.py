"""Install, health and rollback (tools/sync/install.py; docs/specs/sync-pipeline.md, build task 4), with
`update-shepherdr` and `shepherdr doctor` faked on a throwaway root (installworld.py): the baseline, every check
before anything moves, every outcome row, resume from each phase, the hooks check, quarantine and the rehearsal
gate. Pins on what the pipeline reads from upstream: installed.json's keys, update-shepherdr's status JSON, and the
installed shepherdr-task's own names."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)

import contextlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402
import zipfile  # noqa: E402
from unittest import mock  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_scheduler  # noqa: E402  (test/)
from installworld import World, git, store_key  # noqa: E402
from sync import channel, gate, install, public, state  # noqa: E402
from sync.state import Refused  # noqa: E402

real_probe = install.probe


class Baseline(World):
    def test_the_first_run_captures_what_is_installed(self):
        out = self.baseline(capture=True)
        self.assertTrue(out["captured"])
        b = self.st()["baseline"]
        self.assertEqual((b["sha"], b["branch"], b["version"], b["whole"]), (self.B, "main", "3.2.21", True))
        self.assertEqual(b["source"], self.p.show(os.path.realpath(self.folder)))
        # later runs prove it again, without --capture, and never rewrite it
        again = self.baseline()
        self.assertFalse(again["captured"])
        self.assertEqual(self.st()["baseline"]["captured"], b["captured"])

    def test_no_baseline_without_capture(self):
        with self.assertRaises(Refused) as e:
            self.baseline()
        self.assertEqual(e.exception.fields["outcome"], "stop")
        self.assertIsNone(self.st()["baseline"])

    def test_a_folder_that_moved_after_its_install_is_held(self):
        git(self.folder, "checkout", "-q", "--detach", self.C)       # VERSION 3.2.22, 3.2.21 installed
        with self.assertRaises(Refused) as e:
            self.baseline(capture=True)
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["kind"]), ("held", "pipeline"))
        self.assertIn("moved after its last install", e.exception.why)
        self.assertIsNone(self.st()["baseline"])

    def test_another_source_a_dirty_folder_or_a_half_install_is_held(self):
        rec_path = os.path.join(self.share, "installed.json")
        with open(rec_path) as f:
            good = json.load(f)
        for change, words in ((lambda r: r.update(source="/elsewhere"), "another folder"),
                              (lambda r: r.update(root="/elsewhere"), "another root"),
                              (lambda r: r.update(whole=False), "isn't whole")):
            rec = dict(good)
            change(rec)
            with open(rec_path, "w") as f:
                json.dump(rec, f)
            with self.assertRaises(Refused) as e:
                self.baseline(capture=True)
            self.assertIn(words, e.exception.why)
        with open(rec_path, "w") as f:
            json.dump(good, f)
        with open(os.path.join(self.folder, "service", "main.ts"), "a") as f:
            f.write("// by hand\n")
        with self.assertRaises(Refused) as e:
            self.baseline(capture=True)
        self.assertIn("uncommitted", e.exception.why)
        self.assertIsNone(self.st()["baseline"])

    def test_someone_installed_by_hand_since_the_baseline(self):
        self.baseline(capture=True)
        # the person moved the folder to C and installed it themselves: whole, but not the baseline
        git(self.folder, "checkout", "-q", "--detach", self.C)
        __import__("installworld").fake_update(self.load_cfg())
        with self.assertRaises(Refused) as e:
            self.baseline()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["kind"]), ("held", "pipeline"))
        self.assertIn("by hand", e.exception.why)
        self.assertEqual(self.st()["baseline"]["sha"], self.B)

    def test_the_persons_own_install_is_adopted_on_their_yes(self):
        """After a hold the person ran the update themselves: `baseline --adopt <sha>` takes their install as the
        baseline, when it is the SHA named, on origin/main, whole and clean, and its shepherdr-task answers."""
        self.baseline(capture=True)
        git(self.folder, "checkout", "-q", "--detach", self.C)
        __import__("installworld").fake_update(self.load_cfg())
        adopt = lambda sha: install.baseline(self.p, self.RUN, self.space, live=True, adopt=sha)
        with self.assertRaises(Refused) as e:
            adopt(self.B)
        self.assertEqual(e.exception.fields["outcome"], "stop", "not the SHA it has: nothing adopted")
        with mock.patch.object(install, "tasks_answer", return_value="it exited 1"):
            with self.assertRaises(Refused) as e:
                adopt(self.C)
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["gate"]), ("held", "baseline"))
        self.assertEqual(self.st()["baseline"]["sha"], self.B)
        rec = os.path.join(self.root, install.RECORD)
        with open(rec) as f:
            good = f.read()
        with open(rec, "w") as f:
            json.dump(dict(json.loads(good), build=self.B), f)   # the checkout moved, its install didn't
        with self.assertRaises(Refused) as e:
            adopt(self.C)
        self.assertIn("installed build", e.exception.why)
        with open(rec, "w") as f:
            f.write(good)
        out = adopt(self.C)
        self.assertTrue(out["adopted"])
        st = self.st()["baseline"]
        self.assertEqual((st["sha"], st["replaced"]), (self.C, self.B))
        self.assertEqual(self.baseline()["baseline"]["sha"], self.C, "the next run reads it as the baseline")

    def test_only_what_this_fork_built_is_adopted(self):
        self.baseline(capture=True)
        git(self.folder, "checkout", "-q", "--detach", self.C)
        git(self.folder, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "--allow-empty",
            "-m", "local")
        off = git(self.folder, "rev-parse", "HEAD")
        __import__("installworld").fake_update(self.load_cfg())
        with self.assertRaises(Refused) as e:
            install.baseline(self.p, self.RUN, self.space, live=True, adopt=off)
        self.assertIn("isn't on the fork's main", e.exception.why)
        self.assertEqual(self.st()["baseline"]["sha"], self.B)

    def test_adopt_needs_this_fetch_of_main_never_an_older_one(self):
        """The Assistant's check of #733: the fetch failed, and the FETCH_HEAD an earlier one left names a commit off
        main as main: nothing is adopted. Ancestry is read against what this fetch got."""
        self.baseline(capture=True)
        git(self.folder, "checkout", "-q", "--detach", self.C)
        git(self.folder, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "--allow-empty",
            "-m", "local")
        off = git(self.folder, "rev-parse", "HEAD")
        __import__("installworld").fake_update(self.load_cfg())
        with open(os.path.join(self.folder, ".git", "FETCH_HEAD"), "w") as f:
            f.write(f"{off}\t\tbranch 'main' of the fork\n")      # stale, and wrong
        real = install.git
        failed = lambda repo, *a, **kw: (False, "", "unable to access") if a[:1] == ("fetch",) else real(repo, *a, **kw)
        with mock.patch.object(install, "git", failed), mock.patch.object(install, "tasks_answer", return_value=None):
            with self.assertRaises(Refused) as e:
                install.baseline(self.p, self.RUN, self.space, live=True, adopt=off)
        self.assertIn("couldn't be fetched", e.exception.why)
        self.assertEqual(self.st()["baseline"]["sha"], self.B)

    def test_not_while_the_folder_may_have_moved(self):
        self.edit_phase("installing")
        with self.assertRaises(Refused) as e:
            self.baseline(capture=True)
        self.assertEqual(e.exception.fields["outcome"], "stop")

    def test_another_machine_writes_nothing(self):
        with open(self.p.config) as f:
            c = json.load(f)
        c["hostname"] = "another-machine"
        with open(self.p.config, "w") as f:
            json.dump(c, f)
        with self.assertRaises(Refused) as e:
            self.baseline(capture=True)
        self.assertNotIn("another-machine", e.exception.why)
        self.assertIsNone(self.st()["baseline"])

    def edit_phase(self, phase):
        with state.locked(self.p) as st:
            st["phase"] = phase


class BeforeAnythingMoves(World):
    """Each check that fails stops with nothing changed: the folder at the baseline, no update asked, the phase and
    the installed files as they were."""

    def setUp(self):
        super().setUp()
        self.ready_to_install()

    def refused(self, live=True, **kw):
        before = (self.st(), self.head(), self.read_hooks())
        with self.assertRaises(Refused) as e:
            self.install(live=live, **kw)
        st, head, hooks = self.st(), self.head(), self.read_hooks()
        self.assertEqual((st["phase"], st["install"], head, hooks), (before[0]["phase"], None, self.B, before[2]))
        self.assertEqual(self.asks(), [], "no update asked")
        self.assertEqual(self.holds(), [None, None], "no sync hold written")
        return e.exception

    def test_a_sync_hold_that_cant_be_written(self):
        with open(os.path.join(self.root, ".herdr"), "w") as f:     # a file where the hold's folder goes
            f.write("x\n")
        e = self.refused()
        self.assertEqual((e.fields["outcome"], e.fields["kind"], e.fields["gate"]), ("held", "install", "hold"))

    def test_the_rehearsal_gate(self):
        with state.locked(self.p) as st:
            st["rehearsals"] = []
        e = self.refused()
        self.assertEqual((e.fields["outcome"], e.fields["gate"]), ("held", "rehearsal"))
        # a rehearsal of other pipeline code doesn't count: the candidate's own tools and tools/sync
        other = self.new_candidate(pipeline=2)
        with state.locked(self.p) as st:
            state.record_rehearsal(st, other, install.pipeline_hash(self.wt, other))
        self.assertNotEqual(install.pipeline_hash(self.wt, other), install.pipeline_hash(self.wt, self.C))
        self.assertEqual(self.refused().fields["gate"], "rehearsal")

    def test_a_paused_triage_holds_an_install_that_brings_its_fix(self):
        # dmalis/shepherdr#235: Triage's record names fix PR #77; a commit between the baseline and C merged it
        with open(os.path.join(self.store, ".triage.json"), "w") as f:
            json.dump({"fixes": {"dmalis/shepherdr#5": {"pr": 77, "folder": "/x/repo"}}}, f)
        real = install.git

        def logged(repo, *args, **kw):
            if args[:1] == ("log",):
                return True, "Fix the quote (#77)\nMerge pull request #12 from x/y", ""
            return real(repo, *args, **kw)
        asked = []
        with mock.patch.object(install, "git", logged), \
                mock.patch.object(install, "probe", lambda s, what, *a: asked.append((what, a)) or {"paused": {"/x/repo": True}}
                                  if what == "triage" else real_probe(s, what, *a)):
            e = self.refused()
        self.assertEqual((e.fields["gate"], e.fields["blocker"], e.fields["prs"]), ("triage", "triage-paused", [77]))
        self.assertEqual(asked, [("triage", ("/x/repo",))])
        # resumed, it installs; the pause unreadable, it holds
        with mock.patch.object(install, "git", logged), \
                mock.patch.object(install, "probe", lambda s, what, *a: None if what == "triage" else real_probe(s, what, *a)):
            self.assertEqual(self.refused().fields["gate"], "triage")
        with mock.patch.object(install, "git", logged), \
                mock.patch.object(install, "probe", lambda s, what, *a: {"paused": {"/x/repo": False}} if what == "triage" else real_probe(s, what, *a)):
            self.set(plan=["ok"])
            self.assertEqual(self.install()["update"], "ok")

    def test_the_triage_probe_runs_on_the_installed_herdr_task(self):
        # the names the probe relies on (triage.schedule_of, paused, plugin_off, PLUGIN), on this checkout's shepherdr-task
        class S:
            tasks_bin = os.path.join(ROOT, "mods", "tasks", "bin")
        gone = os.path.join(self.tmp, "no-such-repo")
        self.assertEqual(install.probe(S(), "triage", gone), {"paused": {gone: None}}, "its schedule can't be read: unknown")
        # a repo whose task list has a Triage schedule: paused or not, read from it
        repo = os.path.join(self.tmp, "a-repo")
        os.makedirs(repo)
        git(repo, "init", "-q")
        env = {"SHEPHERDR_TASK_STORE": os.path.join(self.tmp, "probe-store")}
        with mock.patch.dict(os.environ, env):
            where = ("import sys; sys.path.insert(0, sys.argv[1]); from shepherdr_task import store; "
                     "print(store.store_path(store.locate(sys.argv[2])['folder'])[1])")
            p = subprocess.run([sys.executable, "-c", where, S.tasks_bin, repo], capture_output=True, text=True,
                               check=True).stdout.strip()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            for paused, want in ((True, True), (False, False)):
                with open(p, "w") as f:
                    json.dump({"tasks": [], "automations": [{"triage": {}, "paused": paused}]}, f)
                self.assertEqual(install.probe(S(), "triage", repo), {"paused": {repo: want}})

    def test_triage_s_record_unreadable_holds_and_a_fix_not_in_the_range_doesnt(self):
        with open(os.path.join(self.store, ".triage.json"), "w") as f:
            f.write("{not json")
        self.assertEqual(self.refused().fields["blocker"], "triage-paused")
        with open(os.path.join(self.store, ".triage.json"), "w") as f:
            json.dump({"fixes": {"dmalis/shepherdr#5": {"pr": 77, "folder": "/x/repo"}}}, f)
        with mock.patch.object(install, "probe", lambda s, what, *a: self.fail("no Triage fix here: nothing asked")
                               if what == "triage" else real_probe(s, what, *a)):
            self.set(plan=["ok"])
            self.assertEqual(self.install()["update"], "ok")

    def test_a_quarantined_candidate(self):
        with state.locked(self.p) as st:
            state.quarantine(st, self.C, "health (doctor)")
        e = self.refused()
        self.assertEqual(e.fields["gate"], "quarantine")
        self.assertIn("health (doctor)", e.why)

    def test_no_trial_on_the_candidates_tree(self):
        with state.locked(self.p) as st:
            st["trials"] = [{"sha": self.C, "tree": "f" * 40}]
        self.assertEqual(self.refused().fields["gate"], "trial")

    def test_the_trials_tree_counts_for_a_merge_commit_with_the_same_tree(self):
        # the trial ran on the sync PR's head; the merge commit has the same tree
        with state.locked(self.p) as st:
            st["trials"] = [{"sha": "e" * 40, "tree": git(self.wt, "rev-parse", f"{self.C}^{{tree}}")}]
        self.set(plan=["ok"])
        self.assertEqual(self.install()["update"], "ok")

    def test_the_release_must_be_an_ancestor(self):
        with state.locked(self.p) as st:
            st["release"] = {"tag": "v9.9.9", "sha": "d" * 40}
        e = self.refused()
        self.assertEqual(e.fields["gate"], "ancestry")
        self.assertEqual(e.why, f"{'d' * 40} is not an ancestor of {self.C}")

    def test_mains_checks_must_have_passed(self):
        with state.locked(self.p) as st:
            st["checks"] = []
        with mock.patch.object(gate, "main_checks", return_value=("wait", {"fork-check": "running"})) as mc:
            e = self.refused()
        self.assertEqual(e.fields["outcome"], "wait")
        self.assertEqual(mc.call_args[0][2:4], (self.C, self.B), "the push is what its first parent didn't have")
        with mock.patch.object(gate, "main_checks", side_effect=Refused("x", outcome="held", kind="gate")):
            self.assertEqual(self.refused().fields["kind"], "gate")

    def test_a_hook_the_update_would_add_holds(self):
        c2 = self.new_candidate(hook_script="session-note-2.sh")
        self.ready_to_install(c2)
        e = self.refused(sha=c2)
        self.assertEqual((e.fields["outcome"], e.fields["kind"]), ("held", "hooks"))
        self.assertEqual(sorted(e.fields["files"]), sorted(install.HOOK_FILES))
        self.assertNotIn("~/", e.why)

    def test_the_installed_task_cli_is_its_builds(self):
        """A rollback across the rename leaves the newer name's files beside the older ones in use: the installed
        build's tree says which the copy runs; without a readable build, the folders' guess (names.py)."""
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        git(repo, "init", "-q")
        git(repo, "config", "user.email", "t@example.invalid")
        git(repo, "config", "user.name", "t")
        builds = {}
        for n in (install.names.OLD, install.names.NEW):
            for m in (install.names.OLD, install.names.NEW):
                shutil.rmtree(os.path.join(repo, "mods", "tasks", "bin", f"{m}_task"), ignore_errors=True)
            os.makedirs(os.path.join(repo, "mods", "tasks", "bin", f"{n}_task"))
            with open(os.path.join(repo, "mods", "tasks", "bin", f"{n}_task", "__init__.py"), "w") as f:
                f.write("\n")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", n)
            builds[n] = git(repo, "rev-parse", "HEAD")
        share = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, share, ignore_errors=True)
        tasks_bin = os.path.join(share, "bin")
        for n in (install.names.OLD, install.names.NEW):   # both left there
            os.makedirs(os.path.join(tasks_bin, f"{n}_task"))
            open(os.path.join(tasks_bin, f"{n}-task"), "w").close()
        record = os.path.join(share, "installed.json")
        s = mock.Mock(record=record, folder=repo, tasks_bin=tasks_bin)
        for n in (install.names.OLD, install.names.NEW):
            with open(record, "w") as f:
                json.dump({"build": builds[n]}, f)
            self.assertEqual(install.installed_names(s), (os.path.join(tasks_bin, f"{n}-task"), f"{n}_task"), n)
        os.remove(record)
        self.assertEqual(install.installed_names(s)[1], "shepherdr_task", "no build: the folders' guess")

    def test_a_missing_hook_file_the_update_would_create_holds(self):
        os.remove(os.path.join(self.root, ".codex", "hooks.json"))
        e = self.refused()
        self.assertEqual((e.fields["kind"], e.fields["files"]), ("hooks", [".codex/hooks.json"]))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".codex", "hooks.json")), "read only")

    def test_no_cli_folder_no_hook_file_needed(self):
        # Codex isn't installed here: its file isn't created, so nothing would be written
        shutil.rmtree(os.path.join(self.root, ".codex"))
        self.set(plan=["ok"])
        self.assertEqual(self.install()["update"], "ok")

    def test_an_older_tree_s_patch_list_still_counts(self):
        # a commit from before the list became one file per patch: its fork/patches.json names the hold patch
        c2 = self.new_candidate(patches="legacy")
        self.ready_to_install(c2)
        self.set(plan=["ok"])
        self.assertEqual(self.install(sha=c2)["update"], "ok")

    def test_a_patch_list_laid_out_wrong_holds(self):
        # the old fork/patches.json kept beside docs/specs/patches/ by a rebase: held, though both name the hold patch
        c2 = self.new_candidate(patches="mixed")
        self.ready_to_install(c2)
        e = self.refused(sha=c2)
        self.assertEqual((e.fields["outcome"], e.fields["gate"]), ("held", "hold-patch"))
        self.assertIn("laid out wrong: fork/patches.json is the old list", e.why)

    def test_the_hold_patch_must_be_carried(self):
        c2 = self.new_candidate(patches=False)
        self.ready_to_install(c2)
        self.assertEqual(self.refused(sha=c2).fields["gate"], "hold-patch")

    def test_the_installed_cli(self):
        link = os.path.join(self.root, ".local", "bin", "shepherdr")
        os.remove(link)
        elsewhere = os.path.join(self.tmp, "other-shepherdr")
        with open(elsewhere, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(elsewhere, 0o755)
        os.symlink(elsewhere, link)
        self.assertEqual(self.refused().fields["gate"], "cli")
        self.assertEqual(self.refused(live=False).fields["gate"], "cli")

    def test_the_guards_shepherdr_is_skipped_as_the_runner_skips_it(self):
        # the guard's shepherdr is first on the run's PATH; clean_env takes its folder out
        self.assertEqual(install.installed_cli(install.site(self.p, True)),
                         os.path.realpath(os.path.join(self.share, "bin", "shepherdr")))

    def test_the_recorded_source(self):
        rec_path = os.path.join(self.share, "installed.json")
        with open(rec_path) as f:
            rec = json.load(f)
        rec["source"] = os.path.join(self.tmp, "another-checkout")
        with open(rec_path, "w") as f:
            json.dump(rec, f)
        self.assertEqual(self.refused().fields["gate"], "source")

    def test_a_dirty_folder_or_one_off_the_baseline(self):
        with open(os.path.join(self.folder, "install.sh"), "a") as f:
            f.write("# by hand\n")
        self.assertIn("uncommitted", self.refused().why)
        git(self.folder, "checkout", "-q", "--", "install.sh")
        git(self.folder, "checkout", "-q", "--detach", self.C)
        with self.assertRaises(Refused) as e:
            self.install()
        self.assertEqual(e.exception.fields["gate"], "folder")
        self.assertEqual(self.asks(), [])

    def test_no_update_permission_or_another_terminal(self):
        self.set(autos={"7": {"may_update": False}})
        e = self.refused()
        self.assertEqual((e.fields["outcome"], e.fields["kind"]), ("held", "permission"))
        self.set(autos={"7": {"may_update": True}})
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "OTHER-2"}):
            self.assertEqual(self.refused().fields["kind"], "permission")

    def test_the_terminal_check_uses_the_tasks_store_key(self):
        # shepherdr-task puts the store key, `<folder slug>#<id>`, in a task's terminal and `show --json` gives it as `key`
        # (self_update.py compares the same two); the short key alone never matches it (issue #24)
        long_key = store_key(self.RUN)
        self.assertEqual(install.task_json(self.RUN, self.space)["key"], long_key)
        self.assertIsNone(install.may_ask(self.RUN, self.space, {"SHEPHERDR_BROWSER_TASK": long_key}))
        why = install.may_ask(self.RUN, self.space, {"SHEPHERDR_BROWSER_TASK": self.RUN})
        self.assertIn("own terminal", why)
        self.assertIsNotNone(install.may_ask(self.RUN, self.space, {}))
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": self.RUN}):
            e = self.refused()
        self.assertEqual((e.fields["outcome"], e.fields["gate"]), ("held", "permission"))
        self.assertEqual(self.asks(), [], "a refused terminal asks nothing")
        self.assertEqual(self.head(), self.B, "nothing moved")

    def test_a_task_without_a_key_is_refused(self):
        for key in (None, ""):
            with self.subTest(key=key):
                self.set(tasks={self.RUN: {"state": "running", "automation": 7, "key": key}})
                why = install.may_ask(self.RUN, self.space, {"SHEPHERDR_BROWSER_TASK": store_key(self.RUN)})
                self.assertIn("key can't be read", why)
                self.assertEqual(self.refused().fields["gate"], "permission")
        self.set(tasks={})
        self.assertIn("can't be read", install.may_ask(self.RUN, self.space, {"SHEPHERDR_BROWSER_TASK": self.RUN}))
        self.assertEqual(self.asks(), [])

    def test_a_scratch_root_never_asks_herdr_task(self):
        # its runner would update this home's Shepherdr: without its own updater, a scratch root stops
        with mock.patch.dict(os.environ):
            del os.environ["FORK_SYNC_SCRATCH_UPDATER"]
            e = self.refused(live=False)
        self.assertEqual((e.fields["outcome"], e.fields["gate"]), ("held", "updater"))
        self.assertEqual(self.calls("shepherdr-task"), [], "shepherdr-task isn't called at all")

    def test_the_assistants_must_be_readable(self):
        self.set(assistants="not a list")
        self.assertEqual(self.refused().fields["gate"], "assistants")

    def test_the_phase_and_the_candidate(self):
        with self.assertRaises(Refused):
            self.install(sha=self.B)
        with state.locked(self.p) as st:
            st["phase"] = "selected"
        e = self.refused()
        self.assertEqual(e.fields["outcome"], "stop")

    def test_another_runs_lease(self):
        with self.assertRaises(Refused):
            install.install(self.p, "OTHER-2", self.space, self.wt, self.C)
        self.assertEqual(self.asks(), [])


class Outcomes(World):
    """Each outcome row, from install to the last word."""

    def setUp(self):
        super().setUp()
        self.ready_to_install()

    def test_installed(self):
        self.set(plan=["ok"])
        out = self.install()
        self.assertEqual(out["update"], "ok")
        st = self.st()
        self.assertEqual((st["phase"], self.head()), ("installed", self.C))
        self.assertEqual(st["install"]["before"]["assistants"], ["sp1/assistant"], "this machine's Assistants, by space and role")
        self.assertEqual(len(self.asks()), 1)
        out = self.health()
        self.assertEqual((out["outcome"], out["version"], out["tag"]), ("installed", "3.2.22", "ours-3.2.22-1"))
        self.assertEqual([x["line"] for x in out["lines"]],
                         ["hooks", "record", "files", "web", "tasks", "assistants", "scheduler", "doctor"])
        st = self.st()
        self.assertEqual(st["phase"], "healthy")
        self.assertEqual((st["baseline"]["sha"], st["baseline"]["version"]), (self.C, "3.2.22"))
        self.assertEqual(st["installs"][-1]["sha"], self.C)
        self.assertEqual(git(self.origin, "rev-parse", "refs/tags/ours-3.2.22-1"), self.C)
        doctor = self.calls("doctor")
        self.assertEqual(len(doctor), 1)
        self.assertIsNone(doctor[0][2], "doctor runs without the hold variable")
        # the run ends: finish says installed and lets go of the lease
        self.assertEqual(self.finish(says="3.2.22 with our patches")["outcome"], "installed")
        self.assertIsNone(self.st()["lease"])

    def test_a_healthy_install_ends_the_held_records_it_carries(self):
        """A held record whose release the healthy install carries is over (no 24-hour question about it later);
        one for a release it doesn't carry stays."""
        later = self.new_candidate("3.2.23")
        with state.locked(self.p) as st:
            state.hold(st, "v3.2.21", self.B, "trial", "trial", "the trial failed")
            state.hold(st, "v3.2.23", later, "draft", "7", "a patch waits", branch="sync/v3.2.23", head=later)
        self.set(plan=["ok"])
        self.install()
        out = self.health()
        self.assertEqual((out["outcome"], out["held_over"]), ("installed", ["trial"]))
        self.assertEqual([h["blocker"] for h in self.st()["held"]], ["7"])

    def test_the_runs_sync_hold(self):
        """The hold patch's other half (dmalis/shepherdr#19): the run's hold is in both files before the folder
        moves, for the install and again for the rollback; the update, and only it, carries the hold variable;
        doctor runs without it (and alone lets go: a fake here, the real one in test_hold_patch.py)."""
        self.set(plan=["failed", "ok"])
        real, seen = install.checkout, []

        def checkout(s, sha):
            seen.append((sha, self.holds()))
            return real(s, sha)
        line = install.HOLD_LINE + "\n"
        with mock.patch.object(install, "checkout", checkout):
            with self.assertRaises(Refused):
                self.install()
            with self.assertRaises(Refused):
                self.health()
            self.assertEqual(self.holds(), [line, line], "a failed health keeps it")
            for p in (os.path.join(self.root, ".herdr", "sync-hold"),
                      os.path.join(self.root, ".local", "state", "shepherdr", "sync-hold")):
                os.remove(p)                                        # gone meanwhile: the rollback holds again
            self.assertEqual(self.rollback()["outcome"], "rolled-back")
        self.assertEqual(seen, [(self.C, [line, line]), (self.B, [line, line])])
        asked = [(a["var"], a["holds"], a["head"]) for a in self.load_cfg()["asked_with"]]
        self.assertEqual(asked, [("1", [line, line], self.C), ("1", [line, line], self.B)])
        self.assertEqual(self.load_cfg().get("status_with_var", 0), 0, "status reads don't carry it")
        self.assertNotIn(install.HOLD_VAR, os.environ, "set on the ask's own environment only")
        self.assertEqual([c[2] for c in self.calls("doctor")], [None])

    def test_a_rollback_across_the_archive_folds_it_under_the_fence_before_the_tag_changes(self):
        """Layer 5b's wiring: going back to a tag whose reader knows no archive (both toy tags here), the rollback
        fences, stops every writer, folds the store (staged, counted, journalled) before its checkout, and lifts the
        fence only once the update to the baseline is done, before health starts the owner."""
        store, owner = install.tasks_module("store"), install.tasks_module("owner")
        settings = os.path.join(self.tmp, "settings.json")
        with open(settings, "w") as f:
            json.dump({"everywhere": {}}, f)   # the archive is on by default
        for p in (mock.patch.object(store, "STORE", self.store), mock.patch.object(store, "ARCHIVE_READY", True),
                  mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": settings, "SHEPHERDR_TASK_SYNC_TOP": self.tmp})):
            p.start()
            self.addCleanup(p.stop)
        folder = os.path.join(self.tmp, "shop")
        os.makedirs(folder)
        with store.Store(store.locate(folder)) as s:
            s.data["tasks"] = [{"id": n, "title": f"Run {n}", "state": "done", "done_at": 1, "archived": 1, "merged": True}
                               for n in (1, 2, 3)] + [{"id": 4, "title": "Open", "state": "todo"}]
            s.data["next"] = 5
        with store.Store(store.locate(folder)) as s:
            s.data["touched"] = 1
        path = next(p for p in store.list_paths() if store.is_task_list(store.read_list(p)))
        self.assertTrue(store.read_list(path).get("archive"), "the store holds an archive")
        seen = []
        real = install.checkout

        def checkout(s, sha):
            seen.append(("checkout", sha == self.B, bool(owner.fenced()), "archive" in store.read_list(path)))
            return real(s, sha)
        self.set(plan=["failed", "ok"])
        with mock.patch.object(install, "checkout", checkout), \
                mock.patch.object(install, "stop_writers", lambda s: seen.append(("stopped", bool(owner.fenced())))), \
                mock.patch.object(install, "ensure_owner", lambda s: seen.append(("ensure", bool(owner.fenced())))):
            with self.assertRaises(Refused):
                self.install()
            with self.assertRaises(Refused):
                self.health()
            seen.clear()
            out = self.rollback()
        self.assertEqual(out["outcome"], "rolled-back")
        self.assertEqual(seen[:2], [("stopped", True), ("checkout", True, True, False)])
        self.assertEqual(seen[2], ("ensure", False), "the fence lifted before health starts the owner")
        d = store.read_list(path)
        self.assertNotIn("archive", d)
        self.assertEqual(sorted(t["id"] for t in d["tasks"]), [1, 2, 3, 4], "the baseline's reader reads every task")
        self.assertEqual(self.st()["rollback"]["down"], {"lists": 1, "tasks": 4})
        self.assertIsNone(owner.fenced())

    def test_a_scratch_roots_rollback_never_touches_the_runners_store(self):
        """The review's blocker: a rehearsal's rollback (a scratch root, the real HOME kept) folded the store the
        runner's environment names, not its own. A rollback that isn't the live install's runs no down step."""
        store, owner = install.tasks_module("store"), install.tasks_module("owner")
        settings = os.path.join(self.tmp, "settings.json")
        with open(settings, "w") as f:
            json.dump({"everywhere": {}}, f)   # the archive is on by default
        for p in (mock.patch.object(store, "STORE", self.store), mock.patch.object(store, "ARCHIVE_READY", True),
                  mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": settings, "SHEPHERDR_TASK_SYNC_TOP": self.tmp})):
            p.start()
            self.addCleanup(p.stop)
        folder = os.path.join(self.tmp, "shop")
        os.makedirs(folder)
        with store.Store(store.locate(folder)) as s:
            s.data["tasks"] = [{"id": 1, "title": "Run 1", "state": "done", "done_at": 1, "archived": 1, "merged": True}]
            s.data["next"] = 2
        with store.Store(store.locate(folder)) as s:
            s.data["touched"] = 1
        before = {n: open(os.path.join(self.store, n), "rb").read() for n in sorted(os.listdir(self.store))
                  if os.path.isfile(os.path.join(self.store, n)) and not n.endswith(".lock")}
        self.assertTrue(any(b"archive" in b for b in before.values()), "the runner's store holds an archive")
        self.set(plan=["failed", "ok"])
        with mock.patch.object(install, "stop_writers", side_effect=AssertionError("stopped the runner's writers")):
            with self.assertRaises(Refused):
                self.install(live=False)
            with self.assertRaises(Refused):
                self.health(live=False)
            self.rollback(live=False)
        after = {n: open(os.path.join(self.store, n), "rb").read() for n in before}
        self.assertEqual(after, before, "byte for byte")
        self.assertIsNone(owner.fenced())
        self.assertNotIn("down", self.st().get("rollback") or {})

    def test_the_tag_counts_on(self):
        subprocess.run(["git", "-C", self.origin, "tag", "ours-3.2.22-1", self.B], check=True)
        self.set(plan=["ok"])
        self.install()
        self.assertEqual(self.health()["tag"], "ours-3.2.22-2")

    def test_rolled_back_after_a_failed_update(self):
        self.set(plan=["failed", "ok"])
        with self.assertRaises(Refused) as e:
            self.install()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["next"]), ("failed", "health"))
        self.assertEqual(self.st()["phase"], "installed")
        with self.assertRaises(Refused) as e:
            self.health()
        self.assertEqual(e.exception.fields["outcome"], "rollback")
        self.assertEqual(self.calls("doctor"), [], "doctor never runs on an install another line failed")
        out = self.rollback()
        self.assertEqual(out["outcome"], "rolled-back")
        st = self.st()
        self.assertEqual((st["phase"], self.head(), st["baseline"]["sha"]), ("rolled-back", self.B, self.B))
        self.assertEqual(state.quarantined(st, self.C)["step"], "the update")
        self.assertEqual(len(self.asks()), 2, "a second update, from the same run")
        self.assertEqual(self.installed()["version"], "3.2.21")
        self.assertEqual(public.problems(out["report"]), [], out["report"])
        self.assertIn("3.2.22", out["report"])
        fin = self.finish()
        self.assertEqual(fin["outcome"], "rolled-back")
        self.assertIn("failed at the update", fin["told"])
        self.assertIsNone(self.st()["lease"])

    def restarting(self, up_at):
        """Health on a fake clock and sleep, the service's page not there until `up_at` seconds (None: never) and then
        served; a str `page` is a wrong answer. -> (the clock, the sleep that moves it, the calls the page saw)."""
        t, seen, up = [0.0], [], [up_at]

        def sleep(d):
            t[0] += d

        def page(site, timeout=5, **kw):
            seen.append(t[0])
            if isinstance(up[0], str):
                return up[0]
            return None if up[0] is not None and t[0] >= up[0] else install.Pending("the service didn't come up")
        for patch in (mock.patch.object(install, "clock", lambda: t[0]), mock.patch.object(install, "service_page", page),
                      mock.patch.dict(os.environ, {"FORK_SYNC_HEALTH_WAIT_S": "30"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.up = up
        return t, sleep, seen

    def test_a_slow_restart_passes_the_install(self):
        """#774 gap 3 and #782: the service is still restarting for six seconds after the update; health asks again
        and passes, with no rollback."""
        self.set(plan=["ok"])
        self.install()
        t, sleep, seen = self.restarting(6)
        out = self.health(sleep=sleep)
        self.assertEqual(out["outcome"], "installed", out)
        self.assertGreater(len(seen), 1)
        self.assertLess(t[0], 10, "no longer than it had to")
        self.assertEqual(self.st()["phase"], "healthy")

    def test_the_web_checks_discovery_is_given_only_the_time_left(self):
        """Review round 2: the installed shepherdr-task's discovery of the service (a subprocess, up to 60 s on its own)
        is cut to what is left of the check's wait, as each request after it is."""
        asked = []

        def probe(site, what, *args, timeout=60):
            asked.append(timeout)
        real = self.page.temp_original      # the world fakes the page; this is the function itself
        site = mock.Mock(home="scratch")
        with mock.patch.object(install, "probe", probe):
            real(site, deadline=install.clock() + 7)
            real(site)
        self.assertLessEqual(asked[0], 7)
        self.assertEqual(asked[1], 60)
        with mock.patch.object(install, "probe", side_effect=AssertionError("asked past the deadline")):
            self.assertIsInstance(real(site, deadline=install.clock() - 1), install.Pending)

    def service_folder(self, sid="first"):
        d = tempfile.mkdtemp(prefix="svc-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "service.json"), "w") as f:
            json.dump({"port": 1, "id": sid}, f)
        with open(os.path.join(d, "token"), "w") as f:
            f.write("t\n")
        return d

    def test_a_service_with_the_updates_word_still_runs_the_old_code(self):
        """Service restarts itself: the update leaves the running service word (restart-when-free) instead of
        restarting it; until it has started again on the new code, the web check waits (Pending), never passing on the
        old code, and asks nothing of it."""
        real, d = self.page.temp_original, self.service_folder()
        with open(os.path.join(d, "restart-when-free"), "w") as f:
            f.write("1\n")
        site = mock.Mock(home="scratch")
        with mock.patch.object(install, "probe", lambda *a, **k: {"dir": d}), \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("asked the old service")):
            got = real(site)
        self.assertIsInstance(got, install.Pending)
        self.assertIn("hasn't started again on the new install", str(got))

    def test_a_service_that_starts_again_between_the_read_and_the_ask_is_pending(self):
        """It reads service.json (the old start's id), the service starts again on the new code, and its health
        answers the new id: that is the new start, not another app on the port."""
        real, d = self.page.temp_original, self.service_folder("old")

        class Answer(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=None):
            with open(os.path.join(d, "service.json"), "w") as f:
                json.dump({"port": 1, "id": "new"}, f)
            return Answer(json.dumps({"id": "new"}).encode())
        site = mock.Mock(home="scratch")
        with mock.patch.object(install, "probe", lambda *a, **k: {"dir": d}), mock.patch("urllib.request.urlopen", urlopen):
            got = real(site)
        self.assertIsInstance(got, install.Pending)
        self.assertIn("started again meanwhile", str(got))
        # the same id in the file after a wrong answer: another app holds the port, a failure at once
        with open(os.path.join(d, "service.json"), "w") as f:
            json.dump({"port": 1, "id": "ours"}, f)
        with mock.patch.object(install, "probe", lambda *a, **k: {"dir": d}), \
                mock.patch("urllib.request.urlopen", lambda req, timeout=None: Answer(b'{"id": "theirs"}')):
            got = real(site)
        self.assertNotIsInstance(got, install.Pending)
        self.assertIn("another app answers", got)

    def test_a_service_that_never_comes_up_fails_at_its_deadline_and_rolls_back(self):
        self.set(plan=["ok", "ok"])
        self.install()
        t, sleep, seen = self.restarting(None)
        with self.assertRaises(Refused) as e:
            self.health(sleep=sleep)
        self.assertEqual(e.exception.fields["outcome"], "rollback")
        self.assertRegex(e.exception.why, r"^health failed at web: the service didn't come up.*, after 30 s \(\d+ tries\)$")
        self.assertGreaterEqual(t[0], 30)
        self.assertLess(t[0], 33, "never past the deadline")
        self.assertEqual(self.calls("doctor"), [], "doctor never runs on an install another line failed")
        self.up[0] = 0      # the baseline's service is up again
        self.assertEqual(self.rollback(sleep=sleep)["outcome"], "rolled-back")

    def test_a_task_cli_that_answers_late_passes_and_doctor_is_asked_once(self):
        """The tasks line is asked again until its deadline (it answered nothing in the first seconds); doctor is one
        try (#846's design round): a doctor that fails fails the install at once, readiness is the web line's."""
        self.set(plan=["ok", "ok"])
        self.install()
        t, sleep, seen = self.restarting(0)
        late = lambda s, timeout=30: None if t[0] >= 4 else "the installed shepherdr-task didn't answer"
        with mock.patch.object(install, "tasks_answer", late):
            out = self.health(sleep=sleep)
        self.assertEqual(out["outcome"], "installed", out)
        self.assertGreaterEqual(t[0], 4)

    def test_doctor_failing_is_one_try_and_fails_at_once(self):
        self.set(plan=["ok", "ok"])
        self.install()
        t, sleep, seen = self.restarting(0)
        asked = []
        with mock.patch.object(install, "doctor", lambda s: asked.append(t[0]) or "shepherdr doctor didn't pass"):
            with self.assertRaises(Refused) as e:
                self.health(sleep=sleep)
        self.assertEqual((e.exception.fields["outcome"], len(asked)), ("rollback", 1), e.exception.fields)
        self.assertIn("health failed at doctor: shepherdr doctor didn't pass", e.exception.why)
        self.assertEqual(t[0], 0, "nothing waited")

    def test_a_real_failure_rolls_back_without_waiting(self):
        """Another app on the port is no restart: the web line fails at once, nothing waits."""
        self.set(plan=["ok", "ok"])
        self.install()
        t, sleep, seen = self.restarting("another app answers on port 1")
        with self.assertRaises(Refused) as e:
            self.health(sleep=sleep)
        self.assertEqual((e.exception.fields["outcome"], t[0], len(seen)), ("rollback", 0, 1), e.exception.fields)
        self.assertIn("another app answers on port 1", e.exception.why)

    def test_a_rollback_names_the_task_on_stable_too(self):
        """Layer 4a: the rollback records the merged tasks' titles for Stable as for a channel, and its words (the
        report and the hand-in) name the tasks, not a commit; a title that isn't public falls back to the commit."""
        self.set(plan=["failed", "ok"])
        with self.assertRaises(Refused):
            self.install()
        with self.assertRaises(Refused):
            self.health()
        out = self.rollback()
        self.assertEqual(self.st()["rollback"]["titles"], {"from": "3.2.22", "back": "3.2.21"})
        self.assertIn("“3.2.22”", out["report"])
        fin = self.finish()
        self.assertEqual(fin["told"], "Rolled back: the install of “3.2.22” failed at the update; back on “3.2.21”.")

    def test_a_title_that_isnt_public_is_never_told(self):
        """The title is a commit's subject: one that carries a home path is dropped, and the words name the commit."""
        from sync import channel as channel_mod
        s = install.site(self.p, False)
        git(self.folder, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "--allow-empty",
            "-m", "Fix /home/someone/private/x (#5)")
        tip = git(self.folder, "rev-parse", "HEAD")
        self.assertIsNone(channel_mod.title(s, tip))

    SECRET = "s3cret-api-key"

    def mcp_rollback(self, codex_list):
        """A rollback across the rename with three registrations the move changed: Claude Code's user fb (still as it
        was), its local fb in /p/one (gone), and Codex's fb (now different, or `codex_list` fails). Each holds a key
        as an argument. -> (result, the agent CLI calls, what was printed)."""
        self.set(plan=["failed", "ok"])
        with self.assertRaises(Refused):
            self.install()
        with self.assertRaises(Refused):
            self.health()
        old, new = install.names.OLD + "-mcp", install.names.NEW + "-mcp"
        user = {"command": old, "args": ["--api-key", self.SECRET]}
        with open(os.path.join(self.root, ".claude.json"), "w") as f:
            json.dump({"mcpServers": {"fb": user}, "projects": {"/p/one": {"mcpServers": {}}}}, f)
        codex_before = {"name": "fb", "transport": {"type": "stdio", "command": old, "args": ["--api-key", self.SECRET]}}
        add = lambda cmd, server: ["claude", "mcp", "add-json", "fb", json.dumps(server), "-s", cmd]
        rows = [{"agent": "claude", "scope": "user", "project": None, "name": "fb", "changed": True, "server": user,
                 "put_back": add("user", user), "put_new": add("user", dict(user, command=new))},
                {"agent": "claude", "scope": "local", "project": "/p/one", "name": "fb", "changed": True,
                 "server": user, "put_back": add("local", user), "put_new": add("local", dict(user, command=new))},
                {"agent": "codex", "name": "fb", "changed": True, "server": codex_before,
                 "put_back": ["codex", "mcp", "add", "fb", "--", old, "--api-key", self.SECRET],
                 "put_new": ["codex", "mcp", "add", "fb", "--", new, "--api-key", self.SECRET]}]
        ran = []
        real = install.run

        def run(argv, **kw):
            if argv[0] in ("claude", "codex"):
                ran.append(argv)
                return codex_list if argv == ["codex", "mcp", "list", "--json"] else (0, "", "")
            return real(argv, **kw)
        printed = io.StringIO()
        with mock.patch.object(install, "crossed_rename", return_value=True), \
                mock.patch.object(install, "kept_registrations", return_value=rows), \
                mock.patch.object(install, "restore_labels", return_value=(True, None)), \
                mock.patch.object(install, "run", run), \
                contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            out = self.rollback()
        # what tools/pipeline prints for it (main): one JSON line of the result
        printed.write(json.dumps({"ok": True, "step": "rollback", **out}))
        return out, ran, printed.getvalue()

    def test_a_rollback_across_the_rename_changes_no_registration_and_names_their_states(self):
        """The Assistant's call on #733: back on a build from before the rename, the MCP registrations the move
        changed stay as they are. Health's `mcp` line and the result name each by agent, scope and name, with its
        state and guidance (never a removal); no command, argument or value goes in the result, the state or what
        is printed. The full before and after go in one owner-only file in the sync's state folder."""
        new = install.names.NEW + "-mcp"
        changed = {"name": "fb", "transport": {"type": "stdio", "command": new, "args": ["--api-key", self.SECRET]}}
        out, ran, printed = self.mcp_rollback((0, json.dumps([changed]), ""))
        self.assertEqual(out["outcome"], "rolled-back")
        self.assertEqual(ran, [["codex", "mcp", "list", "--json"]], "only Codex's own list is read: nothing changes")
        self.assertEqual(out["mcp"], [
            {"agent": "claude", "scope": "user", "name": "fb", "state": "present", "what": "nothing to do"},
            {"agent": "claude", "scope": "local", "name": "fb", "state": "missing", "what": "add it back from the backup"},
            {"agent": "codex", "scope": "user", "name": "fb", "state": "unsure", "what": "compare with the backup"}])
        line = out["lines"][-1]
        self.assertEqual((out["lines"][-2]["line"], line["line"], line["ok"]), ("labels", "mcp", True))
        for words in ("Claude Code's fb (user): present, nothing to do",
                      "Claude Code's fb (local): missing, add it back from the backup",
                      "Codex's fb (user): unsure, compare with the backup", out["mcp_file"]):
            self.assertIn(words, line["why"])
        self.assertNotIn("remove", json.dumps(out))
        with open(self.p.state) as f:
            state_text = f.read()
        for where, text in (("the result", json.dumps(out)), ("the state", state_text), ("what was printed", printed)):
            self.assertNotIn(self.SECRET, text, where)
            self.assertNotIn("--api-key", text, where)
        self.assertEqual(self.st()["rollback"]["mcp"], out["mcp"])
        self.assertTrue(out["mcp_file"].startswith("~/"), "no home path")
        path = os.path.join(self.root, out["mcp_file"][2:])
        self.assertEqual(os.path.dirname(path), self.p.dir)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with open(path) as f:
            kept = json.load(f)
        self.assertEqual([(k["agent"], k["scope"], k["project"], k["state"]) for k in kept],
                         [("claude", "user", None, "present"), ("claude", "local", "/p/one", "missing"),
                          ("codex", None, None, "unsure")])
        self.assertIn(self.SECRET, json.dumps(kept), "the full before and after are in the owner-only file")

    def test_a_registration_whose_list_cant_be_read_is_unsure(self):
        out, _, printed = self.mcp_rollback((1, "", "codex: not signed in"))
        self.assertEqual([e["state"] for e in out["mcp"]], ["present", "missing", "unsure"])
        self.assertNotIn(self.SECRET, printed)

    def test_a_registration_present_as_before_needs_nothing(self):
        old = install.names.OLD + "-mcp"
        same = {"name": "fb", "transport": {"type": "stdio", "command": old, "args": ["--api-key", self.SECRET]},
                "enabled": True}
        out, _, _ = self.mcp_rollback((0, json.dumps([same]), ""))
        self.assertEqual(out["mcp"][2]["state"], "present")
        self.assertEqual(out["mcp"][2]["what"], "nothing to do")

    def test_a_registration_turned_off_since_is_unsure_and_the_backup_keeps_what_was_seen(self):
        """#739, item 1: the same command, arguments and environment, but the server disabled, isn't as it was; the
        owner-only file's `after` is the entry the agent's list shows now, never the add the move planned."""
        old = install.names.OLD + "-mcp"
        off = {"name": "fb", "transport": {"type": "stdio", "command": old, "args": ["--api-key", self.SECRET]},
               "enabled": False}
        out, _, _ = self.mcp_rollback((0, json.dumps([off]), ""))
        self.assertEqual((out["mcp"][2]["state"], out["mcp"][2]["what"]), ("unsure", "compare with the backup"))
        with open(os.path.join(self.root, out["mcp_file"][2:])) as f:
            kept = json.load(f)
        self.assertEqual(kept[2]["after"], off, "the observed entry")
        self.assertEqual(kept[0]["after"], {"command": old, "args": ["--api-key", self.SECRET]})
        self.assertIsNone(kept[1]["after"], "missing now: nothing was seen")
        self.assertNotIn("put_new", json.dumps(kept))

    def test_a_rollback_with_nothing_changed_has_a_plain_mcp_line(self):
        self.assertEqual(install.registrations_line([]), (True, None))
        p = state.Paths(self.root)
        self.assertEqual(install.registrations_now(mock.Mock(home=self.root), p, []), ([], None))

    def test_task_labels_not_given_back_leave_the_rollback_broken(self):
        """The review of #733: back before the rename, a running worker whose task label can't be given back under
        its old name is lost to the baseline's service: health on the baseline fails at that line."""
        self.set(plan=["failed", "ok"])
        with self.assertRaises(Refused):
            self.install()
        with self.assertRaises(Refused):
            self.health()
        with mock.patch.object(install, "crossed_rename", return_value=True), \
                mock.patch.object(install, "kept_registrations", return_value=[]), \
                mock.patch.object(install, "restore_labels", return_value=(False, "these terminals' task labels "
                                                                            "couldn't be given back: t1")):
            with self.assertRaises(Refused) as e:
                self.rollback()
        self.assertEqual(e.exception.fields["outcome"], "broken")
        self.assertIn("labels", e.exception.why)

    def test_the_label_restore_runs_the_pipelines_own_rename(self):
        s = mock.Mock(home=self.root)
        with mock.patch.object(install, "names") as n:
            n.package.return_value = "shepherdr_task"
            sys.path.insert(0, install.gate.TASKS_BIN)
            import shepherdr_task.rename as rename
            with mock.patch.object(rename, "restore_old_labels", return_value=(True, None)) as r:
                self.assertEqual(install.restore_labels(s), (True, None))
        r.assert_called_once_with(home=self.root)

    def test_which_rollbacks_cross_the_rename(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        git(repo, "init", "-q")
        git(repo, "config", "user.email", "t@example.invalid")
        git(repo, "config", "user.name", "t")
        shas = {}
        for pkg in (install.names.OLD, install.names.NEW):
            for m in (install.names.OLD, install.names.NEW):
                shutil.rmtree(os.path.join(repo, "mods", "tasks", "bin", f"{m}_task"), ignore_errors=True)
            os.makedirs(os.path.join(repo, "mods", "tasks", "bin", f"{pkg}_task"))
            with open(os.path.join(repo, "mods", "tasks", "bin", f"{pkg}_task", "__init__.py"), "w") as f:
                f.write("\n")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", pkg)
            shas[pkg] = git(repo, "rev-parse", "HEAD")
        old, new = shas[install.names.OLD], shas[install.names.NEW]
        self.assertTrue(install.crossed_rename(repo, old, new))
        self.assertFalse(install.crossed_rename(repo, new, new))
        self.assertFalse(install.crossed_rename(repo, old, old))
        self.assertFalse(install.crossed_rename(repo, None, new))

    def test_kept_registrations_are_this_installs(self):
        """Read from the state folder's rename-backup runs; a run older than the install, a row that isn't an
        agent's own command, or one the move never changed (not marked `changed`: a disabled Codex server it left
        alone, a remove its CLI refused, an older backup), is left out."""
        s = mock.Mock(home=self.root, live=False)
        import importlib
        sys.path.insert(0, install.gate.TASKS_BIN)
        where = importlib.import_module("shepherdr_task.layout").Where(self.root, {})
        root = os.path.join(where.roots["state"], "rename-backup")
        for run, rows, age in (("1-old", [{"agent": "codex", "name": "a", "changed": True, "put_back": ["codex", "mcp", "add", "a"]}], 100),
                               ("2-new", [{"agent": "codex", "name": "b", "changed": True, "put_back": ["codex", "mcp", "add", "b"]},
                                          {"agent": "codex", "name": "c", "changed": True, "put_back": ["sh", "-c", "x"]},
                                          {"agent": "codex", "name": "off", "changed": False, "put_back": ["codex", "mcp", "add", "off"]},
                                          {"agent": "codex", "name": "older", "put_back": ["codex", "mcp", "add", "older"]}], 0)):
            os.makedirs(os.path.join(root, run))
            path = os.path.join(root, run, "mcp-registrations.json")
            with open(path, "w") as f:
                json.dump(rows, f)
            os.utime(path, (time.time() - age, time.time() - age))
        got = install.kept_registrations(s, time.time() - 10)
        self.assertEqual([r["name"] for r in got], ["b"])
        self.assertEqual(got[0]["_from"], os.path.join(root, "2-new", "mcp-registrations.json"))

    def test_a_half_landed_update_still_rolls_back(self):
        # the update said failed, but every health line holds: never the new baseline
        self.set(plan=["landed-failed", "ok"])
        with self.assertRaises(Refused):
            self.install()
        with self.assertRaises(Refused) as e:
            self.health()
        self.assertEqual(e.exception.fields["outcome"], "rollback")
        failed = [x for x in e.exception.fields["lines"] if not x["ok"]]
        self.assertEqual([x["line"] for x in failed], ["doctor"])
        self.assertEqual(self.calls("doctor"), [], "doctor (which lets go of the sync hold) never runs on it")
        self.assertEqual(self.rollback()["outcome"], "rolled-back")
        self.assertEqual(self.st()["baseline"]["sha"], self.B)
        self.assertEqual(len(self.calls("doctor")), 1, "only health on the baseline runs doctor")

    def test_a_tag_that_cant_be_pushed_is_retried_alone(self):
        self.set(plan=["ok"])
        self.install()
        with mock.patch.object(install, "push_tag", return_value=None):
            with self.assertRaises(Refused) as e:
                self.health()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["next"]), ("wait", "health"))
        st = self.st()
        self.assertEqual((st["phase"], st["install"]["passed"], st["baseline"]["sha"]), ("installed", True, self.B))
        with self.assertRaises(Refused):
            self.rollback()                    # a passed install isn't rolled back for its tag
        with self.assertRaises(Refused):
            self.finish(says="x")              # nor finished without it
        out = self.health()
        self.assertEqual((out["outcome"], out["tag"]), ("installed", "ours-3.2.22-1"))
        self.assertEqual(len(self.calls("doctor")), 1, "the lines don't run again")
        self.assertEqual(self.st()["baseline"]["sha"], self.C)

    def test_a_tag_already_on_the_commit_is_reused(self):
        # a push that landed but said it failed
        subprocess.run(["git", "-C", self.origin, "tag", "ours-3.2.22-1", self.C], check=True)
        self.set(plan=["ok"])
        self.install()
        self.assertEqual(self.health()["tag"], "ours-3.2.22-1")

    def test_rolled_back_when_doctor_fails(self):
        self.set(plan=["ok", "ok"], doctor_fails=True)
        self.install()
        with self.assertRaises(Refused) as e:
            self.health()
        self.assertIn("doctor", e.exception.why)
        self.set(doctor_fails=False)
        self.assertEqual(self.rollback()["outcome"], "rolled-back")
        self.assertEqual(state.quarantined(self.st(), self.C)["step"], "health (doctor)")
        # quarantined: the same SHA never installs again unchanged
        with state.locked(self.p) as st:
            st.update(phase="merged", install=None)
        with self.assertRaises(Refused) as e:
            self.install()
        self.assertEqual(e.exception.fields["gate"], "quarantine")

    def test_each_health_line_fails_into_a_rollback(self):
        cases = {
            "files": lambda: self.spoil(os.path.join(self.share, "service", "main.ts")),
            "assistants": lambda: self.set(assistants_after=[{"target": "t9", "route": "", "space": "sp9"}]),
            "scheduler": lambda: self.set(stale_scheduler=True),
            "record": lambda: self.set(not_whole=True),
            "web": lambda: os.remove(os.path.join(self.share, "web", "dist", "index.html")),
            "web ": lambda: self.set(page="the service doesn't serve the built web app"),
            "tasks": lambda: os.environ.update(FAKE_HT_BROKEN="1"),
        }
        for line, spoil in cases.items():
            with self.subTest(line):
                self.reset_world()
                self.set(plan=["ok", "ok"])
                if line in ("scheduler", "record"):
                    spoil()
                    self.install()
                else:
                    self.install()
                    spoil()
                with self.assertRaises(Refused) as e:
                    self.health()
                self.assertEqual(e.exception.fields["outcome"], "rollback")
                failed = [x for x in e.exception.fields["lines"] if not x["ok"]]
                self.assertEqual([x["line"] for x in failed], [line.strip()])
                self.set(stale_scheduler=False, not_whole=False, assistants_after=None, page=None)
                os.environ.pop("FAKE_HT_BROKEN", None)
                self.assertEqual(self.rollback()["outcome"], "rolled-back")

    def test_a_far_assistant_dropping_isnt_this_install(self):
        self.set(plan=["ok"], assistants_after=[{"target": "t1", "route": "", "space": "sp1"}])
        self.install()
        self.assertEqual(self.health()["outcome"], "installed")

    def test_an_assistant_carried_over_to_a_new_terminal_is_present(self):
        """#738: the update carried the space's Assistant over to a new terminal (its own conversation there): it is
        the same space's Assistant, so health passes; counting terminals called for a rollback of a good install."""
        self.set(plan=["ok"], assistants_after=[{"target": "t7", "route": "", "address": "t7", "space": "sp1"}])
        self.install()
        self.assertEqual(self.health()["outcome"], "installed")

    def test_a_spaces_assistant_gone_or_another_role_left_still_fails(self):
        for after in ([], [{"target": "t1", "route": "", "space": "sp1", "role": "everything"}]):
            with self.subTest(after):
                self.reset_world()
                self.set(plan=["ok", "ok"], assistants_after=after)
                self.install()
                with self.assertRaises(Refused) as e:
                    self.health()
                self.assertEqual([x["line"] for x in e.exception.fields["lines"] if not x["ok"]], ["assistants"])
                self.set(assistants_after=None)
                self.assertEqual(self.rollback()["outcome"], "rolled-back")

    def test_an_install_begun_before_this_counts_its_assistants(self):
        """A before-picture of terminals (an install begun by the older pipeline): as many of this machine's
        Assistants as before, wherever they run."""
        self.set(plan=["ok"], assistants_after=[{"target": "t7", "route": "", "space": "sp1"}])
        self.install()
        with state.locked(self.p) as st:
            st["install"]["before"]["assistants"] = ["t1"]
        self.assertEqual(self.health()["outcome"], "installed")

    def test_a_scratch_root_skips_the_live_lines(self):
        self.set(plan=["ok"], stale_scheduler=True, assistants="not read")
        self.install(live=False)
        out = self.health(live=False)
        self.assertEqual([x["line"] for x in out["lines"]], ["hooks", "record", "files", "web", "tasks", "doctor"])
        self.assertIsNone(out["tag"], "no tag from a scratch root")
        self.assertEqual(self.calls("doctor")[0][1], ["doctor", "--root", os.path.realpath(self.root)])

    def test_unknown_update(self):
        # still running 40 minutes after it began (the runner stops one after 30)
        self.set(plan=["running"])
        with self.assertRaises(Refused) as e:
            self.install(now=lambda: time.time() + 39 * 60)
        self.assertEqual(e.exception.fields["outcome"], "wait")
        with self.assertRaises(Refused) as e:
            self.install(now=lambda: time.time() + 40 * 60)
        self.assertEqual(e.exception.fields["outcome"], "unknown")
        self.assertEqual(len(self.asks()), 1)
        st = self.st()
        self.assertEqual((st["phase"], st["lease"]["run"]), ("installing", self.RUN))
        fin = self.finish()
        self.assertEqual((fin["outcome"], fin["keeps_lease"]), ("unknown", True))
        self.assertTrue(fin["before"][0].startswith("shepherdr-task alert"))
        self.assertEqual(self.st()["lease"]["run"], self.RUN, "the lease is kept")
        # rollback won't start while the update may still run
        with self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual(e.exception.fields["outcome"], "stop")

    def test_changed_hooks_are_the_persons_whatever_else_failed(self):
        self.set(plan=["landed-failed"], touch_hooks=True, not_whole=True)
        with self.assertRaises(Refused):
            self.install()
        with self.assertRaises(Refused) as e:
            self.health()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["kind"]), ("unknown", "hooks"))
        self.assertEqual(self.st()["phase"], "broken")
        with self.assertRaises(Refused):
            self.rollback()
        self.assertEqual(self.head(), self.C, "nothing rolls back over it")

    def test_hook_files_changed_by_the_update(self):
        self.set(plan=["ok"], touch_hooks=True)
        self.install()
        with self.assertRaises(Refused) as e:
            self.health()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["kind"]), ("unknown", "hooks"))
        self.assertIn("Claude Code's settings", e.exception.fields["alert"])
        st = self.st()
        self.assertEqual(st["phase"], "broken")
        self.assertTrue(state.quarantined(st, self.C))
        self.assertEqual(self.calls("doctor"), [], "doctor doesn't let the sync go")
        fin = self.finish()
        self.assertEqual(fin["outcome"], "unknown")
        self.assertIn("hook file changed", fin["told"])
        self.assertEqual(public.problems(fin["told"]), [])

    def test_rollback_failed(self):
        self.set(plan=["ok", "failed"], doctor_fails=True)
        self.install()
        with self.assertRaises(Refused):
            self.health()
        with self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual(e.exception.fields["outcome"], "broken")
        st = self.st()
        self.assertEqual(st["phase"], "broken")
        self.assertTrue(state.quarantined(st, self.C) and state.quarantined(st, self.B), "both SHAs")
        self.assertEqual(st["lease"]["run"], self.RUN)
        self.assertEqual(self.finish()["outcome"], "unknown")
        # nothing installs until the person clears it
        with self.assertRaises(Refused):
            self.install()

    def test_health_on_the_baseline_fails(self):
        self.set(plan=["ok", "ok"], doctor_fails=True)
        self.install()
        with self.assertRaises(Refused):
            self.health()
        with self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual(e.exception.fields["outcome"], "broken")
        self.assertIn("health on the baseline", e.exception.why)

    def test_someone_elses_change_stops_the_rollback_before_it_moves(self):
        self.set(plan=["failed"])
        with self.assertRaises(Refused):
            self.install()
        other = self.new_candidate("3.2.30")
        git(self.folder, "fetch", "-q", "fork", "main")
        git(self.folder, "checkout", "-q", "--detach", other)
        with self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual(e.exception.fields["outcome"], "broken")
        self.assertEqual(self.head(), other, "nothing moved")
        self.assertEqual(len(self.asks()), 1)

    def test_the_rollbacks_ask_needs_the_runs_terminal(self):
        self.set(plan=["failed"])
        with self.assertRaises(Refused):
            self.install()
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "OTHER-2"}):
            with self.assertRaises(Refused) as e:
                self.rollback()
        self.assertEqual(e.exception.fields["outcome"], "broken")
        self.assertEqual(self.head(), self.C, "nothing moved")

    # --- helpers ---
    def finish(self, says=None):
        with mock.patch.object(gate, "fetch_for_finish"), mock.patch.object(gate, "branch_problem"):
            return gate.finish(self.p, self.RUN, self.space, self.wt, says=says)

    def installed(self):
        with open(os.path.join(self.share, "installed.json")) as f:
            return json.load(f)

    def spoil(self, path):
        with open(path, "a") as f:
            f.write("// changed\n")

    def reset_world(self):
        """Back to B installed and the run ready to install C (for subTests)."""
        git(self.folder, "checkout", "-q", "--detach", self.B)
        self.set(plan=[], updates={}, stale_scheduler=False, not_whole=False, assistants_after=None)
        __import__("installworld").fake_update(self.load_cfg())
        with state.locked(self.p) as st:
            st.update(phase="merged", install=None, rollback=None, quarantine=[])


class Recover(World):
    """dmalis/shepherdr#619: `recover`, back to the recovery point after an install that passed health and broke
    later. C is installed and healthy; the recovery point is B (the last install CI passed)."""

    def setUp(self):
        super().setUp()
        self.ready_to_install()
        self.set(plan=["ok"])
        self.install()
        self.health()
        with state.locked(self.p) as st:
            st["recovery"] = {"sha": self.B, "version": "3.2.21", "tag": "ours-3.2.21-1", "at": state.stamp()}
        self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("healthy", self.C, 1))

    def test_back_to_the_recovery_point_verified_by_health(self):
        self.set(plan=["ok"])
        out = self.recover()
        self.assertEqual((out["outcome"], out["baseline"], out["version"], out["quarantined"]),
                         ("rolled-back", self.B, "3.2.21", self.C))
        self.assertEqual([x["line"] for x in out["lines"]],
                         ["record", "files", "web", "tasks", "assistants", "scheduler", "doctor"])
        st = self.st()
        self.assertEqual((st["phase"], self.head(), st["baseline"]["sha"], st["baseline"]["tag"]),
                         ("rolled-back", self.B, self.B, "ours-3.2.21-1"))
        self.assertEqual(state.quarantined(st, self.C)["step"], install.RECOVER_STEP)
        self.assertFalse(state.quarantined(st, self.B))
        self.assertEqual(len(self.asks()), 2, "one update, from the run's own terminal")
        self.assertEqual(self.asks()[-1][1:4], ["update-shepherdr", self.RUN, "--folder"])
        with open(os.path.join(self.share, "installed.json")) as f:
            self.assertEqual(json.load(f)["version"], "3.2.21")
        self.assertEqual(len(self.calls("doctor")), 2, "health on the recovery point ran doctor")
        # the install it left is never the recovery point again, and C never installs again unchanged
        self.assertEqual(__import__("sync.merged").merged.recovery(st)["sha"], self.B)
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertIn("already installed", e.exception.why)

    def test_the_command(self):
        """tools/pipeline recover, on a scratch root: one JSON line, the same outcome."""
        self.set(plan=["ok"])
        code, out = self.sync("recover")
        self.assertEqual((code, out["outcome"], out["baseline"]), (0, "rolled-back", self.B))
        self.assertEqual(self.head(), self.B)

    def test_refused_without_a_recovery_point(self):
        for point in (None, {"sha": None}, "C"):
            with self.subTest(point=point):
                with state.locked(self.p) as st:
                    st["recovery"] = {"sha": self.C, "version": "3.2.22"} if point == "C" else point
                with self.assertRaises(Refused) as e:
                    self.recover()
                self.assertEqual(e.exception.fields["outcome"], "stop")
                self.assertIn("already installed" if point == "C" else "no recovery point", e.exception.why)
                self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("healthy", self.C, 1))

    def test_refused_when_the_install_folder_moved(self):
        other = self.new_candidate("3.2.30")
        git(self.folder, "fetch", "-q", "fork", "main")
        git(self.folder, "checkout", "-q", "--detach", other)
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["gate"]), ("stop", "folder"))
        st = self.st()
        self.assertEqual((st["phase"], self.head(), len(self.asks())), ("healthy", other, 1), "nothing moved")
        self.assertFalse(state.quarantined(st, self.C))
        git(self.folder, "checkout", "-q", "--detach", self.C)
        with open(os.path.join(self.folder, "install.sh"), "a") as f:
            f.write("# changed\n")
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertIn("uncommitted changes", e.exception.why)
        self.assertEqual((self.st()["phase"], self.head()), ("healthy", self.C))

    def test_refused_mid_run_and_for_a_quarantined_point(self):
        with state.locked(self.p) as st:
            st["phase"] = "tried"
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertIn("phase is tried", e.exception.why)
        with state.locked(self.p) as st:
            st["phase"] = "healthy"
            state.quarantine(st, self.B, "health (doctor)")
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual(e.exception.fields["gate"], "quarantine")
        self.assertEqual((self.head(), len(self.asks())), (self.C, 1))

    def test_the_run_terminal_and_the_hooks_check(self):
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "OTHER-2"}):
            with self.assertRaises(Refused) as e:
                self.recover()
        self.assertEqual(e.exception.fields["gate"], "permission")
        with mock.patch.object(install, "hooks_would_change", return_value=[".claude/settings.json"]):
            with self.assertRaises(Refused) as e:
                self.recover()
        self.assertEqual(e.exception.fields["gate"], "hooks")
        self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("healthy", self.C, 1))

    def test_failing_health_on_the_recovery_point_is_broken(self):
        self.set(plan=["ok"], doctor_fails=True)
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual(e.exception.fields["outcome"], "broken")
        self.assertIn("health on the recovery point failed at doctor", e.exception.why)
        st = self.st()
        self.assertEqual((st["phase"], st["lease"]["run"], st["baseline"]["sha"]), ("broken", self.RUN, self.C))
        self.assertTrue(state.quarantined(st, self.C) and state.quarantined(st, self.B), "both SHAs")
        self.assertEqual(self.finish()["outcome"], "unknown")

    def test_a_failed_update_is_broken(self):
        self.set(plan=["failed"])
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual(e.exception.fields["outcome"], "broken")
        self.assertEqual(self.st()["phase"], "broken")

    def test_still_recovers_when_every_task_start_fails(self):
        self.set(plan=["ok"], starts_fail=True)
        with mock.patch.dict(os.environ, {"FAKE_HT_STARTS_FAIL": "1"}):
            self.assertEqual(subprocess.run(["shepherdr-task", "start", "X-1"], capture_output=True).returncode, 1)
            out = self.recover()
        self.assertEqual((out["outcome"], self.head()), ("rolled-back", self.B))
        started = [c for c in self.calls("shepherdr-task") if c[1] in ("start", "add", "run") or c[1:3] == ["auto", "run-now"]]
        self.assertEqual(started, [["shepherdr-task", "start", "X-1"]], "recover starts no task")

    def test_a_recover_that_died_resumes_through_rollback(self):
        """The walk resumes phase rolling-back with `rollback`: a recover under way goes on as a recover."""
        self.set(plan=["running"])
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual(e.exception.fields["outcome"], "wait")
        self.assertEqual((self.st()["phase"], self.head()), ("rolling-back", self.B))
        u = self.load_cfg()["updates"][self.RUN]
        self.set(updates={self.RUN: dict(u, state="ok", done_at=u["at"] + 1)})
        __import__("installworld").fake_update(self.load_cfg())
        out = self.rollback()
        self.assertEqual((out["outcome"], out["baseline"]), ("rolled-back", self.B))
        self.assertEqual(len(self.asks()), 2, "never asked twice")

    def test_a_recover_that_died_between_its_record_and_its_ask(self):
        """#738 review: the recover's ask recorded, its call never made: its resume makes it once."""
        self.set(plan=["ok"])
        with mock.patch.object(install, "ask_update", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.recover()
        self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("rolling-back", self.B, 1))
        out = self.rollback()                                  # the walk resumes a recover with rollback
        self.assertEqual((out["outcome"], out["baseline"], self.st()["phase"]), ("rolled-back", self.B, "rolled-back"))
        self.assertEqual(len(self.asks()), 2, "asked once")

    def test_a_recover_whose_unsent_ask_cant_be_read_waits(self):
        """Final review: as a rollback's, a recover's unmarked ask whose update can't be read waits, never broken."""
        self.set(plan=["ok"])
        with mock.patch.object(install, "ask_update", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.recover()
        with Resume.unread_once(self), self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"], len(self.asks())),
                         ("wait", "rolling-back", 1))
        self.assertEqual(self.rollback()["outcome"], "rolled-back")
        self.assertEqual(len(self.asks()), 2, "asked once")

    def test_an_unsent_recover_ask_unread_past_its_time_limit_is_broken(self):
        """#739 review: as a rollback's, a recover's unmarked ask unread 40 minutes on is broken, never asked again."""
        self.set(plan=["ok"])
        with mock.patch.object(install, "ask_update", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.recover()
        asked = self.st()["rollback"]["ask"]["asked"] / 1000
        with Resume.unread_at(self, 1, always=True), self.assertRaises(Refused) as e:
            self.recover(now=lambda: asked + 39 * 60)
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"]), ("wait", "rolling-back"))
        with Resume.unread_at(self, 1, always=True), self.assertRaises(Refused) as e:
            self.recover(now=lambda: asked + 41 * 60)
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"], len(self.asks())), ("broken", "broken", 1))
        self.assertIn("the recover's update has no outcome", self.st()["rollback"]["why"])

    def test_a_recover_found_ok_then_one_failed_read_is_not_broken(self):
        """#739: the recover died after its ask; the next call's never_sent finds the update ok, and a read right after
        it fails: that read is never made, the ok is the outcome."""
        self.set(plan=["ok"])
        real = install.ask_update

        def made_then_died(*a):
            real(*a)
            raise KeyboardInterrupt
        with mock.patch.object(install, "ask_update", side_effect=made_then_died):
            with self.assertRaises(KeyboardInterrupt):
                self.recover()
        with Resume.unread_at(self, 2):
            out = self.rollback()                                  # the walk resumes a recover with rollback
        self.assertEqual((out["outcome"], self.st()["phase"], len(self.asks())), ("rolled-back", "rolled-back", 2))

    def test_a_recover_whose_later_read_fails_once_waits(self):
        self.set(plan=["running"])
        with self.assertRaises(Refused):
            self.recover()
        with Resume.unread_at(self, 1), self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"]), ("wait", "rolling-back"))
        self.assertIn("can't be read just now", e.exception.why)

    def test_a_later_break_after_the_runs_finish(self):
        """The run finished (the lease let go) and is still open: its own terminal recovers, taking the free lease
        and letting go of it again. Once the run is done, the update can't be asked: refused, nothing moved."""
        self.assertEqual(self.finish(says="3.2.22 with our patches")["outcome"], "installed")
        self.assertIsNone(self.st()["lease"])
        self.set(tasks={self.RUN: {"state": "done", "automation": 7}})
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual((e.exception.fields["gate"], self.head(), len(self.asks())), ("permission", self.C, 1))
        self.assertIn("is done", e.exception.why)
        self.assertEqual((self.st()["phase"], self.st()["lease"]), ("healthy", None), "nothing taken")
        self.set(tasks={self.RUN: {"state": "ready", "automation": 7}}, plan=["ok"])
        self.assertEqual(self.recover()["outcome"], "rolled-back")
        st = self.st()
        self.assertEqual((st["phase"], self.head(), st["lease"]), ("rolled-back", self.B, None))
        # another run's open lease refuses it
        with state.locked(self.p) as st:
            st["lease"] = {"run": "SYNC-2", "folder": self.space, "at": state.stamp()}
            st["recovery"] = {"sha": self.C, "version": "3.2.22"}
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertIn("SYNC-2", e.exception.why)

    def test_refused_when_the_sync_hold_cant_be_written(self):
        """The last healthy doctor let go of both holds: the recover writes them before the folder moves, or moves
        nothing (linked machines never take the recovery point's helpers before its health)."""
        for path in (os.path.join(self.root, ".herdr", "sync-hold"),
                     os.path.join(self.root, ".local", "state", "shepherdr", "sync-hold")):
            if os.path.exists(path):
                os.remove(path)
        shutil.rmtree(os.path.join(self.root, ".herdr"))
        with open(os.path.join(self.root, ".herdr"), "w") as f:     # a file where the hold's folder goes
            f.write("x\n")
        with self.assertRaises(Refused) as e:
            self.recover()
        self.assertEqual((e.exception.fields["gate"], self.head(), len(self.asks())), ("hold", self.C, 1))
        self.assertEqual((self.st()["phase"], self.st()["rollback"]), ("healthy", None))
        os.remove(os.path.join(self.root, ".herdr"))
        self.set(plan=["ok"])
        self.assertEqual(self.recover()["outcome"], "rolled-back")
        last = self.load_cfg()["asked_with"][-1]
        self.assertEqual((last["head"], last["holds"]), (self.B, [install.HOLD_LINE + "\n"] * 2),
                         "both holds were there when the update was asked")

    def test_a_resumed_recover_checks_again_before_it_moves(self):
        """A recover that died after its phase was written and before its checkout: its resume (through rollback,
        as the walk does) runs the terminal and hooks checks again and asks nothing when one fails."""
        with mock.patch.object(install, "checkout", side_effect=RuntimeError("the run died")):
            with self.assertRaises(RuntimeError):
                self.recover()
        self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("rolling-back", self.C, 1))
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": "OTHER-2"}):
            with self.assertRaises(Refused) as e:
                self.rollback()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["gate"]), ("unknown", "resume"))
        self.assertIn("own terminal", e.exception.why)
        with mock.patch.object(install, "hooks_would_change", return_value=[".claude/settings.json"]):
            with self.assertRaises(Refused) as e:
                self.rollback()
        self.assertIn("the update would write", e.exception.why)
        settings = os.path.join(self.root, ".claude", "settings.json")
        with open(settings, "rb") as f:
            kept = f.read()
        with open(settings, "ab") as f:
            f.write(b"\n")
        with self.assertRaises(Refused) as e:
            self.rollback()
        self.assertIn("hook file changed", e.exception.why)
        self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("rolling-back", self.C, 1),
                         "nothing moved, nothing asked")
        with open(settings, "wb") as f:
            f.write(kept)
        self.set(plan=["ok"])
        self.assertEqual(self.rollback()["outcome"], "rolled-back")
        self.assertEqual((self.head(), len(self.asks())), (self.B, 2))

    def finish(self, says=None):
        with mock.patch.object(gate, "fetch_for_finish"), mock.patch.object(gate, "branch_problem"):
            return gate.finish(self.p, self.RUN, self.space, self.wt, says=says)


class Resume(World):
    """A run that dies is resumed by the next call, never repeated blindly."""

    def setUp(self):
        super().setUp()
        self.ready_to_install()

    def test_waiting_on_a_running_update_then_reading_it(self):
        self.set(plan=["running"])
        with self.assertRaises(Refused) as e:
            self.install()
        self.assertEqual(e.exception.fields["outcome"], "wait")
        self.assertEqual(self.st()["phase"], "installing")
        # the update ends meanwhile; install again reads it, never asking twice
        self.load_cfg()
        u = self.cfg["updates"][self.RUN]
        __import__("installworld").fake_update(self.cfg)
        u.update(state="ok", done_at=u["at"] + 1)
        self.save_cfg()
        self.assertEqual(self.install()["update"], "ok")
        self.assertEqual(len(self.asks()), 1)
        self.assertEqual(self.health()["outcome"], "installed")

    def test_a_run_that_died_after_its_ask_is_resumed_by_another(self):
        self.set(plan=["ok"])
        real = install.outcome
        with mock.patch.object(install, "outcome", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        self.assertEqual(self.st()["phase"], "installing")
        # the next run takes the lease over (the dead one is done) and resumes: reads the outcome, no second ask
        self.set(tasks={"SYNC-2": {"state": "running", "automation": 7}, self.RUN: {"state": "done"}})
        with state.locked(self.p) as st:
            state.take_lease(st, "SYNC-2", self.space, owner=lambda *a: "done")
            state.adopt_run(st, "SYNC-2", self.space)
        with mock.patch.dict(os.environ, {"SHEPHERDR_BROWSER_TASK": store_key("SYNC-2")}):
            out = install.install(self.p, "SYNC-2", self.space, self.wt, self.C)
            self.assertEqual(out["update"], "ok")
            self.assertEqual(len(self.asks()), 1)
            self.assertEqual(install.health(self.p, "SYNC-2", self.space, self.wt, self.C)["outcome"], "installed")
        self.assertIs(install.outcome, real)

    def test_a_run_that_died_before_its_ask(self):
        self.set(plan=["ok"])
        with mock.patch.object(install, "move_and_ask", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        st = self.st()
        self.assertEqual((st["phase"], st["install"]["ask"], self.head()), ("installing", None, self.B))
        line = install.HOLD_LINE + "\n"
        self.assertEqual(self.holds(), [line, line], "held before the phase said the folder may move")
        os.remove(os.path.join(self.root, ".herdr", "sync-hold"))
        self.assertEqual(self.install()["update"], "ok")
        self.assertEqual(len(self.asks()), 1)
        self.assertEqual(self.load_cfg()["asked_with"][0]["holds"], [line, line], "the resume holds again")

    def test_a_resume_before_the_ask_checks_the_folder_again(self):
        self.set(plan=["ok"])
        with mock.patch.object(install, "move_and_ask", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        # meanwhile the person edits the install folder: a checkout would carry the edit into the update
        with open(os.path.join(self.folder, "install.sh"), "a") as f:
            f.write("# by hand\n")
        with self.assertRaises(Refused) as e:
            self.install()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["gate"]), ("unknown", "resume"))
        self.assertEqual((self.head(), self.asks()), (self.B, []), "nothing moved, nothing asked")
        # the schedule's permission taken away meanwhile: the same
        git(self.folder, "checkout", "-q", "--", "install.sh")
        self.set(autos={"7": {"may_update": False}})
        with self.assertRaises(Refused) as e:
            self.install()
        self.assertEqual(e.exception.fields["gate"], "resume")
        self.assertEqual(self.asks(), [])

    def test_a_resume_before_the_ask_checks_triage_s_pause_again(self):
        # dmalis/shepherdr#235: Triage paused after the checks, before the folder moved: the resume holds its fix
        self.set(plan=["ok"])
        with mock.patch.object(install, "move_and_ask", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        with open(os.path.join(self.store, ".triage.json"), "w") as f:
            json.dump({"fixes": {"dmalis/shepherdr#5": {"pr": 77, "folder": "/x/repo"}}}, f)
        real = install.git

        def logged(repo, *args, **kw):
            return (True, "Fix the quote (#77)", "") if args[:1] == ("log",) else real(repo, *args, **kw)
        with mock.patch.object(install, "git", logged), \
                mock.patch.object(install, "probe", lambda s, what, *a: {"paused": {"/x/repo": True}}
                                  if what == "triage" else real_probe(s, what, *a)):
            with self.assertRaises(Refused) as e:
                self.install()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["gate"]), ("unknown", "resume"))
        self.assertIn("Triage is paused", e.exception.why)
        self.assertEqual((self.head(), self.asks()), (self.B, []), "nothing moved, nothing asked")

    def test_a_resume_before_the_ask_checks_the_hooks_again(self):
        self.set(plan=["ok"])
        with mock.patch.object(install, "move_and_ask", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install()
        # meanwhile the person takes Shepherdr's hook out of Codex: the update would put it back
        path = os.path.join(self.root, ".codex", "hooks.json")
        with open(path, "w") as f:
            f.write("{}\n")
        with self.assertRaises(Refused) as e:
            self.install()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["gate"]), ("unknown", "resume"))
        self.assertIn("hook file", e.exception.why)
        self.assertEqual((self.head(), self.asks()), (self.B, []), "nothing moved, nothing asked")
        with open(path) as f:
            self.assertEqual(f.read(), "{}\n", "read only")

    def test_an_ask_recorded_but_never_made_reads_as_failed(self):
        self.set(plan=["ok", "ok"])
        with mock.patch.object(install, "ask_update"), mock.patch.object(install, "update_status",
                                                                            return_value={}):
            with self.assertRaises(Refused) as e:
                self.install()
        self.assertEqual(e.exception.fields["outcome"], "failed")
        with self.assertRaises(Refused):
            self.health()
        self.assertEqual(self.rollback()["outcome"], "rolled-back")

    def test_from_installed_health_runs(self):
        self.set(plan=["ok"])
        self.install()
        with self.assertRaises(Refused):
            self.install()          # the update already ended: health next
        self.assertEqual(self.health()["outcome"], "installed")

    def test_from_rolling_back(self):
        self.set(plan=["failed", "running"])
        with self.assertRaises(Refused):
            self.install()
        with self.assertRaises(Refused):
            self.health()
        with self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual(e.exception.fields["outcome"], "wait")
        self.assertEqual((self.st()["phase"], self.head()), ("rolling-back", self.B))
        self.load_cfg()
        u = self.cfg["updates"][self.RUN]
        __import__("installworld").fake_update(self.cfg)
        u.update(state="ok", done_at=u["at"] + 1)
        self.save_cfg()
        self.assertEqual(self.rollback()["outcome"], "rolled-back")
        self.assertEqual(len(self.asks()), 2)

    def test_a_rollback_that_died_after_its_checkout(self):
        self.set(plan=["failed", "ok"])
        with self.assertRaises(Refused):
            self.install()
        with mock.patch.object(install, "ask_update", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.rollback()
        self.assertEqual((self.st()["phase"], self.head()), ("rolling-back", self.B))
        with state.locked(self.p) as st:
            st["rollback"]["ask"] = None          # it died before recording the ask
        self.assertEqual(self.rollback()["outcome"], "rolled-back")

    def died_between_its_record_and_its_ask(self):
        self.set(plan=["failed", "ok"])
        with self.assertRaises(Refused):
            self.install()
        with mock.patch.object(install, "ask_update", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.rollback()
        self.assertEqual((self.st()["phase"], self.head(), len(self.asks())), ("rolling-back", self.B, 1))

    def test_a_rollback_that_died_between_its_record_and_its_ask(self):
        """#738 review: the ask recorded, its call never made: the next call makes it once, after its checks again,
        never reading the install's older update as this one's failure."""
        self.died_between_its_record_and_its_ask()
        out = self.rollback()
        self.assertEqual((out["outcome"], self.st()["phase"], self.head(), len(self.asks())),
                         ("rolled-back", "rolled-back", self.B, 2))
        self.assertIs(self.st()["rollback"]["ask"]["sent"], True)

    def unread_once(self):
        """update_status can't be read on its first call (the service restarting), then reads as before."""
        return Resume.unread_at(self, 1)

    def unread_at(self, n, always=False):
        """update_status can't be read on its nth call (or from it on, `always`), else reads as before."""
        real, calls = install.update_status, []

        def status(*a, **kw):
            calls.append(a)
            return None if len(calls) == n or (always and len(calls) >= n) else real(*a, **kw)
        return mock.patch.object(install, "update_status", side_effect=status)

    def died_after_its_ask_while_running(self):
        """The rollback's ask made (its update running), then the call died before marking it sent."""
        self.set(plan=["failed", "running"])
        with self.assertRaises(Refused):
            self.install()
        real = install.ask_update

        def made_then_died(*a):
            real(*a)
            raise KeyboardInterrupt
        with mock.patch.object(install, "ask_update", side_effect=made_then_died):
            with self.assertRaises(KeyboardInterrupt):
                self.rollback()
        self.assertIs(self.st()["rollback"]["ask"]["sent"], False)

    def ends_ok(self):
        self.load_cfg()
        u = self.cfg["updates"][self.RUN]
        __import__("installworld").fake_update(self.cfg)
        u.update(state="ok", done_at=u["at"] + 1)
        self.save_cfg()

    def test_a_running_rollback_whose_next_read_fails_once_waits(self):
        """#739's blocker: interrupted after its ask; never_sent finds the update running, and a read right after it
        failed broke the rollback while its update ran. Now that first read is the outcome's first look, and a
        later failed read waits; the phase stays rolling-back, asked once."""
        self.died_after_its_ask_while_running()
        with self.unread_at(2), self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"]), ("wait", "rolling-back"))
        self.assertIn("is still running", e.exception.why)
        # a call that polls (a minute's share, a clock a second a look): its second read fails, the third reads
        clock = iter(range(int(time.time()), int(time.time()) + 10 ** 6))
        with mock.patch.dict(os.environ, FORK_SYNC_CALL_WAIT_S="60"), self.unread_at(2) as status, \
                self.assertRaises(Refused) as e:
            self.rollback(sleep=lambda s: None, now=lambda: next(clock))
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"]), ("wait", "rolling-back"))
        self.assertGreater(status.call_count, 2, "read again after the failed read")
        self.ends_ok()
        out = self.rollback()
        self.assertEqual((out["outcome"], self.st()["phase"], len(self.asks())), ("rolled-back", "rolled-back", 2))

    def test_a_rollback_unread_past_its_time_limit_is_broken_saying_why(self):
        self.set(plan=["failed", "running"])
        with self.assertRaises(Refused):
            self.install()
        with self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual(e.exception.fields["outcome"], "wait")
        later = time.time()
        with self.unread_at(1, always=True), self.assertRaises(Refused) as e:
            self.rollback(now=lambda: later + 39 * 60)
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"]), ("wait", "rolling-back"))
        with self.unread_at(1, always=True), self.assertRaises(Refused) as e:
            self.rollback(now=lambda: later + 41 * 60)
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"]), ("broken", "broken"))
        self.assertIn("has no outcome: its state can't be read 40 minutes after it was asked for", e.exception.why)

    def test_a_rollback_whose_unsent_ask_cant_be_read_waits(self):
        """Final review: the ask never marked sent and the update's state can't be read: refused `wait`, the phase
        as it was, never the install's older update read as this one's failure; the next call asks once."""
        self.died_between_its_record_and_its_ask()
        with self.unread_once(), self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"], len(self.asks())),
                         ("wait", "rolling-back", 1))
        out = self.rollback()
        self.assertEqual((out["outcome"], self.st()["phase"], len(self.asks())), ("rolled-back", "rolled-back", 2))

    def test_an_unsent_rollback_ask_unread_past_its_time_limit_is_broken_saying_why(self):
        """#739 review: an unmarked ask whose state can't be read waits only until 40 minutes after it was recorded,
        as a sent one's; then broken, saying why, nothing asked again, and the run's finish alerts with the reason."""
        self.died_between_its_record_and_its_ask()
        asked = self.st()["rollback"]["ask"]["asked"] / 1000
        with self.unread_at(1, always=True), self.assertRaises(Refused) as e:
            self.rollback(now=lambda: asked + 39 * 60)
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"]), ("wait", "rolling-back"))
        with self.unread_at(1, always=True), self.assertRaises(Refused) as e:
            self.rollback(now=lambda: asked + 41 * 60)
        self.assertEqual((e.exception.fields["outcome"], self.st()["phase"], len(self.asks())), ("broken", "broken", 1))
        self.assertIn("can't be read 40 minutes after it was recorded; nothing was asked again", e.exception.why)
        self.assertIn(e.exception.why, self.st()["rollback"]["why"])
        with mock.patch.object(gate, "fetch_for_finish"), mock.patch.object(gate, "branch_problem"):  # no worktree here
            out = gate.finish(self.p, self.RUN, self.space, self.space)
        self.assertEqual(out["outcome"], "unknown")
        self.assertIn("; the rollback's update has no outcome: it may not have been asked for", out["told"])
        self.assertEqual(shlex.split(out["before"][0])[-2:], ["--body", out["told"]], "the alert's body says why")

    def test_a_rollback_that_died_between_its_record_and_its_ask_checks_again(self):
        self.died_between_its_record_and_its_ask()
        git(self.folder, "checkout", "-q", self.C)            # someone moved the folder meanwhile
        with self.assertRaises(Refused) as e:
            self.rollback()
        self.assertEqual((e.exception.fields["outcome"], e.exception.fields["gate"], len(self.asks())),
                         ("unknown", "resume", 1), "nothing asked")

    def test_a_rollback_that_died_after_its_ask_never_asks_twice(self):
        self.set(plan=["failed", "ok"])
        with self.assertRaises(Refused):
            self.install()
        real = install.ask_update

        def made_then_died(*a):
            real(*a)
            raise KeyboardInterrupt
        with mock.patch.object(install, "ask_update", side_effect=made_then_died):
            with self.assertRaises(KeyboardInterrupt):
                self.rollback()
        self.assertEqual(self.rollback()["outcome"], "rolled-back")
        self.assertEqual(len(self.asks()), 2, "the ask it made, read; never a second")


class Command(World):
    """tools/pipeline's four new steps, as the run's agent calls them (a scratch root: not live)."""

    def test_baseline_install_health_through_the_command(self):
        code, out = self.sync("baseline", "--capture")
        self.assertEqual((code, out["captured"], out["baseline"]["sha"]), (0, True, self.B), out)
        self.ready_to_install()
        self.set(plan=["ok"])
        code, out = self.sync("install", self.C)
        self.assertEqual((code, out["update"]), (0, "ok"), out)
        code, out = self.sync("health", self.C)
        self.assertEqual((code, out["outcome"], out["tag"]), (0, "installed", None), out)

    def test_a_refusal_is_one_line_with_its_outcome(self):
        self.ready_to_install()
        with state.locked(self.p) as st:
            st["rehearsals"] = []
        code, out = self.sync("install", self.C)
        self.assertEqual((code, out["outcome"], out["gate"]), (1, "held", "rehearsal"), out)
        code, out = self.sync("rollback")
        self.assertEqual((code, out["outcome"]), (1, "stop"), out)


class FakeTime:
    """install's clock and a sleep that moves it, with things that happen at given seconds: `at(45, fn)`."""

    def __init__(self):
        self.t, self.events = 0.0, []

    def at(self, when, fn):
        self.events.append((when, fn))

    def clock(self):
        return self.t

    def sleep(self, d):
        self.t += d
        for ev in [e for e in self.events if e[0] <= self.t]:
            self.events.remove(ev)
            ev[1]()


def a_scheduler(test):
    """A running process with shepherdr-task's scheduler's own command line: `<python> <…/shepherdr-task> scheduler`."""
    return fake_scheduler.start(test)


def an_ended_process():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def tasks_scheduler():
    return install.tasks_module("scheduler")


class WhichProcessIsTheScheduler(unittest.TestCase):
    """install.scheduler_alive (shepherdr-task's scheduler.alive, which Stable's health and Insiders' ask): a process
    is the scheduler only by its own command line, `<python> <shepherdr-task> scheduler`, and, with the second its
    record was written, only if it began no later. Not by `scheduler` among its words (dmalis/shepherdr#848)."""

    def spawn(self, argv):
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, start_new_session=True)   # its group ends with it
        self.addCleanup(lambda: (os.killpg(p.pid, signal.SIGKILL), p.wait()))
        return p

    def entry(self, name="shepherdr-task", package=True):
        folder = tempfile.mkdtemp(prefix="entry-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = fake_scheduler.make_entry(folder, package=package)
        if name != "shepherdr-task":
            os.rename(path, os.path.join(folder, name))
            path = os.path.join(folder, name)
        return path

    def test_the_real_command_line_passes(self):
        p = a_scheduler(self)
        self.assertTrue(install.scheduler_alive(p.pid))

    def test_a_process_with_scheduler_among_its_words_doesnt(self):
        sleeper = "import time; time.sleep(600)"
        unrelated = [
            [sys.executable, "-c", sleeper, "scheduler"],                        # the reported case
            [sys.executable, self.entry("cron-helper"), "scheduler"],            # another script
            [sys.executable, self.entry(), "scheduler", "--once"],               # the entry, but not the running scheduler
            [sys.executable, self.entry(), "status", "scheduler"],               # another command of the entry
            [sys.executable, "-c", sleeper, "shepherdr-task", "scheduler"],      # a script's arguments that look like it
            ["sh", "-c", "sleep 600", "shepherdr-task", "scheduler"],            # a shell's $0
            ["sleep", "600"],
            [sys.executable, self.entry(package=False), "scheduler"],            # a script only named shepherdr-task
        ]
        for argv in unrelated:
            with self.subTest(argv=argv[1:]):
                self.assertFalse(install.scheduler_alive(self.spawn(argv).pid))

    def test_the_same_holds_where_only_ps_has_the_command_line(self):
        """macOS has no /proc: ps's flattened words are read by their tail and the process's own program."""
        with mock.patch.object(tasks_scheduler(), "_proc_argv", lambda pid: None):
            self.assertTrue(install.scheduler_alive(a_scheduler(self).pid))
            self.assertFalse(install.scheduler_alive(self.spawn([sys.executable, "-c", "import time; time.sleep(600)", "scheduler"]).pid))
            self.assertFalse(install.scheduler_alive(self.spawn(
                [sys.executable, "-c", "import time; time.sleep(600)", "shepherdr-task", "scheduler"]).pid))
            self.assertFalse(install.scheduler_alive(self.spawn(
                ["sh", "-c", "sleep 600", "shepherdr-task", "scheduler"]).pid))
            self.assertFalse(install.scheduler_alive(self.spawn(
                [sys.executable, self.entry(package=False), "scheduler"]).pid), "only named shepherdr-task")

    def test_a_pid_taken_after_the_record_was_written_isnt_the_scheduler(self):
        p = a_scheduler(self)
        wrote = time.time()
        self.assertTrue(install.scheduler_alive(p.pid, wrote))
        self.assertFalse(install.scheduler_alive(p.pid, wrote - 600))   # began long after that record: a reused pid

    def test_a_record_written_just_before_the_process_began_isnt_its_own(self):
        """The first review: a script with the real entry's name, and a record timestamped two seconds before it began
        (a reused pid; no slack of seconds), is not the scheduler, where /proc has the start and where ps's whole
        seconds do."""
        p = a_scheduler(self)
        time.sleep(2.2)
        two_before = time.time() - 2.2 - 2      # two seconds before it began
        for where, started in (("/proc (a record without `started`)", tasks_scheduler().process_start), ("ps", lambda pid: None)):
            with self.subTest(where=where), mock.patch.object(tasks_scheduler(), "process_start", started):
                self.assertTrue(install.scheduler_alive(p.pid, time.time()), "its own record, written after it began")
                self.assertFalse(install.scheduler_alive(p.pid, two_before), "a record from before it began")

    def test_the_record_ties_its_pid_to_the_process(self):
        """record(): a scheduler's own file passes; the same file when the pid now belongs to a process begun later
        (here its mtime is made old) does not."""
        p = a_scheduler(self)
        path = os.path.join(tempfile.mkdtemp(prefix="rec-"), ".scheduler.json")
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        with open(path, "w") as f:
            json.dump({"pid": p.pid, "hash": "h"}, f)
        self.assertTrue(install.scheduler_now(path)["alive"])
        old = time.time() - 3600
        os.utime(path, (old, old))
        self.assertFalse(install.scheduler_now(path)["alive"])


class BusyScheduler(unittest.TestCase):
    """health's scheduler line (install.scheduler_line): shepherdr-task's scheduler re-execs onto new code only between
    its rounds, so a long round keeps it on the old code well past 30 s. One that is running is waited for up to the
    ceiling (5 minutes); one that isn't fails after the short wait; the words say which it was."""
    OLD, NEW, OTHER = "a" * 40, "b" * 40, "c" * 40

    def setUp(self):
        self.store = tempfile.mkdtemp(prefix="fork-sched-")
        self.addCleanup(shutil.rmtree, self.store, True)
        self.time = FakeTime()
        for patch in (mock.patch.object(install, "clock", self.time.clock, create=True),
                      mock.patch.object(install, "probe", side_effect=self.probe),
                      mock.patch.dict(os.environ, {"FORK_SYNC_HEALTH_WAIT_S": "30",
                                                   "FORK_SYNC_SCHEDULER_WAIT_S": "300"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.s = mock.Mock()

    entry = None        # the installed shepherdr-task's own entry point, as its probe says it (None: not asked)

    def probe(self, s, what, *args):
        self.assertEqual(what, "scheduler")
        return {"hash": self.NEW, "store": self.store, "entry": self.entry}

    def write(self, pid, h):
        with open(os.path.join(self.store, ".scheduler.json"), "w") as f:
            json.dump({"pid": pid, "hash": h, "at": "x", "terminal": "t"}, f)

    def line(self, since=None):
        return install.scheduler_line(self.s, since, self.time.sleep)

    def test_a_round_that_re_execs_at_45_s_passes(self):
        """The reported case: 30 s ran out while the scheduler was mid-round on the old code."""
        p = a_scheduler(self)
        self.write(p.pid, self.OLD)
        self.time.at(45, lambda: self.write(p.pid, self.NEW))        # os.execv: the same pid, the file rewritten
        self.assertIsNone(self.line(since=time.time() - 60))
        self.assertGreaterEqual(self.time.t, 45)
        self.assertLess(self.time.t, 50)

    def test_one_that_never_re_execs_fails_at_the_ceiling(self):
        p = a_scheduler(self)
        self.write(p.pid, self.OLD)
        why = self.line(since=time.time() + 60)                     # its file is from before the update
        self.assertEqual(why, "still on the old shepherdr-task after 5 min, though running: one long round, or stuck")
        self.assertGreaterEqual(self.time.t, 300)
        self.assertLess(self.time.t, 303)
        self.assertEqual(install.step_words("scheduler", why), "scheduler: still on the old code")

    def test_one_that_re_execed_onto_other_code_says_so(self):
        p = a_scheduler(self)
        self.write(p.pid, self.OLD)
        self.time.at(10, lambda: self.write(p.pid, self.OTHER))
        why = self.line()
        self.assertTrue(why.startswith("it re-execed, but onto other code than the installed shepherdr-task"), why)
        self.assertGreaterEqual(self.time.t, 300, "it may re-exec again after its next round: waited the ceiling")
        self.assertEqual(install.step_words("scheduler", why), "scheduler: re-execed onto other code")

    def a_zipapp_named_shepherdr_task(self):
        """A process running `<python> <…/shepherdr-task> scheduler` from a zipapp that isn't the installed one."""
        folder = tempfile.mkdtemp(prefix="zipapp-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "shepherdr-task")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("__main__.py", "import time\ntime.sleep(600)\n")
        p = subprocess.Popen([sys.executable, path, "scheduler"], stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def test_a_process_that_isnt_the_installed_shepherdr_task_never_passes_with_the_hash(self):
        """Review round 2: the record names the installed hash and its pid is a process with the right command line
        shape, but its script isn't the installed shepherdr-task's entry point (another zipapp, another folder's
        script beside a `shepherdr_task` folder): not running it."""
        real = tempfile.mkdtemp(prefix="installed-")
        self.addCleanup(shutil.rmtree, real, True)
        self.entry = fake_scheduler.make_entry(real)
        for name, make in (("a zipapp", self.a_zipapp_named_shepherdr_task), ("a script beside a package", lambda: a_scheduler(self))):
            with self.subTest(name):
                self.time = FakeTime()
                with mock.patch.object(install, "clock", self.time.clock, create=True):
                    other = make()
                    self.write(other.pid, self.NEW)
                    why = self.line()
                self.assertIsNotNone(why, "an unrelated process passed the installed scheduler's check")
        own = fake_scheduler.start(self, 60, self.entry)
        self.time = FakeTime()
        with mock.patch.object(install, "clock", self.time.clock, create=True):
            self.write(own.pid, self.NEW)
            self.assertIsNone(self.line(), "the installed shepherdr-task's own scheduler passes")

    def test_a_relative_script_path_is_never_accepted(self):
        """A scheduler started as `python ./shepherdr-task scheduler` is not proven to be anyone's: its folder can
        change after it started, and ps and lsof can't be trusted to say it. Only the absolute path the managed
        launcher passes is accepted, from whichever folder the checker stands in."""
        installed = tempfile.mkdtemp(prefix="relative-")
        self.addCleanup(shutil.rmtree, installed, True)
        self.entry = fake_scheduler.make_entry(installed)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(installed)             # the checker stands where `./shepherdr-task` is the installed entry
        relative = subprocess.Popen([sys.executable, "./shepherdr-task", "scheduler"], cwd=installed,
                                    stdin=subprocess.DEVNULL)
        absolute = subprocess.Popen([sys.executable, self.entry, "scheduler"], cwd=installed, stdin=subprocess.DEVNULL)
        for p in (relative, absolute):
            self.addCleanup(lambda p=p: (p.kill(), p.wait()))
        sched = tasks_scheduler()
        self.assertFalse(sched.alive(relative.pid, entry=self.entry), "a relative script path is never accepted")
        self.assertFalse(sched.alive(relative.pid), "not even without an entry to compare to")
        self.assertTrue(sched.alive(absolute.pid, entry=self.entry), "the managed launcher's absolute path still is")
        self.assertIsNone(sched.script_of(["python3", "./shepherdr-task", "scheduler"]))
        self.assertIsNone(sched.script_of(["python3", "shepherdr-task", "scheduler"]))
        self.assertIsNone(sched.script_of(["python3", "./shepherdr-task", "scheduler"], "python3"))
        self.assertEqual(sched.script_of(["python3", self.entry, "scheduler"]), self.entry)
        self.assertFalse(hasattr(sched, "process_cwd"), "no lsof fallback to read a folder")

    def test_the_record_names_the_start_of_its_own_process(self):
        """A scheduler's record says when its process began; the same pid begun 0.1 s later (a reused pid) isn't it,
        by that identity, where the file's date alone would let it pass."""
        p = a_scheduler(self)
        began = tasks_scheduler().process_start(p.pid)
        self.assertIsNotNone(began, "this test reads the process's start from /proc")
        for started, passes in ((began, True), (began - 0.1, False), (began + 0.1, False)):
            with self.subTest(started=started - began):
                with open(os.path.join(self.store, ".scheduler.json"), "w") as f:
                    json.dump({"pid": p.pid, "hash": self.NEW, "started": started}, f)
                self.time = FakeTime()
                with mock.patch.object(install, "clock", self.time.clock, create=True):
                    self.assertEqual(self.line() is None, passes)

    def test_a_record_dated_before_the_process_began_never_passes(self):
        p = a_scheduler(self)
        self.write(p.pid, self.NEW)
        began = tasks_scheduler().process_start(p.pid)
        self.assertIsNotNone(began, "this test reads the process's start from /proc")
        record = os.path.join(self.store, ".scheduler.json")
        os.utime(record, (began - 0.5, began - 0.5))        # half a second before: the pid was reused
        self.assertIsNotNone(self.line())
        os.utime(record, (began + 0.1, began + 0.1))        # a scheduler writes it just after it starts
        self.time = FakeTime()
        with mock.patch.object(install, "clock", self.time.clock, create=True):
            self.assertIsNone(self.line())

    def test_a_dead_scheduler_fails_fast(self):
        self.write(an_ended_process(), self.OLD)
        why = self.line()
        self.assertEqual(why, "not running")
        self.assertGreaterEqual(self.time.t, 30)
        self.assertLess(self.time.t, 33, "the short wait, never the 5-minute ceiling")
        self.assertEqual(install.step_words("scheduler", why), "scheduler: not running")

    def test_a_dead_scheduler_on_the_new_hash_doesnt_pass(self):
        """The file names the installed code, but nothing runs it (or the rollback's baseline hash left on disk)."""
        self.write(an_ended_process(), self.NEW)
        self.assertEqual(self.line(), "not running")
        self.assertLess(self.time.t, 33)

    def test_one_that_re_execs_then_ends_says_so(self):
        p = a_scheduler(self)
        self.write(p.pid, self.OLD)
        self.time.at(10, lambda: (self.write(p.pid, self.NEW), p.kill(), p.wait()))
        why = self.line()
        self.assertEqual(why, "it ended after it re-execed onto the installed shepherdr-task")
        self.assertEqual(install.step_words("scheduler", why), "scheduler: ended after re-execing")

    def test_a_long_command_line_on_a_narrow_terminal_is_read_whole(self):
        """Where /proc has no command line (macOS) ps gives it, and Linux's ps cuts it at $COLUMNS without -ww: the
        last word, `scheduler`, must still be read."""
        sched = tasks_scheduler()
        deep = os.path.join(tempfile.mkdtemp(prefix="deep-"), "d" * 150, "e" * 150)
        self.addCleanup(shutil.rmtree, os.path.dirname(os.path.dirname(deep)), True)
        os.makedirs(deep)
        entry = fake_scheduler.make_entry(deep)
        p = subprocess.Popen([sys.executable, entry, "scheduler"])
        self.addCleanup(lambda: (p.kill(), p.wait()))
        with mock.patch.dict(os.environ, {"COLUMNS": "80"}), mock.patch.object(sched, "_proc_argv", lambda pid: None):
            self.assertTrue(install.scheduler_alive(p.pid))

    def test_an_exit_late_in_the_wait_never_passes_the_ceiling(self):
        p = a_scheduler(self)
        self.write(p.pid, self.OLD)
        self.time.at(298, lambda: (p.kill(), p.wait()))
        self.assertEqual(self.line(), "it ended instead of re-execing onto the installed shepherdr-task")
        self.assertLess(self.time.t, 303)

    def test_pid_1_or_a_reused_pid_isnt_a_scheduler(self):
        self.write(1, self.OLD)
        self.assertEqual(self.line(), "not running")
        self.assertLess(self.time.t, 33)

    def test_no_scheduler_file(self):
        self.assertEqual(self.line(), "not running (its .scheduler.json can't be read)")
        self.assertLess(self.time.t, 33)

    def test_one_that_ends_during_the_wait(self):
        """A re-exec that failed: the process is gone and the file still names the old code."""
        p = a_scheduler(self)
        self.write(p.pid, self.OLD)
        self.time.at(20, lambda: (p.kill(), p.wait()))
        why = self.line()
        self.assertEqual(why, "it ended instead of re-execing onto the installed shepherdr-task")
        self.assertLess(self.time.t, 20 + 33)
        self.assertEqual(install.step_words("scheduler", why), "scheduler: ended instead of re-execing")

    def test_one_that_comes_back_on_the_new_code_passes(self):
        """Not running at first, then started again (shepherdr-task's ensure_scheduler): a new pid on the new code."""
        self.write(an_ended_process(), self.OLD)
        p = a_scheduler(self)
        self.time.at(12, lambda: self.write(p.pid, self.NEW))
        self.assertIsNone(self.line())

    def test_the_installed_hash_unread(self):
        with mock.patch.object(install, "probe", return_value=None):
            why = self.line()
        self.assertEqual(why, "the installed shepherdr-task can't say its code's hash")
        self.assertLess(self.time.t, 33)
        self.assertEqual(install.step_words("scheduler", why), "scheduler: code hash unread")


class BusySchedulerInstall(World):
    """The reported run, end to end on the throwaway root: the first install rolls back on a scheduler that never
    moved; the next tip installs while the scheduler finishes a long round and re-execs at 45 s; the last words are
    the healthy ones."""

    def setUp(self):
        super().setUp()
        self.time = FakeTime()
        for patch in (mock.patch.object(install, "clock", self.time.clock, create=True),
                      mock.patch.dict(os.environ, {"FORK_SYNC_HEALTH_WAIT_S": "30",
                                                   "FORK_SYNC_SCHEDULER_WAIT_S": "300"})):
            patch.start()
            self.addCleanup(patch.stop)

    def point_scheduler_at_us(self):
        """.scheduler.json names the world's running stand-in, on the code it has now."""
        path = os.path.join(self.store, ".scheduler.json")
        with open(path) as f:
            rec = json.load(f)
        with open(path, "w") as f:
            json.dump(dict(rec, pid=self.sched.pid), f)

    def test_a_rollback_then_a_healthy_install_ends_with_the_healthy_words(self):
        import installworld
        from sync import merged
        self.ready_to_install(phase="settled")
        with state.locked(self.p) as st:
            st["run"] = dict(st["run"], path="install-merged")
        self.set(plan=["ok", "ok"], stale_scheduler=True)
        self.install()
        with self.assertRaises(Refused) as e:
            self.health(sleep=self.time.sleep)
        self.assertIn("health failed at scheduler: still on the old shepherdr-task after 5 min", e.exception.why)
        self.assertGreaterEqual(self.time.t, 300)
        self.set(stale_scheduler=False)
        self.assertEqual(self.rollback(sleep=self.time.sleep)["outcome"], "rolled-back")
        self.assertEqual(state.quarantined(self.st(), self.C)["step"], "health (scheduler: still on the old code)")
        # the run settles again on a newer tip (as merged.settle records a finished round)
        with state.locked(self.p) as st:
            rnd = merged.round_record(st, st["run"])
        D = self.new_candidate("3.2.23")
        self.ready_to_install(D, phase="settled")
        with state.locked(self.p) as st:
            st["run"] = dict(st["run"], path="install-merged", rounds=[rnd])
            st["baseline"] = dict(st["baseline"], sha=self.B, version="3.2.21")
        self.set(plan=["ok"], stale_scheduler=True)
        self.install(D)
        self.point_scheduler_at_us()
        self.time.t = 0
        self.time.at(45, lambda: installworld.write_scheduler(self.load_cfg()))   # the re-exec, after a long round
        self.assertEqual(self.health(D, sleep=self.time.sleep)["outcome"], "installed")
        self.assertGreaterEqual(self.time.t, 45, "past the old 30 s wait")
        with mock.patch.object(gate, "fetch_for_finish"), mock.patch.object(gate, "branch_problem"):
            out = gate.finish(self.p, self.RUN, self.space, self.wt, says="Shepherdr 3.2.23 is in.")
        self.assertEqual(out["outcome"], "installed")
        self.assertEqual(out["told"], "Shepherdr 3.2.23 is in. An earlier try rolled back; the next install is healthy.")
        self.assertNotIn("Rolled back:", out["told"])


class Pins(unittest.TestCase):
    """What the pipeline reads from upstream, under the names it reads them by."""

    def read(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()

    def test_installed_json_keys(self):
        text = self.read("bin/shepherdr")
        self.assertIn('RECORD = f"{SHARE}/installed.json"', text)
        self.assertIn('SHARE = ".local/share/shepherdr"', text)
        self.assertRegex(text, r'rec\.update\(\{"version": VERSION, "source": src, "at": r\.stamp, "root": root\}\)')
        self.assertIn('rec["whole"] = not whole_bad', text)
        self.assertIn('rec["files"] = files', text)
        self.assertIn('self.stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")', text)
        self.assertRegex(text, r'(?m)^VERSION = "\d+\.\d+\.\d+"$')
        self.assertIsNotNone(install.stamp_epoch("20261127-061500"))

    def test_the_hooks_rule(self):
        text = self.read("bin/shepherdr")
        self.assertIn("def set_hooks(r, rec, add):", text)
        self.assertIn("share = r.p(SHARE)", text)
        self.assertIn("path = r.p(f)", text)
        for f in install.HOOK_FILES:
            self.assertIn(f'("{f}", ', text)
        self.assertIn('rec["hooks"] = set_hooks(r, rec, None if a.no_hooks else True)', text)

    def test_doctor_keeps_the_sync_hold_while_the_recovery_holds(self):
        """docs/recovery.md: an update's doctor, or a rollback's on the restored release, never lets go of the sync
        hold before the recovery's Jobs on: the hold variable goes with it while recovery-hold is there."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        s = types.SimpleNamespace(share=tmp, live=True, home=tmp)
        envs = []
        run = lambda argv, env=None, timeout=None: (envs.append(env) or (0, "", ""))
        paths = [os.path.join(tmp, ".herdr", "sync-hold"), os.path.join(tmp, "state", "sync-hold")]
        os.makedirs(os.path.join(tmp, "state"))
        with mock.patch.object(install, "run", run), mock.patch.object(install, "hold_paths", return_value=paths):
            install.doctor(s)
            open(os.path.join(tmp, "state", "recovery-hold"), "w").close()
            install.doctor(s)
        with mock.patch.object(install, "run", run), \
                mock.patch.object(install, "hold_paths", side_effect=install.Refused("can't say")):
            install.doctor(s)
        self.assertEqual([e.get(install.HOLD_VAR) for e in envs], [None, "1", "1"])

    def test_doctor_and_the_runner(self):
        su = self.read("mods/tasks/bin/shepherdr_task/self_update.py")
        self.assertIn("def clean_env(env, store=None):", su)
        self.assertIn('argv = ["shepherdr", "update"]', su)
        self.assertIn("env=clean_env(os.environ)", su)
        self.assertIn("TIMEOUT_S = 30 * 60", su)
        self.assertLess(30 * 60, install.UNKNOWN_AFTER_S)
        self.assertIn('raise Fail(f"Refused: only {s.name(t)}\'s own terminal can ask for its update.")', su)
        self.assertIn('os.environ.get("SHEPHERDR_BROWSER_TASK") != s.key(t)', su)
        sched = self.read("mods/tasks/bin/shepherdr_task/scheduler.py")
        self.assertIn("def script_hash(path=None):", sched)
        auto = self.read("mods/tasks/bin/shepherdr_task/automations.py")
        self.assertIn('json.dump({"pid": os.getpid(), "hash": started', auto)
        self.assertIn('os.path.join(STORE, ".scheduler.json")', auto)
        # health's scheduler line: the file is written once as it starts, a re-exec keeps the pid (os.execv) and
        # comes only after a round and its nap, and its command line ends in `scheduler`
        self.assertEqual(auto.count('".scheduler.json"), "w")'), 1)
        # a channel's re-execs into its release through current (scheduler.follow, LIVE_ENTRY); on Stable that is ENTRY
        self.assertIn('os.execv(sys.executable, [sys.executable, LIVE_ENTRY, "scheduler"])', auto)
        self.assertLess(auto.index("one_pass(report)"), auto.index("nap(15, began)"))
        self.assertLess(auto.index("nap(15, began)"), auto.index("if follow(started)"))
        self.assertIn('"--", sys.executable, LIVE_ENTRY, "scheduler"]', sched)
        self.assertIn("may_update=bool(a.get(\"may_update\"))", auto)
        base = self.read("mods/tasks/bin/shepherdr_task/base.py")
        self.assertRegex(base, r"(?m)^STORE = ")
        mach = self.read("mods/tasks/bin/shepherdr_task/machines.py")
        self.assertIn("print(json.dumps(rows))", mach)
        self.assertIn('a["route"]', mach)
        self.assertIn("a['target']", mach)

    def test_update_shepherdr_status_json(self):
        """The real shepherdr-task: --status --json prints the task's shepherdr_update with state, at and done_at, and
        exits 0 whatever it says; `show --json` carries the task's automation."""
        tmp = tempfile.mkdtemp(prefix="fork-pin-")
        self.addCleanup(shutil.rmtree, tmp, True)
        store, folder = os.path.join(tmp, "store"), os.path.join(tmp, "space-pin")
        os.makedirs(folder)
        env = dict(os.environ, SHEPHERDR_TASK_STORE=store, SHEPHERDR_TASK_SETTINGS=os.path.join(tmp, "settings.json"),
                   SHEPHERDR_NO_MIGRATE="1", PATH=os.path.join(tmp, "nobin") + os.pathsep + "/usr/bin:/bin")
        ht = [sys.executable, os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr-task")]
        r = subprocess.run(ht + ["add", "pin", "--folder", folder, "--json"], capture_output=True, text=True,
                           env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        lists = [os.path.join(d, f) for d, _, fs in os.walk(store) for f in fs if f.endswith(".json")
                 and not f.startswith(".")]
        target = None
        for path in lists:
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("tasks"):
                target = path
                break
        self.assertIsNotNone(target, lists)
        data["tasks"][0].update(automation=3, shepherdr_update={"state": "failed", "at": 1000, "done_at": 2000,
                                                                "code": 1, "tail": "x", "log": "/x.log"})
        with open(target, "w") as f:
            json.dump(data, f)
        key = str(data["tasks"][0]["id"])
        r = subprocess.run(ht + ["update-shepherdr", key, "--folder", folder, "--status", "--json"],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        u = install.json_line(r.stdout)
        self.assertEqual((u["state"], u["at"], u["done_at"]), ("failed", 1000, 2000))
        # `show --json` reads live agents through hc (refused under a test's HOME): its view is the task's own
        # fields, the run's automation among them, and a schedule's run records it there
        self.assertIn("    v = dict(task)\n", self.read("mods/tasks/bin/shepherdr_task/output.py"))
        self.assertIn('t["automation"], t["automation_title"], t["automation_ref"] = a["id"]',
                      self.read("mods/tasks/bin/shepherdr_task/automations.py"))
        su = self.read("mods/tasks/bin/shepherdr_task/self_update.py")
        self.assertIn('u = t["shepherdr_update"] = {"state": "running", "at": now()}', su)
        self.assertIn('u.update(state="ok" if code == 0 else "failed", done_at=now()', su)
        self.assertIn("return int(time.time() * 1000)", self.read("mods/tasks/bin/shepherdr_task/base.py"))


# --- a channel's install (dmalis/shepherdr#848; tools/sync/channel.py) ---

# The candidate's runner as channel_run.py answers the pipeline: --check, --no-wait (the install, as its plan says),
# --status. Its install does what the channel's installer does to what health reads: releases/<commit>, current, the
# record's healthy release, the commands' links.
FAKE_RUNNER = r'''
import json, os, subprocess, sys, time
cfg_path = os.environ["FAKE_CH"]
cfg = json.load(open(cfg_path))
a = sys.argv[1:]
with open(cfg["log"], "a") as f:
    f.write(json.dumps(a) + "\n")
root = os.environ["SHEPHERDR_ROOT"]
out = os.path.join(root, "state", "install-outcome.json")
src = a[a.index("--source") + 1]


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(data, open(path, "w"))


def point(rid):
    tmp = os.path.join(root, ".current.new")
    if os.path.lexists(tmp):
        os.remove(tmp)
    os.symlink(os.path.join("releases", rid), tmp)
    os.replace(tmp, os.path.join(root, "current"))


if not os.path.isfile(os.path.join(src, "bin", "shepherdr")):
    print(json.dumps({"error": f"--source {src} isn't a Shepherdr checkout."}))   # as the real runner says
    sys.exit(1)
if "--check" in a:
    if cfg.get("refuse"):
        print(json.dumps({"error": "Refused: only the run's own terminal can ask for its install."}))
        sys.exit(1)
    sys.exit(0)
if "--status" in a:
    u = json.load(open(out)) if os.path.exists(out) else {}
    rec = json.load(open(os.path.join(root, "installed.json"))) if os.path.exists(os.path.join(root, "installed.json")) else {}
    cur = os.path.basename(os.readlink(os.path.join(root, "current"))) if os.path.islink(os.path.join(root, "current")) else None
    # `older` plays any runner but the pipeline's own (FAKE_OURS, its checkout the source): it says the release stopped
    # and starts it (the Assistant's check of 0786f21)
    if cfg.get("older") and src != os.environ["FAKE_OURS"] and cur in (rec.get("failed") or []):
        with open(cfg["log"], "a") as f:
            f.write(json.dumps(["older started", cur]) + "\n")
        u["started"] = ["its service started"]
    elif u.get("state") != "running" and cur in (rec.get("failed") or []):
        sys.path.insert(0, os.environ["FAKE_TASKS_BIN"])    # as channel_run.settle_failed: stopped, never left running
        from shepherdr_task.channel_install import Root
        back = Root(root, os.path.expanduser("~")).last_healthy(but=cur)
        if back and not cfg.get("still_runs"):
            point(back)
        words = cfg["still_runs"] if isinstance(cfg.get("still_runs"), str) else f"{cur} wasn't started again, but its service still runs"
        u["started"] = ([words] if cfg.get("still_runs") else
                        ["its service started"] if back else [f"nothing started: {cur} didn't pass"])
        save(out, u)
        with open(cfg["log"], "a") as f:
            f.write(json.dumps(["stopped", cur]) + "\n")
    print(json.dumps(u))
    sys.exit(0)
how = cfg["plan"].pop(0)
json.dump(cfg, open(cfg_path, "w"))
sha = subprocess.run(["git", "-C", src, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
rid = sha[:12]
rel = os.path.join(root, "releases", rid)
os.makedirs(os.path.join(rel, "bin"), exist_ok=True)
with open(os.path.join(src, "bin", "shepherdr")) as f, open(os.path.join(rel, "bin", "shepherdr"), "w") as g:
    g.write(f.read())
os.chmod(os.path.join(rel, "bin", "shepherdr"), 0o755)
lay = os.path.join(rel, "mods", "tasks", "bin", "shepherdr_task")      # as a real release: its data layout known
os.makedirs(lay, exist_ok=True)
with open(os.path.join(os.environ["FAKE_TASKS_BIN"], "shepherdr_task", "layout.py")) as f, open(os.path.join(lay, "layout.py"), "w") as g:
    g.write(f.read())
open(os.path.join(rel, ".complete"), "w").write("1\n")
rec_path = os.path.join(root, "installed.json")
rec = json.load(open(rec_path)) if os.path.exists(rec_path) else {}
cur = os.path.basename(os.readlink(os.path.join(root, "current"))) if os.path.islink(os.path.join(root, "current")) else None
if cfg.get("older") and cur and not os.path.isfile(os.path.join(root, "releases", cur, ".healthy")):
    with open(cfg["log"], "a") as f:     # an installer from before #848's fix: its recover finishes what current
        f.write(json.dumps(["finished", cur]) + "\n")     # names, blind to the record's `failed`
    open(os.path.join(root, "releases", cur, ".healthy"), "w").write("1\n")
    rec.update(healthy=cur)
if cfg.get("finish"):        # the installer's recover(): the release current names, never activated, finished first,
    fin = cfg.pop("finish")  # unless the pipeline found it failed (the record's `failed`): never started again
    json.dump(cfg, open(cfg_path, "w"))
    if fin not in (rec.get("failed") or []):
        open(os.path.join(root, "releases", fin, ".healthy"), "w").write("1\n")
        rec.update(healthy=fin, channel="insiders", source=src)
point(rid)
os.makedirs(os.path.join(root, "bin"), exist_ok=True)
if not os.path.lexists(os.path.join(root, "bin", "shepherdr")):
    os.symlink(os.path.join(root, "current", "bin", "shepherdr"), os.path.join(root, "bin", "shepherdr"))
if how == "ok":
    open(os.path.join(rel, ".healthy"), "w").write("1\n")
    rec.update(healthy=rid, channel="insiders", source=src)
else:                        # activation failed: current back where the installer's own way back takes it
    sys.path.insert(0, os.environ["FAKE_TASKS_BIN"])
    from shepherdr_task.channel_install import Root
    back = Root(root, os.path.expanduser("~")).last_healthy(but=rid)
    if back:
        point(back)
save(rec_path, rec)
now = int(time.time() * 1000)
# as channel_run.start_safe: after a failed install, nothing starts unless current passed doctor or was pointed back
stopped = how != "ok" and os.path.basename(os.readlink(os.path.join(root, "current"))) not in (rec.get("passed") or [])
save(out, {"state": "ok" if how == "ok" else "failed", "at": now, "done_at": now + 1, "release": rid,
           "started": [f"nothing started: {rid} didn't pass"] if stopped else ["its service started"]})
sys.exit(75)
'''

TOY_CLI = '''#!{py}
VERSION = "{v}"
import json, os, sys
cfg = json.load(open(os.environ["FAKE_CH"]))
with open(cfg["log"], "a") as f:
    f.write(json.dumps(["doctor", sys.argv[1:], os.environ.get("SHEPHERDR_ROOT")]) + "\\n")
sys.exit(1 if cfg.get("doctor_fails") else 0)
'''


class OneSchedulerCheck(unittest.TestCase):
    """dmalis/shepherdr#848: Stable's install health and a channel's ask the same scheduler check, shepherdr-task's
    scheduler.record, never a copy (channel_core.scheduler asks it too: test_channel_install)."""

    def test_stables_health_asks_shepherdr_tasks_scheduler_record(self):
        sched = install.tasks_module("scheduler")
        seen = {"hash": "h", "pid": 7, "mtime": None, "alive": True, "ours": True}
        with mock.patch.object(sched, "record", lambda p, budget=10, entry=None: dict(seen, path=p, entry=entry)), \
                mock.patch.object(sched, "alive", lambda pid, since=None: pid == 7):
            self.assertEqual(install.scheduler_now("/x/.scheduler.json", "/e"), dict(seen, path="/x/.scheduler.json", entry="/e"))
            self.assertTrue(install.scheduler_alive(7))
            self.assertFalse(install.scheduler_alive(8))


class ChannelInstall(unittest.TestCase):
    """`tools/pipeline --channel insiders`: the same steps on the channel's own state, its candidate in its root's
    checkout, its own runner asked; Stable's install folder, record and state are never read or written."""
    RUN = "SYNC-1"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fork-channel-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
        from shepherdr_task import layout
        self.croot = layout.channel_root("insiders", self.home)
        layout.write_marker(self.croot, "insiders")
        self.p = state.Paths(self.home, channel="insiders")
        self.stable = state.Paths(self.home)
        self.space = os.path.join(self.tmp, "space")
        os.makedirs(self.space)
        self.origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        self.dev = os.path.join(self.tmp, "dev")
        subprocess.run(["git", "init", "-q", "-b", "main", self.dev], check=True)
        git(self.dev, "remote", "add", "origin", self.origin)
        git(self.dev, "commit", "-q", "--allow-empty", "-m", "upstream v3.2.31")
        self.U = git(self.dev, "rev-parse", "HEAD")     # the last sync's release, which main's commits record
        self.B = self.commit("3.2.31")
        self.C = self.commit("3.2.32")
        git(self.dev, "push", "-q", "origin", "main")
        gitconfig = os.path.join(self.tmp, "gitconfig")
        with open(gitconfig, "w") as f:
            f.write(f'[url "{self.origin}"]\n\tinsteadOf = https://github.com/{state.REPO}.git\n')
        self.wt = os.path.join(self.tmp, "wt")
        subprocess.run(["git", "clone", "-q", self.origin, self.wt], check=True)
        git(self.wt, "remote", "set-url", "origin", f"https://github.com/{state.REPO}.git")
        self.stable_folder = os.path.join(self.home, "stable-install-folder")   # named by the config, never made
        os.makedirs(os.path.dirname(self.p.config))
        with open(self.p.config, "w") as f:
            json.dump({"hostname": __import__("socket").gethostname(), "install_folder": self.stable_folder,
                       "time_zone": "UTC"}, f)
        self.fake = os.path.join(self.tmp, "runner")
        with open(self.fake, "w") as f:
            f.write(FAKE_RUNNER)
        self.cfg_path = os.path.join(self.tmp, "ch.json")
        self.log = os.path.join(self.tmp, "ch.log")
        self.cfg = {"log": self.log, "plan": []}
        self.save()
        env = mock.patch.dict(os.environ, {"FAKE_CH": self.cfg_path, "FORK_SYNC_CHANNEL_RUNNER": self.fake,
                                           "FAKE_OURS": channel.own_code(),
                                           "FAKE_TASKS_BIN": os.path.join(ROOT, "mods", "tasks", "bin"),
                                           "GIT_CONFIG_GLOBAL": gitconfig, "FORK_SYNC_POLL_S": "0",
                                           "FORK_SYNC_CALL_WAIT_S": "0", "FORK_SYNC_UPDATE_POLL_S": "0"})
        env.start()
        self.addCleanup(env.stop)
        with state.locked(self.p) as st:
            state.take_lease(st, self.RUN, self.space, owner=lambda *a: "done")

    def commit(self, version):
        path = os.path.join(self.dev, "bin", "shepherdr")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(TOY_CLI.format(py=sys.executable, v=version))
        os.chmod(path, 0o755)
        os.makedirs(os.path.join(self.dev, "tools", "sync"), exist_ok=True)
        with open(os.path.join(self.dev, "tools", "sync", "last-sync.json"), "w") as f:
            json.dump({"tag": "v3.2.31", "sha": self.U}, f)
        git(self.dev, "add", "-A")
        git(self.dev, "commit", "-q", "-m", f"v{version}")
        return git(self.dev, "rev-parse", "HEAD")

    def save(self):
        with open(self.cfg_path, "w") as f:
            json.dump(self.cfg, f)

    def plan(self, *how, **more):
        self.cfg.update(plan=list(how), **more)
        self.save()

    def calls(self):
        with open(self.log) as f:
            return [json.loads(x) for x in f if x.strip()]

    def settled(self, sha):
        """What settle leaves for our merges' path: main's tip the candidate, phase settled."""
        with state.locked(self.p) as st:
            st.update(phase="settled", candidate=sha, release={"tag": "v3.2.31", "sha": self.B},
                      run={"key": self.RUN, "folder": self.space, "path": install.OURS, "start": self.B})

    def go(self, sha, then=("health",)):
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(sha)
        out = [("install", self.attempt(install.install, self.p, self.RUN, self.space, self.wt, sha, live=False))]
        for step in then:
            fn = {"health": lambda: install.health(self.p, self.RUN, self.space, self.wt, sha, live=False, tag=False),
                  "rollback": lambda: install.rollback(self.p, self.RUN, self.space, live=False)}[step]
            out.append((step, self.attempt(fn)))
        return out

    def attempt(self, fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except Refused as e:
            return {"refused": e.why, **e.fields}

    def current(self):
        return os.path.basename(os.readlink(os.path.join(self.croot, "current")))

    def test_the_state_is_the_channels_own(self):
        self.assertTrue(self.p.state.startswith(self.croot + os.sep))
        self.assertNotEqual(self.p.state, self.stable.state)

    def test_the_first_install_has_no_baseline_and_ends_healthy(self):
        self.plan("ok")
        out = self.go(self.B)
        self.assertEqual(out[0][1].get("update"), "ok", out)
        self.assertEqual(out[1][1].get("outcome"), "installed", out)
        st = state.load(self.p)
        self.assertEqual((st["phase"], st["baseline"]["sha"], st["baseline"]["version"]), ("healthy", self.B, "3.2.31"))
        self.assertEqual(self.current(), self.B[:12])
        # the candidate came from the channel's own checkout, the runner was asked from there, doctor ran for the root
        calls = self.calls()
        sources = {("--check" in c): c[c.index("--source") + 1] for c in calls if "--source" in c}
        self.assertEqual(sources[False], os.path.join(self.croot, "source"))
        self.assertNotEqual(sources[True], sources[False], "the first --check runs before the root's checkout exists: "
                                                           "it checks the candidate's own worktree")
        self.assertIn(["doctor", ["doctor"], self.croot], calls)
        self.assertIn("--check", calls[0])
        # Stable's places: untouched
        self.assertFalse(os.path.exists(self.stable_folder))
        self.assertFalse(os.path.exists(self.stable.dir))

    def test_the_next_install_compares_with_the_healthy_release(self):
        self.plan("ok")
        self.go(self.B)
        self.plan("ok")
        with state.locked(self.p) as st:
            st["phase"] = "healthy"
        base = install.baseline(self.p, self.RUN, self.space, live=False)
        self.assertEqual(base["baseline"]["sha"], self.B)
        self.settled(self.C)
        install.install(self.p, self.RUN, self.space, self.wt, self.C, live=False)
        got = install.health(self.p, self.RUN, self.space, self.wt, self.C, live=False, tag=False)
        self.assertEqual(got["version"], "3.2.32")
        self.assertEqual(self.current(), self.C[:12])

    def tags(self):
        return sorted(git(self.origin, "tag", "--list").split())

    def test_its_install_tags_are_its_own_sequence_never_stables(self):
        """A healthy Insiders install is tagged `insiders-<version>-<n>`, counted among Insiders' own tags: Stable's
        `ours-*` ones (here with the same version and numbers a channel could take) are never read as its sequence and
        never added to."""
        git(self.origin, "tag", "ours-3.2.31-1", self.U)
        git(self.origin, "tag", "ours-3.2.31-2", self.U)
        git(self.origin, "tag", "ours-3.2.32-5", self.U)
        self.plan("ok", "ok")
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.B)
        install.install(self.p, self.RUN, self.space, self.wt, self.B, live=False)
        out = install.health(self.p, self.RUN, self.space, self.wt, self.B, live=False, tag=True)
        self.assertEqual((out["outcome"], out["tag"]), ("installed", "insiders-3.2.31-1"), out)
        self.assertEqual(git(self.origin, "rev-parse", "refs/tags/insiders-3.2.31-1^{commit}"), self.B)
        self.assertEqual(state.load(self.p)["baseline"]["tag"], "insiders-3.2.31-1")
        # the next healthy commit counts on from Insiders' own tags, and a Stable tag on this version changes nothing
        git(self.origin, "tag", "ours-3.2.32-6", self.U)
        self.settled(self.C)
        install.install(self.p, self.RUN, self.space, self.wt, self.C, live=False)
        out = install.health(self.p, self.RUN, self.space, self.wt, self.C, live=False, tag=True)
        self.assertEqual(out["tag"], "insiders-3.2.32-1", out)
        self.assertEqual([t for t in self.tags() if t.startswith("ours-")],
                         ["ours-3.2.31-1", "ours-3.2.31-2", "ours-3.2.32-5", "ours-3.2.32-6"], "Stable's tags as they were")

    def test_the_same_version_counts_on_in_its_own_sequence(self):
        """A second healthy commit of one version is `-2`, so an always-`-1` tag would fail here; Stable's `ours-3.2.31-9`
        on that version is no part of it."""
        git(self.origin, "tag", "ours-3.2.31-9", self.U)
        self.assertEqual(install.push_tag(self.wt, self.B, "3.2.31", "insiders"), "insiders-3.2.31-1")
        self.assertEqual(install.push_tag(self.wt, self.C, "3.2.31", "insiders"), "insiders-3.2.31-2")
        self.assertEqual(install.push_tag(self.wt, self.B, "3.2.31", "insiders"), "insiders-3.2.31-1", "its own, again")
        self.assertEqual(install.push_tag(self.wt, self.C, "3.2.31"), "ours-3.2.31-10", "Stable's own sequence")

    def test_a_failed_activation_rolls_back_to_the_last_healthy_release(self):
        self.plan("ok")
        self.go(self.B)
        self.plan("failed", "ok")       # C's activation fails (current back on B), then the rollback re-points B
        out = self.go(self.C, then=("health", "rollback"))
        self.assertEqual(out[0][1].get("outcome"), "failed", out)
        self.assertEqual(out[1][1].get("outcome"), "rollback", out)
        self.assertEqual(out[2][1].get("outcome"), "rolled-back", out)
        st = state.load(self.p)
        self.assertEqual(st["phase"], "rolled-back")
        self.assertTrue(state.quarantined(st, self.C))
        self.assertEqual(self.current(), self.B[:12])

    def test_a_failed_first_install_is_quarantined_with_nothing_to_go_back_to(self):
        self.plan("failed")
        out = self.go(self.B, then=("health", "rollback"))
        self.assertEqual(out[2][1].get("outcome"), "rolled-back", out)
        self.assertIsNone(out[2][1].get("baseline"))
        self.assertIn("nothing to go back to", out[2][1]["report"])
        self.assertTrue(state.quarantined(state.load(self.p), self.B))
        told = gate.finish(self.p, self.RUN, self.space, self.wt)["told"]
        self.assertIn("The Insiders install of v3.2.31 failed at", told)
        self.assertIn("nothing to go back to, no release that passed doctor", told)
        self.assertIn("Insiders stays stopped until a merge installs and passes", told, "its runner started nothing")
        self.assertNotIn("last healthy", told, "no release was ever healthy to be back on")
        self.assertNoHash(told)

    def assertNoHash(self, words):
        for sha in (self.U, self.B, self.C):
            for n in (7, 12, 40):
                self.assertNotIn(sha[:n], words, "the person's words name the merged task, never a commit")

    def after_a_failed_first_install_a_hand_install_died(self):
        """B's first install failed (quarantined, never healthy: the recorded baseline stays empty); then a hand install
        of C died before its activation (whole, current, never healthy, never tried by the pipeline). -> D, the next
        merge, in the space's checkout."""
        self.plan("failed")
        self.go(self.B, then=("health", "rollback"))
        rel = os.path.join(self.croot, "releases", self.C[:12])
        os.makedirs(os.path.join(rel, "bin"))
        with open(os.path.join(rel, "bin", "shepherdr"), "w") as f:
            f.write(git(self.dev, "show", f"{self.C}:bin/shepherdr") + "\n")
        os.chmod(os.path.join(rel, "bin", "shepherdr"), 0o755)
        open(os.path.join(rel, ".complete"), "w").write("1\n")
        os.symlink(os.path.join("releases", self.C[:12]), os.path.join(self.croot, ".current.new"))
        os.replace(os.path.join(self.croot, ".current.new"), os.path.join(self.croot, "current"))
        D = self.commit("3.2.33")
        git(self.dev, "push", "-q", "origin", "main")
        git(self.wt, "fetch", "-q", "origin")
        git(os.path.join(self.croot, "source"), "fetch", "-q", "fork", "main")
        return D

    def test_a_release_the_installer_only_finished_is_never_gone_back_to(self):
        """Codex's review of #848, the Assistant's call, reversing #901's: the run's installer first finished C itself
        (its recover activated it: marked healthy, never doctor), then D failed. The way back takes only a release
        that passed doctor, so neither the installer nor the rollback goes back to C: nothing to go back to, and
        Insiders stays stopped, saying so in the merged tasks' titles. (The 2026-12-02 run's B, whose first install
        failed, is quarantined: never finished nor gone back to.)"""
        D = self.after_a_failed_first_install_a_hand_install_died()
        self.assertIn(self.B[:12], self.record().get("failed"), "B's own installer never finishes it again")
        self.plan("failed", "ok", finish=self.C[:12])
        out = self.go(D, then=("health", "rollback"))
        self.assertEqual(out[0][1].get("outcome"), "failed", out)
        self.assertTrue(self.marked(self.C), "C passed its activation")
        self.assertNotIn(self.C[:12], self.record().get("passed") or [], "and never doctor")
        back = out[2][1]
        self.assertEqual((back.get("outcome"), back.get("baseline")), ("rolled-back", None), out)
        self.assertEqual(self.current(), D[:12], "never pointed at C")
        self.assertTrue(state.quarantined(state.load(self.p), D))
        self.assertFalse(self.marked(D))
        told = gate.finish(self.p, self.RUN, self.space, self.wt)["told"]
        self.assertIn("The Insiders install of v3.2.33 failed at", told)
        self.assertIn("nothing to go back to, no release that passed doctor", told)
        self.assertIn("Insiders stays stopped until a merge installs and passes", told)
        self.assertNoHash(told)

    def test_a_candidate_that_passed_activation_then_failed_doctor_never_goes_back_to_a_release_only_finished(self):
        """The same rule when D passed its activation and the pipeline's doctor failed on it (which took D out of the
        record at once): C, which the run's installer only finished, is not a way back. Its runner started D (its
        install passed); Codex's second review: D then kept running. The rollback asks the runner's --status, which
        stops a release the record lists failed (channel_run.settle_failed), and the words say Insiders stays stopped."""
        D = self.after_a_failed_first_install_a_hand_install_died()
        self.plan("ok", "ok", finish=self.C[:12], doctor_fails=True)
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(D)
        install.install(self.p, self.RUN, self.space, self.wt, D, live=False)
        self.assertEqual(self.current(), D[:12], "D passed its activation")
        got = self.attempt(install.health, self.p, self.RUN, self.space, self.wt, D, live=False, tag=False)
        self.assertEqual(got.get("outcome"), "rollback", got)
        back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual((back.get("outcome"), back.get("baseline")), ("rolled-back", None), back)
        self.assertNotEqual(self.current(), self.C[:12])
        self.assertFalse(self.marked(D))
        self.assertIn(["stopped", D[:12]], self.calls(), "its runner stopped D")
        told = gate.finish(self.p, self.RUN, self.space, self.wt)["told"]
        self.assertIn("nothing to go back to, no release that passed doctor", told)
        self.assertIn("Insiders stays stopped until a merge installs and passes", told)
        self.assertNoHash(told)

    def test_a_passed_release_is_the_way_back_and_its_install_record_fills_the_list(self):
        """A release whose health (doctor too) passed is listed in Insiders' record as passed, the only way back; the
        pipeline's installs from before the list existed are listed at the next baseline step (settle_record)."""
        self.plan("ok")
        self.go(self.B)
        self.assertEqual(self.record().get("passed"), [self.B[:12]])
        rec = self.record()
        rec.pop("passed")
        with open(os.path.join(self.croot, "installed.json"), "w") as f:
            json.dump(rec, f)
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.assertEqual(self.record().get("passed"), [self.B[:12]], "from the pipeline's recorded installs")

    def only_activated(self, saved=False):
        """B installed and activated (marked healthy) with no health, as an older pipeline left it; `saved`: its
        baseline saved too, as that pipeline's capture did. -> doctor's call count so far."""
        self.plan("ok")
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.B)
        install.install(self.p, self.RUN, self.space, self.wt, self.B, live=False)
        seen = install.channel.read_baseline(install.site(self.p, False))
        with state.locked(self.p) as st:
            st["baseline"] = dict(seen, captured=state.stamp()) if saved else None
            st["phase"], st["installs"], st["install"] = "settled", [], None
        self.cfg = json.load(open(self.cfg_path))
        return self.doctors()

    def doctors(self):
        return sum(1 for c in self.calls() if c[0] == "doctor")

    def test_a_baseline_only_activated_is_taken_once_doctor_passes_on_it(self):
        """Codex's reviews: the step took a release only activated, with no doctor, whether it saved the baseline then
        (a first one) or an older pipeline had (a saved one). Now doctor runs on it first: passing, it is taken and
        listed passed, and doctor isn't asked again."""
        for saved in (False, True):
            with self.subTest(saved=saved):
                self.setUp()
                before = self.only_activated(saved)
                self.assertTrue(self.pipeline("baseline")["ok"])
                self.assertEqual(self.doctors(), before + 1)
                self.assertEqual(state.load(self.p)["baseline"]["sha"], self.B)
                self.assertEqual(self.record().get("passed"), [self.B[:12]])
                self.assertTrue(self.pipeline("baseline")["ok"])
                self.assertEqual(self.doctors(), before + 1, "listed passed: doctor isn't asked again")

    def test_a_baseline_whose_doctor_fails_is_failed_and_every_retry_holds(self):
        """Codex's second review: a baseline doctor that failed only held the call, leaving the release marked and
        not listed failed, so the next call, doctor passing then, took it. Now it fails the release as an install's
        health does (unmarked, listed failed), and every retry holds, saying so, whatever doctor says next. Codex's
        third review: it went on running; now its own runner's --status stops it at each hold, and the words say so."""
        for saved in (False, True):
            with self.subTest(saved=saved):
                self.setUp()
                self.only_activated(saved)
                self.cfg["doctor_fails"] = True
                self.save()
                out = self.pipeline("baseline")
                self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
                self.assertIn("which no install run passed doctor on, and its doctor doesn't pass now", out["why"])
                self.assertIn("; it is stopped", out["why"])
                self.assertNoHash(out["why"])
                self.assertIn(["stopped", self.B[:12]], self.calls())
                self.assertFalse(self.marked(self.B))
                self.assertIn(self.B[:12], self.record().get("failed"))
                self.cfg["doctor_fails"] = False
                self.save()
                out = self.pipeline("baseline")
                self.assertEqual((out["ok"], out["outcome"]), (False, "held"), out)
                self.assertIn("v3.2.31, whose doctor failed: held until it is settled", out["why"])
                self.assertIn("; it is stopped", out["why"])
                self.assertNoHash(out["why"])
                self.assertNotIn(self.B[:12], self.record().get("passed") or [])

    def test_a_baseline_current_has_moved_off_is_held_never_failed_without_doctor(self):
        """Codex's third review: a saved baseline only activated (B) with current on a newer release whose switch was
        cut short (C, whole, never activated): the step marked B failed without running doctor. Now it holds on the
        mismatch, saying so, with no doctor run and nothing recorded: B keeps its mark and isn't listed failed."""
        before = self.only_activated(saved=True)
        rel = os.path.join(self.croot, "releases", self.C[:12])
        shutil.copytree(os.path.join(self.croot, "releases", self.B[:12]), rel)
        os.remove(os.path.join(rel, ".healthy"))
        os.symlink(os.path.join("releases", self.C[:12]), os.path.join(self.croot, ".current.new"))
        os.replace(os.path.join(self.croot, ".current.new"), os.path.join(self.croot, "current"))
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
        self.assertIn("v3.2.31, which no install run passed doctor on, while current names another release", out["why"])
        self.assertNoHash(out["why"])
        self.assertEqual(self.doctors(), before)
        self.assertTrue(self.marked(self.B))
        self.assertNotIn(self.B[:12], self.record().get("failed") or [])

    def test_a_first_failure_whose_release_may_still_run_stays_unresolved_saying_why(self):
        """Codex's third review: when the runner couldn't stop the failed first install (here its service still
        runs), the rollback still said rolled back, and the hand-in hid it. Now it holds, unresolved, with the
        runner's words; a retry once it stops rolls back, saying Insiders stays stopped."""
        self.plan("ok", doctor_fails=True, still_runs=True)
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.B)
        install.install(self.p, self.RUN, self.space, self.wt, self.B, live=False)
        got = self.attempt(install.health, self.p, self.RUN, self.space, self.wt, self.B, live=False, tag=False)
        self.assertEqual(got.get("outcome"), "rollback", got)
        back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual((back.get("outcome"), back.get("gate")), ("held", "rollback"), back)
        self.assertIn("The Insiders install of v3.2.31 failed at", back["refused"])
        self.assertIn("v3.2.31 failed and may still run: ", back["refused"])
        self.assertIn("its service still runs", back["refused"])
        self.assertNoHash(back["refused"])
        self.assertNotEqual(state.load(self.p).get("phase"), "rolled-back")
        # the Assistant's check of 0786f21: the hold's reason reaches the hand-in, and the lease stays for the retry
        done = gate.finish(self.p, self.RUN, self.space, self.wt)
        self.assertEqual(done["told"], back["refused"] + ". Nothing installs until it is looked at.")
        self.assertTrue(done["keeps_lease"])
        self.assertEqual(shlex.split(done["command"])[-2:], ["--told", done["told"]])
        self.cfg = json.load(open(self.cfg_path))
        self.cfg["still_runs"] = False
        self.save()
        back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual((back.get("outcome"), back.get("baseline")), ("rolled-back", None), back)
        told = gate.finish(self.p, self.RUN, self.space, self.wt)["told"]
        self.assertIn("Insiders stays stopped until a merge installs and passes", told)

    def test_current_never_moves_off_a_failed_release_that_may_still_run(self):
        """#846's must-keep 1 and 5, in the rollback: the candidate passed its runner's activation and failed doctor, so
        its service runs at `current`. The rollback asks the installing runner to stop it (never its own runner) before
        current moves back to the baseline: one that can't be seen stopped holds the rollback, current stays, the
        words say the release may still run; once it stops, the rollback goes back."""
        self.plan("ok")
        self.go(self.B)
        self.plan("ok", "ok", doctor_fails=True, still_runs=True)
        out = self.go(self.C, then=("health", "rollback"))
        self.assertEqual(out[1][1].get("outcome"), "rollback", out)
        self.assertEqual((out[2][1].get("outcome"), out[2][1].get("gate")), ("held", "rollback"), out)
        self.assertIn("may still run: ", out[2][1]["refused"])
        self.assertEqual(out[2][1]["refused"].count("may still run"), 1, out[2][1]["refused"])
        self.assertNoHash(out[2][1]["refused"])
        self.assertEqual(self.current(), self.C[:12], "current stays on the release that may still run")
        self.assertIn(["stopped", self.C[:12]], self.calls(), "the installing runner was the one asked")
        self.cfg = json.load(open(self.cfg_path))
        self.cfg.update(still_runs=False, doctor_fails=False)
        self.save()
        back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual(back.get("outcome"), "rolled-back", back)
        self.assertEqual(self.current(), self.B[:12])

    def test_a_fallback_that_fails_doctor_is_stopped_by_the_installing_runner(self):
        """#846's must-keep 3: the rollback's baseline is activated, then fails doctor too. The rollback is broken, and
        the release it left running is stopped all the same, by the installing runner's --status (never its own), the
        words saying so; a stop that can't be seen carries the runner's words instead."""
        self.plan("ok")
        self.go(self.B)
        self.plan("ok", "ok", doctor_fails=True)
        out = self.go(self.C, then=("health", "rollback"))
        self.assertEqual(out[2][1].get("outcome"), "broken", out)
        self.assertIn("health on the baseline failed at doctor", out[2][1]["refused"])
        self.assertIn(["stopped", self.B[:12]], self.calls(), "the failed fallback was stopped, by the pipeline's runner")
        self.assertIn("it is stopped", out[2][1]["refused"])
        self.assertNoHash(out[2][1]["refused"])
        # the hand-in says it too, by the merged task's title: the reason is kept in the state, not only in the refusal
        told = gate.finish(self.p, self.RUN, self.space, self.wt)["told"]
        self.assertIn("it is stopped", told)
        self.assertIn("v3.2.32", told)
        self.assertNoHash(told)

    def test_a_holds_words_reach_the_hand_in_public(self):
        """#846's must-keep 4: the hold's reason comes from the runner's own words, which may carry a path or a name.
        What the hand-in tells is fixed words when the runner's carry a path of any kind (a home path, a pinned
        runtime socket), and the hand-in still goes out (finish refuses --told words that aren't public)."""
        from sync import public
        for said in ("its service at /home/someone/.local/share/x still runs",
                     "its service on /run/user/1000/herdr-core/shepherdr.sock still runs",
                     "its service on hc-1234.sock still runs",
                     "it can't be seen stopped: herdr-core's config.toml pins every session's socket to herdr: refused",
                     "it can't be seen stopped (herdr-core's config.toml pins every session's socket: the channel's core "
                     "would be Stable's: nothing was stopped)"):
            with self.subTest(said=said):
                self.setUp()
                self.plan("ok", doctor_fails=True, still_runs=said)
                install.baseline(self.p, self.RUN, self.space, live=False)
                self.settled(self.B)
                install.install(self.p, self.RUN, self.space, self.wt, self.B, live=False)
                self.attempt(install.health, self.p, self.RUN, self.space, self.wt, self.B, live=False, tag=False)
                back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
                self.assertEqual((back.get("outcome"), back.get("gate")), ("held", "rollback"), back)
                self.assertIn("may still run", back["refused"])
                for text in (back["refused"], gate.finish(self.p, self.RUN, self.space, self.wt)["told"]):
                    self.assertEqual(public.problems(text), [], text)
                    self.assertNotIn(".sock", text)
                    self.assertNotIn("/run/", text)
                    self.assertNotIn("/home/", text)
                    self.assertIn("may still run", text)
                    if "pins" in said:      # the cause stays, the pinned value never (round 3)
                        self.assertIn("pins every session's socket", text)
                        self.assertNotIn("to herdr", text)

    def test_a_failed_id_stays_in_the_record_after_its_release_is_pruned(self):
        """Review of 46563a1 (#846's must-keep 2): the record's `failed` kept only releases still on disk, so a pruned
        failed release could be installed again by its id. Failed ids are kept, whatever is on disk."""
        self.plan("ok")
        self.go(self.B)
        root = channel.root(self.p)
        root.save(dict(root.record(), failed=["pruned-long-ago"]))
        channel.note(self.p, self.B[:12], failed=False)
        channel.note(self.p, "another", failed=True)
        self.assertEqual(root.record()["failed"], ["pruned-long-ago", "another"])
        for n in range(60):     # no count evicts one: a failed id is a short string
            channel.note(self.p, f"f{n}", failed=True)
        self.assertIn("pruned-long-ago", root.record()["failed"])
        self.assertEqual(len(root.record()["failed"]), 62)
        self.assertIn(self.B[:12], root.record()["passed"])

    def test_a_failed_release_is_marked_where_the_units_boot_condition_reads_it(self):
        """The pipeline's unmark (a release that failed) leaves `.failed` in the release; the installer's unit has a
        drop-in with the condition that keeps `current` from starting at boot while it carries that mark."""
        self.plan("ok")
        self.go(self.B)
        channel.unmark(self.p, self.B)
        self.assertTrue(os.path.isfile(os.path.join(self.croot, "releases", self.B[:12], ".failed")))

    def test_a_failed_install_with_a_healthy_baseline_tells_what_insiders_still_runs(self):
        self.plan("ok")
        self.go(self.B)
        self.plan("failed", "ok")
        self.go(self.C, then=("health", "rollback"))
        told = gate.finish(self.p, self.RUN, self.space, self.wt)["told"]
        self.assertEqual(told, "Rolled back: the install of v3.2.32 failed at the update. Insiders still runs: v3.2.31.")

    def pipeline(self, step, *more):
        """`tools/pipeline <step> --channel insiders` as the walk calls it: its one JSON line."""
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "pipeline"), step, *more, "--run", self.RUN,
                            "--folder", self.space, "--root", self.home, "--channel", "insiders"],
                           capture_output=True, text=True, cwd=self.wt, timeout=120)
        self.assertEqual(r.stderr, "", "the step ends in its own line, never a traceback")
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_a_second_run_after_a_failed_first_install_passes_baseline(self):
        """dmalis/shepherdr#848: the first install failed and recorded the channel's empty baseline (no sha, no
        version); the next run sees no healthy release, the same baseline, so the step passes (it died on a KeyError)."""
        self.plan("failed")
        self.go(self.B, then=("health", "rollback"))
        recorded = state.load(self.p)["baseline"]
        self.assertEqual((recorded["sha"], recorded.get("first")), (None, True), "the failed first install's record")
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["baseline"]["sha"], out["captured"]), (True, None, False), out)
        self.assertEqual(state.load(self.p)["baseline"], recorded, "a pass changes nothing recorded")

    def test_the_first_baseline_meeting_a_release_only_its_installer_marked_healthy_holds(self):
        """The recorded first baseline (no healthy release) against a release Insiders' own installer marked healthy
        that no recorded run passed doctor on (its health never ran): held, saying so, never adopted (the Assistant's
        audit on #848: only a release a recorded run activated and passed doctor is taken)."""
        self.plan("ok")
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.B)
        install.install(self.p, self.RUN, self.space, self.wt, self.B, live=False)      # healthy, health never ran
        with state.locked(self.p) as st:
            st["phase"] = "settled"
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
        self.assertIn("which no recorded install run activated and passed doctor", out["why"])
        self.assertNoHash(out["why"])
        self.assertIsNone(state.load(self.p)["baseline"]["sha"], "nothing adopted")

    def test_a_recorded_baseline_meeting_a_release_a_run_passed_doctor_on_adopts_it(self):
        """A stored healthy baseline (C), and Insiders' record back on B, which a recorded install run of this channel
        activated and passed doctor on (its installs): Insiders' record is what it runs, so B is adopted and said."""
        self.plan("ok", "ok")
        self.go(self.B)
        self.go(self.C)
        self.assertEqual(state.load(self.p)["baseline"]["sha"], self.C)
        with open(os.path.join(self.croot, "installed.json")) as f:
            rec = json.load(f)
        with open(os.path.join(self.croot, "installed.json"), "w") as f:
            json.dump(dict(rec, healthy=self.B[:12]), f)
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["baseline"]["sha"], out.get("adopted")), (True, self.B, True), out)
        self.assertIn("Taken as the baseline", out["says"])
        self.assertNoHash(out["says"])
        self.assertEqual(state.load(self.p)["baseline"]["sha"], self.B)
        self.assertEqual(self.pipeline("baseline")["ok"], True, "then it is the baseline")

    def test_a_release_that_failed_doctor_behind_a_refused_rollback_is_held_never_adopted(self):
        """The Assistant's audit (a Codex check of 62ddc86): C passes its activation, doctor fails, the rollback is
        refused before anything switches (broken), the person clears broken. Insiders' record no longer names C
        healthy, and the next run holds, saying C failed, never adopting it."""
        self.plan("ok")
        self.go(self.B)
        self.plan("ok", "ok", doctor_fails=True)
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.C)
        install.install(self.p, self.RUN, self.space, self.wt, self.C, live=False)
        with open(os.path.join(self.croot, "installed.json")) as f:
            self.assertEqual(json.load(f).get("healthy"), self.C[:12], "C passed its activation")
        got = self.attempt(install.health, self.p, self.RUN, self.space, self.wt, self.C, live=False, tag=False)
        self.assertEqual(got.get("outcome"), "rollback", got)
        open(os.path.join(self.croot, "source", "stray.txt"), "w").write("x\n")     # the rollback's checks refuse
        back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual(back.get("outcome"), "broken", back)
        with open(os.path.join(self.croot, "installed.json")) as f:
            self.assertNotEqual(json.load(f).get("healthy"), self.C[:12], "Insiders' record stops naming C healthy")
        self.assertFalse(os.path.exists(os.path.join(self.croot, "releases", self.C[:12], ".healthy")))
        os.remove(os.path.join(self.croot, "source", "stray.txt"))
        with state.locked(self.p) as st:
            state.clear_broken(st, env={})
            state.take_lease(st, self.RUN, self.space, owner=lambda *a: "done")
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
        self.assertIn("failed at", out["why"])
        self.assertNotIn("by hand", out["why"])
        self.assertNoHash(out["why"])
        self.assertEqual(state.load(self.p)["baseline"]["sha"], self.B, "never adopted")
        with open(os.path.join(self.croot, "installed.json")) as f:     # even were its record to name C again
            rec = json.load(f)
        with open(os.path.join(self.croot, "installed.json"), "w") as f:
            json.dump(dict(rec, healthy=self.C[:12]), f)
        open(os.path.join(self.croot, "releases", self.C[:12], ".healthy"), "w").write("1\n")
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"]), (False, "held"), out)
        self.assertIn("failed at", out["why"])
        self.assertEqual(state.load(self.p)["baseline"]["sha"], self.B, "never adopted")

    def marked(self, sha):
        return os.path.exists(os.path.join(self.croot, "releases", sha[:12], ".healthy"))

    def record(self):
        with open(os.path.join(self.croot, "installed.json")) as f:
            return json.load(f)

    def failed_at_current(self):
        """The 2026-12-04 incident's state: B, then C, installed and passed doctor; C's next candidate failed and so did
        the rollback's update back to C, so C is quarantined and listed failed while current still names it, nothing
        running; the person cleared broken. B is whole, marked healthy and listed passed: the way back."""
        self.plan("ok")
        self.go(self.B)
        self.plan("ok")
        self.go(self.C)
        with state.locked(self.p) as st:
            state.quarantine(st, self.C, "the rollback's update")
            st["phase"] = "broken"
        channel.unmark(self.p, self.C)
        with state.locked(self.p) as st:
            state.clear_broken(st, env={})
        self.assertEqual(self.current(), self.C[:12])
        self.assertIn(self.C[:12], self.record()["failed"])
        self.assertIn(self.B[:12], self.record()["passed"])
        self.assertTrue(self.marked(self.B))

    PERSON = [(4242, "bash", {}), (1, "systemd", {})]     # a terminal of the developer's own: no agent above it

    def settle(self, dry_run=False, **kw):
        """settle-failed as the developer, from a terminal of their own: its outcome, or its refusal."""
        return self.attempt(channel.settle_failed, self.p, dry_run=dry_run, live=False,
                            **{"env": {}, "procs": self.PERSON, **kw})

    def unchanged(self, then):
        self.assertEqual(self.current(), then["current"])
        self.assertEqual(self.record(), then["record"])
        self.assertEqual(state.load(self.p), then["state"])

    def snapshot(self):
        return {"current": self.current(), "record": self.record(), "state": state.load(self.p)}

    def test_settle_failed_moves_current_back_to_the_last_release_that_passed_and_starts_nothing(self):
        """The 2026-12-04 incident: current named a release the pipeline failed and quarantined (the rollback's update
        failed too, nothing swapped), so every baseline step held, and no step settled it but by starting something:
        the hold's own --status points current back and starts the way back. The developer's settle-failed moves
        current, the link alone, onto the installer's way back (whole, healthy, passed), names it healthy in Insiders'
        record and the pipeline's baseline; its dry run first says so and changes nothing. Then the baseline step
        passes, never asking --status, and the next merge installs over it."""
        self.failed_at_current()
        with state.locked(self.p) as st:
            state.take_lease(st, self.RUN, self.space, owner=lambda *a: "done")
        # the runner's --status kept out: with a stop it can see, it would point current back and START the way back
        with mock.patch.object(channel, "stop_failed", return_value=(False, None, None)):
            held = self.attempt(install.baseline, self.p, self.RUN, self.space, live=False)
        self.assertEqual((held["outcome"], held["gate"]), ("held", "baseline"), held)
        self.assertIn("which failed at the rollback's update", held["refused"])
        with state.locked(self.p) as st:
            st["lease"] = None
        calls, then = len(self.calls()), self.snapshot()
        dry = self.settle(dry_run=True)
        self.assertEqual((dry.get("dry_run"), dry["from"], dry["to"], dry["baseline"]["sha"]),
                         (True, self.C[:12], self.B[:12], self.B), dry)
        self.assertIn("would", dry["says"])
        self.unchanged(then)
        out = self.settle()
        self.assertEqual((out.get("dry_run"), out["from"], out["to"]), (False, self.C[:12], self.B[:12]), out)
        self.assertEqual(self.current(), self.B[:12])
        rec = self.record()
        self.assertEqual(rec["healthy"], self.B[:12])
        self.assertIn(self.C[:12], rec["failed"], "C stays failed, never started again")
        self.assertTrue(os.path.exists(os.path.join(self.croot, "releases", self.C[:12], ".failed")))
        st = state.load(self.p)
        self.assertEqual((st["phase"], st["lease"], st["baseline"]["sha"], st.get("settling")), (None, None, self.B,
                                                                                                None), st)
        self.assertEqual(st["quarantine"], then["state"]["quarantine"], "the quarantine is never lifted")
        self.assertEqual(len(self.calls()), calls, "nothing asked of the runner: nothing started")
        with state.locked(self.p) as st:
            state.take_lease(st, self.RUN, self.space, owner=lambda *a: "done")
        with mock.patch.object(channel, "stop_failed", side_effect=AssertionError("--status is never asked")):
            ok = self.pipeline("baseline")
        self.assertEqual((ok["ok"], ok["baseline"]["sha"]), (True, self.B), ok)

    def test_settle_failed_on_the_real_home_disables_the_unit_before_the_link_moves_and_starts_nothing(self):
        """Codex's review: the unit's boot condition only reads current's own .failed mark, so once current names the
        way back a restart of the user manager would start it before the next install. Its unit is disabled first
        (the next install's activation enables it again); then point moves the link, after its own confirmed stop.
        Never a start, restart or enable."""
        from shepherdr_task import channel_install, channel_run
        self.failed_at_current()
        r = channel.root(self.p)
        r.real = True
        then = self.snapshot()

        def run(still):
            did = []
            with mock.patch.object(channel, "root", lambda p: r), \
                    mock.patch.object(channel_run, "stop_both", lambda root, **kw: did.append(("stop",)) or still), \
                    mock.patch.object(channel_install, "systemctl", lambda *a: did.append(a) or types.SimpleNamespace(
                        returncode=0)), \
                    mock.patch.object(channel_install, "point", lambda r, rid, **kw: did.append(("point", rid))), \
                    mock.patch.object(channel_install, "service", side_effect=AssertionError("nothing is started")):
                return self.settle(), did
        # the confirm check: a stop that can't be seen writes nothing, not even the unit's disable
        out, did = run("its scheduler still runs")
        self.assertIn("its scheduler still runs", out["refused"])
        self.assertEqual(did, [("stop",)])
        self.unchanged(then)
        out, did = run(None)
        self.assertEqual(out["to"], self.B[:12], out)
        self.assertEqual(did, [("stop",), ("disable", r.ch["unit"]), ("point", self.B[:12])])

    def test_settle_failed_refuses_and_changes_nothing_unless_it_is_that_state(self):
        """Only the developer's (allow-stable's caller rule), only with no run holding the lease, the phase none, no
        installer run under way, current naming a release the record lists failed and the pipeline quarantined, and a
        way back; and current moves only once both are seen stopped (point's own check): a refusal writes nothing."""
        from shepherdr_task import channel_install
        self.failed_at_current()
        then = self.snapshot()
        for kw in ({"env": {"CLAUDECODE": "1"}}, {"env": {"SHEPHERDR_GUARD_LIVE": "1"}},
                   {"procs": [(4242, "bash", {}), (4000, "claude", {}), (1, "systemd", {})]}):
            with self.subTest(kw=kw):
                self.assertIn("only the developer", self.settle(**kw)["refused"])
        cli = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "pipeline"), "settle-failed", "--root",
                              self.home, "--channel", "insiders"], capture_output=True, text=True, cwd=self.wt,
                             timeout=120, env=dict(os.environ, SHEPHERDR_GUARD_SESSION="shepherdr"))
        self.assertEqual((cli.returncode, cli.stderr), (1, ""), cli)
        self.assertIn("only the developer", json.loads(cli.stdout.strip().splitlines()[-1])["why"])
        with state.locked(self.p) as st:
            state.take_lease(st, self.RUN, self.space, owner=lambda *a: "done")
        self.assertIn("holds the lease", self.settle()["refused"])
        with state.locked(self.p) as st:
            st.update(lease=None, phase="held")
        self.assertIn("the phase is held", self.settle()["refused"])
        with state.locked(self.p) as st:
            st["phase"] = None
        outcome = os.path.join(self.croot, "state", "install-outcome.json")
        os.makedirs(os.path.dirname(outcome), exist_ok=True)
        with open(outcome, "w") as f:
            json.dump({"state": "running", "run": "SYNC-9"}, f)
        self.assertIn("installer run may still be under way", self.settle()["refused"])
        with open(outcome, "w") as f:
            f.write("{")        # the confirm check: an outcome that can't be read is never taken as no run
        self.assertIn("installer run may still be under way", self.settle()["refused"])
        os.remove(outcome)
        with state.locked(self.p) as st:
            kept, st["quarantine"] = st["quarantine"], []
        self.assertIn("isn't a release that failed and is quarantined", self.settle()["refused"])
        with state.locked(self.p) as st:
            st["quarantine"] = kept
        then["state"] = state.load(self.p)
        self.unchanged(then)
        with mock.patch.object(channel_install, "point", side_effect=channel_install.Refused(
                "current stays on it: its scheduler still runs: nothing was installed")), \
                mock.patch.object(channel_install, "service", side_effect=AssertionError("nothing is started")):
            self.assertIn("its scheduler still runs", self.settle()["refused"])
        self.unchanged(then)
        rec = self.record()
        with open(os.path.join(self.croot, "installed.json"), "w") as f:
            json.dump(dict(rec, passed=[]), f)
        self.assertIn("no release that passed doctor", self.settle()["refused"])
        with open(os.path.join(self.croot, "installed.json"), "w") as f:
            json.dump(rec, f)
        self.unchanged(then)
        other = os.path.join(self.tmp, "other-home")
        from shepherdr_task import layout
        layout.write_marker(layout.channel_root("insiders", other), "insiders")
        fresh = state.Paths(other, channel="insiders")
        self.assertIn("has none yet", self.attempt(channel.settle_failed, fresh, live=False, env={},
                                                   procs=self.PERSON)["refused"])
        self.assertFalse(os.path.exists(fresh.dir), "a refusal creates no pipeline folder or lock")
        os.rename(self.p.lock, self.p.lock + ".away")       # the confirm check: state there, its lock not
        self.assertIn("has none yet", self.settle(dry_run=True)["refused"])
        self.assertFalse(os.path.exists(self.p.lock), "a refusal creates no lock")
        os.rename(self.p.lock + ".away", self.p.lock)
        done = self.settle()
        self.assertEqual(done["to"], self.B[:12], done)
        self.assertIn("isn't a release that failed", self.settle()["refused"])

    def test_settle_failed_cut_short_after_the_link_moved_is_finished_by_the_next_call(self):
        """Codex's review: the record's save failing (a full disk) after the link moved left current on the way back,
        unnamed healthy and not the baseline: every retry refused and the baseline held. The plan is saved before
        anything moves, so the next call finishes it."""
        from shepherdr_task import channel_install
        self.failed_at_current()
        with mock.patch.object(channel_install.Root, "save", side_effect=OSError(28, "No space left on device")), \
                self.assertRaises(OSError):
            channel.settle_failed(self.p, live=False, env={}, procs=self.PERSON)
        self.assertEqual(self.current(), self.B[:12], "the link moved")
        self.assertEqual(state.load(self.p)["settling"], {"from": self.C[:12], "to": self.B[:12]})
        out = self.settle()
        self.assertEqual((out["from"], out["to"]), (self.C[:12], self.B[:12]), out)
        self.assertEqual(self.record()["healthy"], self.B[:12])
        st = state.load(self.p)
        self.assertEqual((st["baseline"]["sha"], st.get("settling")), (self.B, None))

    def test_a_release_that_failed_doctor_loses_its_mark_at_once_and_is_never_fallen_back_to(self):
        """dmalis/shepherdr#848, Codex's check of the activation fix: C passed its activation, the pipeline's doctor
        failed on it and the rollback to B went well, yet C kept its healthy mark, so D's failed activation fell back
        to C. The failure takes C's mark away at once, before the rollback, and D's failed activation goes back to B,
        by the installer's own way back."""
        self.plan("ok")
        self.go(self.B)
        self.plan("ok", "ok", doctor_fails=True)
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.C)
        install.install(self.p, self.RUN, self.space, self.wt, self.C, live=False)
        self.assertTrue(self.marked(self.C), "C passed its activation")
        got = self.attempt(install.health, self.p, self.RUN, self.space, self.wt, self.C, live=False, tag=False)
        self.assertEqual(got.get("outcome"), "rollback", got)
        self.assertFalse(self.marked(self.C), "at once, whatever happens next")
        self.assertNotEqual(self.record().get("healthy"), self.C[:12])
        self.assertIn(self.C[:12], self.record().get("failed"))
        self.cfg = json.load(open(self.cfg_path))
        self.cfg["doctor_fails"] = False
        self.save()
        back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual((back.get("outcome"), back.get("baseline")), ("rolled-back", self.B), back)
        self.assertFalse(self.marked(self.C), "still not healthy once B is back")
        D = self.commit("3.2.33")
        git(self.dev, "push", "-q", "origin", "main")
        git(self.wt, "fetch", "-q", "origin")
        self.plan("failed", "ok")
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(D)
        self.attempt(install.install, self.p, self.RUN, self.space, self.wt, D, live=False)
        self.assertEqual(self.current(), self.B[:12], "D's failed activation falls back to B, never to C")

    def test_a_rollback_whose_checkout_fails_never_leaves_the_candidate_healthy(self):
        """The run died before it read C's outcome (C passed its activation, so its installer marked it healthy), and
        the rollback's checkout fails: broken, and C is no longer healthy in Insiders' record."""
        self.plan("ok")
        self.go(self.B)
        self.plan("ok")
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.C)
        install.install(self.p, self.RUN, self.space, self.wt, self.C, live=False)
        with state.locked(self.p) as st:      # as the run left it: installing, its ask recorded, no outcome read
            st["phase"] = "installing"
            st["install"] = dict(st["install"], update=None)
        self.assertTrue(self.marked(self.C))
        with mock.patch.object(install, "checkout", return_value=False):
            back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual(back.get("outcome"), "broken", back)
        self.assertFalse(self.marked(self.C))
        self.assertNotEqual(self.record().get("healthy"), self.C[:12])
        self.assertIn(self.C[:12], self.record().get("failed"))

    def test_with_no_baseline_recorded_a_quarantined_release_is_held_never_taken(self):
        """Codex's check: with no saved baseline, the step took what installed.json names unchecked. A quarantined
        release (here still marked healthy, as a quarantine before this fix left it) is never the baseline: held,
        saying what was found, and its mark goes."""
        self.plan("ok")
        self.go(self.B)
        with state.locked(self.p) as st:
            st["baseline"] = None
            state.quarantine(st, self.B, "health (doctor)")
        self.assertTrue(self.marked(self.B))
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
        self.assertIn("which failed at health (doctor)", out["why"])
        self.assertNoHash(out["why"])
        self.assertIsNone(state.load(self.p).get("baseline"), "nothing captured")
        self.assertFalse(self.marked(self.B), "a quarantined release is never left marked healthy")
        self.assertEqual(self.current(), self.B[:12], "Insiders still runs it")
        again = self.pipeline("baseline")       # the record no longer names it healthy; current still does
        self.assertEqual((again["ok"], again["outcome"], again["why"]), (False, "held", out["why"]), again)
        self.assertIsNone(state.load(self.p).get("baseline"), "never an empty first baseline captured over it")

    def test_a_recorded_baseline_that_failed_is_held_never_passed(self):
        """Codex's check: a saved baseline that matches what Insiders runs passed unchecked. Once it failed (here the
        quarantine names it), the step holds, saying so."""
        self.plan("ok")
        self.go(self.B)
        with state.locked(self.p) as st:
            state.quarantine(st, self.B, "health on the baseline (doctor)")
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
        self.assertIn("which failed at health on the baseline (doctor)", out["why"])
        self.assertNoHash(out["why"])
        again = self.pipeline("baseline")
        self.assertEqual((again["ok"], again["outcome"], again["why"]), (False, "held", out["why"]), again)

    def test_a_rollback_through_an_older_installer_never_starts_the_failed_candidate_again(self):
        """Codex's review: the rollback's update runs the baseline's own installer, which may be older than this fix.
        Its recover, blind to the record's `failed`, finishes (starts and marks healthy) a whole release `current`
        names that isn't healthy: the candidate whose mark the failure took. Before the update is asked, current is
        moved to the installer's way back, so it never finds one."""
        self.plan("ok")
        self.go(self.B)
        self.plan("ok", "ok", doctor_fails=True, older=True)
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.C)
        install.install(self.p, self.RUN, self.space, self.wt, self.C, live=False)
        got = self.attempt(install.health, self.p, self.RUN, self.space, self.wt, self.C, live=False, tag=False)
        self.assertEqual((got.get("outcome"), self.current()), ("rollback", self.C[:12]), got)
        self.cfg = json.load(open(self.cfg_path))
        self.cfg["doctor_fails"] = False
        self.save()
        back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual((back.get("outcome"), back.get("baseline")), ("rolled-back", self.B), back)
        self.assertNotIn(["finished", self.C[:12]], self.calls(), "the older installer never started C again")
        self.assertFalse(self.marked(self.C))
        self.assertEqual(self.current(), self.B[:12])

    def test_a_rollback_with_no_way_back_first_never_asks_an_older_installer(self):
        """Codex's second review: when current can't be moved off the failed candidate first (no release that passed
        doctor to go back to: here the baseline's mark is gone), the older installer would still find the candidate
        and finish it. The rollback asks for no update and holds, saying so; current and the marks stay as they were.
        Codex's third review: the failed candidate is stopped all the same, by the installing runner's --status, never
        the baseline's older one, which says it stopped and starts it (the Assistant's check of 0786f21). The hold's
        reason reaches the hand-in."""
        self.plan("ok")
        self.go(self.B)
        self.plan("ok", "ok", doctor_fails=True, older=True)
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.C)
        install.install(self.p, self.RUN, self.space, self.wt, self.C, live=False)
        got = self.attempt(install.health, self.p, self.RUN, self.space, self.wt, self.C, live=False, tag=False)
        self.assertEqual((got.get("outcome"), self.current()), ("rollback", self.C[:12]), got)
        os.remove(os.path.join(self.croot, "releases", self.B[:12], ".healthy"))
        asked = len(self.calls())
        back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual((back.get("outcome"), back.get("gate")), ("held", "rollback"), back)
        self.assertIn("v3.2.32, which isn't healthy, and has no release that passed doctor to go back to", back["refused"])
        self.assertIn("; it is stopped", back["refused"])
        self.assertNoHash(back["refused"])
        calls = self.calls()[asked:]
        self.assertEqual([c for c in calls if "--no-wait" in c], [], "no update asked")
        self.assertIn(["stopped", self.C[:12]], calls)
        self.assertEqual(calls[0][calls[0].index("--source") + 1], channel.own_code(), "by the installing runner")
        self.assertNotIn(["older started", self.C[:12]], calls)
        self.assertEqual(self.current(), self.C[:12])
        self.assertFalse(self.marked(self.C))
        self.assertIsNone((state.load(self.p).get("rollback") or {}).get("ask"))
        self.assertEqual(state.load(self.p).get("phase"), "rolling-back")
        self.assertEqual(gate.finish(self.p, self.RUN, self.space, self.wt)["told"],
                         back["refused"] + ". Nothing installs until it is looked at.")

    def test_a_failed_release_is_stopped_by_the_installing_runner_never_an_older_one(self):
        """The Assistant's check of 0786f21: the failed release's own runner, or the channel checkout's (a rollback
        moves it to the baseline), may be older than this fix: it can say the release stopped, or start it. Real
        runner paths here (no runner override): an older runner under releases/ and in the checkout never runs; the
        pipeline's own checkout stops it."""
        self.plan("ok", doctor_fails=True)
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.B)
        install.install(self.p, self.RUN, self.space, self.wt, self.B, live=False)
        got = self.attempt(install.health, self.p, self.RUN, self.space, self.wt, self.B, live=False, tag=False)
        self.assertEqual((got.get("outcome"), self.current()), ("rollback", self.B[:12]), got)
        older = ("import json, os, sys\n"
                 "open(json.load(open(os.environ['FAKE_CH']))['log'], 'a').write(json.dumps(['older ran', __file__]) + '\\n')\n"
                 "print(json.dumps({'state': 'ok', 'started': ['its service started']}))\n")
        ours = os.path.join(self.tmp, "ours")       # the pipeline's own checkout: this fix's runner
        for top, body in ((os.path.join(self.croot, "releases", self.B[:12]), older),
                          (install.site(self.p, False).folder, older), (ours, FAKE_RUNNER)):
            os.makedirs(os.path.join(top, os.path.dirname(channel.RUNNER)), exist_ok=True)
            with open(os.path.join(top, channel.RUNNER), "w") as f:
                f.write(body)
        os.makedirs(os.path.join(ours, "bin"))
        shutil.copy(os.path.join(self.croot, "releases", self.B[:12], "bin", "shepherdr"), os.path.join(ours, "bin"))
        with mock.patch.dict(os.environ, {"FAKE_OURS": ours}), mock.patch.object(channel, "own_code", lambda: ours, create=True):
            os.environ.pop("FORK_SYNC_CHANNEL_RUNNER")
            back = self.attempt(install.rollback, self.p, self.RUN, self.space, live=False)
        self.assertEqual(back.get("outcome"), "rolled-back", back)
        self.assertIn("Insiders stays stopped", back["report"])
        self.assertEqual([c for c in self.calls() if c[0] == "older ran"], [])
        self.assertIn(["stopped", self.B[:12]], self.calls())

    def test_a_recorded_baseline_meeting_a_release_no_install_run_made_holds_saying_what_was_found(self):
        """A stored healthy baseline (B) and Insiders' record naming C healthy, which no recorded install run of this
        channel made: held, saying what was found, never guessing "installed by hand"."""
        self.plan("ok")
        self.go(self.B)
        rel = os.path.join(self.croot, "releases", self.C[:12])
        os.makedirs(rel)
        for mark in (".complete", ".healthy"):
            open(os.path.join(rel, mark), "w").write("1\n")
        with open(os.path.join(self.croot, "installed.json")) as f:
            rec = json.load(f)
        with open(os.path.join(self.croot, "installed.json"), "w") as f:
            json.dump(dict(rec, healthy=self.C[:12]), f)
        git(os.path.join(self.croot, "source"), "fetch", "-q", "fork", "main")
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
        self.assertIn("Insiders runs ", out["why"])
        self.assertIn("which no recorded install run activated and passed doctor", out["why"])
        self.assertNotIn("by hand", out["why"])
        self.assertNoHash(out["why"])
        self.assertEqual(state.load(self.p)["baseline"]["sha"], self.B, "nothing adopted")

    def test_a_healthy_release_whose_commit_the_checkout_cant_find_is_not_the_empty_baseline(self):
        """A release installed by hand from a commit the pipeline's checkout lacks is healthy with no sha and no
        version, still not the empty first baseline: held, never passed (the reviewer's repro)."""
        self.plan("failed")
        self.go(self.B, then=("health", "rollback"))
        rel = os.path.join(self.croot, "releases", "0123456789ab")
        os.makedirs(rel)
        open(os.path.join(rel, ".healthy"), "w").write("1\n")
        with open(os.path.join(self.croot, "installed.json"), "w") as f:
            json.dump({"healthy": "0123456789ab", "channel": "insiders"}, f)
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
        self.assertIn("which no recorded install run activated and passed doctor", out["why"])
        self.assertNotIn("by hand", out["why"])
        self.assertIn("0123456789ab", out["why"], "a release the checkout has no commit for: only its id names it")

    def test_a_baseline_whose_healthy_release_is_gone_holds_in_words(self):
        """The reverse: a recorded healthy baseline and no healthy release to be seen. Held, with a line, no TypeError."""
        self.plan("ok")
        self.go(self.B)
        os.remove(os.path.join(self.croot, "releases", self.B[:12], ".healthy"))
        out = self.pipeline("baseline")
        self.assertEqual((out["ok"], out["outcome"], out["gate"]), (False, "held", "baseline"), out)
        self.assertIn("no healthy release", out["why"])
        self.assertIn(self.B[:12], out["why"])

    def test_the_walk_reports_a_steps_error_never_a_bare_not_ok(self):
        """A step that dies without its line (a traceback on stderr) is reported with that error, not as {ok: false}:
        the walk's step carries it to the agent that decides."""
        from sync import walk
        crash = os.path.join(self.tmp, "crash.py")
        with open(crash, "w") as f:
            f.write("raise KeyError('version')\n")
        w = walk.Walk(self.RUN, self.space, self.wt, root=self.home, channel="insiders", tasks={})
        with mock.patch.object(walk, "SYNC", crash):
            out = w.sync("baseline")
        self.assertFalse(out["ok"])
        self.assertIn("KeyError", out["why"])
        self.assertIn("version", out["why"])
        self.assertEqual(w.steps, [["baseline", False, "stop"]])

    def test_a_refused_ask_holds_before_anything_moves(self):
        self.plan("ok", refuse=True)
        out = self.go(self.B, then=())
        self.assertEqual((out[0][1].get("outcome"), out[0][1].get("gate")), ("held", "permission"), out)
        self.assertFalse(os.path.exists(os.path.join(self.croot, "source")))
        self.assertFalse(os.path.lexists(os.path.join(self.croot, "current")))

    def test_a_run_that_died_before_its_ask_resumes_on_the_channels_own_checks(self):
        """Phase installing with nothing asked (the run died between its checks and the ask): the next run asks with
        the channel's own checks, never Stable's updater, hook files or install folder."""
        self.plan("ok")
        install.baseline(self.p, self.RUN, self.space, live=False)
        self.settled(self.B)
        with state.locked(self.p) as st:
            state.set_phase(st, "installing")
            st["install"] = {"sha": self.B, "version": "3.2.31", "baseline": None, "base_version": None,
                             "at": state.stamp(), "before": {"record": None}, "ask": None, "update": None, "health": None}
        out = self.attempt(install.install, self.p, self.RUN, self.space, self.wt, self.B, live=False)
        self.assertEqual(out.get("update"), "ok", out)
        self.assertFalse(os.path.exists(self.stable_folder))

    def test_settle_takes_mains_tip_for_the_first_install(self):
        from sync import merged
        install.baseline(self.p, self.RUN, self.space, live=False)
        out = merged.settle(self.p, self.RUN, self.space, self.wt)
        self.assertEqual((out["path"], out["candidate"]), (merged.PATH, self.C), out)
        self.assertFalse(out["rehearse"], "a channel's install never waits on Stable's rehearsal (it records into "
                                          "Stable's state, so the channel's run would wait for ever)")
        self.assertFalse(os.path.exists(self.stable.dir))

    def test_the_walk_carries_the_channel_and_names_it_in_its_words(self):
        from sync import walk
        w = walk.Walk(self.RUN, self.space, self.wt, root=self.home, channel="insiders", tasks={})
        self.assertIn("--channel insiders", w.call_again())
        self.assertIn("--channel insiders", w.again("install", "later")["command"])
        w.progress["items"] = [{"pr": 3, "title": "A lighter first screen", "summary": "The first screen is lighter."}]
        self.assertEqual(w.words(), "New on Shepherdr Insiders: The first screen is lighter.")

    def test_the_issues_step_says_nothing_to_stables_issues_for_a_channel(self):
        """`sync issues --channel insiders` (an agent following the skill by hand) writes and reads nothing on GitHub:
        no "Live since" comment, no Triage close, no device check."""
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "pipeline"), "issues", self.C, "--run", self.RUN,
                            "--folder", self.space, "--root", self.home, "--channel", "insiders"],
                           capture_output=True, text=True, cwd=self.wt, timeout=120)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((r.returncode, out["ok"], out["skipped"]), (0, True, "insiders"), r.stdout + r.stderr)
        self.assertIn("report nothing to Stable's issues", out["why"])

    def test_the_sync_command_takes_the_channel(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "pipeline"), "preflight", "--run", self.RUN,
                            "--folder", self.space, "--root", self.home, "--channel", "insiders"],
                           capture_output=True, text=True, cwd=self.wt, timeout=120)
        self.assertNotIn("invalid choice", r.stderr)
        self.assertFalse(os.path.exists(self.stable.dir), "a channel's call keeps Stable's state as it is")


if __name__ == "__main__":
    unittest.main()
