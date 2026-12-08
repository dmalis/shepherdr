"""The merge gate: checks, the merge itself, and what comes after it."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
from task_kit import PrLooks, Store


class DoneWorktreesGo(unittest.TestCase):
    """SHEP-161: a Done task whose agent was still open when it finished keeps its worktree only until
    its agents are gone; leftovers from before go on the next pass. Never with uncommitted work, never
    a folder a terminal is live in. A throwaway git repo; hc is never run."""

    def setUp(self):
        from unittest import mock
        import shutil
        sys.path.insert(0, BIN)
        import shepherdr_task.github as github
        import shepherdr_task.tick as tick
        self.github, self.tick = github, tick
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.main, wt = os.path.join(self.root, "repo"), os.path.join(self.root, "wt")
        self.git(self.root, "init", "-q", "-b", "main", self.main)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git(self.main, "config", k, v)
        self.git(self.main, "commit", "-q", "--allow-empty", "-m", "base")
        self.git(self.main, "worktree", "add", "-q", "-b", "task/1", wt, "HEAD")
        self.git(wt, "commit", "-q", "--allow-empty", "-m", "reactions")
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.live, self.others = [], []  # the task's live terminals; every live terminal (hc ls)
        self.store = Store([{"id": 1, "title": "Reactions", "state": "running", "mode": "worktree", "worktree": wt,
                             "branch": "task/1", "base": "main", "merged": True, "agents": []}])
        self.store.loc["folder"] = self.main
        self.task = self.store.data["tasks"][0]
        live = lambda key: list(self.live)
        for mod, name, value in ((github, "live_agents", live), (github, "live_helpers", lambda key: []),
                                 (github, "detail", lambda k: k),
                                 (github, "hc_json", lambda *a: {"terminals": self.live + self.others}),
                                 (tick, "live_agents", live), (tick, "detail", lambda k: k),
                                 (tick, "refresh_sessions", lambda *a: None), (tick, "quiet_hc", self.end),
                                 (tick, "store_files", lambda folder=None: ["/f.json"]),
                                 (tick, "read_list", lambda p: {"folder": self.main, "tasks": self.store.data["tasks"]}),
                                 (tick, "locate", lambda f: self.store.loc), (tick, "Store", lambda loc: self.store),
                                 (tick.time, "sleep", lambda n: None)):
            p = mock.patch.object(mod, name, value, create=True)  # create: the test runs on the code before too
            p.start()
            self.addCleanup(p.stop)

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def end(self, verb, k):
        self.live = [x for x in self.live if x is not k]
        return subprocess.CompletedProcess([], 0)

    def agent_open(self):
        self.live = [{"address": "t1", "state": "live", "agent": "claude", "status": "idle", "cwd": self.task["worktree"],
                      "labels": {"shepherdr.role": "worker"}}]

    def later(self, ms):
        for k in ("done_at", "ended_at", "worktree_kept"):
            if self.task.get(k):
                self.task[k] -= ms

    def pass_(self):
        report = {}
        self.tick.end_done_pass(report)
        return report

    def test_its_worktree_goes_once_its_agent_ended(self):
        self.agent_open()
        self.github.finish(self.store, self.task)
        self.assertTrue(os.path.isdir(self.task["worktree"]))  # its agent still open: kept for now
        self.later(self.tick.DONE_GRACE_MS + 1000)
        self.pass_()                                             # the agent ends
        self.assertEqual(self.live, [])
        report = self.pass_()                                    # nothing left of it: its worktree goes
        self.assertFalse(os.path.isdir(self.task["worktree"]))
        self.assertEqual(self.git(self.main, "branch", "--list", "task/1"), "")
        self.assertEqual(report["worktrees_removed"], [{"task": "SHEP-1", "path": self.task["worktree"]}])
        self.assertEqual(self.pass_(), {})                       # then never looked at again

    def test_a_leftover_from_before_goes_on_the_next_pass(self):
        self.task.update(state="done", done_at=1000, ended_at=2000)
        self.pass_()
        self.assertFalse(os.path.isdir(self.task["worktree"]))

    def test_uncommitted_work_keeps_it(self):
        self.task.update(state="done", done_at=1000, ended_at=2000)
        with open(os.path.join(self.task["worktree"], "a.txt"), "w") as f:
            f.write("x")
        self.git(self.task["worktree"], "add", "a.txt")
        self.pass_()
        self.assertTrue(os.path.isdir(self.task["worktree"]))
        self.assertIn("worktree_kept", self.task)
        self.git(self.task["worktree"], "reset", "-q", "--hard")
        self.pass_()                                             # not looked at again at once
        self.assertTrue(os.path.isdir(self.task["worktree"]))
        self.later(3600000)  # TIDY_AGAIN_MS
        self.pass_()                                             # clean since: it goes
        self.assertFalse(os.path.isdir(self.task["worktree"]))

    def test_new_commits_after_the_merge_keep_it(self):
        self.task.update(state="done", done_at=1000, ended_at=2000)
        self.git(self.task["worktree"], "commit", "-q", "--allow-empty", "-m", "after the merge")
        self.pass_()
        self.assertTrue(os.path.isdir(self.task["worktree"]))
        self.assertEqual(self.git(self.main, "branch", "--list", "--format=%(refname:short)", "task/1"), "task/1")

    def test_a_terminal_in_it_keeps_it(self):
        self.task.update(state="done", done_at=1000, ended_at=2000)
        self.others = [{"address": "t9", "state": "live", "cwd": os.path.join(self.task["worktree"], "web")}]
        self.pass_()
        self.assertTrue(os.path.isdir(self.task["worktree"]))
        self.others = [{"address": "t9", "state": "live", "cwd": self.task["worktree"] + "-other"}]
        self.later(3600000)  # TIDY_AGAIN_MS
        self.pass_()
        self.assertFalse(os.path.isdir(self.task["worktree"]))

    def test_done_by_hand_unmerged_keeps_it(self):
        self.git(self.main, "reset", "-q", "--hard", "HEAD~1")  # its work never merged
        self.task.update(state="done", done_at=1000, ended_at=2000, merged=False)
        self.pass_()
        self.assertTrue(os.path.isdir(self.task["worktree"]))
        self.assertEqual(self.git(self.main, "branch", "--list", "--format=%(refname:short)", "task/1"), "task/1")

    def auto_merge(self, status):
        """The tick's auto-merge of a Ready task whose pull request GitHub merged: merge_now() with its
        agent at the given status (SHEP-188). Nothing but GitHub and git is stubbed."""
        from unittest import mock
        from cmdspace import commands
        wt = self.task["worktree"]
        self.live = [{"address": "t1", "state": "live", "agent": "claude", "status": status, "cwd": wt,
                      "labels": {"shepherdr.role": "worker"}}]
        self.task.update(state="ready", merged=False, auto_merge="checks", pr={"number": 5, "repo": "o/r"})
        merged = {"state": "MERGED", "mergeCommit": {"oid": "f00"}}
        for name, value in (("pr_view", lambda t: merged), ("note_checks", lambda s, t, v: None),
                            ("watch_main", lambda *a: None), ("update_main", lambda *a: None)):
            p = mock.patch.object(commands, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.assertIsNone(commands.merge_now(self.store, self.task))
        self.assertEqual(self.task["state"], "done")
        return os.path.isdir(wt)

    def test_an_auto_merge_keeps_the_folder_while_its_agent_is_mid_turn(self):
        self.assertTrue(self.auto_merge("working"))              # its turn after ready: not pulled out
        self.live = []                                           # its agent ended (end_done after the grace)
        self.later(self.tick.DONE_GRACE_MS + 1000)
        self.pass_()
        self.assertFalse(os.path.isdir(self.task["worktree"]))   # then its worktree goes

    def test_an_auto_merge_while_its_agent_asks_keeps_the_folder(self):
        self.assertTrue(self.auto_merge("blocked"))

    def test_a_reviewer_that_outlived_its_worker_ends_with_the_task_never_mid_turn(self):
        """dmalis/shepherdr#544 (review round 1): a reviewer Herdr started outlives its worker; once the task is Done it
        ends as an agent does: left alone while at work on its turn, its worktree and temp folder kept till it has."""
        from unittest import mock
        import shepherdr_task.agents as agents
        rv = {"address": "t7", "state": "live", "agent": "codex", "status": None, "parent": "t1",
              "labels": {"shepherdr.role": "reviewer", "shepherdr.review": "rv-1"}}   # review round 2: on its start screen, no status
        orphans = [rv]
        for mod in (agents, self.github):   # one of the task's helpers, as hc ls shows it
            p = mock.patch.object(mod, "orphans" if mod is agents else "live_helpers", lambda key: list(orphans), create=True)
            p.start()
            self.addCleanup(p.stop)
        real_end = self.end

        def end(verb, k):
            if k in orphans:
                orphans.remove(k)
            return real_end(verb, k)
        p = mock.patch.object(self.tick, "quiet_hc", end)
        p.start()
        self.addCleanup(p.stop)
        self.task["review_launches"] = [{"id": "rv-1", "address": "t7", "state": "running"}]
        self.github.finish(self.store, self.task)
        self.later(self.tick.DONE_GRACE_MS + 1000)
        self.pass_()
        self.pass_()
        self.assertEqual(orphans, [rv], "no status yet: left running")
        self.assertTrue(os.path.isdir(self.task["worktree"]), "kept while it reads it")
        rv["status"] = "working"
        self.pass_()
        self.assertEqual(orphans, [rv], "mid-turn: left running")
        # final check: blocked is mid-turn too, and past the agents' 15 minutes it is still left (the reviewer
        # watchdog ends a frozen one)
        rv["status"] = "blocked"
        self.pass_()
        rv["status"] = "working"
        self.later(self.tick.DONE_WORKING_MS + 1000)
        self.pass_()
        self.assertEqual(orphans, [rv], "never mid-turn")
        rv["status"] = "idle"
        self.pass_()
        self.assertEqual(orphans, [], "at rest: ended")
        self.pass_()
        self.assertFalse(os.path.isdir(self.task["worktree"]))

    def test_a_refused_reviewer_that_outlived_its_worker_ends_with_the_task(self):
        """dmalis/shepherdr#544, review round 3: one whose refusal is recorded stays in error (the watchdog leaves it
        running), so waiting for it to be at rest kept it, and the task's folders, for good."""
        from unittest import mock
        import shepherdr_task.agents as agents
        rv = {"address": "t7", "state": "live", "agent": "codex", "status": "error", "parent": "t1",
              "labels": {"shepherdr.role": "reviewer", "shepherdr.review": "rv-1"}}
        orphans = [rv]
        for mod in (agents, self.github):
            p = mock.patch.object(mod, "orphans" if mod is agents else "live_helpers", lambda key: list(orphans), create=True)
            p.start()
            self.addCleanup(p.stop)
        real_end = self.end

        def end(verb, k):
            if k in orphans:
                orphans.remove(k)
            return real_end(verb, k)
        p = mock.patch.object(self.tick, "quiet_hc", end)
        p.start()
        self.addCleanup(p.stop)
        self.task["review_launches"] = [{"id": "rv-1", "address": "t7", "state": "failed", "why": "an error"}]
        self.github.finish(self.store, self.task)
        self.later(self.tick.DONE_GRACE_MS + 1000)
        self.pass_()
        self.assertEqual(orphans, [rv], "an error with no refusal recorded: left for the person")
        self.task["review_launches"][0]["refused"] = True
        self.pass_()
        self.assertEqual(orphans, [], "its refusal recorded: ended")
        self.pass_()
        self.assertFalse(os.path.isdir(self.task["worktree"]))

    def test_an_auto_merge_with_its_agent_idle_still_removes_the_folder(self):
        self.assertFalse(self.auto_merge("idle"))                # as before: nothing mid-turn, gone at once


