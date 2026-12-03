"""The launch claim (layer 5, #844; 3d's must-keep): a first worker starts only after a claim for its launch is saved
and confirmed with what its start decided (its worktree, its folder's start commit, its space, its brief's frozen
settings), and a retried start or the scheduler after a lost save finds what it left, so a first worker's commit is
never left out of its task's hand-in or its review. A real task list in a throwaway store and git repo, the real
begin(), start_in() and the scheduler's pass; only the agent's launch (hc run), its brief and herdr-core's answer for
the claim's label are stood in for."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import durable, launch, launch_claim, settings, start_gate, store, tick  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

GIT = ["-c", "user.name=T", "-c", "user.email=t@example.com"]


class LaunchClaim(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "app")
        os.makedirs(self.folder)
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder], check=True)
        self.commit(self.folder, "base")
        self.launched, self.on_launch, self.live, self.claimed = [], None, [], {}

        def fake_brief(s, t, *a, **kw):
            t["brief_review"] = {"on": True, "rounds": 1}   # what the brief froze for its worker
            return "the brief"

        def fake_launch(s, t, argv, space, text, parent=None, **kw):
            # what the worker's start finds: the task as it is on disk now, and the labels it is given
            self.launched.append({"disk": self.on_disk(1), "folder": launch.folder_for(s, t),
                                  "labels": launch_claim.labels(t)})
            if self.on_launch:
                self.on_launch()
            a = {"address": f"t{len(self.launched)}", "agent": "claude", "argv": argv, "at": 1}
            t.setdefault("agents", []).append(a)
            t["space"] = space
            s.dirty = True
            return a
        patches = [mock.patch.object(store, "STORE", os.path.join(self.tmp, "tasks")),
                   mock.patch.object(launch, "WORKTREES", os.path.join(self.tmp, "worktrees")),
                   mock.patch.object(launch.layout, "worktree_root_problem", lambda root: None),
                   mock.patch.object(settings, "SETTINGS", os.path.join(self.tmp, "settings.json")),
                   mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": os.path.join(self.tmp, "settings.json"),
                                                "HC_TERMINAL_ID": ""}),
                   mock.patch.object(start_gate, "launch", fake_launch),
                   mock.patch.object(start_gate, "brief", fake_brief),
                   mock.patch.object(start_gate, "_conversation", lambda *a, **kw: None),
                   mock.patch.object(start_gate, "reviewer_pick", lambda *a, **kw: None),
                   mock.patch.object(start_gate, "setup_for", lambda *a, **kw: None),
                   mock.patch.object(start_gate, "parent_for", lambda parent, space: parent),
                   # the task's agents as start_in's check sees them: only one past its startup shell counts
                   mock.patch.object(start_gate, "live_agents", lambda key: self.live),
                   mock.patch.object(start_gate, "detail", lambda k: k),
                   mock.patch.object(start_gate, "agent_running", lambda k: True),
                   # herdr-core's live terminals by the claim's label, whatever their screen (None: no answer)
                   mock.patch.object(launch_claim, "terminals", lambda cid: self.claimed.get(cid, [])
                                     if self.claimed is not None else None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.add({"id": 1, "title": "Fix login", "state": "todo", "mode": "worktree", "agents": [], "created": 1})

    def commit(self, folder, msg):
        subprocess.run(["git", "-C", folder, *GIT, "commit", "-q", "--allow-empty", "-m", msg], check=True)
        return subprocess.run(["git", "-C", folder, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def add(self, task):
        with store.Store(store.locate(self.folder)) as s:
            s.data["tasks"] = [task]
            s.dirty = True

    def on_disk(self, n):
        with store.Store(store.locate(self.folder), write=False) as s:
            return dict(next(t for t in s.data["tasks"] if t["id"] == n))

    def begin(self, then=None):
        with store.Store(store.locate(self.folder)) as s:
            a = start_gate.begin(s, s.find("1"), ["claude"], "sp1")
            if then:
                then()
            return a

    def lost_save(self):
        """The worker started, then its command died before the list's last save (a crash, a full disk)."""
        def crash():
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.begin(then=crash)
        return self.on_disk(1)

    def start_in(self):
        with store.Store(store.locate(self.folder)) as s:
            return start_gate.start_in(s, s.find("1"), argparse.Namespace(here=False, worktree=False, folder=self.folder))

    def worker_live(self, claim):
        self.claimed[claim] = [{"address": "t1", "state": "live", "labels": {"shepherdr.task": "x#1", launch_claim.LABEL: claim,
                                                                             "shepherdr.agent": "claude"}}]

    def test_its_worktree_space_brief_and_a_claim_are_saved_before_its_worker_starts(self):
        self.begin()
        saw = self.launched[0]["disk"]
        self.assertEqual((saw["worktree"], saw["space"], saw["brief_review"]), (self.launched[0]["folder"], "sp1", {"on": True, "rounds": 1}))
        self.assertTrue(os.path.isdir(saw["worktree"]))
        self.assertEqual(saw["state"], "todo", "its state as it was until the launch is recorded")
        self.assertEqual(self.launched[0]["labels"], ["--label", f"shepherdr.launch={saw['launching']['id']}"])
        t = self.on_disk(1)
        self.assertEqual((t["state"], [a["address"] for a in t["agents"]], "launching" in t), ("running", ["t1"], False))

    def test_a_claim_that_cant_be_saved_starts_nothing(self):
        def broke(*a, **kw):
            raise durable.Failed(OSError(28, "No space left on device"), replaced=False)
        with mock.patch.object(store.durable, "replace", broke):
            with self.assertRaises(durable.SaveError):
                self.begin()
        self.assertEqual(self.launched, [])
        self.assertEqual(self.on_disk(1)["state"], "todo")

    def test_a_launch_that_fails_puts_the_task_back_with_its_worktree(self):
        def no_cli():
            raise Fail("its agent's CLI isn't installed")
        self.on_launch = no_cli
        with self.assertRaises(Fail):
            self.begin()
        t = self.on_disk(1)
        self.assertEqual((t["state"], "launching" in t, t.get("agents"), t.get("space")), ("todo", False, [], None))
        self.assertEqual(t["worktree"], self.launched[0]["folder"])
        self.assertIn("setup_failed", t)   # its setup (Before the agent starts) is owed to the next start

    def test_a_crash_before_the_launch_keeps_a_queued_tasks_plan(self):
        """The review's blocker: Working was saved before the launch, and a crash there lost the queue's plan."""
        plan = {"argv": ["claude"], "space": "sp1", "parent": None}
        self.add({"id": 1, "title": "Fix login", "state": "queued", "queue": plan, "queued_at": 5, "mode": "worktree",
                  "agents": [], "created": 1, "start_intent": {"when": "now", "by": "person", "at": 1}})

        def crash():
            raise KeyboardInterrupt
        self.on_launch = crash
        with self.assertRaises(KeyboardInterrupt):
            self.begin()
        t = self.on_disk(1)
        self.assertEqual((t["state"], t["queue"], t["queued_at"]), ("queued", plan, 5))
        # the scheduler's start reconciles it first: no worker was launched, so it starts, in the same worktree
        self.on_launch = None
        self.begin()
        self.assertEqual(self.launched[1]["folder"], self.launched[0]["folder"])
        self.assertEqual(self.on_disk(1)["state"], "running")

    def test_a_retry_after_a_lost_save_adopts_its_worker_with_its_review_and_space(self):
        """The review's blocker: the adopted task kept Review off and its old space, so its news went elsewhere."""
        t = self.lost_save()
        self.worker_live(t["launching"]["id"])   # still in its startup shell: start_in's own check doesn't count it
        with self.assertRaises(Fail) as e:
            self.start_in()
        self.assertIn("already running", str(e.exception))
        t = self.on_disk(1)
        self.assertEqual((t["state"], t["review_gate"], t["space"], t["brief_review"]), ("running", True, "sp1", {"on": True, "rounds": 1}))
        self.assertEqual(([(a["address"], a["agent"]) for a in t["agents"]], "launching" in t), ([("t1", "claude")], False))
        self.assertEqual(len(self.launched), 1, "never a second worker")

    def test_the_scheduler_adopts_a_worker_whose_save_was_lost(self):
        t = self.lost_save()
        self.worker_live(t["launching"]["id"])
        with mock.patch.object(launch_claim, "now", lambda: int(time.time() * 1000) + start_gate.STARTING_MS + 1000):
            with store.Store(store.locate(self.folder)) as s:
                tick.claimed(s, s.find("1"))
        t = self.on_disk(1)
        self.assertEqual((t["state"], [a["address"] for a in t["agents"]], "launching" in t), ("running", ["t1"], False))

    def test_herdr_core_not_answering_keeps_the_claim_and_starts_nothing(self):
        claim = self.lost_save()["launching"]["id"]
        self.claimed = None
        with self.assertRaises(Fail) as e:
            self.begin()
        self.assertIn("didn't answer", str(e.exception))
        self.assertEqual((self.on_disk(1)["launching"]["id"], len(self.launched)), (claim, 1))

    def test_a_retry_with_no_worker_left_starts_in_the_same_worktree_and_keeps_its_commit(self):
        wt = self.lost_save()["worktree"]
        self.commit(wt, "the first worker's commit")   # then it ended
        self.begin()
        self.assertEqual(self.launched[1]["folder"], wt)
        log = subprocess.run(["git", "-C", wt, "log", "--format=%s"], capture_output=True, text=True).stdout
        self.assertIn("the first worker's commit", log)
        t = self.on_disk(1)
        self.assertEqual((t["worktree"], t["state"], "launching" in t), (wt, "running", False))

    def test_a_retry_in_the_folder_keeps_the_first_workers_commit_in_review(self):
        """The review's blocker: a retried in-place start took the worker's commit as its start, so its change read as
        nothing to review."""
        self.add({"id": 1, "title": "Fix login", "state": "todo", "mode": "here", "agents": [], "created": 1})
        first = self.lost_save()["folder_start"]
        self.commit(self.folder, "the first worker's commit")
        self.begin()
        self.assertEqual(self.on_disk(1)["folder_start"], first)


if __name__ == "__main__":
    unittest.main()
