"""Archived tasks leave the live list file (dmalis/shepherdr#821): a folder's task list stays small however many tasks
are done. A done task's long texts (its brief, reviews, pull request text, details...) live in the archive beside the
list, and an archived Done task leaves the list whole; every reader still gets each task whole through the Store.

A real throwaway task list on disk (Scheduled's setUp in test_shepherdr_task: a throwaway store and git repo); only
hc, agents and the clock are faked."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import test_shepherdr_task as base

DAY = 86400000
NOW = int(time.time() * 1000)
BRIEF = "Do the thing carefully. " * 200            # ~5 KB, like a real brief
REVIEWS = [{"result": "passed", "findings": "Nothing at or above blocker. " * 40, "at": 1}]
PR_BODY = "What changed and why. " * 100


def whole(n, done_at, merged_at=None):
    t = {"id": n, "title": f"Task number {n}", "state": "done", "mode": "here", "created": done_at - DAY,
         "done_at": done_at, "agents": [{"address": f"t{n}", "agent": "claude", "at": 1}], "summary": f"Did {n}",
         "prompt": f"{BRIEF} ({n})", "reviews": REVIEWS, "pr_body": PR_BODY, "details": f"- did {n}\n" * 30,
         "pr": {"number": 1000 + n, "repo": "o/r", "url": f"https://github.com/o/r/pull/{1000 + n}"}}
    if merged_at:
        t.update(merged=True, landings=[{"head": "a" * 40, "base": "main", "review": "passed", "by": "shepherdr",
                                         "at": merged_at}])
    return t


class Archive(unittest.TestCase):
    run_cmd, add, task = base.Scheduled.run_cmd, base.Scheduled.add, base.Scheduled.task

    def setUp(self):
        base.Scheduled.setUp(self)
        import shepherdr_task.archive as archive
        import shepherdr_task.analytics as analytics
        self.archive, self.analytics = archive, analytics
        self.events = []
        for p in (mock.patch.object(archive, "busy_task_keys", lambda: set()),
                  mock.patch.object(analytics, "is_on", lambda: True),
                  mock.patch.object(analytics, "record", lambda e, at=None, **f: self.events.append((e, f)))):
            p.start()
            self.addCleanup(p.stop)
        self.add("First", here=True)
        self.old = list(range(2, 302))      # done a month ago: past Archive Done after (a week)
        self.recent = list(range(302, 402))  # done yesterday: still in the list, as Done
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["tasks"] += [whole(n, NOW - 30 * DAY) for n in self.old]
            s.data["tasks"] += [whole(n, NOW - DAY) for n in self.recent]
            s.data["next"] = 402
            s.dirty = True
        self.path = s.path

    def size(self):
        return os.path.getsize(self.path)

    def live(self):
        with open(self.path) as f:
            return {t["id"]: t for t in json.load(f)["tasks"]}

    def archive_pass(self):
        report = {}
        self.archive.archive_pass(report)
        return report

    def test_hundreds_of_done_tasks_leave_a_small_list_and_every_reader_finds_each_whole(self):
        held = len(json.dumps([whole(n, 0) for n in self.old + self.recent]))   # what the tasks hold, whole: ~3.7 MB
        self.assertLess(self.size(), held / 20)  # done ones keep only a light row, from their first save
        report = self.archive_pass()
        self.assertEqual(len(report["archived"]), len(self.old))
        self.assertLess(self.size(), held / 100)  # only the 100 recent ones' rows are left
        live = self.live()
        self.assertFalse(set(self.old) & set(live))  # archived Done tasks left the list
        self.assertEqual(sorted(live), [1] + self.recent)
        r = live[self.recent[0]]
        self.assertEqual((r["title"], r["state"], r["summary"], r["pr"]["number"]),
                         (f"Task number {self.recent[0]}", "done", f"Did {self.recent[0]}", 1000 + self.recent[0]))
        self.assertNotIn("prompt", r)
        # nothing was said removed (analytics)
        self.assertNotIn("task.removed", [e for e, _ in self.events])

        # the Store: each one whole, by its key and by its title (a mention)
        for n in (self.old[0], self.old[-1], self.recent[0]):
            t = self.task(n)
            self.assertEqual((t["prompt"], t["reviews"], t["pr_body"]), (f"{BRIEF} ({n})", REVIEWS, PR_BODY))
            self.assertEqual(self.task(f"Task number {n}")["id"], n)
        self.assertTrue(self.task(self.old[0])["archived"])

        # list --archived lists every one; the plain list counts them
        v = self.run_cmd(self.commands.cmd_list, all=False, archived=True)
        self.assertEqual(sorted(x["id"] for x in v["tasks"]), self.old)
        v = self.run_cmd(self.commands.cmd_list, all=False, archived=False)
        self.assertEqual(v["archived"], len(self.old))
        self.assertEqual(sorted(x["id"] for x in v["tasks"]), [1] + self.recent)

        # show
        v = self.run_cmd(self.commands.cmd_show, id=str(self.old[5]))
        self.assertEqual((v["id"], v["title"]), (self.old[5], f"Task number {self.old[5]}"))

        # feedback ties
        from shepherdr_task import feedback_tie
        with mock.patch.object(self.store_mod, "store_files", lambda folder=None: [self.path]):
            here = feedback_tie.tasks_here()
        self.assertEqual(here[f"APP-{self.old[0]}"]["archived"], True)
        self.assertEqual(here[f"APP-{self.recent[0]}"]["state"], "done")

        # safe to run twice: nothing moves, nothing is lost
        before = self.size()
        self.assertEqual(self.archive_pass(), {})
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.dirty = True
        self.assertEqual(sorted(x["id"] for x in self.run_cmd(self.commands.cmd_list, all=False, archived=True)["tasks"]), self.old)
        self.assertLess(abs(self.size() - before), 200)

    def test_unarchive_brings_it_back_whole(self):
        self.archive_pass()
        n = self.old[3]
        self.run_cmd(self.commands.cmd_unarchive, id=str(n))
        self.assertIn(n, self.live())
        t = self.task(n)
        self.assertNotIn("archived", t)
        self.assertEqual(t["prompt"], f"{BRIEF} ({n})")
        self.assertNotIn(n, [x["id"] for x in self.run_cmd(self.commands.cmd_list, all=False, archived=True)["tasks"]])
        # reopened, it is a whole task in the list again
        self.run_cmd(lambda a: self.commands.cmd_state(a, "reopen"), id=str(n))
        self.assertEqual(self.live()[n]["prompt"], f"{BRIEF} ({n})")

    def test_a_change_to_an_archived_task_is_kept(self):
        self.archive_pass()
        n = self.old[7]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(n)["summary"] = "Changed later"
            s.dirty = True
        t = self.task(n)
        self.assertEqual((t["summary"], t["prompt"], bool(t["archived"])), ("Changed later", f"{BRIEF} ({n})", True))

    def test_removing_a_done_task_removes_what_it_kept_apart(self):
        n = self.recent[0]
        self.run_cmd(self.commands.cmd_rm, id=str(n))
        with self.assertRaises(self.Fail):
            self.task(n)
        left = [f for _, _, fs in os.walk(os.path.dirname(self.path)) for f in fs if f == f"{n}.json"]
        self.assertEqual(left, [])

    def test_the_daily_note_sees_a_task_archived_since(self):
        from shepherdr_task import daily_note, switch_offer
        y = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)
        y_ms = int(time.mktime(y.timetuple()) * 1000)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            t = s.find(self.old[0])
            t.update(done_at=y_ms, merged=True, landings=[{"head": "a" * 40, "review": "passed", "by": "shepherdr", "at": y_ms}])
            t["archived"] = NOW
            s.dirty = True
        self.assertNotIn(self.old[0], self.live())
        sent = []
        at = int(time.mktime((y + timedelta(days=1)).replace(hour=9, minute=30).timetuple()) * 1000)
        with mock.patch.object(daily_note, "STATE", os.path.join(self.tmp, ".daily-note.json")), \
                mock.patch.object(daily_note, "assistant_for", lambda folder: "t1"), \
                mock.patch.object(switch_offer, "send", lambda addr, event, text, mark: sent.append(text)), \
                mock.patch("shepherdr_task.held_marks.state", lambda ms: {m: "held" for m in ms}), \
                mock.patch.object(self.store_mod, "store_files", lambda folder=None: [self.path]):
            daily_note.daily_pass({}, at=at)
        self.assertEqual(len(sent), 1)
        self.assertIn(f"Task number {self.old[0]}", sent[0])

    def test_a_crash_between_the_two_writes_loses_nothing(self):
        """The archive is written before the list: a save that fails at the list keeps every task whole."""
        from shepherdr_task import durable
        real = durable.step

        def fail(name, path):
            if name == "replace" and path == self.path:
                raise OSError(28, "No space left on device")
            real(name, path)
        with mock.patch.object(durable, "step", fail):
            with self.assertRaises(durable.NotSaved):
                self.archive_pass()
        for n in (self.old[0], self.recent[0]):
            self.assertEqual(self.task(n)["prompt"], f"{BRIEF} ({n})")
        self.archive_pass()
        self.assertEqual(self.task(self.old[0])["prompt"], f"{BRIEF} ({self.old[0]})")
        self.assertNotIn(self.old[0], self.live())


    def fail_list_write(self):
        from shepherdr_task import durable
        real = durable.step

        def fail(name, path):
            if name == "replace" and path == self.path:
                raise OSError(28, "No space left on device")
            real(name, path)
        return mock.patch.object(durable, "step", fail)

    def archived_listed(self):
        return sorted(x["id"] for x in self.run_cmd(self.commands.cmd_list, all=False, archived=True)["tasks"])

    def test_a_failed_unarchive_keeps_the_task_archived_and_whole(self):
        self.archive_pass()
        n = self.old[3]
        with self.fail_list_write(), self.assertRaises(self.store_mod.durable.NotSaved):
            self.run_cmd(self.commands.cmd_unarchive, id=str(n))
        t = self.task(n)
        self.assertTrue(t["archived"])
        self.assertEqual(t["prompt"], f"{BRIEF} ({n})")
        self.assertIn(n, self.archived_listed())
        self.run_cmd(self.commands.cmd_unarchive, id=str(n))   # tried again, it comes back whole
        self.assertNotIn("archived", self.task(n))
        self.assertEqual(self.task(n)["prompt"], f"{BRIEF} ({n})")

    def test_a_removed_task_whose_file_cant_be_removed_stays_removed(self):
        self.archive_pass()
        n = self.old[4]
        real = os.remove

        def stuck(p, *a, **k):
            if os.sep + ".archive" + os.sep in str(p):
                raise PermissionError(13, "Permission denied")
            return real(p, *a, **k)
        with mock.patch.object(os, "remove", stuck):
            self.run_cmd(self.commands.cmd_rm, id=str(n))
        with self.assertRaises(self.Fail):
            self.task(n)
        self.assertNotIn(n, self.archived_listed())
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.dirty = True   # a later save lets the leftover file go
        self.assertFalse(os.path.exists(self.store_mod.archive_file(self.path, n)))

    def test_a_move_cut_between_its_steps_loses_nothing(self):
        self.archive_pass()
        for name in ("live_agents", "live_helpers"):   # its tasks' tabs, retagged under the new name: none here
            p = mock.patch.object(self.store_mod, name, lambda key: [])
            p.start()
            self.addCleanup(p.stop)
        moved = self.folder + "-moved"
        os.rename(self.folder, moved)
        real = os.replace

        def cut(src, dst, *a, **k):
            if src == self.path:
                raise OSError(28, "No space left on device")
            return real(src, dst, *a, **k)
        with mock.patch.object(os, "replace", cut), self.assertRaises(OSError):
            with self.store_mod.Store(self.store_mod.locate(moved)):
                pass
        with self.store_mod.Store(self.store_mod.locate(moved)) as s:   # tried again
            for n in (self.old[0], self.recent[0]):
                self.assertEqual(s.find(n)["prompt"], f"{BRIEF} ({n})")
        self.folder = moved
        with self.store_mod.Store(self.store_mod.locate(moved)) as s:
            self.assertEqual(s.find(self.recent[1])["prompt"], f"{BRIEF} ({self.recent[1]})")
            self.assertEqual(s.find(self.old[1])["prompt"], f"{BRIEF} ({self.old[1]})")

    def test_a_task_waiting_on_an_archived_one_that_didnt_merge_still_waits(self):
        from shepherdr_task import queues
        n = self.old[0]   # ended without merging
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(1).update(state="queued", after=[n])
            for m in (n, self.old[1]):
                s.find(m)["closed_unmerged"] = True
            s.dirty = True
        self.archive_pass()
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            self.assertTrue(s.find(n)["archived"])
            self.assertEqual(queues.waiting_for(s, s.find(1)), [n])
        # from another folder, by its key
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            pre, m = s.prefix, self.old[1]
        self.archive_pass()
        x = {"prefix": pre, "id": m, "ref": f"{pre}-{m}", "machine": None}
        self.assertEqual(queues.ext_state(x), "done")
        self.assertTrue(x.get("unlanded"))

    def test_a_closed_question_still_to_tell_keeps_its_task_in_the_list(self):
        n = self.old[2]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(n)["ask_closed"] = {"id": "q1", "at": 1}
            s.dirty = True
        self.archive_pass()
        self.assertIn(n, self.live())
        self.assertTrue(self.task(n)["archived"])

    def test_an_archived_tasks_question_is_still_found(self):
        from shepherdr_task import ask_wait
        n = self.old[2]
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(n)["ask"] = {"id": "q9", "outcome": "closed", "at": 1}
            s.dirty = True
        self.archive_pass()
        self.assertNotIn(n, self.live())
        with mock.patch.object(self.store_mod, "store_files", lambda folder=None: [self.path]):
            key, t, a = ask_wait.find("q9")
        self.assertEqual((t["id"], a["outcome"]), (n, "closed"))

    def test_triage_sees_an_archived_fix(self):
        from shepherdr_task import triage_fix
        self.archive_pass()
        self.assertIn(self.old[0], [t["id"] for t in triage_fix.store_tasks(self.folder)])

    def test_a_missing_file_keeps_its_rows_reference(self):
        n = self.recent[0]
        f = self.store_mod.archive_file(self.path, n)
        with open(f) as fh:
            saved = fh.read()
        os.remove(f)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(self.recent[1])["summary"] = "a change elsewhere"
            s.dirty = True
        self.assertTrue(self.live()[n].get("in_archive"))
        with open(f, "w") as fh:
            fh.write(saved)
        self.assertEqual(self.task(n)["prompt"], f"{BRIEF} ({n})")

    def test_an_unchanged_open_writes_nothing(self):
        self.archive_pass()
        from shepherdr_task import durable
        wrote = []
        real = durable.replace
        with mock.patch.object(durable, "replace", lambda p, *a, **k: (wrote.append(p), real(p, *a, **k))[1]):
            self.run_cmd(self.commands.cmd_list, all=False, archived=False)
            self.run_cmd(self.commands.cmd_list, all=False, archived=True)
            with self.store_mod.Store(self.store_mod.locate(self.folder)):
                pass
        self.assertEqual(wrote, [])


class SameFieldsInTheService(unittest.TestCase):
    def test_the_service_puts_back_the_same_fields(self):
        """core/tasklists.js puts a done task back together with its own list of what is kept apart: the same as the
        Store's, or the service would show a done task without some of its texts."""
        import re
        import sys
        sys.path.insert(0, base.BIN)
        from shepherdr_task.store import KEPT_APART
        with open(os.path.join(base.ROOT, "core", "tasklists.js")) as f:
            js = re.search(r"export const KEPT_APART = (\[[^\]]*\]);", f.read()).group(1)
        self.assertEqual(json.loads(js), list(KEPT_APART))


if __name__ == "__main__":
    unittest.main()