class MergedOnlyWithOwnWork(unittest.TestCase):
    """SHEP-23: a task counts as merged only when work of its own landed (its pull request merged, or
    commits made on its branch now in the base), never when its branch just caught up with main, and
    never while its agent is mid-turn. A throwaway git repo; hc and gh are never run."""

    def setUp(self):
        from unittest import mock
        import shutil
        sys.path.insert(0, BIN)
        from cmdspace import commands
        import shepherdr_task.tick as tick
        self.commands, self.tick = commands, tick
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.main, wt = os.path.join(self.root, "repo"), os.path.join(self.root, "wt")
        self.git(self.root, "init", "-q", "-b", "main", self.main)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git(self.main, "config", k, v)
        self.commit(self.main, "base")
        self.git(self.main, "worktree", "add", "-q", "-b", "task/1", wt, "HEAD")
        self.live = []  # the task's agents now (hc records)
        self.store = Store([{"id": 1, "title": "Reactions", "state": "running", "mode": "worktree", "worktree": wt,
                             "branch": "task/1", "base": "main", "start": self.git(wt, "rev-parse", "HEAD"), "agents": []}])
        self.store.loc["folder"] = self.main
        self.task = self.store.data["tasks"][0]
        done = lambda s, t, even_if_busy=False, quiet=False: t.update(state="done", **({"finished_quiet": True} if quiet else {}))
        for mod, name, value in ((tick, "live_agents", lambda key: self.live), (tick, "detail", lambda k: k), (tick, "finish", done),
                                 (tick, "watch_main", lambda *a: None), (commands, "finish", done),
                                 (commands, "open_store", lambda args, write=True, wait=None: self.store),
                                 (commands, "view", lambda s, t, live=None, helpers=(): dict(t)), (commands, "say", lambda *a: None),
                                 (commands, "live_agents", lambda key: self.live), (commands, "detail", lambda k: k)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, cwd, words):
        self.git(cwd, "commit", "-q", "--allow-empty", "-m", words)
        return self.git(cwd, "rev-parse", "HEAD")

    def merge_everywhere(self, merge):
        """Everywhere's Merge set in a settings file of the test's own (Shepherdr's default is Prototype's: checks)."""
        import json
        from unittest import mock
        import shepherdr_task.settings as settings
        path = os.path.join(self.root, "settings.json")
        with open(path, "w") as f:
            json.dump({"everywhere": {"tasks": {"merge": merge}}}, f)
        p = mock.patch.object(settings, "SETTINGS", path)
        p.start()
        self.addCleanup(p.stop)

    def tick_once(self):
        self.tick.facts(self.store, self.task, {"attention": [], "done": []})
        return self.task["state"], bool(self.task.get("merged"))

    def working(self):
        self.live = [{"address": "t1", "status": {"state": "working"}}]

    def test_a_fresh_branch_is_not_merged(self):
        self.assertEqual(self.tick_once(), ("running", False))

    def test_the_accept_card_says_whether_accept_merges(self):
        """SHEP-225 (#1046): the evidence says `merges` exactly when Accept will merge (its branch has work of its
        own): the card's button then reads "Accept and merge", else plain "Accept"."""
        from unittest import mock
        import shepherdr_task.proof as proof
        with mock.patch.object(proof, "artifacts_of", lambda folder: []):
            merges = lambda: proof.evidence(self.store, self.task)["merges"]
            self.assertFalse(merges())  # nothing of its own yet: Accept only marks it done
            self.commit(self.task["worktree"], "its work")
            self.assertTrue(merges())
            self.git(self.main, "merge", "-q", "--ff-only", "task/1")  # merged by hand: nothing left to merge
            self.assertFalse(merges())
            self.task["pr"] = {"number": 7, "url": "https://example.com/pr/7"}  # an open pull request is merged
            with mock.patch.object(proof, "checks_of", lambda t: {"state": "none", "text": ""}):
                self.assertTrue(merges())
            self.task.pop("pr")
            self.task.update(mode="here")  # worked in the folder itself: never merges
            self.assertFalse(merges())

    def test_a_merged_hand_in_keeps_what_it_changed_after_a_fast_forward(self):
        """dmalis/shepherdr#898: the task's record keeps its hand-in once merged. A fast-forward puts its tip on its
        base, so base...tip is empty: what it did is the record its hand-in kept (proof.keep_hand_in at ready), read
        after a fresh load, with nothing left to merge."""
        from unittest import mock
        import shepherdr_task.proof as proof
        wt = self.task["worktree"]
        with open(os.path.join(wt, "search.py"), "w") as f:
            f.write("index = {}\n")
        self.git(wt, "add", "search.py")
        self.git(wt, "commit", "-q", "-m", "an index for search")
        self.task.update(set={"proof": "off"})
        with mock.patch.object(self.commands, "merge_policy", lambda *a: "ask"), \
                mock.patch.object(self.commands, "github", lambda s: None), \
                mock.patch.object(self.commands, "github_unreachable", lambda s: None):
            self.commands.finalize(self.store, self.task)  # handed in: Ready
        self.assertEqual(self.task["state"], "ready")
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.task.update(state="done", merged=True)
        # a fresh load: the list saved to disk as the store saves it, then read back
        from shepherdr_task.store import read_list, write_list
        saved = os.path.join(self.root, "tasks.json")
        write_list(saved, self.store.data)
        self.store.data = read_list(saved)
        self.task = self.store.data["tasks"][0]
        with mock.patch.object(proof, "artifacts_of", lambda folder: []):
            got = proof.evidence(self.store, self.task)
            self.assertEqual([x["path"] for x in got["diff"]["list"]], ["search.py"])
            self.assertEqual([c["subject"] for c in got["commits"]["list"]], ["an index for search"])
            self.assertFalse(got["merges"])
            # merged with no record kept (handed in before this): worked out from base...tip, empty after a fast-forward
            self.task.pop("handed_in")
            self.assertEqual(proof.evidence(self.store, self.task)["diff"]["list"], [])

    def test_the_accept_card_shows_its_markdown_documents(self):
        """SHEP-273 (#1150): the evidence carries its new and changed Markdown files as they are on its branch, new
        ones first, a deleted one gone, other files never; `only` when every file it changed is Markdown."""
        from unittest import mock
        import shepherdr_task.proof as proof
        wt = self.task["worktree"]

        def write(path, text):
            os.makedirs(os.path.dirname(os.path.join(wt, path)) or wt, exist_ok=True)
            with open(os.path.join(wt, path), "w") as f:
                f.write(text)
            self.git(wt, "add", path)

        write("README.md", "# Old\n")
        write("gone.md", "bye\n")
        self.git(wt, "commit", "-q", "-m", "before")
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        with mock.patch.object(proof, "artifacts_of", lambda folder: []):
            docs = lambda: proof.evidence(self.store, self.task)["docs"]
            self.assertIsNone(docs())  # nothing of its own yet
            write("plans/q3.md", "# Plan\n\n- one\n")
            write("README.md", "# New\n")
            self.git(wt, "rm", "-q", "gone.md")
            self.git(wt, "commit", "-q", "-m", "the plan")
            d = docs()
            self.assertEqual([(x["path"], x["new"]) for x in d["list"]], [("plans/q3.md", True), ("README.md", False)])
            self.assertEqual(d["list"][0]["text"], "# Plan\n\n- one")
            self.assertTrue(d["only"])
            self.assertEqual(d["count"], 2)
            write("app.py", "print(1)\n")
            write("long.markdown", "line\n" * (proof.DOC_MAX // 4))
            self.git(wt, "commit", "-q", "-m", "code too")
            d = docs()
            self.assertFalse(d["only"])
            long = next(x for x in d["list"] if x["path"] == "long.markdown")
            self.assertTrue(long["cut"])
            self.assertLessEqual(len(long["text"]), proof.DOC_MAX)
            self.assertTrue(long["text"].endswith("line"))
            self.assertNotIn("app.py", [x["path"] for x in d["list"]])
            # worked in the folder itself: its commits there, read as they are now
            self.task.update(mode="here", started=0, ready_at=0)
            self.store.loc["folder"] = wt
            d = docs()
            self.assertIn("plans/q3.md", [x["path"] for x in d["list"]])
            self.assertNotIn("gone.md", [x["path"] for x in d["list"]])

    def test_a_branch_caught_up_with_main_is_not_merged(self):
        self.commit(self.main, "another task merged")
        self.git(self.task["worktree"], "merge", "-q", "--ff-only", "main")  # SHEP-17's agent
        self.assertEqual(self.tick_once(), ("running", False))
        self.assertNotIn("own", self.task)
        # Accepted so: done, nothing to merge, never "merged".
        self.task["state"] = "ready"
        import argparse
        self.commands.cmd_accept(argparse.Namespace(id="SHEP-1", json=True, folder=None))
        self.assertEqual(self.task["state"], "done")
        self.assertFalse(self.task.get("merged"))

    def test_a_branch_caught_up_with_origin_main_is_not_merged(self):
        self.git(self.main, "update-ref", "refs/remotes/origin/main", self.commit(self.main, "on GitHub"))
        self.git(self.main, "reset", "-q", "--hard", "HEAD~1")  # local main behind its remote
        self.git(self.task["worktree"], "merge", "-q", "--ff-only", "origin/main")
        self.assertEqual(self.tick_once(), ("running", False))
        self.git(self.main, "merge", "-q", "--ff-only", "origin/main")  # main pulled
        self.assertEqual(self.tick_once(), ("running", False))

    def test_its_commits_merged_by_hand_make_it_done(self):
        own = self.commit(self.task["worktree"], "reactions on the left")
        self.assertEqual(self.tick_once(), ("running", False))
        self.assertEqual(self.task["own"], own)
        self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.working()
        self.assertEqual(self.tick_once(), ("running", False))  # never under a working agent
        self.live = []
        self.assertEqual(self.tick_once(), ("done", True))

    def test_its_merged_pull_request_makes_it_done(self):
        self.commit(self.task["worktree"], "reactions on the left")
        self.task.update(state="ready", pr={"number": 610, "repo": "o/r", "checked": 0})
        with self.mock_pr({"state": "MERGED", "mergeCommit": {"oid": "f00"}}):
            self.working()
            self.assertEqual(self.tick_once(), ("ready", False))
            self.live, self.task["pr"]["checked"] = [], 0
            self.assertEqual(self.tick_once(), ("done", True))

    def mock_pr(self, v):
        from unittest import mock
        return mock.patch.object(self.tick, "pr_view", lambda t: v)

    # SHEP-59: a pull request squash-merged (its commits never in main), then ready: done, never a
    # second pull request; nor when its work is in main some other way (nothing left to merge).
    def change(self, cwd, words):
        with open(os.path.join(cwd, "reactions.txt"), "w") as f:
            f.write(words)
        self.git(cwd, "add", "reactions.txt")
        return self.commit(cwd, words)

    def squash_into_main(self):
        self.git(self.main, "merge", "-q", "--squash", "task/1")
        return self.commit(self.main, "SHEP-1 Reactions (#704)")

    def github(self, merged):
        """GitHub for o/r with these merged pull requests for the branch (none open); the gh calls."""
        from unittest import mock
        import shepherdr_task.github as github
        calls = []

        def fake(*a, **k):
            calls.append(a[:2])
            if a[:2] == ("pr", "list"):
                return True, json.dumps(merged if a[a.index("--state") + 1] == "merged" else []), ""
            if a[:2] == ("pr", "create"):
                return True, "https://github.com/o/r/pull/705", ""
            return True, "", ""
        for mod, name, value in ((github, "gh", fake), (github, "github", lambda s: "o/r"), (self.commands, "github", lambda s: "o/r"),
                                 (github, "watch_main", lambda *a: None), (self.commands, "watch_main", lambda *a: None),
                                 (self.tick, "github", lambda s: "o/r")):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        return calls

    def ready_now(self, pr_open=None):
        import argparse
        from unittest import mock
        with mock.patch.object(self.commands, "review_refusal", lambda *a: None), \
                mock.patch.object(self.commands, "find_proof", lambda *a: None), \
                mock.patch.object(self.commands, "task_settings", lambda *a: []), \
                mock.patch.object(self.commands, "ready_turns", lambda *a: {}), \
                mock.patch.object(self.commands, "pr_open", pr_open or (lambda *a: (_ for _ in ()).throw(AssertionError("a pull request opened")))):
            self.commands.cmd_ready(argparse.Namespace(id="SHEP-1", json=True, folder=None, summary="Done.", details=None,
                                                       proof=None, agents_md=None))
        return self.task["state"], bool(self.task.get("merged"))

    def test_ready_after_its_pull_request_squash_merged_is_done(self):
        tip = self.change(self.task["worktree"], "reactions on the left")
        self.squash_into_main()
        self.commit(self.main, "another task merged after it")
        calls = self.github([{"number": 704, "url": "https://github.com/o/r/pull/704", "isCrossRepository": False,
                              "baseRefName": "main", "headRefOid": tip, "mergeCommit": {"oid": "f00"}}])
        self.assertEqual(self.ready_now(), ("done", True))
        self.assertEqual(self.task["pr"]["number"], 704)
        self.assertNotIn(("pr", "create"), calls)

    def test_ready_with_nothing_left_to_merge_is_done(self):
        self.change(self.task["worktree"], "reactions on the left")
        self.squash_into_main()  # by hand, no pull request
        calls = self.github([])
        self.assertEqual(self.ready_now(), ("done", True))
        self.assertNotIn("pr", self.task)
        self.assertNotIn(("pr", "create"), calls)

    # #1486: its agent merged it by hand (the merge steps: rebase, fast-forward, worktree and branch removed), then done:
    # merged, also after a rebase, a squash, or a plain fast-forward; never when its work isn't in main.
    def merged_by_hand(self, how):
        import argparse
        wt = self.task["worktree"]
        self.task["head"] = self.change(wt, "reactions on the left")
        self.commands.own_work(self.store, self.task)  # what ready keeps
        self.task["state"] = "ready"
        if how == "rebase":
            self.commit(self.main, "another task merged meanwhile")
            self.git(wt, "rebase", "-q", "main")
        if how == "squash":
            self.squash_into_main()
        elif how != "none":
            self.git(self.main, "merge", "-q", "--ff-only", "task/1")
        self.git(self.main, "worktree", "remove", wt)
        self.git(self.main, "branch", "-D", "task/1")
        self.commands.cmd_state(argparse.Namespace(id="SHEP-1", json=True, folder=None), "done")
        return self.task["state"], bool(self.task.get("merged")), bool(self.task.get("closed_unmerged"))

    def test_done_after_a_fast_forward_by_hand_is_merged(self):
        self.assertEqual(self.merged_by_hand("ff"), ("done", True, False))

    def test_done_after_a_rebase_and_fast_forward_by_hand_is_merged(self):
        self.assertEqual(self.merged_by_hand("rebase"), ("done", True, False))

    def test_done_after_a_squash_by_hand_is_merged(self):
        self.assertEqual(self.merged_by_hand("squash"), ("done", True, False))

    def test_done_with_its_work_not_in_main_is_not_merged(self):
        self.assertEqual(self.merged_by_hand("none"), ("done", False, True))

    # #1426: a release task reopened after its pull request squash-merged, its worktree and branch removed: ready again is
    # done (never a crash on its missing head); its work not merged and its worktree gone: said plainly.
    def test_ready_after_its_worktree_and_branch_went_is_done(self):
        from unittest import mock
        import shepherdr_task.github as github
        own = self.change(self.task["worktree"], "release notes")
        self.commands.own_work(self.store, self.task)
        self.squash_into_main()
        self.git(self.main, "worktree", "remove", self.task["worktree"])
        self.git(self.main, "branch", "-D", "task/1")
        self.task.update(state="running", head=None, kept_open=True, was_merged=True,
                         pr={"number": 704, "url": "https://github.com/o/r/pull/704", "repo": "o/r"})
        self.github([])
        with mock.patch.object(github, "pr_view", lambda t: {"state": "MERGED", "headRefOid": own, "mergeCommit": {"oid": "f00"}}):
            self.assertEqual(self.ready_now(), ("done", True))

    def test_ready_after_its_worktree_went_says_so(self):
        from shepherdr_task.base import Fail
        self.change(self.task["worktree"], "not merged anywhere")
        self.git(self.main, "worktree", "remove", self.task["worktree"])
        self.github([])
        with self.assertRaises(Fail) as e:
            self.ready_now()
        self.assertIn("worktree", str(e.exception))
        self.assertIn("worktree add", str(e.exception))
        self.git(self.main, "branch", "-D", "task/1")
        with self.assertRaises(Fail) as e:
            self.ready_now()
        self.assertIn("Its branch task/1 is gone too", str(e.exception))

    # SHEP-96: a task with no commits beyond its base (research, an artifact only) still waits in
    # Ready for the person's Accept when Merge is When I mark it as done, its words kept; Accept just marks it done and
    # cleans up. With Right away or When all checks pass it is done at ready (dmalis/shepherdr#29, below).
    def ready_said(self, summary="Found three options.", details="- Read five sources", policy="ask"):
        import argparse
        from unittest import mock
        with mock.patch.object(self.commands, "review_refusal", lambda *a: None), \
                mock.patch.object(self.commands, "find_proof", lambda *a: None), \
                mock.patch.object(self.commands, "task_settings", lambda *a: []), \
                mock.patch.object(self.commands, "ready_turns", lambda *a: {}), \
                mock.patch.object(self.commands, "merge_policy", lambda *a: policy), \
                mock.patch.object(self.commands, "tell", lambda *a: (_ for _ in ()).throw(AssertionError("asked to merge"))), \
                mock.patch.object(self.commands, "pr_open", lambda *a: (_ for _ in ()).throw(AssertionError("a pull request opened"))):
            self.commands.cmd_ready(argparse.Namespace(id="SHEP-1", json=True, folder=None, summary=summary, details=details,
                                                       proof=None, agents_md=None))
        return self.task["state"]

    def accept_now(self):
        import argparse
        from unittest import mock
        import shepherdr_task.github as github
        with mock.patch.object(self.commands, "finish", github.finish), \
                mock.patch.object(github, "live_agents", lambda key: self.live), \
                mock.patch.object(github, "live_helpers", lambda key: []):  # the real one: worktree and branch go
            self.commands.cmd_accept(argparse.Namespace(id="SHEP-1", json=True, folder=None))

    def test_ready_with_no_commits_waits_for_accept(self):
        self.merge_everywhere("decides")   # Merge: Your Assistant decides, set Everywhere: a close is the developer's
        calls = self.github([])
        self.assertEqual(self.ready_said(), "ready")
        self.assertEqual((self.task["summary"], self.task["details"]), ("Found three options.", "- Read five sources"))
        self.assertTrue(self.task["nothing_to_merge"])
        self.assertNotIn("auto_merge", self.task)
        self.assertEqual(self.task["waits_why"], "Waits for you to close it: it has nothing to merge, and in every space tasks finish only when you say so.")
        self.assertNotIn("pr", self.task)
        self.assertNotIn(("pr", "create"), calls)
        self.assertTrue(os.path.isdir(self.task["worktree"]))
        # the tick leaves it for the person too
        self.assertEqual(self.tick_once(), ("ready", False))
        self.task["gh_checked"] = 0
        self.assertEqual(self.tick_once(), ("ready", False))
        # Accept: done, never merged, its worktree and branch cleaned up
        self.accept_now()
        self.assertEqual(self.task["state"], "done")
        self.assertFalse(self.task.get("merged"))
        self.assertTrue(self.task["nothing_to_merge"])
        self.assertFalse(os.path.isdir(self.task["worktree"]))
        self.assertEqual(self.git(self.main, "branch", "--list", "task/1"), "")

    def test_ready_only_caught_up_with_main_waits_for_accept(self):
        self.github([])
        self.commit(self.main, "another task merged")
        self.git(self.task["worktree"], "merge", "-q", "--ff-only", "main")
        self.assertEqual(self.ready_said(), "ready")
        self.assertTrue(self.task["nothing_to_merge"])
        self.accept_now()
        self.assertEqual(self.task["state"], "done")
        self.assertFalse(self.task.get("merged"))

    def test_ready_rebased_onto_origin_main_waits_for_accept(self):
        """#737: no commits of its own, its branch rebased onto origin/main while the local main is
        behind: nothing to merge and nothing to review, never an empty pull request."""
        from unittest import mock
        calls = self.github([])
        self.git(self.main, "update-ref", "refs/remotes/origin/main", self.commit(self.main, "on GitHub"))
        self.git(self.main, "reset", "-q", "--hard", "HEAD~1")  # local main behind its remote
        self.git(self.task["worktree"], "rebase", "-q", "origin/main")
        self.task["head"] = self.git(self.task["worktree"], "rev-parse", "HEAD")
        self.task["review_gate"] = True
        with mock.patch.object(self.commands, "review_limits", lambda *a: (True, 2)):
            self.assertIsNone(self.commands.review_refusal(self.store, self.task, self.task["worktree"]))
        self.assertEqual(self.ready_said(), "ready")
        self.assertTrue(self.task["nothing_to_merge"])
        self.assertNotIn(("pr", "create"), calls)

    # SHEP-117: a research task runs in the folder itself (--here), commits nothing and ends with an
    # artifact: ready waits for Accept with no branch or pull request, whatever the merge setting.
    def test_research_in_the_folder_itself_goes_ready_then_done(self):
        calls = self.github([])
        for k in ("worktree", "branch", "start"):
            self.task.pop(k)
        self.task["mode"] = "here"
        self.assertEqual(self.ready_said(policy="auto"), "ready")
        self.assertIn("folder itself", self.task["waits_why"])
        self.assertEqual(self.task["summary"], "Found three options.")
        self.assertNotIn("auto_merge", self.task)
        self.assertNotIn("pr", self.task)
        self.assertNotIn(("pr", "create"), calls)
        self.accept_now()
        self.assertEqual(self.task["state"], "done")
        self.assertFalse(self.task.get("merged"))
        self.assertEqual(self.git(self.main, "rev-list", "--count", "HEAD"), "1")

    # dmalis/shepherdr#29: nothing to merge follows the Merge setting: Right away or When all checks pass close it at
    # ready, no card and no alert (and no "When a task is accepted" command: nothing was accepted), its summary for the
    # Assistant's done news; When I mark it as done waits, its card saying why and where that setting comes from.
    def test_nothing_to_merge_closes_alone_when_merge_needs_no_one(self):
        for policy in ("auto", "checks"):
            with self.subTest(policy=policy):
                self.task.update(state="running")
                for k in ("closed_alone", "finished_quiet", "waits_why"):
                    self.task.pop(k, None)
                calls = self.github([])
                self.assertEqual(self.ready_said(summary="Already fixed upstream.", policy=policy), "done")
                self.assertTrue(self.task["nothing_to_merge"])
                self.assertEqual(self.task["closed_alone"], policy)
                self.assertTrue(self.task["finished_quiet"])
                self.assertNotIn("waits_why", self.task)
                self.assertNotIn("quiet", self.task)  # unlike a schedule's --nothing, its done news is told
                self.assertFalse(self.task.get("merged"))
                self.assertNotIn(("pr", "create"), calls)

    def test_new_files_left_uncommitted_keep_it_waiting(self):
        """Closing a task deletes its worktree, new files too: one that left some is never closed on its own, its card
        says so, and with the real finish and worktree removal nothing is deleted at ready."""
        from unittest import mock
        import shepherdr_task.github as github
        self.github([])
        with open(os.path.join(self.task["worktree"], "research.md"), "w") as f:
            f.write("what it found")
        with mock.patch.object(self.commands, "finish", github.finish), \
                mock.patch.object(github, "live_agents", lambda key: []), mock.patch.object(github, "live_helpers", lambda key: []):
            self.assertEqual(self.ready_said(policy="auto"), "ready")
        self.assertEqual(self.task["left_files"], ["research.md"])
        self.assertNotIn("closed_alone", self.task)
        self.assertEqual(self.task["waits_why"], "Waits for you to close it: closing deletes the new files it left and didn't commit (research.md).")
        self.assertTrue(os.path.isfile(os.path.join(self.task["worktree"], "research.md")))
        # committed or removed, the next ready closes it
        os.remove(os.path.join(self.task["worktree"], "research.md"))
        self.task["state"] = "running"
        self.assertEqual(self.ready_said(policy="auto"), "done")
        self.assertNotIn("left_files", self.task)

    def test_back_at_work_it_waits_for_no_one(self):
        self.github([])
        self.assertEqual(self.ready_said(), "ready")
        self.assertIn("waits_why", self.task)
        self.commands.back_to_work(self.store, self.task, "asked to fix it")
        self.assertNotIn("waits_why", self.task)

    def test_a_ready_task_from_before_says_why_when_it_still_holds(self):
        from unittest import mock
        import shepherdr_task.waits as waits
        import shepherdr_task.settings as settings
        self.merge_everywhere("decides")   # Merge: Your Assistant decides, set Everywhere
        self.task.update(state="ready", nothing_to_merge=True)
        with mock.patch.object(settings, "merge_policy", lambda *a: "ask"):
            self.assertEqual(waits.waits_now(self.store, self.task), "Waits for you to close it: it has nothing to merge, and in every space tasks finish only when you say so.")
        with mock.patch.object(settings, "merge_policy", lambda *a: "auto"):
            self.assertIsNone(waits.waits_now(self.store, self.task))  # the setting changed since: no stale reason
        self.task["mode"] = "here"
        with mock.patch.object(settings, "merge_policy", lambda *a: "auto"):
            self.assertIn("folder itself", waits.waits_now(self.store, self.task))
        # the scheduler's tick keeps it on the task, where Shepherdr's service reads it
        import shepherdr_task.tick as tick
        self.task["mode"] = "worktree"
        with mock.patch.object(settings, "merge_policy", lambda *a: "ask"), mock.patch.object(tick, "back_pass", lambda *a: None), \
                mock.patch.object(tick, "facts", lambda *a: None):
            tick.tick_turn(self.store, {"done": []})
        self.assertEqual(self.task["waits_why"], "Waits for you to close it: it has nothing to merge, and in every space tasks finish only when you say so.")

    def test_closed_alone_news_says_what_it_found(self):
        import shepherdr_task.news as news
        self.task.update(state="done", nothing_to_merge=True, closed_alone="auto", summary="Already fixed upstream.")
        line = news.news_line(self.store, self.task, {}, "done")
        self.assertIn("nothing to merge, closed by its Merge setting · Already fixed upstream.", line)
        self.task.pop("closed_alone")
        self.assertIn("is done: nothing to merge</shepherdr-news>", news.news_line(self.store, self.task, {}, "done"))

    # fork UI 15 (dmalis/shepherdr#184): the line is a sentence that says what waits on the person for this card's own
    # action and why, never a setting's name and value ("Merge in this repo is When I mark it as done").
    def test_waits_why_names_where_merge_comes_from(self):
        from unittest import mock
        import shepherdr_task.waits as waits
        for src, where in (("repo", "in this repo"), ("space", "in this space"), ("machine", "on this machine"),
                           ("Everywhere", "in every space"), ("default", "by default")):
            with self.subTest(src=src), mock.patch.object(waits, "setting_sources", lambda s, space=None: {"tasks.merge": src}):
                self.task.pop("nothing_to_merge", None)
                self.assertEqual(waits.waits_why(self.store, self.task, "ask"),
                                 f"Waits for you to merge it: {where}, tasks merge only when you say so.")
                self.task["nothing_to_merge"] = True
                self.assertEqual(waits.waits_why(self.store, self.task, "ask"),
                                 f"Waits for you to close it: it has nothing to merge, and {where} tasks finish only when you say so.")
        self.task["set"] = {"merge": "ask"}
        self.assertEqual(waits.waits_why(self.store, self.task, "ask"),
                         "Waits for you to close it: it has nothing to merge, and this task was set to finish only when you say so.")
        self.task.pop("nothing_to_merge")
        self.assertEqual(waits.waits_why(self.store, self.task, "ask"),
                         "Waits for you to merge it: this task was set to merge only when you say so.")

    def test_waits_why_says_each_cards_own_action(self):
        import shepherdr_task.waits as waits
        for policy in ("ask", "checks", "auto"):
            with self.subTest(policy=policy):
                t = dict(self.task, nothing_to_merge=True, left_files=["a.md", "b.md", "c.md", "d.md"])
                self.assertEqual(waits.waits_why(self.store, t, policy), "Waits for you to close it: closing deletes the new "
                                 "files it left and didn't commit (a.md, b.md, c.md and more).")
                t = dict(self.task, mode="here")
                self.assertEqual(waits.waits_why(self.store, t, policy),
                                 "Waits for you to mark it as done: it worked in the folder itself, not on a branch of its own.")
        # long names: what closing does is said first, so the service's cut at 200 characters (next.ts) keeps it
        t = dict(self.task, nothing_to_merge=True, left_files=[f"docs/research/a-rather-long-file-name-number-{i}.md" for i in range(3)])
        self.assertIn("closing deletes the new files", waits.waits_why(self.store, t, "ask")[:200])
        # files left hold it whatever Merge says: a card back from work gets its line again from the tick (waits_now)
        from unittest import mock
        import shepherdr_task.settings as settings
        for policy in ("ask", "checks", "auto"):
            with self.subTest(policy=policy), mock.patch.object(settings, "merge_policy", lambda *a, p=policy: p):
                t = dict(self.task, state="ready", nothing_to_merge=True, left_files=["research.md"])
                self.assertIn("closing deletes", waits.waits_now(self.store, t))
        # Right away or When all checks pass never hold a card for the person: no rule that says they would
        self.assertEqual(waits.waits_why(self.store, dict(self.task, nothing_to_merge=True), "auto"), "Waits for you to close it.")
        self.assertEqual(waits.waits_why(self.store, self.task, "checks"), "Waits for you to merge it.")
        for line in (waits.waits_why(self.store, self.task, "ask"), waits.waits_why(self.store, dict(self.task, mode="here"), "ask")):
            self.assertNotIn(" is When", line)
            self.assertTrue(line.startswith("Waits for you to "))

    def test_a_card_saved_with_the_old_line_gets_the_new_one(self):
        from unittest import mock
        import shepherdr_task.waits as waits
        import shepherdr_task.settings as settings
        import shepherdr_task.tick as tick
        olds = (("Waits for you: Merge in this repo is When I mark it as done.", {},
                 "Waits for you to merge it: in this repo, tasks merge only when you say so."),
                ("Waits for you: Merge is When I mark it as done (the default).", {"nothing_to_merge": True},
                 "Waits for you to close it: it has nothing to merge, and by default tasks finish only when you say so."),
                ("Waits for you: This task's Merge (set by its Assistant) is When I mark it as done.", {},
                 "Waits for you to merge it: this task was set to merge only when you say so."),
                ("Waits for you: it committed nothing but left new files (research.md); closing it deletes them.",
                 {"nothing_to_merge": True, "left_files": ["research.md"]},
                 "Waits for you to close it: closing deletes the new files it left and didn't commit (research.md)."),
                ("Waits for you: it worked in the folder itself, not on a branch of its own, so only you can close it.",
                 {"mode": "here"}, "Waits for you to mark it as done: it worked in the folder itself, not on a branch of its own."))
        # the Merge rule and the source the old line named, even when the settings say otherwise now
        with mock.patch.object(settings, "merge_policy", lambda *a: "auto"), \
                mock.patch.object(waits, "setting_sources", lambda s, space=None: {"tasks.merge": "Everywhere"}), \
                mock.patch.object(tick, "back_pass", lambda *a: None), mock.patch.object(tick, "facts", lambda *a: None):
            for old, has, new in olds:
                with self.subTest(old=old):
                    for k in ("nothing_to_merge", "left_files", "set"):
                        self.task.pop(k, None)
                    self.task.update({"state": "ready", "mode": "worktree", "waits_why": old, **has})
                    self.store.dirty = False
                    tick.tick_turn(self.store, {"done": []})
                    self.assertEqual(self.task["waits_why"], new)
                    self.assertTrue(self.store.dirty)
                    self.store.dirty = False
                    tick.tick_turn(self.store, {"done": []})  # said once: a new line is left as it is
                    self.assertEqual(self.task["waits_why"], new)
                    self.assertIsNone(waits.renewed(self.store, self.task))

    def test_a_task_with_work_waits_and_says_why(self):
        from unittest import mock
        self.change(self.task["worktree"], "reactions on the left")
        self.github([])
        self.task.update(state="ready", set={"proof": "off"})  # dmalis/shepherdr#215: no proof would hold its merge
        with mock.patch.object(self.commands, "merge_policy", lambda *a: "ask"), \
                mock.patch.object(self.commands, "github", lambda s: None), \
                mock.patch.object(self.commands, "github_unreachable", lambda s: None):
            self.commands.finalize(self.store, self.task)
        self.assertTrue(self.task["waits_why"].startswith("Waits for you to merge it: "))
        with mock.patch.object(self.commands, "merge_policy", lambda *a: "checks"), \
                mock.patch.object(self.commands, "github", lambda s: None), \
                mock.patch.object(self.commands, "github_unreachable", lambda s: None), \
                mock.patch.object(self.commands, "tell", lambda *a: ("t1", False)):
            self.commands.finalize(self.store, self.task)
        self.assertNotIn("waits_why", self.task)  # its agent merges it: nothing waits for the person

    def test_commits_after_a_no_commit_ready_go_the_usual_way(self):
        self.github([])
        self.assertEqual(self.ready_said(), "ready")
        self.task["state"] = "running"  # back at work
        self.change(self.task["worktree"], "reactions on the left")
        with self.assertRaises(AssertionError):
            self.ready_said()  # on to pr_open
        self.assertNotIn("nothing_to_merge", self.task)

    def test_ready_with_work_left_opens_its_pull_request(self):
        self.change(self.task["worktree"], "reactions on the left")
        self.github([])
        with self.assertRaises(AssertionError):
            self.ready_now()  # on to pr_open

    def test_the_tick_finds_a_squash_merged_pull_request(self):
        tip = self.change(self.task["worktree"], "reactions on the left")
        self.assertEqual(self.tick_once(), ("running", False))
        self.squash_into_main()
        self.github([{"number": 704, "url": "u", "isCrossRepository": False, "baseRefName": "main", "headRefOid": tip}])
        self.working()
        self.assertEqual(self.tick_once(), ("running", False))  # never under a working agent
        self.live, self.task["gh_checked"] = [], 0  # GitHub asked at most once a minute
        self.assertEqual(self.tick_once(), ("done", True))
        self.assertEqual(self.task["pr"]["number"], 704)

    def test_a_merged_pull_request_finishes_a_task_waiting_on_the_person(self):
        """#1554: its agent said ready, refused for being out of review rounds (Needs you), then its pull request merged
        on GitHub: the tick files it as done. An agent at work again keeps it open, and so does an idle one that never
        said ready (#844: a fix merged on the way)."""
        tip = self.change(self.task["worktree"], "reactions on the left")
        self.tick_once()
        self.github([{"number": 706, "url": "u", "isCrossRepository": False, "baseRefName": "main", "headRefOid": tip}])
        self.task.update(started=0)
        idle = {"address": "t1", "status": {"state": "idle"}, "foreground": {"name": "claude"}}
        self.live, self.task["gh_checked"] = [idle], 0
        self.assertEqual(self.tick_once(), ("running", False))  # never said ready: its work may go on (#844)
        self.task["review_out"] = 1
        self.live, self.task["gh_checked"] = [{**idle, "status": {"state": "working"}}], 0
        self.assertEqual(self.tick_once(), ("running", False))  # its agent at work: never under it
        self.live, self.task["gh_checked"] = [idle], 0
        self.assertEqual(self.tick_once(), ("done", True))
        self.assertEqual(self.task["pr"]["number"], 706)

    def forge(self, tip):
        """GitHub for o/r holding one open pull request, #769 from task/1 at tip, that a test can merge (pr["state"]);
        opening another (gh pr create) is refused."""
        from unittest import mock
        pr = {"number": 769, "url": "https://github.com/o/r/pull/769", "state": "OPEN", "isCrossRepository": False,
              "headRefName": "task/1", "headRefOid": tip, "baseRefName": "main", "mergeable": "MERGEABLE",
              "mergeStateStatus": "CLEAN", "statusCheckRollup": []}

        def gh(*a, **k):
            if a[:2] == ("pr", "view"):
                return True, json.dumps(pr), ""
            if a[:2] == ("pr", "list"):
                return True, json.dumps([pr] if a[a.index("--state") + 1] == pr["state"].lower() else []), ""
            if a[:2] == ("pr", "create"):
                return False, "", "GraphQL: Resource not accessible by integration (createPullRequest)"
            return True, "", ""
        self.github([])
        import shepherdr_task.github as github
        for mod, name, value in ((github, "gh", gh), (self.commands, "gh", gh)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        return pr

    def attached_then_merged(self):
        """dmalis/shepherdr#1037 point 4, the real sequence: ready couldn't open its pull request, `edit --pr 769` took
        the one opened on GitHub by hand, and that one merged on GitHub (squash, outside Shepherdr) while its agent
        waits idle (it said "PR #769 open, not merged" and stopped)."""
        import argparse
        from unittest import mock
        from shepherdr_task.base import Fail
        from shepherdr_task.github import Unsaid
        tip = self.change(self.task["worktree"], "reactions on the left")
        pr = self.forge(tip)
        self.live = [{"address": "t1", "status": {"state": "idle"}, "foreground": {"name": "claude"}}]
        with self.assertRaises(Fail):  # refused, never Ready: no pull request of its own opened
            self.ready_now(lambda *a, **k: (_ for _ in ()).throw(Unsaid("Couldn't open a pull request.")))
        self.assertEqual((self.task["state"], self.task.get("pr")), ("running", None))

        class Args(argparse.Namespace):
            def __getattr__(self, name):
                return None
        with mock.patch.object(self.commands, "set_opts", lambda *a, **k: None), \
                mock.patch.object(self.commands, "view", lambda s, t, live=None, helpers=(): {**t, "status": "working"}):
            self.commands.cmd_edit(Args(id="SHEP-1", json=True, pr="769"))
        self.assertEqual((self.task["pr"]["number"], self.task["pr"]["taken"]), (769, True))
        self.squash_into_main()
        pr.update(state="MERGED", mergeCommit={"oid": self.git(self.main, "rev-parse", "HEAD")})
        return pr

    def test_an_attached_pull_request_merged_on_github_finishes_its_task(self):
        """#1037 point 4: a pull request taken with `edit --pr` merged outside Shepherdr: the task is done (merged), its
        Needs you gone, without anyone's edit. An agent at work again still keeps it open until it rests."""
        self.attached_then_merged()
        self.live = [{"address": "t1", "status": {"state": "working"}}]
        self.assertEqual(self.tick_once(), ("running", False))  # never under an agent mid-turn
        self.live, self.task["pr"]["checked"] = [{"address": "t1", "status": {"state": "idle"}, "foreground": {"name": "claude"}}], 0
        self.assertEqual(self.tick_once(), ("done", True))
        self.assertEqual(self.task["pr"]["number"], 769)
        import shepherdr_task.agents as agents
        self.assertEqual(agents.task_status(self.task, self.live)[:2], ("done", None))

    def test_a_task_stuck_on_an_attached_merged_pull_request_finishes_on_the_next_pass(self):
        """#1037 point 4, a task stuck this way before the fix (its record as it is today: Working, its agent idle,
        its pull request read a moment ago): the watch's next pass makes it done, no hand edit."""
        self.attached_then_merged()
        self.task.update(progress={"text": "PR #769 open, not merged", "done": 100, "left": 0}, waits="PR #769 open, not merged")
        self.task["pr"].update(checked=1, checks_at={"head": self.task["pr"].get("head_sha"), "red": []})
        self.assertEqual(self.tick_once(), ("done", True))

    def test_a_pull_request_shepherdr_opened_still_finishes_its_task_once_merged(self):
        """The usual way, kept: ready opened the task's own pull request (Ready), and it merged on GitHub: done."""
        tip = self.change(self.task["worktree"], "reactions on the left")
        pr = self.forge(tip)
        self.live = [{"address": "t1", "status": {"state": "idle"}, "foreground": {"name": "claude"}}]

        def opened(s, t, *a, **k):
            t["pr"] = {"number": 769, "url": pr["url"], "repo": "o/r"}
            return t["pr"]
        from unittest import mock
        with mock.patch.object(self.commands, "merge_policy", lambda *a: "ask"):
            self.ready_now(opened)
        self.assertEqual(self.task["state"], "ready")
        self.squash_into_main()
        pr.update(state="MERGED")
        self.task["pr"]["checked"] = 0
        self.assertEqual(self.tick_once(), ("done", True))

    def test_a_pull_request_merged_into_another_branch_is_done_too(self):
        """#1157: its pull request merged into a parent pull request's branch, not its base: its work merged all the
        same, so the task is done (before, it stayed open until someone ran shepherdr-task done)."""
        tip = self.change(self.task["worktree"], "reactions on the left")
        self.tick_once()
        self.github([{"number": 705, "url": "u", "isCrossRepository": False, "baseRefName": "feature/parent", "headRefOid": tip}])
        self.live, self.task["gh_checked"] = [], 0
        self.assertEqual(self.tick_once(), ("done", True))
        self.assertEqual(self.task["pr"]["number"], 705)

    def test_the_tick_finds_a_ready_task_already_in_main(self):
        self.change(self.task["worktree"], "reactions on the left")
        self.tick_once()
        self.task["state"] = "ready"
        self.github([])
        self.squash_into_main()
        self.task["gh_checked"] = 0
        self.assertEqual(self.tick_once(), ("done", True))


class SquashMergedWorktreesGo(unittest.TestCase):
    """dmalis/shepherdr#216: a Done task whose pull request was squash-merged at its last push loses its worktree too.
    Its branch tip is never on main, and the head it recorded ("own") can predate that push: the commit GitHub merged
    (merged_head) says what came after. Commits after that still keep it (WorkAfterTheMerge). DoneWorktreesGo's
    throwaway repo; hc is never run."""

    setUp, git, end, later, pass_ = (DoneWorktreesGo.setUp, DoneWorktreesGo.git, DoneWorktreesGo.end,
                                     DoneWorktreesGo.later, DoneWorktreesGo.pass_)

    def squash_merged(self):
        wt = self.task["worktree"]
        self.git(self.main, "reset", "-q", "--hard", "HEAD~1")  # main before its work
        for n in ("a", "b"):
            with open(os.path.join(wt, f"{n}.txt"), "w") as f:
                f.write(n)
            self.git(wt, "add", f"{n}.txt")
            self.git(wt, "commit", "-q", "-m", f"add {n}")
            if n == "a":
                own = self.git(wt, "rev-parse", "HEAD")  # what shepherdr-task recorded before its last push
        tip = self.git(wt, "rev-parse", "HEAD")
        self.git(self.main, "merge", "-q", "--squash", "task/1")
        self.git(self.main, "commit", "-q", "-m", "Reactions (#704)")
        self.task.update(state="done", done_at=1000, ended_at=2000, own=own, merged_head=tip, merged_head_by="github",
                         pr={"number": 704, "url": "https://github.com/o/r/pull/704", "repo": "o/r"})
        return tip

    def test_squash_merged_at_its_last_push_it_goes(self):
        self.squash_merged()
        report = self.pass_()
        self.assertFalse(os.path.isdir(self.task["worktree"]))
        self.assertEqual(report["worktrees_removed"], [{"task": "SHEP-1", "path": self.task["worktree"]}])

    def test_a_commit_after_its_merge_still_keeps_it(self):
        self.squash_merged()
        with open(os.path.join(self.task["worktree"], "c.txt"), "w") as f:
            f.write("c")
        self.git(self.task["worktree"], "add", "c.txt")
        self.git(self.task["worktree"], "commit", "-q", "-m", "after the merge")
        self.pass_()
        self.assertTrue(os.path.isdir(self.task["worktree"]))
        self.assertIn("worktree_kept", self.task)


class WorkAfterTheMerge(unittest.TestCase):
    """dmalis/shepherdr#48: a task whose change merged stays done. Commits on its branch after the merge never take it
    back to Working again (ready refused a second pull request and left it there for good): they're offered as a
    follow-up task from main that carries them, and nothing is offered when main already has them. A throwaway git
    repo; GitHub, hc and starting an agent are faked."""

    setUp = MergedOnlyWithOwnWork.setUp
    git, commit, change, squash_into_main, github, ready_now = (
        MergedOnlyWithOwnWork.git, MergedOnlyWithOwnWork.commit, MergedOnlyWithOwnWork.change,
        MergedOnlyWithOwnWork.squash_into_main, MergedOnlyWithOwnWork.github, MergedOnlyWithOwnWork.ready_now)

    def merged(self, words="reactions on the left"):
        """Its pull request (#704) squash-merged into main, GitHub deleted its branch: (its merged tip, GitHub's view)."""
        from unittest import mock
        import shepherdr_task.github as github
        import shepherdr_task.after_merge as after_merge
        self.after_merge = after_merge
        tip = self.change(self.task["worktree"], words)
        self.squash_into_main()
        self.task["pr"] = {"number": 704, "url": "https://github.com/o/r/pull/704", "repo": "o/r"}
        self.calls = self.github([{"number": 704, "url": self.task["pr"]["url"], "isCrossRepository": False,
                                   "baseRefName": "main", "headRefOid": tip, "mergeCommit": {"oid": "f00"}}])
        view = {"state": "MERGED", "headRefOid": tip, "mergeCommit": {"oid": "f00"}}
        p = mock.patch.object(github, "pr_view", lambda t: view)
        p.start()
        self.addCleanup(p.stop)
        self.store.save = lambda: None
        return tip

    def reopened(self):
        """Reopened after its merge (as reply and reopen did): Working, kept open, its merge remembered."""
        self.task.update(state="running", kept_open=True, was_merged=True)

    def refused(self):
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail) as e:
            self.ready_now()
        return str(e.exception)

    def test_ready_after_a_merge_with_a_commit_since_is_done_and_offers_it(self):
        tip = self.merged()
        self.reopened()
        self.change(self.task["worktree"], "one more rule")
        said = self.refused()
        self.assertEqual((self.task["state"], self.task.get("merged")), ("done", True))
        for k in ("kept_open", "attention", "ready_turns"):
            self.assertNotIn(k, self.task)
        self.assertEqual(self.task["merged_head"], tip)
        got = self.task["after_merge"]
        self.assertEqual((got["n"], got["commits"][0]["s"], got["on_main"]), (1, "one more rule", False))
        self.assertIn("never a second pull request", said)
        self.assertIn("follow-up SHEP-1", said)
        self.assertNotIn(("pr", "create"), self.calls)

    def test_its_commits_already_on_main_offer_nothing(self):
        self.merged()
        self.reopened()
        later = self.change(self.task["worktree"], "one more rule")
        self.git(self.main, "cherry-pick", later)  # another task carried it already
        said = self.refused()
        self.assertEqual(self.task["state"], "done")
        self.assertTrue(self.task["after_merge"]["on_main"])
        self.assertIn("already on main", said)
        self.assertNotIn("follow-up SHEP-1", said)

    def test_ready_on_a_merged_done_task_names_the_follow_up(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github")
        self.change(self.task["worktree"], "one more rule")
        self.assertIn("follow-up SHEP-1", self.refused())

    def test_a_task_stuck_working_again_is_done_at_the_next_tick(self):
        self.merged()
        self.reopened()
        self.change(self.task["worktree"], "one more rule")
        self.task.update(state="ready", attention="Pull request #704 for task/1 is already merged (GitHub deleted its branch), "
                                                  "and task/1 has commits since. Put them on a new branch (a new task) rather than a second pull request.")
        report = {"done": [], "attention": []}
        self.after_merge.unstick(self.store, self.task, report)
        self.assertEqual((self.task["state"], self.task.get("merged"), report["done"]), ("done", True, [1]))
        self.assertNotIn("attention", self.task)
        self.assertEqual(self.task["after_merge"]["n"], 1)

    def test_a_merged_done_task_with_nothing_after_offers_nothing(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip)
        self.assertIsNone(self.after_merge.record(self.store, self.task, force=True))
        self.assertFalse(self.after_merge.unsaved(self.store, self.task))

    def test_finish_keeps_the_commit_that_merged(self):
        tip = self.merged()
        self.task.update(state="done", merged=True)
        self.task.pop("pr")
        self.after_merge.note_merged(self.store, self.task)
        self.assertEqual(self.task["merged_head"], tip)

    def follow_up(self):
        import argparse
        from unittest import mock
        import shepherdr_task.store as store
        import shepherdr_task.output as output
        import shepherdr_task.settings as settings
        import shepherdr_task.queues as queues
        started = []

        def new(title, prompt="", mode="here"):
            t = {"id": len(self.store.data["tasks"]) + 1, "title": title, "prompt": prompt, "mode": mode, "state": "todo", "agents": []}
            self.store.data["tasks"].append(t)
            return t
        self.store.new = new
        with mock.patch.object(store, "open_store", lambda args, write=True, wait=None: self.store), \
                mock.patch.object(output, "say", lambda *a: None), mock.patch.object(output, "view", lambda s, t, live=None, helpers=(): dict(t)), \
                mock.patch.object(settings, "worker_argv", lambda *a, **k: ["claude"]), \
                mock.patch.object(settings, "check_automatic_agent", lambda argv: None), \
                mock.patch.object(queues, "queue_reason", lambda s, t: None), \
                mock.patch.object(self.commands, "begin", lambda s, t, argv, space, parent=None, hold=None: started.append(t["id"]) or {"address": "t9"}):
            self.after_merge.cmd_follow_up(argparse.Namespace(id="SHEP-1", json=True, folder=None))
        return self.store.data["tasks"][-1], started

    def test_a_follow_up_starts_from_main_with_the_commits_on_top(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        later = self.change(self.task["worktree"], "one more rule")
        self.after_merge.record(self.store, self.task, force=True)
        n, started = self.follow_up()
        self.assertEqual(started, [2])
        self.assertEqual((n["title"], n["mode"], n["base"], n["space"], n["follows"]), ("one more rule", "worktree", "main", "sp1", "SHEP-1"))
        main_tip = self.git(self.main, "rev-parse", "main")
        self.assertEqual(n["start"], main_tip)
        self.assertEqual(self.git(self.main, "log", "--format=%s", f"main..{n['branch']}"), "one more rule")
        self.assertEqual(self.git(self.main, "show", f"{n['branch']}:reactions.txt"), "one more rule")
        self.assertIn("cherry-picked on top", n["prompt"])
        self.assertIn(later[:9], n["prompt"])
        follow = self.task["after_merge"]["follow_up"]
        self.assertEqual((follow["ref"], follow["title"], follow["tip"]), ("SHEP-2", "one more rule", later))
        # its follow-up has them: its card names it, and its worktree may go
        self.assertEqual(self.after_merge.record(self.store, self.task, force=True)["follow_up"]["ref"], "SHEP-2")
        self.assertFalse(self.after_merge.unsaved(self.store, self.task))
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail):
            self.follow_up()  # never a second one

    def test_a_follow_up_that_doesnt_cherry_pick_leaves_it_to_its_agent(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.change(self.task["worktree"], "one more rule")
        self.change(self.main, "main moved the same line")
        n, _ = self.follow_up()
        self.assertEqual(self.git(self.main, "rev-parse", n["branch"]), self.git(self.main, "rev-parse", "main"))
        self.assertIn("git cherry-pick", n["prompt"])
        self.assertIn("reactions.txt", n["prompt"])
        self.assertEqual(self.git(self.main, "worktree", "list", "--porcelain").count("worktree "), 2)  # its scratch one went

    def test_two_commits_make_one_title(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github")
        self.change(self.task["worktree"], "one more rule")
        self.change(self.task["worktree"], "and its test")
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertEqual(self.after_merge.follow_title(got), "one more rule and 1 more")

    def test_a_commit_after_githubs_merge_keeps_its_branch(self):
        """Review: the tick finds the merge after its agent committed once more: GitHub's merged commit is kept, so
        that commit counts as after the merge and its branch isn't removed with its worktree."""
        tip = self.merged()
        self.change(self.task["worktree"], "one more rule")
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github")
        self.after_merge.note_merged(self.store, self.task)
        self.assertEqual(self.task["merged_head"], tip)  # never the local tip
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))

    def test_a_follow_up_that_didnt_pick_keeps_its_source_branch(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.change(self.task["worktree"], "one more rule")
        self.change(self.main, "main moved the same line")
        self.follow_up()
        self.assertNotIn("after_merge_carried", self.task)
        self.assertIs(self.task["after_merge"]["follow_up"]["picked"], False)
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))  # its branch is all that has them
        self.assertEqual(self.after_merge.record(self.store, self.task, force=True)["follow_up"]["ref"], "SHEP-2")

    def test_a_commit_after_its_follow_up_is_offered_again(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        first = self.change(self.task["worktree"], "one more rule")
        self.follow_up()
        later = self.change(self.task["worktree"], "and one after that")
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertEqual((got["n"], got["commits"][0]["s"], got.get("follow_up")), (1, "and one after that", None))
        n, _ = self.follow_up()  # a second follow-up, for that one alone (it edits the first's line: by hand here)
        self.assertIn(f"- {later[:9]} and one after that", n["prompt"])
        self.assertNotIn(first[:9], n["prompt"])

    def test_main_that_took_the_very_commit_says_already_on_main(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github")
        later = self.change(self.task["worktree"], "one more rule")
        # dmalis/shepherdr#630: main holds it as an ancestor but not its change (a merge that kept main's side): not
        # proven to be on main, so it's offered and kept
        self.git(self.main, "branch", "before-ours")
        self.git(self.main, "merge", "--quiet", "-s", "ours", "--no-edit", later)
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertFalse(got["on_main"])
        self.assertEqual([c["s"] for c in got["commits"]], ["one more rule"])
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))
        # a merge that took its change: already on main
        self.git(self.main, "reset", "--quiet", "--hard", "before-ours")
        self.git(self.main, "merge", "--quiet", "--no-ff", "-X", "theirs", "--no-edit", later)
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertTrue(got["on_main"])
        self.assertFalse(self.after_merge.unsaved(self.store, self.task))

    def test_a_pull_request_its_agent_opened_itself_is_found(self):
        """Review: ready never took its pull request (its agent opened it): found by its branch, done, offered."""
        self.merged()
        self.task.pop("pr")
        self.reopened()
        self.change(self.task["worktree"], "one more rule")
        said = self.refused()
        self.assertEqual((self.task["state"], self.task["pr"]["number"]), ("done", 704))
        self.assertIn("follow-up SHEP-1", said)

    def test_no_follow_up_where_worktrees_are_off(self):
        from unittest import mock
        import shepherdr_task.settings as settings
        from shepherdr_task.base import Fail
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.change(self.task["worktree"], "one more rule")
        with mock.patch.object(settings, "worktrees_on", lambda s, space=None: False), self.assertRaises(Fail) as e:
            self.follow_up()
        self.assertIn("Worktrees are off", str(e.exception))
        self.assertEqual(len(self.store.data["tasks"]), 1)

    def test_an_old_pull_request_on_a_reused_branch_name_is_not_this_tasks(self):
        """Review 2: found by its branch name only when it holds this task's own work."""
        self.merged()
        self.task.pop("pr")
        later = self.change(self.task["worktree"], "a new task's first commit")
        self.task["start"] = later  # this task began after that pull request merged
        self.change(self.task["worktree"], "and its second")
        self.task["state"] = "running"
        self.assertIsNone(self.after_merge.merged_before(self.store, self.task))
        self.assertNotIn("pr", self.task)

    def test_a_follow_up_pins_the_tip_it_carried(self):
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.change(self.task["worktree"], "one more rule")
        self.follow_up()
        carried = self.task["after_merge"]["follow_up"]["tip"]
        self.assertEqual(self.task["after_merge_carried"], carried)
        self.assertEqual(carried, self.git(self.main, "rev-parse", f"refs/heads/{self.task['branch']}"))

    def put(self, name, text, subject):
        with open(os.path.join(self.task["worktree"], name), "w") as f:
            f.write(text)
        self.git(self.task["worktree"], "add", name)
        return self.commit(self.task["worktree"], subject)

    def test_a_change_only_spaces_tell_from_the_carried_one_is_still_offered(self):
        """dmalis/shepherdr#630 review: after its follow-up, the branch reset and the same lines committed again with an
        indent moved (git cherry's patch-ids ignore whitespace): that is new work, offered and its worktree kept."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.put("rule.py", "if on:\n    run()\n    log()\n", "Log each run")
        self.follow_up()
        self.git(self.task["worktree"], "reset", "-q", "--hard", tip)
        self.put("rule.py", "if on:\n    run()\nlog()\n", "Log every time")
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertEqual([c["s"] for c in got["commits"]], ["Log every time"])
        self.assertFalse(got["on_main"])
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))
        # the very same change committed again is exactly what its follow-up's branch has: nothing left to offer
        self.git(self.task["worktree"], "reset", "-q", "--hard", tip)
        self.put("rule.py", "if on:\n    run()\n    log()\n", "Log each run, again")
        self.assertIsNone(self.after_merge.record(self.store, self.task, force=True))
        carried = self.task["after_merge_carries"][-1]
        self.assertEqual(self.git(self.main, "show", f"{carried}:rule.py"), "if on:\n    run()\n    log()")

    def test_a_patch_reverted_on_main_beside_a_new_one_is_offered_too(self):
        """dmalis/shepherdr#630 review: two commits after the merge; the first cherry-picked onto main and reverted
        there, the second new: both are offered (git cherry's "-" is checked, not trusted)."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github")
        first = self.put("retry.txt", "retry\n", "Retry")
        self.put("timeout.txt", "timeout\n", "Time out")
        self.git(self.main, "cherry-pick", first)
        self.git(self.main, "revert", "--no-edit", "HEAD")
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertEqual([c["s"] for c in got["commits"]], ["Retry", "Time out"])
        self.assertFalse(got["on_main"])

    def test_a_follow_up_branch_reset_away_keeps_the_work_and_offers_it(self):
        """#630 review 2: its follow-up carried the later commit, then that follow-up's branch was reset to main: the
        commit is on no branch but its own, so it's offered again and its worktree kept, never "carried"."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.put("retry.txt", "retry\n", "Retry")
        self.follow_up()
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertTrue(got.get("follow_up"))
        self.assertFalse(self.after_merge.unsaved(self.store, self.task), "carried: proven on its follow-up's branch")
        self.git(self.main, "branch", "-f", self.task["after_merge_carries"][-1], "main")
        got = self.after_merge.record(self.store, self.task)  # review 3: read again on its own, the follow-up moved
        self.assertEqual([c["s"] for c in got["commits"]], ["Retry"])
        self.assertFalse(got.get("follow_up"))
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))

    def test_a_follow_up_that_reverted_what_it_carried_keeps_the_work(self):
        """#630 review 3: its follow-up's branch has the carried commit, then a revert of it: the change is on no tip, so
        it's offered again and its worktree kept (each commit is checked against the follow-up's branch as it is now)."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.put("retry.txt", "retry\n", "Retry")
        self.follow_up()
        self.assertTrue(self.after_merge.record(self.store, self.task).get("follow_up"))
        br = f"refs/heads/{self.task['after_merge_carries'][-1]}"
        back = self.git(self.main, "commit-tree", self.git(self.main, "rev-parse", f"{br}~1^{{tree}}"), "-p", br,
                        "-m", "Revert Retry")
        self.git(self.main, "update-ref", br, back)
        got = self.after_merge.record(self.store, self.task)
        self.assertEqual([c["s"] for c in got["commits"]], ["Retry"])
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))

    def rebase_onto_main(self):
        """Its branch rebased onto main after the merge (its merged head no longer under it): its tip."""
        self.git(self.task["worktree"], "rebase", "-q", "main")
        return self.git(self.task["worktree"], "rev-parse", "HEAD")

    def revert_on(self, branch, sha):
        """A revert of sha's change on branch, made without a checkout of it."""
        ref = f"refs/heads/{branch}"
        work = os.path.join(self.root, "revert-" + branch.replace("/", "-"))
        self.git(self.main, "worktree", "add", "-q", "--detach", work, ref)
        self.git(work, "revert", "--no-edit", sha)
        self.git(self.main, "update-ref", ref, self.git(work, "rev-parse", "HEAD"))
        self.git(self.main, "worktree", "remove", "--force", work)

    def test_a_rebased_branch_main_fast_forwarded_to_and_reverted_is_kept(self):
        """#630 review 4: rebased after the merge, main fast-forwarded to it and then reverted its commit: nothing is
        left to name, yet its change is on no other tip, so cleanup keeps it (can't tell), never "nothing came after"."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github")
        self.put("retry.txt", "retry\n", "Retry")
        mine = self.rebase_onto_main()
        self.git(self.main, "merge", "-q", "--ff-only", mine)
        self.git(self.main, "revert", "--no-edit", mine)
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))
        words = self.after_merge.ready_words(self.store, self.task, self.after_merge.record(self.store, self.task))
        self.assertTrue("can't tell" in words or "still changes" in words, words)  # never "nothing" while kept
        self.assertIn("retry.txt", words)
        self.assertNotIn("End your turn", words)

    def test_a_carried_change_reverted_on_main_and_its_follow_up_is_kept(self):
        """#630 review 4: rebased; a follow-up carries Retry; main fast-forwards to Retry and reverts it, and so does the
        follow-up; a second follow-up carries Time out. Each commit left to name is on a follow-up's branch, yet Retry's
        change is on no tip but its own: kept (can't tell), never tidied away."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.put("retry.txt", "retry\n", "Retry")
        mine = self.rebase_onto_main()
        self.follow_up()
        self.git(self.main, "merge", "-q", "--ff-only", mine)
        self.git(self.main, "revert", "--no-edit", mine)
        self.revert_on(self.task["after_merge_carries"][-1], f"refs/heads/{self.task['after_merge_carries'][-1]}")
        self.put("timeout.txt", "timeout\n", "Time out")
        self.follow_up()
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))
        words = self.after_merge.ready_words(self.store, self.task, self.after_merge.record(self.store, self.task))
        self.assertTrue("can't tell" in words or "still changes" in words, words)  # never "nothing" while kept
        self.assertIn("retry.txt", words)
        self.assertNotIn("End your turn", words)

    def test_two_follow_ups_never_make_a_third(self):
        """#630 review 3: one follow-up carried Retry, a second Time out: each commit is on one of their branches, so
        nothing is left and a third follow-up is refused, never one that carries Retry again."""
        from shepherdr_task.base import Fail
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.put("retry.txt", "retry\n", "Retry")
        self.follow_up()
        self.put("timeout.txt", "timeout\n", "Time out")
        self.assertEqual([c["s"] for c in self.after_merge.record(self.store, self.task)["commits"]], ["Time out"])
        self.follow_up()
        self.assertEqual(len(self.task["after_merge_carries"]), 2)
        self.assertIsNone(self.after_merge.left_after(self.store, self.task))
        self.assertFalse(self.after_merge.unsaved(self.store, self.task))
        with self.assertRaises(Fail):
            self.follow_up()

    def test_a_refresh_never_forgets_an_earlier_follow_up(self):
        """dmalis/shepherdr#649: a task saved before #630 names its first follow-up only in after_merge.follow_up (no
        after_merge_carries). A new commit replaces that record at the next refresh: the follow-up's branch is kept
        first, so a later refresh, and the next follow-up, never take Retry again."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.put("retry.txt", "retry\n", "Retry")
        first, _ = self.follow_up()
        self.task.pop("after_merge_carries")  # as saved before #630
        self.assertEqual(self.task["after_merge"]["follow_up"]["id"], first["id"])
        self.put("timeout.txt", "timeout\n", "Time out")
        got = self.after_merge.record(self.store, self.task)
        self.assertEqual([c["s"] for c in got["commits"]], ["Time out"])
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertEqual([c["s"] for c in got["commits"]], ["Time out"])
        self.assertEqual(self.task["after_merge_carries"], [first["branch"]])
        second, _ = self.follow_up()
        self.assertIn("got 1 change after", second["prompt"])
        self.assertIn("Time out", second["prompt"])
        self.assertNotIn("Retry", second["prompt"])
        self.assertEqual(self.git(self.main, "log", "--format=%s", f"main..{second['branch']}"), "Time out")
        self.assertEqual(self.task["after_merge_carries"], [first["branch"], second["branch"]])

    def test_a_follow_up_that_did_not_pick_is_never_kept_as_a_carrier(self):
        """#649 review: a follow-up whose cherry-pick failed starts from its base alone, so cmd_follow_up never lists it
        as a carrier, and a refresh that drops its link doesn't either. One still named in the record is left there."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github", space="sp1")
        self.put("retry.txt", "retry\n", "Retry")
        self.follow_up()
        self.task.pop("after_merge_carries")  # as saved before #630
        self.assertTrue(self.after_merge.record(self.store, self.task, force=True).get("follow_up"))
        self.assertNotIn("after_merge_carries", self.task)  # still named in the record: nothing to keep yet
        self.task["after_merge"]["follow_up"]["picked"] = False
        self.put("timeout.txt", "timeout\n", "Time out")
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertFalse(got.get("follow_up"))
        self.assertNotIn("after_merge_carries", self.task)

    def test_a_commit_merged_into_main_then_reverted_beside_a_new_one_is_offered_too(self):
        """#630 review 2: the very commit merged into main (git cherry leaves it out: main holds it by history), that
        merge reverted, and a newer commit on top: both are offered."""
        tip = self.merged()
        self.task.update(state="done", merged=True, merged_head=tip, merged_head_by="github")
        first = self.put("retry.txt", "retry\n", "Retry")
        self.git(self.main, "merge", "-q", "--no-ff", "-m", "Merge retry", first)
        self.git(self.main, "revert", "--no-edit", "-m", "1", "HEAD")
        self.put("timeout.txt", "timeout\n", "Time out")
        got = self.after_merge.record(self.store, self.task, force=True)
        self.assertEqual([c["s"] for c in got["commits"]], ["Retry", "Time out"])
        self.assertTrue(self.after_merge.unsaved(self.store, self.task))

    def test_the_files_left_are_named_as_they_are(self):
        """#630 review: a file name git would C-quote (not ASCII) is named as it is, so the diff command finds it."""
        tip = self.merged()
        later = self.put("café.txt", "menu\n", "Menu")
        sure, files = self.after_merge.landed(self.main, "main", tip, later)
        self.assertEqual((sure, files), (False, ["café.txt"]))


