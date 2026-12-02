"""The two ports (layer 3b, docs/specs/layers/3b-split-and-ports.md, 6): herdr-core's and GitHub's. The same cases run against the
in-memory adapter (test/memory_ports.py) and against the real one on the flow check's stand-ins for `hc` and `gh`
(test/flow), so each adapter is held to one meaning of each call. The real adapter against a real throwaway core is
opt-in (SHEPHERDR_REAL_CORE=1)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import sys
import unittest
from unittest import mock

import harness
from memory_ports import CAP, MemoryCore, MemoryForge

sys.path.insert(0, os.path.join(harness.ROOT, "mods", "tasks", "bin"))
from shepherdr_task import base, github, github_port, herdr_core_port  # noqa: E402

REPO = "flow/shop"


class CoreCases:
    """What every adapter of the herdr-core port does. `self.core`, with terminals t1 (idle, labelled) and t2 (blocked)."""

    def test_a_terminal_is_found_by_its_address(self):
        self.assertEqual(self.core.terminal("t1")["address"], "t1")
        self.assertIsNone(self.core.terminal("t99"))

    def test_terminals_lists_the_live_ones(self):
        self.assertEqual(sorted(k["address"] for k in self.core.terminals()), ["t1", "t2"])

    def test_status_is_what_the_terminal_reports(self):
        self.assertEqual(self.core.status("t1"), {"state": "idle"})
        self.assertIsNone(self.core.status("t99"))

    def test_labels_are_set_and_removed(self):
        self.assertTrue(self.core.label("t1", {"shepherdr.role": "worker", "shepherdr.task": "T-1"}))
        self.assertEqual(self.core.terminal("t1")["labels"]["shepherdr.role"], "worker")
        self.assertTrue(self.core.label("t1", {"shepherdr.task": None}))
        self.assertNotIn("shepherdr.task", self.core.terminal("t1")["labels"])
        self.assertFalse(self.core.label("t99", {"a": "b"}))

    def test_a_message_goes_to_an_idle_terminal(self):
        self.assertTrue(self.core.send("t1", "hello there"))
        self.assertFalse(self.core.send("t99", "nobody"))

    def test_a_terminal_that_was_killed_is_finished(self):
        self.assertTrue(self.core.kill("t1"))
        self.assertEqual(self.core.terminal("t1")["state"], "finished")
        self.assertIn("t1", [k["address"] for k in self.core.terminals(all=True)])

    def test_a_document_is_refused_at_a_stale_version(self):
        self.assertIsNone(self.core.doc_get("shepherdr.cases"))
        first = self.core.doc_set("shepherdr.cases", {"n": 1}, 0)
        self.assertEqual(first, {"version": 1})
        self.assertEqual(self.core.doc_get("shepherdr.cases")["value"], {"n": 1})
        self.assertIn("error", self.core.doc_set("shepherdr.cases", {"n": 2}, 0))   # the version read was 0: it is 1 now
        self.assertEqual(self.core.doc_set("shepherdr.cases", {"n": 2}, 1), {"version": 2})
        self.assertEqual(self.core.doc_get("shepherdr.cases")["value"], {"n": 2})

    def test_the_machines_are_listed(self):
        self.assertIsInstance(self.core.machines(), list)


class MemoryCoreCases(CoreCases, unittest.TestCase):
    def setUp(self):
        self.core = MemoryCore([{"address": "t1", "status": {"state": "idle"}}, {"address": "t2", "status": {"state": "blocked"}}])

    def test_a_finished_terminal_is_listed_only_when_asked(self):
        self.core.kill("t1")
        self.assertEqual([k["address"] for k in self.core.terminals()], ["t2"])
        self.assertEqual(sorted(k["address"] for k in self.core.terminals(all=True)), ["t1", "t2"])

    def test_it_never_types_into_a_blocked_program(self):
        self.assertFalse(self.core.send("t2", "answer"))
        self.assertEqual(self.core.inbox["t2"], [])

    def test_events_are_a_snapshot_then_each_change_in_order(self):
        self.core.label("t1", {"a": "b"})
        self.core.send("t1", "hi")
        got = list(self.core.events())
        self.assertEqual([e["event"] for e in got], ["snapshot", "added", "added", "labels", "sent"])
        self.assertEqual([e["event"] for e in self.core.events(terminal="t1")], ["snapshot", "added", "labels", "sent"])

    def test_an_execs_output_is_cut_where_herdr_core_cuts_it_and_says_so(self):
        """#820: a task list over 8 MiB never reads whole, and is never taken for whole."""
        core = MemoryCore(execs={(None, "cat", "big"): (0, b"x" * (CAP + 1)), (None, "cat", "small"): (0, b"ok\n")})
        big, small = core.exec(["cat", "big"]), core.exec(["cat", "small"])
        self.assertTrue(big["truncated"])
        self.assertEqual(len(big["stdout"]), CAP)
        self.assertEqual((small["stdout"], small["truncated"]), ("ok\n", False))
        self.assertIsNone(core.exec(["cat", "none"]))


