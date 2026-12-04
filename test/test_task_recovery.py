"""`shepherdr-task reconcile` (the 2026-12-04 incident's restart; docs/recovery.md): plan, show, apply, own/leave,
tell and done, and the recovery hold. A real task list in a throwaway store and git repo; GitHub (`gh`), `git
ls-remote` and the service's send are stood in for. Never the real home, the box or a real install.

Run it inside the gate: `python3 test/gate.py test_task_recovery`."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import automations, cli, launch, launch_gate, recovery, settings, store, tick  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

GIT = ["git", "-c", "user.name=T", "-c", "user.email=t@example.com"]


class Recovery(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "shepherdr-dev")
        os.makedirs(self.folder)
        subprocess.run(GIT + ["init", "-q", "-b", "main", self.folder], check=True)
        subprocess.run(GIT + ["-C", self.folder, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
        # the remote, real: the recovered branch pushed there at its commit
        self.origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(GIT + ["init", "-q", "--bare", self.origin], check=True)
        subprocess.run(GIT + ["-C", self.folder, "remote", "add", "origin", self.origin], check=True)
        subprocess.run(GIT + ["-C", self.folder, "commit", "-q", "--allow-empty", "-m", "863's work"], check=True)
        self.pinned = subprocess.run(["git", "-C", self.folder, "rev-parse", "HEAD"], stdout=subprocess.PIPE,
                                     text=True, check=True).stdout.strip()
        subprocess.run(GIT + ["-C", self.folder, "push", "-q", "origin", "HEAD:refs/heads/recovery/863-pinned-bar"],
                       check=True)
        subprocess.run(GIT + ["-C", self.folder, "reset", "-q", "--hard", "HEAD~1"], check=True)
        self.state = os.path.join(self.tmp, "state")
        patches = [mock.patch.object(store, "STORE", os.path.join(self.tmp, "tasks")),
                   mock.patch.object(recovery, "STATE", self.state),
                   mock.patch.object(recovery, "HOLD", os.path.join(self.state, "recovery-hold")),
                   mock.patch.object(settings, "SETTINGS", os.path.join(self.tmp, "settings.json")),
                   mock.patch.object(launch, "WORKTREES", os.path.join(self.tmp, "worktrees")),
                   mock.patch.object(launch.layout, "worktree_root_problem", lambda root: None),
                   mock.patch("shepherdr_task.caller.caller", return_value="developer"),   # the person's own shell
                   mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": os.path.join(self.tmp, "settings.json"),
                                                "HC_TERMINAL_ID": "", "HC_TERMINAL_SOCKET": ""})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        # GitHub, as the evidence has it
        self.merged = {1015: "MERGED", 1027: "MERGED"}
        p = mock.patch.object(recovery, "pr_state", side_effect=lambda repo, n: self.merged.get(n, "OPEN"))
        p.start()
        self.addCleanup(p.stop)
        self.backup = self.make_backup()
        self.carved = self.make_carve()

    # ---- the fixture: the backup's list (as restored) and the carve, newer ----------------------------------------

    def make_backup(self):
        with store.Store(store.locate(self.folder)) as s:
            for i in range(1, 11):
                t = s.new(f"task {i}", f"brief {i}", "worktree")
                t.update(branch=f"task/{i}", space="dev")
            by = {t["id"]: t for t in s.data["tasks"]}
            by[3]["state"] = "running"                      # its agent gone with the wipe
            by[5]["state"] = "ready"                        # merged on GitHub since
            by[6]["state"] = "queued"                       # would start by itself
            s.data["automations"] = [{"id": 1, "title": "nightly", "paused": False},
                                     {"id": 2, "title": "weekly", "paused": True}]
            s.dirty = True
            path = s.path
        with open(path) as f:
            return json.load(f)

    def make_carve(self):
        d = json.loads(json.dumps(self.backup))
        d["revision"] = d.get("revision", 0) + 7
        by = {t["id"]: t for t in d["tasks"]}
        by[5]["state"] = "done"                             # explained: its PR merged
        by[2]["after_merge_key"] = "k2"                     # bookkeeping
        for n, title, state in ((11, "carried done", "done"), (12, "pinned bar", "running"),
                                (13, "move stable", "running")):
            d["tasks"].append({"id": n, "title": title, "prompt": f"carved brief {n}", "mode": "worktree",
                               "state": state, "created": "2026-12-04T03:33:00Z", "agents": [], "space": "dev"})
        d["next"] = 14
        path = os.path.join(self.tmp, "carved.json")
        with open(path, "w") as f:
            json.dump(d, f)
        return path

    def channel(self, out, code=0):
        """A channel's own shepherdr-task: `boundary --json` prints out and exits code."""
        path = os.path.join(self.tmp, f"task-{len(os.listdir(self.tmp))}")
        with open(path, "w") as f:
            f.write(f"#!/bin/sh\necho '{out}'\nexit {code}\n")
        os.chmod(path, 0o755)
        return path

    def spec(self, **kw):
        brief = os.path.join(self.tmp, "5.3-task.md")
        with open(brief, "w") as f:
            f.write("the new brief\n")
        d = {"folder": self.folder, "carved": self.carved, "repo": "dmalis/shepherdr", "remote": "origin",
             "done": [{"id": 5, "pr": 1015}], "carry": [11],
             "recreate": [{"from": 12, "branch": "recovery/863-pinned-bar", "sha": self.pinned[:8], "note": "Review it."},
                          {"from": 13, "note": "Redo from main.", "base": "main"},
                          {"from": 13, "title": "guard redo", "note": "New brief.", "brief": brief}],
             "stopped": [3], "holds": [os.path.join(self.state, "recovery-hold")],
             "channels": [{"name": "Stable", "task": self.channel('{"ok": true, "policy": {"boundary": "required"}}')}]}
        d.update(kw)
        return d

    def list_now(self):
        with open(store.store_path(os.path.realpath(self.folder))[1]) as f:
            return json.load(f)

    # ---- plan ----------------------------------------------------------------------------------------------------

    def test_a_valid_carve_is_the_base_and_every_claim_is_checked(self):
        p = recovery.plan(self.spec())
        self.assertEqual(p["base"], "carved", p["problems"])
        self.assertEqual(p["problems"], [])
        ops = [(o["op"], o.get("id") or o.get("from")) for o in p["ops"]]
        self.assertIn(("bookkeeping", 2), ops)
        self.assertIn(("merged", 5), ops)
        self.assertIn(("carry", 11), ops)
        self.assertEqual([o["from"] for o in p["ops"] if o["op"] == "recreate"], [12, 13, 13])
        self.assertIn(("stopped", 3), ops)
        held = next(o for o in p["ops"] if o["op"] == "held")
        self.assertEqual((held["lists"], held["runnable"]), (1, 2))   # automation 1 and queued task 6
        self.assertEqual(p["revision"], self.backup["revision"])
        said = recovery.show(p)
        for words in ("Done", "#1015", "Recreated", "recovery/863-pinned-bar", "Stopped", "Held"):
            self.assertIn(words, said)

    def test_a_changed_title_keeps_the_backup_as_the_base(self):
        d = json.load(open(self.carved))
        d["tasks"][3]["title"] = "renamed"
        json.dump(d, open(self.carved, "w"))
        p = recovery.plan(self.spec())
        self.assertEqual(p["base"], "backup")
        self.assertTrue(any("task 4" in w and "title" in w for w in p["base_why"]), p["base_why"])
        self.assertFalse([o for o in p["ops"] if o["op"] == "bookkeeping"])
        self.assertEqual(len([o for o in p["ops"] if o["op"] == "recreate"]), 3)   # still its source for them

    def test_an_unmerged_pr_or_a_branch_elsewhere_is_a_problem_not_a_change(self):
        self.merged[1015] = "OPEN"
        spec = self.spec()
        spec["recreate"][0]["sha"] = "0000000"
        p = recovery.plan(spec)
        self.assertFalse([o for o in p["ops"] if o["op"] == "merged"])
        self.assertFalse([o for o in p["ops"] if o["op"] == "recreate" and o.get("branch")])
        self.assertTrue(any("#1015" in w for w in p["problems"]))
        self.assertTrue(any("recovery/863-pinned-bar" in w for w in p["problems"]))
        with self.assertRaises(Fail):
            recovery.apply(p)                               # problems first: nothing written
        self.assertEqual(self.list_now()["revision"], self.backup["revision"])

    def test_done_without_a_pr_needs_its_evidence(self):
        """Codex 1-8: SD-815, ended by its Assistant at 03:38, has no pull request."""
        p = recovery.plan(self.spec(done=[{"id": 5, "pr": 1015}, {"id": 4}]))
        self.assertTrue(any("task 4" in w and "why" in w for w in p["problems"]), p["problems"])
        p = recovery.plan(self.spec(done=[{"id": 5, "pr": 1015}, {"id": 4, "why": "ended at 03:38, see SD-870"}]))
        self.assertEqual(p["problems"], [])
        self.assertIn("4 (ended at 03:38, see SD-870)", recovery.show(p))
        recovery.apply(p)
        self.assertEqual({t["id"]: t for t in self.list_now()["tasks"]}[4]["state"], "done")

    def test_a_spec_written_with_the_home_as_tilde(self):
        with mock.patch.dict(os.environ, {"HOME": self.tmp}):
            p = recovery.plan(self.spec(folder="~/shepherdr-dev", holds=["~/state/recovery-hold"]))
        self.assertEqual(p["folder"], os.path.realpath(self.folder))
        self.assertTrue(os.path.isfile(os.path.join(self.state, "recovery-hold")))
        self.assertIn(f"reconcile own <plan.json> 3", recovery.show(p))   # a command that runs as printed

    # ---- apply ---------------------------------------------------------------------------------------------------

    def test_ids_are_never_given_twice(self):
        """Codex 1-4: a carve whose next is a carried task's own id; and a second plan after the first."""
        d = json.load(open(self.carved))
        d["next"] = 11
        d["tasks"] = [t for t in d["tasks"] if t["id"] < 12]
        json.dump(d, open(self.carved, "w"))
        recovery.apply(recovery.plan(self.spec(carry=[11, 11], recreate=[{"from": 4, "note": "again"}])))
        ids = [t["id"] for t in self.list_now()["tasks"]]
        self.assertEqual(len(ids), len(set(ids)), ids)
        with store.Store(store.locate(self.folder)) as s:   # Codex 2-3: the person retitles it meanwhile
            next(t for t in s.data["tasks"] if t.get("recovery"))["title"] = "task 4, renamed"
            s.dirty = True
        recovery.apply(recovery.plan(self.spec(recreate=[{"from": 4, "note": "again"}])))   # replanned, same evidence
        tasks = self.list_now()["tasks"]
        self.assertEqual(len([t for t in tasks if t.get("recovery")]), 1)
        copies = [f for _, _, fs in os.walk(os.path.join(self.state, "taken-in")) for f in fs]
        self.assertEqual(len(copies), 2)   # Codex 1-5: each apply's copy kept, never one over the other

    def test_a_branch_moved_since_the_plan_changes_nothing(self):
        p = recovery.plan(self.spec())
        subprocess.run(GIT + ["-C", self.folder, "push", "-q", "-f", "origin", "HEAD:refs/heads/recovery/863-pinned-bar"],
                       check=True)
        with self.assertRaises(Fail):
            recovery.apply(p)
        self.assertEqual(subprocess.run(["git", "-C", self.folder, "rev-parse", "-q", "--verify",
                                         "refs/heads/recovery/863-pinned-bar"], stdout=subprocess.PIPE).returncode, 1)
        self.assertEqual(self.list_now()["revision"], self.backup["revision"])

    def test_apply_makes_a_recovered_branchs_worktree_marked_its_own(self):
        """Codex 2-5: made at apply, from the fetched branch; nothing started."""
        recovery.apply(recovery.plan(self.spec()))
        t = next(x for x in self.list_now()["tasks"] if (x.get("recovery") or {}).get("from") == 12)
        wt = t["worktree"]
        head = subprocess.run(["git", "-C", wt, "rev-parse", "HEAD"], stdout=subprocess.PIPE, text=True).stdout.strip()
        self.assertEqual(head, self.pinned)
        self.assertTrue(launch.own_checkout(t["worktree_own"], wt))

    def test_apply_writes_once_and_starts_nothing(self):
        p = recovery.plan(self.spec())
        recovery.apply(p)
        d = self.list_now()
        by = {t["id"]: t for t in d["tasks"]}
        self.assertEqual(by[5]["state"], "done")
        self.assertEqual(by[2]["after_merge_key"], "k2")
        self.assertEqual(by[11]["title"], "carried done")
        self.assertGreaterEqual(d["next"], 17)
        new = [t for t in d["tasks"] if t.get("recovery")]
        self.assertEqual([t["id"] for t in new], [14, 15, 16])   # new ids, never the old ones
        self.assertEqual((new[0]["branch"], new[0]["state"], new[0]["mode"]), ("recovery/863-pinned-bar", "todo", "worktree"))
        self.assertIn("Review it.", new[0]["prompt"])
        self.assertIn("carved brief 12", new[0]["prompt"])
        self.assertIn("the new brief", new[2]["prompt"])
        self.assertNotIn("carved brief 13", new[2]["prompt"])
        self.assertEqual(new[2]["title"], "guard redo")
        self.assertEqual(by[6]["state"], "todo")            # out of the queue
        self.assertTrue(by[3].get("recovery_stopped"))
        autos = {a["id"]: a for a in d["automations"]}
        self.assertTrue(autos[1]["paused"])
        self.assertTrue(os.path.isfile(os.path.join(self.state, "recovery-hold")))
        got = subprocess.run(["git", "-C", self.folder, "rev-parse", "--verify", "-q",
                              "refs/heads/recovery/863-pinned-bar"], stdout=subprocess.PIPE, text=True).stdout.strip()
        self.assertEqual(got, self.pinned)                 # a local branch, so its worktree is made from it
        taken = os.path.join(self.state, "taken-in")
        self.assertTrue(any(f.endswith(".json") for _, _, fs in os.walk(taken) for f in fs))   # a copy first
        rev = d["revision"]
        self.assertIn("already", recovery.apply(p))           # twice: writes nothing
        self.assertEqual(self.list_now()["revision"], rev)

    def test_every_list_in_the_store_is_held_and_given_back(self):
        """Codex 2-1: the restored scheduler starts a queued task in any list (byrokko-mcp-metakocka 20, after #179)."""
        kin = os.path.join(self.tmp, "kin")
        os.makedirs(kin)
        with store.Store(store.locate(kin)) as s:
            s.new("after 15", "x", "here").update(state="queued", after=15)
            s.new("later", "x", "here").update(state="scheduled", scheduled_for=1)
            s.data["automations"] = [{"id": 1, "title": "hourly", "paused": False}]
            s.dirty = True
        p = recovery.plan(self.spec())
        self.assertEqual(next(o for o in p["ops"] if o["op"] == "held")["lists"], 2)
        recovery.apply(p)
        with store.Store(store.locate(kin), write=False) as s:
            self.assertEqual([t["state"] for t in s.data["tasks"]], ["todo", "todo"])
            self.assertTrue(s.data["automations"][0]["paused"])
        copies = [f for _, _, fs in os.walk(os.path.join(self.state, "taken-in")) for f in fs]
        self.assertEqual(len(copies), 2)   # Codex 3-2: each changed list's copy, before it changed
        recovery.decide(p, 3, "leave")
        with mock.patch.object(launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(launch, "proof_verdict", return_value={"ok": True}), \
                mock.patch.object(recovery.boundary, "policy", return_value={"boundary": "required"}):
            recovery.done(p)
        with store.Store(store.locate(kin), write=False) as s:
            self.assertEqual([t["state"] for t in s.data["tasks"]], ["queued", "scheduled"])
            self.assertFalse(s.data["automations"][0]["paused"])
            self.assertFalse([t for t in s.data["tasks"] if t.get("stop_hold")])

    def test_no_start_but_the_persons_own_while_held_even_in_the_old_code(self):
        """Codex 3-1, 4-1: the restored code has no hold file, but every version's launch gate refuses a task held on
        its row (stop_hold) for any start but the person's own: an Assistant's `start` or Resume, a done task's too."""
        with store.Store(store.locate(self.folder)) as s:
            s.find("7")["stop_hold"] = {"words": "Stopped by its provider"}   # a provider's own: kept
            s.dirty = True
        p = recovery.plan(self.spec())
        recovery.apply(p)
        with store.Store(store.locate(self.folder)) as s:
            new = next(t for t in s.data["tasks"] if (t.get("recovery") or {}).get("from") == 13)
            self.assertIn("recovery", launch_gate.task_stop(s, new))
            self.assertIn("recovery", launch_gate.task_stop(s, s.find("3")))   # a stopped one's resume too
            self.assertIn("recovery", launch_gate.task_stop(s, s.find("5")))   # Codex 4-1: done, its Resume too
        recovery.decide(p, 3, "leave")
        with mock.patch.object(launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(launch, "proof_verdict", return_value={"ok": True}), \
                mock.patch.object(recovery.boundary, "policy", return_value={"boundary": "required"}):
            recovery.done(p)
        by = {t["id"]: t for t in self.list_now()["tasks"]}
        self.assertEqual([n for n, t in by.items() if t.get("stop_hold")], [7])

    def test_a_matching_checkout_already_there_waits_for_the_persons_own(self):
        """Codex 4-3: the right branch at the right commit, made by someone else: apply records it unmarked, stopped;
        only the person's `own` marks it."""
        at = os.path.join(self.tmp, "worktrees", "shepherdr-dev", "recovery-863-pinned-bar")
        p = recovery.plan(self.spec())
        recovery.fetch_branch(self.folder, "origin", "recovery/863-pinned-bar", self.pinned)
        subprocess.run(GIT + ["-C", self.folder, "worktree", "add", "-q", at, "recovery/863-pinned-bar"], check=True)
        said = recovery.apply(p)
        t = next(t for t in self.list_now()["tasks"] if (t.get("recovery") or {}).get("from") == 12)
        self.assertIn(f"Task {t['id']} ({at}) waits for your `reconcile own|leave", said)   # Codex 5-4
        self.assertFalse(t.get("worktree_own"))
        self.assertTrue(t.get("recovery_stopped"))
        with mock.patch.object(launch, "task_worktree_roots", return_value=[os.path.join(self.tmp, "worktrees")]):
            recovery.decide(p, t["id"], "own")
        t = next(x for x in self.list_now()["tasks"] if x["id"] == t["id"])
        self.assertTrue(t.get("worktree_own"))

    def test_the_sync_hold_stays_until_jobs_on_whatever_an_install_does(self):
        """Codex 5-3, 6-1: the sync marker is the one rule every helper reads (task, artifact, secret): an install
        that ends whole leaves it while the recovery hold is there; Jobs on lets go of both."""
        from shepherdr_task import base
        sync = os.path.join(self.state, "sync-hold")
        with mock.patch.dict(base.WHERE.roots, {"state": self.state}), mock.patch.object(base, "SYNC_HOLDS", (sync,)), \
                mock.patch.object(base, "_install_done", return_value=True):
            recovery.lay_hold([recovery.HOLD, sync], "held")
            self.assertEqual(base.sync_held(), "held")
            self.assertTrue(os.path.exists(sync))
            recovery.lift_hold([recovery.HOLD, recovery.HOLD, sync])   # Codex 5-5: a path named twice
            self.assertIsNone(base.sync_held())

    def test_a_rollback_copy_not_on_disk_stops_apply(self):
        """Codex 4-2: a folder sync that fails (durable.sync_dir lets it be) stops apply before the list changes."""
        real = os.fsync

        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(5, "EIO")
            return real(fd)
        p = recovery.plan(self.spec())
        with mock.patch.object(os, "fsync", side_effect=fsync), self.assertRaises(OSError):
            recovery.apply(p)
        self.assertEqual(self.list_now()["revision"], self.backup["revision"])

    def test_a_checkout_already_at_the_recovered_path_on_another_branch_is_refused(self):
        """Codex 3-3: never recorded as the recovered task's when it isn't its branch at its commit."""
        at = os.path.join(self.tmp, "worktrees", "shepherdr-dev", "recovery-863-pinned-bar")
        subprocess.run(GIT + ["-C", self.folder, "worktree", "add", "-q", "-b", "person-work", at], check=True)
        p = recovery.plan(self.spec())
        with self.assertRaises(Fail) as e:
            recovery.apply(p)
        self.assertIn("isn't recovery/863-pinned-bar at", str(e.exception))
        self.assertEqual(self.list_now()["revision"], self.backup["revision"])

    def test_a_later_plan_never_skips_an_undecided_stop(self):
        """Codex 2-2."""
        recovery.apply(recovery.plan(self.spec()))
        later = recovery.plan(self.spec(stopped=[], recreate=[], carry=[]))
        recovery.apply(later)
        with mock.patch.object(launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(launch, "proof_verdict", return_value={"ok": True}), \
                mock.patch.object(recovery.boundary, "policy", return_value={"boundary": "required"}):
            with self.assertRaises(Fail) as e:
                recovery.done(later)
        self.assertIn("3", str(e.exception))

    def test_a_list_moved_since_the_plan_is_refused(self):
        p = recovery.plan(self.spec())
        with store.Store(store.locate(self.folder)) as s:
            s.data["tasks"][0]["title"] = "changed meanwhile"
            s.dirty = True
        with self.assertRaises(Fail) as e:
            recovery.apply(p)
        self.assertIn("changed since", str(e.exception))

    # ---- the hold ------------------------------------------------------------------------------------------------

    def test_the_hold_starts_no_worker_reviewer_or_scheduled_work(self):
        recovery.lay_hold([os.path.join(self.state, "recovery-hold")], "incident 2026-12-04")
        with mock.patch.object(launch_gate, "start", side_effect=AssertionError("started")):
            with self.assertRaises(Fail) as e:   # every task agent: worker, reviewer, design review (one door)
                launch_gate.task_start(None, {"id": 1}, ["run", "--", "claude"])
        self.assertIn("recovery", str(e.exception))
        self.assertIn("recovery", launch_gate.recheck(None, {"id": 1}))   # a setup that outlasted the hold's start
        with mock.patch.object(automations.durable, "Lock", side_effect=AssertionError("a scheduler round ran")):
            automations.one_pass({"started": [], "fired": []})        # Codex 1: the background scheduler fires nothing
        ran = []
        passes = tuple((key, (lambda k: lambda report, folder: ran.append(k))(key)) for key, _ in tick.PASSES)
        with mock.patch.object(tick, "PASSES", passes), mock.patch.object(tick, "STORE", os.path.join(self.tmp, "t")):
            tick.cmd_tick(mock.Mock(folder=None, machine=None, hold=None, json=True))
        self.assertEqual(ran, ["record_error"])            # the Assistants' own pass only: they revive
        recovery.lift_hold([os.path.join(self.state, "recovery-hold")])
        with mock.patch.object(tick, "PASSES", passes), mock.patch.object(tick, "STORE", os.path.join(self.tmp, "t")):
            tick.cmd_tick(mock.Mock(folder=None, machine=None, hold=None, json=True))
        self.assertEqual(len(ran), 1 + len(tick.PASSES))

    # ---- own / leave, done ---------------------------------------------------------------------------------------

    def applied(self):
        p = recovery.plan(self.spec())
        recovery.apply(p)
        return p

    def test_an_agents_decision_is_refused_before_it_is_sent_on(self):
        """Codex 1-2: over --on (or as a job) the terminal that asked can't be read there."""
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t9"}), \
                mock.patch.object(cli, "remote", side_effect=AssertionError("sent on")):
            for verb in ("done", "apply", "own", "leave"):
                with mock.patch.object(sys, "argv", ["shepherdr-task", "--on", "box", "reconcile", verb, "plan.json"]):
                    self.assertEqual(cli.main(), 1)
        with mock.patch.object(cli, "remote", side_effect=AssertionError("sent on")), \
                mock.patch.object(sys, "argv", ["shepherdr-task", "--on", "box", "reconcile", "done", "plan.json"]):
            self.assertEqual(cli.main(), 1)   # Codex 2-S1: the person's own, sent on, is never theirs there
        with mock.patch.object(cli, "remote", return_value=0) as sent, \
                mock.patch.object(sys, "argv", ["shepherdr-task", "--on", "box", "reconcile", "show", "done.json"]):
            self.assertEqual(cli.main(), 1)   # Codex 4-S2: all of it runs on that machine, whatever its words
        sent.assert_not_called()

    def test_only_the_person_decides_a_stopped_task(self):
        p = self.applied()
        with mock.patch("shepherdr_task.caller.caller", return_value="worker:SD-3"):
            with self.assertRaises(Fail) as e:
                recovery.decide(p, 3, "leave")
            self.assertIn("the person's", str(e.exception))
        recovery.decide(p, 3, "leave")
        self.assertEqual({t["id"]: t for t in self.list_now()["tasks"]}[3]["recovery_decision"], "leave")
        with self.assertRaises(Fail):
            recovery.decide(p, 4, "own")                    # not one of the stopped tasks

    def test_own_confirms_the_worktree_for_the_boundary(self):
        p = self.applied()
        wt = os.path.join(self.tmp, "worktrees", "t3")
        subprocess.run(GIT + ["-C", self.folder, "worktree", "add", "-q", "-b", "task/3x", wt], check=True)
        with store.Store(store.locate(self.folder)) as s:
            s.find("3")["worktree"] = wt
            s.dirty = True
        with mock.patch.object(launch, "task_worktree_roots", return_value=[os.path.join(self.tmp, "worktrees")]):
            recovery.decide(p, 3, "own")
        t = {t["id"]: t for t in self.list_now()["tasks"]}[3]
        self.assertEqual(t["recovery_decision"], "own")
        self.assertTrue(launch.own_checkout(t["worktree_own"], wt))
        with mock.patch.object(launch, "task_worktree_roots", return_value=[os.path.join(self.tmp, "elsewhere")]):
            with self.assertRaises(Fail):                   # never one outside Shepherdr's worktree folders
                recovery.decide(p, 3, "own")
        other = os.path.join(self.tmp, "other")             # Codex 1-10: another repository's worktree at its path
        subprocess.run(GIT + ["init", "-q", "-b", "main", other], check=True)
        subprocess.run(GIT + ["-C", other, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        subprocess.run(GIT + ["-C", self.folder, "worktree", "remove", "--force", wt], check=True)
        subprocess.run(GIT + ["-C", other, "worktree", "add", "-q", "-b", "y", wt], check=True)
        with mock.patch.object(launch, "task_worktree_roots", return_value=[os.path.join(self.tmp, "worktrees")]):
            with self.assertRaises(Fail) as e:
                recovery.decide(p, 3, "own")
        self.assertIn("another repository", str(e.exception))

    def test_done_needs_the_person_every_decision_and_the_boundary(self):
        p = self.applied()
        hold = os.path.join(self.state, "recovery-hold")
        ok = {"ok": True}
        required = {"boundary": "required", "runner": "", "user": "", "rw": [], "from": None}
        with mock.patch.object(launch, "boundary_runner", return_value=["/py", "/r.py"]), \
                mock.patch.object(launch, "proof_verdict", return_value=ok), \
                mock.patch.object(recovery.boundary, "policy", return_value=required):
            with mock.patch("shepherdr_task.caller.caller", return_value="unplaced"):
                with self.assertRaises(Fail):
                    recovery.done(p)                        # sent over --on, or an agent's: refused
            with self.assertRaises(Fail):
                recovery.done(recovery.plan(self.spec(stopped=[])))   # Codex 1-3: a plan never applied
            with self.assertRaises(Fail) as e:
                recovery.done(p)
            self.assertIn("still to decide", str(e.exception))   # task 3
            recovery.decide(p, 3, "leave")
            with mock.patch.object(launch, "proof_verdict", return_value={"ok": False}):
                with self.assertRaises(Fail) as e:
                    recovery.done(p)
                self.assertIn("boundary", str(e.exception))
            self.assertTrue(os.path.isfile(hold))
            old = {**p, "spec": {**p["spec"], "channels": [{"name": "Stable", "task": self.channel("usage", 2)}]}}
            with self.assertRaises(Fail) as e:
                recovery.done(old)                          # Codex 4-4: the restored code has no `boundary`
            self.assertIn("Stable", str(e.exception))
            self.assertTrue(os.path.isfile(hold))
            with store.Store(store.locate(self.folder)) as s:   # Codex 1-6: the person pauses it during recovery
                a = s.data["automations"][0]
                a["paused"] = True
                a.pop("recovery_paused", None)
                s.dirty = True
            recovery.done(p)
        self.assertFalse(os.path.exists(hold))
        d = self.list_now()
        autos = {a["id"]: a for a in d["automations"]}
        self.assertEqual((autos[1]["paused"], autos[2]["paused"]), (True, True))   # the person's pauses stay
        self.assertEqual({t["id"]: t for t in d["tasks"]}[6]["state"], "queued")    # back in the queue

    # ---- tell ----------------------------------------------------------------------------------------------------

    def test_tell_gives_every_assistant_its_rows_once(self):
        p = self.applied()
        sent = []

        def http(method, path, body=None):
            if method == "GET":
                return {"version": 3, "value": {"spaces": [   # Codex 1-7: the service's document, as GET gives it
                    {"id": "dev", "name": "Dev", "folder": self.folder, "machine": None},
                    {"id": "home", "name": "Home", "folder": os.path.join(self.tmp, "home"), "machine": None},
                    {"id": "kin", "name": "Kin", "folder": "/srv/kin", "machine": "mini"}]}}
            sent.append(body)
            return {"ok": True}
        recovery.tell(p, http, home="home")
        self.assertEqual(sorted(b["chat"] for b in sent), ["p:dev", "p:home", "p:mini:kin"])
        dev = next(b for b in sent if b["chat"] == "p:dev")
        self.assertIn("pinned bar", dev["text"])
        self.assertIn("Jobs on", dev["text"])
        self.assertTrue(dev["cid"].startswith("recovery-"))
        home = next(b for b in sent if b["chat"] == "p:home")
        self.assertIn("pinned bar", home["text"])           # the home space's Assistant gets the whole list
        recovery.tell(p, http, home="home")
        self.assertEqual(len(sent), 3)                      # once per plan

    def test_a_send_the_service_refuses_is_said(self):
        p = self.applied()

        def http(method, path, body=None):
            if method == "GET":
                return {"version": 1, "value": {"spaces": [{"id": "dev", "folder": self.folder}]}}
            raise OSError("HTTP Error 500")
        with self.assertRaises(Fail) as e:
            recovery.tell(p, http)
        self.assertIn("dev", str(e.exception))


if __name__ == "__main__":
    unittest.main()
