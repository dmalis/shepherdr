"""Schedules and queues: what starts a task on its own, when, and what holds it."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import time
import unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "mods", "tasks", "bin")
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402  (When main breaks: a base with no CI here)
from task_kit import SpaceCores, unmarked


class Scheduled(unittest.TestCase):
    """APP-38: a task that starts by itself at a time (--at "fri 8:15", --in 6h). A real task list on
    disk in a throwaway store and a throwaway git repo; only starting an agent, hc and the clock are faked."""

    def setUp(self):
        import argparse
        import contextlib
        import io
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        from cmdspace import commands
        import shepherdr_task.queues as queues
        import shepherdr_task.settings as settings
        import shepherdr_task.store as store
        import shepherdr_task.tick as tick
        from shepherdr_task.base import Fail
        self.commands, self.tick, self.store_mod, self.Fail = commands, tick, store, Fail
        self.argparse, self.io, self.redirect = argparse, io, contextlib.redirect_stdout
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "app")
        os.makedirs(self.folder)
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder], check=True)
        subprocess.run(["git", "-C", self.folder, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "base"], check=True)
        self.started, self.clock = [], None

        def begin(s, t, argv, space, parent=None, hold=None, **kw):
            t["state"], t["started"] = "running", 1
            for k in ("queue", "queued_at", "held", "scheduled_for"):
                t.pop(k, None)
            s.dirty = True
            self.started.append((s.ref(t), argv, space, parent))
            return {"address": "t9", "agent": "claude"}

        later = lambda: self.clock if self.clock is not None else int(__import__("time").time() * 1000)
        patches = [mock.patch.object(store, "STORE", os.path.join(self.tmp, "tasks")),
                   mock.patch.object(settings, "SETTINGS", os.path.join(self.tmp, "settings.json")),
                   mock.patch.dict(os.environ, {"HC_TERMINAL_ID": ""}),
                   mock.patch.object(commands, "begin", begin), mock.patch.object(tick, "begin", begin),
                   mock.patch.object(commands, "ensure_scheduler", lambda quiet=False: {}),
                   mock.patch.object(commands, "default_space", lambda: "sp1"),
                   mock.patch.object(commands, "caller_space", lambda: None),
                   mock.patch.object(commands, "worker_argv", lambda s, t, space, key=None: ["claude"]),
                   mock.patch.object(tick, "worker_argv", lambda s, t, space, key=None: ["claude"]),
                   mock.patch.object(commands, "live_agents", lambda key: []), mock.patch.object(commands, "task_agents", lambda key: ([], [])),
                   mock.patch.object(queues, "machine_hold", lambda: None),
                   mock.patch.object(tick, "machine_hold", lambda: None),
                   mock.patch.object(tick, "now", later)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_cmd(self, fn, **kw):
        base = dict(folder=self.folder, json=True, id=None, title=None, prompt=None, prompt_file=None, here=False,
                    worktree=False, after=None, space=None, at=None, in_=None, agent=None, model=None, effort=None,
                    argv=None, parent=None, now=False, base=None, start_notes=None, finish_notes=None, set=None)
        args = self.argparse.Namespace(**{**base, **kw})
        out = self.io.StringIO()
        with self.redirect(out):
            fn(args)
        return json.loads(out.getvalue())

    def add(self, title, **kw):
        return self.run_cmd(self.commands.cmd_add, title=title, **kw)

    def tick_at(self, ms):
        """One tick at that moment, the list read fresh from disk (as after a restart)."""
        self.clock = ms
        report = {"started": [], "done": [], "attention": [], "fired": []}
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.tick.tick_store(s, report)
        return [x["ref"] for x in report["started"]]

    def task(self, n):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return dict(s.find(n))

    def test_start_keeps_a_scheduled_time_and_records_the_plan(self):
        v = self.add("Later", here=True, in_="1h")
        at = self.task(v["ref"])["scheduled_for"]
        self.run_cmd(self.commands.cmd_start, id=v["ref"], parent="t8", space="sp2")
        t = self.task(v["ref"])
        self.assertEqual((t["state"], t["scheduled_for"], t["queue"]["space"], t["queue"]["parent"]),
                         ("scheduled", at, "sp2", "t8"))
        self.assertEqual(self.started, [])
        self.run_cmd(self.commands.cmd_start, id=v["ref"], now=True)
        self.assertEqual(self.started[-1][2:], ("sp2", "t8"))
        self.assertNotIn("scheduled_for", self.task(v["ref"]))

    def test_parsing_absolute_relative_and_refused(self):
        import datetime
        from shepherdr_task.when import parse_at, parse_in, when_from
        thu = int(datetime.datetime(2026, 11, 5, 10, 0).timestamp() * 1000)  # a Thursday, 10:00
        at = lambda words: datetime.datetime.fromtimestamp(parse_at(words, thu) / 1000).strftime("%a %Y-%m-%d %H:%M")
        self.assertEqual(at("2026-11-06 09:00"), "Fri 2026-11-06 09:00")
        self.assertEqual(at("tomorrow 9:00"), "Fri 2026-11-06 09:00")
        self.assertEqual(at("fri 8:15"), "Fri 2026-11-06 08:15")
        self.assertEqual(at("thu 9:00"), "Thu 2026-11-12 09:00")  # passed today: next week's
        self.assertEqual(at("today 18:00"), "Thu 2026-11-05 18:00")
        self.assertEqual(at("9:00"), "Fri 2026-11-06 09:00")  # a bare time: the next one
        self.assertEqual(at("next friday at 5:30 pm"), "Fri 2026-11-06 17:30")
        self.assertEqual([parse_in(x) // 60000 for x in ("6h", "90m", "2 days", "6 hours", "1h 30m", "in 6 hours")],
                         [360, 90, 2880, 360, 90, 360])
        for words in ("soon", "tomorrow", "blah 9:00", "25:00", "2026-02-30 9:00", "2026-11-06"):
            with self.assertRaises(self.Fail, msg=words) as e:
                parse_at(words, thu)
            self.assertRegex(str(e.exception), r"tomorrow 9:00|No such date|2026-11-06 09:00")
        for words in ("6", "soon", "6 parsecs", ""):
            with self.assertRaises(self.Fail, msg=words) as e:
                parse_in(words)
            self.assertTrue("6h" in str(e.exception) or "how long" in str(e.exception), str(e.exception))
        with self.assertRaises(self.Fail):
            when_from("2020-01-01 09:00", None)  # passed
        self.assertEqual(when_from("in 6 hours", None, thu), thu + 6 * 3600000)  # a span where a time goes: from now
        with self.assertRaises(self.Fail) as e:
            when_from("whenever", None, thu)
        self.assertIn('"tomorrow 9:00"', str(e.exception))
        with self.assertRaises(self.Fail):
            self.add("Both", at="18:00", in_="6h")  # one or the other (argparse refuses it too)

    def test_automations_once_takes_the_same_words(self):
        import datetime
        from shepherdr_task.automations import parse_every
        r = parse_every("once tomorrow 9:00")
        tomorrow = datetime.date.today() + datetime.timedelta(days=1)
        self.assertEqual(r, {"text": "once tomorrow 9:00", "kind": "once", "at": f"{tomorrow:%Y-%m-%d} 09:00"})
        self.assertEqual(parse_every("once 2026-11-05 9:00")["at"], "2026-11-05 09:00")
        with self.assertRaises(self.Fail):
            parse_every("once whenever")

    def test_it_starts_on_time_not_before(self):
        import time
        v = self.add("Nightly cleanup", in_="6h")
        self.assertEqual(v["status"], "scheduled")
        self.assertEqual(v["status_text"], "Scheduled")
        self.assertRegex(v["why"], r"^Starts (Today|Tomorrow) \d+:\d\d \(in (5h \d+m|6h)\)$")
        due = v["scheduled_for"]
        self.assertAlmostEqual(due, time.time() * 1000 + 6 * 3600000, delta=5000)
        self.assertEqual(self.tick_at(due - 60000), [])
        self.assertEqual(self.task(1)["state"], "scheduled")
        self.assertEqual(self.tick_at(due + 1000), ["APP-1"])
        self.assertEqual(self.started, [("APP-1", ["claude"], "sp1", None)])  # the space it was added in
        t = self.task(1)
        self.assertEqual(t["state"], "running")
        self.assertNotIn("scheduled_for", t)
        self.assertEqual(self.tick_at(due + 20000), [])  # once

    def test_a_time_passed_while_the_machine_was_off_starts_once(self):
        v = self.add("Report", at="2099-01-01 09:00")
        self.assertEqual(v["status"], "scheduled")
        # The machine was off on the day: the first tick after (a fresh read of the list) starts it.
        a_day_late = v["scheduled_for"] + 86400000
        self.assertEqual(self.tick_at(a_day_late), ["APP-1"])
        self.assertEqual(self.tick_at(a_day_late + 15000), [])
        self.assertEqual(len(self.started), 1)

    def test_any_number_run_at_once(self):
        """3.2: no "Tasks at once". A stored tasks.max_running is ignored: a task starts the moment it is asked to."""
        import shepherdr_task.settings as settings
        with open(settings.SETTINGS, "w") as f:
            json.dump({"everywhere": {"tasks": {"max_running": 1}}}, f)
        self.add("Busy one")
        self.run_cmd(self.commands.cmd_start, id="1", now=False)
        self.add("Another")
        out = self.run_cmd(self.commands.cmd_start, id="2", now=False)
        self.assertNotIn("queued", out)
        self.assertEqual(self.task(2)["state"], "running")
        v = self.add("Later", in_="1h")
        self.assertEqual(self.tick_at(v["scheduled_for"] + 1000), ["APP-3"])
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.assertFalse(hasattr(s, "max_running"))

    def test_after_and_a_time_start_when_both_hold(self):
        self.add("First")
        v = self.add("Second", in_="1h", after="1")
        due = v["scheduled_for"]
        self.assertEqual(v["status"], "scheduled")
        self.assertEqual(self.tick_at(due + 1000), [])  # its time came, SHEP-1 isn't done
        self.assertEqual(self.task(2)["state"], "queued")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1)["state"] = "done"
            s.dirty = True
        self.assertEqual(self.tick_at(due + 20000), ["APP-2"])
        # the other way round: done first, then its time
        self.add("Third")
        v = self.add("Fourth", in_="2h", after="3")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(3)["state"] = "done"
            s.dirty = True
        self.assertEqual(self.tick_at(v["scheduled_for"] - 60000), [])
        self.assertEqual(self.tick_at(v["scheduled_for"] + 1000), ["APP-4"])

    def test_start_at_now_reschedule_and_unschedule(self):
        self.add("Deploy")
        v = self.run_cmd(self.commands.cmd_start, id="1", at="2099-01-01 09:00", agent=None)
        self.assertEqual((v["status"], v["queue"]["space"]), ("scheduled", "sp1"))
        v = self.run_cmd(self.commands.cmd_edit, id="1", in_="3h")
        self.assertEqual(v["status"], "scheduled")
        self.assertEqual(v["queue"]["argv"], ["claude"])  # what start would use, kept
        v = self.run_cmd(self.commands.cmd_edit, id="1", at="")
        self.assertEqual(v["status"], "todo")
        self.assertNotIn("scheduled_for", v)
        self.run_cmd(self.commands.cmd_edit, id="1", at="tomorrow 9:00")
        self.assertEqual(self.task(1)["state"], "scheduled")
        v = self.run_cmd(self.commands.cmd_start, id="1", now=True)
        self.assertEqual(v["state"], "running")
        self.assertEqual([x[0] for x in self.started], ["APP-1"])
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_edit, id="1", in_="1h")  # started: too late
        with self.assertRaises(self.Fail):
            self.add("Typo", at="fry 9:00")


class DoubleStart(unittest.TestCase):
    """#1053: a queued task started by the tick, then by an explicit start (or a message) a moment
    later, while its new agent still shows its shell: one agent, never two. Scheduled's real store."""
    run_cmd, add, tick_at, task = Scheduled.run_cmd, Scheduled.add, Scheduled.tick_at, Scheduled.task

    def setUp(self):
        Scheduled.setUp(self)
        import time
        from unittest import mock

        def begin(s, t, argv, space, parent=None, hold=None, **kw):
            t["state"], t["started"] = "running", 1
            for k in ("queue", "queued_at", "held", "scheduled_for"):
                t.pop(k, None)
            t.setdefault("agents", []).append({"address": f"t{len(self.started) + 44}", "agent": "claude", "at": int(time.time() * 1000)})
            s.dirty = True
            self.started.append(s.ref(t))
            return t["agents"][-1]
        for mod in (self.commands, self.tick):
            p = mock.patch.object(mod, "begin", begin)
            p.start()
            self.addCleanup(p.stop)

    def test_start_right_after_the_queue_started_it(self):
        self.add("First")
        self.add("Second", after="1")
        self.run_cmd(self.commands.cmd_start, id="2")
        self.assertEqual(self.task(2)["state"], "queued")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1)["state"] = "done"  # its dependency cleared
            s.dirty = True
        self.assertEqual(self.tick_at(int(__import__("time").time() * 1000)), ["APP-2"])
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_start, id="2")
        self.assertIn("already running (t44)", str(e.exception))
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_resume, id="2")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            with self.assertRaises(self.Fail):
                self.commands.tell(s, s.find(2), "a note", None)
        self.assertEqual((self.started, len(self.task(2)["agents"])), (["APP-2"], 1))

    def test_an_agent_gone_long_after_can_start_again(self):
        self.add("Only")
        self.run_cmd(self.commands.cmd_start, id="1", now=True)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1)["agents"][-1]["at"] -= self.commands.STARTING_MS + 1000
            s.dirty = True
        self.run_cmd(self.commands.cmd_start, id="1", now=True)
        self.assertEqual(len(self.task(1)["agents"]), 2)

    def hold_list(self):
        import fcntl
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            lock = os.path.join(self.store_mod.STORE, "." + os.path.basename(s.path) + ".lock")
        held = open(lock, "a")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX)
        return held

    def test_reads_never_wait_for_a_busy_list_and_a_status_is_kept(self):
        """#1130: the scheduler (or any slow command) holding the list's lock kept show, list and status waiting for
        minutes. Reads go on at once (saves replace the list whole). #1490: a status gives up waiting after a short
        while but is never dropped: kept aside, the list's next holder puts the newest one on its task."""
        import fcntl
        import time
        from unittest import mock
        self.add("Busy")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1)["state"] = "running"
            s.dirty = True
        held = self.hold_list()
        t = time.time()
        self.assertEqual(self.task(1)["title"], "Busy")
        shown = self.run_cmd(self.commands.cmd_show, id="1")
        self.assertEqual(shown["title"], "Busy")
        listed = self.run_cmd(self.commands.cmd_list, all=False, archived=False)
        self.assertIn("Busy", json.dumps(listed))
        self.assertLess(time.time() - t, 5)
        with mock.patch.object(self.commands, "STATUS_WAIT", 0.3):
            first = self.run_cmd(self.commands.cmd_status, id="1", text="Reading the code", done=10, left="20m")
            second = self.run_cmd(self.commands.cmd_status, id="1", text="Writing the fix", done=40, left="10m")
        self.assertTrue(first["queued"] and second["queued"])
        self.assertEqual(second["progress"]["text"], "Writing the fix")
        self.assertNotIn("progress", self.task(1))  # not on the list while it's held
        fcntl.flock(held, fcntl.LOCK_UN)
        # the next holder (the scheduler's next pass, any command) puts the newest one on: nothing was lost
        with self.store_mod.Store(self.store_mod.locate(self.folder)):
            pass
        self.assertEqual((self.task(1)["progress"]["text"], self.task(1)["progress"]["done"]), ("Writing the fix", 40))
        # and only once: a newer status said directly isn't replaced by a stale one
        direct = self.run_cmd(self.commands.cmd_status, id="1", text="Running the tests", done=80, left="5m")
        self.assertNotIn("queued", direct)
        with self.store_mod.Store(self.store_mod.locate(self.folder)):
            pass
        self.assertEqual(self.task(1)["progress"]["text"], "Running the tests")
        # free again: a read that learns something saves it, as before
        with self.store_mod.Store(self.store_mod.locate(self.folder), write="try") as s:
            self.assertTrue(s.write)

    def test_a_queued_status_for_a_task_not_at_work_is_refused(self):
        """#1490: the queue keeps only what a free list would have taken."""
        from unittest import mock
        self.add("Idle")
        self.hold_list()
        with mock.patch.object(self.commands, "STATUS_WAIT", 0.3), self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_status, id="1", text="Working", done=None, left=None)
        self.assertIn("isn't being worked on", str(e.exception))

    # dmalis/shepherdr#474 ("Kept status survives a crash"): a kept status line says it was kept, and stays on disk
    # until the save that puts it on its task

    def kept_files(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            d = self.store_mod.progress_dir(s.path)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def working(self, title="Kept"):
        self.add(title)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1)["state"] = "running"
            s.dirty = True

    def keep(self, text):
        """A status said while the list is held: kept for its next holder."""
        import fcntl
        import time
        from unittest import mock
        held = self.hold_list()
        time.sleep(0.002)  # a later `set` than the last line's
        with mock.patch.object(self.commands, "STATUS_WAIT", 0.2):
            r = self.run_cmd(self.commands.cmd_status, id="1", text=text, done=50, left="5m")
        fcntl.flock(held, fcntl.LOCK_UN)
        self.assertTrue(r["queued"])

    def crash_holder(self, at="replace"):
        """A holder that dies between claiming the kept lines and saving the list (its process gone, as in a crash), or
        with at="remove", after the save but before it let the claimed files go."""
        from unittest import mock
        pid = os.fork()
        if pid == 0:
            try:
                with mock.patch.object(self.store_mod.os, at, lambda *a: os._exit(9)):
                    with self.store_mod.Store(self.store_mod.locate(self.folder)):
                        pass
            finally:
                os._exit(1)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 9, "the holder died inside its save")

    def test_a_busy_list_says_the_status_was_kept(self):
        """The note reads as kept, never as a refusal, so a worker never runs it again by hand; the command succeeds."""
        from unittest import mock
        self.working()
        self.hold_list()
        out = self.io.StringIO()
        with mock.patch.object(self.commands, "STATUS_WAIT", 0.2), self.redirect(out):
            self.commands.cmd_status(self.argparse.Namespace(folder=self.folder, json=False, id="1", text="Fixing it",
                                                             done=40, left="10m"))
        said = out.getvalue()
        self.assertIn('"Kept": Fixing it · 40% · ~10m left. Kept: it shows on the task once the task list is free, '
                      "within a minute. Nothing to rerun.", said)
        self.assertNotIn("busy", said)
        self.assertEqual(len(self.kept_files()), 1)

    def test_a_crash_before_the_save_keeps_the_line_and_the_next_holder_puts_it_on_once(self):
        self.working()
        self.keep("Writing the fix")
        self.crash_holder()
        # claimed, not lost: its .taking file is still there, and the list never got it
        [left] = self.kept_files()
        self.assertTrue(left.endswith(".taking"), left)
        self.assertNotIn("progress", self.task(1))
        # the next holder (the scheduler's next pass, any command) takes it again
        with self.store_mod.Store(self.store_mod.locate(self.folder)):
            pass
        self.assertEqual((self.task(1)["progress"]["text"], self.task(1)["progress"]["done"]), ("Writing the fix", 50))
        self.assertEqual(self.kept_files(), [])
        # once: a newer status said directly isn't replaced by it later
        self.run_cmd(self.commands.cmd_status, id="1", text="Running the tests", done=80, left="2m")
        with self.store_mod.Store(self.store_mod.locate(self.folder)):
            pass
        self.assertEqual(self.task(1)["progress"]["text"], "Running the tests")

    def test_a_newer_kept_line_wins_over_a_leftover_one(self):
        self.working()
        self.keep("Reading the code")
        self.crash_holder()
        self.keep("Writing the fix")
        self.assertEqual(len(self.kept_files()), 2)  # the leftover and the newer one
        with self.store_mod.Store(self.store_mod.locate(self.folder)):
            pass
        self.assertEqual(self.task(1)["progress"]["text"], "Writing the fix")
        self.assertEqual(self.kept_files(), [])

    def test_a_crash_after_the_save_never_applies_the_line_again(self):
        """A leftover its task already shows was saved: let go, never put on again over what its line got since."""
        self.working()
        self.keep("Writing the fix")
        self.crash_holder(at="remove")
        [left] = self.kept_files()
        self.assertTrue(left.endswith(".taking"), left)
        self.assertEqual(self.task(1)["progress"]["text"], "Writing the fix")
        # its line moved on since (a pause is noted on it), with the same `set`
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1)["progress"]["paused_at"] = 123
            s.dirty = True
        self.assertEqual(self.kept_files(), [])  # that save was the next holder
        self.assertEqual((self.task(1)["progress"]["text"], self.task(1)["progress"].get("paused_at")), ("Writing the fix", 123))

    def test_a_status_said_directly_wins_over_an_older_leftover(self):
        self.working()
        self.keep("Reading the code")
        self.crash_holder()
        # the direct status's own save is the next holder: the leftover is older, so it's let go, not shown
        self.run_cmd(self.commands.cmd_status, id="1", text="Running the tests", done=80, left="2m")
        self.assertEqual(self.task(1)["progress"]["text"], "Running the tests")
        self.assertEqual(self.kept_files(), [])

    def test_the_scheduler_asks_github_with_the_list_free(self):
        """#1490: the scheduler held the list across a few gh calls per Ready task (seconds each on a busy machine),
        and agents' status lines gave up behind it. GitHub is asked first with the list let go: a status said
        meanwhile lands at once, and the tick then uses that answer without asking again."""
        import fcntl
        from unittest import mock
        self.add("Ready one")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(1)
            t.update(state="ready", worktree=self.folder, mode="worktree", branch="b",
                     pr={"number": 7, "repo": "o/r", "checked": 0})
            s.dirty = True
        asked, said = [], []
        view = {"state": "OPEN", "statusCheckRollup": [], "headRefOid": "abc"}

        def pr_view(t):
            lock = os.path.join(self.store_mod.STORE, "." + os.path.basename(s.path) + ".lock")
            with open(lock, "a") as f:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises if the list were held
                fcntl.flock(f, fcntl.LOCK_UN)
            said.append(self.run_cmd(self.commands.cmd_status, id="1", text="Answering a review", done=90, left="2m"))
            asked.append(t["pr"]["number"])
            return view

        with mock.patch.object(self.tick, "pr_view", pr_view), \
                mock.patch.object(self.tick.ghnews_mod, "pr_comments", lambda *a: []), \
                self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            found = self.tick.prefetch(s)
            with self.tick.answered(found):
                got = self.tick.answer("view", "o/r", 7)
                self.assertIs(self.tick.answer("view", "o/r", 7), self.tick._ASK)  # used once
        self.assertEqual((asked, got), ([7], view))
        self.assertNotIn("queued", said[0])
        self.assertEqual(self.task(1)["progress"]["text"], "Answering a review")

    def test_a_here_start_in_another_worktree_is_refused(self):
        """#1210: start --here --folder <a worktree of the repo> ran in the repo's own folder, on another branch. It
        says so and starts nothing; the repo's own folder (or a folder in it) still starts --here."""
        wt = os.path.join(self.tmp, "app-wt")
        subprocess.run(["git", "-C", self.folder, "worktree", "add", "-q", "-b", "feat", wt], check=True)
        self.add("Go on there", folder=wt)
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_start, id="1", here=True, folder=wt, now=True)
        self.assertIn(f"{os.path.realpath(wt)} is another worktree of", str(e.exception))
        self.assertIn("without --here", str(e.exception))
        self.assertEqual((self.started, self.task(1)["state"]), ([], "todo"))
        os.makedirs(os.path.join(self.folder, "web"))
        self.run_cmd(self.commands.cmd_start, id="1", here=True, folder=os.path.join(self.folder, "web"), now=True)
        self.assertEqual(self.started, ["APP-1"])


class Next32(unittest.TestCase):
    """3.2's task engine on Scheduled's real store (a throwaway folder and task list, agents and hc faked)."""
    run_cmd, tick_at, task = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task

    def add(self, title, **kw):
        # in the folder itself: no real worktree is made for a faked start
        return Scheduled.add(self, title, **({"here": True, **kw} if not kw.get("worktree") else kw))

    def setUp(self):
        Scheduled.setUp(self)
        from unittest import mock
        import shepherdr_task.agents as agents
        import shepherdr_task.output as output
        self.mock, self.agents = mock, agents
        self.live, self.hc = [], []

        def run(args, **kw):
            self.hc.append(list(args))
            out = json.dumps({"key": "esc", "outcome": "stopped"}) if args[:2] == ["hc", "interrupt"] else ""
            return subprocess.CompletedProcess(args, 0, out, "")
        for mod, name, value in ((self.commands, "live_agents", lambda key: list(self.live)), (self.commands, "task_agents", lambda key: (list(self.live), [])), (self.commands, "detail", lambda k: k),
                                 (self.commands, "run", run), (agents, "held_ask", lambda a: None), (agents, "startup_asked", lambda live, task=None: None),
                                 (output, "subagents", lambda key: []), (self.commands, "refresh_sessions", lambda *a, **k: None),
                                 (self.commands, "task_tabs", lambda s, t: []), (agents, "own_work", lambda *a, **k: False)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def agent(self, status="working", turn=3, address="t9", **more):
        k = {"address": address, "state": "live", "agent": "claude", "foreground": {"name": "claude", "pid": 7}, "turn": turn,
             "status": {"state": status}, "status_ms": 1, "labels": {"shepherdr.task": "x"}, **more}
        self.live[:] = [k]
        return k

    def begun(self, title="Fix login", **kw):
        self.add(title, **kw)
        self.run_cmd(self.commands.cmd_start, id="1", now=True)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1)["agents"] = [{"address": "t9", "agent": "claude", "argv": ["claude"], "at": 1, "session": "S1"}]
            s.dirty = True

    def change(self, n=1, **fields):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(n).update(fields)
            s.dirty = True

    def listed(self):
        return {v["id"]: v for v in self.run_cmd(self.commands.cmd_list, all=False, archived=False)["tasks"]}

    # ---- Stop is a pause (step 39) ----

    def test_stop_pauses_and_the_next_message_carries_on(self):
        self.begun()
        self.agent("working", turn=3)
        v = self.run_cmd(self.commands.cmd_stop, id="1")
        self.assertEqual(self.hc, [["hc", "interrupt", "t9", "--json"]])  # like pressing Esc: nothing killed, nothing removed
        self.assertEqual((v["state"], v["stopped"]), ("running", [{"address": "t9", "ok": True, "outcome": "stopped"}]))
        t = self.task(1)
        self.assertEqual((t["stopped_by"], t["stopped_why"], t["stopped_turns"]), ("you", "Stopped by you.", {"t9": 3}))
        self.agent("idle", turn=4)  # its interrupted turn ended
        self.change(stopped_turns={"t9": 4})
        v = self.listed()[1]
        self.assertEqual((v["status"], v["needs"], v["stopped_by"], v["stopped_why"]), ("needs", "stopped", "you", "Stopped by you."))
        v = self.run_cmd(self.commands.cmd_show, id="1")
        self.assertEqual((v["status"], v["stopped_by"]), ("needs", "you"))
        # their next message (sent straight to its agent, as the app does): it is at work again, no longer stopped
        self.agent("working", turn=4)
        v = self.listed()[1]
        self.assertEqual((v["status"], v.get("stopped_by")), ("working", None))
        import shepherdr_task.tick as tick
        report = {}
        with self.mock.patch.object(tick, "live_agents", lambda key: list(self.live)), self.mock.patch.object(tick, "detail", lambda k: k), \
                self.mock.patch.object(tick, "store_files", lambda *a: self.store_mod.store_files()), \
                self.mock.patch.object(tick, "now", lambda: self.task(1)["stopped_at"] + 60000):
            tick.stopped_pass(report)
        self.assertNotIn("stopped_by", self.task(1))

    def test_a_conflict_found_while_paused_stays_on_it_till_it_resumes(self):
        """dmalis/shepherdr#756: its pull request's poll found a conflict while the person paused it: no news to its
        Assistant and no new wait (the Stop comes first); once resumed, the conflict is a wait as ever."""
        import shepherdr_task.news as news
        import shepherdr_task.wait_record as wr
        self.begun()
        self.agent("idle", turn=4)
        self.change(stopped_by="you", stopped_why="Stopped by you.", stopped_at=1, stopped_turns={"t9": 4},
                    attention="It conflicts with main", attention_at=1)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(1)
            v, event, _ = news.news_state(s, t, list(self.live))
            self.assertEqual((v["needs"], v.get("stopped_by"), event), ("stopped", "you", None))
            self.assertIsNone(wr.inferred(v))  # nothing for the wait tracker to record
            self.commands.clear_stopped(t)  # resumed
            v, event, _ = news.news_state(s, t, list(self.live))
            self.assertEqual((v["needs"], event, wr.inferred(v)), ("attention", "waiting", "attention"))

    def test_a_quick_turn_between_looks_still_clears_it(self):
        self.begun()
        self.agent("idle", turn=4)
        self.change(stopped_by="you", stopped_why="Stopped by you.", stopped_at=1, stopped_turns={"t9": 4})
        self.assertEqual(self.listed()[1]["stopped_by"], "you")
        self.agent("idle", turn=5)  # answered their message and went quiet again before anything looked
        v = self.listed()[1]
        self.assertNotIn("stopped_by", v)
        self.assertEqual(v["needs"], "reply")

    def test_stop_refuses_what_isnt_running(self):
        self.add("Later")
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_stop, id="1")
        self.assertIn("nothing to stop", str(e.exception))
        self.begun()
        self.live[:] = []
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_stop, id="1")
        self.assertIn("no agent at work", str(e.exception))
        self.assertEqual(self.hc, [])

    def test_no_on_the_folder_trust_screen_stops_it_saying_why(self):
        """#1441: the person's No on its CLI's folder-trust screen (its agent exited): stopped by them, saying why,
        nothing interrupted, never left looking like an agent that vanished; still stopped once the tick looks."""
        self.begun()
        self.live[:] = []
        self.change(trust_ask="t9")
        v = self.run_cmd(self.commands.cmd_stop, id="1", untrusted=True)
        self.assertEqual(self.hc, [])
        t = self.task(1)
        self.assertEqual((t["stopped_by"], t["stopped_why"]), ("you", "You didn't trust its folder, so it didn't start."))
        self.assertNotIn("trust_ask", t)
        self.assertEqual((v["status"], v["needs"], v["stopped_why"]), ("needs", "stopped", "You didn't trust its folder, so it didn't start."))
        import shepherdr_task.tick as tick
        with self.mock.patch.object(tick, "live_agents", lambda key: []), self.mock.patch.object(tick, "detail", lambda k: k), \
                self.mock.patch.object(tick, "store_files", lambda *a: self.store_mod.store_files()), \
                self.mock.patch.object(tick, "now", lambda: self.task(1)["stopped_at"] + 60000):
            tick.stopped_pass({})
        self.assertEqual(self.task(1)["stopped_why"], "You didn't trust its folder, so it didn't start.")

    # ---- Stopped, never restarted (step 38) ----

    def stopped_pass(self, log_rows=None):
        import shepherdr_task.tick as tick
        log = os.path.join(self.tmp, "S1.jsonl")
        with open(log, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in log_rows or []))
        report = {}
        with self.mock.patch.object(tick, "live_agents", lambda key: list(self.live)), self.mock.patch.object(tick, "detail", lambda k: k), \
                self.mock.patch.object(tick, "store_files", lambda *a: self.store_mod.store_files()), \
                self.mock.patch.object(tick, "agent_log", lambda t, address=None: log), \
                self.mock.patch.object(tick, "held_ask", lambda a: None), self.mock.patch.object(tick, "starting", lambda t: False):
            tick.stopped_pass(report)
        return report

    def cut(self, text, status=0, code=""):
        return [{"type": "user", "message": {"role": "user", "content": "go on"}, "timestamp": "2026-11-22T10:00:00Z"},
                {"type": "assistant", "isApiErrorMessage": True, "uuid": "u1", "timestamp": "2026-11-22T10:01:00Z", "error": code,
                 "apiErrorStatus": status, "message": {"content": [{"type": "text", "text": text}]}}]

    def test_a_crashed_agent_stops_its_task(self):
        self.begun()
        self.live[:] = []  # its terminal is gone
        self.assertEqual(self.stopped_pass()["stopped"], [{"task": "APP-1", "by": "error", "why": "Its agent is no longer running."}])
        t = self.task(1)
        self.assertEqual((t["stopped_by"], t["stopped_why"]), ("error", "Its agent is no longer running."))
        v = self.listed()[1]
        self.assertEqual((v["status"], v["needs"], v["stopped_by"], v["stopped_why"]), ("needs", "stopped", "error", "Its agent is no longer running."))
        self.assertEqual(self.hc, [])  # nothing typed, sent or started
        # a shell left where the agent ran (a reboot) is no agent either
        self.agent("idle", foreground={"name": "bash", "pid": 3, "argv": ["/bin/bash"]}, agent="bash")
        self.assertEqual(self.listed()[1]["stopped_by"], "error")

    def test_an_agent_that_exits_before_it_starts_keeps_what_it_said(self):
        """dmalis/shepherdr#560 (its review): its CLI exited on a startup error, its terminal back at the shell the
        launch ends in: the task said only "Agent stopped". Now it says what the agent said last, read once, no keys."""
        import shepherdr_task.tick as tick
        self.begun()
        screen = ["Error: invalid config: unknown field `modle` in ~/.x/config.toml\n\n➜  shop git:(main) \n\n"]
        reads = []

        def run(argv, **k):
            reads.append(argv)
            return subprocess.CompletedProcess(argv, 0, screen[0], "")

        def pass_():
            report = {}
            with self.mock.patch.object(tick, "live_agents", lambda key: list(self.live)), self.mock.patch.object(tick, "detail", lambda k: k), \
                    self.mock.patch.object(tick, "store_files", lambda *a: self.store_mod.store_files()), \
                    self.mock.patch.object(tick, "starting", lambda t: False), self.mock.patch.object(tick, "run", run):
                tick.stopped_pass(report)
            return report
        shell = {"name": "zsh", "pid": 3, "argv": ["zsh", "-i"]}
        self.agent(None, turn=0, foreground=shell)
        why = "Agent exited before it started: Error: invalid config: unknown field `modle` in ~/.x/config.toml"
        self.assertEqual(pass_()["stopped"], [{"task": "APP-1", "by": "error", "why": why}])
        v = self.listed()[1]
        self.assertEqual((v["status"], v["needs"], v["why"]), ("needs", "stopped", why))
        self.assertEqual([a[:2] for a in reads], [["hc", "read"]])
        # the final check's case: a two-line prompt is no error either
        from shepherdr_task.agents import exit_line
        # round 2's case: the launch's mark line sits between what it said and the shell's prompt, however many lines
        # that prompt has and with no blank line before it
        from unittest import mock
        from shepherdr_task import launch
        self.assertEqual(exit_line(f"Error: invalid config: unknown field modle\n{launch.EXITED_MARK}\nshop on main\n❯ \n"),
                         "Error: invalid config: unknown field modle")
        self.assertEqual(exit_line(f"Error: x\n\nsee the docs\n{launch.EXITED_MARK}\n\nshop\non main\n❯ "), "see the docs")
        self.assertEqual(exit_line(f"{launch.EXITED_MARK}\nshop on main\n❯ "), "")
        # every launch through a shell prints it after its agent, on a line of its own, before the shell's prompt
        with mock.patch.dict(os.environ, {"SHELL": "/bin/zsh"}):
            self.assertIn(f'"$@"; printf "\\n%s\\n" "{launch.EXITED_MARK}"; exec "$0" -i', launch.in_shell(["claude"]))
        with mock.patch.dict(os.environ, {"SHELL": "/usr/bin/fish"}):
            self.assertTrue(launch.in_shell(["claude"])[2].endswith(f"; printf '\\n%s\\n' '{launch.EXITED_MARK}'; exec fish -i"))
        # the final check's case: an error with no newline at its end still has the mark below it, run for real by sh
        with mock.patch.dict(os.environ, {"SHELL": "/bin/sh"}):
            sh = launch.in_shell(["printf", "Error: no newline"])
        out = subprocess.run(["sh", "-c", sh[2].replace('; exec "$0" -i', ""), *sh[3:]],
                             capture_output=True, text=True, timeout=10).stdout
        self.assertEqual(out, f"Error: no newline\n{launch.EXITED_MARK}\n")
        self.assertEqual(exit_line(out + "shop on main\n❯ "), "Error: no newline")
        # a screen from a launch before the mark: the whole prompt block goes, not only its last row
        self.assertEqual(exit_line("Error: invalid config: unknown field modle\n\nshop on main\n❯ \n\n\n"),
                         "Error: invalid config: unknown field modle")
        self.assertEqual(exit_line("Error: invalid config\nsee the docs at x\n\n~/shop main\n❯ "), "see the docs at x")
        self.assertEqual(exit_line("Error: invalid config\n➜  shop git:(main) "), "Error: invalid config")
        self.assertEqual(exit_line("\n\n➜  shop git:(main) "), "")
        self.assertEqual(self.hc, [])
        # read once: what the person types in that shell afterwards changes nothing
        screen[0] = "➜  shop git:(main) ls\nREADME.md\n➜  shop git:(main) \n"
        self.assertEqual(pass_()["stopped"], [])
        self.assertEqual(self.task(1)["stopped_why"], why)
        # one that began (it took a turn, or has a session log) is only gone, as before: a crash later, a reboot's shell
        self.change(stopped_by=None, stopped_why=None, stopped_at=None)
        self.agent(None, turn=2, foreground=shell)
        self.assertEqual(pass_()["stopped"][0]["why"], "Its agent is no longer running.")
        self.change(stopped_by=None, stopped_why=None, stopped_at=None,
                    agents=[{"address": "t9", "agent": "claude", "argv": ["claude"], "at": 1, "log": "/x/S1.jsonl"}])
        self.agent(None, turn=0, foreground=shell)
        self.assertEqual(pass_()["stopped"][0]["why"], "Its agent is no longer running.")

    def test_a_task_is_stopped_without_a_tick_too(self):
        """Every list says so at once, also before any pass stored it."""
        self.begun()
        self.change(agents=[{"address": "t9", "agent": "claude", "at": 1, "ended": 2}], started=1)
        self.live[:] = []
        with self.mock.patch.object(self.agents, "starting", lambda t: False):
            v = self.listed()[1]
        self.assertEqual((v["needs"], v["stopped_by"], v["stopped_why"], v["why"]), ("stopped", "error", "Its agent is no longer running.", "Agent stopped"))

    def test_a_cut_turn_is_never_retried(self):
        self.begun()
        self.agent("idle")
        report = self.stopped_pass(self.cut("API Error: 529 Overloaded", status=529))
        self.assertEqual(report["stopped"][0]["by"], "error")
        t = self.task(1)
        self.assertEqual(t["stopped_by"], "error")
        self.assertTrue(t["stopped_why"].startswith("Provider overloaded"), t["stopped_why"])
        self.assertNotIn("retry", t)
        self.assertEqual(self.hc, [])  # no "carry on" sent
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "tasks", ".retries.json")))
        self.assertEqual(self.listed()[1]["status"], "needs")

    def test_a_plans_limit_is_a_limit(self):
        self.begun()
        self.agent("idle")
        self.stopped_pass(self.cut("You've hit your usage limit · resets 3pm"))
        t = self.task(1)
        self.assertEqual(t["stopped_by"], "limit")
        self.assertTrue(t["stopped_why"].startswith("Out of allowance until 3pm"), t["stopped_why"])
        # still stopped while it sits there; at work again (a message got through): cleared
        self.assertEqual(self.stopped_pass(self.cut("You've hit your usage limit · resets 3pm"))["stopped"], [])
        self.agent("working")
        self.stopped_pass(self.cut("You've hit your usage limit · resets 3pm"))
        self.assertNotIn("stopped_by", self.task(1))

    def test_an_agent_that_reports_an_error(self):
        self.begun()
        self.agent("idle")["status"] = {"state": "error", "msg": "Tool crashed"}
        v = self.listed()[1]
        self.assertEqual((v["needs"], v["stopped_by"], v["stopped_why"]), ("stopped", "error", "Tool crashed"))

    def test_an_older_versions_retry_is_dropped(self):
        self.begun()
        self.agent("working")
        self.change(retry={"address": "t9", "reason": "Provider overloaded", "tries": 2, "due": 5})
        self.stopped_pass()
        self.assertNotIn("retry", self.task(1))
        self.assertEqual(self.listed()[1]["status"], "working")

    def test_resume_is_the_restart_button(self):
        self.begun()
        self.live[:] = []
        self.change(stopped_by="error", stopped_why="Its agent is no longer running.", stopped_at=1)
        got = {}
        with self.mock.patch.object(self.commands, "launch", lambda s, t, argv, space, msg=None, parent=None, resume=None, **k: (
                got.update(resume=resume, msg=msg), t["agents"].append({"address": "t10", "agent": "claude", "argv": argv, "at": 2}), t["agents"][-1])[2]), \
                self.mock.patch.object(self.commands, "resume_argv", lambda argv, session, folder: [*argv, "--resume", session]), \
                self.mock.patch.object(self.commands, "parent_for", lambda p, sp: None):
            v = self.run_cmd(self.commands.cmd_resume, id="1")
        self.assertEqual((v["resumed"], got["resume"], unmarked(got["msg"])), (True, ["claude", "--resume", "S1"], self.commands.RESUME_NUDGE))
        self.assertNotIn("stopped_by", self.task(1))

    def test_resuming_a_merged_task_keeps_it_done(self):
        """dmalis/shepherdr#48: its agent starts again, the task stays Done (switch too)."""
        self.begun()
        self.live[:] = []
        self.change(state="done", done_at=5, merged=True)
        with self.mock.patch.object(self.commands, "launch", lambda s, t, argv, space, msg=None, parent=None, resume=None, **k: (
                t["agents"].append({"address": "t10", "agent": "claude", "argv": argv, "at": 2}), t["agents"][-1])[1]), \
                self.mock.patch.object(self.commands, "resume_argv", lambda argv, session, folder: [*argv, "--resume", session]), \
                self.mock.patch.object(self.commands, "parent_for", lambda p, sp: None):
            self.run_cmd(self.commands.cmd_resume, id="1")
        t = self.task(1)
        self.assertEqual((t["state"], t["merged"]), ("done", True))
        self.assertGreater(t["ended_at"], t["done_at"])

    def test_a_person_stopping_it_is_no_news_but_a_crash_is(self):
        import shepherdr_task.news as news
        self.begun()
        self.agent("idle", turn=4)
        self.change(stopped_by="you", stopped_why="Stopped by you.", stopped_at=1, stopped_turns={"t9": 4}, space="sp1")
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertEqual(news.news_state(s, s.find(1), list(self.live))[1], None)
        self.change(stopped_by="limit", stopped_why="Out of allowance until 3pm")
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            t = s.find(1)
            v, event, _ = news.news_state(s, t, list(self.live))
            self.assertEqual(event, "failed")
            self.assertIn('"Fix login" failed: Out of allowance until 3pm', news.news_line(s, t, v, event))
            self.assertIn('event="failed" needs="stopped">', news.news_line(s, t, v, event))

    def test_news_of_a_wait_is_written_for_the_assistant(self):
        """dmalis/shepherdr#114: "needs you" in news read as the person. A wait its Assistant handles first is "is
        waiting"; only a prompt on its agent's own screen says it needs the person. Each line names the wait's kind."""
        import shepherdr_task.news as news
        self.begun()
        self.agent("idle", turn=4)
        cases = [("reply", "Waits for your reply", "waiting", '"Fix login" is waiting: Waits for a reply'),
                 ("attention", "Checks failing: test", "waiting", '"Fix login" is waiting: Checks failing: test'),
                 ("asks", "Asks permission", "needs-you", '"Fix login" needs the person: Asks permission'),
                 ("asks", "Asks to trust this folder", "needs-you", '"Fix login" needs the person: Asks to trust this folder')]
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            t = s.find(1)
            for needs, why, event, words in cases:
                v = {"status": "needs", "needs": needs, "why": why}
                with self.mock.patch.object(news, "view", lambda s, t, live=None, helpers=(), v=v: v):
                    got = news.news_state(s, t, list(self.live))[1]
                line = news.news_line(s, t, v, got)
                self.assertEqual(got, event, needs)
                self.assertIn(words, line)
                self.assertIn(f'event="{event}" needs="{needs}">', line)
                if event == "waiting":
                    self.assertNotIn("needs you", line.lower())
                else:
                    # Feedback 296b6a2db0: an Assistant offered the person to press Trust in a reviewer's screen
                    self.assertIn("only the person answers it, in its agent's own terminal: never answer it, press "
                                  "its keys or offer to", line)
        # Out of review rounds, from the real status: its Assistant's (#784), never "needs you"
        self.change(review_out=True)
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            t = s.find(1)
            v, event, _ = news.news_state(s, t, list(self.live))
            self.assertEqual((v["needs"], event), ("reply", "waiting"))
            self.assertIn('"Fix login" is waiting: ', news.news_line(s, t, v, event))
            # a line of another kind names none
            self.assertNotIn("needs=", news.news_line(s, t, {}, "done"))

    # ---- replying ----

    def test_a_reply_to_a_done_task_starts_its_agent_again(self):
        self.begun()
        self.change(state="done", done_at=5, closed_unmerged=True, quiet="told", told="x")
        self.live[:] = []
        told = []
        with self.mock.patch.object(self.commands, "start_again", lambda s, t, space, key=None, argv_json=None, message=None, **k: (
                told.append((space, message)), ({"address": "t10"}, True))[1]):
            v = self.run_cmd(self.commands.cmd_reply, id="1", text="One more thing: the footer.")
        self.assertEqual(told, [("sp1", "One more thing: the footer.")])
        self.assertEqual((v["state"], v["new_agent"], v["reopened"], v["terminal"]), ("running", True, True, "t10"))
        t = self.task(1)
        for k in ("merged", "closed_unmerged", "quiet", "told"):
            self.assertNotIn(k, t)

    def test_a_reply_to_a_merged_task_keeps_it_done(self):
        """dmalis/shepherdr#48: its change merged: its agent gets the message and the task stays Done (before, it was
        Working again until a ready that refused a second pull request, for good); its agent hears how what it commits
        now goes on."""
        self.begun()
        self.change(state="done", done_at=5, merged=True)
        self.live[:] = []
        told = []
        with self.mock.patch.object(self.commands, "start_again", lambda s, t, space, key=None, argv_json=None, message=None, **k: (
                told.append(message), ({"address": "t10"}, True))[1]):
            v = self.run_cmd(self.commands.cmd_reply, id="1", text="One more thing: the footer.")
        self.assertTrue(told[0].startswith("One more thing: the footer."))
        self.assertIn("stays done", told[0])
        self.assertIn("follow-up ", told[0])
        self.assertEqual((v["state"], v["reopened"]), ("done", False))
        t = self.task(1)
        self.assertEqual((t["state"], t["merged"]), ("done", True))
        self.assertNotIn("kept_open", t)
        self.assertGreater(t["ended_at"], t["done_at"])  # woken by the person: the end pass leaves its agent

    def test_a_reply_reaches_a_running_agent_and_clears_stopped(self):
        import shepherdr_task.news as news
        self.begun()
        self.agent("idle", turn=4)
        self.change(stopped_by="you", stopped_why="Stopped by you.", stopped_at=1, stopped_turns={"t9": 4})
        sent = []
        with self.mock.patch.object(news, "person_send", lambda addr, text: (sent.append((addr, text)), "sent")[1]):
            v = self.run_cmd(self.commands.cmd_reply, id="1", text="Carry on, but skip the footer.")
        self.assertEqual(sent, [("t9", "Carry on, but skip the footer.")])
        self.assertEqual(v["new_agent"], False)
        self.assertNotIn("stopped_by", self.task(1))
        self.add("Not started")
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_reply, id="2", text="hello")

    def test_a_reply_never_types_into_a_startup_prompt(self):
        """dmalis/shepherdr#560 (review round 4): a worker its shell holds on a startup prompt has no chat; a reply to
        it is refused, not sent, so the person's words can't answer "[Y/n]" by mistake. Once it began, it is sent."""
        import shepherdr_task.news as news
        self.begun()
        wait = "Agent hasn't started: [oh-my-zsh] Would you like to update? [Y/n]"
        self.agent(None, turn=0, foreground={"name": "zsh", "argv": ["/usr/bin/zsh", "-ic", '"$@"; exec "$0" -i', "/usr/bin/zsh", "claude"]})
        self.live[0]["status"] = None
        self.change(trust_ask="t9", waits=wait)
        sent = []
        with self.mock.patch.object(news, "person_send", lambda addr, text: (sent.append((addr, text)), "sent")[1]):
            with self.assertRaises(self.Fail) as no:
                self.run_cmd(self.commands.cmd_reply, id="1", text="y")
            self.assertIn("[Y/n]", str(no.exception))
            self.assertIn("wasn't sent", str(no.exception))
            self.assertEqual(sent, [])
            # its agent began: the same reply goes in, a stale wait no matter
            self.agent("idle", turn=0)
            self.run_cmd(self.commands.cmd_reply, id="1", text="y")
        self.assertEqual(sent, [("t9", "y")])
        self.assertIsNone(self.commands.held_at_start({"trust_ask": "t1"}, {"address": "t9", "status": None}))
        self.assertEqual(self.commands.held_at_start({"trust_ask": "t9"}, {"address": "t9", "status": None}), "a prompt on its screen")

    # ---- the menu: done without merging, archive, move, rename, delete ----

    def test_done_from_the_menu_is_not_merged(self):
        self.begun()
        self.change(mode="worktree", worktree="/nowhere/wt", branch="task/1-fix", pr={"number": 7, "repo": "o/r"})
        with self.mock.patch.object(self.commands, "merged_here", lambda s, t: False):
            v = self.run_cmd(lambda a: self.commands.cmd_state(a, "done"), id="1")
        self.assertEqual((v["state"], v["closed_unmerged"], v.get("merged")), ("done", True, None))
        self.assertEqual(self.task(1)["pr"], {"number": 7, "repo": "o/r"})  # its pull request and branch are left alone
        self.assertEqual(self.hc, [])
        # one in the folder itself is just done
        self.add("In the folder", here=True)
        v = self.run_cmd(lambda a: self.commands.cmd_state(a, "done"), id="2")
        self.assertNotIn("closed_unmerged", v)
        # reopened: no longer closed unmerged
        self.run_cmd(lambda a: self.commands.cmd_state(a, "reopen"), id="1")
        self.assertNotIn("closed_unmerged", self.task(1))

    def test_list_says_how_many_archived_tasks_it_leaves_out(self):
        """Layer 5 (#844, Feedback a85f87e2ee): 24 archived queued tasks looked gone in `list --json`. Every list it
        reads, --all's too, says in words how many archived tasks it left out and how to see them."""
        self.add("Live")
        self.add("Old idea")
        self.run_cmd(self.commands.cmd_archive, id="2")
        words = "1 archived task not shown: list --archived shows it"
        got = self.run_cmd(self.commands.cmd_list, all=False, archived=False)
        self.assertEqual(([v["title"] for v in got["tasks"]], got["archived"], got["not_shown"]), (["Live"], 1, words))
        every = self.run_cmd(self.commands.cmd_list, all=True, archived=False)
        every_words = "1 archived task not shown: list --all --archived shows it"   # the review: --all keeps its scope
        self.assertEqual([g.get("not_shown") for g in every if g["folder"] == self.folder], [every_words])
        for all_, said in ((False, words), (True, every_words)):
            out = self.io.StringIO()
            with self.redirect(out):
                self.commands.cmd_list(self.argparse.Namespace(folder=self.folder, json=False, all=all_, archived=False))
            self.assertIn(f"({said})", out.getvalue())
        self.assertNotIn("not_shown", self.run_cmd(self.commands.cmd_list, all=False, archived=True))

    def test_archive_and_unarchive_by_hand(self):
        import shepherdr_task.archive as archive
        self.add("Old idea")
        v = self.run_cmd(self.commands.cmd_archive, id="1")
        self.assertTrue(v["archived"])
        self.assertEqual(self.task(1)["archived_by"], "you")
        self.assertEqual(self.listed(), {})
        self.assertEqual(self.run_cmd(self.commands.cmd_list, all=False, archived=True)["tasks"][0]["id"], 1)
        # not done, yet it stays archived: the pass only brings back one whose agent works again
        report = {}
        with self.mock.patch.object(archive, "busy_task_keys", lambda: set()), \
                self.mock.patch.object(archive, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            archive.archive_pass(report)
        self.assertEqual(report, {})
        self.assertIn("archived", self.task(1))
        self.run_cmd(self.commands.cmd_unarchive, id="1")
        t = self.task(1)
        self.assertNotIn("archived", t)
        self.assertNotIn("archived_by", t)
        # a working task is stopped first
        self.begun("Busy")
        self.agent("working", address="t9")
        self.change(2, state="running", agents=[{"address": "t9", "at": 1}])
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_archive, id="2")
        self.assertIn("stop it first", str(e.exception))

    def test_the_pass_archives_done_tasks_but_not_ones_unarchived_by_hand_or_waited_on(self):
        """Auto-archive Done tasks: a Done task is archived Archive after (days) after it's done, unless the person
        unarchived it or an open task in its list waits after it."""
        import shepherdr_task.archive as archive
        long_ago = 1000
        for title in ("Plain", "Brought back", "Waited on"):
            self.add(title)
        for n in (1, 2, 3):
            self.change(n, state="done", done_at=long_ago, merged=True)
        self.add("Next", after="3")
        self.change(2, archived=long_ago)
        self.run_cmd(self.commands.cmd_unarchive, id="2")
        self.assertEqual(self.task(2)["unarchived_by"], "you")
        report = {}
        with self.mock.patch.object(archive, "busy_task_keys", lambda: set()), \
                self.mock.patch.object(archive, "now", lambda: self.task(2)["unarchived"] + 4 * 86400000), \
                self.mock.patch.object(archive, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            archive.archive_pass(report)
        self.assertEqual([bool(self.task(n).get("archived")) for n in (1, 2, 3)], [True, False, False])
        # archived by hand again, the person's earlier unarchive no longer holds it back
        self.run_cmd(self.commands.cmd_archive, id="2")
        self.assertNotIn("unarchived_by", self.task(2))

    def test_move_to_another_space_only_before_it_starts(self):
        self.add("Later", space="sp1")
        self.assertEqual(self.task(1)["space"], "sp1")
        base = dict(title=None, prompt=None, prompt_file=None, after=None, at=None, in_=None, here=False, worktree=False, base=None)
        v = self.run_cmd(self.commands.cmd_edit, id="1", space="sp7", **base)
        self.assertEqual((v["space"], self.task(1)["space"]), ("sp7", "sp7"))
        self.run_cmd(self.commands.cmd_start, id="1")
        self.assertEqual(self.started[-1][2], "sp7")  # it starts where it was moved to
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_edit, id="1", space="sp8", **base)
        self.assertIn("only before it starts", str(e.exception))
        # rename works any time
        self.assertEqual(self.run_cmd(self.commands.cmd_edit, id="1", **{**base, "title": "Sooner"})["title"], "Sooner")

    def test_move_to_another_folder(self):
        other = os.path.join(self.tmp, "blog")
        os.makedirs(other)
        self.add("First")
        self.add("Second", after="1", space="sp1", model="opus")
        self.add("Third", after="2")
        base = dict(title=None, prompt=None, prompt_file=None, after=None, at=None, in_=None, here=False, worktree=False, base=None)
        v = self.run_cmd(self.commands.cmd_edit, id="2", space="sp9", move_to=other, **base)
        # added --after: To do until a start (dmalis/shepherdr#1176), and still To do where it moved to
        self.assertEqual((v["moved_from"], v["folder"], v["space"], v["model"], v["state"]), ("APP-2", other, "sp9", "opus", "todo"))
        self.assertNotEqual(v["ref"], "APP-2")
        self.assertEqual([x["ref"] for x in v["after_ext"]], ["APP-1"])  # what it waited for, by its ref now
        with self.assertRaises(self.Fail):
            self.task(2)
        self.assertEqual(self.task(3)["after"], [])
        self.assertEqual([x["ref"] for x in self.task(3)["after_ext"]], [v["ref"]])  # what waited for it follows it
        self.change(1, state="running", started=1)
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_edit, id="1", space="sp9", move_to=other, **base)
        self.assertIn("only before it starts", str(e.exception))

    def test_delete_stops_its_agent(self):
        self.begun()
        self.agent("working")
        v = self.run_cmd(self.commands.cmd_rm, id="1")
        self.assertEqual((v["removed"], v["ended"]), (True, ["t9"]))
        self.assertEqual(self.hc, [["hc", "kill", "t9"]])
        self.assertEqual(self.listed(), {})

    def test_add_without_start_waits(self):
        v = self.add("Later")
        self.assertEqual((v["status"], self.started), ("todo", []))

    # ---- started on any pick ----

    def test_start_takes_model_effort_speed_and_permission(self):
        import shepherdr_task.settings as settings
        self.add("Fix login")
        for p in (self.mock.patch.object(self.commands, "worker_argv", settings.worker_argv),):
            p.start()
            self.addCleanup(p.stop)
        self.run_cmd(self.commands.cmd_start, id="1", agent="codex", model="gpt-5.5", effort="high", speed="ultrafast", permission="full")
        argv = self.started[-1][1]
        self.assertEqual(argv[:2], ["codex", "--no-daemon"])
        for part in (["-m", "gpt-5.5"], ["-c", 'model_reasoning_effort="high"'], ["-c", 'service_tier="ultrafast"']):
            self.assertIn(part, [argv[i:i + 2] for i in range(len(argv))], argv)
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", argv)
        t = self.task(1)
        self.assertEqual((t["model"], t["effort"], t["speed"], t["perm"]), ("gpt-5.5", "high", "ultrafast", "full"))
        # Claude Code's words, on add and edit
        v = self.add("Plan it", model="opus", speed="fast", permission="plan")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            argv = settings.worker_argv(s, s.find(2), "sp1")
        self.assertIn(["--permission-mode", "plan"], [argv[i:i + 2] for i in range(len(argv))])
        self.assertIn(["--settings", json.dumps({"fastMode": True})], [argv[i:i + 2] for i in range(len(argv))])
        base = dict(title=None, prompt=None, prompt_file=None, after=None, at=None, in_=None, here=False, worktree=False, base=None)
        self.run_cmd(self.commands.cmd_edit, id="2", speed="regular", permission="", **base)
        t = self.task(2)
        self.assertEqual((t["speed"], t.get("perm")), ("regular", None))
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_edit, id="2", speed="warp", **base)
        with self.assertRaises(self.Fail):
            self.run_cmd(self.commands.cmd_edit, id="2", permission="root", **base)
        # #1464: Codex's Approve for me, for one task, by its id or its words
        for word in ("approve", "Approve for me"):
            self.run_cmd(self.commands.cmd_edit, id="1", permission=word, **base)
            self.assertEqual(self.task(1)["perm"], "approve")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.assertIn("--approve-for-me", settings.worker_argv(s, s.find(1), "sp1", agent="codex"))

    # ---- Instructions: gone (SHEP-319), agents read AGENTS.md / CLAUDE.md natively ----

    def test_old_instructions_reach_no_brief(self):
        import shepherdr_task.settings as settings
        import shepherdr_task.launch as launch
        with open(settings.SETTINGS, "w") as f:
            json.dump({"everywhere": {"instructions": "Write British English."},
                       "spaces": {"sp1": {"folder": self.folder, "instructions": "This shop sells tea."}}}, f)
        self.add("Fix login")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            with self.mock.patch.object(launch, "instructions", lambda role: "You work on one task."), \
                    self.mock.patch.object(launch, "keep_review", lambda *a: None):
                brief = launch.brief(s, s.find(1), None, "sp1", ["claude"])
                handoff = launch.handoff(s, s.find(1), None, argv=["claude"])
        self.assertIn("Settings:", brief)
        for text in (brief, handoff):
            for gone in ("British", "sells tea", "Instructions from the person"):
                self.assertNotIn(gone, text)
        self.assertFalse(hasattr(settings, "instructions_part"))


class NamedByTitle(unittest.TestCase):
    """SHEP-322: no task numbers for people. A task is named by its title; its key (APP-1) stays the hidden id that
    commands, links and tags carry. Commands take either; a title that fits several is refused, never guessed. A real
    task list on disk and a throwaway git repo (Scheduled's)."""
    setUp, run_cmd, add, task = Scheduled.setUp, Scheduled.run_cmd, Scheduled.add, Scheduled.task

    def find(self, what):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return s.find(what)["id"]

    def test_a_title_a_part_of_one_or_the_key(self):
        a, b = self.add("Add the API route"), self.add("Use it in the page")
        self.assertEqual((a["ref"], b["ref"]), ("APP-1", "APP-2"))
        for what in ("Add the API route", "add the  api ROUTE", '"Add the API route"', "API route", "APP-1", "app-1", "1", "#1"):
            self.assertEqual(self.find(what), 1, what)
        self.assertEqual(self.find("in the page"), 2)
        # a title that reads like a key is found by its title
        self.add("GPT-5 support")
        self.assertEqual(self.find("GPT-5 support"), 3)
        self.assertEqual(self.find("gpt-5"), 3)
        with self.assertRaisesRegex(self.Fail, 'No task "Nothing like it"'):
            self.find("Nothing like it")

    def test_a_title_that_fits_several_is_refused_with_each_listed(self):
        self.add("Fix login")
        self.add("Fix login")
        self.add("Fix login on phones")
        # the exact title fits two: refused, each listed with its key, nothing changed
        with self.assertRaises(self.Fail) as e:
            self.run_cmd(self.commands.cmd_edit, id="Fix login", prompt="Changed")
        msg = str(e.exception)
        self.assertIn('2 tasks here fit "Fix login", so nothing was done', msg)
        self.assertIn("APP-1", msg)
        self.assertIn("APP-2", msg)
        self.assertNotIn("APP-3", msg)  # the exact title wins over a part of a longer one
        self.assertEqual([self.task(n)["prompt"] for n in (1, 2)], ["", ""])
        # a part that fits all three is refused too; the key always names one
        with self.assertRaisesRegex(self.Fail, "3 tasks here fit"):
            self.find("login")
        self.assertEqual(self.find("on phones"), 3)
        self.run_cmd(self.commands.cmd_edit, id="APP-2", prompt="Changed")
        self.assertEqual([self.task(n)["prompt"] for n in (1, 2)], ["", "Changed"])

    def test_old_keys_still_resolve_from_anywhere(self):
        self.add("Add the API route")
        elsewhere = tempfile.mkdtemp(dir=self.tmp)
        cwd = os.getcwd()
        os.chdir(elsewhere)
        self.addCleanup(os.chdir, cwd)
        v = self.run_cmd(self.commands.cmd_show, folder=None, id="APP-1")
        self.assertEqual((v["ref"], v["title"]), ("APP-1", "Add the API route"))
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="Add the API route")["ref"], "APP-1")

    def test_after_by_title_and_its_reason_names_the_title(self):
        self.add("Add the API route")
        self.add("Write the docs")
        v = self.add("Use it in the page", after="Add the API route, Write the docs")
        t = self.task(3)
        self.assertEqual(t["after"], [1, 2])
        self.add("Ship it", after="1 2")  # keys alone, split by spaces as before
        self.assertEqual(self.task(4)["after"], [1, 2])
        self.run_cmd(self.commands.cmd_start, id="Add the API route")
        q = self.run_cmd(self.commands.cmd_start, id="Use it in the page")
        self.assertTrue(q["queued"])
        self.assertEqual(q["reason"], 'after "Add the API route", "Write the docs"')
        self.assertNotIn("APP-", q["reason"])
        with self.assertRaisesRegex(self.Fail, 'No task "Nothing"'):
            self.add("Later", after="Nothing")

    def test_what_it_says_names_the_title(self):
        out = self.io.StringIO()
        with self.redirect(out):
            self.commands.cmd_add(self.argparse.Namespace(**{**dict(folder=self.folder, json=False, title="Fix login", prompt=None,
                prompt_file=None, here=False, worktree=False, after=None, space=None, at=None, in_=None, agent=None, model=None,
                effort=None, argv=None, parent=None, now=False, base=None, start_notes=None, finish_notes=None, set=None)}))
        self.assertTrue(out.getvalue().startswith('"Fix login" added'), out.getvalue())
        from shepherdr_task.output import line
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            from shepherdr_task.output import view
            text = line(view(s, s.find(1)))
        self.assertTrue(text.startswith("To do") and "Fix login" in text and text.endswith("[key APP-1]"), text)

    def test_the_brief_names_its_task_by_title(self):
        from shepherdr_task import launch
        self.add("Fix login", prompt="Make the login work.")
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            t = s.find(1)
            b = launch.brief(s, t, space="sp1", argv=["claude"])
            h = launch.handoff(s, t, None, argv=["claude"])
        self.assertIn('Your task, "Fix login":\nMake the login work.', b)
        self.assertNotIn("Your task, APP-1", b)
        self.assertIn('You are taking over the task "Fix login" from another agent.', h)
        # its commands still carry the key, which only commands read
        self.assertIn("ready APP-1 --folder", b)

    def test_the_prefix_setting_is_gone(self):
        self.add("Fix login")
        v = self.run_cmd(self.commands.cmd_config, prefix="ZZ")
        self.assertTrue(v["prefix_ignored"])
        self.assertNotIn("prefix", v)
        self.assertEqual(self.task(1)["id"], 1)
        self.assertEqual(self.find("APP-1"), 1)  # its key is as it was
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "config", "--help"], capture_output=True, text=True)
        self.assertNotIn("--prefix", r.stdout)


class Schedules32(unittest.TestCase):
    """3.2: a schedule (stored as an automation) runs on a time, a repeat or an event; every run is a new ordinary task
    named after it; a one-off leaves the list; a run that changed nothing ends without review (ready --nothing / --told)."""
    run_cmd, tick_at, task = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task

    def add(self, title, **kw):
        return Scheduled.add(self, title, **{"here": True, **kw})

    def setUp(self):
        Scheduled.setUp(self)
        from unittest import mock
        import shepherdr_task.automations as au
        self.mock, self.au = mock, au

        def begin(s, t, argv, space, parent=None, hold=None, **kw):
            t["state"], t["started"] = "running", 1
            s.dirty = True
            self.started.append((s.ref(t), argv, space, parent))
            return {"address": "t9", "agent": "claude"}
        later = lambda: self.clock if self.clock is not None else int(__import__("time").time() * 1000)
        for name, value in (("begin", begin), ("ensure_scheduler", lambda quiet=False: {}), ("default_space", lambda: "sp1"),
                            ("worker_argv", lambda s, t, space, key=None: ["claude"]), ("live_agents", lambda key: []), ("now", later)):
            p = mock.patch.object(au, name, value)
            p.start()
            self.addCleanup(p.stop)

    def auto(self, sub, **kw):
        base = dict(auto=sub, folder=self.folder, json=True, id=None, title=None, prompt=None, prompt_file=None, every=None, on=None,
                    when=None, match=None, from_=None, agent=None, space=None, parent=None, set=None, here=True, worktree=False, all=False)
        out = self.io.StringIO()
        with self.redirect(out):
            self.au.cmd_auto(self.argparse.Namespace(**{**base, **kw}))
        return json.loads(out.getvalue())

    def round(self, ms=None):
        """One scheduler look at this folder at that moment."""
        self.clock = ms
        report = {"started": [], "done": [], "attention": [], "fired": []}
        seen = self.__dict__.setdefault("seen", {})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.au.automations_pass(s, seen, report)
        return report["fired"]

    def test_schedule_rejects_an_agent_without_an_integration(self):
        with self.assertRaisesRegex(self.Fail, "Automatic starts are available for Claude Code and Codex"):
            self.auto("add", title="Daily check", prompt="x", when="every 2 hours", agent="agy")
        self.assertEqual(self.started, [])

    def test_provider_denial_pauses_only_its_schedule(self):
        self.auto("add", title="Daily check", prompt="x", when="every 2 hours")
        self.auto("add", title="Other work", prompt="x", when="every 2 hours")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            schedules = s.data["automations"]
            task = {"automation": schedules[0]["id"]}
            self.tick.pause_restricted_schedule(s, task, "error", "Connection dropped")
            self.assertFalse(schedules[0]["paused"])
            self.tick.pause_restricted_schedule(s, task, "error", "Rate limited")
            self.assertTrue(schedules[0]["paused"])
            self.assertIn("Rate limited", schedules[0]["last_error"]["message"])
            self.assertFalse(schedules[1]["paused"])

    def test_a_schedule_by_its_title(self):
        """SHEP-322: a schedule is named by its title too; one that fits several is refused."""
        self.auto("add", title="Dependency check", prompt="x", when="mondays 9:00")
        self.auto("add", title="Look for stuck work", prompt="x", when="every 30 minutes")
        self.auto("add", title="Look for stuck work", prompt="x", when="every 2 hours")
        self.assertEqual(self.auto("show", id="Dependency check")["ref"], "APP-A1")
        self.assertEqual(self.auto("show", id="dependency")["ref"], "APP-A1")
        self.assertEqual(self.auto("show", id="APP-A2")["title"], "Look for stuck work")
        with self.assertRaisesRegex(self.Fail, '2 schedules here fit "Look for stuck work"'):
            self.auto("pause", id="Look for stuck work")
        self.assertFalse(self.auto("show", id="APP-A2")["paused"])
        out = self.io.StringIO()
        with self.redirect(out):
            self.au.cmd_auto(self.argparse.Namespace(**dict(auto="pause", folder=self.folder, json=False, id="Dependency check", title=None,
                prompt=None, prompt_file=None, every=None, on=None, when=None, match=None, from_=None, agent=None, space=None,
                parent=None, set=None, here=True, worktree=False, all=False)))
        self.assertEqual(out.getvalue().strip(), '"Dependency check" paused.')

    def test_show_prints_its_brief_and_runs(self):
        """dmalis/shepherdr#478: auto show in words is more than its one line: its brief, next and last run and its runs."""
        self.auto("add", title="Watch upstream issues", prompt="Read the open issues.\nSay what changed.", when="every 30 minutes",
                  space="sp1", agent="codex")
        self.auto("run-now", id="1")
        out = self.io.StringIO()
        with self.redirect(out):
            self.au.cmd_auto(self.argparse.Namespace(**dict(auto="show", folder=self.folder, json=False, id="1", title=None,
                prompt=None, prompt_file=None, every=None, on=None, when=None, match=None, from_=None, agent=None, space=None,
                parent=None, set=None, here=True, worktree=False, all=False)))
        text = out.getvalue()
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("Watch upstream issues  (Every 30 minutes;"), lines[0])
        self.assertGreater(len(lines), 1, text)
        for words in ("Agent: codex", "Space: sp1", "Next run:", "Last run:", "APP-1", "Brief:", "  Read the open issues.",
                      "  Say what changed.", "Runs (1, newest first):", "run now", "-> working"):
            self.assertIn(words, text)
        # its runs' agent as they start it (--set agent wins), no next run while it can't fire, the newest run last
        v = self.auto("show", id="1")
        detail = self.au.auto_detail
        self.assertIn("Agent: claude", detail({**v, "set": {"agent": "claude"}}))
        self.assertIn("Agent: Settings' default", detail({**v, "set": {"agent": "default"}}))
        self.assertIn("Next run:", detail(v))
        self.assertNotIn("Next run:", detail({**v, "paused": True, "active": False}))
        checked = {**v, "runs": v["runs"] + [{"at": v["runs"][0]["at"] + 3_600_000, "why": "every", "nothing": "check", "ended": "checked"}]}
        last = next(x for x in detail(checked).splitlines() if x.startswith("  Last run:"))
        self.assertNotIn("APP-1", last)
        self.assertIn("check said nothing to do", detail(checked))

    def test_when_in_plain_words(self):
        w = self.au.parse_when
        every, on = w("Mondays 9:00")
        self.assertEqual((every["kind"], every["days"], every["times"], on), ("at", [0], ["09:00"], None))
        self.assertEqual(w("every 30 minutes")[0]["minutes"], 30)
        self.assertEqual(w("every monday at 9am")[0]["times"], ["09:00"])
        self.assertEqual(w("weekdays 5:30 pm")[0]["times"], ["17:30"])
        self.assertEqual(w("daily 9:00,17:30")[0]["times"], ["09:00", "17:30"])
        self.assertEqual(w("once fri 9:00")[0]["kind"], "once")
        for words, events in (("when a task is merged", ["merged"]), ("When a task is done", ["done"]), ("when checks fail", ["checks-fail"]),
                              ("whenever a task is ready", ["ready"]), ("when a task needs me", ["needs-you"]), ("when a task fails", ["failed"]),
                              ("when a task stalls", ["stalled"]), ("when a task is added", ["added"]),
                              ("when a task is merged or when checks fail", ["checks-fail", "merged"]), ("when merged", ["merged"])):
            self.assertEqual(w(words), (None, events), words)
        every, on = w("weekdays 9:00, when checks fail")
        self.assertEqual((every["times"], on), (["09:00"], ["checks-fail"]))
        for words in ("", "sometime soon", "when the moon is full", "mondays 9"):
            with self.assertRaises(self.Fail, msg=words):
                w(words)
        # what a view says in "when" is taken back as it is
        a = self.auto("add", title="Both", prompt="Go.", when="Mondays 9:00, when a task is merged")
        self.assertEqual(a["when"], "Mondays 9:00, when a task is merged")
        self.assertEqual(self.au.parse_when(a["when"])[1], ["merged"])
        self.assertEqual((a["events"], a["on"], a["once"], a["active"]), (["merged"], ["merged"], False, True))

    def test_every_run_is_a_task_named_after_its_schedule(self):
        a = self.auto("add", title="Look for stuck work", prompt="Look around.", when="every 30 minutes", space="sp1", agent="codex")
        self.assertEqual((a["ref"], a["name"], a["what"], a["when"], a["agent"], a["space"], a["runs"], a["last"]),
                         ("APP-A1", "Look for stuck work", "Look around.", "every 30 minutes", "codex", "sp1", [], None))
        self.assertIsNotNone(a["next_run"])
        v = self.auto("run-now", id="1")
        t = self.task(1)
        self.assertEqual((t["title"], t["automation"], t["automation_title"], t["automation_ref"], t["space"], t["agent"], t["state"]),
                         ("Look for stuck work", 1, "Look for stuck work", "APP-A1", "sp1", "codex", "running"))
        self.assertTrue(t["prompt"].startswith("Look around.\n\nThis task is one run of a schedule."), t["prompt"])
        for words in ("ready APP-1", "--nothing", '--told "', "hand it in like any task"):
            self.assertIn(words, t["prompt"])
        self.assertEqual((v["runs"][-1]["task"], v["runs"][-1]["ended"], v["last"]["why"]), ("APP-1", "working", "run now"))
        shown = self.auto("show", id="1")
        self.assertEqual(shown["last_task"], "APP-1")
        listed = self.auto("list", all=False)
        self.assertEqual([(x["id"], x["name"], x["active"]) for x in listed], [(1, "Look for stuck work", True)])

    def test_edited_speed_reaches_the_next_run(self):
        from shepherdr_task.settings import worker_argv
        self.auto("add", title="Check service tiers", prompt="Check the setup.", when="every 30 minutes",
                  space="sp1", set=["agent=codex", "model=gpt-6.2-sol", "speed=ultrafast"])
        self.auto("edit", id="1", set=["speed=regular"])
        with self.mock.patch.object(self.au, "worker_argv", worker_argv):
            self.auto("run-now", id="1")
        self.assertEqual(self.task(1)["speed"], "regular")
        self.assertIn('service_tier="default"', self.started[-1][1])

    def test_the_schedules_plugin_off_starts_no_run(self):
        """Settings › Plugins: Schedules off (Everywhere's plugins_off), the scheduler starts no schedule's run; on again, it does."""
        import time
        self.auto("add", title="Sweep", prompt="Go.", when="every 30 minutes")
        t = int(time.time() * 1000)
        with self.mock.patch.object(self.au, "plugin_off", lambda name: name == "schedules"):
            self.assertEqual(self.round(t + 31 * 60000), [])
            self.assertFalse(self.auto("show", id="1")["active"])
        self.assertTrue(self.auto("show", id="1")["active"])
        fired = self.round(t + 62 * 60000)
        self.assertEqual([(f["automation"], f["why"]) for f in fired], [("APP-A1", "time")])

    def test_the_last_50_runs_are_kept_each_with_how_it_ended(self):
        self.auto("add", title="Sweep", prompt="Go.", when="hourly")
        for _ in range(53):
            self.auto("run-now", id="1")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            ts = {t["id"]: t for t in s.data["tasks"]}
            ts[53].update(state="done", quiet="nothing")
            ts[52].update(state="done", quiet="told", told="All green.")
            ts[51].update(state="done", merged=True)
            ts[50].update(state="ready")
            s.data["tasks"].remove(ts[49])
            s.dirty = True
        runs = self.auto("show", id="1")["runs"]
        self.assertEqual((len(runs), runs[0]["task"], runs[-1]["task"]), (50, "APP-4", "APP-53"))
        self.assertEqual([r["ended"] for r in runs[-6:]], ["working", "removed", "ready", "merged", "told", "nothing"])
        self.assertTrue(all("at" in r and "task" in r for r in runs))

    def test_a_one_off_leaves_the_list_after_its_run(self):
        import datetime
        a = self.auto("add", title="Renew the domain", prompt="Remind them.", when="once tomorrow 9:00")
        self.assertTrue(a["once"])
        due = a["next_run"]
        self.assertEqual(self.round(due - 60000), [])
        fired = self.round(due + 1000)
        self.assertEqual([(f["automation"], f["task"], f["why"]) for f in fired], [("APP-A1", "APP-1", "time")])
        self.assertEqual(self.auto("list", all=False), [])  # gone from the list; its task carries on by itself
        self.assertEqual(self.task(1)["automation_title"], "Renew the domain")
        self.assertEqual(self.round(due + 60000), [])

    def test_a_run_missed_while_the_machine_was_off_runs_once(self):
        a = self.auto("add", title="Sweep", prompt="Go.", when="every 30 minutes")
        back = a["next_run"] + 8 * 3600000  # off for eight hours: sixteen runs missed
        self.assertEqual(len(self.round(back)), 1)
        self.assertEqual(self.round(back + 15000), [])
        nxt = self.auto("show", id="1")["next_run"]
        self.assertTrue(back < nxt <= back + 30 * 60000 + 60000, (back, nxt))

    def test_an_archived_spaces_schedules_stop(self):
        a = self.auto("add", title="Sweep", prompt="Go.", when="every 30 minutes", space="sp1")
        self.auto("add", title="Other space's", prompt="Go.", when="every 30 minutes", space="sp2")
        self.auto("add", title="Paused by hand", prompt="Go.", when="every 30 minutes", space="sp1")
        self.auto("pause", id="3")
        with self.mock.patch.object(self.au, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            out = self.auto("pause", space="sp1", all=True)
            self.assertEqual([(x["id"], x["space_paused"], x["active"]) for x in out], [(1, True, False), (3, True, False)])
            fired = self.round(a["next_run"] + 1000)
            self.assertEqual([f["automation"] for f in fired], ["APP-A2"])
            out = self.auto("resume", space="sp1", all=True)
        self.assertEqual([(x["id"], x["space_paused"], x["paused"], x["active"]) for x in out], [(1, False, False, True), (3, False, True, False)])
        with self.assertRaises(self.Fail):
            self.auto("pause")  # neither an id nor a space

    def at(self, y, mo, d, h, mi=0):
        import datetime
        return int(datetime.datetime(y, mo, d, h, mi).timestamp() * 1000)

    def test_an_overnight_window_runs_through_the_night(self):
        """#559: a window whose end is before its start runs from its start to its end on the next day; a days filter
        names the day it starts on; its words stay as people wrote them."""
        import datetime
        nxt = lambda rule, ms: datetime.datetime.fromtimestamp(self.au.next_run(rule, ms) / 1000).strftime("%a %H:%M")
        night = self.au.parse_every("every 2 hours from 20:00 to 07:00")
        # 2026-11-23 is a Monday
        self.assertEqual(nxt(night, self.at(2026, 11, 23, 12)), "Mon 20:00")
        self.assertEqual(nxt(night, self.at(2026, 11, 23, 23, 30)), "Tue 00:00")
        self.assertEqual(nxt(night, self.at(2026, 11, 24, 3)), "Tue 04:00")
        self.assertEqual(nxt(night, self.at(2026, 11, 24, 6, 30)), "Tue 20:00")
        weekdays = self.au.parse_every("every 2 hours on weekdays from 20:00 to 07:00")
        self.assertEqual(nxt(weekdays, self.at(2026, 11, 28, 1)), "Sat 02:00")  # Friday night's window
        self.assertEqual(nxt(weekdays, self.at(2026, 11, 28, 6, 30)), "Mon 20:00")  # none starts on Saturday or Sunday
        self.assertEqual(self.au.trigger_words({"every": night}), "Every 2 hours, 20:00–7:00")
        self.assertEqual(self.au.trigger_words({"every": weekdays}), "Every 2 hours, weekdays, 20:00–7:00")
        # a daytime window is as it was
        day = self.au.parse_every("every 2 hours from 8:00 to 18:00")
        self.assertEqual(nxt(day, self.at(2026, 11, 23, 18, 30)), "Tue 08:00")
        self.assertEqual(nxt(day, self.at(2026, 11, 23, 17, 30)), "Mon 18:00")
        self.assertEqual(nxt(day, self.at(2026, 11, 23, 15, 30)), "Mon 16:00")
        # saved and run by the scheduler
        self.clock = self.at(2026, 11, 23, 19)
        a = self.auto("add", title="Night watch", prompt="Go.", when="every 2 hours from 20:00 to 07:00")
        self.assertEqual(a["next_run"], self.at(2026, 11, 23, 20))
        self.assertEqual([f["automation"] for f in self.round(self.at(2026, 11, 24, 2, 1))], ["APP-A1"])
        self.assertEqual(self.auto("show", id="1")["next_run"], self.at(2026, 11, 24, 4))

    def test_an_overnight_schedule_saved_before_the_fix_gets_its_next_run(self):
        """#559: one saved while the window looked empty has no next run; the scheduler's next round gives it one."""
        self.clock = self.at(2026, 11, 23, 12)
        self.auto("add", title="Night watch", prompt="Go.", when="every 2 hours from 20:00 to 07:00")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0]["next_run"] = None
            s.dirty = True
        self.assertEqual(self.round(self.at(2026, 11, 23, 12, 1)), [])
        self.assertEqual(self.auto("show", id="1")["next_run"], self.at(2026, 11, 23, 20))

    def test_a_rule_that_can_never_run_is_refused(self):
        """#559: a time rule with no run in it is refused when saved, never kept silently."""
        with self.assertRaisesRegex(self.Fail, "never runs"):
            self.au.parse_every("every 2 hours on ,")
        with self.assertRaisesRegex(self.Fail, "never runs"):
            self.auto("add", title="Never", prompt="Go.", when="every 2 hours on ,")
        self.assertEqual(self.auto("list", all=False), [])
        # an edit to a one-off time that has passed too (#559 review)
        self.auto("add", title="Soon", prompt="Go.", when="once tomorrow 9:00")
        with self.assertRaisesRegex(self.Fail, "That time has passed"):
            self.auto("edit", id="1", when="once 2020-01-01 09:00")
        self.assertIsNotNone(self.auto("show", id="1")["next_run"])
        self.auto("edit", id="1", title="Sooner")  # an edit that leaves its time alone is as before
        # an overnight window that ends at midnight keeps its hour in its words
        self.assertEqual(self.au.trigger_words({"every": self.au.parse_every("every 2 hours from 20:00 to 00:00")}), "Every 2 hours, 20:00–0:00")

    def stop_space(self, space):
        with self.mock.patch.object(self.au, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            self.auto("pause", space=space, all=True)

    def test_resume_refuses_a_schedule_stopped_with_its_space(self):
        """#559, #563: resume can't bring back a schedule whose space is still archived: it says so plainly and changes
        nothing, instead of answering ok and leaving it stopped. Its own pause resumes as before (SpaceResume: the rest)."""
        cores = SpaceCores(self)
        cores.archived = ["sp1"]
        self.auto("add", title="Sweep", prompt="Go.", when="every 30 minutes", space="sp1")
        self.stop_space("sp1")
        with self.assertRaisesRegex(self.Fail, "can't resume: the space \"Shop\" is archived. Nothing was changed: unarchive"):
            self.auto("resume", id="1")
        v = self.auto("show", id="1")
        self.assertEqual((v["space_paused"], v["active"]), (True, False))
        with self.mock.patch.object(self.au, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            self.auto("resume", space="sp1", all=True)  # its space back (unarchive)
        cores.archived = []
        self.auto("pause", id="1")
        self.assertTrue(self.auto("resume", id="1")["active"])

    def test_done_and_checks_fail_are_events(self):
        d = self.au.diff_events
        seen = {}
        f = lambda **kw: {"id": 1, "ref": "APP-1", "title": "x", "state": "running", "status": "working", "needs": None, "attention": None,
                          "attention_head": None, "merged": False, "automation": None, "quiet": None, **kw}
        self.assertEqual(d([f()], seen), [])
        self.assertEqual([e for e, _ in d([f(attention="Checks failing: test", attention_head="abc")], seen)], ["failed", "checks-fail"])
        self.assertEqual([e for e, _ in d([f(attention="It conflicts with main", attention_head="abc")], seen)], ["failed"])
        self.assertEqual([e for e, _ in d([f(state="done", status="done")], seen)], ["done"])
        self.assertEqual([e for e, _ in d([f(id=2, state="done", status="done", merged=True)], seen)], ["done", "merged"])
        # a schedule's quiet run is no "a task is done" (a look-around every 30 minutes would set off every such schedule)
        self.assertEqual(d([f(id=3)], seen), [("added", f(id=3))])
        self.assertEqual(d([f(id=3, state="done", status="done", quiet="nothing")], seen), [])
        self.assertEqual(self.au.EVENTS, ["added", "ready", "failed", "checks-fail", "needs-you", "done", "merged", "stalled"])

    def test_needs_you_still_sets_off_a_schedule_for_every_wait(self):
        """dmalis/shepherdr#114: news calls a wait its Assistant handles "waiting" now, but a schedule's "needs-you"
        reads the task's status, not news: it fires for a wait on a reply as for a prompt, once each, as before."""
        d = self.au.diff_events
        seen = {}
        f = lambda **kw: {"id": 1, "ref": "APP-1", "title": "x", "state": "running", "status": "working", "needs": None, "attention": None,
                          "attention_head": None, "merged": False, "automation": None, "quiet": None, **kw}
        d([f(), f(id=2)], seen)
        self.assertEqual([(e, x["id"]) for e, x in d([f(status="needs", needs="reply"), f(id=2, status="needs", needs="asks")], seen)],
                         [("needs-you", 1), ("needs-you", 2)])
        self.assertEqual(d([f(status="needs", needs="asks"), f(id=2, status="needs", needs="asks")], seen), [])
        self.assertIn("needs-you", self.au.EVENTS)

    def ready(self, **kw):
        base = dict(summary=None, details=None, proof=None, agents_md=None, pr=None, pr_title=None, pr_body=None, draft=False, nothing=False, told=None)
        return self.run_cmd(self.commands.cmd_ready, **{**base, **kw})

    def test_nothing_to_do_is_done_at_once(self):
        import shepherdr_task.news as news
        self.auto("add", title="Sweep", prompt="Go.", when="hourly", space="sp1")
        self.auto("run-now", id="1")
        with self.mock.patch.object(self.commands, "finish", self.commands.finish), \
                self.mock.patch("shepherdr_task.github.after_accept", lambda s, t: self.fail("nothing was accepted")), \
                self.mock.patch("shepherdr_task.github.live_agents", lambda key: []), self.mock.patch("shepherdr_task.github.mid_turn", lambda s, t: False):
            v = self.ready(id="1", nothing=True)
        self.assertEqual((v["state"], v["quiet"], v["summary"], v["status"]), ("done", "nothing", "Nothing to do", "done"))
        t = self.task(1)
        self.assertNotIn("told", t)
        self.assertFalse(news.untold(t))  # no message
        self.assertEqual(self.auto("show", id="1")["last"]["ended"], "nothing")

    def test_only_something_to_say_is_told_and_done(self):
        import shepherdr_task.news as news
        self.auto("add", title="Morning brief", prompt="Brief me.", when="weekdays 8:00", space="sp1")
        self.auto("run-now", id="1")
        with self.mock.patch("shepherdr_task.github.after_accept", lambda s, t: self.fail("nothing was accepted")), \
                self.mock.patch("shepherdr_task.github.live_agents", lambda key: []), self.mock.patch("shepherdr_task.github.mid_turn", lambda s, t: False):
            v = self.ready(id="1", told="Two tasks are ready for review;\n  nothing is stuck.")
        self.assertEqual((v["state"], v["quiet"], v["told"]), ("done", "told", "Two tasks are ready for review; nothing is stuck."))
        t = self.task(1)
        self.assertTrue(news.untold(t))  # its words go to its space's chat, once (news_pass)
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            line = news.news_line(s, s.find(1), {}, "told", t["told"])
        self.assertEqual(line, '<shepherdr-news task="APP-1" event="told">"Morning brief", a schedule\'s run, says: '
                               'Two tasks are ready for review; nothing is stuck.</shepherdr-news>')
        self.assertFalse(news.untold({**t, "told_sent": 5}))
        self.assertEqual(self.auto("show", id="1")["last"]["ended"], "told")

    def test_only_a_schedules_run_that_changed_nothing(self):
        self.add("By hand")
        with self.assertRaises(self.Fail) as e:
            self.ready(id="1", nothing=True)
        self.assertIn("wasn't started by a schedule", str(e.exception))
        self.auto("add", title="Sweep", prompt="Go.", when="hourly", space="sp1")
        self.auto("run-now", id="1")
        head = subprocess.run(["git", "-C", self.folder, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(2)["folder_start"] = head
            s.dirty = True
        subprocess.run(["git", "-C", self.folder, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "a change"], check=True)
        for kw in ({"nothing": True}, {"told": "Done it."}):
            with self.assertRaises(self.Fail) as e:
                self.ready(id="2", **kw)
            self.assertIn("changed things", str(e.exception))
        self.assertEqual(self.task(2)["state"], "running")  # it goes through review like any task
        with self.assertRaises(self.Fail):
            self.ready(id="2", nothing=True, told="x")
        with self.assertRaises(self.Fail):
            self.ready(id="2", told="  ")


class SpaceResume(unittest.TestCase):
    """dmalis/shepherdr#563 (upstream issue 1636): a schedule stopped with its space (archived or removed) comes back only
    when its space checks out live on the machine that serves Shepherdr now, read fresh through herdr-core (faked:
    SpaceCores). Resume and Edit through the real parser, a real list on disk, a fixed clock; starts are faked and
    counted. Everything a refusal leaves is read again from disk."""
    run_cmd, tick_at, task = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task
    auto, round = Schedules32.auto, Schedules32.round

    def setUp(self):
        Schedules32.setUp(self)
        import datetime
        self.T0 = int(datetime.datetime(2026, 11, 30, 8, 5).timestamp() * 1000)
        self.clock = self.T0

    def stop_space(self, space, ago=6 * 60_000, saved=True, close=None):
        """Archive or Remove's pause of `space` with a close of its own (`--close <id>`, the service's next unless
        given), `ago` ms back, and (saved) the service's word once it wrote the space's new state (`--saved`). Its id."""
        if close is None:
            self.closes = getattr(self, "closes", 0) + 1
            close = f"run1:{self.closes}"
        now, self.clock = self.clock, self.clock - ago
        try:
            with self.mock.patch.object(self.au, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
                self.auto("pause", space=space, all=True, close=close)
                if saved:
                    self.auto("pause", space=space, all=True, close=close, saved=True)
        finally:
            self.clock = now
        return close

    def unarchive(self, space, busy=None, issued=None):
        """The service's Unarchive: busy, its closes under way, and issued, the newest it had opened then (by default
        the newest so far). By hand: neither."""
        if busy is not None and issued is None:
            issued = f"run1:{getattr(self, 'closes', 0)}"
        with self.mock.patch.object(self.au, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            self.auto("resume", space=space, all=True, busy=busy, issued=issued)

    def cli(self, *argv, folder=None):
        """shepherdr-task auto <argv> --folder <it> --json, through cli.main as a person or the web app runs it."""
        import contextlib
        import shepherdr_task.cli as cli
        out, err = self.io.StringIO(), self.io.StringIO()
        with self.mock.patch.object(sys, "argv", ["shepherdr-task", "auto", *argv, "--folder", folder or self.folder, "--json"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main()
        return code, json.loads(out.getvalue() or "{}")

    def seed(self, space="sp1", folder=None, **kw):
        """A schedule every 30 minutes in `space`, then that space stopped (Archive or Remove's pause)."""
        v = self.auto("add", title=kw.pop("title", "Sweep"), prompt="Go.", when=kw.pop("when", "every 30 minutes"), space=space,
                      **({"folder": folder} if folder else {}), **kw)
        self.stop_space(space)
        return v["id"]

    def saved(self, n=1, folder=None):
        """The schedule as its list on disk has it, and how many tasks that list holds."""
        with self.store_mod.Store(self.store_mod.locate(folder or self.folder), write=False) as s:
            a = next(x for x in s.data.get("automations") or [] if x["id"] == n)
            return {k: v for k, v in a.items() if k != "trigger"}, len(s.data["tasks"])

    def refused(self, *argv, words, folder=None, n=1):
        """The command is refused with these words and leaves the schedule, its tasks and the starts as they were."""
        before = self.saved(n, folder)
        code, out = self.cli(*argv, folder=folder)
        self.assertEqual(code, 1, out)
        self.assertRegex(out.get("error") or "", words)
        self.assertEqual(self.saved(n, folder), before)
        self.assertEqual(self.started, [])
        return out["error"]

    def remote(self, spaces, **kw):
        """This machine is vm-box (C-vm); mini (C-mini), linked as "mini", serves and calls this one "vm"."""
        cores = SpaceCores(self, me="C-vm", name="vm-box").link("mini", "C-mini")
        return cores.serve("C-mini", spaces=spaces, names={"vm": "C-vm"}, **{"imported": ["", "vm"], **kw})

    # ---- Resume ---------------------------------------------------------------------------------------------------

    def test_a_live_space_brings_it_back_and_it_runs_once_at_its_next_time(self):
        SpaceCores(self)
        self.seed()
        code, v = self.cli("resume", "1")
        self.assertEqual(code, 0, v)
        self.assertEqual((v["space_paused"], v["paused"], v["active"]), (False, False, True))
        self.assertIn("\"Sweep\" resumed in the space \"Shop\"", v.get("said") or "")
        a, tasks = self.saved()
        self.assertNotIn("space_paused", a)
        self.assertEqual(a["next_run"], self.T0 + 25 * 60000)  # 8:30, the next of every 30 minutes
        self.assertEqual((tasks, self.started), (0, []))  # resume itself starts nothing
        self.assertEqual(self.round(a["next_run"] - 1000), [])
        fired = self.round(a["next_run"] + 1000)
        self.assertEqual([f["automation"] for f in fired], ["APP-A1"])
        self.assertEqual([x[2] for x in self.started], ["sp1"])
        self.assertEqual(self.saved()[1], 1)

    def test_a_pause_by_hand_or_by_the_provider_stays_through_the_spaces_return(self):
        SpaceCores(self)
        self.auto("add", title="By hand", prompt="Go.", when="every 30 minutes", space="sp1")
        self.auto("pause", id="1")
        self.auto("add", title="Provider", prompt="Go.", when="every 30 minutes", space="sp1")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            a = s.data["automations"][1]
            a["paused"], a["last_error"], s.dirty = True, {"at": 1, "message": "Rate limited", "kind": "provider"}, True
        self.stop_space("sp1")
        for n, words in ((1, "still paused by hand"), (2, "still paused after the provider stopped a run")):
            code, v = self.cli("resume", str(n))
            self.assertEqual(code, 0, v)
            self.assertEqual((v["space_paused"], v["paused"], v["active"]), (False, True, False))
            self.assertIn(f"is back in the space \"Shop\", but it is {words}: resume it again", v["said"])
            self.assertEqual(self.saved(n)[0]["paused"], True)
        code, v = self.cli("resume", "1")  # now its own pause, as before
        self.assertEqual((code, v["active"]), (0, True))
        self.assertEqual(self.started, [])

    def test_a_schedule_paused_by_hand_resumes_as_before_once_its_space_checks_out(self):
        """The control: an ordinary pause, a live space."""
        SpaceCores(self)
        self.auto("add", title="Sweep", prompt="Go.", when="every 30 minutes", space="sp1")
        self.auto("pause", id="1")
        code, v = self.cli("resume", "1")
        self.assertEqual((code, v["active"], v["paused"]), (0, True, False))

    def test_an_archived_destination_is_refused_and_nothing_changes(self):
        """The control on main too: an archived space refuses."""
        cores = SpaceCores(self)
        cores.archived = ["sp1"]
        self.seed()
        self.refused("resume", "1", words="archived")

    def test_archived_and_removed_each_say_their_own_reason(self):
        cores = SpaceCores(self)
        self.seed()
        cores.archived = ["sp1"]
        self.refused("resume", "1", words=r"^\"Sweep\" can't resume: the space \"Shop\" is archived\. Nothing was changed: unarchive that space, or move it")
        cores.archived, cores.doc["spaces"] = [], []
        self.refused("resume", "1", words=r"^\"Sweep\" can't resume: the space sp1 was removed\. Nothing was changed: move it to a live space \(.*auto edit APP-A1 --space")
        cores.archived = ["sp1"]  # Remove takes it out of the list and may leave its archived id behind
        self.refused("resume", "1", words="the space sp1 was removed")

    def test_when_the_serving_machine_cant_be_checked_it_stays_stopped(self):
        self.seed(space="sp2")
        live = [{"id": "sp2", "name": "Shop", "machine": "vm"}]
        cases = []
        c = self.remote(live)
        c.links["mini"]["state"] = "unreachable"
        cases.append((c, "mini, the machine that serves Shepherdr, can't be reached now"))
        c = self.remote(live).link("mac", "C-mac")
        c.cores["C-mac"]["shepherdr.host"] = {"id": "C-mac", "at": 5000}  # Serve from moved while this one was away
        cases.append((c, "hasn't caught up"))
        c = self.remote(live)
        c.cores["C-mini"]["shepherdr.node"]["serving"] = False
        cases.append((c, "isn't running, or doesn't serve now"))
        c = self.remote(live)
        c.cores["C-mini"]["shepherdr.node"]["at"] = self.T0 - 10 * 60000  # its service stopped writing
        cases.append((c, "isn't running, or doesn't serve now"))
        c = self.remote(live)
        del c.links["mini"]
        cases.append((c, "no link to the machine that serves Shepherdr"))
        c = SpaceCores(self, me="C-vm", name="vm")  # no record, and no service of its own here
        c.cores["C-vm"] = {}
        cases.append((c, "no machine is named as serving Shepherdr"))
        c = self.remote(live)
        c.cores["C-mini"]["shepherdr.host"] = {"id": "C-mac", "at": 9000}  # it doesn't think it serves
        cases.append((c, "doesn't agree that it serves"))
        for cores, words in cases:
            with self.subTest(words=words), self.mock.patch("shepherdr_task.space_check.rpc", cores):
                self.refused("resume", "1", words=rf"^Can't check the space: .*{re.escape(words)}.*stays stopped and nothing was changed")

    def test_a_space_with_the_same_id_on_another_core_isnt_this_one(self):
        # mini's own sp1 is live; this machine's sp1 is gone. sp2 is this machine's, live.
        self.remote([{"id": "sp1", "name": "Mini's", "machine": None}, {"id": "sp2", "name": "Shop", "machine": "vm"}])
        self.seed(space="sp1")
        self.seed(space="sp2", title="Other")
        self.refused("resume", "1", words=r"^Can't check the space: the serving machine's list doesn't have it, and it can't show that a space of this machine was removed\..*; move it to a live space")
        code, v = self.cli("resume", "2")
        self.assertEqual((code, v["active"]), (0, True), v)
        self.assertIn("in the space \"Shop\"", v["said"])

    def test_unclear_membership_or_archive_ownership_cant_be_checked(self):
        self.seed(space="sp2")
        mine = {"id": "sp2", "name": "Shop", "machine": "vm"}
        for spaces, kw, words in (
                ([mine], {"archived": ["sp2"]}, "archived spaces name sp2, which may be this space in another machine's words"),
                ([mine], {"archived": ["old-mini/sp2"]}, "may be this space"),
                ([{**mine, "machine": "old-name"}], {}, "names this space for a machine it can't name"),
                ([], {"imported": [""]}, "can't show that a space of this machine was removed"),
                # carried over, and a sibling under "vm": that name may have been an older core's
                ([{"id": "sp3", "name": "Other", "machine": "vm"}], {}, "can't show that a space of this machine was removed")):
            with self.subTest(words=words):
                self.remote(spaces, **kw)
                self.refused("resume", "1", words=f"^Can't check the space: .*{re.escape(words)}")
        self.remote([mine], archived=["vm/sp2"])  # in the serving machine's own words: archived for sure
        self.refused("resume", "1", words="the space \"Shop\" is archived")

    def test_a_link_that_answers_for_another_core_part_way_cant_be_checked(self):
        cores = self.remote([{"id": "sp2", "name": "Shop", "machine": "vm"}])
        cores.cores["C-other"] = {**cores.cores["C-mini"], "shepherdr.node": {**cores.cores["C-mini"]["shepherdr.node"], "id": "C-other"}}

        def swap(m, p):
            if m == "doc.get" and p.get("name") == "shepherdr" and p.get("on") == "mini":
                cores.links["mini"]["id"] = "C-other"
        cores.hooks.append(swap)
        self.seed(space="sp2")
        self.refused("resume", "1", words="^Can't check the space: the link to mini changed while checking")

    def test_a_change_while_its_space_is_checked_leaves_it_stopped(self):
        cores = SpaceCores(self)
        self.seed()
        mark = self.saved()[0]["space_pause_mark"]
        # its space stopped again (Archive pauses the lists before it saves the archived state) during the read: outside the
        # list's lock, so this doesn't wait for it
        cores.hooks.append(lambda m, p: p.get("name") == "shepherdr" and not cores.hooks.clear() and self.stop_space("sp1"))
        code, out = self.cli("resume", "1")
        self.assertEqual(code, 1, out)
        self.assertIn("changed while its space was checked", out["error"])
        a, tasks = self.saved()
        self.assertEqual((a["space_paused"], tasks, self.started), (True, 0, []))
        self.assertNotEqual(a["space_pause_mark"], mark)

    def test_a_close_not_saved_yet_holds_the_resume_and_its_archive_shows_once_it_lands(self):
        """Archive and Remove stop the schedules first and save the space's new state after, however long that takes:
        until the service says it is saved, a space still read as live isn't trusted. An archive already in the list
        is said at once."""
        cores = SpaceCores(self)
        self.seed()
        self.stop_space("sp1", ago=0, saved=False)  # Archive again: its state not written yet
        self.refused("resume", "1", words=r"^\"Sweep\" can't resume yet: the space sp1 is being archived or removed, and that isn't saved yet\. Nothing was changed: try again in a moment\. If it stopped part way, archive that space and unarchive it\.$")
        cores.archived = ["sp1"]  # it landed; the service's word hasn't come yet
        self.refused("resume", "1", words="^\"Sweep\" can't resume: the space \"Shop\" is archived")

    def test_unarchive_leaves_a_close_still_under_way_and_clears_one_that_stopped_part_way(self):
        """Unarchive while another Archive of the same space is under way (the service says which: --busy) doesn't
        clear that close: its schedules stay held until it is saved. One no run of the service finishes any more (not
        in --busy) is over. By hand (no --busy), every close stays."""
        import shepherdr_task.space_close as sc
        SpaceCores(self)
        self.seed()
        second = self.stop_space("sp1", ago=0, saved=False)  # registered, its pause done, its write not yet
        self.unarchive("sp1", busy=second)
        self.assertEqual(sc.of("sp1")["ids"], [second])
        self.stop_space("sp1", ago=0, saved=False)  # (the second Archive's own pause, after Unarchive)
        self.refused("resume", "1", words="can't resume yet: the space sp1 is being archived or removed")
        self.unarchive("sp1")  # by hand: both stay
        self.assertEqual(sc.of("sp1")["open"], 2)
        self.unarchive("sp1", busy="")  # neither is under way: both stopped part way
        self.assertEqual(sc.of("sp1")["open"], 0)
        self.stop_space("sp1")
        self.assertEqual(self.cli("resume", "1")[0], 0)
        self.assertNotIn("space_paused", self.saved()[0])

    def test_an_unarchive_late_to_its_lock_leaves_a_close_opened_since(self):
        """The service lists its closes under way before shepherdr-task takes the lock: an Archive opened meanwhile isn't in
        that list, but its id is newer than the newest the service had then (--issued), so it stays, and so do the
        schedules it stopped."""
        import shepherdr_task.space_close as sc
        SpaceCores(self)
        self.seed()  # run1:1, saved
        snapshot = ("", f"run1:{self.closes}")  # nothing under way, run1:1 the newest
        new = self.stop_space("sp1", ago=0, saved=False)  # run1:2: opened after the snapshot
        self.unarchive("sp1", busy=snapshot[0], issued=snapshot[1])
        self.assertEqual(sc.of("sp1")["ids"], [new])
        self.assertTrue(self.saved()[0]["space_paused"], "Unarchive leaves what that Archive stopped stopped")
        self.refused("resume", "1", words="can't resume yet: the space sp1 is being archived or removed")
        self.unarchive("sp1", busy="")  # its snapshot now has run1:2, not under way: over
        self.assertEqual(sc.of("sp1")["open"], 0)

    def test_another_service_process_close_stays_until_its_machine_has_a_new_one(self):
        """During Serve from another machine's service may still be archiving: its close (its core id in the id) stays
        until that machine's node record names a newer process of its service. This machine's service restarted (its
        node record names another run): its old close is over. A close with no machine in its id stays."""
        import shepherdr_task.space_close as sc
        cores = SpaceCores(self).link("vm", "C-vm")
        cores.cores["C-mini"]["shepherdr.node"]["run"] = "run1"
        cores.cores["C-vm"]["shepherdr.node"] = {"id": "C-vm", "run": "run7", "at": "now", "serving": False}
        self.seed()
        theirs = self.stop_space("sp1", ago=0, saved=False, close="C-vm/run7:1")
        mine_before = self.stop_space("sp1", ago=0, saved=False, close="C-mini/run0:4")
        bare = self.stop_space("sp1", ago=0, saved=False, close="run0:5")
        self.unarchive("sp1", busy="")
        self.assertEqual(sc.of("sp1")["ids"], sorted([theirs, bare]), mine_before)
        self.assertTrue(self.saved()[0]["space_paused"])
        self.refused("resume", "1", words="can't resume yet: the space sp1 is being archived or removed")
        cores.links["vm"]["state"] = "offline"  # no answer is no proof
        self.unarchive("sp1", busy="")
        self.assertIn(theirs, sc.of("sp1")["ids"])
        cores.links["vm"]["state"] = "connected"
        cores.cores["C-vm"]["shepherdr.node"]["run"] = "run8"  # its service restarted
        self.unarchive("sp1", busy="")
        self.assertEqual(sc.of("sp1")["ids"], [bare])

    def test_a_close_of_the_space_while_it_is_checked_refuses_the_save(self):
        """A close that starts after the space was read and is saved before the resume's save still moves the count."""
        cores = SpaceCores(self)
        cores.doc["spaces"].append({"id": "sp9", "name": "Notes", "folder": "/n", "machine": None})
        self.seed()
        nodes = []

        def archive_sp9_after_the_read(m, p):
            if m == "doc.get" and p.get("name") == "shepherdr.node":
                nodes.append(1)
                if len(nodes) == 2:  # the node read after the list's: Archive of sp9 runs whole, saved
                    self.stop_space("sp9", ago=0)
                    cores.archived = ["sp9"]
        cores.hooks.append(archive_sp9_after_the_read)
        before = self.saved()
        self.refused("edit", "1", "--space", "sp9", words=r"^\"Sweep\" changed while the space was checked")
        self.assertEqual(self.saved(), before)

    def test_a_check_asked_before_it_came_back_cant_start_a_run(self):
        """A check the scheduler asked before the stop (or again after a restart) answers for reasons from then: once
        it is back, only a check asked since counts (schedule_gate's `back`)."""
        SpaceCores(self)
        self.seed()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            a = s.data["automations"][0]
            a["check"], a["checking"], s.dirty = "true", {"since": 1, "whys": [["time", None]]}, True
        self.assertEqual(self.cli("resume", "1")[0], 0)
        import shepherdr_task.schedule_gate as gate
        back = self.saved()[0]["space_back"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:  # a new reason waits on a new check
            s.data["automations"][0]["checking"], s.dirty = {"since": self.T0, "whys": [["time", None]]}, True
        old = {"folder": self.folder, "id": 1, "command": "true", "why": ["time"], "back": None}
        report = {"fired": []}
        gate.settle(old, "work", "", report)
        self.assertEqual((report["fired"], self.started), ([], []))
        self.assertIn("checking", self.saved()[0])
        gate.settle({**old, "back": back}, "work", "", report)
        self.assertEqual(len(report["fired"]), 1)

    def test_a_one_off_whose_time_passes_while_its_space_is_checked_stays_paused(self):
        cores = SpaceCores(self)
        self.seed(when="once 2026-11-30 09:00")
        self.clock = self.T0 + 54 * 60_000  # 8:59
        cores.hooks.append(lambda m, p: m == "doc.get" and p.get("name") == "shepherdr" and setattr(self, "clock", self.T0 + 56 * 60_000))
        self.refused("resume", "1", words="^\"Sweep\" was a one-off whose time has passed, so it stays paused")

    def test_after_a_host_move_that_may_have_kept_an_older_list_an_older_stop_cant_be_checked(self):
        """Serve from while the old host was offline keeps the new host's own, older list: an archive or removal saved on
        the old host before may be missing there. The host record's `unproven` says since when, and every later move
        carries it on (a connected move copies that same list); a record from before this change has none, so its own
        time stands. A stop after it went through the new host; a space added after it has its whole past there."""
        cores = SpaceCores(self)
        self.seed()  # stopped at 7:59
        lost = self.T0 - 3 * 60_000
        words = r"^Can't check the space: Shepherdr moved to the machine that serves it while the machine before may have been offline.*nothing was changed; move it to a space added since then \(.*auto edit APP-A1 --space"
        for rec in ({"at": lost, "unproven": lost}, {"at": self.T0, "unproven": lost}, {"at": lost}):  # offline; a move after; a record from before
            for docs in cores.cores.values():
                docs["shepherdr.host"] = {"id": "C-mini", "by": "C-mini", **rec}
            with self.subTest(rec=rec):
                self.refused("resume", "1", words=words)
        # a move to a space as old as the list's gap is refused too; to one added since, it moves (and resumes)
        cores.doc["spaces"] += [{"id": "sp8", "name": "Old", "folder": "/o", "machine": None, "at": lost - 1},
                                {"id": "sp9", "name": "Notes", "folder": "/n", "machine": None, "at": lost + 1}]
        self.refused("edit", "1", "--space", "sp8", words=words.replace("^", "^", 1))
        self.assertEqual(self.cli("edit", "1", "--space", "sp9")[0], 0)
        self.assertEqual(self.saved()[0]["space_pause_at"], 0)  # its new space counts for its whole past
        self.assertEqual(self.cli("resume", "1")[0], 0)
        self.clock += 10 * 60_000
        self.stop_space("sp9")  # 8:09, after the gap
        self.assertEqual(self.cli("resume", "1")[0], 0)

    def test_a_space_missing_from_a_list_with_a_gap_isnt_called_removed(self):
        """The list may lack what changed before its gap: a space it doesn't hold may never have reached it, so a stop
        before then can't be checked (a stop after it: removed)."""
        cores = SpaceCores(self)
        self.seed()  # 7:59
        cores.doc["spaces"] = []
        for docs in cores.cores.values():
            docs["shepherdr.host"] = {"id": "C-mini", "at": self.T0, "by": "C-mini", "unproven": self.T0 - 60_000}
        self.refused("resume", "1", words=r"^Can't check the space: Shepherdr moved .*move it to a space added since then")
        self.stop_space("sp1", ago=0)  # 8:05, after the gap
        self.refused("resume", "1", words=r"^\"Sweep\" can't resume: the space sp1 was removed")

    def test_a_gap_on_any_record_of_the_serving_machine_counts(self):
        """Records of the same host may differ (a move reached some machines only): the latest gap any of them names
        counts, not this machine's alone."""
        cores = SpaceCores(self).link("vm", "C-vm")
        self.seed()
        cores.cores["C-vm"]["shepherdr.host"] = {"id": "C-mini", "at": 1000, "by": "C-mini", "unproven": self.T0 - 60_000}
        self.refused("resume", "1", words=r"^Can't check the space: Shepherdr moved")

    def test_a_host_record_with_no_gap_is_trusted(self):
        cores = SpaceCores(self)
        self.seed()
        for docs in cores.cores.values():
            docs["shepherdr.host"] = {"id": "C-mini", "at": self.T0, "by": "C-mini", "unproven": None}
        self.assertEqual(self.cli("resume", "1")[0], 0)

    def test_a_close_counted_while_a_move_saves_finds_it_moved_and_stops_it(self):
        """Archive of the new space counted after the move's last look but before its save: it waits for that save (one
        lock), then finds the schedule in that space and stops it again; Resume then waits for that close."""
        import threading
        import shepherdr_task.space_close as sc
        cores = SpaceCores(self)
        cores.doc["spaces"].append({"id": "sp9", "name": "Notes", "folder": "/n", "machine": None})
        self.seed()
        reads, done, archive = [], [], []
        main = threading.current_thread()
        say = self.au.say

        def quiet(args, view, msg):  # the thread's words stay out of the command's own
            if threading.current_thread() is main:
                say(args, view, msg)
        p = self.mock.patch.object(self.au, "say", quiet)
        p.start()
        self.addCleanup(p.stop)

        def run():
            self.au.space_pause(self.argparse.Namespace(space="sp9", all=True, close="run1:99", saved=False, busy=None, json=True), True)
            done.append(self.saved()[0]["space"])

        def archive_during_the_save(m, q):
            if m == "doc.get" and q.get("name") == "shepherdr.host":
                reads.append(1)
                if len(reads) == 3:  # still(): inside the edit's store, its lock held
                    archive.append(threading.Thread(target=run))
                    archive[0].start()
                    archive[0].join(0.3)
                    self.assertEqual(done, [])  # it waits for the move's save
        cores.hooks.append(archive_during_the_save)
        with self.mock.patch.object(self.au, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            self.assertEqual(self.cli("edit", "1", "--space", "sp9")[0], 0)
            archive[0].join(10)
        self.assertEqual(done, ["sp9"])
        a = self.saved()[0]
        self.assertEqual((a["space"], a["space_paused"]), ("sp9", True))
        self.assertEqual(sc.of("sp9")["ids"], ["run1:99"])
        cores.hooks.clear()
        self.refused("resume", "1", words="can't resume yet: the space sp9 is being archived or removed")

    def test_a_serving_machine_that_changes_before_the_save_refuses_it(self):
        """Serve from between the check and the save: the list checked may not be the one Shepherdr serves now."""
        cores = SpaceCores(self)
        cores.doc["spaces"].append({"id": "sp9", "name": "Notes", "folder": "/n", "machine": None})
        self.seed()
        nodes = []

        def serve_from(m, q):
            if m == "doc.get" and q.get("name") == "shepherdr.node":
                nodes.append(1)
                if len(nodes) == 2:  # the check read the host record already
                    cores.cores["C-mini"]["shepherdr.host"] = {"id": "C-mini", "at": 2000, "by": "C-mini", "unproven": None}
        cores.hooks.append(serve_from)
        words = r"^Shepherdr's serving machine changed, or couldn't be read again, while the space was checked"
        self.refused("edit", "1", "--space", "sp9", words=words)
        nodes.clear()
        cores.cores["C-mini"]["shepherdr.host"]["at"] = 1000
        self.refused("resume", "1", words=words)

    def test_a_gap_that_comes_back_before_the_save_refuses_it(self):
        """A machine linked from here comes back while the space is checked, its record of the same serving machine
        naming a gap the check didn't see: the save applies it too (a move counts the new space's whole past)."""
        cores = SpaceCores(self).link("vm", "C-vm", state="offline")
        cores.doc["spaces"].append({"id": "sp9", "name": "Notes", "folder": "/n", "machine": None})
        self.seed()  # 7:59
        nodes = []

        def comes_back(m, q):
            if m == "doc.get" and q.get("name") == "shepherdr.node":
                nodes.append(1)
                if len(nodes) == 2:
                    cores.links["vm"]["state"] = "connected"
                    cores.cores["C-vm"]["shepherdr.host"] = {"id": "C-mini", "at": 900, "by": "C-mini", "unproven": self.T0 - 60_000}
        cores.hooks.append(comes_back)
        words = r"^Shepherdr's serving machine changed, or couldn't be read again"
        for op in (("edit", "1", "--space", "sp9"), ("resume", "1")):
            with self.subTest(op=op[0]):
                nodes.clear()
                cores.links["vm"]["state"] = "offline"
                before = self.saved()
                self.refused(*op, words=words)
                self.assertEqual(self.saved(), before)

    def test_a_newer_host_on_another_linked_machine_before_the_save_refuses_it(self):
        """Serve from reached only a third machine linked from here between the check and the save: here and the
        serving machine's own records are unchanged, but that one says another machine serves now."""
        cores = SpaceCores(self).link("vm", "C-vm")
        cores.doc["spaces"].append({"id": "sp9", "name": "Notes", "folder": "/n", "machine": None})
        self.seed()
        nodes = []

        def serve_from_elsewhere(m, q):
            if m == "doc.get" and q.get("name") == "shepherdr.node":
                nodes.append(1)
                if len(nodes) == 2:
                    cores.cores["C-vm"]["shepherdr.host"] = {"id": "C-vm", "at": 5000, "by": "C-vm", "unproven": None}
        cores.hooks.append(serve_from_elsewhere)
        before = self.saved()
        self.refused("edit", "1", "--space", "sp9", words=r"^Shepherdr's serving machine changed, or couldn't be read again")
        self.assertEqual(self.saved(), before)

    def test_resume_with_a_space_gives_the_edit_command(self):
        SpaceCores(self)
        self.seed()
        self.refused("resume", "1", "--space", "sp9", words=r"^Resume runs a schedule in the space it has\. Nothing was changed: to move it, run `.*auto edit 1 --space sp9 --folder .*`, then resume it\.")
        # with --all too, before every schedule of that space comes back
        self.seed(space="sp9", title="Other")
        other = self.saved(2)
        self.refused("resume", "1", "--space", "sp9", "--all", words=r"^Resume runs a schedule in the space it has")
        self.assertEqual(self.saved(2), other)

    def test_the_seams_it_relies_on(self):
        """dmalis/shepherdr#563's seams: the documents core/host.js names (and how old a node record may be), herdr-core's
        call through carry_over.rpc, every reason schedule_gate holds a run for, and the service's Resume call."""
        import inspect
        import shepherdr_task.carry_over as co
        import shepherdr_task.space_check as sc
        import shepherdr_task.space_resume as sr
        host = __import__("pathlib").Path(ROOT, "core", "host.js").read_text()
        self.assertIn(f'HOST_DOC = "{sc.HOST_DOC}"', host)
        self.assertIn(f'NODE_DOC = "{sc.NODE_DOC}"', host)
        self.assertIn("NODE_STALE = 3 * 60_000", host)
        self.assertEqual(sc.NODE_STALE_MS, 3 * 60_000)
        self.assertEqual(list(inspect.signature(co.rpc).parameters)[:3], ["session", "calls", "timeout"])
        gate = __import__("pathlib").Path(ROOT, "mods", "tasks", "bin", "shepherdr_task", "schedule_gate.py").read_text()
        # the reasons the gate keeps (each a record with its "whys"): Resume drops every one
        kept = {"".join(m) for m in re.findall(r'a(?:\.setdefault\("(\w+)", |\["(\w+)"\] = |\.get\("(\w+)"\) or )\{[^\n]*?"whys"', gate)}
        self.assertEqual(kept, set(sr.HELD))
        serve_from = __import__("pathlib").Path(ROOT, "service", "serve-from.ts").read_text()
        self.assertIn("const next = { id: toId, at: now, by: me.id, unproven: same || ran ? before : now };", serve_from)
        self.assertIn("const before = latestCut(seen);", serve_from)  # the latest of every record read (host-cut.test.ts)
        # the copied list's own machine's record, read before the new one is written, and every linked one
        self.assertIn("if (was !== null) seen.push((await getDoc(HOST_DOC, was)", serve_from)
        self.assertIn("for (const m of new Set([...connected, ...(to ? [to] : [])])) if (m !== was) seen.push(", serve_from)
        self.assertLess(serve_from.index("const before = latestCut(seen);"), serve_from.index("await setDoc(HOST_DOC, next, null);"))
        # no newer host named elsewhere: checked before the list is copied and again just before the new record
        self.assertEqual(serve_from.count("if (await behind()) fail(BEHIND);"), 2)
        self.assertLess(serve_from.index("if (await behind()) fail(BEHIND);"), serve_from.index('const doc = (await getDoc("shepherdr", was)).value;'))
        self.assertLess(serve_from.rindex("if (await behind()) fail(BEHIND);"), serve_from.index("const next = { id: toId"))
        host_ts = __import__("pathlib").Path(ROOT, "service", "host.ts").read_text()
        self.assertIn("settingsGuard: SETTINGS_GUARD, run: closeRun, at: Date.now() };", host_ts)  # the node record's process
        self.assertIn("await setDoc(HOST_DOC, next, null);", serve_from)
        self.assertIn('"back": a.get("space_back")', gate)
        self.assertIn('if j.get("back") != a.get("space_back"):', gate)
        main = __import__("pathlib").Path(ROOT, "service", "main.ts").read_text()
        self.assertIn("const r = await scheduleOp(at, body.op);", main)
        self.assertIn("return json(r);", main)
        # the close is saved once its state is written: Archive's write, and Remove's act
        self.assertIn('"auto", "pause", "--space", bare, "--all", "--close", close, "--folder"', main)
        self.assertIn('"auto", "pause", "--space", bare, "--all", "--close", close, "--saved"', main)
        self.assertIn('"--all", ...busyCloses(), "--folder"', main)
        self.assertIn("const close = openClose(host.me?.id);", main)  # the close names its machine (another process's stays)
        tool = __import__("pathlib").Path(ROOT, "service", "schedule-tool.ts").read_text()
        self.assertIn('[`--busy=${[...busy].join(",")}`, `--issued=${closeRun}:${closes}`]', tool)
        self.assertIn('try { await store.set("spaces-chat", bar); } finally { await closing?.(); }', main)
        self.assertIn("const r = await act(hub, body, compat).finally(() => closing?.());", main)

    # ---- Edit: moving it ------------------------------------------------------------------------------------------

    def test_a_move_to_a_live_space_in_a_plain_folder_keeps_it_stopped_until_resume(self):
        cores = SpaceCores(self)
        cores.doc["spaces"] = [{"id": "sp9", "name": "Notes", "folder": "/n", "machine": None}, {"id": "sp8", "name": "Old", "machine": None}]
        cores.archived = ["sp8"]
        plain = os.path.join(self.tmp, "notes")
        os.makedirs(plain)
        self.seed(folder=plain, parent="t5", set=["review=off"])
        with self.store_mod.Store(self.store_mod.locate(plain)) as s:
            s.data["automations"][0]["runs"], s.dirty = [{"at": 1, "why": "time", "task": "NOTES-1"}], True
        before = self.saved(folder=plain)[0]
        self.refused("resume", "1", folder=plain, words="the space sp1 was removed")
        self.refused("edit", "1", "--space", "sp8", folder=plain, words=r"^\"Sweep\" can't move there: the space \"Old\" is archived")
        code, v = self.cli("edit", "1", "--space", "sp9", folder=plain)
        self.assertEqual(code, 0, v)
        a = self.saved(folder=plain)[0]
        self.assertEqual((a["space"], a["space_paused"], a.get("parent")), ("sp9", True, None))
        self.assertEqual({k: a[k] for k in ("id", "runs", "set", "mode", "every", "space_pause_mark")},
                         {k: before[k] for k in ("id", "runs", "set", "mode", "every", "space_pause_mark")})
        self.assertEqual(self.started, [])
        code, v = self.cli("resume", "1", folder=plain)
        self.assertEqual((code, v["active"], v["space"]), (0, True, "sp9"), v)
        self.assertIn("in the space \"Notes\"", v["said"])
        self.assertEqual(self.saved(folder=plain)[1], 0)

    def test_a_move_into_a_space_whose_close_isnt_saved_waits(self):
        """Archive of the new space stopped its schedules before this one moved in: until that close is saved, the move
        waits (and a Resume after it, through the same record)."""
        cores = SpaceCores(self)
        cores.doc["spaces"].append({"id": "sp9", "name": "Notes", "folder": "/n", "machine": None})
        self.seed()
        self.stop_space("sp9", ago=0, saved=False)
        self.refused("edit", "1", "--space", "sp9", words=r"^\"Sweep\" can't move there yet: the space sp9 is being archived or removed")

    def test_a_space_of_another_machine_is_refused_before_its_prefix_goes(self):
        cores = SpaceCores(self).link("vm", "C-vm")
        cores.doc["spaces"].append({"id": "sp9", "name": "Notes", "machine": None})
        self.seed()
        self.refused("edit", "1", "--space", "vm/sp9", words=r"^vm/sp9 is a space of vm, which isn't this machine")
        self.assertEqual(self.cli("edit", "1", "--space", "mini/sp9")[0], 0)  # this machine's own name
        self.assertEqual(self.saved()[0]["space"], "sp9")

    def test_a_space_named_in_the_serving_machines_words_for_this_one_is_this_ones(self):
        self.remote([{"id": "sp2", "name": "Shop", "machine": "vm"}, {"id": "sp1", "name": "Mini's", "machine": None}])
        self.seed()
        self.refused("edit", "1", "--space", "mini/sp1", words="is a space of mini")
        self.assertEqual(self.cli("edit", "1", "--space", "vm/sp2")[0], 0)
        self.assertEqual(self.saved()[0]["space"], "sp2")

    def test_this_machines_own_name_counts_only_when_the_serving_machine_names_no_other_so(self):
        cores = self.remote([{"id": "sp2", "name": "Shop", "machine": "vm"}])
        self.seed()
        cores.links["mini"]["state"] = "unreachable"
        self.refused("edit", "1", "--space", "vm-box/sp2", words=r"^Can't check the space vm-box/sp2: the machine that serves Shepherdr can't be reached from here now\. Nothing was changed\.$")
        cores.links["mini"]["state"] = "connected"
        cores.cores["C-mini"]["shepherdr.node"]["links"]["vm-box"] = "C-other"  # its "vm-box" is another core
        self.refused("edit", "1", "--space", "vm-box/sp2", words="^vm-box/sp2 is a space of vm-box, which isn't this machine")
        del cores.cores["C-mini"]["shepherdr.node"]["links"]["vm-box"]
        nodes = []

        def rebind(m, p):  # after the name was read for the prefix, before the space's own read
            if m == "doc.get" and p.get("name") == "shepherdr.node":
                nodes.append(1)
                if len(nodes) == 2:
                    cores.cores["C-mini"]["shepherdr.node"]["links"]["vm-box"] = "C-other"
        cores.hooks.append(rebind)
        self.refused("edit", "1", "--space", "vm-box/sp2", words=r"^Can't check the space: the serving machine doesn't name this machine vm-box now")
        cores.hooks.clear()
        del cores.cores["C-mini"]["shepherdr.node"]["links"]["vm-box"]
        self.assertEqual(self.cli("edit", "1", "--space", "vm-box/sp2")[0], 0)  # no other machine by that name there
        self.assertEqual(self.saved()[0]["space"], "sp2")


class SpaceLift(unittest.TestCase):
    """dmalis/shepherdr#1119: a schedule stopped with its space by Archive or Remove runs again by itself once the
    scheduler sees that space live (the check Resume makes, faked at its one seam: SpaceCores), and catches up once on
    what it missed. Through the scheduler's own round (automations.one_pass) on a real list on disk, a fixed clock and
    counted starts; the round's other steps are stood in for."""
    run_cmd, tick_at, task = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task
    auto, add = Schedules32.auto, Schedules32.add
    stop_space, seed, saved = SpaceResume.stop_space, SpaceResume.seed, SpaceResume.saved
    MIN = 60_000

    def setUp(self):
        SpaceResume.setUp(self)
        import shepherdr_task.space_resume as space_resume
        space_resume._looked.clear()
        self.addCleanup(space_resume._looked.clear)
        self.cores = SpaceCores(self)

    def runner(self, minutes):
        """One round of the scheduler, `minutes` after T0: what it fired, as (schedule, why)."""
        import contextlib
        self.clock = self.T0 + minutes * self.MIN
        report = {"started": [], "done": [], "attention": [], "fired": []}
        m, au = self.mock, self.au
        patches = [m.patch.object(au, "STORE", self.store_mod.STORE), m.patch.object(au, "SEEN", os.path.join(self.tmp, "seen.json")),
                   m.patch.object(au, "store_files", lambda folder=None: self.store_mod.store_files(folder)),
                   m.patch.object(au, "feeds_for", lambda lists: {}), m.patch.object(au, "tick_store", lambda s, r: None),
                   m.patch.object(au, "stopped_pass", lambda r: None), m.patch.object(au, "ROUND_AFTER", ())]
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            au.one_pass(report)
        self.report = report
        return [(f["automation"], f["why"]) for f in report["fired"]]

    def show(self, n=1):
        return self.auto("show", id=str(n))

    def merge(self, *refs):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            for r in refs:
                s.find(r).update(state="done", merged=True)
            s.dirty = True

    def test_a_space_live_again_lifts_the_stop_by_itself_and_its_missed_times_run_once(self):
        self.seed()  # every 30 minutes from 8:30, stopped with its space
        self.cores.archived = ["sp1"]
        self.assertEqual(self.runner(40), [])  # 8:45: its 8:30 is missed, kept
        self.assertEqual(self.runner(70), [])  # 9:15: and its 9:00
        a, _ = self.saved()
        self.assertTrue(a["space_paused"])
        self.assertEqual([w[0] for w in a["missed"]["whys"]], ["time"])
        v = self.show()
        self.assertEqual(v["pause"]["by"], "space")
        self.assertIn("Runs again by itself once the scheduler sees its space live", v["pause"]["resumes"])
        self.cores.archived = []  # Unarchive's state written, but its resume of the schedules never came
        self.assertEqual(self.runner(80), [])  # an archived answer is asked again only after 30 minutes
        self.assertEqual(self.saved()[0]["space_paused"], True)
        self.assertEqual(self.runner(101), [("APP-A1", "caught up: time")])  # 9:46: lifted, and one run for both
        self.assertEqual([x[2] for x in self.started], ["sp1"])
        a, tasks = self.saved()
        for k in ("space_paused", "space_pause_at", "space_pause_by", "missed", "catch_up"):
            self.assertNotIn(k, a)
        self.assertEqual((a["paused"], tasks), (False, 1))
        self.assertEqual(a["next_run"], self.T0 + 115 * self.MIN)  # 10:00, its own time again
        v = self.show()
        self.assertEqual((v["active"], v.get("pause"), v["resumed"]["by"]), (True, None, "space"))
        lifted = v["runs"][-2]
        self.assertEqual((lifted["nothing"], lifted["ended"], lifted.get("task")), ("lifted", "lifted", None))
        self.assertIn("Its space \"Shop\" is live again, so the stop it took from it was lifted by itself; one run catches "
                      "up on what it missed (1 reason)", lifted["said"])
        self.assertEqual(v["runs"][-1]["why"], "caught up: time")
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertIn("Caught up: this one run covers everything this schedule missed", s.find("APP-1")["prompt"])
        self.assertEqual(self.runner(110), [])
        self.assertEqual(self.runner(116), [("APP-A1", "time")])  # then on its own time, as before the stop

    def test_merges_missed_while_stopped_are_caught_up_in_one_run(self):
        """Install each merge's case: stopped with its space, merges came in, and the space was open all along."""
        self.auto("add", title="Install each merge", prompt="Install.", when="when a task is merged", space="sp1")
        refs = [self.add(f"Fix {n}", here=True)["ref"] for n in (1, 2, 3)]
        self.assertEqual(self.runner(0), [])  # the first look only records
        self.cores.archived = ["sp1"]
        self.stop_space("sp1")
        self.merge(refs[0], refs[1])
        self.assertEqual(self.runner(5), [])
        self.assertEqual([w[0] for w in self.saved()[0]["missed"]["whys"]], [f"merged: {refs[0]}", f"merged: {refs[1]}"])
        self.cores.archived = []
        self.merge(refs[2])
        self.assertEqual(self.runner(36), [("APP-A1", f"caught up: merged: {refs[0]}; merged: {refs[1]}; merged: {refs[2]}")])
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.runner(40), [])

    def test_merges_seen_only_after_the_lift_still_make_one_run(self):
        """No round looked while it was stopped (a list from before this fix): what its first round hears is one run."""
        self.auto("add", title="Install each merge", prompt="Install.", when="when a task is merged", space="sp1")
        refs = [self.add(f"Fix {n}", here=True)["ref"] for n in (1, 2)]
        self.assertEqual(self.runner(0), [])
        self.stop_space("sp1", ago=0)
        self.merge(*refs)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0].pop("space_pause_by")  # stopped before who stopped it was kept
            s.dirty = True
        self.assertEqual(self.runner(1), [("APP-A1", f"caught up: merged: {refs[0]}; merged: {refs[1]}")])
        self.assertEqual(len(self.started), 1)

    def test_its_own_pause_and_a_stop_by_hand_stay(self):
        self.cores.doc["spaces"].append({"id": "sp2", "name": "Back office", "folder": "/y", "machine": None})
        self.auto("add", title="Mine", prompt="Go.", when="every 30 minutes", space="sp1")
        self.auto("pause", id="1")
        self.stop_space("sp1")
        self.auto("add", title="By hand", prompt="Go.", when="every 30 minutes", space="sp2")
        with self.mock.patch.object(self.au, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            self.auto("pause", space="sp2", all=True)  # no close: a stop made for the space by hand
        self.assertEqual(self.runner(40), [])
        mine, by_hand = self.show(1), self.show(2)
        self.assertEqual((mine["space_paused"], mine["paused"], mine["pause"]["by"]), (False, True, "you"))
        self.assertIn("lifted by itself; it is still paused by you", mine["runs"][-1]["said"])
        self.assertNotIn("catch_up", self.saved(1)[0])
        self.assertEqual((by_hand["space_paused"], by_hand["pause"]["words"][:30]), (True, "Stopped with its space by hand"))
        self.assertEqual(self.runner(100), [])
        self.assertEqual(self.started, [])

    def test_unarchive_and_resume_catch_up_once_too(self):
        self.seed()
        self.cores.archived = ["sp1"]
        self.assertEqual(self.runner(40), [])
        self.cores.archived = []
        SpaceResume.unarchive(self, "sp1", busy="")
        self.assertEqual(self.runner(41), [("APP-A1", "caught up: time")])
        self.stop_space("sp1", ago=0)
        self.cores.archived = ["sp1"]
        self.assertEqual(self.runner(80), [])  # its 9:00 missed
        self.cores.archived = []
        code, v = SpaceResume.cli(self, "resume", "1")
        self.assertEqual(code, 0, v)
        self.assertEqual(self.runner(81), [("APP-A1", "caught up: time")])
        self.assertEqual(len(self.started), 2)

    def test_a_close_still_being_saved_or_a_space_not_live_keeps_it_stopped(self):
        self.seed()
        self.cores.archived = ["sp1"]
        self.assertEqual(self.runner(40), [])
        self.cores.archived = []
        self.stop_space("sp1", saved=False, ago=0)  # Archive again, its state not written yet
        self.cores.calls.clear()
        self.assertEqual(self.runner(75), [])
        self.assertEqual(self.cores.calls, [])  # not even asked: a check could read it live before the archive lands
        self.assertTrue(self.saved()[0]["space_paused"])
        self.cores.doc["spaces"] = []  # removed
        with self.mock.patch.object(self.au, "store_files", lambda folder=None: self.store_mod.store_files(folder)):
            self.auto("pause", space="sp1", all=True, close="run1:1", saved=True)
        self.assertEqual(self.runner(81), [])
        self.assertTrue(self.saved()[0]["space_paused"])
        self.assertEqual(self.started, [])


class StartAfter(unittest.TestCase):
    """dmalis/shepherdr#54: a task added --after others starts by itself once they are all done. It is queued at add (no
    start needed, a start stays harmless), and a task becoming done, whichever way, wakes the scheduler so it starts
    within seconds; the tick stays the fallback and it starts once. Schedules32's real task list on disk."""
    run_cmd, tick_at, task, auto, ready = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task, Schedules32.auto, Schedules32.ready

    def add(self, title, **kw):
        """As the Assistant gives work out: added and started in one (add --start). dmalis/shepherdr#1176: --after alone
        queues nothing; start=False adds it for later."""
        if kw.get("after") and "start" not in kw:
            kw["start"] = True
        return Schedules32.add(self, title, **{k: v for k, v in kw.items() if v is not False or k != "start"})

    def setUp(self):
        Schedules32.setUp(self)
        import time
        from unittest import mock
        import shepherdr_task.github as github
        import shepherdr_task.queues as queues
        import shepherdr_task.start_after as start_after
        self.sa, self.queues, self.github, self.time = start_after, queues, github, time
        self.wake_file = os.path.join(self.tmp, "queue-wake")
        for mod, name, value in ((start_after, "WAKE", self.wake_file),
                                 (github, "after_accept", lambda s, t: None), (github, "live_agents", lambda key: []),
                                 (github, "live_helpers", lambda key: []), (github, "mid_turn", lambda s, t: False),
                                 (self.tick, "live_agents", lambda key: []), (self.tick, "prefetch", lambda s: {})):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def now_ms(self):
        return int(self.time.time() * 1000)

    def change(self, n, **fields):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(n).update(fields)
            s.dirty = True

    def woken(self):
        """Whether the scheduler was woken since the last look (and forget it)."""
        if not os.path.exists(self.wake_file):
            return False
        os.remove(self.wake_file)
        return True

    def started_refs(self):
        return [x[0] for x in self.started]

    def running(self, title, **kw):
        v = self.add(title, **kw)
        self.run_cmd(self.commands.cmd_start, id=v["ref"], now=True)
        self.started.clear()
        return v["ref"]

    def done_by_hand(self, ref):
        """Mark as done: the menu's, the person's call (shepherdr-task done)."""
        self.run_cmd(lambda a: self.commands.cmd_state(a, "done"), id=ref)

    # ---- added --after: To do until a start (#1176) ----

    def test_added_after_alone_stays_to_do_when_its_task_is_done(self):
        """dmalis/shepherdr#1176: a task added --after and never started started by itself when its task merged. Adding
        permits no work: it waits in To do, says so, and its start queues it."""
        first = self.running("First")
        v = self.add("Second", after=first, start=False)
        self.assertEqual((v["state"], v.get("queued")), ("todo", None))
        self.done_by_hand(first)
        self.assertFalse(self.woken())
        for _ in range(3):
            self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual((self.started, self.task(2)["state"]), ([], "todo"))
        self.run_cmd(self.commands.cmd_start, id="2")
        self.assertEqual((self.started_refs(), self.task(2)["state"]), (["APP-2"], "running"))

    def test_one_an_older_add_queued_goes_back_to_to_do(self):
        """dmalis/shepherdr#1176 (its review): a task an older add --after queued (queue "added", its own intent) and
        nobody started would still start by itself. The next tick puts it back in To do, what it comes after kept; its
        start then queues it. One a start queued still goes."""
        first = self.running("First")
        old = self.add("Added before", start=False)
        started = self.add("Started before", after=first)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(old["ref"])
            t.update(state="queued", queued_at=1, after=[1], queue={"space": "sp1", "parent": None, "added": True},
                     start_intent={"when": "after", "by": "agent", "at": 1})
            s.dirty = True
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), [started["ref"]])
        t = self.task(old["ref"])
        self.assertEqual((t["state"], t["after"], "queue" in t, "start_intent" in t), ("todo", [1], False, False))
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.run_cmd(self.commands.cmd_start, id=old["ref"])
        self.assertEqual(self.task(old["ref"])["state"], "running")

    def test_added_and_started_after_waits_and_starts_once_when_it_is_done(self):
        first = self.running("First")
        v = self.add("Second", after=first)
        self.assertEqual((v["state"], v["queued"], v["reason"]), ("queued", True, 'after "First"'))
        self.assertEqual(self.tick_at(self.now_ms()), [])  # First still at work
        self.assertFalse(self.woken())
        self.done_by_hand(first)
        self.assertTrue(self.woken())  # its done state saved: the scheduler goes now, not in 15 s
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])
        for _ in range(3):  # the next rounds, and the wake's: never a second start
            self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual((self.started_refs(), self.task(2)["state"]), (["APP-2"], "running"))
        self.assertEqual(self.started[0][2:], ("sp1", None))  # its space, under its space's Assistant

    def test_added_after_then_started_stays_harmless(self):
        first = self.running("First")
        self.add("Second", after=first)
        out = self.run_cmd(self.commands.cmd_start, id="2", parent="t8")
        self.assertEqual((out["queued"], out["reason"], self.task(2)["state"]), (True, 'after "First"', "queued"))
        self.assertEqual(self.started, [])
        self.assertEqual(self.task(2)["queue"]["parent"], "t8")  # the start's own parent kept for when it goes
        self.run_cmd(self.commands.cmd_start, id="2")  # again: still nothing
        self.assertEqual(self.started, [])
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])
        self.assertEqual(self.started[0][3], "t8")
        self.assertEqual(self.tick_at(self.now_ms()), [])

    def test_one_launch_across_the_wake_ticks_and_a_start(self):
        from unittest import mock

        def begin(s, t, argv, space, parent=None, hold=None, **kw):  # as DoubleStart's: its agent recorded, as the real launch does
            t["state"], t["started"] = "running", 1
            for k in ("queue", "queued_at", "held", "scheduled_for"):
                t.pop(k, None)
            t.setdefault("agents", []).append({"address": "t44", "agent": "claude", "at": self.now_ms()})
            s.dirty = True
            self.started.append((s.ref(t), argv, space, parent))
            return t["agents"][-1]
        first = self.running("First")
        self.add("Second", after=first)
        with mock.patch.object(self.commands, "begin", begin), mock.patch.object(self.tick, "begin", begin):
            self.done_by_hand(first)
            self.assertTrue(self.woken())
            self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])  # the woken round
            with self.assertRaises(self.Fail) as e:
                self.run_cmd(self.commands.cmd_start, id="2")  # the Assistant's start, a moment late
            self.assertIn("already running (t44)", str(e.exception))
            self.assertEqual(self.tick_at(self.now_ms()), [])  # the tick 15 s on
        self.assertEqual((self.started_refs(), len(self.task(2)["agents"])), (["APP-2"], 1))

    def test_start_now_still_goes_at_once(self):
        first = self.running("First")
        self.add("Second", after=first)
        self.run_cmd(self.commands.cmd_start, id="2", now=True)
        self.assertEqual(self.started_refs(), ["APP-2"])

    def test_added_after_a_task_already_done_waits_for_its_start(self):
        first = self.running("First")
        self.done_by_hand(first)
        self.woken()
        v = self.add("Second", after=first, start=False)
        self.assertEqual(v["state"], "todo")
        self.assertFalse(self.woken())
        self.assertEqual(self.tick_at(self.now_ms()), [])
        v = self.add("Third", after=first)  # added and started: nothing left to wait for, it goes at once
        self.assertEqual((self.started_refs(), self.task(3)["state"]), (["APP-3"], "running"))

    def test_a_person_can_still_hold_one_for_their_start(self):
        """The way the code already had: added without --after, then edit --after. It waits for the person's Start."""
        first = self.running("First")
        self.add("Second")
        self.run_cmd(self.commands.cmd_edit, id="2", after=first, title=None, prompt=None, prompt_file=None, here=False, worktree=False,
                     base=None, at=None, in_=None)
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.task(2)["state"], "todo")

    # ---- every way of becoming done ----

    def test_mark_as_done_frees_it(self):
        first = self.running("First")
        self.change(int(first.split("-")[1]), mode="worktree", worktree=os.path.join(self.tmp, "gone"), branch="task/1")
        self.add("Second", after=first)
        self.done_by_hand(first)  # closed unmerged, past finish(): still done
        self.assertTrue(self.task(1).get("closed_unmerged"))
        self.assertTrue(self.woken())
        # dmalis/shepherdr#745: no pull request and no commits of its own: nothing to land, so it frees as ever
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])

    # ---- dmalis/shepherdr#745: one that ended without merging still holds it, until its Assistant settles it ----

    def ended_unmerged(self, title="First"):
        """A worktree task with a pull request, then Mark as done: closed without merging its work."""
        first = self.running(title)
        self.change(int(first.split("-")[1]), mode="worktree", worktree=os.path.join(self.tmp, "gone"), branch="task/1",
                    pr={"number": 7, "url": "https://example.com/pr/7"})
        return first

    def test_one_closed_unmerged_holds_it_says_why_and_tells_its_assistant_once(self):
        import shepherdr_task.agents as agents
        import shepherdr_task.news as news
        first = self.ended_unmerged()
        self.add("Second", after=first)
        self.done_by_hand(first)
        self.assertTrue(self.task(1).get("closed_unmerged"))
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.task(2)["state"], "queued")
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="2")["reason"], 'Waits: "First" ended without merging')
        st = self.task(2)["start_stall"]
        self.assertEqual((st["who"], st["what"]), ("First", "ended without merging"))  # the app's row (core/tasks.js queueHeld)
        status, needs, why = agents.task_status(self.task(2), [])
        self.assertEqual((status, needs), ("needs", "attention"))  # at once: only a choice settles it
        for words in ('"First" ended without merging', "shepherdr-task start APP-2", "shepherdr-task edit APP-2 --after",
                      "shepherdr-task done APP-2"):
            self.assertIn(words, why)
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertEqual(news.news_state(s, s.find(2), [])[1], "waiting")  # one news line to its Assistant
        before = (self.task(2)["attention"], self.task(2)["attention_at"])
        for _ in range(3):  # the next rounds: the same line, never a second one
            self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual((self.task(2)["attention"], self.task(2)["attention_at"]), before)

    def test_a_start_then_starts_it(self):
        first = self.ended_unmerged()
        self.add("Second", after=first)
        self.add("Third", after="APP-2")
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        out = self.run_cmd(self.commands.cmd_start, id="2")
        self.assertEqual((self.started_refs(), out["anyway"]), (["APP-2"], ['"First"']))
        self.assertEqual((self.task(2)["state"], self.task(2).get("attention")), ("running", None))
        self.assertEqual(self.task(3)["state"], "queued")  # the one after it waits for it, as ever

    def test_a_start_on_one_after_two_goes_past_only_the_one_that_ended(self):
        first = self.ended_unmerged()
        other = self.running("Other")
        self.add("After both", after=f"{first},{other}")
        self.done_by_hand(first)
        out = self.run_cmd(self.commands.cmd_start, id="3")
        self.assertEqual((out["queued"], out["reason"], out["anyway"]), (True, 'after "Other"', ['"First"']))
        self.assertEqual(self.started, [])
        self.done_by_hand(other)
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-3"])

    def test_re_pointed_it_starts_after_the_new_one(self):
        first = self.ended_unmerged()
        redo = self.running("First, again")
        self.add("Second", after=first)
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.run_cmd(self.commands.cmd_edit, id="3", after=redo, title=None, prompt=None, prompt_file=None, here=False,
                     worktree=False, base=None, at=None, in_=None)
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="3")["reason"], 'after "First, again"')
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertIsNone(self.task(3).get("attention"))  # what flagged it is gone, and so is the flag
        self.done_by_hand(redo)
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-3"])

    def test_nothing_to_merge_frees_it_even_with_a_pull_request(self):
        first = self.ended_unmerged()
        self.add("Second", after=first)
        self.change(1, nothing_to_merge=True)
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])

    def test_another_folders_task_closed_unmerged_holds_it(self):
        other, ref = self.other_folder()
        with self.store_mod.Store(self.store_mod.locate(other)) as s:
            s.find(1).update(mode="worktree", worktree=os.path.join(self.tmp, "gone2"), branch="task/1",
                             pr={"number": 8, "url": "https://example.com/pr/8"})
            s.dirty = True
        self.add("Use their API", after=ref)
        self.run_cmd(lambda a: self.commands.cmd_state(a, "done"), id=ref, folder=other)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="1")["reason"], 'Waits: "Their API" ended without merging')
        self.assertEqual(self.run_cmd(self.commands.cmd_start, id="1")["anyway"], ['"Their API"'])
        self.assertEqual(self.started_refs(), ["APP-1"])

    def test_commits_after_an_earlier_nothing_to_merge_hold_it(self):
        """A ready with no commits (nothing to merge), taken back to work and committed, then closed unmerged."""
        first = self.ended_unmerged()
        self.add("Second", after=first)
        self.change(1, nothing_to_merge=True, own="abc123")
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="2")["reason"], 'Waits: "First" ended without merging')

    def test_another_folders_task_read_done_before_the_upgrade_is_read_again(self):
        """An after_ext entry kept as done before #745 has no word on whether it landed: read again, never freed on it."""
        other, ref = self.other_folder()
        with self.store_mod.Store(self.store_mod.locate(other)) as s:
            s.find(1).update(mode="worktree", worktree=os.path.join(self.tmp, "gone2"), branch="task/1",
                             pr={"number": 8, "url": "https://example.com/pr/8"})
            s.dirty = True
        self.add("Use their API", after=ref)
        self.run_cmd(lambda a: self.commands.cmd_state(a, "done"), id=ref, folder=other)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            for x in s.find(1)["after_ext"]:
                x["state"] = "done"
                x.pop("unlanded", None)
            s.dirty = True
        self.assertEqual(self.queues.waiting_ext(self.task(1)), [ref])  # unread: it still holds, even before a read
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="1")["reason"], 'Waits: "Their API" ended without merging')
        self.assertIs(self.task(1)["after_ext"][0]["unlanded"], True)

    def test_a_start_past_one_counts_only_while_it_stays_in_the_list(self):
        first = self.ended_unmerged()
        other = self.running("Other")
        self.add("After both", after=f"{first},{other}")
        self.done_by_hand(first)
        self.assertEqual(self.run_cmd(self.commands.cmd_start, id="3")["anyway"], ['"First"'])
        edit = dict(title=None, prompt=None, prompt_file=None, here=False, worktree=False, base=None, at=None, in_=None)
        self.run_cmd(self.commands.cmd_edit, id="3", after=other, **edit)
        self.assertIsNone(self.task(3).get("after_anyway"))
        self.run_cmd(self.commands.cmd_edit, id="3", after=f"{first},{other}", **edit)  # put back: it holds again
        self.done_by_hand(other)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="3")["reason"], 'Waits: "First" ended without merging')

    def news_passes(self):
        """The real news pass on this list, its lines kept in self.sent (hc is never run)."""
        from unittest import mock
        import shepherdr_task.assistant_settings as assistant_settings
        import shepherdr_task.news as news
        import shepherdr_task.reactions as reactions
        self.sent = []
        path = self.store_mod.store_path(self.store_mod.locate(self.folder)["folder"])[1]
        for mod, name, value in ((news, "NEWS", os.path.join(self.tmp, "news.json")), (news, "HELD", os.path.join(self.tmp, "held.json")),
                                 (news, "NEWS_SETTLE_MS", -1), (news, "store_files", lambda folder=None: [path]),
                                 (news, "coordinator_in", lambda space: "asst-1"), (news, "hc_json", lambda *a: {}),
                                 (news, "task_agents", lambda key: ([], [])),
                                 (news, "news_send", lambda to, text, **k: self.sent.append(text) or True),
                                 (assistant_settings, "settings_pass", lambda *a: None), (reactions, "reactions_pass", lambda *a: None)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        return lambda: news.news_pass({})

    def settle_lines(self):
        return [x for x in self.sent if "ended without merging" in x.replace("&quot;", '"')]

    def test_its_assistant_hears_it_once_even_on_a_first_look(self):
        first = self.ended_unmerged()
        self.add("Second", after=first)
        self.change(2, space="sp1")  # its space from the add (commands.cmd_add), where its Assistant is
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        news_pass = self.news_passes()
        for _ in range(3):
            news_pass()  # the first is a first look: old news isn't news, but this one is
            self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(len(self.settle_lines()), 1, self.sent)
        self.assertIn("shepherdr-task start APP-2", self.settle_lines()[0])

    def test_its_assistant_hears_it_once_after_an_earlier_wait_was_told(self):
        first = self.ended_unmerged()
        self.add("Second", after=first)
        self.change(2, space="sp1")  # its space from the add (commands.cmd_add), where its Assistant is
        old = self.now_ms() - 3600000
        said = "Can't start: no space"
        self.change(2, attention=said, attention_at=old,
                    start_stall={"why": "no space", "since": old, "flagged": True, "attention": said})
        news_pass = self.news_passes()
        news_pass()
        news_pass()
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        for _ in range(3):
            news_pass()
            self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(len(self.settle_lines()), 1, self.sent)

    # ---- dmalis/shepherdr#745: every shape starts right ----

    def test_two_after_one_both_start_in_the_round_it_merges(self):
        from unittest import mock
        first = self.running("First")
        self.change(1, state="ready", ready_at=self.now_ms(), mode="worktree", worktree=os.path.join(self.tmp, "wt1"), branch="task/1",
                    pr={"number": 7, "url": "https://example.com/pr/7"})
        self.add("Second", after=first)
        self.add("Third", after=first)
        with mock.patch.object(self.tick, "pr_view", lambda t: {"state": "MERGED", "mergeCommit": {"oid": "abc"}}), \
                mock.patch.object(self.tick, "watch_main", lambda *a: None):
            self.assertEqual(self.tick_at(self.now_ms()), ["APP-2", "APP-3"])

    def test_a_busy_machine_holds_only_what_it_must_and_says_so(self):
        from unittest import mock
        first = self.running("First")
        self.add("Second", after=first)
        self.add("Third", after=first)
        self.done_by_hand(first)
        busy = iter([None])  # room for one: the start fills it
        with mock.patch.object(self.tick, "machine_hold", lambda: next(busy, "vm-a's memory is 92% full")):
            self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])
        self.assertEqual(self.task(3)["held"], "vm-a's memory is 92% full")  # its row says so (core/tasks.js: "Waits: …")
        self.assertEqual((self.task(3)["state"], self.task(3).get("attention")), ("queued", None))  # not Needs you yet
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-3"])  # room again: it goes

    def test_a_chain_starts_each_in_turn(self):
        first = self.running("A")
        self.add("B", after=first)
        self.add("C", after="APP-2")
        self.done_by_hand(first)
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="3")["reason"], 'after "B"')
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.done_by_hand("APP-2")
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-3"])

    def test_accept_frees_it(self):
        first = self.running("First")
        self.add("Second", after=first)
        self.change(1, state="ready", ready_at=self.now_ms())
        self.assertEqual(self.tick_at(self.now_ms()), [])  # Ready isn't done
        self.run_cmd(self.commands.cmd_accept, id=first)
        self.assertEqual(self.task(1)["state"], "done")
        self.assertTrue(self.woken())
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])

    def test_a_merge_the_tick_sees_frees_it_in_the_same_round(self):
        from unittest import mock
        first = self.running("First")
        self.change(1, state="ready", ready_at=self.now_ms(), mode="worktree", worktree=os.path.join(self.tmp, "wt1"), branch="task/1",
                    pr={"number": 7, "url": "https://example.com/pr/7"})
        self.add("Second", after=first)
        with mock.patch.object(self.tick, "pr_view", lambda t: {"state": "MERGED", "mergeCommit": {"oid": "abc"}}), \
                mock.patch.object(self.tick, "watch_main", lambda *a: None):
            self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])
        self.assertEqual((self.task(1)["state"], self.task(1)["merged"]), ("done", True))
        self.assertFalse(self.woken())  # started in that round already: nothing left waiting for it
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.started_refs(), ["APP-2"])

    def test_nothing_to_merge_closed_at_ready_frees_it(self):
        """Under Right away, a worktree task with nothing to merge is done at ready (waits.closes_alone): the same
        finish() as Accept, saved the same way."""
        from unittest import mock
        first = self.running("First")
        self.add("Second", after=first)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(1)
            t.update(nothing_to_merge=True, mode="worktree", ready_at=self.now_ms())
            self.assertTrue(self.commands.closes_alone(t, "auto"))
            t["closed_alone"] = "auto"
            self.github.finish(s, t, even_if_busy=True, quiet=True)  # cmd_ready's own call when it closes alone
        self.assertTrue(self.woken())
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])
        self.assertIn("closes_alone(t, policy)", self.source("commands.py"))
        self.assertIn("finish(s, t, even_if_busy=True, quiet=True)", self.source("commands.py"))

    def test_ready_nothing_and_told_free_it(self):
        from unittest import mock
        self.auto("add", title="Sweep", prompt="Go.", when="hourly", space="sp1")
        self.auto("add", title="Brief", prompt="Go.", when="hourly", space="sp1")
        self.auto("run-now", id="1")
        self.auto("run-now", id="2")
        self.started.clear()
        self.add("After the sweep", after="APP-1")
        self.add("After the brief", after="APP-2")
        with mock.patch.object(self.commands, "finish", self.commands.finish):
            self.ready(id="1", nothing=True)
            self.assertTrue(self.woken())
            self.assertEqual(self.tick_at(self.now_ms()), ["APP-3"])
            self.ready(id="2", told="All green.")
            self.assertTrue(self.woken())
            self.assertEqual(self.tick_at(self.now_ms()), ["APP-4"])

    # ---- what still holds it ----

    def test_failed_stopped_and_archived_unfinished_still_block_and_archived_done_does_not(self):
        for n in range(1, 5):
            self.running(f"Dep {n}")
        self.change(1, attention="Checks failing: test")
        self.change(2, stopped_by="you", stopped_at=1)
        self.change(3, state="ready", archived=1, archived_by="you")
        self.change(4, state="done", done_at=1, archived=1)
        for n in range(1, 4):
            self.add(f"After {n}", after=f"APP-{n}")
        self.add("After the archived done one", after="APP-4")
        self.assertEqual((self.tick_at(self.now_ms()), self.started_refs()), ([], ["APP-8"]))  # its start went at once
        self.assertEqual([self.task(n)["state"] for n in (5, 6, 7)], ["queued"] * 3)

    def test_several_wait_for_all(self):
        a, b = self.running("A"), self.running("B")
        v = self.add("After both", after=f"{a},{b}")
        self.assertEqual(v["reason"], 'after "A", "B"')
        self.done_by_hand(a)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.task(3)["state"], "queued")
        self.done_by_hand(b)
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-3"])

    def test_a_repeated_after_keeps_every_one(self):
        """#386: --after A --after B kept only B (argparse's last value), silently: it started once A alone was done."""
        a, b = self.running("A"), self.running("B")
        v = self.add("After both", after=["A", b])
        self.assertEqual((v["after"], v["reason"]), ([1, 2], 'after "A", "B"'))
        self.done_by_hand(b)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.done_by_hand(a)
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-3"])
        v = self.add("Each once", after=[a, "A, B", "", b])  # the same task twice, and an empty one, count once / not at all
        self.assertEqual(v["after"], [1, 2])

    def test_two_prerequisites_here_and_in_another_folder_finish_at_different_times(self):
        """#259, by a repeated --after: one here, one in another folder. Neither alone starts it; the second to finish does,
        whichever it is, once."""
        other, _ = self.other_folder()
        for first_done in ("there", "here"):
            with self.store_mod.Store(self.store_mod.locate(other)) as s:
                t = s.new(f"Theirs {first_done}", "", "here")
                t.update(state="running", started=1, space="sp1")
                s.dirty = True
                ref = s.ref(t)
            here = self.running(f"Here {first_done}")
            v = self.add(f"Both {first_done}", after=[here, ref])
            n = v["id"]
            self.assertEqual((v["state"], v["after"], [x["ref"] for x in v["after_ext"]]), ("queued", [n - 1], [ref]))
            first, second = ((lambda: self.run_cmd(lambda a: self.commands.cmd_state(a, "done"), id=ref, folder=other)),
                             (lambda: self.done_by_hand(here)))
            if first_done == "here":
                first, second = second, first
            first()
            self.assertEqual(self.tick_at(self.now_ms()), [])
            self.woken()
            second()
            self.assertTrue(self.woken())
            self.assertEqual(self.tick_at(self.now_ms()), [f"APP-{n}"])
            self.assertEqual(self.tick_at(self.now_ms()), [])

    def test_a_title_with_a_comma_is_one_task(self):
        """Review round 1: --after "Review, Test" --after Publish waited for Review and Test, not the task of that title, and
        started while it was still running."""
        for title in ("Review", "Test", "Review, Test", "Publish"):
            self.running(title)
        self.done_by_hand("Review")
        self.done_by_hand("Test")
        self.done_by_hand("Publish")
        v = self.add("Ship", after=["Review, Test", "Publish"])
        self.assertEqual((v["after"], v["reason"]), ([3, 4], 'after "Review, Test"'))
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.done_by_hand("Review, Test")
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-5"])
        self.assertEqual(self.add("Both", after="Review, Publish")["after"], [1, 4])  # no such title: still split

    def test_edit_after_takes_every_one_and_empty_clears(self):
        a, b = self.running("A"), self.running("B")
        self.add("Later")
        edit = dict(title=None, prompt=None, prompt_file=None, here=False, worktree=False, base=None, at=None, in_=None)
        v = self.run_cmd(self.commands.cmd_edit, id="3", after=[a, b], **edit)
        self.assertEqual(v["after"], [1, 2])
        v = self.run_cmd(self.commands.cmd_edit, id="3", after=[""], **edit)
        self.assertEqual(v["after"], [])

    def test_edit_add_after_keeps_the_rest_and_after_names_what_it_dropped(self):
        """dmalis/shepherdr#1176: edit --after replaces the list; an Assistant meant to add one, and the task started
        hours early. --add-after adds one and keeps the rest (another folder's unasked); --after says what it left out."""
        from unittest import mock
        other, ref = self.other_folder()
        a, b = self.running("A"), self.running("B")
        self.add("Later", after=f"{a},{ref}")
        edit = dict(title=None, prompt=None, prompt_file=None, here=False, worktree=False, base=None, at=None, in_=None)
        asked = []
        real = self.queues.ext_state
        with mock.patch.object(self.queues, "ext_state", lambda x: (asked.append(x["ref"]), real(x))[1]):
            v = self.run_cmd(self.commands.cmd_edit, id="3", add_after=[b, a], **edit)
        self.assertEqual((v["after"], [x["ref"] for x in self.task(3)["after_ext"]], v.get("after_dropped")), ([1, 2], [ref], None))
        self.assertEqual(asked, [])  # what it already waited for is kept as it was, never asked again
        self.done_by_hand(a)
        self.done_by_hand(b)
        self.assertEqual(self.tick_at(self.now_ms()), [])  # still after their task
        self.assertEqual(self.task(3)["state"], "queued")
        v = self.run_cmd(self.commands.cmd_edit, id="3", after=[b], **edit)
        self.assertEqual(v["after_dropped"], 'No longer waits for "A", "Their API" (edit --add-after adds one and keeps the rest).')

    def test_a_removed_one_stops_holding_it(self):
        a = self.running("A")
        self.add("After A", after=a)
        self.run_cmd(self.commands.cmd_rm, id=a)
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])

    def test_a_busy_machine_holds_it_and_says_why(self):
        from unittest import mock
        a = self.running("A")
        self.add("After A", after=a)
        self.done_by_hand(a)
        with mock.patch.object(self.tick, "machine_hold", lambda: "vm-a's memory is 92% full"):
            self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.task(2)["held"], "vm-a's memory is 92% full")
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])

    def test_its_first_start_waits_for_a_busy_machine_and_a_second_goes(self):
        """The Assistant adds every task, then starts them all: that first start on one added --after is as on a To do
        one, so a busy machine still holds it. A start again goes past the busy machine, as a queued task's always did;
        only its --after tasks still hold it."""
        from unittest import mock
        a = self.running("A")
        self.add("After A", after=a, start=False)
        self.done_by_hand(a)
        with mock.patch.object(self.queues, "machine_hold", lambda: "vm-a's memory is 92% full"):
            out = self.run_cmd(self.commands.cmd_start, id="2")
            self.assertEqual((out["queued"], out["reason"], self.started), (True, "vm-a's memory is 92% full", []))
            self.run_cmd(self.commands.cmd_start, id="2")
        self.assertEqual(self.started_refs(), ["APP-2"])

    def test_an_archived_one_waits_until_it_is_back(self):
        a = self.running("A")
        self.add("After A", after=a)
        self.run_cmd(self.commands.cmd_archive, id="2")
        self.done_by_hand(a)
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.task(2)["state"], "queued")
        self.run_cmd(self.commands.cmd_unarchive, id="2")
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])

    def test_moving_what_it_waits_for_keeps_it_waiting(self):
        """Its dependency moves to another folder before it starts: it waits for it there, never takes it as removed;
        a task in the folder it moved to waits for it by a plain --after."""
        other, ref = self.other_folder()
        self.add("Moves", space="sp1")  # APP-1, To do
        with self.store_mod.Store(self.store_mod.locate(other)) as s:
            t = s.new("Waits there", "", "here")
            t.update(state="queued", queued_at=1, queue={"space": "sp1", "parent": None},
                     after_ext=[{"ref": "APP-1", "machine": None, "prefix": "APP", "id": 1, "state": "todo", "checked": 0}])
            s.dirty = True
        third = os.path.join(self.tmp, "docs")
        os.makedirs(third)
        v = self.run_cmd(self.commands.cmd_add, title="Waits in a third", after="APP-1", folder=third, start=True)
        self.assertEqual(v["state"], "queued")
        base = dict(title=None, prompt=None, prompt_file=None, after=None, at=None, in_=None, here=False, worktree=False, base=None)
        from unittest import mock
        real, during = self.commands.move_into, []

        def move_into(*a):  # a tick in each folder while it moves: what waits for it still finds it, To do
            out = real(*a)
            during.append((self.tick_at_folder(other), self.tick_at_folder(third)))
            return out
        with mock.patch.object(self.commands, "move_into", move_into):
            moved = self.run_cmd(self.commands.cmd_edit, id="1", move_to=other, **base)["ref"]
        self.assertEqual(during, [([], [])])
        # by its old key, here (a dependent not retargeted) or from another machine (show), it is where it went
        x = {"ref": "APP-1", "machine": None, "prefix": "APP", "id": 1}
        self.assertEqual((self.queues.ext_state(x), x["ref"]), ("todo", moved))
        self.assertEqual(self.run_cmd(self.commands.cmd_show, id="APP-1", folder=None)["ref"], moved)
        for folder in (other, third):
            self.assertEqual(self.tick_at_folder(folder), [])
        with self.store_mod.Store(self.store_mod.locate(other)) as s:
            waits = s.find(2)
            self.assertEqual((waits.get("after"), waits.get("after_ext")), ([int(moved.rsplit("-", 1)[1])], None))
        with self.store_mod.Store(self.store_mod.locate(third)) as s:
            self.assertEqual([x["ref"] for x in s.find(1)["after_ext"]], [moved])
        self.run_cmd(lambda a: self.commands.cmd_state(a, "done"), id=moved, folder=other)
        self.assertTrue(self.woken())
        self.assertEqual((len(self.tick_at_folder(other)), len(self.tick_at_folder(third))), (1, 1))  # each starts, once
        self.assertEqual((self.tick_at_folder(other), self.tick_at_folder(third)), ([], []))

    def tick_at_folder(self, folder):
        before = len(self.started)
        with self.store_mod.Store(self.store_mod.locate(folder)) as s:
            self.tick.tick_turn(s, {"started": [], "attention": [], "done": []})
        return [x[0] for x in self.started[before:]]

    # ---- another folder, another machine ----

    def other_folder(self):
        other = os.path.join(self.tmp, "web")
        os.makedirs(other)
        subprocess.run(["git", "init", "-q", "-b", "main", other], check=True)
        with self.store_mod.Store(self.store_mod.locate(other)) as s:
            t = s.new("Their API", "", "here")
            t.update(state="running", started=1, space="sp1")
            s.dirty = True
            return other, s.ref(t)

    def test_another_folders_task_frees_it_and_wakes_the_scheduler(self):
        other, ref = self.other_folder()
        v = self.add("Use their API", after=ref)
        self.assertEqual((v["state"], v["reason"]), ("queued", 'after "Their API"'))
        self.assertEqual(self.tick_at(self.now_ms()), [])
        self.run_cmd(lambda a: self.commands.cmd_state(a, "done"), id=ref, folder=other)
        self.assertTrue(self.woken())  # its done state, saved in its own folder, wakes the scheduler for this one
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-1"])
        self.assertEqual(self.tick_at(self.now_ms()), [])

    def test_another_machines_task_is_asked_once_a_minute_and_an_unreachable_one_keeps_it_waiting(self):
        from unittest import mock
        answers, asked = ["running"], []

        def ext_state(x):
            asked.append(x["ref"])
            a = answers[0]
            if isinstance(a, Exception):
                raise a
            if a:
                x["title"] = "Their part"
            return a
        later = lambda: self.clock if self.clock is not None else self.now_ms()
        with mock.patch.object(self.queues, "ext_state", ext_state), mock.patch.object(self.queues, "now", later):
            v = self.add("After their part", after="vm-b:HAT-12")
            self.assertEqual((v["state"], v["reason"]), ("queued", 'after "Their part"'))
            t0 = self.now_ms()
            self.assertEqual(self.tick_at(t0 + 1000), [])
            n = len(asked)
            answers[0] = "done"
            self.assertEqual(self.tick_at(t0 + 30000), [])  # asked at most once a minute
            self.assertEqual(len(asked), n)
            answers[0] = self.Fail("vm-b didn't answer.")
            self.assertEqual(self.tick_at(t0 + 70000), [])  # unreachable: it keeps waiting
            self.assertEqual(self.task(1)["after_ext"][0]["error"], "vm-b didn't answer.")
            answers[0] = None  # removed there: it holds nothing up
            # dmalis/shepherdr#706: asked after the pass's starts, never on their path: it starts the pass after
            self.assertEqual(self.tick_at(t0 + 140000), [])
            self.assertEqual(self.tick_at(t0 + 141000), ["APP-1"])

    # ---- the wake ----

    def test_the_scheduler_naps_less_once_woken(self):
        from unittest import mock
        with mock.patch.object(self.sa, "NAP_STEP", 0.02):
            t0 = self.time.time()
            self.assertFalse(self.sa.nap(0.1, t0))  # nothing woke it: the whole nap
            self.assertGreaterEqual(self.time.time() - t0, 0.1)
            began = self.time.time()
            self.sa.wake()  # during the round that began then
            t1 = self.time.time()
            self.assertTrue(self.sa.nap(5, began))
            self.assertLess(self.time.time() - t1, 1)

    def test_a_wake_right_after_the_round_began_counts_on_a_coarse_clock(self):
        """dmalis/shepherdr#216's red main: a file system stamps a file it wasn't asked about from the kernel's coarse
        clock, up to a tick (4 ms at 250 Hz) behind time.time(), so a wake just after the round began read as before
        it and the scheduler napped its whole 15 s. Stand-in: an os.utime that stamps "now" a tick early."""
        from unittest import mock
        real = os.utime

        def coarse(path, times=None, **kw):
            if times is None and not kw:
                t = self.time.time() - 0.004
                times = (t, t)
            return real(path, times, **kw)

        with mock.patch.object(self.sa, "NAP_STEP", 0.02), mock.patch.object(os, "utime", coarse):
            began = self.time.time()
            self.sa.wake()
            t1 = self.time.time()
            self.assertTrue(self.sa.nap(1, began))
            self.assertLess(self.time.time() - t1, 0.5)

    def test_a_done_with_nothing_waiting_never_wakes_it(self):
        a = self.running("A")
        self.running("B")
        self.add("After B", after="APP-2")
        self.done_by_hand(a)
        self.assertFalse(self.woken())

    # ---- pinned seams (a sync that changes them breaks this patch) ----

    def source(self, name):
        if name == "commands.py":   # the commands' code is in the files of the modules that own them (layer 3b)
            import cmdspace
            return cmdspace.source()
        with open(os.path.join(BIN, "shepherdr_task", name)) as f:
            return f.read()

    def test_pinned_seams(self):
        """dmalis/shepherdr#54 relies on: Store.save() calling the wake hook with its before-snapshot, the scheduler's
        sleep being nap(15, <its round's start>), add --after alone never queueing (#1176), a queued task started again
        still waiting for its --after tasks, and the tick's queue starting queued tasks with begin()."""
        import inspect
        self.assertIn("saved(self, self.before)", inspect.getsource(self.store_mod.Store.save))
        self.assertIn("nap(15, began)", self.source("automations.py"))
        self.assertIn("began = time.time()", self.source("automations.py"))
        add = inspect.getsource(self.commands.cmd_add)
        self.assertNotIn("queue_at_add", add)  # dmalis/shepherdr#1176: add --after alone queues nothing
        self.assertIn("queue_reason(s, t, hold=first_start(t))", inspect.getsource(self.commands.start_in))
        self.assertIn("follow_move(", inspect.getsource(self.commands.move_task))
        self.assertIn("new_ref, new_id = move_into(t, loc, old_ref, old_prefix)\n        s.data[\"tasks\"].remove(t)", inspect.getsource(self.commands.move_task))
        self.assertIn("show_moved(args)", inspect.getsource(self.commands.cmd_show))
        self.assertIn("follow(x, d)", inspect.getsource(self.queues.ext_state))
        self.assertIn("t.get(\"archived\")", inspect.getsource(self.tick.tick_turn))
        self.assertIn("hold", inspect.signature(self.queues.queue_reason).parameters)
        turn = inspect.getsource(self.tick.tick_turn)
        self.assertIn('t["state"] == "queued"', turn)
        self.assertIn("begin(s, t, argv, sp, q.get(\"parent\"), hold=", turn)
        self.assertIn("def begin(s, t, argv, space, parent=None, hold=None, by=None, pressed=None):", self.source("commands.py"))


class QueueStall(unittest.TestCase):
    """dmalis/shepherdr#706: a queued task that can't start says why. 24 tasks sat in Queued for days after the task they
    came after was done: each was archived by hand, which holds a queued task until it is back (#54, kept), and nothing
    said so. Its row says why, one held up for good goes to Needs you after a while, a start brings it back, and Triage
    counts it as being fixed only while it can still start. StartAfter's real task list on disk."""
    run_cmd, tick_at, task, add = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task, StartAfter.add
    running, done_by_hand, now_ms, change, started_refs = (StartAfter.running, StartAfter.done_by_hand, StartAfter.now_ms,
                                                           StartAfter.change, StartAfter.started_refs)
    other_folder = StartAfter.other_folder

    def setUp(self):
        sys.path.insert(0, BIN)
        from cmdspace import commands
        self.real_begin = commands.begin  # before Scheduled's fake replaces it
        StartAfter.setUp(self)
        from unittest import mock
        import types
        import shepherdr_task.agents as agents
        try:
            import shepherdr_task.queue_stall as qs
        except ImportError:  # a before-check on main, which has none
            qs = types.SimpleNamespace(STALL_MS=20 * 60000)
        self.qs, self.agents = qs, agents
        p = mock.patch.object(qs, "now", lambda: self.clock if self.clock is not None else self.now_ms(), create=True)
        p.start()
        self.addCleanup(p.stop)

    def show(self, n):
        return self.run_cmd(self.commands.cmd_show, id=str(n))

    def needs(self, n):
        """(status, needs, why) as shepherdr-task list and Needs you place it."""
        return self.agents.task_status(self.task(n), [])

    # ---- the repro: archived after it was queued, what it comes after done ----

    def test_archived_queued_after_a_done_task_says_why_and_never_needs_you(self):
        first = self.running("Stalls 1: the flow check")
        self.add("Stalls 2a: reviewer wording", after=first)
        self.run_cmd(self.commands.cmd_archive, id="2")
        self.done_by_hand(first)
        t0 = self.now_ms()
        self.assertEqual(self.tick_at(t0), [])  # archived: it waits (#54), as the person chose
        self.assertEqual(self.show(2)["reason"], "Archived: it won't start until it's back in its list")
        self.assertEqual(self.tick_at(t0 + self.qs.STALL_MS + 1), [])
        self.assertEqual(self.needs(2), ("queued", None, None))  # set aside by the person: never Needs you
        self.run_cmd(self.commands.cmd_unarchive, id="2")
        self.assertEqual(self.tick_at(t0 + self.qs.STALL_MS + 2), ["APP-2"])

    def test_archive_on_a_queued_task_says_it_wont_start(self):
        first = self.running("First")
        self.add("Second", after=first)
        self.add("Third", after="APP-2")
        out = self.io.StringIO()
        with self.redirect(out):
            self.commands.cmd_archive(self.argparse.Namespace(folder=self.folder, json=False, id="2"))
        self.assertIn("It won't start until it's back, and neither will the tasks after it.", out.getvalue())
        out = self.io.StringIO()
        with self.redirect(out):
            self.commands.cmd_archive(self.argparse.Namespace(folder=self.folder, json=False, id="1"))
        self.assertNotIn("won't start", out.getvalue())  # a Working one isn't held by it

    def test_a_start_brings_it_back(self):
        first = self.running("First")
        self.add("Second", after=first)
        self.run_cmd(self.commands.cmd_archive, id="2")
        self.done_by_hand(first)
        self.run_cmd(self.commands.cmd_start, id="2")
        self.assertEqual((self.started_refs(), self.task(2).get("archived")), (["APP-2"], None))

    # ---- after one that can't start: says so, Needs you after a while ----

    def test_after_an_archived_one_says_so_and_needs_you_after_a_while(self):
        first = self.running("A1")
        self.add("A2", after=first)
        self.add("A3", after="APP-2")
        self.add("A4", after="APP-3")
        self.run_cmd(self.commands.cmd_archive, id="2")
        self.done_by_hand(first)
        self.assertEqual(self.show(3)["reason"], 'after "A2", which is archived and won\'t start until it\'s back')
        self.assertEqual(self.show(4)["reason"], 'after "A3", which can\'t start: "A2" is archived')
        t0 = self.now_ms()
        self.assertEqual(self.tick_at(t0), [])
        self.assertEqual(self.needs(3)[0], "queued")  # not at once
        self.assertEqual(self.tick_at(t0 + self.qs.STALL_MS - 1), [])
        self.assertEqual(self.needs(3)[0], "queued")
        self.assertEqual(self.tick_at(t0 + self.qs.STALL_MS), [])
        self.assertEqual(self.needs(3), ("needs", "attention",
                                         'Can\'t start: after "A2", which is archived and won\'t start until it\'s back'))
        self.assertEqual(self.needs(4)[1], "attention")
        # the app's short row line names the task at the root (core/tasks.js queueHeld)
        self.assertEqual([(self.task(n)["start_stall"]["who"], self.task(n)["start_stall"]["what"]) for n in (3, 4)],
                         [("A2", "is archived")] * 2)
        # brought back: A2 starts, and A3 waits for it again, out of Needs you
        self.run_cmd(self.commands.cmd_unarchive, id="2")
        self.assertEqual(self.tick_at(t0 + self.qs.STALL_MS + 1), ["APP-2"])
        self.assertEqual((self.needs(3), self.needs(4)), (("queued", None, None),) * 2)
        self.assertEqual((self.task(3).get("start_stall"), self.task(3).get("attention")), (None, None))
        self.assertEqual(self.show(3)["reason"], 'after "A2"')

    def test_after_one_whose_start_failed(self):
        from unittest import mock
        first = self.running("First")
        self.add("Second", after=first)
        self.add("Third", after="APP-2")

        def refuse(*a, **k):
            raise self.Fail("no such agent")
        self.done_by_hand(first)
        with mock.patch.object(self.tick, "begin", refuse):
            self.assertEqual(self.tick_at(self.now_ms()), [])
        self.assertEqual(self.needs(2), ("needs", "attention", "Couldn't start: no such agent"))  # was hidden in Queued
        self.assertEqual(self.show(3)["reason"], 'after "Second", which couldn\'t start')
        self.assertEqual(self.tick_at(self.now_ms()), ["APP-2"])  # fixed: the next round starts it

    def test_a_launch_refused_by_the_real_begin_stays_queued_with_its_plan(self):
        """Review round 1: begin() marks it Working and drops its queue plan before its agent is launched; a launch
        refused (no agent was started) left it Working, with no agent and no plan, and what came after it waiting."""
        from unittest import mock
        first = self.running("First")
        self.add("Second", after=first)
        self.add("Third", after="APP-2")
        self.change(2, queue={"space": "sp9", "argv": ["claude", "--model", "opus"]}, queued_at=5)
        self.done_by_hand(first)
        c = self.commands

        def refuse(*a, **k):
            raise self.Fail("hc run failed: no such space")
        t0 = self.now_ms()
        with mock.patch.object(self.tick, "begin", self.real_begin), mock.patch.object(c, "launch", refuse), \
                mock.patch.object(c, "brief", lambda *a, **k: "brief"), mock.patch.object(c, "reviewer_pick", lambda *a: None), \
                mock.patch.object(c, "parent_for", lambda p, sp: p), mock.patch.object(c, "setup_for", lambda *a: None), \
                mock.patch.object(c, "worktrees_on", lambda s, sp: True):
            self.assertEqual(self.tick_at(t0), [])
            t = self.task(2)
            self.assertEqual((t["state"], t["queue"], t["queued_at"], t.get("started"), t.get("review_gate")),
                             ("queued", {"space": "sp9", "argv": ["claude", "--model", "opus"]}, 5, None, None))
            self.assertEqual((self.needs(2), t["attention_at"]),
                             (("needs", "attention", "Couldn't start: hc run failed: no such space"), t0))
            self.assertEqual(self.show(3)["reason"], 'after "Second", which couldn\'t start')
            self.assertEqual(self.tick_at(t0 + 60000), [])  # tried again; refused again, its age kept
            self.assertEqual(self.task(2)["attention_at"], t0)
        self.assertEqual(self.tick_at(t0 + 120000), ["APP-2"])  # its plan is still there for the start that works
        self.assertEqual(self.started[-1][1:3], (["claude", "--model", "opus"], "sp9"))

    def test_a_held_up_one_before_it_holds_it_up(self):
        """Review round 1: one before it held up past its limit (its machine too busy) holds it up too."""
        from unittest import mock
        first = self.running("First")
        self.add("Second", after=first)
        self.add("Third", after="APP-2")
        self.done_by_hand(first)
        t0 = self.now_ms()
        with mock.patch.object(self.tick, "machine_hold", lambda: "memory 92% full"):
            self.tick_at(t0)
            self.assertEqual(self.show(3)["reason"], 'after "Second"')  # not yet: it may start any minute
            self.tick_at(t0 + self.qs.STALL_MS)
            self.assertEqual(self.show(3)["reason"], 'after "Second", which is held up: its machine is too busy (memory 92% full)')
            self.tick_at(t0 + 2 * self.qs.STALL_MS)
            self.assertEqual(self.needs(3)[1], "attention")
            self.assertFalse(self.qs.can_start(self.list_tasks(), self.task(3)))

    def list_tasks(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return s.data["tasks"]

    def test_after_an_archived_one_in_another_folder(self):
        """Review round 1: what it comes after in another folder can't start either (archived there): it says so, and
        Triage counts it as not being fixed."""
        other, _ = self.other_folder()
        with self.store_mod.Store(self.store_mod.locate(other)) as s:
            t = s.new("Their schema", "", "here")
            t.update(state="queued", after=[1], archived=1, archived_by="you")
            s.dirty = True
            ref = s.ref(t)
        self.add("Use their schema", after=ref)
        t0 = self.now_ms()
        self.tick_at(t0)
        self.assertEqual(self.show(1)["reason"], 'after "Their schema", which is archived and won\'t start until it\'s back')
        self.assertFalse(self.qs.can_start(self.list_tasks(), self.task(1)))
        self.tick_at(t0 + self.qs.STALL_MS + 1)
        self.assertEqual(self.needs(1)[1], "attention")
        with self.store_mod.Store(self.store_mod.locate(other)) as s:  # brought back there: it only waits again
            s.find(2).pop("archived")
            s.dirty = True
        self.tick_at(t0 + self.qs.STALL_MS + 61000)  # another folder's task is asked once a minute
        self.assertEqual((self.show(1)["reason"], self.needs(1)), ('after "Their schema"', ("queued", None, None)))

    def test_another_machines_task_that_cant_start(self):
        """Review round 1: another machine's task, by its show --json: archived before it started, or in Needs you."""
        self.assertEqual(self.qs.stuck_view({"state": "queued", "archived": 1}), "is archived")
        self.assertEqual(self.qs.stuck_view({"state": "queued", "status": "needs"}), "can't start")
        self.assertIsNone(self.qs.stuck_view({"state": "running", "status": "needs"}))  # Working: can still be done
        self.assertIsNone(self.qs.stuck_view({"state": "queued", "status": "queued"}))
        # round 2: its own words when that machine has this patch: the cause, before it is in Needs you there
        self.assertEqual(self.qs.stuck_view({"state": "queued", "stuck": 'can\'t start: "A2" is archived'}),
                         'can\'t start: "A2" is archived')
        self.assertIsNone(self.qs.stuck_view({"state": "queued", "archived": 1, "stuck": None}))  # it says: nothing
        first = self.running("A1")
        self.add("A2", after=first)
        self.add("A3", after="APP-2")
        self.run_cmd(self.commands.cmd_archive, id="2")
        self.assertEqual((self.show(2)["stuck"], self.show(3)["stuck"], self.show(1)["stuck"]),
                         ("is archived", 'can\'t start: "A2" is archived', None))

    def test_one_elsewhere_that_cant_start_is_seen_while_one_here_still_works(self):
        """Review round 2: after one here still at work and one in another folder archived there: the tick asked
        elsewhere only once nothing here held it, so it never said so, and Triage counted it as being fixed."""
        import shepherdr_task.filing_gate as gate
        other, _ = self.other_folder()
        with self.store_mod.Store(self.store_mod.locate(other)) as s:
            t = s.new("Their schema", "", "here")
            t.update(state="queued", after=[1])
            s.dirty = True
            ref = s.ref(t)
        here = self.running("Ours")
        self.add("Fix the schema loop", after=[here, ref])
        t0 = self.now_ms()
        self.tick_at(t0)
        with self.store_mod.Store(self.store_mod.locate(other)) as s:  # archived there after it was added here
            s.find(2).update(archived=1, archived_by="you")
            s.dirty = True
        self.tick_at(t0 + 1000)
        self.assertEqual(self.task(2)["start_stall"]["why"], 'after "Their schema", which is archived and won\'t start until it\'s back')
        self.assertEqual(self.task(2)["after_ext"][0]["stuck"], "is archived")
        self.tick_at(t0 + 1000 + self.qs.STALL_MS)
        self.assertEqual(self.needs(2)[1], "attention")
        keys = {t["title"] for t in gate.tasks_of([{"folder": self.folder, "tasks": self.list_tasks()}], "o/r")
                if t["state"] in gate.ACTIVE}
        self.assertEqual(keys, {"Ours"})

    def test_another_machine_is_asked_with_the_lock_let_go(self):
        """Final checks 1 and 2: another machine asked under the list's lock let a slow one (a minute a call) hold every
        other shepherdr-task here; asked only once nothing here held it, one archived there went unseen. Now it is asked
        with the lock let go, while one here still works too, and a title with quotes in it stays whole."""
        import fcntl
        from unittest import mock
        asked, free = [], []
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            lock = self.store_mod.lock_path(s.path)

        def ext_state(x):
            asked.append(x["ref"])
            with open(lock, "a") as f:  # another shepherdr-task here takes the lock meanwhile
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(f, fcntl.LOCK_UN)
                    free.append(True)
                except OSError:
                    free.append(False)
            x["title"] = 'Build "public API" adapter'
            if state[0] == "archived":
                x["stuck"] = 'can\'t start: "Publish the schema" is archived'
                x["root"] = {"who": "Publish the schema", "what": "is archived"}
            return "queued"
        state = ["queued"]
        later = lambda: self.clock if self.clock is not None else self.now_ms()
        here = self.running("Ours")
        with mock.patch.object(self.queues, "ext_state", ext_state), mock.patch.object(self.queues, "now", later):
            self.add("Use the API", after=[here, "vm-b:HAT-12"])
            n = len(asked)  # asked once when it was added (the person's own command)
            t0 = self.now_ms()
            state[0] = "archived"  # archived there after it was added here
            self.tick_at(t0 + 70000)
            self.assertEqual((len(asked), free[n:]), (n + 1, [True]))  # the tick asked, with the lock let go
            self.tick_at(t0 + 71000)  # review round 3: asked after the starts, the answer counts the pass after
            st = self.task(2)["start_stall"]
            self.assertEqual((st["who"], st["what"]), ("Publish the schema", "is archived"))  # quotes in a title: whole
            self.assertEqual(st["why"], 'after "Build "public API" adapter", which can\'t start: "Publish the schema" is archived')
            self.tick_at(t0 + 71000 + self.qs.STALL_MS)
            self.assertEqual(self.needs(2)[1], "attention")  # while "Ours" still works
            self.assertFalse(self.qs.can_start(self.list_tasks(), self.task(2)))
            m = len(asked)
            self.tick_at(t0 + 71000 + self.qs.STALL_MS + 1000)
            self.assertEqual(len(asked), m)  # at most once a minute, as before

    def test_another_machine_never_delays_a_start_or_keeps_another_unasked(self):
        """Review round 3: the tick asked up to three other machines, one by one, before it started anything, so one
        that doesn't answer (a minute a call) held up a start that waited on nothing there, and four tasks on it took
        every call, round after round, so one on another machine went unasked. Now the pass starts first, then asks
        one machine, the longest unasked first."""
        from unittest import mock
        asked, seen = [], []
        ticking = [False]

        def ext_state(x):
            if not ticking[0]:  # the person's own add: there, nothing done yet
                return "queued"
            asked.append(x["ref"])
            seen.append(self.task(2)["state"])  # what the list on disk says during the call
            if x["machine"] == "vm-off":
                raise self.Fail("vm-off didn't answer.")
            x["title"] = "Theirs"
            return "done"
        later = lambda: self.clock if self.clock is not None else self.now_ms()
        first = self.running("First")
        self.add("Second", after=first)  # 2: waits on nothing elsewhere
        here = self.running("Ours")
        with mock.patch.object(self.queues, "ext_state", ext_state), mock.patch.object(self.queues, "now", later):
            self.add("Use the off ones", after=[here, "vm-off:A-1", "vm-off:A-2", "vm-off:A-3", "vm-off:A-4"])
            self.change(4, after_ext=[{**x, "checked": 0} for x in self.task(4)["after_ext"]])  # the longest unasked
            self.add("Use vm-b's", after="vm-b:HAT-12")  # 5
            self.done_by_hand(first)
            ticking[0] = True
            t0 = self.now_ms() + 70000
            self.assertEqual(self.tick_at(t0), ["APP-2"])  # started this pass, before any machine was asked
            self.assertEqual((asked, seen), (["vm-off:A-1"], ["running"]))  # one call, after the start
            for i in range(1, 4):  # one a pass: the other off ones, then vm-b's, the longest unasked
                self.tick_at(t0 + i * 1000)
            self.assertEqual(asked, ["vm-off:A-1", "vm-off:A-2", "vm-off:A-3", "vm-off:A-4"])
            self.assertEqual(self.tick_at(t0 + 4000), [])
            self.assertEqual(asked[-1], "vm-b:HAT-12")  # never kept unasked by vm-off's four
            self.assertEqual(self.tick_at(t0 + 5000), ["APP-5"])  # vm-b's was done: it starts the pass after
            self.assertEqual(len(asked), 5)  # vm-off's are asked again only a minute after each was

    def test_an_answer_is_kept_only_where_it_still_holds(self):
        """Final check 2: the list read again after the lock comes back; an answer for a task that started, or no
        longer comes after that task, meanwhile, is dropped."""
        from unittest import mock
        later = lambda: self.clock if self.clock is not None else self.now_ms()
        here = self.running("Ours")
        calls = []

        def ext_state(x):
            calls.append(x["ref"])
            if len(calls) > 1:  # meanwhile, another shepherdr-task here takes it off what it waits for
                self.change(2, after_ext=[])
            x["title"] = "Theirs"
            return "running"
        with mock.patch.object(self.queues, "ext_state", ext_state), mock.patch.object(self.queues, "now", later):
            self.add("Use theirs", after=[here, "vm-b:HAT-12"])
            self.tick_at(self.now_ms() + 70000)
        self.assertEqual(self.task(2)["after_ext"], [])

    def test_the_root_kept_as_fields(self):
        """Final check 2: the root of a chain elsewhere kept as fields, never read back out of its words."""
        tasks = [{"id": 1, "state": "queued", "title": 'Publish "the" schema', "archived": 1},
                 {"id": 2, "state": "queued", "title": 'Build "public API" adapter', "after": [1]}]
        self.assertEqual(self.qs.stuck(tasks, tasks[1]), 'can\'t start: "Publish "the" schema" is archived')
        self.assertEqual(self.qs.root_of(tasks, tasks[1]), {"who": 'Publish "the" schema', "what": "is archived"})
        self.assertEqual(self.qs.root_of(tasks, tasks[0]), {"who": 'Publish "the" schema', "what": "is archived"})
        x = {"ref": "vm-b:HAT-1", "machine": "vm-b", "state": "queued", "title": "Theirs", "stuck": "can't start"}
        import types
        cause = self.qs.held_up(types.SimpleNamespace(data={"tasks": []}), {"id": 9, "state": "queued", "after_ext": [x]})
        self.assertEqual((cause["who"], cause["what"]), ("Theirs", "can't start"))  # an older machine: its words, whole

    def test_a_refused_start_keeps_the_setup_its_new_worktree_is_owed(self):
        """Review round 2: the start that made its worktree was refused before its setup (Before the agent starts) ran;
        the retry found the worktree there and skipped the setup."""
        from unittest import mock
        import shepherdr_task.launch as launch
        wt = os.path.join(self.tmp, "wt")
        t = {"id": 1, "state": "queued", "mode": "worktree", "queue": {"space": "sp1"}}
        before = self.qs.before_start(t)
        os.makedirs(wt)  # begin() made it, then the launch was refused
        t.update(state="running", started=5, worktree=wt)
        t.pop("queue")
        self.qs.couldnt_start(t, before, self.Fail("no such space"))
        self.assertEqual((t["state"], t["queue"], t["worktree"]), ("queued", {"space": "sp1"}, wt))
        with mock.patch.object(launch, "settings_for", lambda s, sp: {"tasks": {"setup": "bun install"}}):
            self.assertEqual(launch.setup_for(None, t, "sp1", True), "bun install")  # had: True, as the retry finds it
            self.assertIsNone(launch.setup_for(None, t, "sp1", True))  # once only
        # one whose worktree was there before this start owes nothing new; a setup that had failed is owed again
        t = {"id": 2, "state": "queued", "mode": "worktree", "worktree": wt, "setup_failed": {"code": 1}}
        before = self.qs.before_start(t)
        t.pop("setup_failed")  # setup_for() took it, then the launch was refused
        self.qs.couldnt_start(t, before, self.Fail("x"))
        self.assertEqual(t["setup_failed"], {"code": 1})
        t = {"id": 3, "state": "queued", "mode": "worktree", "worktree": wt}
        self.qs.couldnt_start(t, self.qs.before_start(t), self.Fail("x"))
        self.assertNotIn("setup_failed", t)

    def test_needs_you_keeps_a_wait_record_with_its_age(self):
        """Review round 1: a list that keeps wait records showed it Working, then as a reply wait with no age. It gets
        an attention wait, from when it was held up, and keeps it until it can start."""
        from unittest import mock
        import shepherdr_task.news as news
        import shepherdr_task.wait_record as wr
        first = self.running("First")
        self.add("Second", after=first)
        self.run_cmd(self.commands.cmd_archive, id="2")
        self.add("Third", after="APP-2")
        self.done_by_hand(first)
        t0 = self.now_ms()
        self.tick_at(t0)
        self.tick_at(t0 + self.qs.STALL_MS)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(3)
            v, event, _ = news.news_state(s, t, [])
            self.assertEqual((v["status"], v["needs"], event), ("needs", "attention", "waiting"))
            with mock.patch.object(wr, "now", lambda: t0 + self.qs.STALL_MS + 5 * 60000):
                changed, _ = wr.track(t, v, [])
            w = wr.open_wait(t)
            self.assertTrue(changed)
            self.assertEqual((w["kind"], w["mark"]), ("attention", f"attention:{t0}"))
            self.assertEqual(w["first"], t0)  # round 2: its age from when it was first held up, never from zero
            s.dirty = True
        self.run_cmd(self.commands.cmd_unarchive, id="2")
        self.tick_at(t0 + self.qs.STALL_MS + 1)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(3)
            v, _, _ = news.news_state(s, t, [])
            wr.track(t, v, [])
            self.assertIsNone(wr.open_wait(t))  # it can start again: the wait ended

    def test_a_busy_machine_needs_you_after_a_while_and_clears(self):
        from unittest import mock
        first = self.running("First")
        self.add("Second", after=first)
        self.done_by_hand(first)
        t0 = self.now_ms()
        with mock.patch.object(self.tick, "machine_hold", lambda: "vm-a's memory is 92% full"):
            self.assertEqual(self.tick_at(t0), [])
            self.assertEqual(self.needs(2)[0], "queued")
            self.assertEqual(self.tick_at(t0 + self.qs.STALL_MS), [])
            self.assertEqual(self.needs(2), ("needs", "attention", "Can't start: its machine is too busy (vm-a's memory is 92% full)"))
        self.assertEqual(self.tick_at(t0 + self.qs.STALL_MS + 1), ["APP-2"])
        self.assertIsNone(self.task(2).get("start_stall"))

    def test_waiting_on_one_still_at_work_is_no_stall(self):
        first = self.running("First")
        self.add("Second", after=first)
        self.change(1, archived=1, archived_by="you")  # archived while Working: it can still be done
        t0 = self.now_ms()
        self.assertEqual(self.tick_at(t0 + 10 * self.qs.STALL_MS), [])
        self.assertEqual(self.needs(2), ("queued", None, None))
        self.assertEqual(self.show(2)["reason"], 'after "First"')

    # ---- Triage: being fixed only while it can still start ----

    def test_triage_counts_a_queued_task_only_while_it_can_start(self):
        import shepherdr_task.filing_gate as gate
        first = self.running("First")
        self.add("Fix the login loop", after=first)          # 2: can start
        self.add("Fix the logout loop", after=first)         # 3: archived
        self.add("Fix the signup loop", after="APP-3")       # 4: after an archived one
        self.add("Fix the reset loop")                       # 5: To do, the person's Start
        self.run_cmd(self.commands.cmd_archive, id="3")
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            d = s.data
        keys = {t["title"] for t in gate.tasks_of([d], "o/r") if t["state"] in gate.ACTIVE}
        self.assertEqual(keys, {"First", "Fix the login loop", "Fix the reset loop"})

    def test_seams(self):
        """The upstream lines this rests on (dmalis/shepherdr#706)."""
        import inspect
        turn = inspect.getsource(self.tick.tick_turn)
        self.assertIn("or t.get(\"archived\"):  # dmalis/shepherdr#54", turn)
        self.assertIn("queue_stall.note(s, t, queue_stall.held_up(s, t))", turn)
        self.assertIn("queue_stall.note(s, t, queue_stall.held_up(s, t, held))", turn)
        self.assertIn("queue_stall.couldnt_start(t, before, e)", turn)
        begin = inspect.getsource(self.real_begin)  # what couldnt_start() puts back: what begin() changes before launch
        for k in ("queue", "queued_at", "attention", "held", "scheduled_for", "review_gate", "started"):
            self.assertIn(f'"{k}"', begin)
            self.assertIn(k, self.qs.START_FIELDS)
        self.assertIn("_stuck(x, queue_stall.stuck_view(d), d.get(\"stuck_root\"))", inspect.getsource(self.queues.ext_state))
        import shepherdr_task.wait_record as wr
        self.assertIn('t.get("state") == "queued" and t.get("attention")', inspect.getsource(wr._track))
        self.assertIn("stuck = reason(s, task)", inspect.getsource(self.queues.queue_reason))
        self.assertIn('if st == "queued" and task.get("attention")', inspect.getsource(self.agents.task_status))
        self.assertIn("unarchive(s, t)  # dmalis/shepherdr#706", inspect.getsource(self.commands.start_in))
        import shepherdr_task.filing_gate as gate
        self.assertIn("can_start(d[\"tasks\"], t)", inspect.getsource(gate.tasks_of))
        with open(os.path.join(ROOT, "core", "tasks.js")) as f:
            js = f.read()
        self.assertIn("export function queueReason(list, task) {\n  // dmalis/shepherdr#706", js)
        self.assertIn('if (st === "queued" && task.attention && !task.archived) need("attention", task.attention);', js)
        self.assertIn("queue_stall.prefetch_ext(s)", inspect.getsource(self.tick.tick_store))
        self.assertIn("refresh_ext(s, t, budget=budget, machines=False)", turn)
        with open(os.path.join(ROOT, "web", "plugins", "tasks", "client.tsx")) as f:
            tsx = f.read()  # round 2: Start in Needs you is still the person's go past what it comes after
        self.assertIn("const now = t.status === 'queued' || !!t.queueHeld", tsx)
        self.assertIn("...(now ? { now: true } : {}),", tsx)
        self.assertIn("now ? 'Start now' : 'Start task'", tsx)  # final check 1: the label says what Start does
        import shepherdr_task.launch as launch
        self.assertIn('failed = task.pop("setup_failed", None)', inspect.getsource(launch.setup_for))


class WorkersNeverStallRounds(unittest.TestCase):
    """dmalis/shepherdr#215, changed by #617: a brief that names its review rounds sets nothing now (its Settings block wins), so ready counts the
    rounds its agent was told; --set review.rounds wins; an unclear brief sets nothing. Scheduled's real store."""
    run_cmd, add, task = Scheduled.run_cmd, Scheduled.add, Scheduled.task

    def setUp(self):
        Scheduled.setUp(self)

    def test_the_words_it_reads(self):
        from shepherdr_task import brief_rounds
        n = brief_rounds.named
        for words, want in (("Fix it. At most 2 review rounds.", 2), ("Up to two rounds of review, then ready.", 2),
                            ("Only one review round.", 1), ("Review rounds: 3", 3), ("Review rounds: at most 4 (this repo's)", 4),
                            ("no more than 10 review rounds", 10), ("Don't push. At most a single review round.", 1)):
            self.assertEqual(n(words), want, words)
        for words in ("Fix it.", "In review round 2, check the docs.", "at most 2 review rounds, then at most 3 review rounds",
                      "at most 12 review rounds", "At least 2 review rounds.", "Don't run 5 review rounds.",
                      "Never do at most 3 review rounds here.", "Two review rounds went fine.", "", None):
            self.assertIsNone(n(words), words)

    def test_a_briefs_words_set_no_rounds(self):
        """dmalis/shepherdr#617: its Settings block's Review rounds win over the brief's words, so they set nothing
        now; ready counts the rounds its agent was told. The person's own --set does, kept as theirs."""
        from shepherdr_task.settings import review_limits, settings_block
        self.add("Fix login", prompt="Fix the login. At most 2 review rounds.", here=True)
        t = self.task(1)
        self.assertNotIn("review_rounds", t.get("set") or {})
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertEqual(review_limits(s, s.find(1))[1], 0)
            self.assertIn("Review rounds, Final check, When review isn't fully green, Ask me first for, Merge and Approvals lines win over the brief above",
                          settings_block(s, s.find(1)))
        self.add("Other", prompt="At most 2 review rounds.", here=True, set=["review.rounds=4"])
        self.assertEqual(self.task(2)["set"]["review_rounds"], 4)  # the person's own --set (their own shell here)
        self.assertEqual(self.task(2)["overrides"]["review_rounds"]["by"], "person")

    def test_an_edited_brief_and_a_task_added_before(self):
        from shepherdr_task import brief_rounds
        t = {"prompt": "At most 2 review rounds."}
        self.assertIsNone(brief_rounds.apply(t, t["prompt"]))  # ready, on a task added before: nothing set
        self.assertNotIn("set", t)
        t = {"set": {"review_rounds": 2}, "brief_rounds": 2}  # one its brief set before: kept, said so
        self.assertIsNone(brief_rounds.apply(t, "Fix it."))
        self.assertEqual(t["set"]["review_rounds"], 2)
        from shepherdr_task.overrides import describe
        self.assertEqual(describe(t, "review_rounds"), "its brief's words, before settings decided")
        self.add("Edited", prompt="Fix it.", here=True)
        self.run_cmd(self.commands.cmd_edit, id="1", prompt="Fix it. At most 2 review rounds.", title=None, prompt_file=None)
        self.assertNotIn("review_rounds", self.task(1).get("set") or {})
        src = __import__("cmdspace").source()
        self.assertIn('brief_rounds.apply(t, t.get("prompt"))  # dmalis/shepherdr#215: a task added before', src)


class WorkersNeverStallTold(unittest.TestCase):
    """dmalis/shepherdr#215: ready --told / --nothing on a task no schedule started names the whole hand-in command."""
    run_cmd, tick_at, task, add, ready, auto = (Schedules32.run_cmd, Schedules32.tick_at, Schedules32.task, Schedules32.add,
                                                Schedules32.ready, Schedules32.auto)
    setUp = Schedules32.setUp

    def test_the_refusal_names_the_command(self):
        self.add("Release it")
        for kw in ({"told": "Released."}, {"nothing": True}):
            with self.assertRaises(self.Fail) as e:
                self.ready(id="1", **kw)
            said = str(e.exception)
            self.assertIn("wasn't started by a schedule", said)
            self.assertRegex(said, r"`\S*shepherdr-task\S* ready APP-1 --folder \S+ --summary \"<what the person now sees or can do>\"`")
            self.assertIn("--details", said)


class ScheduleCheck(unittest.TestCase):
    """dmalis/shepherdr#229: a schedule's check runs before its run: exit 0 starts it with the check's output, 1 to 125
    starts nothing (recorded as checked), and a failed check is said, never silent. A real list in a throwaway store
    and real `sh -c` checks; only starting an agent and the clock are faked (Schedules32's setUp)."""
    run_cmd, tick_at, task, auto = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task, Schedules32.auto

    def setUp(self):
        Schedules32.setUp(self)
        import shepherdr_task.schedule_gate as gate
        self.gate = gate
        self.addCleanup(gate._running.clear)
        SpaceCores(self)  # dmalis/shepherdr#563: Resume checks the schedule's space (sp1, live on this machine)

    def add(self, title, **kw):
        return Scheduled.add(self, title, **{"here": True, **kw})

    def round(self, ms=None, wait=True):
        """One scheduler round at that moment, then its checks (waited for unless wait=False): the round's report."""
        self.clock = ms
        report = {"started": [], "done": [], "attention": [], "fired": []}
        seen = self.__dict__.setdefault("seen", {})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.au.automations_pass(s, seen, report)
        self.threads = self.gate.start_checks(report, wait=wait)
        return report

    def due(self, check, **kw):
        a = self.auto("add", title="Watch", prompt="Look upstream.", when="every 30 minutes", check=check, **kw)
        return a, a["next_run"] + 1000

    def schedule(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return dict(s.data["automations"][0])

    def test_nothing_to_do_starts_no_task(self):
        a, at = self.due("echo all quiet; exit 1")
        self.assertIn("checks first", self.au.auto_line(a))
        r = self.round(at)
        self.assertEqual((r["fired"], self.started, [c["ref"] for c in r["checks"]]), ([], [], ["APP-A1"]))
        shown = self.auto("show", id="1")
        self.assertEqual((shown["last"]["ended"], shown["last"]["said"], shown["last_task"]), ("checked", "all quiet", None))
        self.assertIn("nothing to do", self.au.auto_line(shown))
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertEqual(s.data["tasks"], [])

    def test_work_starts_the_run_with_the_checks_output(self):
        _, at = self.due('echo "upstream 1636 updated by $SHEPHERDR_TASK_SCHEDULE for $SHEPHERDR_TASK_WHY"; '
                         'echo "last run [$SHEPHERDR_TASK_LAST_RUN]"')
        self.round(at)
        self.assertEqual(len(self.started), 1)
        t = self.task(1)
        self.assertIn("The schedule's check found:\nupstream 1636 updated by APP-A1 for time\nlast run []", t["prompt"])
        self.assertEqual(self.schedule()["runs"][-1]["task"], "APP-1")
        last = self.schedule()["last_run"]
        self.round(self.schedule()["next_run"] + 1000)
        self.assertIn(f"last run [{last}]", self.task(2)["prompt"])

    def test_a_failed_check_is_said_once_then_shown_until_one_works(self):
        _, at = self.due("no-such-check-command-229")
        self.round(at)
        self.assertEqual(len(self.started), 1)  # the first failure starts the run anyway, so its agent says it
        self.assertIn("The schedule's check failed: its command wasn't found (127)", self.task(1)["prompt"])
        self.assertEqual(self.schedule()["last_error"]["kind"], "check")
        self.task_done(1)
        self.round(self.schedule()["next_run"] + 1000)
        self.assertEqual(len(self.started), 1)  # the same outage: nothing more starts
        a = self.schedule()
        self.assertIn("Its check failed since", a["last_error"]["message"])
        self.assertIn("wasn't found", a["runs"][-1]["check_failed"])
        self.assertEqual(self.auto("show", id="1")["last"]["ended"], "check-failed")
        self.auto("edit", id="1", check="exit 1")
        self.round(self.schedule()["next_run"] + 1000)
        a = self.schedule()
        self.assertEqual((a.get("last_error"), a.get("check_failing"), a["runs"][-1].get("nothing")), (None, None, "check"))

    def test_the_time_limit_and_a_signal_are_failures(self):
        self.mock.patch.object(self.gate, "CHECK_TIMEOUT_S", 1).start()
        self.addCleanup(self.mock.patch.stopall)
        self.assertEqual(self.gate.run_check({"id": 1, "folder": self.folder, "command": "sleep 5", "why": ["time"]}),
                         ("failed", "it took longer than 1 s"))
        kind, why = self.gate.run_check({"id": 1, "folder": self.folder, "command": "kill -TERM $$", "why": ["time"]})
        self.assertEqual((kind, why), ("failed", "it was stopped by signal 15"))
        self.assertEqual(self.gate.run_check({"id": 1, "folder": self.folder, "command": "exit 2", "why": []})[0], "nothing")

    def test_what_comes_while_it_checks_makes_one_task(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", check="sleep 2; echo go")
        r = self.merge("First", wait=False)
        self.assertEqual(len(r["checks"]), 1)
        running = self.threads
        r = self.merge("Second", wait=False)
        self.assertEqual((self.started, self.threads), ([], []))  # joins the check that runs: no second one
        for t in running:
            t.join()
        self.assertEqual(len(self.started), 1)
        t = self.task(self.started[0][0])
        self.assertIn('the task "First" was merged', t["prompt"])
        self.assertIn('the task "Second" was merged', t["prompt"])
        self.assertEqual(self.schedule()["runs"][-1]["why"].count("merged:"), 2)

    def test_a_slow_check_holds_up_no_other_schedule(self):
        _, at = self.due("sleep 3; exit 1")
        self.auto("add", title="Other", prompt="x", when="every 30 minutes")
        import time as clock
        t0 = clock.monotonic()
        r = self.round(at, wait=False)
        self.assertLess(clock.monotonic() - t0, 1.5)
        self.assertEqual([f["automation"] for f in r["fired"]], ["APP-A2"])
        self.assertIn("checking now", self.au.auto_line(self.auto("show", id="1")))
        for t in self.threads:
            t.join()

    def test_a_restart_mid_check_checks_again_and_starts_once(self):
        _, at = self.due("echo go")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0]["checking"] = {"since": 1, "whys": [["time", None]]}
            s.dirty = True
        r = self.round(at)  # this scheduler runs no thread for it: checked again, its time's reason folded in
        self.assertEqual((len(r["checks"]), len(self.started)), (1, 1))
        self.assertEqual(self.schedule().get("checking"), None)
        self.round(at + 1000)
        self.assertEqual(len(self.started), 1)

    def test_run_now_goes_around_the_check(self):
        self.due("exit 1")
        self.auto("run-now", id="1")
        self.assertEqual(len(self.started), 1)

    def test_check_and_fold_are_set_and_taken_away(self):
        a = self.auto("add", title="Watch", prompt="x", when="hourly", check="tools/watch-check", fold=True)
        self.assertEqual((a["check"], a["fold"]), ("tools/watch-check", True))
        a = self.auto("edit", id="1", check="", fold=False)
        self.assertEqual((a["check"], a["fold"]), (None, None))
        with self.assertRaisesRegex(self.Fail, "A one-off runs once"):
            self.auto("add", title="Once", prompt="x", when="once fri 9:00", check="exit 1")

    def test_the_call_it_hangs_on(self):
        """The patch's one call site in upstream's automations_pass(), and fire()'s arguments it uses."""
        import inspect
        self.assertIn("schedule_gate.gate(s, a, whys, report)", inspect.getsource(self.au.automations_pass))
        # the four it passes; dmalis/shepherdr#754 adds an optional args after them (who pressed Run now)
        self.assertEqual(list(inspect.signature(self.au.fire).parameters)[:4], ["s", "a", "why", "brief"])
        self.assertIn("schedule_gate.start_checks(report, wait=args.once)", inspect.getsource(self.au.cmd_scheduler))
        self.assertIn("if schedule_gate.busy():\n                continue", inspect.getsource(self.au.cmd_scheduler))  # no re-exec mid-check

    def test_a_reason_that_comes_mid_check_is_checked_on_its_own(self):
        """The check saw only the first merge: its "nothing" covers that one, and the second is checked after."""
        self.auto("add", title="Install", prompt="Install it.", on="merged",
                  check='sleep 2; case "$SHEPHERDR_TASK_WHY" in *APP-2*) echo go;; *) exit 1;; esac')
        self.merge("First", wait=False)
        running = self.threads
        self.merge("Second", wait=False)
        for t in running:
            t.join()
        self.assertEqual(self.started, [])
        self.assertEqual(self.schedule()["runs"][-1]["why"], "merged: APP-1")
        self.assertEqual([w[0] for w in self.schedule()["checking"]["whys"]], ["merged: APP-2"])
        self.round()
        self.assertEqual(len(self.started), 1)
        self.assertIn('the task "Second" was merged', self.task(self.started[0][0])["prompt"])
        self.assertIsNone(self.schedule().get("checking"))

    def test_past_its_time_the_whole_check_is_stopped(self):
        self.mock.patch.object(self.gate, "CHECK_TIMEOUT_S", 1).start()
        self.addCleanup(self.mock.patch.stopall)
        pidfile = os.path.join(self.folder, "child.pid")
        self.assertEqual(self.gate.run_check({"id": 1, "folder": self.folder, "why": [],
                                              "command": f"sleep 30 & echo $! > {pidfile}; wait"})[0], "failed")
        with open(pidfile) as f:
            pid = int(f.read())
        import time as clock
        for _ in range(40):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            clock.sleep(0.05)
        else:
            self.fail("the check's child still runs")

    def test_schedules_switched_off_mid_check_start_nothing(self):
        _, at = self.due("sleep 1; echo go")
        self.round(at, wait=False)
        self.mock.patch.object(self.au, "plugin_off", lambda name: name == "schedules").start()
        self.addCleanup(self.mock.patch.stopall)
        for t in self.threads:
            t.join()
        self.assertEqual((self.started, self.schedule().get("checking")), ([], None))

    def test_taking_the_check_away_keeps_what_waits_on_it(self):
        _, at = self.due("echo go")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0]["checking"] = {"since": 1, "whys": [["time", None]]}
            s.dirty = True
        self.auto("edit", id="1", check="")
        self.assertTrue(self.schedule().get("checking"))
        r = self.round(at - 2000)  # not due again: only what waited
        self.assertEqual((len(self.started), r.get("checks")), (1, None))
        self.assertIsNone(self.schedule().get("checking"))

    def test_a_check_that_fails_twice_keeps_the_second_merge_and_checks_it_again(self):
        """Feedback b0a66147cb: a failed check starts the run anyway, but a second failure in a row recorded its
        merge and dropped it, so it waited unseen until another merge came. It is kept on the schedule and checked
        again after a short wait that grows, and once the check works the run names it."""
        self.auto("add", title="Install", prompt="Install it.", on="merged", check="no-such-check-command-469")
        self.merge("First")
        self.assertEqual(len(self.started), 1)  # the first failure starts the run anyway
        self.task_done(self.started[0][0])
        self.merge("Second")
        self.assertEqual(len(self.started), 1, "the same outage: no second run")
        a = self.schedule()
        self.assertIn("wasn't found", a["runs"][-1]["check_failed"])
        kept = a.get("retry") or {}
        self.assertEqual([w[0] for w in kept.get("whys") or []], ["merged: APP-3"], "the merge is kept, not dropped")
        self.assertIn("1 waiting to check again at", self.au.auto_line(self.auto("show", id="1")))
        r = self.round(kept["at"] - 1000)
        self.assertEqual((r.get("checks"), len(self.started)), (None, 1), "not before its wait")
        runs = len(a["runs"])
        r = self.round(kept["at"] + 1000)  # still failing: kept, the wait longer
        self.assertEqual((len(r["checks"]), len(self.started)), (1, 1))
        a = self.schedule()
        self.assertEqual((len(a["runs"]), a["runs"][-1]["tries"]), (runs, 2), "one record per outage, its tries counted")
        again = a["retry"]
        self.assertEqual([w[0] for w in again["whys"]], ["merged: APP-3"])
        self.assertGreater(again["at"] - (kept["at"] + 1000), kept["at"] - a["check_failing"]["since"] - 1000,
                           "each failure in a row waits longer")
        self.auto("edit", id="1", check="echo go")
        self.round(again["at"] + 1000)
        self.assertEqual(len(self.started), 2, "the check works: one run for the kept merge")
        self.assertIn('the task "Second" was merged', self.task(self.started[1][0])["prompt"])
        a = self.schedule()
        self.assertEqual((a.get("retry"), a.get("check_failing"), a.get("last_error")), (None, None, None))

    def test_merges_during_an_outage_wait_with_the_kept_one(self):
        """A merge that comes while a failed check's reasons wait joins them: an outage runs its check once a wait,
        however often merges come, and then asks about all of them."""
        self.auto("add", title="Install", prompt="Install it.", on="merged", check="no-such-check-command-469")
        self.merge("First")
        self.task_done(self.started[0][0])
        self.merge("Second")
        at = self.schedule()["retry"]["at"]
        r = self.merge("Third")
        self.assertEqual((r.get("checks"), len(self.started)), (None, 1), "no check before the wait ends")
        self.assertEqual([w[0] for w in self.schedule()["retry"]["whys"]], ["merged: APP-3", "merged: APP-4"])
        self.assertEqual(self.schedule()["retry"]["at"], at)
        self.mock.patch.dict(os.environ, {"PATH": os.environ["PATH"]}).start()
        self.addCleanup(self.mock.patch.stopall)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0]["check"] = 'echo "$SHEPHERDR_TASK_WHY"'  # fixed by hand: the wait still holds
            s.dirty = True
        self.round(at + 1000)
        self.assertEqual(len(self.started), 2)
        t = self.task(self.started[1][0])
        self.assertIn("merged: APP-3\nmerged: APP-4", t["prompt"], "the check was asked about both")

    def test_an_answer_from_a_check_changed_meanwhile_is_asked_again(self):
        """Settle takes only the check that ran: one edited mid-check is asked again, its reasons kept."""
        self.auto("add", title="Install", prompt="Install it.", on="merged", check="sleep 1; exit 1")
        self.merge("First", wait=False)
        running = self.threads
        self.auto("edit", id="1", check="echo go")
        for t in running:
            t.join()
        self.assertEqual(self.started, [])
        self.assertEqual([w[0] for w in self.schedule()["checking"]["whys"]], ["merged: APP-1"], "not taken as checked")
        self.round()
        self.assertEqual(len(self.started), 1)
        self.assertIn('the task "First" was merged', self.task(self.started[0][0])["prompt"])

    def test_a_new_check_asks_about_what_waits_at_once_and_nothing_ends_it(self):
        """A check edited during the wait is asked about what waits in the next round, not after the wait; one that
        says there is nothing to do ends the outage and lets the kept merge go (it was asked about it)."""
        self.auto("add", title="Install", prompt="Install it.", on="merged", check="no-such-check-command-469")
        self.merge("First")
        self.task_done(self.started[0][0])
        self.merge("Second")
        self.auto("edit", id="1", check='case "$SHEPHERDR_TASK_WHY" in *APP-3*) exit 1;; *) echo go;; esac')
        r = self.round()
        self.assertEqual((len(r["checks"]), len(self.started)), (1, 1))
        a = self.schedule()
        self.assertEqual((a.get("retry"), a.get("check_failing"), a["runs"][-1].get("nothing")), (None, None, "check"))
        self.assertEqual(a["runs"][-1]["why"], "merged: APP-3")

    def test_a_run_now_during_an_outage_keeps_its_one_record(self):
        """A Run now between two retries is a run of its own; the outage's retries still update its one record."""
        self.auto("add", title="Install", prompt="Install it.", on="merged", check="no-such-check-command-469")
        self.merge("First")
        self.task_done(self.started[0][0])
        self.merge("Second")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            a = s.data["automations"][0]
            a["runs"].append({"at": a["runs"][-1]["at"] + 1, "why": "run now", "task": "APP-9"})
            at = a["retry"]["at"]
            s.dirty = True
        self.round(at + 1000)
        runs = self.schedule()["runs"]
        self.assertEqual([("check_failed" in r, r.get("tries")) for r in runs[-2:]], [(True, 2), (False, None)])

    def test_newest_reasons_are_passed_and_the_rest_counted(self):
        gate = self.store_mod.__name__.rsplit(".", 1)[0] + ".schedule_gate"
        import importlib
        g = importlib.import_module(gate)
        lines = [f"merged: APP-{i}" for i in range(g.PASSED + 5)]
        got = g.newest(lines)
        self.assertEqual((len(got), got[0], got[-1]), (g.PASSED + 1, "... and 5 earlier", lines[-1]))
        self.assertEqual(g.newest(lines[:3]), lines[:3])
        r = {"whys": []}
        g.kept(r, [(w, None) for w in lines] + [(lines[0], "again")])
        self.assertEqual((len(r["whys"]), r["whys"][-1]), (len(lines), [lines[0], "again"]), "none dropped, each once")

    def test_a_kept_merge_goes_on_when_the_check_is_taken_away(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", check="no-such-check-command-469")
        self.merge("First")
        self.task_done(self.started[0][0])
        self.merge("Second")
        self.auto("edit", id="1", check="")
        self.round()
        self.assertEqual(len(self.started), 2)
        self.assertIn('the task "Second" was merged', self.task(self.started[1][0])["prompt"])
        self.assertIsNone(self.schedule().get("retry"))

    # dmalis/shepherdr#350: the schedule's latest settled check, kept apart from its runs for its row
    def ticking(self):
        """The gate's own clock, a step on at each call, so each settled check has a later time."""
        tick = iter(range(10**12, 10**13, 1000))
        self.mock.patch.object(self.gate, "now", lambda: next(tick)).start()
        self.addCleanup(self.mock.patch.stopall)

    def test_a_quiet_check_is_kept_across_a_reopen_and_run_nows(self):
        _, at = self.due("echo all quiet; exit 1")
        self.round(at)
        lc = self.schedule()["last_check"]  # read again from the list on disk
        self.assertEqual((lc["result"], lc["said"]), ("nothing", "all quiet"))
        self.assertGreater(lc["at"], 0)
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertEqual(s.data["tasks"], [], "a quiet check adds no task")
        self.assertEqual(self.started, [])
        self.mock.patch.object(self.au, "RUNS_KEPT", 3).start()
        self.addCleanup(self.mock.patch.stopall)
        for _ in range(4):  # Run now goes around the check, and rolls its record out of the kept runs
            self.auto("run-now", id="1")
        a = self.schedule()
        self.assertEqual((len(a["runs"]), [r.get("nothing") for r in a["runs"]]), (3, [None] * 3))
        self.assertEqual(a["last_check"], lc, "Run now leaves the last check as it was")
        shown = self.auto("show", id="1")
        self.assertEqual(shown["last_check"], lc)
        self.assertIn("nothing to do (all quiet)", self.au.auto_detail(shown))

    def test_found_work_says_how_its_run_started(self):
        _, at = self.due("echo go")
        self.round(at)
        self.assertEqual((self.schedule()["last_check"]["result"], len(self.started)), ("started", 1))
        self.mock.patch.object(self.au, "queue_reason", lambda s, t: "two tasks already run").start()
        self.addCleanup(self.mock.patch.stopall)
        self.round(self.schedule()["next_run"] + 1000)
        lc = self.schedule()["last_check"]
        self.assertEqual((lc["result"], lc["said"], len(self.started)), ("queued", "two tasks already run", 1))
        self.mock.patch.object(self.au, "queue_reason", lambda s, t: None).start()
        self.mock.patch.object(self.au, "worker_argv", lambda *x, **k: (_ for _ in ()).throw(self.Fail("no agent here"))).start()
        self.round(self.schedule()["next_run"] + 1000)
        lc = self.schedule()["last_check"]
        self.assertEqual((lc["result"], lc["said"]), ("not-started", "no agent here"))

    def test_a_failed_check_is_its_last_check_and_each_retry_moves_its_time(self):
        self.ticking()
        self.auto("add", title="Install", prompt="Install it.", on="merged", check="no-such-check-command-350")
        self.merge("First")
        first = self.schedule()["last_check"]
        self.assertEqual(len(self.started), 1, "its first failure starts the run anyway")
        self.assertEqual(first["result"], "failed")
        self.assertIn("wasn't found", first["said"])
        self.task_done(self.started[0][0])
        self.merge("Second")
        a = self.schedule()
        second = a["last_check"]
        self.assertEqual(second["result"], "failed")
        self.assertGreater(second["at"], first["at"])
        runs = len(a["runs"])
        self.round(a["retry"]["at"] + 1000)  # a retry of the same outage: one record in its runs, a later check
        a = self.schedule()
        self.assertEqual((len(a["runs"]), a["runs"][-1]["tries"]), (runs, 2))
        self.assertGreater(a["last_check"]["at"], second["at"])
        self.auto("edit", id="1", check="exit 1")
        self.round(a["retry"]["at"] + 1000)
        self.assertEqual(self.schedule()["last_check"]["result"], "nothing")

    def test_an_answer_thrown_away_leaves_the_last_check(self):
        """Paused mid-check, or its check changed or taken away: the answer is discarded, and the last one stays."""
        _, at = self.due("exit 1")
        self.round(at)
        lc = self.schedule()["last_check"]
        self.auto("edit", id="1", check="sleep 1; echo go")
        self.round(self.schedule()["next_run"] + 1000, wait=False)
        self.auto("pause", id="1")
        for t in self.threads:
            t.join()
        self.assertEqual((self.started, self.schedule()["last_check"]), ([], lc))
        self.auto("resume", id="1")
        self.round(self.schedule()["next_run"] + 1000, wait=False)
        self.auto("edit", id="1", check="sleep 1; exit 1")
        for t in self.threads:
            t.join()
        self.assertEqual(self.schedule()["last_check"], lc, "the old check's answer")
        self.auto("edit", id="1", check="")
        self.assertEqual(self.schedule()["last_check"], lc, "kept while the check is away")
        self.assertNotIn("Last check", self.au.auto_detail(self.auto("show", id="1")), "and not shown")
        self.auto("edit", id="1", check="exit 1")
        self.assertIn("Last check", self.au.auto_detail(self.auto("show", id="1")))

    def test_triage_holding_its_run_is_no_run_started(self):
        """Triage's schedule (#235): a check that found work while Triage may not run says so, apart from a run."""
        _, at = self.due("echo go")
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0]["triage"] = {"repo": "o/r"}
            s.dirty = True
        import importlib
        triage = importlib.import_module(self.store_mod.__name__.rsplit(".", 1)[0] + ".triage")
        self.mock.patch.object(triage, "fire_refusal", lambda s, a: "Triage is paused for this repo.").start()
        self.addCleanup(self.mock.patch.stopall)
        self.round(at)
        lc = self.schedule()["last_check"]
        self.assertEqual((lc["result"], lc["said"], self.started), ("refused", "Triage is paused for this repo.", []))

    # -- helpers for events --
    def merge(self, title, wait=True):
        """A task of this folder merges: added and seen once, then merged and seen again (one round each)."""
        v = self.add(title)
        self.round(wait=wait)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(v["ref"])
            t.update(state="done", merged=True)
            s.dirty = True
        return self.round(wait=wait)

    def task_done(self, ref):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(ref).update(state="done", quiet="nothing")
            s.dirty = True


class ScheduleFold(unittest.TestCase):
    """dmalis/shepherdr#229: one run at a time (--fold): the first event starts at once; what comes while its run is open
    is one run after it, naming every reason."""
    run_cmd, tick_at, task, auto = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task, Schedules32.auto
    setUp, add, round, merge, task_done, schedule = (ScheduleCheck.setUp, ScheduleCheck.add, ScheduleCheck.round,
                                                     ScheduleCheck.merge, ScheduleCheck.task_done, ScheduleCheck.schedule)

    def test_a_burst_during_a_run_is_one_run_after_it(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", fold=True)
        self.merge("First")
        self.assertEqual(len(self.started), 1)  # at once
        first = self.started[0][0]
        for title in ("Second", "Third", "Fourth"):
            self.merge(title)
        self.assertEqual(len(self.started), 1)
        shown = self.auto("show", id="1")
        self.assertIn("one run at a time; 3 waiting for its run to end", self.au.auto_line(shown))
        self.task_done(first)
        self.round()
        self.assertEqual(len(self.started), 2)
        t = self.task(self.started[1][0])
        for title in ("Second", "Third", "Fourth"):
            self.assertIn(f'the task "{title}" was merged', t["prompt"])
        self.assertNotIn('"First"', t["prompt"])
        self.assertEqual(self.schedule().get("folded"), None)
        self.task_done(self.started[1][0])
        self.merge("Fifth")  # a lone merge, nothing open: at once
        self.assertEqual(len(self.started), 3)

    def test_without_fold_each_merge_is_its_own_run(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged")
        self.merge("First")
        self.merge("Second")
        self.assertEqual(len(self.started), 2)

    def test_fold_and_check_together(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", fold=True, check="exit 1")
        self.merge("First")
        self.assertEqual((self.started, self.schedule()["runs"][-1].get("nothing")), ([], "check"))
        self.auto("edit", id="1", check="echo go")
        self.merge("Second")
        self.assertEqual(len(self.started), 1)
        self.merge("Third")
        self.assertEqual(len(self.started), 1)  # its run is open: folded
        self.task_done(self.started[0][0])
        self.round()
        self.assertEqual(len(self.started), 2)
        self.assertIn('the task "Third" was merged', self.task(self.started[1][0])["prompt"])

    def test_no_fold_starts_what_was_folded(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", fold=True)
        self.merge("First")
        self.merge("Second")
        self.assertEqual(len(self.started), 1)
        self.auto("edit", id="1", fold=False)
        self.round()
        self.assertEqual(len(self.started), 2)
        self.assertIn('the task "Second" was merged', self.task(self.started[1][0])["prompt"])


class ScheduleGap(unittest.TestCase):
    """dmalis/shepherdr#469: a gap between runs (--gap): the first event after a quiet spell starts at once; what comes
    sooner after a run started waits for the gap and goes as one run, naming every reason."""
    run_cmd, tick_at, task, auto = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task, Schedules32.auto
    setUp, add, round, task_done, schedule = (ScheduleCheck.setUp, ScheduleCheck.add, ScheduleCheck.round,
                                              ScheduleCheck.task_done, ScheduleCheck.schedule)
    T0 = 1_800_000_000_000
    MIN = 60_000

    def merge(self, title, at):
        """A task merges at that moment (ms): added and seen once, then merged and seen again."""
        v = self.add(title)
        self.round(at)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(v["ref"]).update(state="done", merged=True)
            s.dirty = True
        return self.round(at)

    def test_a_burst_within_the_gap_is_one_run_after_it(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", fold=True, gap="15")
        self.merge("First", self.T0)
        self.assertEqual(len(self.started), 1)  # at once: no run before it
        self.task_done(self.started[0][0])     # its run ended after a few minutes
        for i, title in enumerate(("Second", "Third", "Fourth")):
            self.merge(title, self.T0 + (5 + i) * self.MIN)
        self.assertEqual(len(self.started), 1)  # within 15 minutes of the first run's start: they wait
        line = self.au.auto_line(self.auto("show", id="1"))
        self.assertIn("at most one run every 15 min; 3 waiting for the gap until", line)
        self.round(self.T0 + 14 * self.MIN)
        self.assertEqual(len(self.started), 1)
        self.round(self.T0 + 15 * self.MIN + 1)
        self.assertEqual(len(self.started), 2)  # one run for the three
        t = self.task(self.started[1][0])
        for title in ("Second", "Third", "Fourth"):
            self.assertIn(f'the task "{title}" was merged', t["prompt"])
        self.assertIsNone(self.schedule().get("spaced"))

    def test_after_a_quiet_spell_a_merge_starts_at_once(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", gap="15")
        self.merge("First", self.T0)
        self.task_done(self.started[0][0])
        self.merge("Second", self.T0 + 16 * self.MIN)
        self.assertEqual(len(self.started), 2)

    def test_a_check_that_found_nothing_starts_no_gap(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", gap="15", check="exit 1")
        self.merge("Docs only", self.T0)
        self.assertEqual((self.started, self.schedule()["runs"][-1].get("nothing")), ([], "check"))
        self.auto("edit", id="1", check="echo go")
        self.merge("A fix", self.T0 + 2 * self.MIN)
        self.assertEqual(len(self.started), 1)  # no run started before it: no gap to wait for

    def test_the_gap_holds_while_the_run_is_open_too_and_fold_keeps_it_one(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", fold=True, gap="15")
        self.merge("First", self.T0)
        self.merge("Second", self.T0 + 2 * self.MIN)   # its run still open: folded
        self.task_done(self.started[0][0])
        self.round(self.T0 + 4 * self.MIN)            # the run ended, the gap still holds
        self.assertEqual(len(self.started), 1)
        self.merge("Third", self.T0 + 6 * self.MIN)
        self.round(self.T0 + 15 * self.MIN + 1)
        self.assertEqual(len(self.started), 2)
        t = self.task(self.started[1][0])
        self.assertIn('the task "Second" was merged', t["prompt"])
        self.assertIn('the task "Third" was merged', t["prompt"])

    def test_gap_0_starts_what_waits(self):
        self.auto("add", title="Install", prompt="Install it.", on="merged", gap="15")
        self.merge("First", self.T0)
        self.task_done(self.started[0][0])
        self.merge("Second", self.T0 + 3 * self.MIN)
        self.assertEqual(len(self.started), 1)
        self.auto("edit", id="1", gap="0")
        self.round(self.T0 + 4 * self.MIN)
        self.assertEqual(len(self.started), 2)
        self.assertNotIn("gap", self.schedule())

    def test_a_bad_gap_is_refused(self):
        for bad in ("soon", "-5", str(24 * 60 + 1)):
            with self.assertRaises(self.au.Fail):
                self.auto("add", title="Install", prompt="Install it.", on="merged", gap=bad)


class TypedAsks(unittest.TestCase):
    """Stalls 2d (docs/specs/typed-asks.md): shepherdr-task ask and answer on Scheduled's real task list on disk, the
    wait record they keep, and what counts as someone writing to the agent. hc, the caller's labels and delivery are
    faked."""
    run_cmd, add, task = Scheduled.run_cmd, Scheduled.add, Scheduled.task

    def setUp(self):
        Scheduled.setUp(self)
        from unittest import mock
        import shepherdr_task.asks as asks
        import shepherdr_task.launch as launch
        import shepherdr_task.news as news
        import shepherdr_task.wait_record as wait_record
        self.asks, self.wr, self.mock = asks, wait_record, mock
        self.me, self.held, self.worker, self.asking, self.real_caller = {}, [], "t1", False, asks.caller
        patches = [mock.patch.object(asks, "own_core_check", lambda: None),
                   mock.patch.object(asks, "caller", lambda: self.caller_now()),
                   mock.patch.object(asks, "worker_of", lambda s, t: self.worker),
                   mock.patch.object(news, "hold", lambda addr, text, how, task=None: self.held.append((addr, text, task))),
                   mock.patch.object(news, "held_pass", lambda report, only=None: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.ref = self.add("Sticker book", here=True)["ref"]
        self.edit(state="running", started=1, agents=[{"address": "t1", "agent": "claude", "at": 1}])

    def edit(self, **kw):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(self.ref).update(kw)
            s.dirty = True

    def caller_now(self):
        # an ask comes from the task's worker unless a test names another caller; an answer from self.me
        if self.asking and self.me == {}:
            return {"shepherdr.task": self.store_key(), "shepherdr.role": "worker"}
        return self.me

    def ask(self, q="Rename the flag or keep it?", choice=None, me=None, context=None):
        self.asking = True
        try:
            if me is not None:
                was, self.me = self.me, me
                try:
                    return self.run_cmd(self.asks.cmd_ask, id=self.ref, question=q, choice=choice, context=context)
                finally:
                    self.me = was
            return self.run_cmd(self.asks.cmd_ask, id=self.ref, question=q, choice=choice, context=context)
        finally:
            self.asking = False

    def answer(self, wait, text="", settled=False):
        return self.run_cmd(self.asks.cmd_answer, id=self.ref, wait=wait, text=text, settled=settled)

    def refused(self, fn, *words, **kw):
        with self.assertRaises(self.Fail) as e:
            fn(**kw)
        for w in words:
            self.assertIn(w, str(e.exception))

    def test_an_ask_tells_its_review_as_recorded(self):
        """dmalis/shepherdr#775: the e2e run's worker asked "ended with no findings" of a reviewer recorded as ended
        without a verdict: refused, nothing asked. An ask about its review carries what Shepherdr recorded."""
        from shepherdr_task.base import now
        self.edit(review_reviewer={"agent": "claude"}, review_launches=[
            {"id": "rv-1", "agent": "claude", "state": "failed", "why": "no answer", "at": now(),
             "exit": {"ran_s": 41, "status": "its terminal had ended (exit code 0)"}}])
        self.refused(self.ask, "Claude Code passed or found nothing", "Claude Code ended without a verdict",
                     "Nothing was asked.", q="Claude Code's review ended with no findings. Hand it in?")
        self.refused(self.ask, "names a review that didn't pass", q="Hand it in?",
                     choice=["Land on Claude's review", "Fix more"])
        self.assertNotIn("ask", self.task(self.ref))
        self.ask("The review gave no verdict. Hand it in unreviewed or try again?")
        q = self.task(self.ref)["ask"]["q"]
        self.assertIn("(Review as Shepherdr recorded it: Claude Code ended without a verdict (", q)
        self.assertIn("ran 41 s; Herdr says its terminal had ended (exit code 0)). No reviewer gave a verdict, so it "
                      "wasn't reviewed.)", q)

    def test_the_assistants_typed_words_never_decide_the_landing(self):
        """dmalis/shepherdr#730, asked once: only an explicit --land answer decides how a task lands. The Assistant's
        typed reply to its worker's own "hand in?", "Fix X, then hand it in as is" too, is passed on as it is and keeps
        no landing decision."""
        for words in ("Hand it in as is.", "Fix the error page, then hand it in as is."):
            self.me = {}
            wid = self.ask("Hand in?")["wait"]
            self.me = {"shepherdr.role": "coordinator"}
            self.answer(wid, words)
            self.assertIn(f">{words}</shepherdr-answer>", self.held[-1][1], "passed on as it is")
            self.assertNotIn("landing decision", self.held[-1][1])
            t = self.task(self.ref)
            self.assertNotIn("landing_decision", t, words)
            self.assertNotIn("landing_fixes", t, words)

    def test_an_ask_opens_its_typed_wait_at_once(self):
        out = self.ask(choice=["Rename", "Keep"])
        t = self.task(self.ref)
        self.assertRegex(out["wait"], r"^[0-9a-f]{16}$")
        self.assertEqual((t["ask"]["id"], t["ask"]["q"], t["ask"]["choices"]), (out["wait"], "Rename the flag or keep it?", ["Rename", "Keep"]))
        w = t["wait"]
        self.assertEqual((w["id"], w["kind"], w["typed"], w["mark"], w["why"]),
                         (out["wait"], "reply", True, f"ask:{out['wait']}", "Rename the flag or keep it?"))
        self.assertGreater(w["deadline"], w["first"], "Ask me after, as an inferred wait's")
        # a newer ask replaces it: the old one says so, the wait is the new one's
        again = self.ask("Keep the old name?")
        t = self.task(self.ref)
        self.assertEqual((t["wait"]["id"], t["wait"]["prev"]["id"]), (again["wait"], out["wait"]))

    def test_a_second_ask_says_it_replaced_the_first(self):
        """dmalis/shepherdr#639: a newer ask closes the open one unanswered: its worker hears it from the command, and
        the old question waits on the task for the news pass to tell its Assistant (AskStaysOpenUntilAnswered)."""
        first = self.ask()["wait"]
        out = self.io.StringIO()
        self.asking = True
        try:
            with self.redirect(out):
                self.asks.cmd_ask(self.argparse.Namespace(id=self.ref, question="Keep the old name?", choice=None,
                                                          folder=self.folder, json=False))
        finally:
            self.asking = False
        self.assertIn(f"It replaces your open question (wait {first}), which closed without an answer.", out.getvalue())
        t = self.task(self.ref)
        self.assertEqual(t["ask_closed"], [{"id": first, "q": "Rename the flag or keep it?", "how": "replaced",
                                            "at": t["ask"]["at"]}])
        third = self.ask("Or drop it?")
        self.assertEqual(third["replaced"], t["ask"]["id"])
        self.assertEqual([n["id"] for n in self.task(self.ref)["ask_closed"]], [first, t["ask"]["id"]], "each one kept")

    def logged(self, text, sender=None):
        """One message to its worker, logged as Claude Code logs it, just after now (hc send's wrapper when sender)."""
        import datetime
        import json
        from shepherdr_task.base import now
        log = os.path.join(self.folder, "worker-session.jsonl")
        at = datetime.datetime.fromtimestamp((now() + 1000) / 1000, datetime.timezone.utc)
        words = f'<hc from="{sender}">{text}</hc>' if sender else text
        with open(log, "a") as f:
            f.write(json.dumps({"type": "user", "timestamp": at.isoformat().replace("+00:00", "Z"), "origin": {"kind": "human"},
                                "message": {"role": "user", "content": words}}) + "\n")
        self.edit(agents=[{"address": "t1", "agent": "claude", "at": 1, "log": log}])

    def test_a_reply_already_in_its_chat_is_never_closed_unanswered_by_a_newer_ask(self):
        """dmalis/shepherdr#1174, review round 1: its Assistant had replied in its worker's chat, and the worker asked
        a newer question before the news pass read it: the old ask closed as replaced, "without an answer", and its
        Assistant was told to answer again. The reply answers it, as the news pass would find; the person's moves it on."""
        import shepherdr_task.ask_closed as ask_closed
        first = self.ask()["wait"]
        self.logged("Keep it, and say why in the PR.", sender="t9")
        with self.mock.patch.object(ask_closed, "its_assistant", lambda t, sender: sender == "t9"):  # hc's lookup
            out = self.ask("Should the docs say so too?")
        self.assertNotIn("replaced", out)
        t = self.task(self.ref)
        self.assertEqual(t["ask"]["prev"]["outcome"]["how"], "answered")
        self.assertNotIn("ask_closed", t, "nobody told it closed unanswered")
        second = out["wait"]
        self.logged("Hold on, I'll look at the docs myself.")   # the person, in its terminal
        self.ask("Rename the docs page then?")
        t = self.task(self.ref)
        self.assertEqual([(n["id"], n["how"]) for n in t["ask_closed"]], [(second, "moved-on")])

    def test_a_newer_ask_the_same_in_every_part_takes_an_answer_to_the_old_one(self):
        """dmalis/shepherdr#1174, items 7 and 9: an answer that raced the worker's newer ask goes to it only when that
        asks exactly the same (question, choices, context); its Assistant is told where it goes. Anything else
        differing is refused, as before."""
        first = self.ask(choice=["Rename", "Keep"], context="The flag is read by two services.")["wait"]
        second = self.ask(choice=["Rename", "Keep"], context="The flag is read by two services.")["wait"]
        [n] = self.task(self.ref)["ask_closed"]
        self.assertEqual((n["id"], n.get("by")), (first, second))
        self.me = {"shepherdr.role": "coordinator"}
        said = self.answer(first, "Keep")
        self.assertEqual((said["wait"], said["carried"]), (second, first))
        self.me = {}
        third = self.ask(choice=["Rename", "Keep"], context="Only one service reads it now.")["wait"]
        fourth = self.ask(choice=["Rename", "Keep"], context="Only one service reads it, and it is going away.")["wait"]
        self.assertNotIn("by", self.task(self.ref)["ask_closed"][-1], "another context: not the same question")
        self.me = {"shepherdr.role": "coordinator"}
        self.refused(self.answer, "is over or was replaced", wait=third, text="Keep")
        self.assertNotEqual(fourth, third)

    def test_an_ask_says_its_limits_up_front_and_carries_its_context(self):
        """#833, layer 9 (Feedback 60: ce5f18fd52, b4bd07d918, 55dbdb788a, 356a24ff47, 30b68d0424, 925a04684b,
        5fc6a40d4c, 8f84a5f7fc, d6b9574f4c, b490c0ea43, 2b3109a8e7): ask's limits were found only by hitting them, and a
        decision's context had no room. Its help names them, a refusal says the length it got and how much to cut, and
        --context carries the detail its Assistant reads under the question."""
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "ask", "--help"], capture_output=True,
                           text=True)
        helped = " ".join(r.stdout.split())
        for words in ("one line, at most 300 characters", "up to 4, at most 40 characters each", "--context",
                      "at most 1500 characters"):
            self.assertIn(words, helped)
        long = "Keep the flag? " + "x" * 330
        self.refused(self.ask, f"Your question has {len(long)} characters", "at most 300", f"cut {len(long) - 300}",
                     "--context", "Nothing was asked.", q=long)
        self.refused(self.ask, "at most 1500", "has 1600", "Nothing was asked.", q="Keep the flag?", context="y" * 1600)
        self.assertNotIn("ask", self.task(self.ref))
        context = "Budget: 4,120 lines now, 4,000 allowed.\nOption A drops the old reader; B keeps it a week."
        out = self.ask("Drop the old reader now or keep it a week?", choice=["Drop it", "Keep a week"], context=context)
        t = self.task(self.ref)
        self.assertEqual(t["ask"]["context"], context)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            told = self.news_mod().ask_line(s, s.find(self.ref))
        self.assertIn("Drop the old reader now or keep it a week?", told)
        self.assertIn("Context: Budget: 4,120 lines now, 4,000 allowed. / Option A drops the old reader; B keeps it a week.",
                      told)
        from shepherdr_task.ask_outbox import question_of
        sent = question_of(self.ref, t["ask"], "sp1")
        self.assertEqual(sent["payload"]["title"], "Drop the old reader now or keep it a week?")
        self.assertIn("Budget: 4,120 lines now", sent["body"])
        self.assertEqual(out["wait"], t["ask"]["id"])

    def news_mod(self):
        import shepherdr_task.news as news
        return news

    def test_an_ask_is_the_worker_s_own(self):
        self.refused(self.ask, "Say the question", q="  ")
        self.me = {"shepherdr.task": "other#1"}
        self.refused(self.ask, "Ask only for your own task")
        self.me = {"shepherdr.role": "reviewer"}
        self.refused(self.ask, "Ask only for your own task")
        self.refused(self.ask, "a reviewer puts its question in its findings", me={"shepherdr.role": "reviewer", "shepherdr.task": self.store_key()})
        # the person's own shell (no terminal of herdr-core's) asks nothing: only the task's worker asks
        self.refused(self.ask, "from its worker's terminal", me={"no": "labels"})
        self.me = {}
        self.edit(state="ready")
        self.refused(self.ask, "isn't being worked on now (ready)")
        self.assertNotIn("ask", self.task(self.ref))

    def test_an_answer_settles_that_exact_wait_and_tells_its_worker(self):
        wid = self.ask()["wait"]
        self.refused(self.answer, "over or was replaced: nothing sent", wait="0" * 16, text="Rename it.")
        self.refused(self.answer, "not both", wait=wid, text="Rename it.", settled=True)
        self.refused(self.answer, "not both", wait=wid)
        self.me = {"shepherdr.task": self.store_key(), "shepherdr.role": "worker"}
        self.refused(self.answer, "Only \"Sticker book\"'s Assistant answers", wait=wid, text="Rename it.")
        self.me = {"shepherdr.role": "coordinator"}
        self.assertEqual(self.held, [])
        out = self.answer(wid, "Rename <it>.")
        self.assertEqual((out["wait"], out["how"], out["to"]), (wid, "answered", "t1"))
        self.assertEqual(self.held, [("t1", f'<shepherdr-answer task="{self.ref}" wait="{wid}">Rename ‹it›.</shepherdr-answer>', self.store_key())])
        t = self.task(self.ref)
        self.assertEqual((t["ask"]["outcome"]["how"], t["wait"]["answer"]["how"]), ("answered", "answered"))
        self.assertEqual((t["wait"]["up"]["lead"], t["wait"]["up"]["by"]), (wid, "answer"))
        self.assertTrue(t["wait"]["up"]["settled"], "quiet, no deadline: web/shared/attention.ts")
        # one answer per wait: a rerun sends nothing again
        self.refused(self.answer, "answered already: nothing sent again", wait=wid, text="Rename it.")
        self.assertEqual(len(self.held), 1)

    def test_no_agent_running_keeps_the_answer_for_its_next(self):
        wid = self.ask()["wait"]
        self.worker = None
        out = self.answer(wid, settled=True)
        self.assertTrue(out["kept"])
        [(addr, text, task)] = self.held
        self.assertEqual((addr, task), ("t1", self.store_key()))
        self.assertIn('settled="1">Your Assistant settled this without an answer', text)

    def test_an_inferred_wait_settled_sends_nothing(self):
        self.edit(wait={"id": "b" * 16, "gen": 1, "kind": "reply", "why": "Waits for your reply", "mark": "reply:t1:3",
                        "first": 1, "deadline": 2})
        out = self.answer("b" * 16, settled=True)
        self.assertEqual((out["how"], out["sent"]), ("settled", False))
        self.assertEqual(self.held, [])
        self.assertTrue(self.task(self.ref)["wait"]["up"]["settled"])
        # "One wait, one since": failing checks take --settled (its Assistant has it in hand: quiet, never late), never
        # words, which go nowhere; a stopped wait takes a restart
        self.edit(wait={"id": "c" * 16, "gen": 2, "kind": "attention", "why": "Checks failing", "mark": "attention:1",
                        "first": 1, "deadline": 2})
        self.refused(self.answer, "takes shepherdr-task fix", wait="c" * 16, text="Fix the checks.")
        out = self.answer("c" * 16, settled=True)
        self.assertEqual((out["how"], out["sent"]), ("settled", False))
        self.assertTrue(self.task(self.ref)["wait"]["up"]["settled"])
        self.edit(wait={"id": "d" * 16, "gen": 3, "kind": "stopped", "why": "Its agent stopped", "mark": "stopped:1",
                        "first": 1, "deadline": 2})
        self.refused(self.answer, "takes a restart", wait="d" * 16, settled=True)

    def test_a_ready_task_s_failing_checks_wait_is_open_and_settled_by_its_id(self):
        """"One wait, one since" (the live case): a Ready task's failing-checks wait went late and pinged its
        Assistant, while answer --settled said its wait was over. The two agree now: the open wait is settled by its
        id, and then nothing makes it late; another id, or words, are refused and nothing changes."""
        wid = "e" * 16
        self.edit(state="ready", ready_at=1, wait={"id": wid, "gen": 1, "kind": "attention", "why": "Checks failing",
                                                   "mark": "attention:1", "first": 1, "deadline": 2})
        from shepherdr_task import assistant_wait, wait_record
        self.assertEqual(wait_record.open_wait(self.task(self.ref))["id"], wid, "open: what show and late read")
        self.assertTrue(assistant_wait.late(self.task(self.ref), at=10 ** 13), "past its deadline: late, as it pinged")
        self.refused(self.answer, "isn't being worked on now (ready)", wait=wid, text="Fix the checks.")
        self.refused(self.answer, "isn't being worked on now (ready)", wait="0" * 16, settled=True)
        out = self.answer(wid, settled=True)
        self.assertEqual((out["wait"], out["how"], out["sent"]), (wid, "settled", False))
        self.assertEqual(self.held, [])
        w = self.task(self.ref)["wait"]
        self.assertTrue(w["up"]["settled"], "settled: no deadline, never late (web/shared/attention.ts)")
        self.assertNotIn("outcome", w, "still open until its checks pass: the same wait, quiet")
        self.assertFalse(assistant_wait.late(self.task(self.ref), at=10 ** 13), "settled: late and answer agree")
        self.refused(self.answer, "answered already", wait=wid, settled=True)

    def store_key(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return s.key(s.find(self.ref))

    # ---- the record, tick by tick -------------------------------------------------------------------------------

    def typed_task(self):
        t = {"id": 1, "state": "running", "agents": [{"address": "t1", "at": 1}],
             "ask": {"id": "d" * 16, "q": "Rename it?", "at": 100}}
        self.wr.open_typed(t, t["ask"])
        return t

    def test_a_typed_wait_outlives_its_worker_s_own_work(self):
        t = self.typed_task()
        working = {"status": "working"}
        self.assertEqual(self.wr.track(t, working, [], wrote=lambda at: False), (False, None))
        self.assertIsNone(t["wait"].get("outcome"))
        # Herdr's own news is no one writing; someone who writes after the ask (plain chat) moves it on, as before
        self.assertEqual(self.wr.track(t, working, [], wrote=lambda at: at == 100), (True, None))
        self.assertEqual((t["wait"]["outcome"]["how"], t["ask"]["outcome"]["how"]), ("moved-on", "moved-on"))

    def test_a_typed_wait_paused_by_a_prompt_comes_back_under_its_id(self):
        t = self.typed_task()
        self.wr.track(t, {"status": "needs", "needs": "asks"}, [])
        self.assertEqual(t["wait"]["outcome"]["how"], "person")
        self.assertNotIn("outcome", t["ask"], "a prompt of its agent's own only pauses the ask")
        self.wr.track(t, {"status": "needs", "needs": "reply", "why": "Waits for a reply"}, [])
        self.assertEqual((t["wait"]["id"], t["wait"].get("outcome"), t["wait"]["typed"]), ("d" * 16, None, True))

    def test_an_answered_typed_wait_stays_quiet_until_its_worker_moves_on(self):
        t = self.typed_task()
        self.wr.settle_answered(t["wait"], "answered", 200)
        t["ask"]["outcome"] = {"how": "answered", "at": 200}
        resting = {"status": "needs", "needs": "reply", "why": "Waits for a reply"}
        self.assertEqual(self.wr.track(t, resting, []), (False, None), "the same wait, never a new question in between")
        # a background turn before the answer reached it is no moving on
        self.assertEqual(self.wr.track(t, {"status": "working"}, [], wrote=lambda at: False), (False, None))
        self.assertEqual(self.wr.track(t, resting, []), (False, None))
        self.assertEqual(self.wr.track(t, {"status": "working"}, [], wrote=lambda at: at == 200), (True, None))
        self.assertEqual(t["wait"]["outcome"]["how"], "moved-on")

    def test_herdr_s_own_lines_are_no_one_writing_its_answer_is(self):
        from shepherdr_task.agents import someone_wrote
        gh = '<shepherdr-github task="A-1" pr="2">checks passed</shepherdr-github>'
        setting = '<shepherdr-setting name="reactions" value="on" scope="everywhere">Reactions are on.</shepherdr-setting>'
        answer = f'<shepherdr-answer task="A-1" wait="{"d" * 16}">Rename it.</shepherdr-answer>'
        self.assertFalse(someone_wrote(f"{gh}\n\n{setting}", "d" * 16))
        self.assertTrue(someone_wrote(f"{gh}\n\n{answer}", "d" * 16), "a held batch: the answer after GitHub's line")
        self.assertFalse(someone_wrote(answer, "e" * 16), "an older ask's answer is not this one's")
        self.assertTrue(someone_wrote(f"{gh}\n\nRename it, says the person", "e" * 16))

    def test_a_paused_ask_ends_with_its_task_s_working(self):
        t = self.typed_task()
        self.wr.track(t, {"status": "needs", "needs": "stopped", "stopped_by": "you"}, [])
        self.assertNotIn("outcome", t["ask"])
        t["state"] = "ready"
        self.assertEqual(self.wr.track(t, {"status": "ready"}, []), (True, None))
        self.assertEqual(t["ask"]["outcome"]["how"], "gone")

    def test_an_answer_that_landed_before_the_next_pass_ends_its_wait(self):
        t = self.typed_task()
        self.wr.settle_answered(t["wait"], "answered", 200)
        t["ask"]["outcome"] = {"how": "answered", "at": 200}
        # the pass's view still read the ask's question; the answer reached it and it rests again
        resting = {"status": "needs", "needs": "reply", "why": "Rename it?"}
        changed, gone = self.wr.track(t, resting, [], began=lambda: 300, wrote=lambda at: at == 200)
        self.assertEqual((changed, gone), (True, "d" * 16))
        self.assertEqual((t["wait"].get("typed"), t["wait"]["why"], t["wait"]["prev"]["how"]),
                         (None, "Waits for your reply", "moved-on"))

    def test_an_answer_leaves_the_person_s_card_to_them(self):
        t = self.typed_task()
        t["wait"]["up"] = {"at": 150, "what": "Rename it?", "lead": "f" * 16}
        self.wr.settle_answered(t["wait"], "answered", 200)
        self.assertNotIn("settled", t["wait"]["up"], "settled by its card (alert --settled), for all its tasks")
        self.assertEqual(t["wait"]["answer"]["how"], "answered")

    def test_a_terminal_herdr_core_cant_name_is_refused(self):
        wid = self.ask()["wait"]
        import shepherdr_task.base as base
        caller = self.real_caller  # the real one, with herdr-core's look-up faked
        with self.mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t9"}), self.mock.patch.object(base, "hc_json", lambda *a: None):
            with self.assertRaises(self.Fail) as e:
                caller()
            self.assertIn("nothing was done", str(e.exception))
        with self.mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t9"}), \
                self.mock.patch.object(base, "hc_json", lambda *a: {"labels": {"shepherdr.task": "x#1"}}):
            self.assertEqual(caller(), {"shepherdr.task": "x#1"}, "one look-up gives the labels")
        with self.mock.patch.dict(os.environ, {"HC_TERMINAL_ID": ""}):
            self.assertEqual(caller(), {}, "the person's own shell")
        self.assertEqual(self.held, [])

    def test_a_plain_reply_between_two_passes_ends_the_ask(self):
        t = self.typed_task()
        resting = {"status": "needs", "needs": "reply", "why": "Waits for a reply"}
        changed, gone = self.wr.track(t, resting, [], began=lambda: 300, wrote=lambda at: at == 100)
        self.assertEqual((changed, gone), (True, "d" * 16), "its queued news goes unsaid")
        self.assertEqual(t["ask"]["outcome"]["how"], "moved-on")
        self.assertEqual((t["wait"].get("typed"), t["wait"]["mark"], t["wait"]["prev"]["id"]), (None, "reply:300", "d" * 16))

    def test_a_typed_wait_keeps_its_id_and_deadline_across_a_stop_and_another_wait(self):
        t = self.typed_task()
        first, deadline = t["wait"]["first"], t["wait"]["deadline"]
        resting = {"status": "needs", "needs": "reply", "why": "Waits for a reply"}
        self.wr.track(t, {"status": "needs", "needs": "stopped", "stopped_by": "you"}, [])
        self.assertNotIn("outcome", t["ask"])
        self.wr.track(t, resting, [])
        self.assertEqual((t["wait"]["id"], t["wait"].get("outcome"), t["wait"]["deadline"]), ("d" * 16, None, deadline))
        t["attention"], t["attention_at"] = {"why": "Checks failing"}, 500
        self.wr.track(t, {"status": "needs", "needs": "attention", "why": "Checks failing"}, [])
        self.assertEqual(t["wait"]["kind"], "attention")
        self.wr.track(t, resting, [])
        self.assertEqual((t["wait"]["id"], t["wait"]["typed"], t["wait"]["first"], t["wait"]["deadline"]),
                         ("d" * 16, True, first, deadline))

    def test_an_ask_paused_under_another_wait_ends_when_the_task_leaves_working(self):
        t = self.typed_task()
        t["attention"], t["attention_at"] = {"why": "Checks failing"}, 500
        self.wr.track(t, {"status": "needs", "needs": "attention", "why": "Checks failing"}, [])
        self.assertEqual((t["wait"]["kind"], t["ask"].get("outcome")), ("attention", None))
        t["state"] = "done"
        self.wr.track(t, {"status": "done"}, [])
        self.assertEqual((t["wait"]["outcome"]["how"], t["ask"]["outcome"]["how"]), ("gone", "gone"))

    def test_a_paused_ask_comes_back_while_its_worker_works_on(self):
        t = self.typed_task()
        first, deadline = t["wait"]["first"], t["wait"]["deadline"]
        self.wr.track(t, {"status": "needs", "needs": "asks", "why": "Allow Bash?"}, [])
        self.assertEqual(t["wait"]["outcome"]["how"], "person")
        # the person allowed it, the worker works on: the ask's wait is back, so the Assistant can still answer it
        self.assertEqual(self.wr.track(t, {"status": "working"}, [], wrote=lambda at: False), (True, None))
        self.assertEqual((t["wait"]["id"], t["wait"].get("outcome"), t["wait"]["first"], t["wait"]["deadline"]),
                         ("d" * 16, None, first, deadline))
        # after another wait in between, too
        t["wait"]["outcome"] = {"how": "person", "at": 400}
        t["wait"] = {"id": "e" * 16, "gen": 5, "kind": "attention", "mark": "attention:500", "outcome": {"how": "moved-on", "at": 600}}
        self.wr.track(t, {"status": "working"}, [], wrote=lambda at: False)
        self.assertEqual((t["wait"]["id"], t["wait"]["typed"], t["wait"]["deadline"], t["wait"]["prev"]["id"]), ("d" * 16, True, deadline, "e" * 16))
        # someone who wrote after the ask ended it instead
        t["wait"]["outcome"] = {"how": "person", "at": 700}
        self.wr.track(t, {"status": "working"}, [], wrote=lambda at: True)
        self.assertEqual(t["ask"]["outcome"]["how"], "moved-on")

    def test_words_written_while_another_wait_hides_the_ask_never_end_it(self):
        # feedback 5e26511521: the Assistant's message about a conflict was no answer to the question under it
        t = self.typed_task()
        t["attention"], t["attention_at"] = "It conflicts with the base branch.", 500
        attention = {"status": "needs", "needs": "attention", "why": "It conflicts with the base branch."}
        self.wr.track(t, attention, [])
        self.assertEqual((t["wait"]["kind"], t["ask"].get("outcome"), bool(t["ask"]["hidden"])), ("attention", None, True))
        message = lambda at: 600 > at  # written at 600, after the ask (100), while the conflict was shown
        self.wr.track(t, {"status": "working"}, [], wrote=message)
        self.assertEqual((t["wait"]["outcome"]["how"], t["ask"].get("outcome")), ("moved-on", None))
        self.wr.track(t, {"status": "working"}, [], wrote=message)
        self.assertEqual((t["wait"]["id"], t["wait"].get("outcome"), t["ask"].get("outcome"), "hidden" in t["ask"]),
                         ("d" * 16, None, None, False))
        self.assertGreater(t["ask"]["since"], 600)
        self.assertEqual(self.wr.track(t, {"status": "needs", "needs": "reply", "why": "Main merged; waiting on Assistant"}, [],
                                       wrote=message), (False, None), "the ask's own wait, not a new words wait")
        # resting on the reply view before the conflict's wait was over: the ask's wait back at once, too
        t2 = self.typed_task()
        t2["attention"], t2["attention_at"] = "It conflicts with the base branch.", 500
        self.wr.track(t2, attention, [])
        t2.pop("attention")
        self.wr.track(t2, {"status": "needs", "needs": "reply", "why": "Main merged"}, [], wrote=message)
        self.assertEqual((t2["wait"]["id"], t2["wait"].get("outcome"), t2["ask"].get("outcome")), ("d" * 16, None, None))
        # once shown, a message ends it as before
        self.wr.track(t, {"status": "working"}, [], wrote=lambda at: True)
        self.assertEqual(t["ask"]["outcome"]["how"], "moved-on")

    def test_an_ask_another_wait_hides_is_answered_by_its_id(self):
        wid = self.ask(choice=["Herdr's merges only", "Keep a tick dequeue"])["wait"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["attention"], t["attention_at"] = "It conflicts with the base branch.", 500
            self.wr.track(t, {"status": "needs", "needs": "attention", "why": "It conflicts with the base branch."}, [])
            s.dirty = True
        conflict = self.task(self.ref)["wait"]["id"]
        self.me = {"shepherdr.role": "coordinator"}
        self.refused(self.answer, "doesn't wait on a reply but on attention", wait=conflict, text="Merge main.")
        out = self.answer(wid, "Herdr's merges only.")
        self.assertEqual((out["wait"], out["how"], out["to"]), (wid, "answered", "t1"))
        self.assertEqual(self.held, [("t1", f'<shepherdr-answer task="{self.ref}" wait="{wid}">Herdr\'s merges only.</shepherdr-answer>',
                                      self.store_key())])
        t = self.task(self.ref)
        self.assertEqual((t["ask"]["outcome"]["how"], t["wait"]["id"], t["wait"].get("outcome"), t["wait"].get("answer")),
                         ("answered", conflict, None, None), "the conflict's wait is left as it is")
        self.refused(self.answer, "over or was replaced: nothing sent", wait=wid, text="Again.")
        self.assertEqual(len(self.held), 1)

    def test_a_crash_keeps_its_ask_answerable(self):
        """Its agent crashed or hit a usage limit (stopped_by error, limit), its CLI still open: the ask's answer is kept
        for the agent the person starts next, never sent to the stopped one, the crash's wait left as it is. The person's
        Stop is still no time to answer."""
        for by in ("error", "limit"):
            with self.subTest(by):
                with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
                    s.find(self.ref).pop("stopped_by", None)
                    s.dirty = True
                self.me = {}
                wid = self.ask()["wait"]
                self.me = {"shepherdr.role": "coordinator"}
                with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
                    t = s.find(self.ref)
                    self.wr.track(t, {"status": "needs", "needs": "stopped", "why": "Its agent crashed."}, [])
                    t["stopped_by"] = "you"
                    s.dirty = True
                self.refused(self.answer, "isn't being worked on now (stopped)", wait=wid, text="Herdr's merges only.")
                with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
                    s.find(self.ref)["stopped_by"] = by
                    s.dirty = True
                self.refused(self.answer, "isn't being worked on now (stopped)", wait=self.task(self.ref)["wait"]["id"], text="Go on.")
                self.worker = "t1"  # its CLI still open
                out = self.answer(wid, "Herdr's merges only.")
                self.assertEqual((out["wait"], out["how"], out.get("kept")), (wid, "answered", True), "never sent")
                t = self.task(self.ref)
                self.assertEqual((t["ask"]["outcome"]["how"], t["wait"]["kind"], t["stopped_by"]), ("answered", "stopped", by))
                addr, text, task = self.held[-1]
                self.assertIn(f'wait="{wid}">Herdr\'s merges only.', text)
                self.assertEqual(addr, f"task:{task}", "kept for the agent the person starts, not its stopped one")

    def test_ready_ends_a_hidden_ask(self):
        """Ready with the ask hidden under failing checks (a fix withdrawn, as finalize does for ready): over at once, so
        back at work its old id is never answerable again."""
        from cmdspace import commands
        from unittest import mock
        wid = self.ask()["wait"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            t["attention"], t["back"] = "A check fails.", {"auto": False}
            self.wr.track(t, {"status": "needs", "needs": "attention", "why": "A check fails."}, [])
            self.assertTrue(t["ask"].get("hidden"))
            with mock.patch.object(commands, "live_agents", lambda key: []):
                commands.withdraw_fix(s, t)
            self.assertEqual((t["state"], t["ask"]["outcome"]["how"]), ("ready", "gone"))
            t["state"] = "running"  # a new worker turn takes it back to work before a tick
            s.dirty = True
        self.me = {"shepherdr.role": "coordinator"}
        self.refused(self.answer, "over or was replaced: nothing sent", wait=wid, text="Keep it.")
        self.assertEqual(self.held, [])
        src = __import__("cmdspace").source()
        self.assertRegex(src, r't\["state"\], t\["ready_at"\] = "ready", now\(\)\n.*\n\s+leave_working\(t, t\["ready_at"\]\)',
                         "ready's finalize ends it the same way")

    def test_a_hidden_ask_takes_a_follow_up_too(self):
        """A review decision (review_decide) hidden by a conflict: its advertised --follow-up is recorded by its id."""
        wid = self.ask()["wait"]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.ref)
            self.wr.track(t, {"status": "needs", "needs": "attention", "why": "It conflicts with the base branch."}, [])
            s.dirty = True
        self.me = {"shepherdr.role": "coordinator"}
        import shepherdr_task.review_decide as review_decide
        from unittest import mock
        with mock.patch.object(review_decide, "follow_up", lambda s, t, issue, words, by: f"moved to {issue} by {by}"):
            out = self.run_cmd(self.asks.cmd_answer, id=self.ref, wait=wid, text="", settled=False, follow_up="#548")
        self.assertEqual((out["wait"], out["how"]), (wid, "answered"))
        self.assertIn("moved to #548 by assistant", self.held[-1][1])
        self.assertEqual(self.task(self.ref)["wait"]["kind"], "attention", "the conflict's wait is left as it is")

    def test_an_answered_wait_never_comes_back_for_the_same_words(self):
        t = {"id": 1, "state": "running", "agents": [{"address": "t1", "at": 1}]}
        resting = {"status": "needs", "needs": "reply", "why": "Rename it?"}
        self.wr.track(t, resting, [], began=lambda: 300)
        old = t["wait"]["id"]
        self.wr.settle_answered(t["wait"], "answered", 400)
        self.wr.track(t, {"status": "working"}, [])
        self.assertEqual(t["wait"]["outcome"]["how"], "moved-on")
        self.wr.track(t, resting, [], began=lambda: 300)
        self.assertNotEqual(t["wait"]["id"], old, "a new question: a new wait, its own deadline, answerable")
        self.assertIsNone(self.wr.answered(t["wait"]))

    def test_claude_s_paste_wrapper_is_no_one_writing(self):
        from shepherdr_task.agents import someone_wrote
        gh = '<shepherdr-github task="A-1">Checks passed</shepherdr-github>'
        self.assertFalse(someone_wrote(f'\n\n<pasted_content id="6418">\n{gh}\n</pasted_content>', "d" * 16))
        self.assertTrue(someone_wrote('<pasted_content id="1">\nRename it.\n</pasted_content>', "d" * 16))

    def test_an_answer_only_from_the_assistant_while_the_task_works(self):
        wid = self.ask()["wait"]
        for me in ({"shepherdr.task": "other#1"}, {"shepherdr.role": "helper"}, {"shepherdr.role": "reviewer"}):
            self.me = me
            self.refused(self.answer, "Only \"Sticker book\"'s Assistant answers", wait=wid, text="Rename it.")
        self.me = {"shepherdr.role": "helper", "shepherdr.task": self.store_key()}
        self.refused(self.ask, "a helper tells its worker")
        self.me = {}
        self.edit(stopped_by="you")
        self.refused(self.answer, "isn't being worked on now (stopped)", wait=wid, text="Rename it.")
        self.assertEqual(self.held, [])

    def test_ask_and_answer_never_go_to_another_machine(self):
        import shepherdr_task.cli as cli
        for verb in ("ask", "answer"):
            for lead in (["--on", "mini"], ["--detach", "--on", "mini"], ["--on", "mini", "--detach"], ["--detach"]):
                with self.mock.patch.object(sys, "argv", ["shepherdr-task", *lead, verb, "A-1", "x"]):
                    self.assertEqual(cli.main(), 1, lead)
        self.assertEqual(self.held, [])

    def test_a_held_answer_waits_while_the_person_has_the_task_stopped(self):
        key = self.store_key()
        line = {"text": f'<shepherdr-answer task="{key}" wait="{"a" * 16}">Rename it.</shepherdr-answer>', "task": key, "how": "news"}
        self.assertFalse(self.asks.held_back(line))
        self.edit(stopped_by="you")
        self.assertTrue(self.asks.held_back(line), "kept until they carry it on")
        self.assertFalse(self.asks.held_back({**line, "text": "<shepherdr-news>x</shepherdr-news>"}), "other held lines as today")
        self.edit(stopped_by=None)
        self.assertFalse(self.asks.held_back(line))

    def test_news_is_never_pasted_onto_a_card_its_hook_holds(self):
        import shepherdr_task.news as news
        k = {"address": "t1", "status": {"state": "idle"}, "labels": {}}
        sent = []
        with self.mock.patch.object(news, "hc_json", lambda *a: k), \
                self.mock.patch.object(news, "front", lambda k: "agent"), \
                self.mock.patch.object(news, "asking", lambda k: True), \
                self.mock.patch.object(news.subprocess, "run", lambda *a, **kw: sent.append(a)):
            self.assertFalse(news.news_send("t1", "<shepherdr-answer>x</shepherdr-answer>", check=False))
        self.assertEqual(sent, [])

    def test_someone_writing_is_not_herdr_s_own_news(self):
        import shepherdr_task.agents as agents
        lines = [{"type": "user", "timestamp": "1970-01-01T00:00:00.200Z", "message": {"role": "user", "content": x}}
                 for x in ('<shepherdr-github task="A-1" pr="2">checks passed</shepherdr-github>',)]
        with self.mock.patch.object(agents, "log_tail", lambda path, n: lines), \
                self.mock.patch.object(agents, "agent_log", lambda t, a=None: "x"):
            self.assertFalse(agents.written_since({}, 100))
            lines.append({"type": "user", "timestamp": "1970-01-01T00:00:00.300Z",
                          "message": {"role": "user", "content": "Rename it, the Assistant says"}})
            self.assertTrue(agents.written_since({}, 100))
            self.assertFalse(agents.written_since({}, 300))


# ---- dmalis/shepherdr#599: a task-list save is confirmed on disk before anyone hears it was saved ------------------

class ConfirmedSaves(unittest.TestCase):
    """dmalis/shepherdr#599 ("Confirm local task-list saves"): Store.save() writes through a synced temp file, a rename
    and synced folders, and only then returns its receipt (the list's revision and the write's operation id). A failure
    before the rename is Not saved (the list as it was), after it Save not confirmed (the new list in place); either ends
    the open, which never saves again. Scheduled's real list on disk; durable.step's hook fails or stops a save at one
    step, and every test checks that its fault was reached."""
    run_cmd, add, task = Scheduled.run_cmd, Scheduled.add, Scheduled.task
    hold_list, kept_files, working, keep = DoubleStart.hold_list, DoubleStart.kept_files, DoubleStart.working, DoubleStart.keep

    def setUp(self):
        Scheduled.setUp(self)
        import shepherdr_task.durable as durable
        self.durable = durable
        self.fresh_process()
        self.addCleanup(self.fresh_process)
        self.loc = self.store_mod.locate(self.folder)
        # the folders here were all made a moment ago: count on their stamps as if they were older (later())
        self.later()

    def later(self, ns=10**15):
        """durable's clock ns ahead of the real one, so stamps from now on count as older than its recent window."""
        import types
        from unittest import mock
        p = mock.patch.object(self.durable, "time", types.SimpleNamespace(time_ns=lambda: time.time_ns() + ns))
        p.start()
        self.addCleanup(p.stop)

    def fresh_process(self):
        """What a new shepherdr-task knows: no folder or list confirmed by it yet, none made."""
        for kept in (self.durable._confirmed, self.durable._files, self.durable.receipts):
            kept.clear()

    def steps(self, fail=None, where=None, err=None, then=None):
        """Every step of every save, in order, as (step, path), in the list it returns; fail: the step that raises
        OSError(err, EIO by default), only at that path when where is given; then: run there instead (a crash)."""
        import contextlib
        import errno
        from unittest import mock
        seen = []

        def step(name, path):
            seen.append((name, path))
            if name == fail and (where is None or path == where):
                if then:
                    return then()
                raise OSError(err or errno.EIO, os.strerror(err or errno.EIO), path)

        @contextlib.contextmanager
        def hooked():
            with mock.patch.object(self.durable, "step", step):
                yield seen
        return hooked()

    def path(self):
        return self.store_mod.Store(self.loc).path

    def walk(self, store=None):
        """The folders a save in the store confirms, the list's own first."""
        return self.durable.chain(store or self.store_mod.STORE, self.store_mod.Store(self.loc).top())

    def raw(self, path=None):
        with open(path or self.path(), "rb") as f:
            return f.read()

    def data(self):
        return json.loads(self.raw())

    def write_raw(self, d, path=None):
        """The list as an older shepherdr-task (or anything else) writes it."""
        with open(path or self.path(), "w") as f:
            f.write(d if isinstance(d, str) else json.dumps(d))

    def temps(self):
        return [n for n in os.listdir(self.store_mod.STORE) if n.endswith(".tmp")]

    def change(self, title):
        with self.store_mod.Store(self.loc) as s:
            s.find(1)["title"] = title
            s.dirty = True
        return s

    def test_a_first_save_is_on_disk_before_it_is_confirmed(self):
        store = self.store_mod.STORE
        self.assertFalse(os.path.exists(store), "a first save, with no list or store folder before it")
        with self.steps() as seen:
            with self.store_mod.Store(self.loc) as s:
                s.new("First")
        rev, op = s.receipt
        self.assertEqual((rev, self.data()["revision"], self.data()["operation_id"]), (1, 1, op))
        names = [n for n, _ in seen]
        # synced before it is renamed over the list, the folders synced after: the list's own (made now) and each one above, up to a folder there before (here the run's own, SHEPHERDR_TASK_SYNC_TOP)
        self.assertEqual(names[:3], ["temp-write", "file-sync", "replace"])
        self.assertEqual([p for n, p in seen if n == "dir-sync"], self.walk())
        self.assertGreater(len(self.walk()), 2)
        self.assertGreater(names.index("dir-sync"), names.index("replace"))
        # the next save: the next revision and a new id; the folder above was confirmed already, the list's own again
        with self.steps() as seen:
            with self.store_mod.Store(self.loc) as s:
                s.find(1)["title"] = "Renamed"
                got = s.save()  # its receipt, once confirmed
        self.assertEqual(got[0], 2)
        self.assertNotEqual(got[1], op)
        self.assertEqual(s.receipt, got, "kept by the open, and its unchanged exit made none")
        self.assertEqual((self.data()["revision"], self.data()["operation_id"]), got)
        self.assertEqual([p for n, p in seen if n == "dir-sync"], [store])
        # an unchanged open: no receipt and no write; a new process confirms the list as it is (it counts on it)
        before = self.raw()
        self.fresh_process()
        with self.steps() as seen:
            with self.store_mod.Store(self.loc) as s:
                self.assertIsNone(s.save())
        self.assertIsNone(s.receipt)
        self.assertEqual(self.raw(), before)
        self.assertEqual([n for n, _ in seen if n != "dir-open"], ["file-confirm"] + ["dir-sync"] * len(self.walk()))
        # a read never saves or confirms anything
        with self.steps() as seen:
            with self.store_mod.Store(self.loc, write=False) as s:
                self.assertIsNone(s.save())
            with self.store_mod.Store(self.loc, write="try"):
                pass
        self.assertEqual(seen, [])
        # what a fresh open reads
        self.assertEqual(self.task(1)["title"], "Renamed")

    def test_a_plain_folders_list_is_confirmed_the_same_way(self):
        plain = os.path.join(self.tmp, "notes")
        os.makedirs(plain)
        loc = self.store_mod.locate(plain)
        self.assertEqual(loc["kind"], "folder")
        with self.steps() as seen:
            with self.store_mod.Store(loc) as s:
                s.new("A note")
        self.assertEqual(s.receipt[0], 1)
        self.assertIn(("dir-sync", self.store_mod.STORE), seen)
        self.assertEqual(json.loads(self.raw(s.path))["revision"], 1)

    def test_a_failure_before_the_rename_leaves_the_list_as_it_was(self):
        self.add("Keep me")
        for name in ("temp-write", "file-sync", "replace"):
            with self.subTest(step=name):
                before = self.raw()
                with self.steps(fail=name) as seen, self.assertRaises(self.durable.NotSaved) as e:
                    self.change("Lost")
                self.assertEqual(seen[-1][0], name, "the fault was reached")
                self.assertEqual(self.raw(), before)
                self.assertEqual(self.temps(), [], "no temp file left")
                self.assertEqual(self.task(1)["title"], "Keep me")
                self.assertTrue(str(e.exception).startswith("Not saved: the task list for app couldn't be written"), e.exception)
                self.assertIn("still stands", str(e.exception), "what it did outside the list is said apart")
                self.assertEqual(e.exception.details(), {"saved": False})

    def test_a_failure_after_the_rename_is_said_as_not_confirmed(self):
        self.add("Shown")
        store = self.store_mod.STORE
        for name, where in (("dir-open", store), ("dir-sync", store), ("dir-sync", os.path.dirname(store))):
            with self.subTest(step=name, where=where):
                self.fresh_process()
                old = self.data()["revision"]
                with self.steps(fail=name, where=where) as seen, self.assertRaises(self.durable.NotConfirmed) as e:
                    self.change(f"Shown {name}")
                self.assertEqual(seen[-1], (name, where), "the fault was reached")
                ex = e.exception
                self.assertEqual(ex.revision, old + 1)
                # the new list is the one readers see, with the revision and operation it was said with
                self.assertEqual((self.data()["revision"], self.data()["operation_id"]), (old + 1, ex.operation_id))
                self.assertEqual(self.task(1)["title"], f"Shown {name}")
                self.assertTrue(str(ex).startswith("Save not confirmed: the task list for app was written"), ex)
                self.assertIn(f"Revision {old + 1}, operation {ex.operation_id}.", str(ex))
                self.assertEqual(ex.details(), {"saved": None, "revision": old + 1, "operation_id": ex.operation_id})

    def test_an_open_whose_save_failed_never_saves_again(self):
        """No retry of its own: the fault gone, the same open still refuses, its exit writes nothing, and a caller that
        swallows the error with `except Exception` or `except Fail` doesn't stop it."""
        self.add("Once")
        before = self.raw()
        with self.assertRaises(self.durable.NotSaved):
            with self.store_mod.Store(self.loc) as s:
                s.find(1)["title"] = "Twice"
                with self.steps(fail="replace"), self.assertRaises(self.durable.NotSaved) as first:
                    try:
                        s.save()
                    except (Exception, self.Fail):  # a handler on the way: never this one's
                        self.fail("a save's failure was caught as an ordinary error")
                with self.steps() as seen:
                    with self.assertRaises(self.durable.NotSaved) as again:
                        s.save()
                    with self.assertRaises(self.durable.NotSaved):
                        with s.released():
                            pass
                self.assertIs(again.exception, first.exception)
                self.assertEqual(seen, [])
        self.assertEqual(self.raw(), before)

    def test_a_folder_on_the_way_that_cant_be_opened_is_never_passed(self):
        import errno
        self.add("Above")
        for where in (os.path.dirname(self.store_mod.STORE), self.store_mod.STORE):
            with self.subTest(where=where):
                self.fresh_process()
                with self.steps(fail="dir-open", where=where, err=errno.EACCES) as seen, \
                        self.assertRaises(self.durable.NotConfirmed):
                    self.change(f"Not confirmed {where}")
                self.assertEqual(seen[-1], ("dir-open", where), "the fault was reached")

    def test_folders_a_crashed_first_save_made_are_confirmed_by_the_next_save(self):
        """A first save in a store not there yet (new/nested/lists) whose process ended before the rename: it made those
        folders and never confirmed them. The next process, finding them there, confirms each one and the folder
        holding them, up to one that was there before (the run's own folder here; the home folder for a list in it)."""
        from unittest import mock
        top = os.path.join(self.tmp, "new")
        store = os.path.join(top, "nested", "lists")
        with mock.patch.object(self.store_mod, "STORE", store):
            pid = os.fork()
            if pid == 0:
                try:
                    with self.steps(fail="replace", then=lambda: os._exit(9)):
                        with self.store_mod.Store(self.loc) as s:
                            s.new("Crashed")
                finally:
                    os._exit(1)
            _, status = os.waitpid(pid, 0)
            self.assertEqual(os.waitstatus_to_exitcode(status), 9, "the holder died at the rename")
            self.assertTrue(os.path.isdir(store))
            self.fresh_process()
            with self.steps() as seen:
                with self.store_mod.Store(self.loc) as s:
                    s.new("Saved")
        synced = [p for n, p in seen if n == "dir-sync"]
        run = os.path.abspath(os.environ["SHEPHERDR_TASK_SYNC_TOP"])
        for d in (store, os.path.dirname(store), top, self.tmp, os.path.dirname(self.tmp), run):
            self.assertIn(os.path.abspath(d), synced)
        self.assertEqual(synced[-1], run, "up to the run's folder, never the guarded one above it")
        self.assertEqual(s.receipt[0], 1)

    def test_a_store_made_again_has_the_folder_holding_it_confirmed_again(self):
        """This process confirmed the store and the folders above; another removes the store and makes it again (a
        backup, a cleanup). The next save confirms the folder holding it again: its entry for the store changed."""
        import shutil
        self.add("Before")
        store = self.store_mod.STORE
        shutil.move(store, store + "-backup")
        shutil.copytree(store + "-backup", store)
        with self.steps() as seen:
            self.change("After")
        synced = [p for n, p in seen if n == "dir-sync"]
        self.assertEqual(synced[:2], [store, os.path.dirname(store)])
        self.assertEqual(self.task(1)["title"], "After")

    def test_a_store_renamed_away_and_back_has_the_folder_holding_it_confirmed_again(self):
        """Another process renames the store away, syncs its parent, and renames it back: the same folder and list
        (their inodes as they were), but a new entry for it in its parent. A save, and an open that changes nothing,
        confirm that parent again before counting on the list."""
        store, above = self.store_mod.STORE, os.path.dirname(self.store_mod.STORE)
        self.add("Before")
        self.change("Confirmed")
        for case in ("a save", "an unchanged open"):
            with self.subTest(case):
                time.sleep(0.05)  # past the coarsest clock tick of this file system, so the stamps move
                os.rename(store, store + "-aside")
                fd = os.open(above, os.O_RDONLY)
                os.fsync(fd)
                os.close(fd)
                os.rename(store + "-aside", store)
                with self.steps() as seen:
                    if case == "a save":
                        s = self.change("After the move")
                        self.assertEqual(s.receipt[0], self.data()["revision"])
                    else:
                        with self.store_mod.Store(self.loc):
                            pass
                synced = [p for n, p in seen if n == "dir-sync"]
                self.assertEqual(synced[:2], [store, above])
                self.assertNotIn("file-confirm", [n for n, _ in seen], "the list itself is the one it confirmed")

    def test_a_linked_store_has_the_folders_of_both_paths_confirmed(self):
        """The store reached through a link (Shepherdr's folders moved to another disk leave tasks a link,
        test_layout.py's test_another_disk). The folder holding the link and the ones holding the real folder are all
        confirmed; the real folder renamed away and back has its parent confirmed again, by a save and by an open
        that changes nothing."""
        from unittest import mock
        real = os.path.join(self.tmp, "other-disk", "tasks")
        link = os.path.join(self.tmp, "herdr", "tasks")
        os.makedirs(real)
        os.makedirs(os.path.dirname(link))
        os.symlink(real, link)
        with mock.patch.object(self.store_mod, "STORE", link):
            with self.steps() as seen:
                self.add("Linked")
            synced = [p for n, p in seen if n == "dir-sync"]
            for d in (link, os.path.dirname(link), os.path.dirname(real), self.tmp):
                self.assertIn(d, synced)
            self.assertNotIn(real, synced, "the real folder itself: synced once, through the link")
            self.assertEqual(self.path().startswith(link + os.sep), True)
            for case in ("a save", "an unchanged open"):
                with self.subTest(case):
                    time.sleep(0.05)  # past the coarsest clock tick of this file system, so the stamps move
                    os.rename(real, real + "-aside")
                    fd = os.open(os.path.dirname(real), os.O_RDONLY)
                    os.fsync(fd)
                    os.close(fd)
                    os.rename(real + "-aside", real)
                    with self.steps() as seen:
                        if case == "a save":
                            self.change("After the move")
                        else:
                            with self.store_mod.Store(self.loc):
                                pass
                    self.assertIn(os.path.dirname(real), [p for n, p in seen if n == "dir-sync"])
            self.assertEqual(self.task(1)["title"], "After the move")

    def test_a_folder_changed_a_moment_ago_is_never_counted_on(self):
        """A stamp from the last moments may not show a change made in the same clock tick: such a folder is synced
        on every save until its stamps are older than durable.RECENT_NS."""
        from unittest import mock
        self.add("Before")
        with mock.patch.object(self.durable, "time", time):  # the real clock: every folder here was just made
            self.fresh_process()
            self.change("Now")
            with self.steps() as seen:
                self.change("Again")
            cut = time.time_ns() - self.durable.RECENT_NS
            recent = [p for p in self.walk() if max(os.stat(p).st_mtime_ns, os.stat(p).st_ctime_ns) >= cut]
        synced = [p for n, p in seen if n == "dir-sync"]
        self.assertEqual(synced, recent)
        self.assertEqual(synced[:2], [self.store_mod.STORE, os.path.dirname(self.store_mod.STORE)], "made just now")
        # once they are older, only the list's own folder (it holds the new list)
        self.change("Older")
        with self.steps() as seen:
            self.change("Counted on")
        self.assertEqual([p for n, p in seen if n == "dir-sync"], [self.store_mod.STORE])

    def test_with_no_folder_known_to_be_there_it_confirms_up_to_its_file_systems_root(self):
        """A store set outside the home and temp folders (SHEPHERDR_HOME elsewhere): every folder up to the root of its
        file system (a mount point), none past it."""
        store = self.store_mod.STORE
        os.makedirs(store, exist_ok=True)
        walk = self.durable.chain(store, None)
        self.assertEqual(walk[0], os.path.abspath(store))
        self.assertTrue(os.path.ismount(walk[-1]), walk[-1])
        for a, b in zip(walk, walk[1:]):
            self.assertEqual(os.path.dirname(a), b)
        self.assertEqual(self.store_mod.Store(self.loc).top(), os.environ["SHEPHERDR_TASK_SYNC_TOP"])

    def test_a_folder_whose_sync_failed_is_synced_again_on_the_retry(self):
        self.add("Retry")
        above = os.path.dirname(self.store_mod.STORE)
        self.fresh_process()
        with self.steps(fail="dir-sync", where=above), self.assertRaises(self.durable.NotConfirmed):
            self.change("Uncertain")
        with self.steps() as seen:
            s = self.change("Retried")
        self.assertEqual([p for n, p in seen if n == "dir-sync"], self.walk())
        self.assertEqual(s.receipt[0], self.data()["revision"])

    def test_revisions_count_on_from_what_is_on_disk(self):
        self.add("Counted")
        rev, op = self.data()["revision"], self.data()["operation_id"]
        # an older shepherdr-task changes the list and keeps what it doesn't know as it was: the same revision and id
        d = self.data()
        d["tasks"][0]["title"] = "Older writer"
        self.write_raw(d)
        with self.store_mod.Store(self.loc) as s:
            self.assertEqual(s.find(1)["title"], "Older writer", "its change is read")
            s.find(1)["note"] = "kept"
        self.assertEqual(s.receipt[0], rev + 1)
        self.assertNotEqual(s.receipt[1], op)
        self.assertEqual((self.task(1)["title"], self.task(1)["note"]), ("Older writer", "kept"))
        # a list from before (no revision), or one whose revision isn't a count, starts at 1
        for bad in (None, "7", -3, True, 2.5):
            with self.subTest(revision=bad):
                d = self.data()
                d.pop("operation_id", None)
                if bad is None:
                    d.pop("revision", None)
                else:
                    d["revision"] = bad
                d["tasks"][0]["title"] = f"Unversioned {bad}"
                self.write_raw(d)
                self.assertEqual(self.run_cmd(self.commands.cmd_show, id="1")["title"], f"Unversioned {bad}")
                self.assertEqual(self.change(f"From {bad}").receipt[0], 1)
                self.assertEqual(self.data()["revision"], 1)

    def test_two_plain_folders_that_name_one_list_keep_their_own(self):
        """Two folders whose names make the same list name: the second to open found the name free before the first's
        list was there. It never takes the first's list over: it finds its own name again under the lock."""
        a, b = os.path.join(self.tmp, "one two"), os.path.join(self.tmp, "one-two")
        for p in (a, b):
            os.makedirs(p)
        first = self.store_mod.Store(self.store_mod.locate(a))  # its list's name found now, nothing there yet
        named = first.path
        with self.store_mod.Store(self.store_mod.locate(b)) as s:
            s.new("B's task")
        self.assertEqual(s.path, named, "the same name: b's list took it first")
        with first as s:
            s.new("A's task")
        self.assertNotEqual(first.path, named)
        theirs, mine = self.store_mod.read_list(named), self.store_mod.read_list(first.path)
        self.assertEqual((theirs["folder"], [t["title"] for t in theirs["tasks"]]), (b, ["B's task"]))
        self.assertEqual((mine["folder"], [t["title"] for t in mine["tasks"]]), (a, ["A's task"]))

    def test_another_repo_moved_into_a_lists_folder_never_takes_that_list(self):
        """Repo A's list is kept by its folder's path. A moved aside and another repo (its own shepherdr.id) put in its
        place: the list is A's still, so the new repo's change is refused, and A's list stays byte for byte."""
        self.add("A's task")
        path = self.path()
        mine = self.data()["project_id"]
        before = self.raw(path)
        os.rename(self.folder, self.folder + "-aside")
        os.makedirs(self.folder)
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder], check=True)
        subprocess.run(["git", "-C", self.folder, "config", "--local", "shepherdr.id", "another-repo"], check=True)
        with self.assertRaises(self.Fail) as e:
            with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
                s.new("B's task")
        self.assertIn("is another repo's", str(e.exception))
        self.assertEqual(self.raw(path), before)
        self.assertEqual(json.loads(before)["project_id"], mine)
        # a repo with no id of its own (a fresh one put there, or the same project cloned again): refused the same way,
        # the refusal naming the one command that makes it that list's repo
        subprocess.run(["git", "-C", self.folder, "config", "--local", "--unset", "shepherdr.id"], check=True)
        with self.assertRaises(self.Fail) as e:
            with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
                s.new("B's task")
        self.assertIn(f"config --local shepherdr.id {mine}", str(e.exception))
        self.assertEqual(self.raw(path), before)
        subprocess.run(["git", "-C", self.folder, "config", "--local", "shepherdr.id", mine], check=True)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.new("Same project")
        self.assertEqual(json.loads(self.raw(path))["tasks"][-1]["title"], "Same project")
        # a list from before ids (none recorded) keeps its folder's repo, as before
        d = json.loads(self.raw(path))
        d.pop("project_id")
        self.write_raw(d, path)
        subprocess.run(["git", "-C", self.folder, "config", "--local", "shepherdr.id", "another-repo"], check=True)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.new("Older list")
        self.assertEqual(json.loads(self.raw(path))["tasks"][-1]["title"], "Older list")

    def test_list_all_leaves_out_only_the_list_another_repo_now_sits_on(self):
        """Repo A moved aside and a fresh repo put in its place: list --all still lists every other project, and says
        on stderr why A's list was left out; A's list stays as it was."""
        import contextlib
        import io
        self.add("A's task")
        path = self.path()
        before = self.raw(path)
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        subprocess.run(["git", "init", "-q", "-b", "main", other], check=True)
        self.run_cmd(self.commands.cmd_add, folder=other, title="B's task")
        os.rename(self.folder, self.folder + "-aside")
        os.makedirs(self.folder)
        subprocess.run(["git", "init", "-q", "-b", "main", self.folder], check=True)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            listed = self.run_cmd(self.commands.cmd_list, folder=other, all=True, archived=False)
        self.assertIn("B's task", json.dumps(listed))
        self.assertNotIn("A's task", json.dumps(listed))
        self.assertIn("is another repo's", err.getvalue())
        self.assertEqual(self.raw(path), before)

    def test_a_busy_list_refuses_only_its_own_task_when_settling(self):
        """alert --settled for two tasks: the first taken back, the second's list busy. The refusal is about the
        second only, and says the first was taken back."""
        import argparse
        from unittest import mock
        import shepherdr_task.hand_up as hand_up
        self.add("One")
        self.add("Two")
        real, calls = self.commands.open_store, []

        def open_store(args, **kw):
            calls.append(args.id)
            if len(calls) == 3:   # the second task's read: the first was read, then taken back in its question's lock
                raise self.store_mod.Busy("busy")
            return real(args, **kw)

        # each task holds a question of its own (its lead: the task itself), taken back on that task alone
        with mock.patch.object(self.commands, "open_store", open_store), \
                mock.patch.object(hand_up, "up_of", lambda t, waits, settled=False: {"lead": f"w{t['id']}"}), \
                mock.patch.object(self.commands, "holders", lambda q: {}), \
                mock.patch.object(self.commands, "lead_home", lambda q: None), \
                mock.patch.object(hand_up, "settle", lambda ts, wait=None: True), \
                self.assertRaises(self.Fail) as e:
            self.commands.hand_up_settle(argparse.Namespace(folder=self.folder, wait=None, json=False), ["1", "2"])
        with self.store_mod.Store(self.loc, write=False) as s:
            first = s.ref(s.find(1))
        self.assertEqual(calls, ["1", first, "2"])
        self.assertEqual(str(e.exception), "Not saved: busy, try again. 2's task list is busy right now, so 2 wasn't "
                         f"taken back; {first} was taken back already. Try again in a moment.")

    def test_a_later_failed_save_says_what_this_command_already_saved(self):
        self.add("First")
        with self.assertRaises(self.durable.NotSaved) as e:
            with self.store_mod.Store(self.loc) as s:
                s.find(1)["title"] = "Saved first"
                rev = s.save()[0]
                s.find(1)["title"] = "Never saved"
                with self.steps(fail="replace") as seen:
                    s.save()
        self.assertEqual(seen[-1][0], "replace")
        self.assertIn(f"this change wasn't kept, and the list on disk is as it was (revision {rev}); this command's "
                      f"earlier save of it (revision {rev}) was confirmed before this one", str(e.exception))
        self.assertNotIn("nothing this command changed", str(e.exception))
        self.assertEqual(self.task(1)["title"], "Saved first")
        # another command saved it since (while this one let it go): the revision on disk is said, the earlier one as past
        with self.assertRaises(self.durable.NotSaved) as e:
            with self.store_mod.Store(self.loc) as s:
                s.find(1)["title"] = "Mine"
                rev = s.save()[0]
                with s.released():  # another shepherdr-task's save, its next revision
                    d = self.data()
                    d["tasks"][0]["title"], d["revision"], d["operation_id"] = "Theirs", rev + 1, "theirs"
                    self.write_raw(d)
                s.find(1)["note"] = "never"
                with self.steps(fail="replace"):
                    s.save()
        self.assertIn(f"as it was (revision {rev + 1}); this command's earlier save of it (revision {rev})",
                      str(e.exception))
        self.assertEqual(self.task(1)["title"], "Theirs")

    def test_a_kept_line_that_cant_be_read_stays_claimed(self):
        import builtins
        import errno
        from unittest import mock
        self.working()
        self.keep("Writing the fix")
        real = builtins.open

        def fake(p, *a, **k):
            if str(p).endswith(".taking"):
                raise OSError(errno.EIO, "Input/output error (a test's fault)", p)
            return real(p, *a, **k)
        with mock.patch.object(self.store_mod, "open", fake, create=True):
            with self.store_mod.Store(self.loc):
                pass
        [left] = self.kept_files()
        self.assertTrue(left.endswith(".taking"), left)
        self.assertNotEqual((self.task(1).get("progress") or {}).get("text"), "Writing the fix")
        with self.store_mod.Store(self.loc):
            pass
        self.assertEqual((self.kept_files(), self.task(1)["progress"]["text"]), ([], "Writing the fix"))

    def test_released_takes_in_what_others_saved_and_keeps_it(self):
        self.add("Mine")
        self.add("Theirs")
        with self.store_mod.Store(self.loc) as s:
            t = s.find(1)
            t["title"] = "Mine, saved before it let go"
            with s.released():
                self.assertEqual(self.task(1)["title"], "Mine, saved before it let go")
                with self.store_mod.Store(self.loc) as o:
                    o.find(2)["title"] = "Theirs, changed meanwhile"
                    o.new("Added meanwhile")
                # an older writer too: its change kept, its unknown fields (revision, operation) as they were
                d = self.data()
                d["tasks"][1]["older"] = True
                self.write_raw(d)
            self.assertIs(s.find(1), t, "the caller's task dict stays the same object")
            self.assertTrue(s.find(2)["older"])
            t["note"] = "after"
            rev = self.data()["revision"]
        d = self.data()
        self.assertEqual([x["title"] for x in d["tasks"]], ["Mine, saved before it let go", "Theirs, changed meanwhile",
                                                           "Added meanwhile"])
        self.assertEqual((d["tasks"][0]["note"], d["tasks"][1]["older"], d["revision"]), ("after", True, rev + 1))

    def test_a_list_that_went_wrong_while_let_go_ends_the_command_and_is_left_as_it_is(self):
        """Gone, unreadable, not a list, another folder's, or moved away: the command ends with Not saved, nothing after
        is written, and what the other writer left stays byte for byte."""
        moved = os.path.join(self.tmp, "moved.json")
        cases = [("isn't valid JSON", "{not json"), ("isn't a task list", "[1, 2]"), ("isn't a task list", "null"),
                 ("now belongs to another folder", json.dumps({"folder": "/elsewhere", "tasks": [{"id": 1}]})),
                 ("was removed", None), ("was removed", "move")]
        if os.geteuid() != 0:
            cases.append(("can't be read", "unreadable"))
        self.add("Before")
        path = self.path()
        for why, other in cases:
            with self.subTest(why=why, other=other):
                after, saved = [], []
                with self.assertRaises(self.durable.NotSaved) as e:
                    with self.store_mod.Store(self.loc) as s:
                        s.find(1)["title"] = "Saved before"
                        with s.released():
                            saved.append(self.raw(path))
                            if other is None:
                                os.remove(path)
                            elif other == "move":
                                os.rename(path, moved)
                            elif other == "unreadable":
                                os.chmod(path, 0)
                            else:
                                self.write_raw(other, path)
                            left = None if other in (None, "move") else self.raw(path) if other != "unreadable" else "x"
                        after.append(True)
                        s.find(1)["title"] = "Never saved"
                self.assertEqual(after, [], "the command went no further")
                self.assertIn(f"({path}) {why}", str(e.exception))
                self.assertTrue(str(e.exception).startswith("Not saved: "))
                self.assertIn("what it saved before is kept", str(e.exception))
                if other == "unreadable":
                    os.chmod(path, 0o644)
                    left = None
                if other == "move":
                    self.assertFalse(os.path.exists(path))
                    self.assertEqual(json.loads(self.raw(moved))["tasks"][0]["title"], "Saved before")
                    os.rename(moved, path)
                elif left is not None:
                    self.assertEqual(self.raw(path), left, "the other writer's bytes")
                else:
                    self.assertTrue(other == "unreadable" or not os.path.exists(path))
                # what it saved before it let go was on disk; set back for the next case
                self.assertEqual(json.loads(saved[0])["tasks"][0]["title"], "Saved before")
                with open(path, "wb") as f:
                    f.write(saved[0])
        self.assertEqual(self.task(1)["title"], "Saved before")

    def test_released_on_a_list_never_written_is_no_error(self):
        plain = os.path.join(self.tmp, "fresh")
        os.makedirs(plain)
        with self.store_mod.Store(self.store_mod.locate(plain)) as s:
            with s.released():
                pass
        self.assertFalse(os.path.exists(s.path), "an unchanged first open: nothing there before or after")

    def test_a_kept_line_stays_claimed_until_the_list_that_shows_it_is_confirmed(self):
        self.working()
        self.keep("Writing the fix")
        store = self.store_mod.STORE
        with self.steps(fail="dir-sync", where=store) as seen, self.assertRaises(self.durable.NotConfirmed):
            with self.store_mod.Store(self.loc):
                pass  # only the kept line to save
        self.assertIn("replace", [n for n, _ in seen])
        [left] = self.kept_files()
        self.assertTrue(left.endswith(".taking"), left)
        self.assertEqual(self.task(1)["progress"]["text"], "Writing the fix", "the list readers see shows it")
        # the next holder, a new process: the list shows it already, so it only lets the claim go, once the list is
        # confirmed; that failing too keeps it
        self.fresh_process()
        with self.steps(fail="file-confirm"), self.assertRaises(self.durable.NotConfirmed):
            with self.store_mod.Store(self.loc):
                pass
        self.assertEqual(len(self.kept_files()), 1)
        with self.steps() as seen:
            with self.store_mod.Store(self.loc) as s:
                pass
        names = [n for n, _ in seen]
        self.assertNotIn("replace", names, "nothing new to write")
        self.assertLess(names.index("file-confirm"), names.index("retire-claim"))
        self.assertLess(max(i for i, n in enumerate(names) if n == "dir-sync"), names.index("retire-claim"))
        self.assertEqual(self.kept_files(), [])
        self.assertIsNone(s.receipt)
        self.assertEqual(self.task(1)["progress"]["text"], "Writing the fix")

    def crash_at(self, name, where=None):
        """A holder of the list whose process ends at that save step (a crash: nothing after it runs)."""
        pid = os.fork()
        if pid == 0:
            try:
                with self.steps(fail=name, where=where, then=lambda: os._exit(9)):
                    with self.store_mod.Store(self.loc) as s:
                        s.find(1)["title"] = "Crashed"
            finally:
                os._exit(1)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 9, "the holder died at that step")

    def test_a_crash_before_the_rename_loses_nothing_saved(self):
        self.working()
        self.keep("Writing the fix")
        before = self.raw()
        self.crash_at("replace")
        self.assertEqual(self.raw(), before)
        self.assertNotEqual(self.task(1)["title"], "Crashed")
        [left] = self.kept_files()
        self.assertTrue(left.endswith(".taking"), left)
        with self.store_mod.Store(self.loc):
            pass
        self.assertEqual(self.task(1)["progress"]["text"], "Writing the fix")
        self.assertEqual(self.kept_files(), [])

    def test_a_crash_after_the_rename_before_its_confirmation_is_confirmed_by_the_next_holder(self):
        self.working()
        self.keep("Writing the fix")
        self.crash_at("dir-sync", self.store_mod.STORE)
        # in place, as readers see it, its kept line claimed still
        self.assertEqual((self.task(1)["title"], self.task(1)["progress"]["text"]), ("Crashed", "Writing the fix"))
        self.assertEqual(len(self.kept_files()), 1)
        rev = self.data()["revision"]
        self.fresh_process()
        with self.steps() as seen:
            with self.store_mod.Store(self.loc):
                pass
        names = [n for n, _ in seen]
        self.assertEqual(names[0], "file-confirm")
        self.assertLess(names.index("file-confirm"), names.index("retire-claim"))
        self.assertEqual((self.kept_files(), self.data()["revision"]), ([], rev), "let go, never written again")

    def test_a_change_that_cant_get_the_list_says_not_saved_busy(self):
        import time
        self.add("Held")
        self.hold_list()
        with self.assertRaises(self.store_mod.Busy) as e:
            with self.store_mod.Store(self.loc, wait=0.3):
                pass
        self.assertTrue(str(e.exception).startswith("Not saved: busy, try again. The task list for app is busy"), e.exception)
        # a read never waits, and saves or confirms nothing
        t = time.time()
        with self.steps() as seen:
            for write in (False, "try"):
                with self.store_mod.Store(self.loc, write=write) as s:
                    self.assertEqual(s.find(1)["title"], "Held")
                    self.assertFalse(s.write)
        self.assertLess(time.time() - t, 2)
        self.assertEqual(seen, [])

    def test_success_is_said_only_after_the_last_save(self):
        """What a command says while it holds a list waits for that list's save: said after it, never before one that
        fails (the refusal is its one answer); a list let go for slow work says what it held so far."""
        self.add("Said")
        args = self.argparse.Namespace(json=False)
        out = self.io.StringIO()
        with self.redirect(out):
            from shepherdr_task.output import say
            with self.store_mod.Store(self.loc) as s:
                s.find(1)["title"] = "Saying"
                say(args, None, "first")
                self.assertEqual(out.getvalue(), "")
                with s.released():
                    self.assertEqual(out.getvalue(), "first\n")
                say(args, None, "second")
                self.assertEqual(out.getvalue(), "first\n")
            self.assertEqual(out.getvalue(), "first\nsecond\n")
            with self.steps(fail="replace"), self.assertRaises(self.durable.NotSaved):
                with self.store_mod.Store(self.loc) as s:
                    s.find(1)["title"] = "Never"
                    say(args, None, "never said")
            say(args, None, "after")
        self.assertEqual(out.getvalue(), "first\nsecond\nafter\n")

    def test_the_round_goes_on_past_a_folder_whose_list_cant_be_saved(self):
        """The scheduler's round (one_pass): a folder whose save fails ends its own turn, never the others'."""
        from unittest import mock
        import shepherdr_task.automations as automations
        other = os.path.join(self.tmp, "other")
        subprocess.run(["git", "init", "-q", "-b", "main", other], check=True)
        for folder in (self.folder, other):
            with self.store_mod.Store(self.store_mod.locate(folder)) as s:
                s.new("Queued")["state"] = "queued"
        turns = []
        from shepherdr_task import logs
        logs.setup("scheduler", echo=True)   # as the scheduler sets it: its terminal says each line
        self.addCleanup(logs.setup, "shepherdr-task")

        def tick_store(s, report):
            turns.append(s.loc["folder"])
            s.find(1)["seen"] = True
        bad = self.path()
        with mock.patch.object(automations, "tick_store", tick_store), \
                mock.patch.object(automations, "automations_pass", lambda *a: None), \
                mock.patch.object(automations, "feeds_for", lambda lists: {}), \
                mock.patch.object(automations, "SEEN", os.path.join(self.tmp, "seen.json")), \
                mock.patch.object(automations, "STORE", self.store_mod.STORE), \
                self.steps(fail="replace", where=bad) as seen, self.redirect(self.io.StringIO()) as said:
            for name in ("stopped_pass", "archive_pass", "news_pass", "ended_pass", "lost_logs_pass",
                         "cli_check_pass", "machines_pass"):
                stack = mock.patch.object(automations, name, lambda *a, **k: None)
                stack.start()
                self.addCleanup(stack.stop)
            automations.one_pass({"started": [], "done": [], "attention": [], "fired": []})
        self.assertIn(("replace", bad), seen)
        self.assertEqual(sorted(turns), sorted([self.folder, os.path.realpath(other)]))
        self.assertIn("Not saved: the task list for app", said.getvalue())
        self.assertTrue(self.store_mod.read_list(self.store_mod.Store(self.store_mod.locate(other)).path)["tasks"][0]["seen"])
        self.assertNotIn("seen", self.task(1))


class ProviderStopKept(unittest.TestCase):
    """dmalis/shepherdr#754: a provider's stop of a schedule's run (its plan's limit) is kept on the schedule whatever its
    pause, outlives the run's terminal, is read before anything fires, and holds every run of it, new or queued, until
    the person's own Resume. Resume and Run now say it. Scheduled's real store; agents, hc and the clock faked."""
    run_cmd, tick_at, task = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task
    agent, stopped_pass, cut, change = Next32.agent, Next32.stopped_pass, Next32.cut, Next32.change
    auto, round = Schedules32.auto, Schedules32.round
    LIMIT = "You've hit your usage limit · resets 3pm"
    HOUR = 3600000
    T0 = 1796000000000

    def setUp(self):
        sys.path.insert(0, BIN)
        from cmdspace import commands
        self.real = commands.begin  # as shipped, before Scheduled's fake replaces it (real_begin)
        Next32.setUp(self)
        import shepherdr_task.automations as au
        self.au = au

        def begin(s, t, argv, space, parent=None, hold=None, **kw):
            t["state"], t["started"] = "running", 1
            t["agents"] = [{"address": "t9", "agent": "claude", "argv": argv, "at": 1, "session": "S1"}]
            for k in ("queue", "queued_at", "held", "scheduled_for"):
                t.pop(k, None)
            s.dirty = True
            self.started.append(s.ref(t))
            return {"address": "t9", "agent": "claude"}
        later = lambda: self.clock if self.clock is not None else int(__import__("time").time() * 1000)
        for name, value in (("begin", begin), ("ensure_scheduler", lambda quiet=False: {}), ("default_space", lambda: "sp1"),
                            ("worker_argv", lambda s, t, space, key=None: ["claude"]), ("live_agents", lambda key: []), ("now", later)):
            p = self.mock.patch.object(au, name, value)
            p.start()
            self.addCleanup(p.stop)

    def schedule(self, **fields):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0].update(fields)
            s.dirty = True

    def stored(self):
        return self.store_mod.read_list(self.store_mod.Store(self.store_mod.locate(self.folder)).path)["automations"][0]

    def said(self, sub, **kw):
        """The command's words, as the person reads them in a terminal."""
        out = self.io.StringIO()
        base = dict(auto=sub, folder=self.folder, json=False, id=None, title=None, prompt=None, prompt_file=None, every=None,
                    on=None, when=None, match=None, from_=None, agent=None, space=None, parent=None, set=None, here=True,
                    worktree=False, all=False)
        with self.redirect(out):
            self.au.cmd_auto(self.argparse.Namespace(**{**base, **kw}))
        return out.getvalue()

    def write_log(self, rows):
        log = os.path.join(self.tmp, "S1.jsonl")
        with open(log, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        return log

    def one_round(self, log_rows, starting=False, by_session=False, during_feeds=None):
        """One whole scheduler round (automations.one_pass): its stops and fires, the other passes left out. starting: its
        run's start is in its grace; by_session: its log is found only by its agent's session (none recorded);
        during_feeds: the log's rows once the round has read the other folders' feeds (a stop that came meanwhile)."""
        import contextlib
        import shepherdr_task.home as home
        import shepherdr_task.tick as tick
        log = self.write_log(log_rows)
        feeds = lambda lists: (during_feeds is not None and self.write_log(during_feeds), {})[1]
        report = {"started": [], "done": [], "attention": [], "fired": []}
        m = self.mock
        patches = [m.patch.object(tick, "live_agents", lambda key: list(self.live)), m.patch.object(tick, "detail", lambda k: k),
                   m.patch.object(tick, "store_files", lambda *a: self.store_mod.store_files()),
                   m.patch.object(tick, "agent_log", lambda t, address=None: None if by_session else log),
                   m.patch.object(tick, "log_by_session", lambda kind, sid: log if by_session and sid == "S1" else None, create=True),
                   m.patch.object(tick, "held_ask", lambda a: None),
                   m.patch.object(tick, "starting", lambda t: starting), m.patch.object(self.au, "STORE", self.tmp),
                   m.patch.object(self.au, "SEEN", os.path.join(self.tmp, "seen.json")),
                   m.patch.object(self.au, "feeds_for", feeds), m.patch.object(self.au, "tick_store", lambda s, r: None),
                   m.patch.object(home, "home_pass", lambda r: None)]
        patches += [m.patch.object(self.au, n, lambda *a, **k: None) for n in (
            "archive_pass", "news_pass", "ended_pass", "lost_logs_pass", "cli_check_pass", "machines_pass")]
        # dmalis/shepherdr#1148: carrying a limit's stop on is test_limit_carry_on's; here the stop stays (and no probe runs)
        import shepherdr_task.start_gate as start_gate
        patches.append(m.patch.object(start_gate, "carry_on_pass", lambda report, **k: None))
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            self.au.one_pass(report)
        return report

    def test_a_limit_under_a_hand_pause_outlives_its_terminal_and_resume_says_it(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # the person's own run: APP-1
        self.auto("pause", id=a["ref"])  # paused by hand before its run hits the plan's limit
        self.agent("idle")
        self.stopped_pass(self.cut(self.LIMIT))
        self.live[:] = []  # then its terminal is gone (a crash, a reboot, closed by hand)
        self.clock = self.T0 + self.HOUR
        self.stopped_pass()
        t = self.task(1)
        self.assertEqual(t["stopped_by"], "limit", "a later 'no longer running' hid the plan's limit")
        self.assertTrue(t["stopped_why"].startswith("Out of allowance"), t["stopped_why"])
        stop = self.stored().get("provider_stop")
        self.assertEqual((stop or {}).get("by"), "limit", "a schedule paused by hand kept no record of the provider's stop")
        when = datetime.datetime.fromtimestamp(self.T0 / 1000).strftime("%a %H:%M")
        words = f"Stopped by Claude Code's plan limit since {when}"
        self.assertIn(words, self.said("show", id=a["ref"]))
        self.assertEqual(self.auto("show", id=a["ref"])["stop"]["words"], words)
        # nothing fires on its own, its time long past
        self.assertEqual(self.round(self.T0 + 9 * self.HOUR), [])
        self.assertEqual(self.started, ["APP-1"])
        # Run now stays the person's, and says the stop is still there
        self.assertIn(words, self.said("run-now", id=a["ref"]))
        self.assertEqual(self.started, ["APP-1", "APP-2"])
        self.assertTrue(self.stored().get("provider_stop"), "Run now lifted the provider's stop")
        # the person's Resume lifts it, and says what it lifted
        self.schedule(space=None)  # no space to check on Resume (space_resume's own tests cover that)
        v = self.auto("resume", id=a["ref"])
        self.assertIn(words, v["said"])
        self.assertFalse(v["paused"])
        self.assertNotIn("provider_stop", self.stored())

    def test_a_second_due_trigger_in_the_same_round_as_the_stop_doesnt_fire(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 runs
        self.agent("idle")
        self.schedule(next_run=self.T0 + self.HOUR)
        self.clock = self.T0 + self.HOUR + 1  # its time comes in the same round that sees APP-1 hit the plan's limit
        report = self.one_round(self.cut(self.LIMIT))
        self.assertEqual(self.task(1)["stopped_by"], "limit")
        self.assertEqual((report["fired"], self.started), ([], ["APP-1"]), "a run fired after its provider stopped the last one")
        self.assertTrue(self.stored()["paused"])
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")

    def test_a_queued_run_under_a_hand_pause_and_a_provider_stop_doesnt_start(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.schedule(next_run=self.T0)
        self.round(self.T0)  # APP-1 runs on its time
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.round(self.T0 + 2 * self.HOUR + 1)  # APP-2, on its time, waits in the queue
        self.assertEqual((self.task(2)["state"], self.started), ("queued", ["APP-1"]))
        self.auto("pause", id=a["ref"])  # the person pauses it by hand
        self.agent("idle")
        self.clock = self.T0 + 3 * self.HOUR
        self.stopped_pass(self.cut(self.LIMIT))  # then APP-1 hits the plan's limit
        self.assertEqual(self.task(1)["stopped_by"], "limit")
        self.assertEqual(self.tick_at(self.T0 + 3 * self.HOUR + 1), [], "a queued run started after its provider's stop")
        self.assertEqual(self.task(2)["state"], "queued")
        self.assertEqual(self.started, ["APP-1"])

    def test_a_check_that_answers_after_the_stop_starts_nothing(self):
        """The stop holds by itself, not only through the pause it set: a check asked before it, answering after, starts
        no run (schedule_gate.settle)."""
        import shepherdr_task.schedule_gate as gate
        self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.schedule(check="true", checking={"since": self.T0, "whys": [["time", None]]}, paused=False,
                      provider_stop={"at": self.T0, "by": "limit", "why": "Out of allowance", "agent": "claude"})
        report = {"fired": []}
        gate.settle({"folder": self.folder, "id": 1, "command": "true", "why": ["time"]}, "work", "", report)
        self.assertEqual((report["fired"], self.started), ([], []), "a check's answer started a run after its provider's stop")
        self.assertNotIn("checking", self.stored())

    # ---- the review's four (round 1): each a way an automatic start still followed a stop ----

    def test_run_now_keeps_an_older_lists_stop_marker(self):
        """Upgrading: a schedule an older version paused for its provider (its `last_error` marker only). The person's Run
        now starts its run, and the marker still holds the run that waits in the queue."""
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.schedule(next_run=self.T0)
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.round(self.T0)  # APP-1 waits in the queue
        self.schedule(paused=True, last_error={"at": self.T0 + 1, "kind": "provider",
                                               "message": "Paused after the provider stopped a run. Rate limited"})
        self.clock = self.T0 + 2
        self.assertIn("Paused after the provider stopped a run", self.said("run-now", id=a["ref"]))
        self.assertEqual(self.started, ["APP-2"])
        self.assertTrue(self.stored().get("provider_stop"), "Run now lost an older list's stop marker")
        self.assertEqual(self.tick_at(self.T0 + 3), [], "the queued run started after Run now cleared the marker")
        self.assertEqual(self.task(1)["state"], "queued")

    def test_an_older_versions_stop_on_its_task_goes_on_its_paused_schedule_unless_resumed(self):
        """Upgrading: a run an older version marked "limit" under a hand pause, with nothing on its schedule. The round's
        scan puts the stop there (the run that waits stays queued); after the person's Resume it never comes back."""
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.schedule(next_run=self.T0)
        self.round(self.T0)  # APP-1 runs on its time
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.round(self.T0 + 2 * self.HOUR + 1)  # APP-2 waits in the queue
        self.auto("pause", id=a["ref"])
        self.agent("idle")
        self.clock = self.T0 + 3 * self.HOUR
        self.stopped_pass(self.cut(self.LIMIT))
        self.schedule(provider_stop=None, last_error=None)  # what an older version kept: the task's stop only
        self.clock = self.T0 + 4 * self.HOUR
        self.stopped_pass(self.cut(self.LIMIT))
        self.assertEqual((self.stored().get("provider_stop") or {}).get("at"), self.T0 + 3 * self.HOUR,
                         "a run's stop from before the upgrade never reached its schedule")
        self.assertEqual(self.tick_at(self.T0 + 4 * self.HOUR + 1), [], "a queued run started after an older version's stop")
        self.schedule(space=None)
        self.auto("resume", id=a["ref"])  # the person lifts it
        self.auto("pause", id=a["ref"])  # and pauses it by hand later on
        self.stopped_pass(self.cut(self.LIMIT))
        self.assertFalse(self.stored().get("provider_stop"), "a stop the person lifted came back")

    def test_a_run_now_queued_before_the_stop_waits_for_resume(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 runs
        self.clock = self.T0 + 1
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2, the person's, waits in the queue: no stop yet
        self.agent("idle")
        self.clock = self.T0 + 2
        self.stopped_pass(self.cut(self.LIMIT))  # then APP-1 hits the plan's limit
        self.assertEqual(self.tick_at(self.T0 + 3), [], "a Run now from before the stop started after it")
        self.assertEqual(self.task(2)["state"], "queued")

    def test_a_worker_gone_in_its_start_grace_with_a_limit_in_its_log_holds_its_schedule(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        log = self.write_log([])
        self.change(1, agents=[{"address": "t9", "agent": "claude", "argv": ["claude"], "at": self.T0, "session": "S1", "log": log}])
        self.live[:] = []  # gone within its start's grace, its log already ending on the plan's limit
        self.schedule(next_run=self.T0 + 1)
        self.clock = self.T0 + 2
        report = self.one_round(self.cut(self.LIMIT), starting=True)
        self.assertEqual(self.task(1).get("stopped_by"), "limit")
        self.assertEqual((report["fired"], self.started), ([], ["APP-1"]), "the next run fired during the stopped run's grace")

    def test_a_worker_gone_with_its_log_found_only_by_its_session_holds_its_schedule(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1: its agent's session known, its log never recorded
        self.live[:] = []
        self.schedule(next_run=self.T0 + 1)
        self.clock = self.T0 + self.HOUR
        report = self.one_round(self.cut(self.LIMIT), by_session=True)
        self.assertEqual(self.task(1).get("stopped_by"), "limit", "its log, found by its session, wasn't read")
        self.assertEqual((report["fired"], self.started), ([], ["APP-1"]))

    def test_a_stop_that_comes_while_the_round_reads_feeds_holds_its_fire(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work, no stop yet when the round begins
        self.agent("idle")
        self.schedule(next_run=self.T0 + 1)
        self.clock = self.T0 + 2
        quiet = [{"type": "user", "message": {"role": "user", "content": "go on"}, "timestamp": "2026-11-22T10:00:00Z"},
                 {"type": "assistant", "uuid": "u0", "timestamp": "2026-11-22T10:00:30Z", "message": {"content": [{"type": "text", "text": "On it."}]}}]
        report = self.one_round(quiet, during_feeds=quiet + self.cut(self.LIMIT)[1:])
        self.assertEqual((report["fired"], self.started), ([], ["APP-1"]), "a stop that came after the round's scan let a run fire")
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")

    def test_a_check_that_answers_after_its_run_hit_the_limit_starts_nothing(self):
        """The run's limit is in its log, not yet seen by a round's scan, when the check answers."""
        import shepherdr_task.schedule_gate as gate
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        log = self.write_log(self.cut(self.LIMIT))
        self.change(1, agents=[{"address": "t9", "agent": "claude", "argv": ["claude"], "at": self.T0, "session": "S1", "log": log}])
        self.schedule(check="true", checking={"since": self.T0, "whys": [["time", None]]})
        report = {"fired": []}
        gate.settle({"folder": self.folder, "id": 1, "command": "true", "why": ["time"]}, "work", "", report)
        self.assertEqual((report["fired"], self.started), ([], ["APP-1"]), "a check's late answer fired after its run hit the limit")
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")

    # ---- Shepherdr's one targeted fix: the launch's own read, a Run now bound to its stop, a stopped one-off kept ----

    def test_a_run_now_in_the_stops_own_millisecond_starts_only_if_pressed_on_it(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 runs
        self.agent("idle")
        self.clock = self.T0 + 1  # the same millisecond: a Run now, then the stop, then a Run now on it
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2, before the stop
            self.stopped_pass(self.cut(self.LIMIT))
            self.auto("run-now", id=a["ref"])  # APP-3, pressed on the stop
        self.assertEqual(self.stored()["provider_stop"]["at"], self.T0 + 1)
        self.tick_at(self.T0 + 1)
        self.assertEqual((self.task(2)["state"], self.task(3)["state"]), ("queued", "running"),
                         "a Run now from before the stop, in its millisecond, started after it")

    def test_another_runs_stop_holds_a_run_now_pressed_on_the_first_again(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(self.cut(self.LIMIT))  # the first stop
        self.clock = self.T0 + 2
        self.auto("run-now", id=a["ref"])  # APP-2 runs: the person's, on that stop
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-3 waits in the queue, on that stop too
        first = self.stored()["provider_stop"]
        self.clock = self.T0 + self.HOUR
        self.stopped_pass(self.cut(self.LIMIT))  # then APP-2 hits the limit: a second stop
        self.assertEqual(self.task(2).get("stopped_by"), "limit")
        self.tick_at(self.T0 + self.HOUR + 1)
        self.assertEqual(self.task(3)["state"], "queued", "a Run now pressed on the first stop started after the second")
        stop = self.stored()["provider_stop"]
        self.assertEqual(stop["at"], first["at"], "the schedule's first stop time changed")
        self.assertNotEqual(stop["id"], first["id"])

    def test_a_stop_during_a_batch_holds_its_next_fire(self):
        import shepherdr_task.schedule_gate as gate
        import shepherdr_task.tick as tick
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work
        log = self.write_log([])
        self.change(1, agents=[{"address": "t9", "agent": "claude", "argv": ["claude"], "at": self.T0, "session": "S1", "log": log}])
        begun = self.au.begin

        def begin(s, t, *rest, **kw):  # APP-1's limit lands while the batch's first run starts
            self.write_log(self.cut(self.LIMIT))
            return begun(s, t, *rest, **kw)
        report = {"fired": []}
        with self.mock.patch.object(self.au, "begin", begin), self.mock.patch.object(tick, "agent_log", lambda t, address=None: log), \
                self.mock.patch.object(tick, "log_by_session", lambda kind, sid: None, create=True), \
                self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            gate.gate(s, s.data["automations"][0], [("time", None), ("merged: APP-9", None)], report)
        self.assertEqual(self.started, ["APP-1", "APP-2"], "a batch's next run fired after its provider's stop")
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")

    def test_a_stop_that_comes_while_the_queue_reads_holds_its_launch(self):
        import shepherdr_task.tick as tick
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.schedule(next_run=self.T0)
        self.round(self.T0)  # APP-1 runs on its time
        log = self.write_log([])
        self.change(1, agents=[{"address": "t9", "agent": "claude", "argv": ["claude"], "at": self.T0, "session": "S1", "log": log}])
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.round(self.T0 + 2 * self.HOUR + 1)  # APP-2 waits in the queue
        self.agent("idle")
        reads = lambda s, t, **kw: self.write_log(self.cut(self.LIMIT))  # APP-1's limit lands as the queue reads
        with self.mock.patch.object(tick, "refresh_ext", reads), self.mock.patch.object(tick, "agent_log", lambda t, address=None: log), \
                self.mock.patch.object(tick, "log_by_session", lambda kind, sid: None, create=True):
            self.tick_at(self.T0 + 2 * self.HOUR + 2)
        self.assertEqual(self.task(2)["state"], "queued", "a queued run started after a stop that came in its own pass")
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")

    def test_a_due_one_off_with_a_stop_stays_and_its_queued_run_waits(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2 waits in the queue
        self.agent("idle")
        at = datetime.datetime.fromtimestamp((self.T0 + self.HOUR) / 1000)
        self.schedule(every={"text": f"once {at:%Y-%m-%d %H:%M}", "kind": "once", "at": f"{at:%Y-%m-%d %H:%M}"},
                      next_run=self.T0 + self.HOUR)
        self.clock = self.T0 + 2 * self.HOUR  # its time is due, and APP-1's limit comes while the round reads feeds
        quiet = [{"type": "user", "message": {"role": "user", "content": "go on"}, "timestamp": "2026-11-22T10:00:00Z"}]
        report = self.one_round(quiet, during_feeds=quiet + self.cut(self.LIMIT)[1:])
        self.assertEqual((report["fired"], self.started), ([], ["APP-1"]))
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.assertEqual(len(s.data.get("automations") or []), 1, "a stopped one-off was deleted, letting its queued run go")
        self.tick_at(self.T0 + 2 * self.HOUR + 1)
        self.assertEqual(self.task(2)["state"], "queued")

    # ---- #754's last four: the launch check reads the logs every time, a Run now is bound to the newest stop ----

    def logged(self, n, rows):
        """Task n's worker's own log, with these rows (its agent kept as begin() made it)."""
        log = os.path.join(self.tmp, f"APP-{n}.jsonl")
        with open(log, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        self.change(n, agents=[{"address": "t9", "agent": "claude", "argv": ["claude"], "at": self.T0, "session": f"S{n}", "log": log}])
        return log

    def test_a_stop_logged_while_its_reason_is_queued_holds_that_launch(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work, no stop yet
        log = self.logged(1, [])
        self.schedule(next_run=self.T0 + 1)

        def asks(s, t, hold=True):  # APP-1's limit lands while the fire asks why it might wait (another machine, slow)
            with open(log, "w") as f:
                f.write("".join(json.dumps(r) + "\n" for r in self.cut(self.LIMIT)))
            return None
        with self.mock.patch.object(self.au, "queue_reason", asks):
            self.round(self.T0 + 2)
        self.assertEqual(self.started, ["APP-1"], "a run launched after a stop logged while its reason was queued")
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")
        self.assertEqual(self.task(2)["state"], "queued", "the held run was lost instead of waiting for Resume")
        self.assertEqual(self.tick_at(self.T0 + 3), [])

    def test_a_queued_run_now_after_a_newer_unseen_stop_reads_the_logs(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(self.cut(self.LIMIT))  # the first stop
        self.clock = self.T0 + 2
        self.auto("run-now", id=a["ref"])  # APP-2 runs, the person's, on that stop
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-3 waits in the queue, on that stop too
        first = self.stored()["provider_stop"]["id"]
        self.logged(2, self.cut(self.LIMIT))  # APP-2 hits the limit: in its log, no pass has seen it yet
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a queued Run now started past a newer stop in its run's log")
        self.assertEqual(self.task(2).get("stopped_by"), "limit")
        self.assertNotEqual(self.stored()["provider_stop"]["id"], first)

    def test_a_second_stop_from_the_same_run_holds_a_run_now_pressed_on_the_first(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(self.cut(self.LIMIT))  # the first stop
        self.clock = self.T0 + 2
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2 waits in the queue, pressed on that stop
        first = self.stored()["provider_stop"]["id"]
        self.agent("working")  # the person tells APP-1 to go on: at work again, no longer stopped
        self.clock = self.T0 + self.HOUR
        self.stopped_pass([])
        self.assertIsNone(self.task(1).get("stopped_by"))
        self.agent("idle")
        self.clock = self.T0 + 2 * self.HOUR
        self.stopped_pass(self.cut(self.LIMIT))  # and APP-1 hits the limit again: a second stop, the same run's
        self.assertEqual(self.task(1).get("stopped_by"), "limit")
        self.assertNotEqual(self.stored()["provider_stop"]["id"], first, "the same run's second stop kept the first one's id")
        self.assertEqual(self.tick_at(self.T0 + 2 * self.HOUR + 1), [], "a Run now pressed on the first stop started after the second")
        self.assertEqual(self.task(2)["state"], "queued")

    def test_a_one_off_stays_while_a_run_of_it_waits_so_a_later_stop_holds_it(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2 waits in the queue: no stop yet
        at = datetime.datetime.fromtimestamp((self.T0 + self.HOUR) / 1000)
        self.schedule(every={"text": f"once {at:%Y-%m-%d %H:%M}", "kind": "once", "at": f"{at:%Y-%m-%d %H:%M}"},
                      next_run=self.T0 + self.HOUR)
        self.round(self.T0 + 2 * self.HOUR)  # its time: APP-3 runs, an ordinary one-off's run
        self.assertEqual(self.started, ["APP-1", "APP-3"])
        self.assertEqual(len(self.au_list()), 1, "a one-off left the list while a run of it waited in the queue")
        self.agent("idle")
        self.clock = self.T0 + 3 * self.HOUR
        self.stopped_pass(self.cut(self.LIMIT))  # then APP-1 hits the limit (APP-3's log ends the same here)
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit", "the stop had no schedule to land on")
        self.assertEqual(self.tick_at(self.T0 + 3 * self.HOUR + 1), [], "a removed one-off's queued run started after the stop")
        self.assertEqual(self.task(2)["state"], "queued")
        self.round(self.T0 + 3 * self.HOUR + 2)
        self.assertEqual(len(self.au_list()), 1, "a stopped one-off left the list")
        # its time passed, but a run of it waits: the person's Resume lets that run go, and nothing more is scheduled
        self.schedule(space=None)
        self.auto("resume", id=a["ref"])
        self.assertEqual(self.tick_at(self.T0 + 4 * self.HOUR), ["APP-2"])
        self.round(self.T0 + 4 * self.HOUR + 1)
        self.assertEqual(self.au_list(), [], "a spent one-off stayed in the list once nothing of it waited")

    def test_removing_a_stopped_schedule_keeps_its_waiting_run_held_until_the_person_starts_it(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2 waits in the queue
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(self.cut(self.LIMIT))  # APP-1's limit
        self.auto("rm", id=a["ref"])  # the person removes the schedule instead of resuming it
        self.assertEqual(self.au_list(), [])
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "removing a stopped schedule let its waiting run start")
        self.assertIn("plan limit", self.task(2)["attention"])
        # the person's own start of that run lets it go
        with self.mock.patch.object(self.commands, "queue_reason", lambda s, t, hold=False: None), \
                self.mock.patch.object(self.commands, "live_agents", lambda key: []):  # APP-1's fake agent answers for every task
            self.run_cmd(self.commands.cmd_start, id="APP-2")
        t = self.task(2)
        self.assertEqual(t["state"], "running", "the person's own start of a held run didn't start it")
        self.assertIsNone(t.get("stop_hold"))
        self.assertNotIn("plan limit", t.get("attention") or "")

    def limit_into(self, log):
        with open(log, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in self.cut(self.LIMIT)))

    def test_a_later_limit_line_from_the_same_worker_holds_a_run_now_pressed_on_the_first(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        log = self.logged(1, self.cut(self.LIMIT))
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(self.cut(self.LIMIT))  # the first stop, from APP-1's line u1
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2 waits, pressed on that stop
        first = self.stored()["provider_stop"]["id"]
        again = dict(self.cut(self.LIMIT)[1], uuid="u2", timestamp="2026-11-22T11:01:00Z")
        with open(log, "a") as f:  # APP-1 is cut again: a new line, the same words, never cleared between
            f.write(json.dumps(again) + "\n")
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a Run now pressed on the first stop started after a second")
        self.assertNotEqual(self.stored()["provider_stop"]["id"], first)
        self.assertEqual(self.task(2)["state"], "queued")

    def real_begin(self, prep):
        """The real begin(), its folder made by `prep` (what a stop logged meanwhile does), its agent's launch recorded."""
        cmds = self.commands
        launched = lambda s, t, argv, space, b, parent=None, setup=None, **kw: self.started.append(s.ref(t)) or {"address": "t9"}
        patches = [self.mock.patch.object(self.au, "begin", self.real), self.mock.patch.object(self.tick, "begin", self.real),
                   self.mock.patch.object(cmds, "folder_for", lambda s, t: prep()),
                   self.mock.patch.object(cmds, "setup_for", lambda *a: None),
                   self.mock.patch.object(cmds, "reviewer_pick", lambda *a: None),
                   self.mock.patch.object(cmds, "parent_for", lambda parent, space: parent),
                   self.mock.patch.object(cmds, "brief", lambda *a: "brief"),
                   self.mock.patch.object(cmds, "git", lambda *a: (False, "", "")),
                   self.mock.patch.object(cmds, "launch", launched)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_a_stop_logged_while_a_fire_makes_its_worktree_holds_its_agent(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work
        log = self.logged(1, [])
        self.schedule(next_run=self.T0 + 1)
        self.real_begin(lambda: self.limit_into(log))
        self.round(self.T0 + 2)  # APP-2's worktree is made, and APP-1's limit lands meanwhile
        self.assertEqual(self.started, ["APP-1"], "an agent started after a stop logged while its worktree was made")
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")
        self.assertEqual(self.task(2)["state"], "queued")
        self.assertTrue(self.task(2).get("queue"))

    def test_a_stop_logged_while_a_queued_run_makes_its_worktree_holds_its_agent(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.schedule(next_run=self.T0 + 1)
            self.round(self.T0 + 2)  # APP-2 waits in the queue, no stop yet
        log = self.logged(1, [])
        self.real_begin(lambda: self.limit_into(log))
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a queued run's agent started after a stop logged while its worktree was made")
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")
        self.assertEqual(self.task(2)["state"], "queued")
        self.assertNotIn("Couldn't start", self.task(2).get("attention") or "")

    def test_a_one_off_kept_for_its_waiting_run_leaves_once_that_run_starts(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-1 waits in the queue
        at = datetime.datetime.fromtimestamp((self.T0 + self.HOUR) / 1000)
        self.schedule(every={"text": f"once {at:%Y-%m-%d %H:%M}", "kind": "once", "at": f"{at:%Y-%m-%d %H:%M}"},
                      next_run=self.T0 + self.HOUR)
        self.round(self.T0 + 2 * self.HOUR)  # its time: APP-2 runs
        self.assertEqual(len(self.au_list()), 1)
        self.assertEqual(self.tick_at(self.T0 + 2 * self.HOUR + 1), ["APP-1"])
        self.round(self.T0 + 2 * self.HOUR + 2)
        self.assertEqual(self.au_list(), [], "a spent one-off stayed in the list once nothing of it waited")

    def au_list(self):
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            return list(s.data.get("automations") or [])

    def test_a_schedule_never_stopped_fires_as_before(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work, its log a plain turn
        self.logged(1, [{"type": "user", "message": {"role": "user", "content": "go on"}, "timestamp": "2026-11-22T10:00:00Z"}])
        self.schedule(next_run=self.T0 + 1)
        self.assertEqual(len(self.round(self.T0 + 2)), 1)
        self.assertEqual(self.started, ["APP-1", "APP-2"])
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.round(self.T0 + 2 * self.HOUR + 3)  # APP-3 waits in the queue, no stop anywhere
        self.assertEqual(self.tick_at(self.T0 + 2 * self.HOUR + 4), ["APP-3"])
        self.assertNotIn("provider_stop", self.stored())

    def test_resume_after_a_stop_then_a_due_run_starts(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(self.cut(self.LIMIT))
        self.assertTrue(self.stored()["provider_stop"])
        self.schedule(space=None)
        self.auto("resume", id=a["ref"])  # the person's Resume
        self.schedule(space="sp1", next_run=self.T0 + 2)
        self.assertEqual(len(self.round(self.T0 + 3)), 1, "a due run didn't start after the person's Resume")
        self.assertEqual(self.started, ["APP-1", "APP-2"])

    def test_run_now_right_after_a_stop_starts_at_once_and_from_the_queue(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(self.cut(self.LIMIT))
        self.clock = self.T0 + 2
        self.auto("run-now", id=a["ref"])  # APP-2: the person's, on the stop, starts at once
        self.assertEqual(self.started, ["APP-1", "APP-2"], "the person's Run now right after a stop didn't start")
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-3 waits in the queue, on the same stop
        self.assertEqual(self.tick_at(self.T0 + 3), ["APP-3"], "a Run now pressed on the stop never left the queue")
        self.assertTrue(self.stored()["provider_stop"], "a Run now lifted the stop")

    # ---- The one launch gate (launch_gate.py): every automatic start reads the stop right before its process ----

    def gated(self, brief=None):
        """The real begin(), its agent's process started through the gate as launch() does (hc run faked: recorded in
        self.started). brief: what writing the brief does meanwhile. Without the gate (before it), recorded as is."""
        try:
            from shepherdr_task import launch_gate as gate
        except ImportError:
            gate = None
        self.real_begin(lambda: None)

        def launched(s, t, argv, space, b, parent=None, setup=None, by=None, pressed=None, **kw):
            hc = lambda a, **k: self.started.append(s.ref(t))
            if gate:
                gate.task_start(s, t, ["run", "--bg", "--", *argv], by=by, pressed=pressed, run_with=hc)
            else:
                hc(argv)
            return {"address": "t9", "agent": "claude", "argv": argv}
        patches = [self.mock.patch.object(self.commands, "launch", launched),
                   self.mock.patch.object(self.commands, "begin", self.real)]
        if brief:
            patches.append(self.mock.patch.object(self.commands, "brief", lambda *a: brief() or "brief"))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def as_agent(self):
        """The caller is an agent's terminal (the Assistant's too), never the person (vision_hold.by_person)."""
        import shepherdr_task.vision_hold as vision_hold
        return self.mock.patch.object(vision_hold, "by_person", lambda args=None: False)

    def stopped(self, a, rows=None):
        """APP-1 runs from schedule a, then its provider stops it (its own log ends on the plan's limit, or on rows)."""
        rows = rows or self.cut(self.LIMIT)
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])
        log = self.logged(1, rows)
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(rows)
        return log

    def test_gate_after_a_sign_out_nothing_from_the_assistants_terminal_starts_it_with_any_flag(self):
        """The Assistant's own terminal (its herdr-core labels, the real by_person): a start, a resume on another
        agent, a Run now and a schedule's Resume are each refused or held, and each refusal tells it to point the
        person to Resume; the person's own resume then starts exactly one."""
        import shepherdr_task.launch as launch
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.stopped(a, self.cut("Please run /login · API Error: 401 OAuth token has expired", status=401))
        self.assertTrue(self.stored()["provider_stop"]["why"].startswith("Signed out"))
        self.live[:] = []
        self.gated()
        assistant = {"shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.agent": "claude"}
        with self.mock.patch.object(launch, "caller_labels", lambda: assistant):
            for args in (dict(agent=None), dict(agent="codex"), dict(agent=None, by_agent=False)):
                with self.assertRaises(self.Fail) as e:
                    self.run_cmd(self.commands.cmd_resume, id="APP-1", space=None, argv=None, parent=None, **args)
                self.assertIn("point the person to Resume", str(e.exception))
            self.auto("run-now", id=a["ref"])  # the Assistant's Run now: held in the queue
            with self.assertRaises(self.Fail) as e:
                self.run_cmd(self.commands.cmd_start, id="APP-2", now=True, here=True)
            self.assertIn("point the person to Resume", str(e.exception))
            self.schedule(space=None)
            with self.assertRaises(self.Fail) as e:
                self.auto("resume", id=a["ref"])
            self.assertIn("point the person to Resume", str(e.exception))
        self.assertEqual(self.started, ["APP-1"], "a call from the Assistant's terminal started work after a sign-out")
        self.assertTrue(self.stored().get("provider_stop"), "the Assistant lifted a provider's stop")
        self.assertNotIn("point the person", self.task(1)["attention"], "the row speaks to the person, not to an agent")
        with self.mock.patch.object(launch, "caller_labels", lambda: {}):  # the person's own shell or the app
            self.run_cmd(self.commands.cmd_resume, id="APP-1", space=None, agent=None, argv=None, parent=None)
        self.assertEqual(self.started, ["APP-1", "APP-1"], "the person's resume didn't start exactly one")

    def again(self, rows):
        """rows, and its provider's stop once more on a later line (a newer stop)."""
        return rows + [{"type": "user", "message": {"role": "user", "content": "go on"}, "timestamp": "2026-11-22T10:20:00Z"},
                       {**rows[-1], "uuid": "u2", "timestamp": "2026-11-22T10:21:00Z"}]

    def test_gate_a_run_now_on_an_older_lists_stop_never_takes_a_newer_line_for_its_baseline(self):
        """An older list's open stop with no line noted, and a newer limit already in its run's log that no round has read:
        it can't be told apart from the stop the person sees, so their Run now is refused, nothing queued, and says so;
        their next press, on the stop as it now stands, starts exactly one."""
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        rows = self.cut(self.LIMIT)
        log = self.stopped(a, rows)
        self.change(1, stopped_cut=None)  # an older list: its stop, no line noted
        with open(log, "w") as f:  # the newer line, in the log only
            f.write("".join(json.dumps(r) + "\n" for r in self.again(rows)))
        self.live[:] = []
        self.gated()
        with self.assertRaises(self.Fail) as no:
            self.auto("run-now", id=a["ref"])  # the person's own, on the stop they see
        self.assertIn("stopped again", str(no.exception))
        self.assertEqual(self.started, ["APP-1"], "a Run now started after a newer limit its first read took for a baseline")
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
            self.assertEqual(len(s.data["tasks"]), 1, "a refused Run now queued a run")
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [])
        self.auto("run-now", id=a["ref"])  # the person's next press, on the stop as it now stands
        self.assertEqual(self.started, ["APP-1", "APP-2"], "the person's next Run now didn't start exactly one")

    def test_gate_a_stop_logged_while_its_worktree_setup_runs_holds_its_agent(self):
        """A worktree's setup can take minutes after the launch's own check (launch.SETUP_SH): the gate is read again
        after it, right before the agent (`_launch-check`, bound to that launch). The person's Run now on the stop
        goes on while nothing changed; a newer limit logged during the setup holds it, and the task is Stopped with
        why, its agent never started; the person's own start bound to the older stop is held the same way."""
        import shepherdr_task.launch_gate as gate
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        rows = self.cut(self.LIMIT)
        log = self.stopped(a, rows)
        self.live[:] = []
        self.gated()
        self.clock = self.T0 + 2
        self.auto("run-now", id=a["ref"])  # APP-2: the person's, on the stop; its setup runs now
        self.assertEqual(self.started, ["APP-1", "APP-2"])
        pressed = self.stored()["runs"][-1].get("stop")
        self.assertTrue(pressed)
        check = lambda by, p=None: gate.cmd_launch_check(self.argparse.Namespace(id="APP-2", folder=self.folder, by=by, pressed=p or ""))
        self.assertEqual(check("run now", pressed), 0, "nothing new since the launch: its agent starts")
        self.assertEqual(check("start"), 0)
        with open(log, "w") as f:  # meanwhile, a newer limit on the run before it
            f.write("".join(json.dumps(r) + "\n" for r in self.again(rows)))
        for by, p in (("run now", pressed), ("start", None), ("", None)):
            with self.subTest(by=by):
                with self.assertRaises(gate.Refused) as no:
                    check(by, p)
                self.assertIn("plan limit", str(no.exception))
                self.assertIn("was not started", str(no.exception))
        t = self.task(2)
        self.assertEqual(t["stopped_by"], "error")
        self.assertIn("Not started after its setup", t["stopped_why"])
        self.assertIn("plan limit", t["launch_refused"]["why"])
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a run started again after its held setup")

    def test_gate_a_run_nows_permission_is_used_once_by_its_launch(self):
        """The person's Run now on a stop lets exactly one launch past it: that launch, and its own setup check once.
        A later launch of the same run (a retry, a queued start again, a replay of its setup's command) is held while that
        stop stands, and says so; the person's next press, a new run, starts one again."""
        import shepherdr_task.launch_gate as gate
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        rows = self.cut(self.LIMIT)
        self.stopped(a, rows)
        self.live[:] = []
        self.gated()
        self.clock = self.T0 + 2
        self.auto("run-now", id=a["ref"])  # APP-2: the person's, on the stop
        self.assertEqual(self.started, ["APP-1", "APP-2"])
        pressed = self.stored()["runs"][-1].get("stop")
        check = lambda by, p=None: gate.cmd_launch_check(self.argparse.Namespace(id="APP-2", folder=self.folder, by=by, pressed=p or ""))
        self.assertEqual(check("run now", pressed), 0, "its own setup's check, once")
        for by, p in (("run now", pressed), ("", None)):
            with self.subTest(replay=by):
                with self.assertRaises(gate.Refused, msg="a replay of its setup's check used the Run now again"):
                    check(by, p)
        for p in (None, pressed):
            with self.subTest(later=p):
                with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
                    t = s.find("APP-2")
                    with self.assertRaises(gate.Refused, msg="a later launch of the run used its Run now again"):
                        gate.check_task(s, t, None, p)
        self.assertIn("plan limit", self.task(2)["launch_refused"]["why"])
        self.auto("run-now", id=a["ref"])  # the person's next press: a new run, its own one launch
        self.assertEqual(self.started, ["APP-1", "APP-2", "APP-3"])

    def test_gate_a_resume_reads_the_logs_again_after_its_last_space_check(self):
        """A newer limit lands in a run's log during the Resume's last check of its space (space_check.still, inside the
        list's lock): the logs are read again after it, right before the stop is lifted, so the Resume is refused and
        the newer stop holds; no run starts."""
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        rows = self.cut(self.LIMIT)
        log = self.stopped(a, rows)
        self.live[:] = []
        import shepherdr_task.space_resume as space_resume

        def still(seen):  # the newer line lands, in the log only
            with open(log, "w") as f:
                f.write("".join(json.dumps(r) + "\n" for r in self.again(rows)))
        self.gated()
        with self.mock.patch.object(space_resume, "_checked", lambda *a, **k: {"state": "live", "seen": {}}), \
                self.mock.patch.object(space_resume.space_check, "still", still):
            with self.assertRaises(self.Fail):
                self.auto("resume", id=a["ref"])
        self.assertTrue(self.stored().get("provider_stop"), "a Resume lifted a stop logged during its last space check")
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a run started after a stop the Resume never read")

    def test_gate_a_resume_never_lifts_a_newer_line_it_never_read(self):
        """A newer limit lands in a run's log (no round has read it) while the person's Resume checks its space: the
        Resume reads the logs before it lifts the stop, so it is refused and the newer stop holds; no run starts."""
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        rows = self.cut(self.LIMIT)
        log = self.stopped(a, rows)
        self.live[:] = []
        import shepherdr_task.space_resume as space_resume

        def checked(s, a, *rest, **kw):  # the newer line lands, in the log only
            with open(log, "w") as f:
                f.write("".join(json.dumps(r) + "\n" for r in self.again(rows)))
            return {"state": "live", "seen": {}}
        self.gated()
        with self.mock.patch.object(space_resume, "_checked", checked), \
                self.mock.patch.object(space_resume.space_check, "still", lambda seen: None):
            with self.assertRaises(self.Fail):
                self.auto("resume", id=a["ref"])
        self.assertTrue(self.stored().get("provider_stop"), "a Resume lifted a stop newer than the one it was pressed on")
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a run started after a stop the Resume never read")
        with self.mock.patch.object(space_resume, "_checked", lambda *a, **k: {"state": "live", "seen": {}}), \
                self.mock.patch.object(space_resume.space_check, "still", lambda seen: None):
            self.auto("resume", id=a["ref"])  # the person's next Resume, on the stop they now see
        self.assertFalse(self.stored().get("provider_stop"), "the person's Resume of the newer stop didn't lift it")

    def test_gate_an_agents_launch_sent_on_as_a_job_or_to_another_machine_stays_an_agents(self):
        """cli.main: a start, resume, switch, reply or a schedule's Run now or Resume from an agent's terminal, run as a
        job (--detach, whose terminal ids the job drops) or sent to another machine (--on), carries --by-agent; the job,
        with no terminal of its own, is then refused like the agent itself."""
        import sys
        import shepherdr_task.launch as launch
        from shepherdr_task import cli, feedback_page, link
        sent = []
        with self.mock.patch.object(feedback_page, "in_agent_terminal", lambda env=None: True), \
                self.mock.patch.object(cli, "remote", lambda machine, argv: (sent.append(argv), 0)[1]), \
                self.mock.patch.object(link, "local_action", lambda argv, entry: (sent.append(argv), subprocess.CompletedProcess(argv, 0, "", ""))[1]):
            for lead in (["--detach"], ["--on", "vmb"]):
                for verb in (["resume", "APP-1"], ["start", "APP-1", "--now"], ["switch", "APP-1", "--agent", "codex"],
                             ["reply", "APP-1", "go on"], ["auto", "run-now", "A1"], ["auto", "resume", "A1"]):
                    if lead == ["--detach"] and verb[0] not in link.ACTIONS:
                        continue  # not a job: it runs in its caller's own terminal, which says it is an agent's
                    sent.clear()
                    with self.mock.patch.object(sys, "argv", ["shepherdr-task", *lead, *verb]):
                        try:
                            cli.main()
                        except SystemExit:
                            pass
                    self.assertTrue(sent and "--by-agent" in sent[-1], (lead, verb, sent))
        # there, as the job runs it: no terminal, so only --by-agent says it is an agent's
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.stopped(a)
        self.live[:] = []
        self.gated()
        with self.mock.patch.object(launch, "caller_labels", lambda: {}), \
                self.mock.patch.object(feedback_page, "in_agent_terminal", lambda env=None: False):
            with self.assertRaises(self.Fail) as e:
                self.run_cmd(self.commands.cmd_resume, id="APP-1", space=None, agent=None, argv=None, parent=None, by_agent=True)
            self.assertIn("point the person to Resume", str(e.exception))
            with self.assertRaises(self.Fail):
                self.auto("resume", id=a["ref"], by_agent=True)
        self.assertEqual(self.started, ["APP-1"], "a job an agent sent on started its stopped work")
        self.assertTrue(self.stored().get("provider_stop"), "a job an agent sent on lifted a provider's stop")

    def test_gate_an_agents_run_now_after_a_stop_waits_and_the_persons_starts_exactly_one(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.stopped(a)
        self.gated()
        with self.as_agent():
            self.auto("run-now", id=a["ref"])  # the Assistant's Run now: not the person's
        self.assertEqual(self.started, ["APP-1"], "an agent's Run now started a run after the provider's stop")
        self.assertEqual(self.task(2)["state"], "queued")
        self.auto("run-now", id=a["ref"])  # the person's own Run now, on that stop
        self.assertEqual(self.started, ["APP-1", "APP-3"], "the person's Run now didn't start exactly one run")
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "the agent's queued Run now started after the stop")

    def test_gate_a_never_stopped_schedule_fires_through_it_as_before(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.gated()
        self.clock = self.T0
        self.schedule(next_run=self.T0)
        self.round(self.T0 + 1)
        self.assertEqual(self.started, ["APP-1"], "a schedule no provider stopped didn't fire")
        self.assertNotIn("launch_refused", self.task(1))
        self.round(self.T0 + 3 * self.HOUR)
        self.assertEqual(len(self.started), 2, "its next run didn't fire")

    def test_gate_a_stop_logged_while_the_brief_is_written_holds_its_agent(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work
        log = self.logged(1, [])
        self.schedule(next_run=self.T0 + 1)
        self.gated(brief=lambda: self.limit_into(log))  # APP-1's limit lands while APP-2's brief is written
        self.round(self.T0 + 2)
        self.assertEqual(self.started, ["APP-1"], "an agent started after a stop logged while its brief was written")
        self.assertEqual(self.task(2)["state"], "queued")
        self.assertIn("plan limit", self.task(2)["attention"], "the held run's row doesn't say why")

    def test_gate_a_stop_only_in_a_runs_log_holds_its_waiting_run_when_the_schedule_is_removed(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2 waits in the queue
        self.logged(1, self.cut(self.LIMIT))  # APP-1's limit, in its log only: no round has read it yet
        self.clock = self.T0 + 1
        self.auto("rm", id=a["ref"])
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a removed schedule's waiting run started after a stop in its log")
        self.assertIn("plan limit", self.task(2).get("attention") or "")
        # an agent's start doesn't lift it; the person's own does, and starts exactly one
        self.gated()
        with self.as_agent(), self.mock.patch.object(self.commands, "queue_reason", lambda s, t, hold=False: None):
            with self.assertRaises(self.Fail):
                self.run_cmd(self.commands.cmd_start, id="APP-2")
        self.assertEqual(self.task(2)["state"], "queued")
        with self.mock.patch.object(self.commands, "queue_reason", lambda s, t, hold=False: None), \
                self.mock.patch.object(self.commands, "live_agents", lambda key: []):
            self.run_cmd(self.commands.cmd_start, id="APP-2")
        self.assertEqual((self.task(2)["state"], self.started), ("running", ["APP-1", "APP-2"]))

    def test_gate_a_stop_logged_after_its_schedule_is_removed_holds_its_waiting_run(self):
        """The schedule is removed with one run at work (no stop yet) and one waiting; then the run at work hits its
        plan's limit. The waiting run stays held, says why, and only the person's own start lets it go."""
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1 at work
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2 waits in the queue
        log = self.logged(1, [])
        self.clock = self.T0 + 1
        self.auto("rm", id=a["ref"])  # no stop yet
        self.limit_into(log)  # APP-1's limit, logged after the schedule is gone
        self.gated()
        self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a removed schedule's waiting run started after its sibling's limit")
        self.assertEqual(self.started, ["APP-1"])
        self.assertIn("plan limit", self.task(2).get("attention") or "", "the held run's row doesn't say why")
        with self.as_agent(), self.mock.patch.object(self.commands, "queue_reason", lambda s, t, hold=False: None):
            with self.assertRaises(self.Fail):
                self.run_cmd(self.commands.cmd_start, id="APP-2")  # an agent's start: refused
        self.assertEqual(self.started, ["APP-1"])
        with self.mock.patch.object(self.commands, "queue_reason", lambda s, t, hold=False: None), \
                self.mock.patch.object(self.commands, "live_agents", lambda key: []):
            self.run_cmd(self.commands.cmd_start, id="APP-2")  # the person's own
        self.assertEqual(self.started, ["APP-1", "APP-2"])

    def test_gate_a_saved_stop_holds_when_its_log_cant_be_read(self):
        """A task's row keeps its provider's stop (stopped_by "limit") but its log is gone: an agent's Resume of it is
        still refused (the saved stop holds, fail closed); the person's own starts it."""
        self.gated()
        t = self.run_cmd(self.commands.cmd_add, title="Fix it", prompt="x", here=True)
        n = int(t["id"].split("-")[1]) if isinstance(t, dict) and "-" in str(t.get("id")) else 1
        self.change(n, state="running", stopped_by="limit", stopped_why=self.LIMIT, stopped_at=self.T0,
                    agents=[{"address": "t9", "agent": "claude", "argv": ["claude"], "at": self.T0, "session": "S9",
                             "log": os.path.join(self.tmp, "gone.jsonl")}])
        self.live[:] = []
        with self.as_agent(), self.mock.patch.object(self.commands, "live_agents", lambda key: []):
            with self.assertRaises(self.Fail) as no:
                self.run_cmd(self.commands.cmd_resume, id=f"APP-{n}")
        self.assertIn("point the person to Resume", str(no.exception))
        self.assertEqual(self.started, [], "an agent's Resume started a task its row says its provider stopped")
        self.assertIn("plan limit", self.task(n).get("attention") or "")

    def test_gate_a_stop_only_in_a_runs_log_keeps_a_spent_one_off(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        at = datetime.datetime.fromtimestamp((self.T0 + self.HOUR) / 1000)
        self.schedule(every={"text": f"once {at:%Y-%m-%d %H:%M}", "kind": "once", "at": f"{at:%Y-%m-%d %H:%M}"},
                      next_run=None, spent=True)
        self.logged(1, self.cut(self.LIMIT))  # its run's limit, in its log only
        self.round(self.T0 + 2 * self.HOUR)
        self.assertEqual(len(self.au_list()), 1, "a one-off whose run its provider stopped left the list, its stop with it")
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")

    def test_gate_a_run_moved_to_another_folder_keeps_its_schedules_stop(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])  # APP-1
        with self.mock.patch.object(self.au, "queue_reason", lambda s, t: "Another task runs in its folder."):
            self.auto("run-now", id=a["ref"])  # APP-2 waits in the queue
        self.agent("idle")
        self.clock = self.T0 + 1
        self.stopped_pass(self.cut(self.LIMIT))
        other = os.path.join(self.tmp, "web")
        os.makedirs(other)
        subprocess.run(["git", "init", "-q", "-b", "main", other], check=True)
        args = self.argparse.Namespace(folder=self.folder, id="APP-2", move_to=other, json=True)
        self.commands.move_task(args)
        here, self.folder = self.folder, other
        try:
            self.assertEqual(self.tick_at(self.T0 + self.HOUR), [], "a run moved away from its stopped schedule started there")
            self.assertIn("plan limit", self.task(1).get("attention") or "")
        finally:
            self.folder = here

    def test_gate_a_failed_merge_never_starts_a_stopped_worker_again(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.stopped(a)
        self.live[:] = []  # its worker is gone, its log ending on the plan's limit
        self.gated()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(1)
            with self.assertRaises(self.Fail):
                self.commands.tell(s, t, "Merging it failed: fix it.", None)  # what a failed merge sends (merge_failed)
        self.assertEqual(self.started, ["APP-1"], "a failed merge started its stopped worker again")
        self.assertIn("plan limit", self.task(1).get("attention") or "")
        # the person's own message starts it
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.commands.tell(s, s.find(1), "go on", self.argparse.Namespace(space=None), person=True)
        self.assertEqual(self.started, ["APP-1", "APP-1"])

    def test_gate_an_agents_resume_is_refused_and_the_persons_starts_exactly_one(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.stopped(a)
        self.live[:] = []
        self.gated()
        resume = dict(space=None, agent=None, argv=None, parent=None)
        with self.as_agent():
            with self.assertRaises(self.Fail):
                self.run_cmd(self.commands.cmd_resume, id="APP-1", **resume)
        self.assertEqual(self.started, ["APP-1"], "an agent's resume started a worker its provider stopped")
        self.assertIn("plan limit", self.task(1).get("attention") or "")
        self.run_cmd(self.commands.cmd_resume, id="APP-1", **resume)
        self.assertEqual(self.started, ["APP-1", "APP-1"], "the person's resume didn't start exactly one")
        self.assertEqual(self.task(1)["launch_by"]["by"], "resume")

    def test_gate_an_agents_resume_of_a_schedule_never_lifts_its_providers_stop(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.stopped(a)
        self.schedule(space=None)
        with self.as_agent():
            with self.assertRaises(self.Fail):
                self.auto("resume", id=a["ref"])
        self.assertTrue(self.stored().get("provider_stop"), "an agent's Resume lifted a provider's stop")

    def test_gate_a_resume_never_lifts_a_stop_newer_than_its_space_check(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.stopped(a)
        first = self.stored()["provider_stop"]["id"]
        import shepherdr_task.space_resume as space_resume

        def checked(s, a, *rest, **kw):  # a newer stop is recorded while the space is checked
            self.schedule(provider_stop={**self.stored()["provider_stop"], "id": "newer"})
            return {"state": "live", "seen": {}}
        with self.mock.patch.object(space_resume, "_checked", checked), \
                self.mock.patch.object(space_resume.space_check, "still", lambda seen: None):
            with self.assertRaises(self.Fail):
                self.auto("resume", id=a["ref"])
        self.assertNotEqual(first, "newer")
        self.assertEqual(self.stored()["provider_stop"]["id"], "newer", "a Resume lifted a stop newer than the one it was pressed on")

    def test_gate_an_older_lists_stop_with_no_line_noted_is_never_a_baseline(self):
        """Upgrading: a run an older version marked "limit", no line noted, its schedule's stop lifted by the person.
        A limit line in its log from after that Resume is a new stop, not the baseline later lines are compared with."""
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])
        self.logged(1, self.cut(self.LIMIT))
        line = int(datetime.datetime(2026, 11, 22, 10, 1, tzinfo=datetime.timezone.utc).timestamp() * 1000)
        self.change(1, stopped_by="limit", stopped_why=self.LIMIT, stopped_at=line - 120000)  # an older list's mark only
        self.schedule(stop_lifted=line - 60000)  # the person resumed it, then its run hit the limit again
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.tick.stop_at_start(s, s.data["automations"][0])
        self.assertEqual((self.stored().get("provider_stop") or {}).get("by"), "limit",
                         "an older list's run's new limit line was taken for a baseline, not a stop")


class AssistantWaitWords(unittest.TestCase):
    """dmalis/shepherdr#799: a wait that is its Assistant's (not handed up, its Assistant running) reads as the
    Assistant's in show and list, never "Needs you" or "needs the person"; a handed-up one, or one with no Assistant
    running, reads as the person's, as before. #883: past its deadline it stays the Assistant's, said late. TypedAsks'
    real task list on disk; hc and the space's Assistant are faked."""
    run_cmd, add, task = Scheduled.run_cmd, Scheduled.add, Scheduled.task
    edit, caller_now, ask, store_key = TypedAsks.edit, TypedAsks.caller_now, TypedAsks.ask, TypedAsks.store_key

    def setUp(self):
        TypedAsks.setUp(self)
        import shepherdr_task.home as home
        self.running = True
        # its worker idle at its typed ask, as view reads it from hc (output.view's typed-ask override)
        c, real = self.commands, self.commands.view

        def view(s, t, live=None, helpers=()):
            v = real(s, t, [], ())
            for k in ("stopped_by", "stopped_why", "stopped_at", "stopped_turns"):
                v.pop(k, None)
            return {**v, "status": "needs", "needs": "reply", "why": t["ask"]["q"], "status_text": "Needs you"}
        for p in (self.mock.patch.object(home, "assistant_in", lambda space: "t-assistant" if self.running and space else None),
                  self.mock.patch.object(c, "view", view)):
            p.start()
            self.addCleanup(p.stop)
        self.edit(space="sp1")  # started in its space, as every running task is
        self.ask("Merge it, or one targeted fix?", choice=["Merge", "One targeted fix"])

    def shown(self):
        out = self.io.StringIO()
        with self.redirect(out):
            self.commands.cmd_show(self.argparse.Namespace(folder=self.folder, json=False, id=self.ref, evidence=False))
        return out.getvalue()

    def listed(self):
        out = self.io.StringIO()
        with self.redirect(out):
            self.commands.cmd_list(self.argparse.Namespace(folder=self.folder, json=False, all=False, archived=False))
        return out.getvalue()

    def test_the_assistants_wait_reads_as_the_assistants(self):
        show, lst = self.shown(), self.listed()
        for text in (show, lst):
            self.assertNotIn("Needs you", text)
            self.assertNotIn("needs the person", text)
            self.assertIn("With Shepherdr", text)
        self.assertIn("the Assistant is on it: Merge it, or one targeted fix?", show)
        got = self.run_cmd(self.commands.cmd_show, id=self.ref, evidence=False)
        self.assertEqual((got["status"], got["status_text"], got["owner"]), ("needs", "With Shepherdr", "assistant"))

    def test_a_handed_up_wait_is_the_persons(self):
        t = self.task(self.ref)
        self.edit(wait={**t["wait"], "up": {"at": 1, "what": "Merge it?", "lead": t["wait"]["id"]}})
        self.assertIn("needs the person: Merge it, or one targeted fix?", self.shown())
        self.assertIn("Needs you", self.listed())

    def test_past_its_deadline_it_stays_the_assistants_said_late(self):
        """#883: Late after makes a wait late, a stall, never the person's"""
        t = self.task(self.ref)
        self.edit(wait={**t["wait"], "deadline": 1})
        show, lst = self.shown(), self.listed()
        self.assertIn("the Assistant is on it, late: Merge it, or one targeted fix?", show)
        for text in (show, lst):
            self.assertNotIn("needs the person", text)
            self.assertNotIn("Needs you", text)
            self.assertIn("With Shepherdr · late", text)
        got = self.run_cmd(self.commands.cmd_show, id=self.ref, evidence=False)
        self.assertEqual((got["status_text"], got["owner"], got["late"]), ("With Shepherdr · late", "assistant", True))

    def news_now(self):
        """what the news pass reads of the task now (news_state: its view, event and stall)"""
        import shepherdr_task.news as news
        with self.mock.patch.object(news, "view", self.commands.view):
            with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s:
                return news.news_state(s, s.find(self.ref), [])

    def test_late_it_nudges_its_assistant_once_per_wait(self):
        """#883: past its Late after its Assistant is nudged: one stall line on the news path (the same mark is told
        once), never the person. On time, or handed up, no nudge."""
        import shepherdr_task.news as news
        t = self.task(self.ref)
        self.assertEqual(self.news_now()[1:], ("waiting", None))
        self.edit(wait={**t["wait"], "deadline": 1})
        _, event, stall = self.news_now()
        self.assertEqual(event, "waiting")
        self.assertEqual(stall, (f"late-wait:{t['wait']['id']}:{t['wait'].get('gen', 1)}", news.LATE_WAIT))
        self.assertIn("hand it up with shepherdr-task alert", stall[1])
        self.edit(wait={**t["wait"], "deadline": 1, "up": {"at": 2, "what": "Merge it?", "lead": t["wait"]["id"]}})
        self.assertIsNone(self.news_now()[2])

    def test_with_no_assistant_running_it_is_the_persons(self):
        t = self.task(self.ref)
        self.edit(wait={**t["wait"], "deadline": 1})
        self.running = False
        self.assertIn("needs the person", self.shown())
        self.assertIn("Needs you", self.listed())

    def test_a_home_space_s_wait_is_everything_s_assistant_s(self):
        """Layer 10d part 6 (Feedback 0cae0bc0ae, 90e1209ddc): a task in this machine's own ~ space tells its news to
        Everything's Assistant beside it, so that Assistant owns its wait: With Shepherdr, never Needs you, though no
        Assistant runs in the ~ space itself. With Everything's stopped too, it is the person's."""
        import shepherdr_task.home as home
        import shepherdr_task.launch as launch
        from shepherdr_task.layout import work_home
        here = [{"id": "home", "folder": work_home()}, {"id": "tilde", "folder": work_home()}]
        self.edit(space="tilde")
        everything = [True]
        for p in (self.mock.patch.object(launch, "core_spaces", lambda: here),
                  self.mock.patch.object(home, "assistant_in", lambda space: "t-every" if space == "home" and everything[0] else None)):
            p.start()
            self.addCleanup(p.stop)
        show, lst = self.shown(), self.listed()
        self.assertIn("the Assistant is on it: Merge it, or one targeted fix?", show)
        self.assertNotIn("Needs you", lst)
        self.assertIn("With Shepherdr", lst)
        everything[0] = False
        self.assertIn("needs the person", self.shown())
        self.assertIn("Needs you", self.listed())

    def test_a_settled_hand_up_is_back_with_the_assistant(self):
        # the Assistant answered: its record keeps the hand-up settled, the wait not the person's
        t = self.task(self.ref)
        self.edit(wait={**t["wait"], "up": {"at": 1, "what": "x", "lead": t["wait"]["id"], "settled": 2, "by": "answer"}})
        self.assertIn("the Assistant is on it", self.shown())

    def test_the_seams_it_relies_on(self):
        """dmalis/shepherdr#799's seams in upstream's code: show and list word each view through it, show's why line is
        its, and the wait helpers and the Assistant lookup it reads keep their names and arguments."""
        import inspect
        import shepherdr_task.home as home
        import shepherdr_task.output as output
        import shepherdr_task.wait_record as wr
        src = __import__("cmdspace").source()
        self.assertIn("v = assistant_wait.word(t, view(s, t, mine, helpers), on)", src)
        self.assertIn("v = assistant_wait.word(t, view(s, t, live), assistant_wait.assistants())", src)
        self.assertIn("text.append(assistant_wait.why_line(v))", src)
        self.assertNotIn('f"needs the person: {v[\'why\']}"', src)
        self.assertEqual(list(inspect.signature(home.assistant_in).parameters), ["space"])
        self.assertEqual(list(inspect.signature(wr.inferred).parameters), ["v"])
        self.assertEqual(list(inspect.signature(wr.open_wait).parameters), ["t"])
        self.assertIn('word = v.get("status_text") or v["state"]', inspect.getsource(output.line))


class PausedSaysWhy(unittest.TestCase):
    """dmalis/shepherdr#1098: a paused schedule says who paused it (you, an agent, its space, a provider's limit or
    failure), since when and what resumes it; a plan limit's stop past its reset is rechecked by the scheduler and lifts
    by itself unless a newer limit stop blocks it, which it then names. ProviderStopKept's store, agents and clock."""
    setUp, schedule, stored, said = ProviderStopKept.setUp, ProviderStopKept.schedule, ProviderStopKept.stored, ProviderStopKept.said
    run_cmd, tick_at, task = Scheduled.run_cmd, Scheduled.tick_at, Scheduled.task
    agent, stopped_pass, cut, change = Next32.agent, Next32.stopped_pass, Next32.cut, Next32.change
    auto, round = Schedules32.auto, Schedules32.round
    LIMIT, HOUR, T0 = ProviderStopKept.LIMIT, ProviderStopKept.HOUR, ProviderStopKept.T0
    MIN = 60000

    def three_pm_after(self, ms):
        """The plan's own words say "resets 3pm": the next 15:00 on this machine's clock after the stop."""
        d = datetime.datetime.fromtimestamp(ms / 1000).replace(hour=15, minute=0, second=0, microsecond=0)
        if d.timestamp() * 1000 <= ms:
            d += datetime.timedelta(days=1)
        return int(d.timestamp() * 1000)

    def limited(self, paused_first=False):
        """A two-hourly schedule whose run (APP-1) hits Claude Code's plan limit at T0."""
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.clock = self.T0
        self.auto("run-now", id=a["ref"])
        if paused_first:
            self.auto("pause", id=a["ref"])
        self.agent("idle")
        self.stopped_pass(self.cut(self.LIMIT))
        self.assertEqual(self.stored()["provider_stop"]["by"], "limit")
        return a

    def test_a_plan_limit_lifts_by_itself_after_its_reset_and_runs_again(self):
        a = self.limited()
        reset = self.three_pm_after(self.T0)
        v = self.auto("show", id=a["ref"])
        self.assertEqual((v["pause"]["by"], v["pause"]["reset"]), ("limit", reset))
        clock = datetime.datetime.fromtimestamp(reset / 1000).strftime("%a %b %d %H:%M")
        self.assertIn(f"Resumes by itself after {clock}", self.said("show", id=a["ref"]))
        self.assertEqual(self.round(reset - self.MIN), [], "it ran before its plan's limit reset")
        self.assertTrue(self.stored().get("provider_stop"))
        self.round(reset + self.MIN)  # the scheduler's recheck after the reset
        stored = self.stored()
        self.assertNotIn("provider_stop", stored)
        self.assertFalse(stored["paused"])
        self.assertEqual(stored["resumed"]["reset"], reset)
        self.assertIn("Resumed: by itself", self.said("show", id=a["ref"]))
        self.assertIsNone(self.auto("show", id=a["ref"])["pause"])
        self.round(stored["next_run"] + 1)
        self.assertEqual(self.started, ["APP-1", "APP-2"], "it didn't run again after its limit reset")

    def test_a_newer_limit_stop_after_the_reset_keeps_it_and_says_so(self):
        a = self.limited()
        reset = self.three_pm_after(self.T0)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:  # another task on Claude Code hit it again
            s.data["tasks"].append({"id": 9, "title": "Other work", "state": "running", "stopped_by": "limit",
                                    "stopped_why": "Out of allowance", "stopped_at": reset + 5 * self.MIN,
                                    "agents": [{"agent": "claude"}]})
            s.dirty = True
        self.assertEqual(self.round(reset + 10 * self.MIN), [])
        self.assertTrue(self.stored().get("provider_stop"))
        self.assertTrue(self.stored()["paused"])
        pause = self.auto("show", id=a["ref"])["pause"]
        self.assertEqual(pause["still"]["title"], "Other work")
        self.assertIn("Still blocked: Claude Code's limit stopped Other work again", pause["resumes"])

    def test_a_pause_of_yours_from_before_the_limit_stays_after_its_reset(self):
        import shepherdr_task.launch_gate as lg
        with self.mock.patch.object(lg, "person", lambda args=None: True):
            a = self.limited(paused_first=True)
        reset = self.three_pm_after(self.T0)
        self.round(reset + self.MIN)
        stored = self.stored()
        self.assertNotIn("provider_stop", stored)
        self.assertTrue(stored["paused"], "the reset lifted the person's own pause")
        pause = self.auto("show", id=a["ref"])["pause"]
        when = datetime.datetime.fromtimestamp(self.T0 / 1000).strftime("%a %b %d %H:%M")
        self.assertEqual((pause["by"], pause["words"]), ("you", f"Paused by you since {when}"))

    def test_a_sign_out_never_lifts_by_itself(self):
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        self.schedule(paused=True, provider_stop={"at": self.T0, "by": "error", "why": "Signed out", "agent": "claude"})
        self.round(self.T0 + 30 * 24 * self.HOUR)
        self.assertTrue(self.stored().get("provider_stop"))
        pause = self.auto("show", id=a["ref"])["pause"]
        self.assertEqual((pause["by"], pause["resumes"]), ("provider", "Resume once its provider works again"))

    def test_an_older_lists_limit_marker_lifts_after_the_date_it_named(self):
        """As the audit found: paused Nov 29 by a limit that reset Dec 1, an older version's marker only."""
        a = self.auto("add", title="Validate", prompt="x", when="every 2 hours")
        nov29 = int(datetime.datetime(2026, 11, 29, 10, 0).timestamp() * 1000)
        self.schedule(paused=True, last_error={"at": nov29, "kind": "provider",
                                               "message": "Paused after the provider stopped a run. Out of allowance until Dec 1"})
        dec1 = int(datetime.datetime(2026, 12, 1).timestamp() * 1000)
        self.assertEqual(self.auto("show", id=a["ref"])["pause"]["reset"], dec1)
        self.round(dec1 - self.MIN)
        self.assertTrue(self.stored()["paused"])
        self.round(dec1 + 4 * 24 * self.HOUR)
        self.assertFalse(self.stored()["paused"])
        self.assertNotIn("last_error", self.stored())

    def test_who_paused_it_and_since_when(self):
        import shepherdr_task.launch_gate as lg
        a = self.auto("add", title="Nightly sweep", prompt="x", when="every 2 hours")
        when = datetime.datetime.fromtimestamp(self.T0 / 1000).strftime("%a %b %d %H:%M")
        self.clock = self.T0
        with self.mock.patch.object(lg, "person", lambda args=None: False):
            self.auto("pause", id=a["ref"])
        self.assertIn(f"Paused by an agent since {when}", self.said("show", id=a["ref"]))
        with self.mock.patch.object(lg, "person", lambda args=None: True):
            self.auto("pause", id=a["ref"])
        self.assertEqual(self.auto("show", id=a["ref"])["pause"]["words"], f"Paused by you since {when}")
        self.schedule(paused_by=None)  # a pause from before causes were kept
        self.assertEqual(self.auto("show", id=a["ref"])["pause"]["by"], "unknown")
        self.assertIn("cause unknown", self.said("list", all=False))
        self.schedule(paused=False, space_paused=True, space_pause_at=self.T0)
        pause = self.auto("show", id=a["ref"])["pause"]
        self.assertEqual((pause["by"], pause["words"]), ("space", f"Stopped with its space since {when}"))
        # dmalis/shepherdr#1119: Archive or Remove's stop (or one from before who stopped it was kept) lifts by itself
        self.assertIn("Runs again by itself once the scheduler sees its space live", pause["resumes"])
        self.schedule(space_pause_by="hand")
        pause = self.auto("show", id=a["ref"])["pause"]
        self.assertEqual(pause["words"], f"Stopped with its space by hand since {when}")
        self.assertIn("if the space is open, Resume checks it", pause["resumes"])

    def test_reset_words_read_as_times(self):
        from shepherdr_task.provider_stop import reset_at
        at = int(datetime.datetime(2026, 11, 29, 10, 0).timestamp() * 1000)
        ms = lambda *d: int(datetime.datetime(*d).timestamp() * 1000)
        for words, want in (("Out of allowance until 4pm", ms(2026, 11, 29, 16)), ("Out of allowance until 9am", ms(2026, 11, 30, 9)),
                            ("Out of allowance until Dec 1", ms(2026, 12, 1)), ("Out of allowance until 1 Dec 5:30am", ms(2026, 12, 1, 5, 30)),
                            ("Out of allowance until Monday 9:00", ms(2026, 11, 30, 9)), ("Out of allowance until Jan 2", ms(2027, 1, 2)),
                            ("Out of allowance until 12am", ms(2026, 11, 30)), ("Out of allowance", None), ("Out of allowance until soon", None)):
            self.assertEqual(reset_at(words, at), want, words)