class InThrowaway:
    def use(self, th):
        """This process as the throwaway's own: its env, and the session name shepherdr_task read when it was imported."""
        gh = os.path.join(th.bin, "gh")
        for p in (mock.patch.dict(os.environ, th.env()), mock.patch.object(base, "SESSION", th.session),
                  mock.patch.object(base, "GH", gh), mock.patch.object(github, "GH", gh),
                  mock.patch.object(github, "STORE", th.store)):
            p.start()
            self.addCleanup(p.stop)


class HcCoreCases(InThrowaway, CoreCases, unittest.TestCase):
    """The real adapter, on the flow check's stand-in for hc (nothing real runs; every call is logged)."""

    def setUp(self):
        self.th = harness.Throwaway(name="p")
        self.addCleanup(self.th.close)
        self.th.terminal("t1")
        self.th.terminal("t2", status={"state": "blocked"})
        self.use(self.th)
        self.core = herdr_core_port.HcCore(self.th.session)

    def test_a_message_reaches_the_terminal_as_hc_send_sends_it(self):
        self.core.send("t1", "hello there")
        self.assertEqual([x for x in self.th.sends() if x.get("to") == "t1"][-1]["text"], "hello there")


class FlowGhCases(InThrowaway, unittest.TestCase):
    """GitHub's real adapter, on the flow check's stand-in for gh: a pull request it opened itself."""

    def setUp(self):
        self.th = harness.Throwaway(name="g")
        self.addCleanup(self.th.close)
        repo = self.th.repo(github=True)
        self.use(self.th)   # after the repo: its env then names the fake GitHub's remote
        self.sha = harness.subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True, env=self.th.env()).stdout.strip()
        harness.subprocess.run(["git", "-C", repo, "checkout", "-q", "-b", "feature"], env=self.th.env(), check=True)
        harness.subprocess.run(["git", "-C", repo, "commit", "-q", "--allow-empty", "-m", "work"], env=self.th.env(), check=True)
        harness.subprocess.run(["git", "-C", repo, "push", "-q", "origin", "feature"], env=self.th.env(), check=True)
        self.forge = github_port.GhCli()
        ok, out, err = github_port.gh("pr", "create", "--repo", REPO, "--head", "feature", "--base", "main", "--title", "t", "--body", "b")
        self.assertTrue(ok, err)
        self.number = int(out.rsplit("/", 1)[1])

    def test_a_pull_request_is_viewed_by_its_number_and_its_branch(self):
        by_number = self.forge.pr_view(REPO, self.number, "number,state,headRefName")
        self.assertEqual((by_number["number"], by_number["state"]), (self.number, "OPEN"))
        self.assertIsNone(self.forge.pr_view(REPO, 99, "number"))

    def test_the_open_pull_requests_of_a_branch(self):
        self.assertEqual([p["number"] for p in self.forge.prs(REPO, head="feature")], [self.number])
        self.assertEqual(self.forge.prs(REPO, head="other"), [])

    def test_a_merge_at_another_head_is_refused_and_at_its_head_goes(self):
        ok, why = self.forge.merge(REPO, self.number, "0" * 40)
        self.assertFalse(ok)
        self.assertIn("modified", why)
        view = self.forge.pr_view(REPO, self.number, "headRefOid") or {}
        head = view.get("headRefOid") or json.loads(github_port.gh("pr", "view", str(self.number), "--repo", REPO, "--json", "headRefOid")[1])["headRefOid"]
        self.assertEqual(self.forge.merge(REPO, self.number, head), (True, ""))


