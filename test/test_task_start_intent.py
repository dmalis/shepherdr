"""The start intent (layer 3d, docs/specs/layers/3d-start-intent.md): Start (`add --start`) adds and starts in one write;
Add for later (a plain `add`) records no intent, says who added it, and nothing starts it; the Start gate's first entry
refuses a first start nobody authorized. A real task list on disk in a throwaway store and git repo; the caller's
terminal is read through the in-memory herdr-core adapter; only the agent's launch (`begin`'s) is stood in for."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from memory_ports import MemoryCore

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import launch, launch_gate, queues, settings, start_after, start_gate, store, tick, vision_hold  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402

NOW = int(time.time() * 1000)


class StartIntent(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "app")
        os.makedirs(self.folder)
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder], check=True)
        subprocess.run(["git", "-C", self.folder, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "base"], check=True)
        self.started, self.clock, self.launch = [], None, None

        def begin(s, t, argv, space, parent=None, hold=None, **kw):
            # the gate's own entry, as the real begin() asks it first; then the launch, stood in for
            why = launch_gate.may_start(t)
            if why:
                raise Fail(why)
            if self.launch:
                self.launch()
            t["state"], t["started"] = "running", NOW
            for k in ("queue", "queued_at", "held", "scheduled_for"):
                t.pop(k, None)
            t.setdefault("agents", []).append({"address": "t9", "agent": "claude", "at": NOW})
            s.dirty = True
            self.started.append(s.ref(t))
            return t["agents"][-1]

        later = lambda: self.clock if self.clock is not None else int(time.time() * 1000)  # noqa: E731
        argv = lambda s, t, space, key=None: ["claude"]  # noqa: E731
        self.core = MemoryCore(terminals=[{"address": "t1", "labels": {"shepherdr.role": "coordinator"}},
                                          {"address": "t2", "labels": {"shepherdr.task": "APP-7"}}])
        self.switch(True)   # its plugin switch, start-intent (off by default until its Insiders proof)
        patches = [mock.patch.object(store, "STORE", os.path.join(self.tmp, "tasks")),
                   mock.patch.object(settings, "SETTINGS", os.path.join(self.tmp, "settings.json")),
                   mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "", "HC_TERMINAL_SOCKET": "",
                                                "SHEPHERDR_TASK_SETTINGS": os.path.join(self.tmp, "settings.json")}),
                   # the caller's terminal, read from the in-memory herdr-core (the provider stop's person check too)
                   mock.patch.object(launch, "caller_labels", lambda: (self.core.terminal(os.environ["HC_TERMINAL_ID"]) or {}).get("labels") or {}),
                   mock.patch.object(vision_hold, "by_person", lambda args=None: launch_gate.caller(args) == "person"),
                   mock.patch.object(start_gate, "begin", begin), mock.patch.object(tick, "begin", begin),
                   mock.patch.object(start_gate, "ensure_scheduler", lambda quiet=False: {}),
                   mock.patch.object(start_gate, "wake", lambda: None),
                   mock.patch.object(start_gate, "default_space", lambda: "sp1"),
                   mock.patch.object(start_gate, "caller_space", lambda: None),
                   mock.patch.object(start_gate, "worker_argv", argv), mock.patch.object(tick, "worker_argv", argv),
                   mock.patch.object(start_gate, "live_agents", lambda key: []),
                   mock.patch.object(queues, "machine_hold", lambda: None),
                   mock.patch.object(tick, "machine_hold", lambda: None),
                   mock.patch.object(tick, "now", later)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def switch(self, on, **more):
        with open(os.path.join(self.tmp, "settings.json"), "w") as f:
            json.dump({"everywhere": {"plugins_on": ["start-intent"] if on else []}, **more}, f)

    def run_cmd(self, fn, **kw):
        base = dict(folder=self.folder, json=True, id=None, title=None, prompt=None, prompt_file=None, here=False,
                    worktree=False, after=None, space=None, at=None, in_=None, agent=None, model=None, effort=None,
                    argv=None, parent=None, now=False, base=None, start_notes=None, finish_notes=None, set=None,
                    start=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            fn(argparse.Namespace(**{**base, **kw}))
        return json.loads(out.getvalue()) if kw.get("json", True) else out.getvalue()

    def add(self, title, **kw):
        return self.run_cmd(start_gate.cmd_add, title=title, here=True, **kw)

    def tick_at(self, ms):
        self.clock = ms
        report = {"started": [], "done": [], "attention": [], "fired": []}
        with store.Store(store.locate(self.folder)) as s:
            tick.tick_store(s, report)
        return [x["ref"] for x in report["started"]]

    def task(self, n):
        with store.Store(store.locate(self.folder), write=False) as s:
            return dict(s.find(n))

    def tasks(self):
        with store.Store(store.locate(self.folder), write=False) as s:
            return [dict(t) for t in s.data["tasks"]]

    # ---- Add for later: deep-modules.md's open item 1 ----

    def test_a_plain_add_starts_nothing(self):
        v = self.add("Later")
        for k in range(5):
            self.assertEqual(self.tick_at(NOW + k * 3600_000), [])
        t = self.task(v["ref"])
        self.assertEqual((t["state"], t.get("start_intent"), t["added_by"], self.started), ("todo", None, "person", []))
        self.assertIn("Not started: nothing starts it until a start", self.add("Also later", json=False))
        # Feedback f073dac835: an Assistant ran only add and told the person its worker would do it. Off, a plain add
        # starts nothing either, and says so, with the command that starts it
        self.switch(False)
        said = self.add("Off", json=False)
        self.assertIn("Not started: nothing starts it until a start (shepherdr-task start \"Off\", or add --start to "
                      "add and start in one).", said)
        self.assertEqual(self.task(said.split("commands only: ")[1].split(")")[0])["state"], "todo")

    def test_who_added_it(self):
        self.assertEqual(self.task(self.add("Mine")["ref"])["added_by"], "person")
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):
            self.assertEqual(self.task(self.add("The Assistant's")["ref"])["added_by"], "assistant")
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t2"}):
            self.assertEqual(self.task(self.add("A worker's")["ref"])["added_by"], "agent")
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):   # an agent's call sent on: its terminal lost
            self.assertEqual(self.task(self.add("Sent on", by_agent=True)["ref"])["added_by"], "agent")
        with mock.patch.object(start_gate.triage_fix, "adding", lambda: {"repo": "o/r", "issue": 5}):
            v = self.add("Triage's", start=True)
            self.assertEqual((self.task(v["ref"])["added_by"], self.task(v["ref"])["start_intent"]["by"]), ("triage", "triage"))

    def test_no_setting_makes_an_add_start(self):
        self.switch(True, tasks={"worktrees": False, "merge": "done", "review_rounds": 3, "decides": "assistant",
                                 "proof": False, "build_to_last": False}, automations={"enabled": False})
        v = self.add("Later")
        self.assertEqual(self.tick_at(NOW + 60_000), [])
        self.assertEqual((self.task(v["ref"])["state"], self.started), ("todo", []))
        self.add("Now", start=True)
        self.assertEqual(self.started, ["APP-2"])

    # ---- Start: add --start ----

    def test_add_start_adds_and_starts_with_one_command(self):
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):
            v = self.add("Go", start=True, parent="t1", space="sp2")
        t = self.task(v["ref"])
        self.assertEqual((self.started, t["state"], v["terminal"], v["started"]), (["APP-1"], "running", "t9", True))
        self.assertEqual((t["start_intent"]["when"], t["start_intent"]["by"], t["added_by"]), ("now", "assistant", "assistant"))
        self.assertRegex(self.add("Again", start=True, json=False), r'^"Again" added \(.*APP-2\)\. "Again" started: t9 in ')

    def test_the_task_and_its_intent_are_saved_before_the_launch(self):
        def killed():   # the launch, then the start's write is lost: the task is on disk already, never its key again
            on_disk.append([(t["state"], t["start_intent"]["when"]) for t in self.tasks()])
            raise KeyboardInterrupt
        on_disk, self.launch = [], killed
        with self.assertRaises(KeyboardInterrupt):
            self.add("Go", start=True)
        self.assertEqual(on_disk, [[("todo", "now")]])
        self.assertEqual(self.add("Next")["ref"], "APP-2")

    def test_a_failed_add_start_keeps_the_task_and_names_it(self):
        def broke():
            raise Fail("its agent's CLI isn't installed")
        self.launch = broke
        with self.assertRaises(Fail) as e:
            self.add("Go", start=True)
        self.assertIn("added (its key, for commands only: APP-1). It couldn't start: its agent's CLI isn't installed", str(e.exception))
        self.assertIn("shepherdr-task start APP-1", str(e.exception))
        t = self.task(1)
        self.assertEqual((t["state"], t["start_intent"]["when"]), ("todo", "now"))

    def test_add_start_with_after_waits_for_it(self):
        self.add("First")
        v = self.add("Second", start=True, after=["1"])
        t = self.task(v["ref"])
        self.assertEqual((t["state"], t["start_intent"]["when"], self.started), ("queued", "after", []))
        self.run_cmd(start_gate.cmd_start, id="1", now=True)
        with store.Store(store.locate(self.folder)) as s:
            s.find(1)["state"] = "done"
            s.dirty = True
        self.assertEqual(self.tick_at(NOW + 60_000), ["APP-2"])

    def test_a_refused_add_start_after_is_never_queued(self):
        self.add("First")
        with mock.patch.object(start_gate, "other_worktree", lambda s, folder: "/elsewhere"):
            with self.assertRaises(Fail):
                self.add("Second", start=True, after=["1"])
        t = self.task(2)   # kept To do with its intent: the scheduler never starts a start its checks refused
        self.assertEqual((t["state"], t["start_intent"]["when"], t.get("queue")), ("todo", "now", None))
        with store.Store(store.locate(self.folder)) as s:
            s.find(1)["state"] = "done"
            s.dirty = True
        self.assertEqual(self.tick_at(NOW + 60_000), [])

    def test_start_and_at_together_are_refused(self):
        with self.assertRaises(Fail):
            self.add("Go", start=True, in_="1h")
        self.assertEqual(self.tasks(), [])

    # ---- add --after, add --at, start ----

    def test_add_at_starts_nothing_before_its_time(self):
        v = self.add("Later", in_="2h")
        t = self.task(v["ref"])
        self.assertEqual((t["state"], t["start_intent"]["when"], t["start_intent"]["by"]), ("scheduled", "at", "person"))
        self.assertEqual((self.tick_at(NOW), self.tick_at(NOW + 3600_000), self.started), ([], [], []))
        self.assertEqual(self.tick_at(t["scheduled_for"] + 1000), ["APP-1"])

    def test_a_brief_of_only_shared_rules_is_refused(self):
        """dmalis/shepherdr#1176: a script left out a task's own text, and a brief holding only the rules every brief
        shares started anyway. Refused, nothing added; the same brief twice (a schedule's runs) and a short one are not."""
        rules = ("Work in your worktree only. Run the tests for what you touched, never the whole suite.\n\n"
                 "Nothing private in public text: no machine names, home paths or customer names. Commit as you go, "
                 "with clear messages, and stop what you started before ready.")
        self.add("Fix the login", prompt="Fix the login: the button does nothing on a phone.\n\n" + rules)
        with self.assertRaises(Fail) as e:
            self.add("Fix the signup", prompt=rules + "\n\n")
        self.assertIn('This brief has no words of its own: all of it is in the brief of "Fix the login"', str(e.exception))
        self.assertEqual([t["title"] for t in self.tasks()], ["Fix the login"])
        self.add("Fix the signup", prompt="Fix the signup: the email field.\n\n" + rules)
        self.add("Fix the signup again", prompt="Fix the signup: the email field.\n\n" + rules)   # the same brief
        self.add("Short", prompt="Fix the login")   # a short brief: may well be part of another
        self.assertEqual(len(self.tasks()), 4)

    def test_add_after_alone_records_no_intent(self):
        """dmalis/shepherdr#1176: add --after authorizes no work, as a plain add: To do, no intent, until a start, also
        once what it comes after is done. Its answer says so."""
        self.add("First")
        with store.Store(store.locate(self.folder)) as s:
            s.find(1).update(state="done", done_at=NOW)
            s.dirty = True
        v = self.add("Second", after=["1"])
        for k in range(3):
            self.assertEqual(self.tick_at(NOW + k * 3600_000), [])
        t = self.task(v["ref"])
        self.assertEqual((t["state"], t.get("start_intent"), self.started), ("todo", None, []))
        said = self.add("Third", after=["1"], json=False)
        self.assertIn("Not started: nothing starts it until a start (shepherdr-task start \"Third\", or add --start to add "
                      "and start in one), also once the tasks it comes after are done. Started, it waits for them and "
                      "then begins by itself.", said)
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):
            self.run_cmd(start_gate.cmd_start, id=v["ref"])
        self.assertEqual(self.started, [v["ref"]])

    def test_start_records_its_intent(self):
        self.add("Now")
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}):
            self.run_cmd(start_gate.cmd_start, id="1")
        self.assertEqual((self.task(1)["start_intent"]["when"], self.task(1)["start_intent"]["by"]), ("now", "assistant"))
        self.add("Later")
        self.run_cmd(start_gate.cmd_start, id="2", in_="1h")
        self.assertEqual((self.task(2)["state"], self.task(2)["start_intent"]["when"]), ("scheduled", "at"))
        self.assertEqual(self.started, ["APP-1"])

    def test_unschedule_drops_it(self):
        self.add("Later", in_="1h")
        self.run_cmd(start_gate.cmd_edit, id="1", at="", prompt=None, title=None, here=False, worktree=False)
        t = self.task(1)
        self.assertEqual((t["state"], t.get("start_intent")), ("todo", None))
        self.assertEqual(self.tick_at(NOW + 7200_000), [])

    # ---- the gate's first entry ----

    def test_begin_without_an_intent_is_refused(self):
        self.add("Later")
        with store.Store(store.locate(self.folder)) as s:
            t = s.find(1)
            with self.assertRaises(Fail) as e:
                REAL_BEGIN(s, t, ["claude"], "sp1")   # the real one: refused before it changes anything
            self.assertIn("added for later", str(e.exception))
            self.assertEqual((t["state"], t.get("started"), t.get("worktree")), ("todo", None, None))

    def test_switch_never_starts_a_task_added_for_later(self):
        self.add("Later")
        with mock.patch.object(start_gate, "refresh_sessions", lambda *a: None):
            with self.assertRaises(Fail) as e:
                self.run_cmd(start_gate.cmd_switch, id="1", keep=False, note=None, when_idle=False)
        self.assertIn("added for later", str(e.exception))
        self.assertEqual(self.task(1)["state"], "todo")

    def test_switched_off_the_gate_holds_nothing(self):
        self.add("Later")
        self.switch(False)
        self.assertIsNone(launch_gate.may_start(self.task(1)))
        self.switch(True)
        self.assertIn("added for later", launch_gate.may_start(self.task(1)))

    def test_an_older_queued_task_still_starts(self):
        self.add("Old")
        with store.Store(store.locate(self.folder)) as s:
            t = s.find(1)   # as a list from before this layer keeps it: queued, with no start_intent
            t["state"], t["queued_at"], t["queue"] = "queued", NOW, {"space": "sp1", "parent": None}
            t.pop("added_by")
            s.dirty = True
        self.assertEqual(self.tick_at(NOW + 1000), ["APP-1"])


REAL_BEGIN = start_gate.begin   # taken before any test stands in for its launch


if __name__ == "__main__":
    unittest.main()
