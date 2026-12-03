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
AUTHOR = "1+dev@users.noreply.github.com"   # a merge always names its commit's author (dmalis/shepherdr#889)


class CoreCases:
    """What every adapter of the herdr-core port does. `self.core`, with terminals t1 (idle, labelled) and t2 (blocked)."""

    def test_a_terminal_is_found_by_its_address(self):
        self.assertEqual(self.core.terminal("t1")["address"], "t1")
        self.assertIsNone(self.core.terminal("t99"))

    def test_terminals_lists_the_live_ones(self):
        self.assertEqual(sorted(k["address"] for k in self.core.terminals()), ["t1", "t2", "t3"])

    def test_a_status_that_is_only_background_work_is_at_rest(self):
        """Claude Code says "working" while only its own background work runs: both adapters say what it really is."""
        self.assertEqual(self.core.status("t3"), {"state": "done", "bg": "1 shell still running"})
        self.assertEqual({k["address"]: k["status"] for k in self.core.terminals()}["t3"], {"state": "done", "bg": "1 shell still running"})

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

    def test_a_refused_write_keeps_the_value_and_version_a_read_gave(self):
        self.core.doc_set("shepherdr.cases", {"items": [1]}, 0)
        got = self.core.doc_get("shepherdr.cases")
        got["value"]["items"].append(2)   # a caller's own copy: never the document
        self.assertIn("error", self.core.doc_set("shepherdr.cases", got["value"], 0))
        again = self.core.doc_get("shepherdr.cases")
        self.assertEqual((again["value"], again["version"]), ({"items": [1]}, 1))

    def test_when_herdr_core_does_not_answer_nothing_is_read_and_no_write_is_taken(self):
        self.core.doc_set("shepherdr.cases", {"n": 1}, 0)
        self.go_down()
        self.assertIsNone(self.core.doc_get("shepherdr.cases"))
        self.assertEqual(self.core.doc_set("shepherdr.cases", {"n": 2}, 1)["error"]["kind"], "unreachable")
        self.assertEqual(self.core.machines(), [])
        self.assertIsNone(self.core.exec(["cat", "small"]))