class MemoryForgeCases(unittest.TestCase):
    def setUp(self):
        self.forge = MemoryForge(
            prs=[{"repo": REPO, "number": 7, "state": "OPEN", "headRefName": "feature", "headRefOid": "aaa", "baseRefName": "main",
                  "url": "https://github.com/flow/shop/pull/7"}],
            checks={(REPO, "aaa"): [{"name": "check", "status": "completed", "conclusion": "success"}],
                    (REPO, "bbb"): [{"name": "check", "status": "completed", "conclusion": "failure"}],
                    (REPO, "ccc"): [{"name": "check", "status": "in_progress", "conclusion": None}],
                    (REPO, "ddd"): []},
            branches={(REPO, "main"): "aaa", (REPO, "red"): "bbb", (REPO, "run"): "ccc", (REPO, "bare"): "ddd"})

    def test_a_pull_request_is_viewed_by_its_number_and_its_branch(self):
        self.assertEqual(self.forge.pr_view(REPO, 7, "number,state")["state"], "OPEN")
        self.assertEqual(self.forge.pr_view(REPO, "feature", "number")["number"], 7)
        self.assertIsNone(self.forge.pr_view(REPO, 99, "number"))

    def test_the_open_pull_requests_of_a_branch(self):
        self.assertEqual([p["number"] for p in self.forge.prs(REPO, head="feature")], [7])
        self.assertEqual(self.forge.prs(REPO, head="other"), [])

    def test_a_merge_goes_only_at_the_head_it_was_asked_about(self):
        self.assertFalse(self.forge.merge(REPO, 7, "zzz")[0])
        self.assertEqual(self.forge.pr_view(REPO, 7, "state")["state"], "OPEN")
        self.assertEqual(self.forge.merge(REPO, 7, "aaa"), (True, ""))
        self.assertEqual(self.forge.pr_view(REPO, 7, "state")["state"], "MERGED")
        self.assertFalse(self.forge.merge(REPO, 7, "aaa")[0])   # no second time

    def test_a_base_is_red_pending_green_or_has_no_checks(self):
        states = {b: self.forge.base(REPO, b)["state"] for b in ("main", "red", "run", "bare")}
        self.assertEqual(states, {"main": "green", "red": "red", "run": "pending", "bare": "none"})

    def test_when_githubs_request_limit_ran_out_nothing_answers(self):
        self.forge.limited = True
        self.assertIsNone(self.forge.pr_view(REPO, 7, "number"))
        self.assertIsNone(self.forge.prs(REPO))
        self.assertIsNone(self.forge.base(REPO, "main"))
        self.assertFalse(self.forge.merge(REPO, 7, "aaa")[0])


class CheckStateWords(unittest.TestCase):
    def test_red_beats_pending_beats_green(self):
        run, ok, bad = ({"status": "in_progress", "conclusion": None}, {"status": "completed", "conclusion": "success"},
                        {"status": "completed", "conclusion": "failure"})
        cases = [([], "none"), ([ok], "green"), ([ok, run], "pending"), ([run, bad], "red"), ([ok, bad], "red")]
        for found, want in cases:
            self.assertEqual(github_port.check_state(found), want, found)


if __name__ == "__main__":
    unittest.main()
