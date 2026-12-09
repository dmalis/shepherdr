import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import argparse
import contextlib
import io
import json
import os
import unittest
from unittest import mock

import test_task_schedules as ts
from no_base_ci import setUpModule, tearDownModule  # noqa: F401,E402


class WaitForATask(unittest.TestCase):
    """Layer 10d part 6 (Feedback bd96aa3d5b): `shepherdr-task wait-for <another task's key>` waits until that task
    lands or closes, read from its task list (Scheduled's real one on disk), never GitHub. What the waiting worker gets:
    its exit code, the JSON on stdout and the line on stderr, naming the task by its title."""
    run_cmd, add = ts.Scheduled.run_cmd, ts.Scheduled.add

    def setUp(self):  # Scheduled's, then the task waited on
        ts.Scheduled.setUp(self)
        self.ref = self.add("Landing rules")["ref"]
        self.edit(state="ready", pr={"number": 41})

    def edit(self, **kw):
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.find(self.ref).update(kw)
            s.dirty = True

    def wait(self, name=None, timeout=1, folder=None):
        from shepherdr_task.helper_wait import cmd_wait_for
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cmd_wait_for(argparse.Namespace(name=name or self.ref, timeout=timeout, folder=folder))
        return code, json.loads(out.getvalue()), err.getvalue()

    def test_still_open_it_says_wait_again(self):
        import shepherdr_task.task_wait as tw
        with self.mock_sleep(tw):
            code, got, err = self.wait()
        self.assertEqual((code, got["why"], got["state"], got["pr"]), (3, "timeout", "open", 41))
        self.assertIn('"Landing rules" hasn\'t landed in 1 s; it is still ready. Wait again', err)
        self.assertNotIn(self.ref, err)

    def test_landed_it_returns_at_once_to_rebase(self):
        self.edit(state="done", merged=True)
        code, got, err = self.wait()
        self.assertEqual((code, got["why"], got["state"]), (0, "done", "landed"))
        self.assertIn('wait-for: "Landing rules" landed: rebase on its base now.', err)

    def test_an_archived_task_set_aside_in_its_archive_is_closed_as_before_never_unknown(self):
        """A day-old archived Done task leaves the list for its archive (layer 5): wait-for finds it there, closed as an
        archived task always was, never "unknown"."""
        old = int(__import__("time").time() * 1000) - 3 * 24 * 3600 * 1000
        self.edit(state="done", merged=True, archived=old)
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["tasks"].append({"id": 999, "title": "Other", "state": "todo"})
            s.dirty = True
        d = self.store_mod.read_list(self.store_mod.store_path(self.folder)[1])
        self.assertTrue(d.get("archive") and all(t["id"] != int(self.ref.split("-")[-1]) for t in d["tasks"]), "set aside")
        code, got, _ = self.wait()
        self.assertEqual((code, got["why"], got["state"], got["title"]), (4, "gone", "closed", "Landing rules"))

    def test_it_lands_while_waiting(self):
        import shepherdr_task.task_wait as tw
        looks = []

        def sleep(_s):
            looks.append(1)
            if len(looks) == 2:
                self.edit(state="done", merged=True)
        with mock.patch.object(tw.time, "sleep", sleep):
            code, got, _ = self.wait(timeout=60)
        self.assertEqual((code, got["state"], len(looks)), (0, "landed", 2))

    def in_a_terminal(self, answer):
        """The waiting worker's own terminal t26: its pauses are herdr-core's wait on it, answered by answer(seconds)."""
        from shepherdr_task import helper_wait
        waits = []

        def hc(*args):
            if args[0] == "get":
                return None
            waits.append(args)
            return answer(int(args[3]))
        for p in (mock.patch.object(helper_wait, "hc", hc), mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t26"})):
            p.start()
            self.addCleanup(p.stop)
        return waits

    def test_a_message_to_the_waiting_worker_ends_it_at_once(self):
        # dmalis/shepherdr#1144: the person's words, an answer or news end a 9-minute wait well before its limit
        waits = self.in_a_terminal(lambda s: {"ended": False, "reason": "message", "from": None})
        code, got, err = self.wait(timeout=540)
        self.assertEqual((code, got["why"], got["state"], got["messages"]), (3, "message", "open", [{"from": None}]))
        self.assertEqual(waits, [("wait", "t26", "--timeout", "5")])
        self.assertIn('a message for you ended the wait: "Landing rules" hasn\'t landed yet', err)
        self.assertIn("from the person", err)

    def test_with_no_message_it_blocks_up_to_its_limit(self):
        import shepherdr_task.task_wait as tw
        ticks = [0.0]

        def waited(seconds):
            ticks[0] += seconds
            return {"ended": False, "reason": "timeout", "status": "working"}
        self.in_a_terminal(waited)
        got = tw.wait(self.ref, 540, self.folder, clock=lambda: ticks[0], sleep=lambda s: self.fail("slept as well"))
        self.assertEqual((got["why"], ticks[0]), ("timeout", 540))

    def test_closed_without_landing_or_archived_is_gone(self):
        self.edit(state="done", closed_unmerged=True)
        code, got, err = self.wait()
        self.assertEqual((code, got["state"]), (4, "closed"))
        self.assertIn('"Landing rules" closed without landing', err)
        self.edit(state="ready", closed_unmerged=False, archived=True)
        code, got, _ = self.wait()
        self.assertEqual((code, got["state"]), (4, "closed"))

    def test_a_key_no_list_has_is_said(self):
        code, got, err = self.wait(name="NOPE-9")
        self.assertEqual((code, got["state"]), (4, "unknown"))
        self.assertIn("no task list on this machine has that task", err)

    def test_a_reviewer_s_name_still_waits_on_the_terminal(self):
        """the helper names stay wait-for's first use: sd-833-review is never read as a task's key"""
        from shepherdr_task.task_wait import KEY
        from shepherdr_task.launch import HELPER
        for name in ("sd-833-review", "sd-833-review-2", "shop-4-helper"):
            self.assertTrue(HELPER.fullmatch(name), name)
        self.assertTrue(KEY.fullmatch("SD-833") and KEY.fullmatch("shop-4"))
        self.assertFalse(KEY.fullmatch("sd-833-review"))

    def mock_sleep(self, tw):
        return mock.patch.object(tw.time, "sleep", lambda s: None)


if __name__ == "__main__":
    unittest.main()