class MemoryCoreCases(CoreCases, unittest.TestCase):
    def setUp(self):
        self.core = MemoryCore([{"address": "t1", "status": {"state": "idle"}}, {"address": "t2", "status": {"state": "blocked"}},
                                {"address": "t3", "status": {"state": "working", "msg": "1 shell still running"}}])

    def go_down(self):
        self.core.down = True

    def test_a_finished_terminal_is_listed_only_when_asked(self):
        self.core.kill("t1")
        self.assertEqual([k["address"] for k in self.core.terminals()], ["t2", "t3"])
        self.assertEqual(sorted(k["address"] for k in self.core.terminals(all=True)), ["t1", "t2", "t3"])

    def test_it_never_types_into_a_blocked_program(self):
        self.assertFalse(self.core.send("t2", "answer"))
        self.assertEqual(self.core.inbox["t2"], [])

    def test_events_are_each_change_in_order_and_a_gap_says_missed_first(self):
        self.core.label("t1", {"a": "b"})
        self.core.send("t1", "hi")
        self.assertEqual([e["type"] for e in self.core.events()], ["created", "created", "created", "labels", "sent"])
        self.assertEqual([e["type"] for e in self.core.events(terminal="t1")], ["created", "labels", "sent"])
        self.core.forget(3)
        self.assertEqual([e["type"] for e in self.core.events()], ["missed", "labels", "sent"])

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
        self.th.terminal("t3", status={"state": "working", "msg": "1 shell still running"})
        self.use(self.th)
        self.core = herdr_core_port.HcCore(self.th.session)

    def go_down(self):
        """`hc connect` exits with no reply (a refused connection): the API call raises Fail, which the port turns into no answer."""
        p = mock.patch.object(herdr_core_port, "rpc", side_effect=base.Fail("connection refused"))
        p.start()
        self.addCleanup(p.stop)

    def asked(self, method):
        return [c[2] for c in self.th.calls() if c[:2] == ["connect", method]]

    def test_a_truncated_exec_says_so_as_herdr_core_reports_it(self):
        """The same case MemoryCore holds, at the hc boundary: herdr-core's cut output (its `truncated`) is never taken for whole."""
        with mock.patch.dict(os.environ, {"FLOW_EXEC_CAP": "10"}):
            big = self.core.exec(["printf", "x" * 25])
        small = self.core.exec(["printf", "ok"])
        self.assertEqual((big["stdout"], big["truncated"], big["code"]), ("x" * 10, True, 0))
        self.assertEqual((small["stdout"], small["truncated"]), ("ok", False))
        self.assertEqual([p["argv"][0] for p in self.asked("machine.exec")], ["printf", "printf"])

    def test_documents_go_to_doc_get_and_doc_set_by_name_and_version(self):
        self.assertEqual(self.core.doc_set("shepherdr.cases", {"n": 1}, 0), {"version": 1})
        self.core.doc_get("shepherdr.cases")
        self.assertEqual(self.asked("doc.set"), [{"name": "shepherdr.cases", "value": {"n": 1}, "version": 0}])
        self.assertEqual(self.asked("doc.get"), [{"name": "shepherdr.cases"}])

    def test_events_ask_hc_for_json_and_pass_a_missed_record_on_skipping_what_is_not_json(self):
        records = [{"type": "created", "terminal": "t1"}, {"type": "missed"}]
        with mock.patch.dict(os.environ, {"FLOW_EVENTS": json.dumps(records)}):
            got = list(self.core.events())
        self.assertEqual([e["type"] for e in got], ["created", "missed"])
        self.assertIn(["events", "--json"], [c for c in self.th.calls() if c[:1] == ["events"]])

    def test_the_guards_refusal_is_raised_with_its_reason_and_is_no_missing_answer(self):
        with mock.patch.object(herdr_core_port, "guard", side_effect=base.Fail("refused: another session's herdr-core")):
            with self.assertRaises(base.Fail) as e:
                self.core.doc_get("shepherdr.cases")
        self.assertIn("refused", str(e.exception))

    def test_a_message_reaches_the_terminal_as_hc_send_sends_it(self):
        self.core.send("t1", "hello there")
        self.assertEqual([x for x in self.th.sends() if x.get("to") == "t1"][-1]["text"], "hello there")


class ForgeCases:
    """What every adapter of the GitHub port does, with pull request 7 of flow/shop open at head HEAD."""

    def test_a_pull_request_is_viewed_by_its_number(self):
        v = self.forge.pr_view(REPO, self.number)
        self.assertEqual((v["number"], v["state"], v["headRefOid"]), (self.number, "OPEN", self.head))
        self.assertIsNone(self.forge.pr_view(REPO, 99))

    def test_a_merge_goes_only_at_the_head_it_was_asked_about(self):
        ok, err = self.forge.merge(REPO, self.number, "0" * 40, AUTHOR)
        self.assertFalse(ok)
        self.assertIn("modified", err)
        self.assertEqual(self.forge.pr_view(REPO, self.number)["state"], "OPEN")
        self.assertTrue(self.forge.merge(REPO, self.number, self.head, AUTHOR)[0])
        self.assertEqual(self.forge.pr_view(REPO, self.number)["state"], "MERGED")

    def test_a_merge_goes_only_into_the_branch_it_was_decided_for(self):
        # dmalis/shepherdr#882: the destination is read right before the call; another one now is never merged
        ok, err = self.forge.merge(REPO, self.number, self.head, AUTHOR, base="release")
        self.assertFalse(ok)
        self.assertEqual(github_port.moved(err), "main")
        self.assertEqual(self.forge.pr_view(REPO, self.number)["state"], "OPEN")
        self.assertTrue(self.forge.merge(REPO, self.number, self.head, AUTHOR, base="main")[0])
        self.assertEqual(self.forge.pr_view(REPO, self.number)["state"], "MERGED")

    def test_the_pull_request_a_push_runs_githubs_checks_for(self):
        got = self.forge.pr_for_push(REPO, "feature", self.number)
        self.assertEqual(got, {"title": "t", "headRefName": "feature", "baseRefName": "main"})
        self.assertEqual(self.forge.pr_for_push(REPO, "feature", base="main"), got, "the branch's own, none named")
        self.assertEqual(self.forge.pr_for_push(REPO, "feature", base="release"), {}, "none into that base")
        self.assertEqual(self.forge.pr_for_push(REPO, "other"), {})

    def test_a_commits_checks_say_whether_they_were_all_read(self):
        got = self.forge.checks(REPO, self.head)
        self.assertEqual(set(got), {"rows", "whole", "limited"})
        self.assertFalse(got["limited"])
        self.assertIsInstance(got["rows"], list)