class ChecksBeforeReady(PrLooks):
    """SHEP-175: a task said ready in a GitHub repo is Working (never Ready nor Needs you, no ready
    news) until its pull request's checks are done and GitHub knows it can merge."""

    RUNNING = {"name": "check", "status": "IN_PROGRESS", "conclusion": ""}
    PASSED = {"name": "check", "status": "COMPLETED", "conclusion": "SUCCESS"}
    FAILED = {"name": "check", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": ""}

    def test_working_while_checks_run_then_ready(self):
        t = self.said_ready()
        self.assertEqual(self.agents.task_status(t, self.live), ("working", None, "Waiting for GitHub's checks"))  # dmalis/shepherdr#42
        self.github_says(checks=[self.RUNNING])
        # dmalis/shepherdr#42: what it waits for, from the checks' real state
        self.assertEqual(self.look(t), ("working", "Waiting for GitHub's checks · 0 of 1 passed", None))
        self.github_says(checks=[self.PASSED])
        self.assertEqual(self.look(t), ("ready", None, "ready"))
        with open(self.gh_log) as f:
            self.assertTrue(any(a[:2] == ["pr", "view"] for a in map(json.loads, f)))

    def test_github_still_working_out_mergeable_is_working(self):
        t = self.said_ready()
        self.github_says(mergeable="UNKNOWN", checks=[self.PASSED])
        self.assertEqual(self.look(t), ("working", "Waiting for GitHub", None))

    def test_a_brief_unknown_after_mergeable_stays_ready(self):
        # #1151: the base moved, GitHub works mergeable out again: the same head stays Ready
        t = self.said_ready()
        self.github_says(checks=[self.PASSED])
        self.assertEqual(self.look(t), ("ready", None, "ready"))
        self.github_says(mergeable="UNKNOWN", checks=[self.PASSED])
        self.assertEqual(self.look(t), ("ready", None, "ready"))
        self.assertNotIn("wait", t["pr"])

    def test_unknown_for_minutes_is_ready_anyway(self):
        # #1151: GitHub never settles on a new head: Working a few minutes at most
        t = self.said_ready()
        self.github_says(mergeable="UNKNOWN", checks=[self.PASSED])
        self.assertEqual(self.look(t), ("working", "Waiting for GitHub", None))
        self.assertEqual(self.look(t, after=5 * 60_000)[:2], ("ready", None))

    def test_no_clear_mergeable_answer_is_ready_after_a_few_minutes(self):
        # #1049: a mergeable answer that is neither yes, no nor UNKNOWN (missing, a host's own word) is asked again
        # and waits a few minutes at most, never Working for good
        for word in ("", "FALSE"):
            t = self.said_ready()
            self.github_says(mergeable=word, checks=[self.PASSED])
            self.assertEqual(self.look(t), ("working", "Waiting for GitHub", None))
            self.assertEqual(self.look(t, after=5 * 60_000)[:2], ("ready", None))

    def test_a_failing_check_goes_back_to_its_agent_never_ready_first(self):
        t = self.said_ready()
        self.github_says(checks=[self.FAILED])
        self.assertEqual(self.look(t, after=1000), ("working", "“check” failed · back to its agent to fix", None))  # dmalis/shepherdr#42
        self.assertEqual(t["attention"], "Checks failing: check.")
        # handed to its resting agent at once (pr_news, pr_deliver): it is on it, still Working past the grace
        self.tick.pr_deliver(self.store, t, {})
        self.assertEqual(self.sent[-1][0], "t1")
        self.assertIn('Check \\"check\\" failed', json.dumps(self.sent[-1][1]))
        self.clock[0] += 30_000
        self.assertEqual(self.agents.task_status(t, self.live)[0], "working")
        # it never fixes it and stays quiet: Needs you, as only the person can act now
        self.clock[0] += 10 * 60_000
        self.assertEqual(self.agents.task_status(t, self.live), ("needs", "attention", "Checks failing: check."))

    def test_a_conflict_goes_back_to_its_agent(self):
        t = self.said_ready(base="main")
        self.github_says(mergeable="CONFLICTING", checks=[self.PASSED])
        self.assertEqual(self.look(t, after=1000), ("working", "Back to its agent to fix", None))
        self.tick.pr_deliver(self.store, t, {})
        self.assertIn("It conflicts with main: rebase onto main", self.sent[-1][1])
        self.assertEqual(self.agents.task_status(t, self.live)[0], "working")

    def test_no_checks_is_ready_once_github_had_time_to_start_them(self):
        t = self.said_ready()
        self.github_says(checks=[])
        self.assertEqual(self.look(t, after=5000), ("working", "Waiting for GitHub's checks", None))  # dmalis/shepherdr#42
        self.assertEqual(self.look(t, after=30_000), ("ready", None, "ready"))

    def test_merging_by_itself_is_working_then_done(self):
        t = self.said_ready()
        t["auto_merge"] = "checks"
        # dmalis/shepherdr#42: its checks not read yet: what it waits for; the card says it merges by itself then
        self.assertEqual(self.agents.task_status(t, self.live), ("working", None, "Waiting for GitHub's checks"))
        t["merge_requested"] = 1
        self.assertEqual(self.agents.task_status(t, self.live), ("working", None, "Merging"))


class PrWhileWorking(PrLooks):
    """#1176: a pull request its agent opened before ready shows on the task (its number, a link, its Pull request tab)
    while it still works: the tick looks its branch up every few minutes."""

    def gh_script(self):
        return ("#!/usr/bin/env python3\nimport json, sys\n"
                f"open({self.gh_log!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                "if sys.argv[1:3] == ['pr', 'list']:\n"
                f"    print(open({os.path.join(self.dir, 'list.json')!r}).read())\n")

    def lists(self, rows):
        with open(os.path.join(self.dir, "list.json"), "w") as f:
            json.dump(rows, f)

    def test_its_agents_pull_request_shows_while_it_works(self):
        t = {"id": 9, "title": "Login", "state": "running", "agents": [], "mode": "worktree", "worktree": self.dir, "branch": "b"}
        self.store.data["tasks"] = [t]
        self.lists([])
        with unittest.mock.patch.object(self.tick, "github", lambda s: "o/r"):
            self.tick.seen_pr(self.store, t)
            self.assertNotIn("pr_seen", t)
            self.lists([{"number": 20, "url": "https://github.com/o/r/pull/20", "isCrossRepository": False, "baseRefName": "main"}])
            self.tick.seen_pr(self.store, t)
            self.assertNotIn("pr_seen", t)  # asked at most every few minutes
            self.clock[0] += self.tick.PR_OPEN_EVERY
            self.tick.seen_pr(self.store, t)
            self.assertEqual(t["pr_seen"], {"number": 20, "url": "https://github.com/o/r/pull/20", "repo": "o/r"})
            # ready records it as its own: the seen one goes
            t["pr"] = {"number": 20, "url": "https://github.com/o/r/pull/20", "repo": "o/r"}
            self.tick.seen_pr(self.store, t)
            self.assertNotIn("pr_seen", t)


class RequiredChecksOnly(PrLooks):
    """GitHub #1221: merge 'after checks' waits on the base branch's required checks only (GitHub marks them: the
    GraphQL isRequired), so a red or running optional check never stops it merging or queueing."""

    BUILD = {"name": "build", "status": "COMPLETED", "conclusion": "SUCCESS"}
    LINT_RED = {"name": "lint", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": ""}
    BUILD_RED = {"name": "build", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": ""}

    def gh_script(self):
        required = os.path.join(self.dir, "required.json")
        return ("#!/usr/bin/env python3\nimport json, sys\n"
                f"open({self.gh_log!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                "if sys.argv[1:3] == ['pr', 'view']:\n"
                f"    print(open({os.path.join(self.dir, 'view.json')!r}).read())\n"
                "elif sys.argv[1:3] == ['api', 'graphql'] and 'isRequired' in ' '.join(sys.argv):\n"
                f"    print(open({required!r}).read())\n"
                "elif sys.argv[1:3] == ['api', 'repos/o/r']:\n    print(json.dumps({'allow_squash_merge': True}))\n"
                "elif sys.argv[1] == 'api':\n    print('[]')\n")

    def requires(self, *names, rows=("build", "lint")):
        nodes = [{"__typename": "CheckRun", "name": n, "isRequired": n in names} for n in rows]
        with open(os.path.join(self.dir, "required.json"), "w") as f:
            json.dump({"data": {"repository": {"pullRequest": {"commits": {"nodes": [
                {"commit": {"statusCheckRollup": {"contexts": {"nodes": nodes}}}}]}}}}}, f)

    def auto(self):
        t = self.said_ready()
        t["auto_merge"], t["state"], t["ready_at"] = "checks", "ready", 1
        return t

    def merge(self, t):
        for name in ("watch_main", "update_main"):
            p = unittest.mock.patch.object(self.commands, name, lambda *a, **k: None)
            p.start()
            self.addCleanup(p.stop)
        p = unittest.mock.patch.object(self.commands, "finish", lambda s, t, even_if_busy=False: t.update(state="done"))
        p.start()
        self.addCleanup(p.stop)
        return self.commands.merge_now(self.store, t)

    def merged(self):
        with open(self.gh_log) as f:
            return any(a[:2] == ["pr", "merge"] for a in map(json.loads, f))

    def test_a_red_optional_check_holds_it(self):
        # dmalis/shepherdr#327 (was #1221's "never stops it"): a check red at its head holds the merge, required or not,
        # and goes back to its agent as any failed check
        for how in ("checks", "auto"):
            t = self.auto()
            t["auto_merge"] = how
            self.requires("build")
            self.github_says(checks=[self.BUILD, self.LINT_RED])
            self.look(t)
            self.assertEqual(t["attention"], "Checks failing: lint.", how)
            self.assertEqual(self.merge(t), "Checks failing: lint.", how)
            self.assertFalse(self.merged(), how)

    def test_a_red_required_check_still_does(self):
        t = self.auto()
        self.requires("build")
        self.github_says(checks=[self.BUILD_RED, self.LINT_RED])
        self.look(t, after=1000)
        self.assertEqual(t["attention"], "Checks failing: build, lint.")
        self.assertEqual(self.merge(t), "Checks failing: build, lint.")
        self.assertFalse(self.merged())

    def test_a_running_optional_check_isnt_waited_on(self):
        t = self.auto()
        self.requires("build")
        self.github_says(checks=[self.BUILD, {"name": "lint", "status": "IN_PROGRESS", "conclusion": ""}])
        self.assertEqual(self.merge(t), self.commands.IN_QUEUE)  # merged on GitHub (this fake's pull request stays open)
        self.assertTrue(self.merged())

    def test_no_required_checks_waits_on_every_one_as_before(self):
        t = self.auto()
        self.requires()
        self.github_says(checks=[self.BUILD, self.LINT_RED])
        self.look(t, after=1000)
        self.assertEqual(t["attention"], "Checks failing: lint.")

    LINT_RUNS = {"name": "lint", "status": "IN_PROGRESS", "conclusion": ""}

    def test_on_its_own_never_waits_for_a_check_nobody_requires(self):
        # Merge "on its own" on a base that requires no checks: a running optional one is no wait, and its row says
        # Merging, not "Merges once its checks pass".
        t = self.auto()
        t["auto_merge"] = "auto"
        self.requires()
        self.github_says(checks=[self.BUILD, self.LINT_RUNS])
        self.look(t)
        self.assertNotIn("wait", t["pr"])
        self.assertEqual(self.agents.ready_wait(t, []), "Merging")
        self.assertEqual(self.merge(t), self.commands.IN_QUEUE)  # merged on GitHub (this fake's pull request stays open)
        self.assertTrue(self.merged())

    def test_after_checks_still_waits_for_a_running_one_nobody_requires(self):
        t = self.auto()
        self.requires()
        self.github_says(checks=[self.BUILD, self.LINT_RUNS])
        self.assertEqual(self.agents.ready_wait(t, []), "Waiting for GitHub's checks")  # dmalis/shepherdr#42
        self.assertEqual(self.merge(t), self.commands.CHECKS_RUNNING)
        self.assertFalse(self.merged())

    def test_on_its_own_still_waits_for_a_required_check(self):
        t = self.auto()
        t["auto_merge"] = "auto"
        self.requires("build")
        self.github_says(checks=[{"name": "build", "status": "IN_PROGRESS", "conclusion": ""}, self.LINT_RUNS])
        self.assertEqual(self.merge(t), self.commands.CHECKS_RUNNING)
        self.assertFalse(self.merged())

    def test_a_merge_by_hand_follows_its_merge_setting(self):
        # shepherdr-task merge on a task set to merge on its own (auto_merge not set yet): no wait for an optional check.
        t = self.auto()
        t.pop("auto_merge")
        t["set"] = {"merge": "auto", "proof": "off"}  # dmalis/shepherdr#215: no proof held it
        self.requires()
        self.github_says(checks=[self.BUILD, self.LINT_RUNS])
        self.assertEqual(self.merge(t), self.commands.IN_QUEUE)
        self.assertTrue(self.merged())

    def test_github_unable_to_say_waits_on_every_one_on_its_own_too(self):
        t = self.auto()
        t["auto_merge"] = "auto"
        with open(os.path.join(self.dir, "required.json"), "w") as f:
            f.write("not json")
        self.github_says(checks=[self.BUILD, self.LINT_RUNS])
        self.assertEqual(self.merge(t), self.commands.CHECKS_RUNNING)

    def test_github_unable_to_say_waits_on_every_one(self):
        t = self.auto()
        with open(os.path.join(self.dir, "required.json"), "w") as f:
            f.write("not json")
        self.github_says(checks=[self.BUILD, self.LINT_RED])
        self.assertEqual(self.merge(t), "Checks failing: lint.")

    def test_all_green_asks_github_nothing_more(self):
        t = self.auto()
        self.requires("build")
        self.github_says(checks=[self.BUILD])
        self.assertEqual(self.merge(t), self.commands.IN_QUEUE)  # merged on GitHub (this fake's pull request stays open)
        with open(self.gh_log) as f:
            # dmalis/shepherdr#201: only the repo's merge methods (GraphQL's own budget), never its required checks
            self.assertFalse(any(a[:2] == ["api", "graphql"] and "isRequired" in " ".join(a) for a in map(json.loads, f)))

    def test_accept_without_after_checks_still_bounces_a_red_optional_check_to_its_agent(self):
        # Not merging by itself: a Ready task's red check still goes back to its agent, as before.
        t = self.said_ready()
        self.requires("build")
        self.github_says(checks=[self.BUILD, self.LINT_RED])
        self.assertEqual(self.look(t, after=1000)[:2], ("working", "“lint” failed · back to its agent to fix"))  # dmalis/shepherdr#42


class MergeGuard(PrLooks):
    """dmalis/shepherdr#411, #327 and finding e84d70ba69: the one merge guard (merge_guard.py). A check known red at the
    commit a merge lands holds it, on every path; one that runs again holds it as running until it passes; a running
    one that was never red follows the setting; an older commit's green never decides for a newer one; a red run the
    description's edit started again is a wait, never "Checks failing"."""

    # RequiredChecksOnly's fake gh and helpers, reused (a subclass would run its tests again)
    gh_script, requires, auto, merge, merged = (RequiredChecksOnly.gh_script, RequiredChecksOnly.requires, RequiredChecksOnly.auto,
                                                RequiredChecksOnly.merge, RequiredChecksOnly.merged)
    BUILD, LINT_RED, LINT_RUNS = RequiredChecksOnly.BUILD, RequiredChecksOnly.LINT_RED, RequiredChecksOnly.LINT_RUNS
    LINT_OK = {"name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS"}

    def setUp(self):
        super().setUp()
        import shepherdr_task.merge_guard as guard
        self.guard = guard
        p = unittest.mock.patch.object(guard, "now", lambda: self.clock[0])
        p.start()
        self.addCleanup(p.stop)

    def on_its_own(self):
        t = self.auto()
        t["auto_merge"] = "auto"
        t["proof"] = "its-proof"   # SD-576: Proof (on by default) asked for and none yet holds every merge on its own
        self.requires("build")
        return t

    def iso(self, ms):
        import datetime
        return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_a_red_check_that_runs_again_holds_it_until_it_passes(self):
        t = self.on_its_own()
        self.github_says(checks=[self.BUILD, self.LINT_RED])
        self.look(t)
        self.assertEqual(t["pr"]["checks_at"], {"head": "abc", "red": ["/lint"]})
        # run again (by hand, or a rerun): a running optional check is no wait on its own, but this one was red here
        self.github_says(checks=[self.BUILD, self.LINT_RUNS])
        self.assertEqual(self.merge(t), self.commands.CHECKS_RUNNING)
        self.assertFalse(self.merged())
        self.github_says(checks=[self.BUILD, self.LINT_OK])
        self.assertEqual(self.merge(t), self.commands.IN_QUEUE)  # merged on GitHub (this fake's pull request stays open)
        self.assertTrue(self.merged())
        self.assertEqual(t["pr"]["checks_at"], {"head": "abc", "red": []})

    def test_a_running_check_never_red_follows_the_setting(self):
        t = self.on_its_own()
        self.github_says(checks=[self.BUILD, self.LINT_RUNS])
        self.assertEqual(self.merge(t), self.commands.IN_QUEUE)
        self.assertTrue(self.merged())

    def test_an_older_commits_green_never_decides_for_a_newer_one(self):
        t = self.on_its_own()
        self.github_says(checks=[self.BUILD, self.LINT_OK])
        self.look(t)
        self.assertEqual(t["pr"]["checks_at"], {"head": "abc", "red": []})
        green = {"state": "OPEN", "headRefOid": "abc", "statusCheckRollup": [self.BUILD, self.LINT_OK]}
        self.assertEqual(self.guard.hold(t, "def", green), "Waiting for GitHub's checks.")
        # read fresh at the merge call (the merge queue's requeue): GitHub still shows the older commit
        self.assertEqual(self.guard.pr_merge(t, "def"), (False, "Waiting for GitHub's checks.", True))
        self.assertFalse(self.merged())
        # nor does an older commit's red hold a newer one
        self.guard.note(t, {"headRefOid": "abc", "statusCheckRollup": [self.BUILD, self.LINT_RED]})
        newer = {"state": "OPEN", "headRefOid": "def", "statusCheckRollup": [self.BUILD, self.LINT_RUNS]}
        self.assertIsNone(self.guard.hold(t, "def", newer))

    def test_a_check_red_at_head_holds_a_queue_requeue_read_fresh(self):
        t = self.on_its_own()
        self.github_says(checks=[self.BUILD, self.LINT_RED])
        self.assertEqual(self.tick.queue_merge(t, "abc", s=self.store), (False, "Checks failing: lint."))
        self.assertFalse(self.merged())
        # the merge queue dropped it for a timeout while a check red there before runs again: no Needs you, it merges
        # by itself once that passes
        t.update(merge_queued=self.clock[0] - 10 * 60000, auto_merge=None)
        self.github_says(checks=[self.BUILD, self.LINT_RUNS])
        with open(os.path.join(self.dir, "view.json")) as f:
            v = json.load(f)
        with unittest.mock.patch.object(self.tick, "queue_entry", lambda t: {"in": False, "auto": False, "reason": "CHECKS_TIMED_OUT", "state": "OPEN"}):
            self.tick.queue_pass(self.store, t, v, {"attention": []})
        self.assertEqual((t.get("attention"), t.get("auto_merge"), self.merged()), (None, "checks", False))

    def test_a_check_red_while_in_the_merge_queue_takes_it_out_once(self):
        t = self.on_its_own()
        v = {"state": "OPEN", "headRefOid": "abc", "mergeable": "MERGEABLE", "statusCheckRollup": [self.BUILD, self.LINT_RED]}
        out = []
        with unittest.mock.patch.object(self.tick, "queue_entry", lambda t: {"in": True, "auto": False, "id": "PR_1"}), \
                unittest.mock.patch.object(self.tick, "unqueue", lambda q: (out.append(q["id"]), (True, None))[1]):
            self.assertTrue(self.tick.refuse_queue(self.store, t, v, {}))
            self.assertFalse(self.tick.refuse_queue(self.store, t, v, {}))
        self.assertEqual(out, ["PR_1"])

    def test_a_cleared_hold_never_lets_a_later_red_check_through(self):
        # SD-576 (dmalis/shepherdr#750): taken out for a hold that is the person's at abc; the hold cleared and queued
        # again from outside, then an optional check fails at the same commit: it comes out again
        from shepherdr_task import landing
        t = self.on_its_own()
        green = {"state": "OPEN", "headRefOid": "abc", "mergeable": "MERGEABLE", "statusCheckRollup": [self.BUILD, self.LINT_OK]}
        red = {**green, "statusCheckRollup": [self.BUILD, self.LINT_RED]}
        out, hold = [], ["Waits for your Accept: it touches what you asked to see first: billing."]
        with unittest.mock.patch.object(self.tick, "queue_entry", lambda t: {"in": True, "auto": False, "id": "PR_1"}), \
                unittest.mock.patch.object(self.tick, "unqueue", lambda q: (out.append(q["id"]), (True, None))[1]), \
                unittest.mock.patch.object(landing, "queued_out", lambda s, t, v: hold[0]):
            self.assertTrue(self.tick.refuse_queue(self.store, t, green, {}))
            self.assertFalse(self.tick.refuse_queue(self.store, t, green, {}), "the same hold: refused once")
            hold[0] = None   # the hold cleared; queued again
            self.assertFalse(self.tick.refuse_queue(self.store, t, green, {}))
            self.assertTrue(self.tick.refuse_queue(self.store, t, red, {}), "a newer failing check at the same commit")
        self.assertEqual(out, ["PR_1", "PR_1"])

    def edit_restarts(self, t, *names):
        t["pushed"] = {"sha": "abc", "at": self.clock[0]}
        self.guard.edited(t)
        p = unittest.mock.patch.object(self.guard, "edit_workflows", lambda s, t, sha: (set(names), {"Fork check", "Check"}))
        p.start()
        self.addCleanup(p.stop)

    def fork_check(self, **row):
        return {"name": "fork-check", "workflowName": "Fork check", "status": "COMPLETED", "conclusion": "FAILURE",
                "detailsUrl": "https://github.com/o/r/actions/runs/5/job/6", "startedAt": self.iso(self.clock[0] - 120_000), **row}

    def test_a_red_run_the_edit_starts_again_is_a_wait(self):
        """e84d70ba69: ready --pr-body edits the description; fork-check (on edited) runs again, and the same ready
        read its old red run: a wait now, and the merge goes through once the new run passed."""
        t = self.on_its_own()
        self.edit_restarts(t, "Fork check")
        self.github_says(checks=[self.BUILD, self.fork_check()])
        self.assertEqual(self.merge(t), self.commands.CHECKS_RUNNING)
        self.assertNotIn("attention", t)
        # GitHub lists the new run: still a wait (it was red here), then it passes
        self.clock[0] += 30_000
        self.github_says(checks=[self.BUILD, self.fork_check(status="IN_PROGRESS", conclusion="", startedAt=self.iso(self.clock[0]),
                                                             detailsUrl="https://github.com/o/r/actions/runs/7/job/8")])
        self.assertEqual(self.merge(t), self.commands.CHECKS_RUNNING)
        self.github_says(checks=[self.BUILD, self.fork_check(conclusion="SUCCESS", startedAt=self.iso(self.clock[0]),
                                                             detailsUrl="https://github.com/o/r/actions/runs/7/job/8")])
        self.assertEqual(self.merge(t), self.commands.IN_QUEUE)
        self.assertTrue(self.merged())

    def test_an_edit_starts_no_other_workflow_again(self):
        t = self.on_its_own()
        self.edit_restarts(t, "Fork check")
        lint = {**self.fork_check(), "name": "lint", "workflowName": "Check"}
        self.github_says(checks=[self.BUILD, lint])
        self.assertEqual(self.merge(t), "Checks failing: lint.")

    def test_a_red_run_never_started_again_stands_after_a_while(self):
        t = self.on_its_own()
        self.edit_restarts(t, "Fork check")
        self.github_says(checks=[self.BUILD, self.fork_check()])
        self.clock[0] += self.guard.EDIT_RERUN_MS
        self.assertEqual(self.merge(t), "Checks failing: fork-check.")
        self.assertFalse(self.merged())

    def test_which_workflows_run_on_edited(self):
        with open(os.path.join(ROOT, ".github", "workflows", "fork-check.yml")) as f:
            self.assertTrue(self.guard.reruns_on_edit(f.read()))
        with open(os.path.join(ROOT, ".github", "workflows", "check.yml")) as f:
            self.assertFalse(self.guard.reruns_on_edit(f.read()))
        self.assertFalse(self.guard.reruns_on_edit("on: [pull_request, push]\njobs: {}\n"))
        self.assertTrue(self.guard.reruns_on_edit("on:\n  pull_request_target:\n    types:\n      - opened\n      - edited\n"))
        self.assertFalse(self.guard.reruns_on_edit("on:\n  push:\n    types: [edited]\n"))

    # ---- the review round's findings ----------------------------------------------------------------------------

    def test_a_read_that_leaves_a_red_check_out_holds_it(self):
        """A partial read (checks_unknown) that doesn't list a check red at this commit: unknown, so a wait."""
        t = self.on_its_own()
        self.guard.note(t, {"headRefOid": "abc", "statusCheckRollup": [self.BUILD, self.LINT_RED]})
        partial = {"state": "OPEN", "headRefOid": "abc", "checks_unknown": True, "statusCheckRollup": [self.BUILD]}
        self.assertEqual(self.guard.hold(t, "abc", partial), self.commands.CHECKS_RUNNING)
        self.guard.note(t, partial)
        self.assertEqual(t["pr"]["checks_at"]["red"], ["/lint"], "a partial read keeps the record")
        # a whole read that lists it passed lets it go
        self.assertIsNone(self.guard.hold(t, "abc", {"headRefOid": "abc", "statusCheckRollup": [self.BUILD, self.LINT_OK]}))

    def test_a_view_of_an_older_commit_never_wipes_the_record(self):
        """GitHub still shows the commit before Herdr's push, green: what was red at the pushed one stays."""
        t = self.on_its_own()
        t["pushed"] = {"sha": "def", "at": self.clock[0]}
        self.guard.note(t, {"headRefOid": "def", "statusCheckRollup": [self.BUILD, self.LINT_RED]})
        self.assertFalse(self.guard.note(t, {"headRefOid": "abc", "statusCheckRollup": [self.BUILD, self.LINT_OK]}))
        self.assertEqual(t["pr"]["checks_at"], {"head": "def", "red": ["/lint"]})
        rerun = {"headRefOid": "def", "statusCheckRollup": [self.BUILD, self.LINT_RUNS]}
        self.assertEqual(self.guard.hold(t, "def", rerun), self.commands.CHECKS_RUNNING)

    def test_a_check_red_after_herdr_queued_it_takes_it_out(self):
        """Herdr put it in GitHub's merge queue, then a check turned red at its head: taken out before the queue can
        merge it, and it goes back to its agent."""
        t = self.on_its_own()
        t["merge_queued"] = self.clock[0]
        self.github_says(checks=[self.BUILD, self.LINT_RED])
        out = []
        with unittest.mock.patch.object(self.tick, "queue_entry", lambda t: {"in": True, "auto": False, "id": "PR_1"}), \
                unittest.mock.patch.object(self.tick, "unqueue", lambda q: (out.append(q["id"]), (True, None))[1]):
            self.look(t)
        self.assertEqual((out, t.get("merge_queued"), t["pr"].get("checks_at")), (["PR_1"], None, {"head": "abc", "red": ["/lint"]}))

    def test_a_hold_that_is_the_persons_after_herdr_queued_it_takes_it_out(self):
        """SD-576 review round 1: Herdr queued it, all green, then a hold that is the person's came (Proof asked for,
        Merge switched to Ask me first): taken out, as a red check would."""
        from shepherdr_task import landing
        t = self.on_its_own()
        t["merge_queued"] = self.clock[0]
        self.github_says(checks=[self.BUILD, self.LINT_OK])
        out = []
        with unittest.mock.patch.object(self.tick, "queue_entry", lambda t: {"in": True, "auto": False, "id": "PR_1"}), \
                unittest.mock.patch.object(self.tick, "unqueue", lambda q: (out.append(q["id"]), (True, None))[1]), \
                unittest.mock.patch.object(landing, "queued_out", lambda s, t, v: landing.MERGE_ASK):
            self.look(t)
        self.assertEqual((out, t.get("merge_queued")), (["PR_1"], None))

    def test_a_newer_failing_run_of_the_same_check_comes_out_again(self):
        """SD-576 review round 1: taken out for a failed optional check, which ran again and passed; queued again, a
        newer run of the same check fails with the same words: it comes out again (one removal per failed run)."""
        from shepherdr_task import landing
        t = self.on_its_own()
        run = lambda n: {**self.LINT_RED, "detailsUrl": f"https://github.com/o/r/actions/runs/{n}/job/{n + 1}"}
        red5 = {"state": "OPEN", "headRefOid": "abc", "mergeable": "MERGEABLE", "statusCheckRollup": [self.BUILD, run(5)]}
        green = {**red5, "statusCheckRollup": [self.BUILD, self.LINT_OK]}
        red7 = {**red5, "statusCheckRollup": [self.BUILD, run(7)]}
        out = []
        with unittest.mock.patch.object(self.tick, "queue_entry", lambda t: {"in": True, "auto": False, "id": "PR_1"}), \
                unittest.mock.patch.object(self.tick, "unqueue", lambda q: (out.append(q["id"]), (True, None))[1]), \
                unittest.mock.patch.object(landing, "queued_out", lambda s, t, v: None):
            self.assertTrue(self.tick.refuse_queue(self.store, t, red5, {}))
            self.assertFalse(self.tick.refuse_queue(self.store, t, red5, {}), "the same failed run: once")
            self.assertFalse(self.tick.refuse_queue(self.store, t, green, {}))
            self.assertTrue(self.tick.refuse_queue(self.store, t, red7, {}), "a newer failed run, the same words")
        self.assertEqual(out, ["PR_1", "PR_1"])

    def test_which_workflows_run_on_edited_inline(self):
        self.assertTrue(self.guard.reruns_on_edit("on: {pull_request: {types: [opened, edited]}}\njobs: {}\n"))
        self.assertFalse(self.guard.reruns_on_edit("on: {pull_request: {types: [opened]}, push: {}}\njobs: {}\n"))

    def test_a_merge_here_has_one_guard(self):
        """#411: a merge in the folder (Accept's fast-forward, its agent asked to merge) asks merge_guard.local()."""
        t = {"id": 1, "triage_fix": {"repo": "o/r", "issue": 5, "kind": "own"}}
        with unittest.mock.patch("shepherdr_task.triage_fix.linked", lambda t: t.get("triage_fix")):
            self.assertEqual(self.guard.local(t), "A Triage fix merges only through its pull request, and this one has none: "
                             "it waits for you (merge it by hand, or close it).")
            self.assertIsNone(self.guard.local({"id": 2}))


class ChecksUnreadable(PrLooks):
    """SHEP-179: a GitHub token that reads the pull request but not its checks (the exe.dev GitHub integration's):
    gh pr view with statusCheckRollup fails with GitHub's own GraphQL error, and the REST check runs with a 403. The
    task is never stuck Working on checks nobody can see, and Accept merges (GitHub refuses what its checks block)."""

    ERR = ("GraphQL: Resource not accessible by personal access token (repository.pullRequest.statusCheckRollup.nodes.0"
           ".commit.statusCheckRollup.contexts.nodes.0), Resource not accessible by personal access token "
           "(repository.pullRequest.statusCheckRollup.nodes.0.commit.statusCheckRollup.contexts.nodes.1)")
    DENIED = ('{"message":"Resource not accessible by personal access token","status":"403"}'
              "gh: Resource not accessible by personal access token (HTTP 403)")

    def gh_script(self):
        d = self.dir
        return ("#!/usr/bin/env python3\nimport json, os, sys\n"
                f"a = sys.argv[1:]\nopen({self.gh_log!r}, 'a').write(json.dumps(a) + '\\n')\n"
                f"def file(n):\n    p = os.path.join({d!r}, n)\n    return open(p).read() if os.path.exists(p) else None\n"
                "if a[:2] == ['pr', 'view'] and 'statusCheckRollup' in a[-1]:\n"
                f"    sys.stderr.write({self.ERR!r}); sys.exit(1)\n"
                "elif a[:2] == ['pr', 'view']:\n    print(file('view.json'))\n"
                "elif a[:2] == ['pr', 'merge']:\n"
                f"    open(os.path.join({d!r}, 'view.json'), 'w').write(json.dumps({{'state': 'MERGED', 'mergeCommit': {{'oid': 'f00'}}}}))\n"
                "elif a[0] == 'api' and a[1].endswith('/status'):\n"
                "    print(file('status.json') or json.dumps({'state': 'pending', 'statuses': []}))\n"
                "elif a[0] == 'api' and '/check-runs' in a[1] and file('runs.json'):\n    print(file('runs.json'))\n"
                "elif a[:2] == ['api', 'repos/o/r']:\n    print(json.dumps({'allow_squash_merge': True}))\n"
                "elif a[0] == 'api':\n"
                f"    print({self.DENIED!r}); sys.stderr.write('gh: Resource not accessible by personal access token (HTTP 403)'); sys.exit(1)\n")

    def github_says(self, merge_state="CLEAN", mergeable="MERGEABLE", runs=None):
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump({"state": "OPEN", "mergeable": mergeable, "headRefOid": "abc", "mergeStateStatus": merge_state,
                       "reviewDecision": ""}, f)
        if runs is not None:
            with open(os.path.join(self.dir, "runs.json"), "w") as f:
                json.dump({"check_runs": runs}, f)

    def test_the_view_reads_the_rest_and_says_checks_are_unknown(self):
        import shepherdr_task.github as github
        self.github_says()
        v = github.pr_view({"pr": {"number": 7, "repo": "o/r"}})
        self.assertEqual((v["state"], v["mergeable"], v["statusCheckRollup"], v["checks_unknown"]), ("OPEN", "MERGEABLE", [], True))
        with open(self.gh_log) as f:
            calls = [json.loads(x) for x in f]
        self.assertIn(["api", "repos/o/r/commits/abc/check-runs?per_page=100"], calls)

    def test_ready_with_a_note_when_github_says_clean(self):
        t = self.said_ready()
        self.github_says("CLEAN")
        self.assertEqual(self.look(t, after=5000)[:2], ("working", "Waiting for GitHub's checks"))  # GitHub may not have started them
        self.assertEqual(self.look(t, after=30_000), ("ready", None, "ready"))
        self.assertTrue(t["pr"]["checks_unknown"])
        self.assertEqual(self.store.data["github_checks"]["repo"], "o/r")
        import shepherdr_task.proof as proof
        self.assertEqual(proof.checks_of(t), {"state": "unknown", "text": "Can't read GitHub checks here: check them on GitHub."})

    def test_blocked_waits_a_while_then_is_ready_anyway(self):
        t = self.said_ready()
        self.github_says("BLOCKED")
        self.assertEqual(self.look(t, after=60_000)[:2], ("working", "Waiting for GitHub's checks"))  # dmalis/shepherdr#42
        self.assertEqual(self.look(t, after=10 * 60_000)[:2], ("working", "Waiting for GitHub's checks"))
        self.assertEqual(self.look(t, after=10 * 60_000), ("ready", None, "ready"))

    def test_rest_check_runs_still_count_when_graphql_refuses(self):
        t = self.said_ready()
        self.github_says("BLOCKED", runs=[{"name": "test", "status": "in_progress", "conclusion": None}])
        self.assertEqual(self.look(t)[:2], ("working", "Waiting for GitHub's checks · 0 of 1 passed"))  # dmalis/shepherdr#42
        self.github_says("CLEAN", runs=[{"name": "test", "status": "completed", "conclusion": "success"}])
        self.assertEqual(self.look(t), ("ready", None, "ready"))
        self.assertNotIn("checks_unknown", t["pr"])  # REST read them all: known
        self.assertNotIn("github_checks", self.store.data)
        self.github_says("BLOCKED", runs=[{"name": "test", "status": "completed", "conclusion": "failure"}])
        self.assertEqual(self.look(t, after=1000)[:2], ("working", "“test” failed · back to its agent to fix"))  # dmalis/shepherdr#42
        self.assertEqual(t["attention"], "Checks failing: test.")

    def test_accept_merges_without_check_access(self):
        t = self.said_ready()
        t["state"], t["ready_at"] = "ready", 1  # past the moment GitHub gets to start checks (#1044)
        self.github_says("CLEAN")
        for name in ("watch_main", "update_main"):
            p = unittest.mock.patch.object(self.commands, name, lambda *a, **k: None)
            p.start()
            self.addCleanup(p.stop)
        p = unittest.mock.patch.object(self.commands, "finish", lambda s, t, even_if_busy=False: t.update(state="done"))
        p.start()
        self.addCleanup(p.stop)
        self.assertIsNone(self.commands.merge_now(self.store, t))
        self.assertEqual((t["state"], t.get("merged")), ("done", True))
        with open(self.gh_log) as f:
            self.assertTrue(any(a[:2] == ["pr", "merge"] for a in map(json.loads, f)))

    def test_a_network_blip_is_not_taken_for_a_permission(self):
        import shepherdr_task.github as github
        self.assertFalse(github.denied("error connecting to api.github.com"))
        self.assertTrue(github.denied(self.ERR))
        self.assertTrue(github.denied(self.DENIED))


class ReadyAfterARebase(PrLooks):
    """dmalis/shepherdr#74: a task handed in again right after a rebase, set to merge on its own, merges only at the
    commit pushed, once GitHub shows it with its required checks passed. GitHub's view still at the commit before the
    push, or a required check not listed on the new one yet (a green optional one only, BLOCKED), is a wait, never a
    failed merge back to its agent; a head that stays another one, or a block nothing explains, is still said."""

    OLD, NEW = "0ld" * 13 + "0", "new" * 13 + "n"
    BUILD = "build"  # the one check the base branch requires

    def gh_script(self):
        d = self.dir
        return ("#!/usr/bin/env python3\nimport json, os, sys\n"
                f"a = sys.argv[1:]\nopen({self.gh_log!r}, 'a').write(json.dumps(a) + '\\n')\n"
                f"def file(n, empty='[]'):\n    p = os.path.join({d!r}, n)\n    return open(p).read() if os.path.exists(p) else empty\n"
                "if a[:2] == ['pr', 'view']:\n    print(file('view.json'))\n"
                "elif a[:2] == ['pr', 'merge']:\n"
                "    v = json.loads(file('view.json'))\n"
                "    if a[a.index('--match-head-commit') + 1] != file('head', v['headRefOid']):\n"  # its branch there
                "        sys.stderr.write('GraphQL: Head branch was modified. Review and try the merge again.'); sys.exit(1)\n"
                "    if v.get('mergeStateStatus') == 'BLOCKED':\n"
                "        sys.stderr.write('X Pull request o/r#41 is not mergeable: the base branch policy prohibits the merge.'); sys.exit(1)\n"
                f"    open(os.path.join({d!r}, 'view.json'), 'w').write(json.dumps({{'state': 'MERGED', 'mergeCommit': {{'oid': 'f00'}}}}))\n"
                "elif a[:2] == ['api', 'graphql'] and 'isRequired' in ' '.join(a):\n    print(file('required.json'))\n"
                "elif a[:2] == ['api', 'repos/o/r/rules/branches/main']:\n    print(file('rules.json'))\n"
                "elif a[:2] == ['api', 'repos/o/r/branches/main']:\n    print(file('branch.json', '{}'))\n"
                "elif a[:2] == ['api', 'repos/o/r']:\n    print(json.dumps({'allow_squash_merge': True}))\n"
                "elif a[0] == 'api':\n    print('[]')\n")

    def setUp(self):
        super().setUp()
        self.told = []
        for mod, name, value in ((self.commands, "watch_main", lambda *a, **k: None),
                                 (self.commands, "update_main", lambda *a, **k: None),
                                 (self.commands, "drop_branch", lambda s, t: None),
                                 (self.commands, "finish", lambda s, t, even_if_busy=False, quiet=False: t.update(state="done")),
                                 (self.commands, "tell", lambda s, t, msg, args=None: (self.told.append(msg), ("t1", False))[1]),
                                 (self.tick, "finish", lambda s, t, even_if_busy=False, quiet=False: t.update(state="done")),
                                 (self.tick, "due_pass", lambda s, report: None)):
            p = unittest.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        try:
            import shepherdr_task.merge_wait as merge_wait
        except ImportError:  # main before it (the before-check runs these there)
            merge_wait = None
        self.merge_wait = merge_wait
        with open(os.path.join(self.dir, "rules.json"), "w") as f:
            json.dump([{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": self.BUILD}]}}], f)

    def github_says(self, head, checks, merge_state="CLEAN"):
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump({"state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": head, "mergeStateStatus": merge_state,
                       "reviewDecision": "", "statusCheckRollup": list(checks)}, f)
        names = [c["name"] for c in checks]
        nodes = [{"__typename": "CheckRun", "name": n, "isRequired": n == self.BUILD} for n in names]
        with open(os.path.join(self.dir, "required.json"), "w") as f:
            json.dump({"data": {"repository": {"pullRequest": {"commits": {"nodes": [
                {"commit": {"statusCheckRollup": {"contexts": {"nodes": nodes}}}}]}}}}}, f)

    def branch_at(self, sha):
        """Its branch's head on GitHub, what a merge's --match-head-commit is held to (its view may lag it)."""
        with open(os.path.join(self.dir, "head"), "w") as f:
            f.write(sha)

    @staticmethod
    def check(name, status="COMPLETED", conclusion="SUCCESS"):
        return {"name": name, "status": status, "conclusion": conclusion}

    def merges(self):
        """The commits each gh pr merge was pinned to, in order."""
        with open(self.gh_log) as f:
            calls = [json.loads(x) for x in f]
        return [a[a.index("--match-head-commit") + 1] for a in calls if a[:2] == ["pr", "merge"]]

    def ready_again(self):
        """Its second ready: rebased onto main and pushed (NEW), merge on its own; its pull request was handed in at OLD."""
        t = {"id": 9, "title": "Login", "state": "running", "space": "sp1", "agents": [], "mode": "worktree",
             "worktree": self.dir, "branch": "b", "base": "main", "set": {"merge": "auto", "proof": "off"}, "head": self.NEW,
             "pr": {"number": 41, "url": "https://github.com/o/r/pull/41", "repo": "o/r", "head_sha": self.OLD, "head_at": 1}}
        self.store.data["tasks"] = [t]

        def pushed(s, t, repo, summary=None):
            t["pushed"] = {"sha": t["head"], "at": self.clock[0]}  # what github.pr_push() keeps (PushedForItsMerge)
            self.branch_at(t["head"])
            return t["pr"]
        with unittest.mock.patch.object(self.commands, "github", lambda s: "o/r"), \
                unittest.mock.patch.object(self.commands, "pr_open", pushed):
            return t, self.commands.finalize(self.store, t)

    def tick_after(self, t, after):
        """One scheduler pass over the task (tick_turn(): its look, then its merge on its own), this long after."""
        self.clock[0] += after
        t["pr"]["checked"] = 0
        report = {"attention": [], "done": []}
        self.tick.tick_turn(self.store, report)
        return report

    def test_a_second_ready_waits_for_the_new_commits_required_check_then_merges_there(self):
        # GitHub's view still at the commit handed in before, its checks green
        self.github_says(self.OLD, [self.check(self.BUILD), self.check("lint")])
        t, msg = self.ready_again()
        self.assertIn("Merging it waits: Waiting for GitHub's checks.", msg)
        self.assertEqual((t["state"], t["auto_merge"], self.merges()), ("ready", "auto", []))
        self.assertNotIn("merge_failed", t)
        # dmalis/shepherdr#42: what it waits for, never Merging before its merge runs
        self.assertEqual(self.agents.task_status(t, self.live)[2], "Waiting for GitHub's checks")
        # the new commit: a green optional check, the required one not listed yet (GitHub blocks the merge)
        self.github_says(self.NEW, [self.check("lint")], "BLOCKED")
        for after in (20_000, 6 * 60_000):  # past the moment for a block nothing names: build is named, not there
            report = self.tick_after(t, after)
            self.assertEqual((t["state"], t["auto_merge"], self.merges(), report.get("merge_failed")), ("ready", "auto", [], None))
            self.assertNotIn("attention", t)
        # the required check runs
        self.github_says(self.NEW, [self.check(self.BUILD, "IN_PROGRESS", ""), self.check("lint")], "BLOCKED")
        self.tick_after(t, 60_000)
        self.assertEqual((t["state"], self.merges()), ("ready", []))
        self.assertEqual(self.told, [])
        # it passes: merged at the commit pushed, done
        self.github_says(self.NEW, [self.check(self.BUILD), self.check("lint")])
        report = self.tick_after(t, 60_000)
        self.assertEqual((self.merges(), t["state"], report["done"]), ([self.NEW], "done", [9]))
        self.assertNotIn(self.OLD, self.merges())

    def test_a_refusal_while_github_catches_up_is_a_wait(self):
        # GitHub shows the new commit, its checks green, but its merge refuses it: not its branch's head there yet
        t, _ = self.ready_again()
        self.github_says(self.NEW, [self.check(self.BUILD)])
        self.branch_at(self.OLD)
        self.assertEqual(self.commands.merge_now(self.store, t), "Waiting for GitHub's checks.")
        self.assertEqual(self.merges(), [self.NEW])
        self.assertNotIn("attention", t)
        # the same refusal long after its push is said
        self.clock[0] += 5 * 60_000
        self.assertIn("Head branch was modified", self.commands.merge_now(self.store, t))

    def test_a_head_that_stays_another_commit_is_still_said(self):
        self.github_says(self.OLD, [self.check(self.BUILD)])
        t, _ = self.ready_again()
        self.tick_after(t, 60_000)
        self.assertEqual((t["state"], self.merges()), ("ready", []))
        report = self.tick_after(t, 5 * 60_000)
        self.assertEqual(self.merges(), [])
        self.assertIn("not at new", report["merge_failed"][0]["why"])
        self.assertEqual(t["state"], "running")  # back to its agent, told why
        self.assertIn("Run ready again", self.told[-1])

    def test_a_block_nothing_explains_is_still_said_after_a_while(self):
        # another rule blocks it (the required check passed, nothing missing)
        t, _ = self.ready_again()
        self.github_says(self.NEW, [self.check(self.BUILD), self.check("lint")], "BLOCKED")
        self.tick_after(t, 60_000)
        self.assertEqual((t["state"], self.merges()), ("ready", []))
        report = self.tick_after(t, 5 * 60_000)
        self.assertEqual(self.merges(), [self.NEW])  # tried at the commit pushed, GitHub refused
        self.assertIn("base branch policy prohibits the merge", report["merge_failed"][0]["why"])
        self.assertEqual(t["state"], "running")

    def test_a_required_check_that_never_comes_is_said_in_the_end(self):
        t, _ = self.ready_again()
        self.github_says(self.NEW, [self.check("lint")], "BLOCKED")
        self.tick_after(t, 60_000)
        self.assertEqual(self.merges(), [])
        report = self.tick_after(t, 20 * 60_000)
        self.assertEqual(self.merges(), [self.NEW])
        self.assertIn("base branch policy prohibits the merge", report["merge_failed"][0]["why"])

    def test_another_commit_waiting_on_a_review_is_still_said(self):
        # what GitHub says of the other commit (a review it requires) never holds the merge that says it
        self.github_says(self.OLD, [self.check(self.BUILD)])
        with open(os.path.join(self.dir, "view.json")) as f:
            v = dict(json.load(f), reviewDecision="REVIEW_REQUIRED")
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump(v, f)
        t, _ = self.ready_again()
        self.tick_after(t, 60_000)
        self.assertEqual(t["state"], "ready")
        report = self.tick_after(t, 5 * 60_000)
        self.assertEqual(self.merges(), [])
        self.assertIn("not at new", report["merge_failed"][0]["why"])

    def test_accept_while_github_catches_up_merges_by_itself_after(self):
        # Merge when I mark it as done: the person's Accept meets a required check not listed yet
        t, _ = self.ready_again()
        t["set"], t["state"] = {"merge": "ask"}, "ready"
        t.pop("auto_merge", None)
        self.github_says(self.NEW, [self.check("lint")], "BLOCKED")
        said = []
        import argparse
        with unittest.mock.patch.object(self.commands, "open_store", lambda args, write=True, wait=None: self.store), \
                unittest.mock.patch.object(self.commands, "view", lambda s, t, live=None, helpers=(): dict(t)), \
                unittest.mock.patch.object(self.commands, "say", lambda args, v, text: said.append(text)):
            self.commands.cmd_accept(argparse.Namespace(id="9", json=True, folder=None))
        self.assertEqual((t["auto_merge"], self.merges(), t["state"]), ("checks", [], "ready"))
        self.assertIn("merges once its checks pass", said[-1])
        self.github_says(self.NEW, [self.check(self.BUILD), self.check("lint")])
        self.tick_after(t, 60_000)
        self.assertEqual((self.merges(), t["state"]), ([self.NEW], "done"))

    def test_accept_while_no_no_reply_author_can_be_found_merges_by_itself_once_one_can(self):
        """dmalis/shepherdr#889: the merge names a no-reply address as its author. With none to be found the person's
        Accept still stands: nothing is merged, the task keeps merging by itself, and the same Accept lands once the lookup
        works again (never a failed merge sent back to its agent, never an Accept the person must give twice)."""
        import argparse
        from shepherdr_task import merge_guard
        t, _ = self.ready_again()
        t["set"], t["state"] = {"merge": "ask"}, "ready"
        t.pop("auto_merge", None)
        self.github_says(self.NEW, [self.check(self.BUILD), self.check("lint")])
        said, views = [], []
        why = f"{merge_guard.AUTHOR_WAIT} to name as the merge's author (HTTP 502): it merges once it can."
        lookup = {"now": (None, why)}
        with unittest.mock.patch.object(merge_guard, "author_email", lambda t, s, call: lookup["now"]), \
                unittest.mock.patch.object(self.commands, "open_store", lambda args, write=True, wait=None: self.store), \
                unittest.mock.patch.object(self.commands, "view", lambda s, t, live=None, helpers=(): dict(t)), \
                unittest.mock.patch.object(self.commands, "say", lambda args, v, text: (said.append(text), views.append(v))):
            self.commands.cmd_accept(argparse.Namespace(id="9", json=True, folder=None))
            self.assertEqual((t["auto_merge"], self.merges(), t["state"]), ("checks", [], "ready"))
            self.assertNotIn("merge_failed", t)
            self.assertIn(f" accepted. {why}", said[-1])  # the person is told why, on the spot
            self.assertEqual(views[-1]["pr"]["wait"], why, "the Accept's own answer carries the reason in the wait field")
            # the outage goes on, the checks green: the tick keeps the task merging and asks again
            self.tick_after(t, 60_000)
            self.assertEqual((t["state"], t["auto_merge"], self.merges()), ("ready", "checks", []))
            lookup["now"] = ("1+dev@users.noreply.github.com", None)
            self.tick_after(t, 60_000)
        self.assertEqual((self.merges(), t["state"]), ([self.NEW], "done"))
        with open(self.gh_log) as f:
            [merge] = [json.loads(x) for x in f if json.loads(x)[:2] == ["pr", "merge"]]
        self.assertEqual(merge[merge.index("--author-email") + 1], "1+dev@users.noreply.github.com")

    def test_a_refusal_with_no_checks_listed_yet_is_a_wait(self):
        t, _ = self.ready_again()
        green = {"state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": self.NEW, "mergeStateStatus": "CLEAN",
                 "reviewDecision": "", "statusCheckRollup": [self.check(self.BUILD)]}
        self.github_says(self.NEW, [], "BLOCKED")  # what GitHub has when its merge is asked
        with unittest.mock.patch.object(self.commands, "pr_view", side_effect=[green, dict(green, mergeStateStatus="BLOCKED",
                                                                                         statusCheckRollup=[])]):
            self.assertEqual(self.commands.merge_now(self.store, t), "Waiting for GitHub's checks.")
        self.assertEqual(self.merges(), [self.NEW])
        self.assertNotIn("attention", t)

    def test_a_red_optional_check_holds_it_under_a_policy_block_too(self):
        # dmalis/shepherdr#327 (was: merged once the block's wait ran out, and GitHub refused it): a check red at its
        # head holds it, required or not, and goes back to its agent; GitHub is never asked to merge it
        t, _ = self.ready_again()
        self.github_says(self.NEW, [self.check(self.BUILD), self.check("lint", conclusion="FAILURE")], "BLOCKED")
        self.tick_after(t, 60_000)
        self.tick_after(t, 5 * 60_000)
        self.assertEqual((self.merges(), t["attention"]), ([], "Checks failing: lint."))

    def test_required_checks_from_branch_protection_and_rulesets(self):
        os.remove(os.path.join(self.dir, "rules.json"))
        with open(os.path.join(self.dir, "branch.json"), "w") as f:
            json.dump({"protection": {"required_status_checks": {"enforcement_level": "non_admins", "contexts": ["ci"],
                                                                  "checks": [{"context": "e2e"}]}}}, f)
        self.assertEqual(self.merge_wait.required_names("o/r", "main"), {"ci", "e2e"})
        with open(os.path.join(self.dir, "branch.json"), "w") as f:
            json.dump({"protection": {"required_status_checks": {"enforcement_level": "off", "contexts": ["ci"]}}}, f)
        self.assertEqual(self.merge_wait.required_names("o/r", "main"), set())


class QueueEntryNotice(PrLooks):
    """dmalis/shepherdr#576: an older `dequeue_owed: true` names no pull request. Through the scheduler's whole pass
    (tick_turn(): the owed pass, its look, its merge on its own) it is the task's own notice, `queue_unsure`: a failing
    check or a conflict handed back to its agent never replaces or clears it, and it holds no merge of the pull request
    the task has now (#624); a task saved by this change's earlier build ("?" in dequeue_owed, its words on the attention
    line) gets the same on its first pass. ReadyAfterARebase's fake GitHub, whose merge merges. Its news: news.py's pass
    (test_queue_owed QueueEntryNews)."""

    OLD, NEW, BUILD = ReadyAfterARebase.OLD, ReadyAfterARebase.NEW, ReadyAfterARebase.BUILD
    gh_script, github_says, branch_at = ReadyAfterARebase.gh_script, ReadyAfterARebase.github_says, ReadyAfterARebase.branch_at
    merges, tick_after, check = ReadyAfterARebase.merges, ReadyAfterARebase.tick_after, staticmethod(ReadyAfterARebase.check)

    def setUp(self):
        PrLooks.setUp(self)
        self.told = []
        for mod, name, value in ((self.commands, "watch_main", lambda *a, **k: None),
                                 (self.commands, "update_main", lambda *a, **k: None),
                                 (self.commands, "drop_branch", lambda s, t: None),
                                 (self.commands, "finish", lambda s, t, even_if_busy=False, quiet=False: t.update(state="done")),
                                 (self.commands, "tell", lambda s, t, msg, args=None: (self.told.append(msg), ("t1", False))[1]),
                                 (self.tick, "finish", lambda s, t, even_if_busy=False, quiet=False: t.update(state="done")),
                                 (self.tick, "due_pass", lambda s, report: None)):
            p = unittest.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        with open(os.path.join(self.dir, "rules.json"), "w") as f:
            json.dump([{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": self.BUILD}]}}], f)

    def handed_in(self, owed=True):
        """Ready at NEW, set to merge on its own, carrying an older record's `dequeue_owed` (`true` by default)."""
        t = {"id": 9, "title": "Login", "state": "ready", "space": "sp1", "agents": [], "mode": "worktree", "worktree": self.dir,
             "branch": "b", "base": "main", "set": {"merge": "auto", "proof": "off"}, "auto_merge": "auto", "head": self.NEW,
             "ready_at": self.clock[0], "ready_turns": {"t1": 6}, "pushed": {"sha": self.NEW, "at": self.clock[0]},
             "pr": {"number": 41, "url": "https://github.com/o/r/pull/41", "repo": "o/r", "head_sha": self.NEW, "head_at": 1},
             "dequeue_owed": owed}
        self.store.data["tasks"] = [t]
        self.branch_at(self.NEW)
        return t

    def notice_kept(self, t):
        import shepherdr_task.queue_owed as queue_owed
        self.assertIn(queue_owed.NOTICE, t)
        self.assertNotEqual(t.get("attention"), queue_owed.UNSURE_WORDS)
        self.assertNotIn("dequeue_owed", t)

    def test_a_failing_check_then_green_merges_and_the_notice_stays(self):
        t = self.handed_in()
        self.github_says(self.NEW, [self.check(self.BUILD, conclusion="FAILURE")])
        self.tick_after(t, 60_000)
        self.assertTrue((t.get("attention") or "").startswith("Checks failing"), t.get("attention"))
        self.notice_kept(t)
        self.github_says(self.NEW, [self.check(self.BUILD)])
        self.tick_after(t, 60_000)  # green: the same pass merges it, nothing of the old entry's holds it (#624)
        self.assertEqual((t["state"], self.merges()), ("done", [self.NEW]))
        self.notice_kept(t)
        self.tick_after(t, 60_000)
        self.notice_kept(t)  # Done, its card still says it: only "I checked GitHub" clears it

    def test_a_task_saved_by_the_earlier_build_merges_green_and_gets_the_notice(self):
        import shepherdr_task.queue_owed as queue_owed
        t = self.handed_in({"?": self.clock[0], "?shown": self.clock[0]})
        t.update(attention=queue_owed.UNSURE_WORDS, attention_at=self.clock[0])
        self.github_says(self.NEW, [self.check(self.BUILD)])
        self.tick_after(t, 60_000)  # its first pass moves it, before its merge on its own: nothing holds it (#624)
        self.assertEqual((t["state"], self.merges()), ("done", [self.NEW]))
        self.notice_kept(t)
        self.assertNotIn("attention", t)

    def test_a_conflict_handed_back_to_its_agent_never_clears_the_notice(self):
        t = self.handed_in()
        self.github_says(self.NEW, [self.check(self.BUILD)], "DIRTY")
        with open(os.path.join(self.dir, "view.json")) as f:
            v = json.load(f)
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump(dict(v, mergeable="CONFLICTING"), f)
        with unittest.mock.patch.object(self.tick, "collision", lambda *a, **k: None):
            for _ in range(3):
                self.tick_after(t, 60_000)
                self.notice_kept(t)
        self.assertEqual((t["state"], self.merges()), ("running", []))  # handed back to its resting agent
        self.assertIn("conflicts", t["back"]["why"])  # its attention, the conflict's, is upstream's to keep or clear


class MainRedTestedMerges(unittest.TestCase):
    """dmalis/shepherdr#379: the main-red notice (ghnews.main_check) names a merged task only when the failing run's
    commit includes that task's merge commit. A real throwaway repo: an old commit, then a task's merge; a fake gh
    (github.GH) answers the branch's history, its push runs and GitHub's compare."""

    def git(self, *args, day=None):
        env = {**os.environ, **({"GIT_COMMITTER_DATE": f"{day}T10:00:00Z", "GIT_AUTHOR_DATE": f"{day}T10:00:00Z"} if day else {})}
        out = subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com",
                              "-c", "commit.gpgsign=false", *args], capture_output=True, text=True, env=env, check=True)
        return out.stdout.strip()

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.ghnews as ghnews
        import shepherdr_task.github as github
        self.ghnews = ghnews
        self.dir = tempfile.mkdtemp()
        self.repo = os.path.join(self.dir, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "first", day="2026-11-10")
        self.old = self.git("commit", "-q", "--allow-empty", "-m", "old", day="2026-11-11") or self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "task")
        self.git("commit", "-q", "--allow-empty", "-m", "skills", day="2026-11-28")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge the skills task", "task", day="2026-11-28")
        self.merge = self.git("rev-parse", "HEAD")
        self.answers = {"compare": {}}
        gh = os.path.join(self.dir, "gh")
        with open(gh, "w") as f:
            f.write("#!/usr/bin/env python3\nimport json, sys\n"
                    f"a = json.load(open({os.path.join(self.dir, 'answers.json')!r}))\nargs = sys.argv[1:]\n"
                    # GitHub's own --event filter (a run's event, push when a test leaves it out)
                    "if args[:2] == ['run', 'list']:\n    ev = args[args.index('--event') + 1] if '--event' in args else None\n"
                    "    print(json.dumps([r for r in a['runs'] if ev in (None, r.get('event', 'push'))]))\n"
                    "elif args[0] == 'api' and args[1].startswith('repos/o/r/commits?'):\n    print(json.dumps(a['history']))\n"
                    "elif args[0] == 'api' and args[1].startswith('repos/o/r/compare/'):\n"
                    "    c = a['compare'].get(args[1].split('/compare/')[1])\n"
                    "    print(c) if c else sys.exit(1)\n"
                    "elif args[0] == 'api' and args[1].startswith('repos/o/r/commits/'):\n    print('2026-11-11T10:00:00Z')\n"
                    "else:\n    sys.exit(1)\n")
        os.chmod(gh, 0o755)
        self.store = Store([])
        self.store.loc["folder"] = self.repo
        for mod, name, value in ((github, "GH", gh), (github, "STORE", self.dir), (ghnews, "log_tail", lambda repo, run: None)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def notice(self, red, merged=None):
        """The notice when the newest finished push run, a failing one, ran on `red`: newer commits have none yet."""
        history = self.git("rev-list", "main").split()  # newest first, as GitHub's commits list
        self.answers.update(history=history, runs=[{"headSha": red, "status": "completed", "conclusion": "failure",
                                                    "url": "https://github.com/o/r/actions/runs/7", "workflowName": "Check", "databaseId": 7}])
        with open(os.path.join(self.dir, "answers.json"), "w") as f:
            json.dump(self.answers, f)
        w = {"repo": "o/r", "space": "sp1", "merged": merged or [{"ref": "SHEP-9", "title": "Add skills", "pr": 41, "at": 1, "sha": self.merge}]}
        report = {}
        self.ghnews.main_check(self.store, "main", w, report)
        self.assertEqual(report["main_red"], [{"folder": self.store.loc["folder"], "branch": "main", "commit": red}])
        return w["notice"]["text"]

    def test_a_run_older_than_the_merge_names_no_task(self):
        text = self.notice(self.old)
        self.assertTrue(text.startswith('<shepherdr-news event="main-red" branch="main">'), text)
        self.assertNotIn("Add skills", text)
        self.assertNotIn("SHEP-9", text)
        self.assertIn(f"older than the recent merges: it tested commit {self.old[:7]} of 2026-11-11", text)

    def test_a_run_on_the_merge_names_its_task(self):
        text = self.notice(self.merge)
        self.assertIn('the failing commit includes: "Add skills" (#41, key SHEP-9)', text)
        self.assertNotIn("older than", text)

    def test_without_the_commits_here_github_compare_decides(self):
        self.store.loc["folder"] = os.path.join(self.dir, "elsewhere")
        self.answers["compare"] = {f"{self.merge}...{self.old}": "behind"}
        text = self.notice(self.old)
        self.assertNotIn("Add skills", text)
        self.assertIn(f"it tested commit {self.old[:7]} of 2026-11-11", text)
        self.answers["compare"] = {f"{self.merge}...{self.merge}": "identical"}
        self.assertIn('"Add skills" (#41, key SHEP-9)', self.notice(self.merge))

    def test_unanswered_names_no_task(self):
        self.store.loc["folder"] = os.path.join(self.dir, "elsewhere")
        text = self.notice(self.old)
        self.assertNotIn("Add skills", text)
        self.assertIn(f"couldn't say whether commit {self.old[:7]} includes 1 of the tasks", text)

    def test_a_tested_merge_behind_many_newer_ones_is_named(self):
        """The watch keeps 30 merges and the notice shows 10: every one is checked before the 10 are picked."""
        merged = [{"ref": "SHEP-9", "title": "Add skills", "pr": 41, "at": 1, "sha": self.merge}]
        for i in range(11):
            self.git("commit", "-q", "--allow-empty", "-m", f"later {i}", day="2026-11-29")
            merged.append({"ref": f"SHEP-{20 + i}", "title": f"Later {i}", "pr": 50 + i, "at": 2 + i, "sha": self.git("rev-parse", "HEAD")})
        text = self.notice(self.merge, merged)
        self.assertIn('the failing commit includes: "Add skills" (#41, key SHEP-9).', text)
        self.assertIn("11 more merged after that commit", text)
        self.assertNotIn("Later", text)

    def look(self, runs):
        """One main_check of main at the merge, its runs these: (its report, its watch)."""
        self.answers.update(history=self.git("rev-list", "main").split(), runs=runs)
        with open(os.path.join(self.dir, "answers.json"), "w") as f:
            json.dump(self.answers, f)
        w = {"repo": "o/r", "space": "sp1", "merged": [{"ref": "SHEP-9", "title": "Add skills", "pr": 41, "at": 1, "sha": self.merge}]}
        report = {}
        self.ghnews.main_check(self.store, "main", w, report)
        return report, w

    def run_(self, name, event, conclusion="success", n=7):
        return {"headSha": self.merge, "status": "completed", "conclusion": conclusion, "event": event, "databaseId": n,
                "url": f"https://github.com/o/r/actions/runs/{n}", "workflowName": name}

    def test_a_deploy_that_fails_after_the_check_passed_is_main_red(self):
        """dmalis/shepherdr#1171: a deploy started by the check's run (workflow_run), not by the push, fails on main."""
        report, w = self.look([self.run_("Check", "push"), self.run_("Deploy", "workflow_run", "failure", 8)])
        self.assertEqual(report["main_red"], [{"folder": self.repo, "branch": "main", "commit": self.merge}])
        self.assertIn("main went red after merges: Deploy (https://github.com/o/r/actions/runs/8)", w["notice"]["text"])
        self.assertNotIn("Check (", w["notice"]["text"])

    def test_a_repo_without_ci_hears_of_its_failed_deploy(self):
        report, w = self.look([self.run_("Deploy", "workflow_dispatch", "failure", 9)])
        self.assertIn("Deploy (https://github.com/o/r/actions/runs/9)", w["notice"]["text"])

    def later(self):
        """A newer commit on main after the merge: its sha."""
        self.git("commit", "-q", "--allow-empty", "-m", "later", day="2026-11-29")
        return self.git("rev-parse", "HEAD")

    def test_a_newer_commit_that_ran_only_the_check_never_hides_the_merges_failed_deploy(self):
        b = self.later()
        report, w = self.look([{**self.run_("Check", "push", n=12), "headSha": b}, self.run_("Check", "push"),
                               self.run_("Deploy", "workflow_run", "failure", 8)])
        self.assertEqual(report["main_red"], [{"folder": self.repo, "branch": "main", "commit": self.merge}])
        self.assertIn("Deploy (https://github.com/o/r/actions/runs/8)", w["notice"]["text"])

    def test_a_deploy_that_passed_on_a_newer_commit_answers_the_failed_one(self):
        b = self.later()
        report, w = self.look([{**self.run_("Check", "push", n=12), "headSha": b},
                               {**self.run_("Deploy", "workflow_run", n=13), "headSha": b},
                               self.run_("Check", "push"), self.run_("Deploy", "workflow_run", "failure", 8)])
        self.assertNotIn("main_red", report)
        self.assertEqual(w.get("green"), b)

    def test_a_failure_older_than_the_watched_merge_is_no_news(self):
        report, w = self.look([self.run_("Check", "push"),
                               {**self.run_("Nightly", "schedule", "failure", 14), "headSha": self.old}])
        self.assertNotIn("main_red", report)

    def test_a_pull_requests_run_on_a_branch_named_main_is_no_run_of_main(self):
        """A pull request from a fork's main, or a merge group's: its head only shares the branch's name."""
        report, w = self.look([self.run_("Check", "push"), self.run_("Check", "pull_request", "failure", 10),
                               self.run_("Check", "merge_group", "failure", 11)])
        self.assertNotIn("main_red", report)
        self.assertEqual(w.get("green"), self.merge)

    def test_a_shallow_clone_asks_github(self):
        """A shallow clone holds both commits but not the history between them: its "not included" is no answer."""
        self.git("commit", "-q", "--allow-empty", "-m", "after", day="2026-11-29")
        after = self.git("rev-parse", "HEAD")
        self.git("branch", "m", self.merge)
        shallow = os.path.join(self.dir, "shallow")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + self.repo, shallow], check=True, capture_output=True)
        subprocess.run(["git", "-C", shallow, "fetch", "-q", "--depth", "1", "origin", "m"], check=True, capture_output=True)
        self.store.loc["folder"] = shallow
        self.answers["compare"] = {f"{self.merge}...{after}": "ahead"}
        self.assertIn('"Add skills" (#41, key SHEP-9)', self.notice(after))


class CheckedOutBranchesStay(unittest.TestCase):
    """dmalis/shepherdr#1176: a main checkout was left with phantom modified files after "fetch updated the current
    branch head" (git pull's words). Shepherdr's own catch-up after a merge never moves a branch checked out in a
    checkout: it fast-forwards only one checked out nowhere. A real repo, its clone and a second worktree."""

    def setUp(self):
        sys.path.insert(0, BIN)
        import shepherdr_task.github as github
        self.github = github
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.g = lambda cwd, *a: subprocess.run(["git", "-C", cwd, "-c", "user.name=T", "-c", "user.email=t@example.com", *a],
                                                check=True, capture_output=True, text=True).stdout.strip()  # noqa: E731
        self.origin = os.path.join(self.tmp, "origin")
        os.makedirs(self.origin)
        self.g(self.origin, "init", "-q", "-b", "main")
        self.g(self.origin, "commit", "-q", "--allow-empty", "-m", "start")
        self.g(self.origin, "branch", "dev")
        self.g(self.origin, "branch", "rel")
        self.main = os.path.join(self.tmp, "app")
        self.g(self.tmp, "clone", "-q", self.origin, self.main)
        for b in ("dev", "rel"):
            self.g(self.main, "branch", b, f"origin/{b}")
        self.other = os.path.join(self.tmp, "app-dev")
        self.g(self.main, "worktree", "add", "-q", self.other, "dev")
        self.start = self.g(self.main, "rev-parse", "dev")
        for b in ("dev", "rel"):   # both move on GitHub
            self.g(self.origin, "checkout", "-q", b)
            self.g(self.origin, "commit", "-q", "--allow-empty", "-m", f"more on {b}")

        class S:
            loc = {"folder": self.main}
        self.s = S()

    def test_one_checked_out_in_another_checkout_stays_where_it_is(self):
        self.github.update_main(self.s, {"base": "dev"})
        self.assertEqual(self.g(self.main, "rev-parse", "dev"), self.start)
        self.assertEqual(self.g(self.other, "status", "--porcelain"), "")

    def test_one_checked_out_nowhere_catches_up(self):
        self.github.update_main(self.s, {"base": "rel"})
        self.assertEqual(self.g(self.main, "rev-parse", "rel"), self.g(self.origin, "rev-parse", "rel"))


class WorktreeRemovalStopsItsServers(unittest.TestCase):
    """#1127: a done task's dev server still running in its worktree kept writing there, so the removal left part of
    the folder behind (git's record gone) and the server ran on. Now it is stopped first, the folder is really gone,
    a leftover is removed on a later try, and one that won't go is noted with why. A real repo and real processes."""

    def setUp(self):
        sys.path.insert(0, BIN)
        import shepherdr_task.github as github
        self.github = github
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.main = os.path.join(self.tmp, "app")
        os.makedirs(self.main)
        g = lambda *a, cwd=self.main: subprocess.run(["git", "-C", cwd, "-c", "user.name=T", "-c", "user.email=t@example.com", *a],
                                                     check=True, capture_output=True)  # noqa: E731
        g("init", "-q", "-b", "main", cwd=self.main)
        # a dev server's output is ignored, as a project ignores it (dmalis/shepherdr#326: new files not ignored keep it)
        with open(os.path.join(self.main, ".gitignore"), "w") as f:
            f.write(".next/\n")
        g("add", ".gitignore")
        g("commit", "-q", "-m", "start")
        self.wt = os.path.join(self.tmp, "wts", "app", "task-1")
        g("worktree", "add", "-q", "-b", "task/1", self.wt)

        class S:
            loc = {"folder": self.main}
            dirty = False

            def key(self, t):
                return f"app#{t['id']}"
        self.s = S()
        self.task = {"id": 1, "worktree": self.wt, "branch": "task/1"}
        import shepherdr_task.leftovers as leftovers
        from unittest import mock
        self.leftovers = leftovers
        p = mock.patch.object(leftovers, "DIR", os.path.join(self.tmp, "leftovers"))
        p.start()
        self.addCleanup(p.stop)

    def server(self, ignore_term=False, task="app#1"):
        """A stand-in dev server: started in the worktree by task `task` (its tag; None: by someone else, the person in a
        terminal of their own), writing a file there every 20 ms."""
        code = ("import os,signal,time\n" + ("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" if ignore_term else "") +
                "os.makedirs('.next', exist_ok=True)\nprint(1, flush=True)\n"
                "while True:\n    open(os.path.join(os.getcwd(), '.next', 'dev.log'), 'a').write('x')\n    time.sleep(0.02)\n")
        env = {k: v for k, v in os.environ.items() if k != self.leftovers.TAG}
        p = subprocess.Popen([sys.executable, "-c", code], cwd=self.wt, stdout=subprocess.PIPE,
                             env={**env, **({self.leftovers.TAG: task} if task else {})})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        p.stdout.readline()
        return p

    @unittest.skipUnless(os.path.isdir("/proc/self"), "reads /proc")
    def test_a_running_server_is_stopped_and_the_folder_is_gone(self):
        p = self.server()
        self.assertIn(p.pid, [pid for pid, _ in self.github.procs_in(self.wt)])
        self.assertTrue(self.github.remove_worktree(self.s, self.task))
        self.assertFalse(os.path.exists(self.wt))
        self.assertIsNotNone(p.wait(timeout=5))
        self.assertEqual(self.task["worktree_stopped"], [f"{os.path.basename(sys.executable)[:15]} (pid {p.pid})"])
        self.assertNotIn("task/1", subprocess.run(["git", "-C", self.main, "branch"], capture_output=True, text=True).stdout)

    @unittest.skipUnless(os.path.isdir("/proc/self"), "reads /proc")
    def test_one_that_ignores_term_is_killed(self):
        from unittest import mock
        p = self.server(ignore_term=True)
        with mock.patch.object(self.github, "STOP_WAIT", 0.5):
            self.assertTrue(self.github.remove_worktree(self.s, self.task))
        self.assertEqual(p.wait(timeout=5), -9)
        self.assertFalse(os.path.exists(self.wt))

    @unittest.skipUnless(os.path.isdir("/proc/self"), "reads /proc")
    def test_what_it_didnt_start_keeps_running_and_keeps_the_folder(self):
        """dmalis/shepherdr#1176: a finished task's removal killed what ran in its worktree that it hadn't started (a
        local e2e stack, emulators) and took their logs. Left running, the folder and its logs kept, and said; once it
        ends, a later try removes the folder."""
        for task in (None, "app#2"):   # the person's own, another task's
            p = self.server(task=task)
            self.assertFalse(self.github.remove_worktree(self.s, self.task))
            self.assertIsNone(p.poll())
            self.assertTrue(os.path.isfile(os.path.join(self.wt, ".next", "dev.log")))
            self.assertEqual(self.task["worktree_left"]["running"], [f"{os.path.basename(sys.executable)[:15]} (pid {p.pid})"])
            self.assertTrue(self.task["worktree_left"]["not_its_own"])
            p.kill()
            p.wait()
        self.assertTrue(self.github.remove_worktree(self.s, self.task))
        self.assertFalse(os.path.exists(self.wt))
        self.assertNotIn("worktree_left", self.task)

    @unittest.skipUnless(os.path.isdir("/proc/self"), "reads /proc")
    def test_one_it_kept_for_the_person_keeps_running(self):
        p = self.server()
        self.leftovers.keep(pid=p.pid, why="the e2e stack the person tries", key="app#1")
        self.assertFalse(self.github.remove_worktree(self.s, self.task))
        self.assertIsNone(p.poll())
        self.assertTrue(os.path.isdir(self.wt))

    def test_a_leftover_folder_is_removed_on_a_later_try(self):
        """What the old removal left: git's record gone, files still there; git worktree remove can't take it."""
        subprocess.run(["git", "-C", self.main, "worktree", "remove", "--force", self.wt], check=True)
        os.makedirs(os.path.join(self.wt, ".next", "types"))
        open(os.path.join(self.wt, "next.config.js"), "w").close()
        self.assertTrue(self.github.removal_leftover(self.wt))
        self.assertTrue(self.github.remove_worktree(self.s, self.task))
        self.assertFalse(os.path.exists(self.wt))

    def test_a_new_file_not_committed_keeps_it(self):
        """dmalis/shepherdr#326: a Done task's cleanup kept tracked changes but force-removed new files (a notes file)."""
        notes = os.path.join(self.wt, "notes.md")
        with open(notes, "w") as f:
            f.write("only here\n")
        self.assertFalse(self.github.remove_worktree(self.s, self.task))
        self.assertTrue(os.path.isfile(notes))
        self.assertIn("task/1", subprocess.run(["git", "-C", self.main, "branch"], capture_output=True, text=True).stdout)
        os.remove(notes)
        self.assertTrue(self.github.remove_worktree(self.s, self.task))
        self.assertFalse(os.path.exists(self.wt))

    def test_a_new_file_the_repo_s_status_hides_keeps_it_too(self):
        """A4 review: status.showUntrackedFiles=no hid it from a plain git status."""
        subprocess.run(["git", "-C", self.main, "config", "status.showUntrackedFiles", "no"], check=True)
        notes = os.path.join(self.wt, "notes.md")
        with open(notes, "w") as f:
            f.write("only here\n")
        self.assertFalse(self.github.remove_worktree(self.s, self.task))
        self.assertTrue(os.path.isfile(notes))

    def test_a_folder_git_never_listed_is_not_ours(self):
        other = os.path.join(self.tmp, "wts", "app", "someone-elses")
        subprocess.run(["git", "init", "-q", other], check=True)
        self.task["worktree"] = other
        self.assertFalse(self.github.remove_worktree(self.s, self.task))
        self.assertTrue(os.path.isdir(other))

    def test_uncommitted_work_keeps_it(self):
        with open(os.path.join(self.wt, "tracked.txt"), "w") as f:
            f.write("x")
        subprocess.run(["git", "-C", self.wt, "add", "tracked.txt"], check=True)
        self.assertFalse(self.github.remove_worktree(self.s, self.task))
        self.assertTrue(os.path.isdir(self.wt))

    def test_one_that_wont_go_says_why(self):
        from unittest import mock
        with mock.patch.object(self.github.shutil, "rmtree", lambda *a, **k: None), \
                mock.patch.object(self.github, "procs_in", lambda folder, table=None: [(4242, "next-server")]), \
                mock.patch.object(self.github, "stop_in", lambda folder: []), \
                mock.patch.object(self.github, "git", lambda *a: (True, "", "")):
            self.assertFalse(self.github.remove_worktree(self.s, self.task))
        self.assertEqual(self.task["worktree_left"]["running"], ["next-server (pid 4242)"])
        self.assertTrue(self.task["worktree_removing"])

    def test_a_terminals_own_program_and_agents_are_never_stopped(self):
        wt = os.path.realpath(self.wt)
        table = [(10, 1, "herdr-core", "/", False), (11, 10, "bash", wt, False), (12, 11, "claude", wt, True),
                 (13, 12, "bash", wt, False), (14, 13, "next-server", os.path.join(wt, "apps"), False),
                 (15, 1, "node", "/elsewhere", False), (16, 1, "codex", wt, False)]
        self.assertEqual(self.github.procs_in(self.wt, table), [(13, "bash"), (14, "next-server")])

    def test_an_agent_inside_the_sandbox_keeps_its_sandbox_and_shell(self):
        """dmalis/shepherdr#1170: inside the execution boundary the person's shell that runs the agent is no child of
        herdr-core (the sandbox's two processes are between them). The removal at Done stopped it: its KILL ended the
        sandbox, which said exit 137, and herdr-core typed "exited (exit 137)" into the Assistant like a crash."""
        wt = os.path.realpath(self.wt)
        table = [(10, 1, "herdr-core", "/", False), (11, 10, "bwrap", wt, False), (12, 11, "bwrap", wt, False),
                 (13, 12, "zsh", wt, False), (14, 13, "claude", wt, True), (15, 14, "bash", wt, False),
                 (16, 15, "next-server", wt, False)]
        self.assertEqual(self.github.procs_in(self.wt, table), [(15, "bash"), (16, "next-server")])

    def test_a_shell_left_in_front_after_its_agent_exited_is_kept(self):
        """#1170: the agent exited and its shell is in front (SHEP-324): still the terminal's own program."""
        wt = os.path.realpath(self.wt)
        table = [(10, 1, "herdr-core", "/", False), (11, 10, "bwrap", wt, False), (12, 11, "bwrap", wt, False),
                 (13, 12, "zsh", wt, True), (14, 13, "next-server", wt, False)]
        self.assertEqual(self.github.procs_in(self.wt, table), [(14, "next-server")])

    def test_a_shell_the_sandbox_detached_from_its_terminal_is_kept_too(self):
        """#1170 review: with bwrap --new-session the shell has no terminal, so it is in no one's front; what runs
        right under a terminal's sandbox is still the terminal's own program."""
        wt = os.path.realpath(self.wt)
        table = [(10, 1, "herdr-core", "/", False), (11, 10, "bwrap", wt, False), (12, 11, "bwrap", wt, False),
                 (13, 12, "zsh", wt, False), (14, 13, "next-server", wt, False), (15, 14, "node", wt, False)]
        self.assertEqual(self.github.procs_in(self.wt, table), [(14, "next-server"), (15, "node")])

    def test_herdr_core_itself_is_never_stopped(self):
        """#1170 review: herdr-core started from the worktree's folder."""
        wt = os.path.realpath(self.wt)
        table = [(10, 1, "herdr-core", wt, False), (11, 10, "zsh", wt, True), (12, 1, "next-server", wt, False)]
        self.assertEqual(self.github.procs_in(self.wt, table), [(12, "next-server")])

    @unittest.skipUnless(os.path.isdir("/proc/self"), "reads /proc")
    def test_the_table_says_which_process_is_in_front_of_its_terminal(self):
        """#1170: a process with no terminal is never in front; the reader's own test run may be."""
        p = self.server()
        row = next(r for r in self.github._cwds() if r[0] == p.pid)
        self.assertEqual(row[3], os.path.realpath(self.wt))
        self.assertFalse(row[4])


class MergeableAfterAPush(PrLooks):
    """dmalis/shepherdr#97: right after ready's push GitHub works out whether the pull request merges: UNKNOWN, or for
    a moment still CONFLICTING (its answer for the commit before the rebase). A task handed in again, set to merge on its
    own, waits for it and merges, never sent to Fixing; a conflict git finds too still is. A real repo for the local
    check, a fake gh (ReadyAfterARebase's)."""
    gh_script, merges, check, branch_at = (ReadyAfterARebase.gh_script, ReadyAfterARebase.merges,
                                           staticmethod(ReadyAfterARebase.check), ReadyAfterARebase.branch_at)
    BUILD = ReadyAfterARebase.BUILD

    def setUp(self):
        super().setUp()
        self.told = []
        for mod, name, value in ((self.commands, "watch_main", lambda *a, **k: None),
                                 (self.commands, "update_main", lambda *a, **k: None),
                                 (self.commands, "drop_branch", lambda s, t: None),
                                 (self.commands, "finish", lambda s, t, even_if_busy=False, quiet=False: t.update(state="done")),
                                 (self.commands, "tell", lambda s, t, msg, args=None: (self.told.append(msg), ("t1", False))[1]),
                                 (self.tick, "finish", lambda s, t, even_if_busy=False, quiet=False: t.update(state="done")),
                                 (self.tick, "due_pass", lambda s, report: None)):
            p = unittest.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        with open(os.path.join(self.dir, "rules.json"), "w") as f:
            json.dump([{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": self.BUILD}]}}], f)
        self.repo = os.path.join(self.dir, "repo")
        self.run_git(self.dir, "init", "-q", "-b", "main", self.repo)
        for k, v in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.run_git(self.repo, "config", k, v)
        self.write("shared.txt", "one\n", "base")
        self.run_git(self.repo, "checkout", "-q", "-b", "b")
        self.store.loc["folder"] = self.repo

    def run_git(self, cwd, *args):
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def write(self, name, text, words):
        with open(os.path.join(self.repo, name), "w") as f:
            f.write(text)
        self.run_git(self.repo, "add", name)
        self.run_git(self.repo, "commit", "-q", "-m", words)
        return self.run_git(self.repo, "rev-parse", "HEAD")

    def rebased(self):
        """b's work, main moved on (another file), b rebased onto it: main is in b. Its tip."""
        self.write("mine.txt", "work\n", "work")
        self.run_git(self.repo, "checkout", "-q", "main")
        self.write("theirs.txt", "main moved\n", "main moved")
        self.run_git(self.repo, "checkout", "-q", "b")
        self.run_git(self.repo, "rebase", "-q", "main")
        return self.run_git(self.repo, "rev-parse", "HEAD")

    def conflicting(self):
        """b and main both changed shared.txt's one line: they really conflict. b's tip."""
        tip = self.write("shared.txt", "mine\n", "work")
        self.run_git(self.repo, "checkout", "-q", "main")
        self.write("shared.txt", "theirs\n", "main moved")
        self.run_git(self.repo, "checkout", "-q", "b")
        return tip

    def github_says(self, head, mergeable):
        checks = [self.check(self.BUILD)]
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump({"state": "OPEN", "mergeable": mergeable, "headRefOid": head, "reviewDecision": "",
                       "mergeStateStatus": "CLEAN" if mergeable == "MERGEABLE" else "DIRTY" if mergeable == "CONFLICTING"
                       else "UNKNOWN", "statusCheckRollup": checks}, f)
        with open(os.path.join(self.dir, "required.json"), "w") as f:
            json.dump({"data": {"repository": {"pullRequest": {"commits": {"nodes": [{"commit": {"statusCheckRollup": {
                "contexts": {"nodes": [{"__typename": "CheckRun", "name": self.BUILD, "isRequired": True}]}}}}]}}}}}, f)
        self.branch_at(head)

    def ready_again(self, tip):
        """Its ready after the rebase: pushed (tip), merge on its own; its pull request was handed in before."""
        t = {"id": 9, "title": "Login", "state": "running", "space": "sp1", "agents": [], "mode": "worktree",
             "worktree": self.repo, "branch": "b", "base": "main", "set": {"merge": "auto", "proof": "off"}, "head": tip,
             "pr": {"number": 41, "url": "https://github.com/o/r/pull/41", "repo": "o/r", "head_sha": "0" * 40, "head_at": 1}}
        self.store.data["tasks"] = [t]

        def pushed(s, t, repo, summary=None):
            t["pushed"] = {"sha": t["head"], "at": self.clock[0]}  # what github.pr_push() keeps
            return t["pr"]
        with unittest.mock.patch.object(self.commands, "github", lambda s: "o/r"), \
                unittest.mock.patch.object(self.commands, "pr_open", pushed):
            return t, self.commands.finalize(self.store, t)

    def tick_after(self, t, after):
        self.clock[0] += after
        t["pr"]["checked"] = 0
        report = {"attention": [], "done": []}
        self.tick.tick_turn(self.store, report)
        return report

    def assert_waits(self, t):
        self.assertEqual((t["state"], t.get("auto_merge"), self.merges(), self.told), ("ready", "auto", [], []))
        self.assertNotIn("merge_failed", t)
        self.assertNotIn("attention", t)

    def test_unknown_then_mergeable_at_the_same_head_merges_and_never_fixes(self):
        tip = self.rebased()
        self.github_says(tip, "UNKNOWN")
        t, msg = self.ready_again(tip)
        self.assertIn("Merging it waits: Waiting for GitHub's checks.", msg)
        self.assert_waits(t)
        self.tick_after(t, 10_000)
        self.assert_waits(t)
        self.github_says(tip, "MERGEABLE")
        report = self.tick_after(t, 10_000)
        self.assertEqual((self.merges(), t["state"], report["done"], self.told), ([tip], "done", [9], []))

    def test_conflicting_from_the_commit_before_waits_while_it_merges_cleanly_here(self):
        """The report: rebased cleanly (main is in its branch), pushed, and GitHub said CONFLICTING for a moment."""
        tip = self.rebased()
        self.github_says(tip, "CONFLICTING")
        t, msg = self.ready_again(tip)
        self.assertIn("Merging it waits: Waiting for GitHub's checks.", msg)
        self.assert_waits(t)
        self.tick_after(t, 10_000)
        self.assert_waits(t)
        self.github_says(tip, "MERGEABLE")
        report = self.tick_after(t, 10_000)
        self.assertEqual((self.merges(), t["state"], report["done"], self.told), ([tip], "done", [9], []))

    def test_a_real_conflict_still_goes_back_to_fixing(self):
        tip = self.conflicting()
        self.github_says(tip, "CONFLICTING")
        t, msg = self.ready_again(tip)
        self.assertIn("merging it failed: It conflicts with the base branch.", msg)
        self.assertEqual((t["state"], self.merges()), ("running", []))
        self.assertIn("It conflicts", t["merge_failed"])

    def test_the_tick_checks_here_without_fetching(self):
        """Its look keeps the task list held (a fetch lets it go, and its pull request record would go stale): the base
        checked against is the one already here (review round 1)."""
        import shepherdr_task.github as github
        real, asked = github.base_tip_ref, []
        self.patch_base = unittest.mock.patch.object(github, "base_tip_ref",
                                                     lambda s, t, fetch=False: (asked.append(fetch), real(s, t))[1])
        self.patch_base.start()
        self.addCleanup(self.patch_base.stop)
        tip = self.rebased()
        self.github_says(tip, "CONFLICTING")
        t, _ = self.ready_again(tip)
        self.tick_after(t, 10_000)
        self.assert_waits(t)
        self.assertTrue(asked)
        self.assertNotIn(True, asked)

    def test_a_conflict_github_keeps_saying_past_the_wait_is_one(self):
        tip = self.rebased()
        self.github_says(tip, "CONFLICTING")
        t, _ = self.ready_again(tip)
        self.assert_waits(t)
        self.tick_after(t, 3 * 60_000)
        self.assertEqual(self.merges(), [])
        self.assertTrue(t.get("merge_failed") or t.get("attention"), t)


class GitHubLimit(PrLooks):
    """dmalis/shepherdr#201: GitHub's hourly request limit is the account's, shared by every task. One batched read per
    repo per pass, whatever the number of pull requests; reads back off while checks run and while little budget is
    left; once GitHub refuses for the limit nothing more goes out until its reset, and a merge refused for it waits,
    says when it merges, and merges by itself after the reset."""

    RUNNING = {"name": "check", "status": "IN_PROGRESS", "conclusion": ""}
    PASSED = {"name": "check", "status": "COMPLETED", "conclusion": "SUCCESS"}
    LIMIT_ERR = "HTTP 403: API rate limit exceeded for user ID 1. (https://api.github.com/repos/o/r)"

    def gh_script(self):
        # "limited" holds "core" (REST refused) or "all" (GraphQL too); rate_limit always answers (it never counts)
        return ("#!/usr/bin/env python3\nimport json, os, re, sys\n"
                f"d = {self.dir!r}\n"
                "a = sys.argv[1:]\n"
                "open(os.path.join(d, 'gh.log'), 'a').write(json.dumps(a) + '\\n')\n"
                "lim = open(os.path.join(d, 'limited')).read() if os.path.exists(os.path.join(d, 'limited')) else ''\n"
                "rest = not (a[:1] in (['pr'], ['repo']) or a[:2] == ['api', 'graphql'])\n"
                "if a[:2] == ['api', 'rate_limit']:\n"
                "    print(open(os.path.join(d, 'rate.json')).read()); sys.exit(0)\n"
                "if lim == 'all' or (lim == 'core' and rest):\n"
                f"    sys.stderr.write({self.LIMIT_ERR!r} + '\\n'); sys.exit(1)\n"
                "def view():\n"
                "    v = json.load(open(os.path.join(d, 'view.json')))\n"
                "    if os.path.exists(os.path.join(d, 'merged')):\n"
                "        v['state'] = 'MERGED'\n"
                "    return v\n"
                "if a[:2] == ['pr', 'view']:\n"
                "    print(json.dumps(view()))\n"
                "elif a[:2] == ['pr', 'merge']:\n"
                "    open(os.path.join(d, 'merged'), 'w').write(a[2])\n"
                "elif a[:2] == ['api', 'graphql']:\n"
                "    q = next(x for x in a if x.startswith('query='))\n"
                "    repo = {'squashMergeAllowed': True}\n"
                "    for n in re.findall(r'p_(\\d+): pullRequest', q):\n"
                "        v = view()\n"
                "        rows = [{'__typename': 'CheckRun', 'isRequired': False, **c} for c in v.pop('statusCheckRollup')]\n"
                "        repo['p_' + n] = {**v, 'commits': {'nodes': [{'commit': {'statusCheckRollup': {'contexts': {'nodes': rows}},\n"
                "                         'checkSuites': {'nodes': []}}}]}}\n"
                "    print(json.dumps({'data': {'repository': repo, 'rateLimit': {'limit': 5000, 'remaining': 4000,\n"
                "                                                                  'resetAt': '2030-01-01T00:00:00Z'}}}))\n"
                "elif a[:1] == ['api']:\n"
                "    print('[]')\n")

    def setUp(self):
        super().setUp()
        from unittest import mock
        import shepherdr_task.ghbatch as ghbatch
        import shepherdr_task.ghbudget as ghbudget
        self.ghbatch, self.ghbudget = ghbatch, ghbudget
        for mod in (ghbatch, ghbudget):
            p = mock.patch.object(mod, "now", lambda: self.clock[0])
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(ghbatch._METHODS, clear=True)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(ghbudget, "_MET", [0])  # a signed-out answer met is this process's: none from another test
        p.start()
        self.addCleanup(p.stop)
        self.rate(core=5000, graphql=5000)

    def rate(self, core, graphql, reset=None, limits=(5000, 5000)):
        reset = reset or (self.clock[0] + 30 * 60000)
        with open(os.path.join(self.dir, "rate.json"), "w") as f:
            json.dump({"resources": {"core": {"limit": limits[0], "remaining": core, "reset": reset // 1000},
                                     "graphql": {"limit": limits[1], "remaining": graphql, "reset": reset // 1000}}}, f)
        return reset // 1000 * 1000

    def limit(self, which):
        p = os.path.join(self.dir, "limited")
        if which:
            with open(p, "w") as f:
                f.write(which)
        elif os.path.exists(p):
            os.remove(p)

    def read_rate(self):
        with open(os.path.join(self.dir, "rate.json")) as f:
            return json.load(f)["resources"]

    def calls(self, free=False):
        """gh's calls so far; rate_limit (which never counts) only with free."""
        if not os.path.exists(self.gh_log):
            return []
        with open(self.gh_log) as f:
            return [a for a in map(json.loads, f) if free or a[:2] != ["api", "rate_limit"]]

    def tasks(self, n, **more):
        self.store.data["tasks"] = [
            {"id": i, "title": f"Task {i}", "state": "ready", "space": "sp1", "agents": [], "mode": "worktree",
             "worktree": self.dir, "branch": f"b{i}", "ready_at": self.clock[0], **more,
             "pr": {"number": 100 + i, "url": f"https://github.com/o/r/pull/{100 + i}", "repo": "o/r", "checked": 0}}
            for i in range(1, n + 1)]
        for t in self.store.data["tasks"]:
            t.setdefault("set", {}).setdefault("proof", "off")  # SD-576: not about Proof (on, none yet: it holds)
        return self.store.data["tasks"]

    def iso(self, ago):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((self.clock[0] - ago) // 1000))

    def github_says(self, mergeable="MERGEABLE", checks=()):
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump({"state": "OPEN", "mergeable": mergeable, "headRefOid": "abc", "mergeCommit": None, "reviewDecision": "",
                       "mergeStateStatus": "CLEAN", "updatedAt": self.iso(10 * 60000), "statusCheckRollup": list(checks)}, f)

    def changed(self, ago):
        """GitHub's updatedAt for the pull request, `ago` ms before now (a review or comment came then)."""
        with open(os.path.join(self.dir, "view.json")) as f:
            v = json.load(f)
        v["updatedAt"] = self.iso(ago)
        with open(os.path.join(self.dir, "view.json"), "w") as f:
            json.dump(v, f)
        return v["updatedAt"]

    def a_pass(self, after=15000):
        """One pass of the tick over the list: its batched read, then each task's look (facts)."""
        self.clock[0] += after
        found = self.tick.prefetch(self.store)
        with self.tick.answered(found):
            for t in self.store.data["tasks"]:
                self.tick.facts(self.store, t, {"attention": [], "done": []})
        return found

    def test_fifteen_pull_requests_are_one_call_per_pass(self):
        tasks = self.tasks(15)
        self.github_says(checks=[self.RUNNING])
        found = self.a_pass()
        self.assertEqual(len([k for k in found if k[0] == "view"]), 15)
        graphql = [a for a in self.calls() if a[:2] == ["api", "graphql"]]
        self.assertEqual(len(graphql), 1)
        self.assertEqual(len(re.findall(r"p_\d+: pullRequest", " ".join(graphql[0]))), 15)
        # nothing else per pull request: no gh pr view, no runs, no required checks; only each new ready's comments
        self.assertEqual([a for a in self.calls() if a[:2] == ["pr", "view"] or "runs?" in " ".join(a)], [])
        self.assertTrue(all(t["pr"]["checked"] == self.clock[0] for t in tasks))
        self.assertEqual([t["pr"].get("checks") for t in tasks], ["running"] * 15)
        # read again only once one is due, and then all of them in one call again
        before = len(self.calls())
        self.a_pass(after=15000)
        self.assertEqual(len(self.calls()), before)
        self.a_pass(after=60000)
        self.assertEqual(len([a for a in self.calls()[before:] if a[:2] == ["api", "graphql"]]), 1)
        self.assertEqual([a for a in self.calls()[before:] if a[:2] != ["api", "graphql"]], [])  # comments: unchanged

    def test_comments_are_read_only_when_the_pull_request_changed(self):
        t = self.tasks(1)[0]
        self.github_says(checks=[self.PASSED])
        self.a_pass()
        lists = lambda: [a for a in self.calls() if a[:1] == ["api"] and "comments" in " ".join(a)]
        self.assertEqual(len(lists()), 2)  # its first read since ready: reviews, review comments, comments
        self.a_pass(after=self.ghnews.PR_NEWS_EVERY)
        self.assertEqual(len(lists()), 2)
        came = self.changed(-self.ghnews.PR_NEWS_EVERY + 5 * 60000)  # a comment came, minutes before the next read
        self.a_pass(after=self.ghnews.PR_NEWS_EVERY)
        self.assertEqual(len(lists()), 4)
        self.assertEqual(t["pr"]["watch"]["updated"], came)

    def test_a_change_seconds_old_is_read_again_in_case_github_s_lists_lag(self):
        # review: updatedAt can move before the review shows in GitHub's REST lists; a fresh one isn't kept as read
        t = self.tasks(1)[0]
        self.github_says(checks=[self.PASSED])
        self.a_pass()
        lists = lambda: [a for a in self.calls() if a[:1] == ["api"] and "comments" in " ".join(a)]
        self.changed(-self.ghnews.PR_NEWS_EVERY + 10000)  # 10 s before the next read
        self.a_pass(after=self.ghnews.PR_NEWS_EVERY)
        self.assertEqual(len(lists()), 4)
        self.assertNotIn("updated", t["pr"]["watch"])
        self.a_pass(after=self.ghnews.PR_NEWS_EVERY)  # read once more, then kept
        self.assertEqual(len(lists()), 6)
        self.a_pass(after=self.ghnews.PR_NEWS_EVERY)
        self.assertEqual(len(lists()), 6)

    def test_a_new_hand_in_never_pulls_in_pull_requests_still_backing_off(self):
        old = self.tasks(1)[0]
        self.github_says(checks=[self.RUNNING])
        self.a_pass()
        checked = old["pr"]["checked"]
        new = {**json.loads(json.dumps(old)), "id": 2, "branch": "b2", "ready_at": self.clock[0]}
        new["pr"] = {"number": 102, "url": "https://github.com/o/r/pull/102", "repo": "o/r", "checked": 0}
        self.store.data["tasks"].append(new)
        before = len(self.calls())
        self.a_pass(after=15000)
        graphql = [a for a in self.calls()[before:] if a[:2] == ["api", "graphql"]]
        self.assertEqual(len(graphql), 1)
        self.assertEqual(re.findall(r"p_(\d+): pullRequest", " ".join(graphql[0])), ["102"])
        self.assertEqual(old["pr"]["checked"], checked)

    def test_a_secondary_limit_holds_every_call_a_minute_whatever_the_budget_says(self):
        err = "gh: You have exceeded a secondary rate limit. Please wait a few minutes before you try again. (HTTP 403)"
        self.assertTrue(self.ghbudget.secondary(err))
        self.assertFalse(self.ghbudget.secondary(self.LIMIT_ERR))
        self.ghbudget.refused(["pr", "view"], err)
        self.assertEqual(self.calls(free=True), [])  # nothing asked, rate_limit included
        until = self.clock[0] + self.ghbudget.SECONDARY_WAIT
        self.assertEqual((self.ghbudget.held(["api", "repos/o/r"]), self.ghbudget.held(["pr", "merge"])), (until, until))
        self.clock[0] += 5000
        self.ghbudget.keep(self.read_rate())  # a read showing plenty left
        self.assertEqual(self.ghbudget.held(["pr", "view"]), until)
        self.clock[0] = until + 1
        self.assertIsNone(self.ghbudget.held(["pr", "view"]))

    def test_accept_never_merges_here_when_github_couldnt_say_there_is_no_pull_request(self):
        # review: a held lookup gave the same None as "none", and Accept merged locally past an open pull request
        t = self.tasks(1)[0]
        t.pop("pr")
        self.rate(core=5000, graphql=0)
        self.limit("all")
        self.ghbudget.refused(["pr", "list"], self.LIMIT_ERR)
        self.store.data["github"] = {"repo": "o/r", "at": self.clock[0]}
        with self.assertRaises(self.commands.Fail) as e:
            self.commands.own_open_pr(self.store, t)
        self.assertIn("nothing merged", str(e.exception))
        self.assertNotIn("pr", t)

    def test_a_known_repo_stays_known_through_the_limit(self):
        self.store.data["github"] = {"repo": "o/r", "at": self.clock[0] - 2 * 3600000}  # an hour old: asked again
        self.rate(core=5000, graphql=0)
        self.limit("all")
        self.ghbudget.refused(["repo", "view"], self.LIMIT_ERR)
        from unittest import mock
        with mock.patch.object(self.tick.github_mod.shutil, "which", lambda x: x):
            self.assertEqual(self.tick.github_mod.github(self.store), "o/r")

    def test_ready_with_its_pull_request_open_waits_out_the_limit_quietly(self):
        # review: a held look at its open pull request set attention, and the tick then never merged it
        t = self.tasks(1, state="running")[0]
        t.setdefault("set", {})["proof"] = "off"  # dmalis/shepherdr#215: no proof would hold its merge for the person
        self.store.data["github"] = {"repo": "o/r", "at": self.clock[0]}
        held = self.ghbudget.held_err(self.clock[0] + 600000)
        from unittest import mock
        with mock.patch.object(self.commands, "pr_open", side_effect=self.commands.Fail(f"Couldn't open a pull request: {held}")), \
                mock.patch.object(self.commands, "github", lambda s: "o/r"), \
                mock.patch.object(self.commands, "merge_policy", lambda s, t: "checks"):
            msg = self.commands.finalize(self.store, t)
        self.assertNotIn(self.commands.READY_BUT, msg)
        self.assertEqual((t["state"], t.get("attention"), t.get("auto_merge")), ("ready", None, "checks"))

    def test_checks_that_run_are_read_no_faster_than_a_minute_and_slower_later(self):
        t = self.tasks(1)[0]
        self.github_says(checks=[self.RUNNING])
        self.assertEqual(self.tick.wait_every(t), 60000)
        self.a_pass()
        self.assertEqual(t["pr"]["wait"], self.tick.github_mod.CHECKS_RUNNING)
        before = len(self.calls())
        self.a_pass(after=45000)
        self.assertEqual(len(self.calls()), before)  # 45 s later: not yet
        self.a_pass(after=15000)
        self.assertEqual(len(self.calls()), before + 1)
        self.clock[0] = t["ready_at"] + 12 * 60000
        self.assertEqual(self.tick.wait_every(t), self.tick.PR_WAIT_MAX)  # waited long: every 3 minutes
        self.clock[0] = t["ready_at"] + 8 * 60000
        self.assertEqual(self.tick.wait_every(t), 2 * 60000)

    def test_little_budget_left_slows_every_read(self):
        reset = self.rate(core=1000, graphql=5000)
        self.ghbudget.keep(self.read_rate())
        self.assertEqual(self.ghbudget.slow(), 2)  # under a quarter left
        self.rate(core=300, graphql=5000, reset=reset)
        self.ghbudget.keep(self.read_rate())
        self.assertEqual((self.ghbudget.slow(), self.ghbudget.every(60000)), (4, 240000))
        self.clock[0] = reset + 1  # the hour reset
        self.assertEqual(self.ghbudget.slow(), 1)

    def test_the_budget_is_read_from_rate_limit_every_few_minutes_only(self):
        self.tasks(1)
        self.github_says(checks=[self.RUNNING])
        rl = lambda: sum(1 for a in self.calls(free=True) if a[:2] == ["api", "rate_limit"])
        self.a_pass()
        self.assertEqual(rl(), 1)
        self.a_pass(after=60000)
        self.assertEqual(rl(), 1)
        self.a_pass(after=self.ghbudget.LOOK_EVERY)
        self.assertEqual(rl(), 2)

    def test_a_merge_refused_for_the_limit_waits_and_says_when(self):
        t = self.tasks(1, auto_merge="auto")[0]
        self.github_says(checks=[self.PASSED])
        reset = self.rate(core=0, graphql=0)
        self.limit("all")
        err = self.commands.merge_now(self.store, t)
        words = f"GitHub's request limit: merging at {self.ghbudget.clock(reset)}"
        self.assertEqual(err, words)
        self.assertTrue(self.commands.merge_waits(err))  # never "merging it failed": ready keeps it Ready
        self.assertEqual((t["state"], t.get("merge_failed"), t.get("attention")), ("ready", None, None))
        self.assertEqual(t["pr"]["wait"], words)
        self.assertEqual(self.agents.ready_wait(t, self.live), words)  # its card says when it merges
        # nothing more goes to GitHub until the reset
        before = len(self.calls())
        self.assertEqual(self.commands.merge_now(self.store, t), words)
        self.a_pass(after=60000)
        self.assertEqual(len(self.calls()), before)

    # dmalis/shepherdr#1166: GitHub's answer for a gh signed out where it ran (a task's sandbox on macOS, no keychain)
    SIGNED_OUT = (60, 0)  # rate_limit's limits for a caller GitHub doesn't know: core 60, no GraphQL

    def test_a_signed_out_answer_never_holds_the_machine(self):
        self.github_says()
        self.rate(core=0, graphql=0, limits=self.SIGNED_OUT)
        self.limit("all")
        ok, _, err = self.tick.github_mod.gh("pr", "view", "101", "--repo", "o/r")
        self.assertFalse(ok)
        # said as a sign-in problem with its fix, never a request-limit wait
        self.assertFalse(self.ghbudget.limited(err), err)
        for words in ("isn't signed in", "keychain", "gh auth login --insecure-storage", "GH_TOKEN"):
            self.assertIn(words, err)
        # nothing kept: every other call on the machine still goes out
        for args in (["pr", "merge"], ["api", "repos/o/r"]):
            self.assertIsNone(self.ghbudget.held(args), args)
        self.assertIsNone(self.ghbudget.reset_at())
        self.assertEqual(self.ghbudget.slow(), 1)
        budget = self.ghbudget.read()
        self.assertFalse(any((budget.get(r) or {}).get("until") for r in ("core", "graphql")), budget)
        # and the signed-in calls that follow go to GitHub
        self.limit(None)
        self.assertTrue(self.tick.github_mod.gh("pr", "view", "101", "--repo", "o/r")[0])

    def test_a_signed_out_rest_refusal_is_known_by_its_own_words(self):
        err = ("HTTP 403: API rate limit exceeded for 203.0.113.9. (But here's the good news: Authenticated requests "
               "get a higher rate limit. Check out the documentation for more details.)")
        self.assertTrue(self.ghbudget.limited(err))
        said = self.ghbudget.refused(["api", "repos/o/r"], err)
        self.assertEqual(said, self.ghbudget.SIGNED_OUT)
        self.assertIsNone(self.ghbudget.held(["api", "repos/o/r"]))

    def test_a_signed_out_rate_limit_read_is_never_kept(self):
        self.rate(core=0, graphql=0, limits=self.SIGNED_OUT)
        self.ghbudget.keep(self.read_rate())
        self.ghbudget.look()
        self.assertIsNone(self.ghbudget.held(["pr", "view"]))
        self.assertEqual(self.ghbudget.slow(), 1)
        self.assertNotIn("limit", self.ghbudget.read().get("core") or {})

    def test_a_signed_out_merge_tells_its_cause_and_fix_and_never_waits_for_the_limit(self):
        t = self.tasks(1, auto_merge="auto")[0]
        self.github_says(checks=[self.PASSED])
        self.rate(core=0, graphql=0, limits=self.SIGNED_OUT)
        self.limit("all")
        err = self.commands.merge_now(self.store, t)
        self.assertNotIn(self.ghbudget.LIMIT, err)
        self.assertIn("gh auth login --insecure-storage", err)
        self.assertIn("GH_TOKEN", err)
        self.assertNotIn("wait", t["pr"])
        self.assertIsNone(self.ghbudget.held(["pr", "merge"]))  # a signed-in gh's merge goes out at once

    def test_a_hand_in_whose_gh_is_signed_out_says_its_cause_and_fix(self):
        t = self.tasks(1, state="running")[0]
        t.pop("pr")
        t.setdefault("set", {})["proof"] = "off"
        self.rate(core=0, graphql=0, limits=self.SIGNED_OUT)
        self.limit("all")
        ok, _, err = self.tick.github_mod.gh("pr", "create", "--repo", "o/r", "--head", "b1", "--base", "main")
        self.assertFalse(ok)
        from unittest import mock
        with mock.patch.object(self.commands, "pr_open", side_effect=self.commands.Fail(f"Couldn't open a pull request: {err}")), \
                mock.patch.object(self.commands, "github", lambda s: "o/r"), \
                mock.patch.object(self.commands, "merge_policy", lambda s, t: "checks"):
            msg = self.commands.finalize(self.store, t)
        # its agent hears it and its card shows it, as a problem to tell the person, never a wait for the limit
        self.assertIn(self.commands.READY_BUT, msg)
        self.assertIn("Tell the person.", msg)
        for said in (msg, t.get("attention") or ""):
            self.assertIn("gh auth login --insecure-storage", said)
            self.assertNotIn(self.ghbudget.LIMIT, said)

    def test_a_signed_out_ready_never_takes_the_repo_for_one_without_github(self):
        # review: the sign-in words hold "gh auth login", gh's own "never signed in", and the repo was kept as not on
        # GitHub: its ready then asked for a merge here, past GitHub
        t = self.tasks(1, state="running")[0]
        t.pop("pr")
        t.setdefault("set", {})["proof"] = "off"
        self.rate(core=0, graphql=0, limits=self.SIGNED_OUT)
        self.limit("all")
        github = self.tick.github_mod
        from unittest import mock
        with mock.patch.object(github.shutil, "which", lambda x: x), \
                mock.patch.object(github, "pushed_repo", lambda folder: "o/r"), \
                mock.patch.object(github, "on_github", lambda folder: True), \
                mock.patch.object(self.commands, "merge_policy", lambda s, t: "checks"):
            self.store.loc.update(kind="repo", folder=self.dir)
            msg = self.commands.finalize(self.store, t)
        self.assertNotIn("repo", self.store.data.get("github") or {})  # never kept as "not on GitHub"
        self.assertIn(self.commands.READY_BUT, msg)
        for said in (msg, t.get("attention") or ""):
            self.assertIn("gh auth login --insecure-storage", said)
            self.assertNotIn(self.ghbudget.LIMIT, said)
        self.assertNotIn("merges here", msg)

    def test_a_signed_in_answer_with_nothing_left_still_holds(self):
        reset = self.rate(core=5000, graphql=0)
        self.limit("all")
        ok, _, err = self.tick.github_mod.gh("pr", "view", "101", "--repo", "o/r")
        self.assertFalse(ok)
        self.assertTrue(self.ghbudget.limited(err), err)
        self.assertEqual(self.ghbudget.held(["pr", "merge"]), reset)
        self.assertIsNone(self.ghbudget.held(["api", "repos/o/r"]))  # REST still has its budget

    def test_it_merges_by_itself_after_the_reset_with_no_agent_run(self):
        t = self.tasks(1, auto_merge="auto")[0]
        self.github_says(checks=[self.PASSED])
        reset = self.rate(core=0, graphql=0)
        self.limit("all")
        self.commands.merge_now(self.store, t)
        self.limit(None)
        self.rate(core=5000, graphql=5000, reset=reset + 3600000)
        self.clock[0] = reset + 1000
        from unittest import mock
        told = mock.Mock()
        with mock.patch.object(self.commands, "tell", told), mock.patch.object(self.commands, "finish") as finish, \
                mock.patch.object(self.commands, "update_main"), mock.patch.object(self.commands, "drop_branch"), \
                mock.patch.object(self.commands, "watch_main"), mock.patch.object(self.tick, "after_merge"), \
                mock.patch.object(self.tick, "expected_checks", lambda s, t, sha: "yes"):
            report = {"started": [], "done": [], "attention": [], "fired": []}
            self.tick.tick_store(self.store, report)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "merged")))
        self.assertTrue(t["merged"])
        finish.assert_called_once()
        self.assertEqual((report["done"], report.get("merge_failed")), ([t["id"]], None))
        told.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_with_rest_out_a_merge_still_goes_through_graphql(self):
        # the reports: ready's merge read the repo's merge methods from REST, refused for its limit
        t = self.tasks(1, auto_merge="auto")[0]
        self.github_says(checks=[self.PASSED])
        self.rate(core=0, graphql=4000)
        self.limit("core")
        from unittest import mock
        with mock.patch.object(self.commands, "finish"), mock.patch.object(self.commands, "update_main"), \
                mock.patch.object(self.commands, "drop_branch"), mock.patch.object(self.commands, "watch_main"):
            self.assertIsNone(self.commands.merge_now(self.store, t))
        self.assertTrue(t["merged"])
        self.assertNotIn(["api", "repos/o/r"], self.calls())

    def test_a_task_in_a_github_repo_is_told_not_to_watch_github_itself(self):
        t = {"id": 1, "mode": "worktree"}
        self.store.data["github"] = {"repo": "o/r", "at": self.clock[0]}
        line = self.ghbudget.brief_line(self.store, t)
        self.assertIn("don't watch GitHub runs or checks", line)
        self.assertIn("--interval 60", line)
        self.store.data.pop("github")
        from unittest import mock
        with mock.patch.object(self.tick.github_mod, "on_github", lambda folder: False):
            self.assertIsNone(self.ghbudget.brief_line(self.store, t))  # not on GitHub: nothing said
        self.assertIsNone(self.ghbudget.brief_line(self.store, {"id": 2, "mode": "folder"}))
        # the seam: the brief and a takeover's brief both carry it (launch.py, not templates/worker.md)
        with open(os.path.join(BIN, "shepherdr_task", "launch.py")) as f:
            self.assertEqual(f.read().count("brief_line(s, task)"), 2)

    def test_rate_limit_answers_are_told_apart(self):
        for err in (self.LIMIT_ERR, "GraphQL: API rate limit already exceeded for user ID 1.",
                    "HTTP 403: You have exceeded a secondary rate limit.", "HTTP 429: Too Many Requests"):
            self.assertTrue(self.ghbudget.limited(err), err)
        for err in ("HTTP 403: Resource not accessible by integration", "HTTP 405: Pull Request is not mergeable", ""):
            self.assertFalse(self.ghbudget.limited(err), err)
        self.assertFalse(self.tick.github_mod.denied(self.LIMIT_ERR))  # never "can't read checks here"
        self.assertEqual(self.ghbudget.resource(["pr", "view", "1"]), "graphql")
        self.assertEqual(self.ghbudget.resource(["api", "repos/o/r"]), "core")


class StartAfterReady(unittest.TestCase):
    """dmalis/shepherdr#54: nothing to merge, closed at ready under Right away or When all checks pass, by the real
    cmd_ready on a real worktree with no commits beyond its base (MergedOnlyWithOwnWork's), frees what waits for it.
    Its list is in memory, so its saves run the real start_after.saved() hook as Store.save() does (StartAfter pins
    that call)."""
    git, commit, github, ready_said = MergedOnlyWithOwnWork.git, MergedOnlyWithOwnWork.commit, MergedOnlyWithOwnWork.github, \
        MergedOnlyWithOwnWork.ready_said

    def setUp(self):
        from unittest import mock
        MergedOnlyWithOwnWork.setUp(self)
        import shepherdr_task.analytics as analytics
        import shepherdr_task.queues as queues
        import shepherdr_task.start_after as start_after
        self.queues, self.wake_file = queues, os.path.join(self.root, ".queue-wake")
        p = mock.patch.object(start_after, "WAKE", self.wake_file)
        p.start()
        self.addCleanup(p.stop)
        self.store.data["tasks"].append({"id": 2, "title": "After it", "state": "queued", "after": [1], "queued_at": 1,
                                         "queue": {"space": "sp1", "parent": None, "added": True}})

        class Saved(type(self.store)):
            def __enter__(s):
                s.before = analytics.snapshot(s.data["tasks"])
                return s

            def __exit__(s, *a):
                start_after.saved(s, s.before)
                return False
        self.store.__class__ = Saved

    def test_nothing_to_merge_closed_at_ready_frees_it(self):
        for policy in ("auto", "checks"):
            with self.subTest(policy=policy):
                self.task.update(state="running")
                for k in ("closed_alone", "finished_quiet", "waits_why", "nothing_to_merge"):
                    self.task.pop(k, None)
                if os.path.exists(self.wake_file):
                    os.remove(self.wake_file)
                self.github([])
                self.assertEqual(self.queues.waiting_for(self.store, self.store.data["tasks"][1]), [1])
                self.assertEqual(self.ready_said(summary="Already fixed upstream.", policy=policy), "done")
                self.assertTrue(self.task["nothing_to_merge"])
                self.assertEqual(self.task["closed_alone"], policy)
                self.assertTrue(os.path.exists(self.wake_file))  # the scheduler's next round, now
                self.assertEqual(self.queues.waiting_for(self.store, self.store.data["tasks"][1]), [])

    def test_ready_that_waits_for_accept_never_wakes_it(self):
        self.github([])
        self.assertEqual(self.ready_said(policy="ask"), "ready")
        self.assertFalse(os.path.exists(self.wake_file))


class WorkersNeverStallProof(unittest.TestCase):
    """dmalis/shepherdr#215: Proof on and no proof found, a merge on its own waits for the person: ready opens the pull
    request and its card says why; its second ready with --proof merges it as Merge says. ReadyAfterARebase's fake
    GitHub (its required check green on the commit pushed)."""

    OLD, NEW, BUILD = ReadyAfterARebase.OLD, ReadyAfterARebase.NEW, ReadyAfterARebase.BUILD
    gh_script, github_says, branch_at, tick_after = (ReadyAfterARebase.gh_script, ReadyAfterARebase.github_says,
                                                      ReadyAfterARebase.branch_at,
                                                      ReadyAfterARebase.tick_after)
    check = staticmethod(ReadyAfterARebase.check)

    def merges(self):
        """The commits each gh pr merge was pinned to; none before gh was asked anything."""
        return ReadyAfterARebase.merges(self) if os.path.exists(self.gh_log) else []

    def setUp(self):
        PrLooks.setUp(self)
        self.told = []
        for mod, name, value in ((self.commands, "watch_main", lambda *a, **k: None),
                                 (self.commands, "update_main", lambda *a, **k: None),
                                 (self.commands, "drop_branch", lambda s, t: None),
                                 (self.commands, "finish", lambda s, t, even_if_busy=False, quiet=False: t.update(state="done")),
                                 (self.commands, "tell", lambda s, t, msg, args=None: (self.told.append(msg), ("t1", False))[1]),
                                 (self.tick, "finish", lambda s, t, even_if_busy=False, quiet=False: t.update(state="done")),
                                 (self.tick, "due_pass", lambda s, report: None)):
            p = unittest.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        with open(os.path.join(self.dir, "rules.json"), "w") as f:
            json.dump([{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": self.BUILD}]}}], f)
        self.github_says(self.NEW, [self.check(self.BUILD)])
        self.branch_at(self.NEW)

    def ready(self, merge="auto", proof="on", t=None, **more):
        """finalize() as ready calls it: its pull request open at NEW, the task's Merge and Proof as given."""
        t = t or {"id": 9, "title": "Login", "state": "running", "space": "sp1", "agents": [], "mode": "worktree",
                  "worktree": self.dir, "branch": "b", "base": "main", "set": {"merge": merge, "proof": proof}, "head": self.NEW,
                  "pr": {"number": 41, "url": "https://github.com/o/r/pull/41", "repo": "o/r"}, **more}
        self.store.data["tasks"] = [t]

        def pushed(s, t, repo, summary=None):
            t["pushed"] = {"sha": t["head"], "at": self.clock[0]}
            return t["pr"]
        with unittest.mock.patch.object(self.commands, "github", lambda s: "o/r"), \
                unittest.mock.patch.object(self.commands, "pr_open", pushed):
            return t, self.commands.finalize(self.store, t)

    def test_no_proof_waits_for_the_person_with_why(self):
        for merge in ("auto", "checks"):
            t, msg = self.ready(merge)
            self.assertEqual((t["state"], t.get("auto_merge"), self.merges()), ("ready", None, []), merge)
            self.assertEqual(t["waits_why"], "Waits for you to merge it: Proof is on and it has none yet.")
            self.assertIn("The person marks it as done on its card", msg)
            self.tick_after(t, 60_000)  # its checks green: still nothing merges on its own
            self.assertEqual((t["state"], self.merges()), ("ready", []))

    def test_its_second_ready_with_proof_merges_as_merge_says(self):
        t, _ = self.ready("auto")
        self.assertEqual(self.merges(), [])
        t["proof"] = {"id": "a1b2", "title": "Login · Proof"}  # ready --proof a1b2
        t, msg = self.ready(t=t)
        self.assertIn("Merged; done.", msg)
        self.assertEqual((self.merges(), t["state"]), ([self.NEW], "done"))
        self.assertNotIn("proof_held", t)

    def test_with_proof_or_proof_off_or_ask_nothing_changes(self):
        from shepherdr_task import proof_hold
        t, msg = self.ready("auto", proof="off")
        self.assertIn("Merged; done.", msg)
        self.assertEqual(self.merges(), [self.NEW])
        t, msg = self.ready("ask")  # the person merges it anyway: Merge's own words, not the proof's
        self.assertNotIn("proof_held", t)
        self.assertNotEqual(t["waits_why"], proof_hold.WHY)
        self.assertIn("only when you say so", t["waits_why"])

    def test_a_merge_the_person_asked_for_is_theirs(self):
        t, msg = self.ready("auto", merge_asked=True)
        self.assertIn("The person already asked to merge it", msg)
        self.assertEqual(t["auto_merge"], "checks")
        self.assertNotIn("proof_held", t)

    def test_ready_tells_its_agent_what_to_do(self):
        from shepherdr_task import proof_hold
        self.assertIn("run ready again with --proof <its id>", proof_hold.TOLD)
        self.assertIn("proof_hold.TOLD", __import__("cmdspace").source())


class AcceptOfAClosedPullRequest(unittest.TestCase):
    """dmalis/shepherdr#1173 (item 5): a task whose own pull request closed without merging (its work landed in another
    one) stayed Working, and accept refused it with no way on: its refusal names the command that marks it done on
    the person's word."""

    def setUp(self):
        import test_task_schedules
        S = test_task_schedules.Scheduled
        self.run_cmd, self.add = S.run_cmd.__get__(self), S.add.__get__(self)
        S.setUp(self)

    def edit(self, ref, **fields):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(**fields)
            s.dirty = True

    def test_its_refusal_names_done(self):
        ref = self.add("Dark theme", here=True)["ref"]
        self.edit(ref, state="running", pr={"number": 7, "url": "https://example.com/pr/7", "closed": True})
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_accept, id=ref)
        self.assertIn("only a Ready task can be accepted", str(e.exception))
        self.assertIn("Its pull request #7 was closed without merging", str(e.exception))
        self.assertIn(f"shepherdr-task done {ref}", str(e.exception))
        self.edit(ref, pr={"number": 7, "url": "https://example.com/pr/7"})
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_accept, id=ref)
        self.assertNotIn("closed without merging", str(e.exception), "an open one: as before")

