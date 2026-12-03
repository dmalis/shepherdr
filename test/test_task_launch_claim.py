"""The launch claim (layer 5, #844; 3d's must-keep): a first worker starts only after its task, its worktree and a
claim for this launch are saved and confirmed, and a retried start after a lost save finds what it left, so a first
worker's commit is never left out of its task's hand-in. A real task list in a throwaway store and git repo, the real
begin() and start_in(); only the agent's launch (hc run) and its brief are stood in for."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import durable, launch, launch_claim, settings, start_gate, store  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402


class LaunchClaim(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "app")
        os.makedirs(self.folder)
        git = ["git", "-C", self.folder, "-c", "user.name=T", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
        self.git = git
        self.launched, self.on_launch = [], None

        def fake_launch(s, t, argv, space, text, parent=None, **kw):
            # what the worker's start finds: the task as it is on disk now, and the labels it is given
            self.launched.append({"disk": self.on_disk(1), "folder": launch.folder_for(s, t),
                                  "labels": launch_claim.labels(t)})
            if self.on_launch:
                self.on_launch()
            a = {"address": f"t{len(self.launched)}", "agent": "claude", "argv": argv, "at": 1}
            t.setdefault("agents", []).append(a)
            s.dirty = True
            return a
        patches = [mock.patch.object(store, "STORE", os.path.join(self.tmp, "tasks")),
                   mock.patch.object(launch, "WORKTREES", os.path.join(self.tmp, "worktrees")),
                   mock.patch.object(launch.layout, "worktree_root_problem", lambda root: None),
                   mock.patch.object(settings, "SETTINGS", os.path.join(self.tmp, "settings.json")),
                   mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": os.path.join(self.tmp, "settings.json"),
                                                "HC_TERMINAL_ID": ""}),
                   mock.patch.object(start_gate, "launch", fake_launch),
                   mock.patch.object(start_gate, "brief", lambda *a, **kw: "the brief"),
                   mock.patch.object(start_gate, "_conversation", lambda *a, **kw: None),
                   mock.patch.object(start_gate, "reviewer_pick", lambda *a, **kw: None),
                   mock.patch.object(start_gate, "setup_for", lambda *a, **kw: None),
                   mock.patch.object(start_gate, "parent_for", lambda parent, space: parent),
                   mock.patch.object(start_gate, "live_agents", lambda key: self.live),
                   mock.patch.object(start_gate, "detail", lambda k: k),
                   mock.patch.object(start_gate, "agent_running", lambda k: True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.live = []
        with store.Store(store.locate(self.folder)) as s:
            s.data["tasks"].append({"id": 1, "title": "Fix login", "state": "todo", "mode": "worktree", "agents": [],
                                    "created": 1})
            s.dirty = True

    def on_disk(self, n):
        with store.Store(store.locate(self.folder), write=False) as s:
            return dict(next(t for t in s.data["tasks"] if t["id"] == n))

    def begin(self, then=None):
        with store.Store(store.locate(self.folder)) as s:
            t = s.find("1")
            a = start_gate.begin(s, t, ["claude"], "sp1")
            if then:
                then()
            return a

    def test_the_task_its_worktree_and_a_claim_are_saved_before_its_worker_starts(self):
        self.begin()
        saw = self.launched[0]
        self.assertEqual(saw["disk"]["state"], "running")
        self.assertEqual(saw["disk"]["worktree"], saw["folder"])
        self.assertTrue(os.path.isdir(saw["folder"]))
        claim = saw["disk"]["launching"]["id"]
        self.assertEqual(saw["labels"], ["--label", f"shepherdr.launch={claim}"])
        t = self.on_disk(1)
        self.assertEqual(([a["address"] for a in t["agents"]], "launching" in t), (["t1"], False))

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
        self.assertEqual((t["state"], "launching" in t, t.get("agents")), ("todo", False, []))
        self.assertEqual(t["worktree"], self.launched[0]["folder"])
        self.assertIn("setup_failed", t)   # its setup (Before the agent starts) is owed to the next start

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

    def test_a_retry_after_a_lost_save_adopts_the_worker_it_launched(self):
        t = self.lost_save()
        claim = t["launching"]["id"]
        self.assertEqual((t["state"], t["agents"], t["worktree"]), ("running", [], self.launched[0]["folder"]))
        self.live = [{"address": "t1", "labels": {"shepherdr.task": "x#1", "shepherdr.launch": claim,
                                                  "shepherdr.agent": "claude"}}]
        with self.assertRaises(Fail) as e:
            self.start_in()
        self.assertIn("already running", str(e.exception))
        t = self.on_disk(1)
        self.assertEqual(([(a["address"], a["agent"]) for a in t["agents"]], "launching" in t), ([("t1", "claude")], False))
        self.assertEqual(len(self.launched), 1, "never a second worker")

    def test_a_retry_with_no_worker_left_starts_in_the_same_worktree_and_keeps_its_commit(self):
        t = self.lost_save()
        wt = t["worktree"]
        # the first worker committed, then ended
        subprocess.run(["git", "-C", wt, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "the first worker's commit"], check=True)
        with store.Store(store.locate(self.folder)) as s:
            t = s.find("1")
            self.assertFalse(launch_claim.adopt(t, []) is False, "the stale claim is dropped")
            self.assertNotIn("launching", t)
            start_gate.begin(s, t, ["claude"], "sp1")
        self.assertEqual(self.launched[1]["folder"], wt)
        log = subprocess.run(["git", "-C", wt, "log", "--format=%s"], capture_output=True, text=True).stdout
        self.assertIn("the first worker's commit", log)
        self.assertEqual(self.on_disk(1)["worktree"], wt)


if __name__ == "__main__":
    unittest.main()