class FlowGhCases(InThrowaway, ForgeCases, unittest.TestCase):
    """GitHub's real adapter, on the flow check's stand-in for gh: a pull request it opened itself."""

    def setUp(self):
        self.th = harness.Throwaway(name="g")
        self.addCleanup(self.th.close)
        repo = self.th.repo(github=True)
        self.use(self.th)   # after the repo: its env then names the fake GitHub's remote
        env = self.th.env()
        for args in (("checkout", "-q", "-b", "feature"), ("commit", "-q", "--allow-empty", "-m", "work"),
                     ("push", "-q", "origin", "feature")):
            harness.subprocess.run(["git", "-C", repo, *args], env=env, check=True)
        self.head = harness.subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True, env=env).stdout.strip()
        self.forge = github_port.GhCli()
        ok, out, err = github.gh("pr", "create", "--repo", REPO, "--head", "feature", "--base", "main", "--title", "t", "--body", "b")
        self.assertTrue(ok, err)
        self.number = int(out.rsplit("/", 1)[1])

    def test_the_base_is_read_as_main_breaks_reads_it(self):
        got = self.forge.base(REPO, "main")
        self.assertEqual(set(got), {"commits", "required", "seen_ci"})
        self.assertFalse(got["seen_ci"])    # the stand-in's base has no check on any commit


class MemoryForgeCases(ForgeCases, unittest.TestCase):
    def setUp(self):
        self.number, self.head = 7, "a" * 40
        row = {"name": "check", "status": "COMPLETED", "conclusion": "SUCCESS"}
        self.forge = MemoryForge(prs=[{"repo": REPO, "number": 7, "state": "OPEN", "title": "t", "headRefName": "feature", "headRefOid": self.head,
                                       "baseRefName": "main", "statusCheckRollup": [row]}],
                                 checks={(REPO, self.head): ([row], True), (REPO, "b" * 40): ([row], False)},
                                 bases={(REPO, "main"): {"commits": [{"oid": "c" * 40}], "required": {"check"}, "seen_ci": True}})

    def test_a_partial_read_says_so_and_nothing_read_is_unavailable(self):
        self.assertEqual(self.forge.checks(REPO, "b" * 40)["whole"], False)
        none = self.forge.checks(REPO, "d" * 40)
        self.assertEqual((none["rows"], none["whole"], none["limited"]), ([], False, False))

    def test_the_base_is_what_main_breaks_judges(self):
        self.assertEqual(self.forge.base(REPO, "main")["required"], {"check"})
        self.assertIsNone(self.forge.base(REPO, "other"))

    def test_when_githubs_request_limit_is_out_nothing_answers_and_it_says_so(self):
        self.forge.limited = True
        self.assertIsNone(self.forge.pr_view(REPO, 7))
        self.assertIsNone(self.forge.pr_for_push(REPO, "feature", 7))
        self.assertIsNone(self.forge.base(REPO, "main"))
        self.assertTrue(self.forge.checks(REPO, self.head)["limited"])
        ok, err = self.forge.merge(REPO, 7, self.head, AUTHOR)
        self.assertFalse(ok)
        self.assertTrue(github_port.ghbudget.limited(err))


if __name__ == "__main__":
    unittest.main()
