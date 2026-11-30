"""Who merges a task that waits for the person (dmalis/shepherdr#274).

- Who is calling comes from the process family (herdr_task/caller.py): a process that descends from herdr-core is an
  agent's, whatever HC_TERMINAL_ID says.
- An agent's accept or merge of a task that waits for the person merges nothing and becomes its card's request
  (herdr_task/merge_ask.py); merges by the task's own Merge setting are unchanged.
- A merged task keeps a receipt: who, by which way, when, which commit.
Run in test_herdr_task.TaskFlow's throwaway git repo and store (its setUp reused, never subclassed); gh never runs."""

import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.join(ROOT, "test"))

from herdr_task import caller, feedback_page, launch, merge_ask, overrides  # noqa: E402
from herdr_task.base import Fail  # noqa: E402
import herdr_task.commands as commands  # noqa: E402
import herdr_task.settings as settings  # noqa: E402
import test_herdr_task  # noqa: E402  (its class reused below, never imported by name: it would run here too)

IN_AGENT_TERMINAL = feedback_page.in_agent_terminal  # before Base.setUp stands one in
WORKER = {"herdr.role": "worker", "herdr.task": "SD-1"}
ASSISTANT = {"herdr.role": "coordinator", "herdr.coordinator.space": "s"}

# a machine's processes: pid -> (ppid, session id, argv[0]'s name)
PROCS = {
    2: (1, 2, "systemd"),
    10: (2, 10, "herdr-core"),          # herdr-core serve
    11: (2, 11, "herdr-core"),          # herdr-core hold: an agent terminal's holder
    20: (11, 20, "zsh"),                # the agent's shell
    21: (20, 20, "claude"),
    22: (21, 20, "herdr-task"),         # an agent's call, HC_TERMINAL_ID unset or not
    23: (1, 20, "herdr-task"),          # double-forked out of the agent's shell: init's child, the shell's session
    30: (2, 30, "sshd"),
    31: (30, 31, "zsh"),                # the person's own shell
    32: (31, 31, "herdr-task"),
    40: (2, 40, "bun"),                 # Shepherdr's service
    41: (40, 40, "herdr-task"),         # the app's call, run by the service
    50: (51, 50, "loop"), 51: (50, 50, "loop"),
}


class FromTheFamily(unittest.TestCase):
    def test_a_call_that_descends_from_herdr_core_is_an_agent_s(self):
        for pid in (20, 21, 22):
            self.assertTrue(caller.from_agent(pid, PROCS), pid)

    def test_one_that_left_its_parent_still_has_the_terminal_s_session(self):
        self.assertTrue(caller.from_agent(23, PROCS))

    def test_the_person_s_shell_and_the_service_s_calls_are_not_an_agent_s(self):
        for pid in (2, 30, 31, 32, 40, 41):
            self.assertFalse(caller.from_agent(pid, PROCS), pid)
        # pid itself isn't counted: the service's peer lookup never names herdr-core as its own caller
        self.assertFalse(caller.from_agent(10, PROCS))

    def test_what_can_t_be_told_is_an_agent_s(self):
        """the reviewer's finding: a process it can't read, a loop or a broken chain is never taken for the person"""
        self.assertTrue(caller.from_agent(999, PROCS))
        self.assertTrue(caller.from_agent(50, PROCS))
        self.assertTrue(caller.from_agent(60, {60: (61, 60, "zsh")}))   # its parent can't be read
        self.assertIsNone(caller.in_core(50, PROCS.get))
        # a session leader gone is no agent's by family (a daemon whose shell exited)
        self.assertFalse(caller.from_agent(70, {70: (1, 71, "x")}))

    def test_in_a_pid_namespace_its_family_can_t_be_read(self):
        """the reviewer's finding: in a sandbox or container with a PID namespace of its own (Codex's sandbox), the
        chain above it is out of sight: taken as an agent's"""
        from unittest import mock
        with mock.patch.object(caller, "LOOK", True), mock.patch.object(caller, "_namespaced", lambda: True), \
                mock.patch.object(caller.sys, "platform", "linux"):
            self.assertTrue(caller.from_agent())
            with mock.patch.object(caller, "_core_here", lambda: False):
                self.assertTrue(caller.from_agent())
            # one that holds herdr-core too (Shepherdr run in a container) reads its families as the host does
            with mock.patch.object(caller, "_core_here", lambda: True), \
                    mock.patch.object(caller, "lookup", lambda proc=None: {**PROCS, 99: (31, 31, "x")}.get), \
                    mock.patch.object(caller.os, "getpid", lambda: 99):
                self.assertFalse(caller.from_agent())

    def test_a_pid_namespace_with_its_own_proc_is_still_seen(self):
        """review round 2: a /proc mounted inside the namespace shows one NSpid (Codex's sandbox: pid 1 is codex), so
        the namespace's own link tells: anything but the kernel's first PID namespace is one; nothing readable, too"""
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        own, init, status = os.path.join(d, "own"), os.path.join(d, "init"), os.path.join(d, "status")
        os.symlink("pid:[4026532901]", own)
        os.symlink(caller.INIT_PID_NS, init)
        with open(status, "w") as f:
            f.write("Name:\tx\nNSpid:\t1\n")
        gone = os.path.join(d, "gone")
        self.assertTrue(caller._namespaced(own, status), "one NSpid, but not the first namespace")
        self.assertFalse(caller._namespaced(init, status))
        self.assertFalse(caller._namespaced(gone, status), "no link (an older kernel): NSpid says")
        self.assertTrue(caller._namespaced(gone, gone), "nothing readable: taken as one")
        self.assertEqual(caller.INIT_PID_NS, "pid:[4026531836]")  # PROC_PID_INIT_INO, the kernel's fixed number

    def test_herdr_task_s_own_action_job_on_another_machine_is_the_sender_s(self):
        """the reviewer's blocker: `herdr-task --on` runs the action there in an hc terminal labelled herdr.role=action
        (link.start); its family is herdr-core's, but it is the sending side's call, which marks an agent's with
        --by-agent. Told by herdr-core's own label and the terminal's pid, never by the environment."""
        from unittest import mock
        from herdr_task import base, link
        import inspect
        self.assertIn('"--label", "herdr.role=action"', inspect.getsource(link.start))
        procs = {**PROCS, 80: (11, 80, "sh"), 81: (80, 80, "herdr-task")}
        calls = []

        def hc(*a):
            calls.append(a)
            if a[:1] == ("ls",):
                return {"terminals": [{"address": "t9", "state": "live", "pid": 80}, {"address": "vmb/t1", "state": "live", "pid": 20}]}
            return {}
        with mock.patch.object(caller, "LOOK", True), mock.patch.object(caller, "_namespaced", lambda: False), \
                mock.patch.object(caller, "lookup", lambda proc=None: procs.get), mock.patch.object(base, "hc_json", hc):
            self.assertFalse(caller.from_agent(81))
            self.assertTrue(caller.from_agent(22), "an agent's terminal isn't an action job")
        self.assertEqual(calls[0], ("ls", "--label", "herdr.role=action"))

    def test_the_test_run_s_own_process_doesn_t_look(self):
        """home_guard turns it off in the test process only, as every task's tests run from an agent's terminal; no
        environment variable does"""
        self.assertFalse(caller.LOOK)
        self.assertFalse(caller.from_agent())

    def test_an_agent_without_its_terminal_id_is_still_an_agent(self):
        """feedback_page.in_agent_terminal, which overrides.kind and every person-only check read: no HC_TERMINAL_ID,
        but its family says agent"""
        env = {k: v for k, v in os.environ.items() if k not in ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET")}
        from unittest import mock
        with mock.patch.object(os, "environ", env), mock.patch.object(caller, "from_agent", lambda *a, **k: True):
            self.assertTrue(feedback_page.in_agent_terminal())
            self.assertEqual(overrides.kind({}), "agent")
        with mock.patch.object(os, "environ", env), mock.patch.object(caller, "from_agent", lambda *a, **k: False):
            self.assertFalse(feedback_page.in_agent_terminal())
            self.assertEqual(overrides.kind({}), "person")
        # its own environment still counts, as before
        self.assertTrue(feedback_page.in_agent_terminal({"HC_TERMINAL_ID": "t"}))

    def test_linux_reads_its_own_process(self):
        if not os.path.isdir("/proc/self"):
            self.skipTest("no /proc")
        me = caller._linux(os.getpid())
        self.assertEqual(me[0], os.getppid())
        self.assertEqual(me[1], os.getsid(0))


class Base(unittest.TestCase):
    _f = test_herdr_task.TaskFlow
    setUp_flow, patch, git, commit, args = _f.setUp, _f.patch, _f.git, _f.commit, _f.args

    def setUp(self):
        self.setUp_flow()
        self.task.update(state="ready", ready_at=1, head=self.git(self.task["worktree"], "rev-parse", "HEAD"))
        self.merged = []
        # past the guard, an accept merges: what it would merge is counted, nothing runs
        self.patch(commands, "_merge_now", lambda s, t: self.merged.append(t["id"]))
        self.as_caller({})

    def as_caller(self, labels, agent=False):
        self.patch(launch, "caller_labels", lambda: labels)
        self.patch(feedback_page, "in_agent_terminal", lambda env=None: agent or bool(labels))


class TheGuard(Base):
    def test_an_agent_s_accept_of_a_task_waiting_for_the_person_becomes_its_card(self):
        self.as_caller(WORKER)
        with self.assertRaises(overrides.Asked) as no:
            commands.cmd_accept(self.args())
        self.assertIn("nothing was merged", str(no.exception))
        self.assertTrue(overrides.Asked.save_store)
        ask = self.task["merge_ask"]
        self.assertEqual((ask["by"], ask["how"]), ("its worker", "accept"))
        self.assertRegex(ask["id"], r"^[0-9a-f]{12}$")
        self.assertEqual((self.merged, self.task["state"], self.task.get("accepted_at")), ([], "ready", None))

    def test_the_assistant_s_too(self):
        self.as_caller(ASSISTANT)
        with self.assertRaises(overrides.Asked):
            commands.cmd_accept(self.args())
        self.assertEqual(self.task["merge_ask"]["by"], "the Assistant")

    def test_an_agent_that_unset_its_terminal_id_is_still_asked(self):
        """no labels (HC_TERMINAL_ID unset), but its family says agent: the same card"""
        self.as_caller({}, agent=True)
        with self.assertRaises(overrides.Asked):
            commands.cmd_accept(self.args())
        self.assertEqual(self.task["merge_ask"]["by"], "an agent")

    def test_the_app_s_accept_of_an_agent_s_call_is_asked_too(self):
        """--by-agent: Shepherdr's service saw an agent's process behind the app's API (service/caller.ts)"""
        with self.assertRaises(overrides.Asked):
            commands.cmd_accept(self.args(by_agent=True))
        self.assertEqual(self.task["merge_ask"]["by"], "an agent")

    def test_the_person_s_accept_merges_and_clears_the_card(self):
        """its own work merged here (ff), and the receipt says who: finish as github.finish records it"""
        self.task["head"] = self.commit(self.task["worktree"], "the work", "w.txt")
        self.task["merge_ask"] = {"id": "abcdef123456", "by": "its worker", "how": "accept", "at": 1}
        self.patch(commands, "finish", lambda s, t, even_if_busy=False: (merge_ask.record(t) if t.get("merged") else None, t.update(state="done")))
        commands.cmd_accept(self.args(via="app"))
        self.assertEqual(self.task["state"], "done")
        self.assertNotIn("merge_ask", self.task)
        r = self.task["receipt"]
        self.assertEqual((r["by"], r["via"], r["commit"]), ("person", "app", self.task["head"]))

    def test_a_task_its_merge_setting_merges_is_left_to_it(self):
        """ready with auto_merge: it merges on its own, on its setting's terms; an agent's accept is refused, with no
        card (nothing for the person to say), and the person's goes on as before"""
        self.as_caller(WORKER)
        self.task["auto_merge"] = "auto"
        with self.assertRaisesRegex(Fail, "merges by itself") as no:
            commands.cmd_accept(self.args())
        self.assertNotIsInstance(no.exception, overrides.Asked)
        self.assertEqual((self.merged, self.task["state"]), ([], "ready"))
        self.assertNotIn("merge_ask", self.task)
        self.as_caller({})
        self.assertIsNone(merge_ask.guard(self.store, self.task, self.args(), "accept"))

    def test_an_agent_s_accept_never_skips_the_checks_it_waits_for(self):
        """review round 2: auto_merge "checks" before the tick has seen them (no attention yet): an agent's Accept would
        set merge_asked and merge past the checks the setting waits for"""
        self.as_caller(WORKER)
        self.task["auto_merge"] = "checks"
        self.task.pop("attention", None)
        for run in (commands.cmd_accept, commands.cmd_merge):
            with self.assertRaisesRegex(Fail, "merges by itself"):
                run(self.args())
        self.assertEqual(self.merged, [])
        self.assertNotIn("merge_asked", self.task)

    def test_an_agent_in_a_sandbox_with_its_own_proc_is_asked(self):
        """review round 2, through the real Accept: no terminal id, the family read in a PID namespace whose /proc shows
        one NSpid (Codex's sandbox: its pid 1 is codex): not the person, so the card, never a merge"""
        from unittest import mock
        self.patch(launch, "caller_labels", lambda: {})
        self.patch(feedback_page, "in_agent_terminal", IN_AGENT_TERMINAL)  # the real one: who calls, from the family
        sandbox = {1: (0, 1, "codex"), 7: (1, 1, "bash"), 8: (7, 1, "herdr-task")}
        env = {k: v for k, v in os.environ.items() if k not in ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET")}
        from herdr_task import base
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(caller, "LOOK", True), \
                mock.patch.object(base, "FOREIGN_TERMINAL", False, create=True), \
                mock.patch.object(caller.sys, "platform", "linux"), \
                mock.patch.object(caller.os, "readlink", lambda p: "pid:[4026532901]"), \
                mock.patch.object(caller, "_core_here", lambda: False, create=True), \
                mock.patch.object(caller, "lookup", lambda proc=None: sandbox.get), \
                mock.patch.object(caller.os, "getpid", lambda: 8):
            self.assertEqual(caller.core_root(8, sandbox.get), 0, "its family alone looks like the person's")
            with self.assertRaises(overrides.Asked):
                commands.cmd_accept(self.args())
        self.assertEqual((self.merged, self.task["merge_ask"]["by"]), ([], "an agent"))

    def test_an_agent_may_mark_done_a_task_with_nothing_to_merge(self):
        self.as_caller(WORKER)
        for t in ({**self.task, "nothing_to_merge": True}, {**self.task, "mode": "here"}):
            self.assertIsNone(merge_ask.guard(self.store, t, self.args(), "accept"))

    def test_an_agent_s_merge_of_a_ready_task_is_asked_on_its_card(self):
        self.as_caller(WORKER)
        with self.assertRaises(overrides.Asked):
            commands.cmd_merge(self.args())
        self.assertEqual(self.task["merge_ask"]["how"], "merge")

    def test_an_agent_s_merge_of_a_task_not_ready_yet_is_refused_with_no_card(self):
        """the reviewer's finding: a request on a running task would wait where the person can't act on it; it is
        refused, and its Ready card is where they merge it"""
        self.as_caller(WORKER)
        self.task["state"] = "running"
        self.patch(settings, "merge_policy", lambda s, t: "ask")
        with self.assertRaisesRegex(Fail, "isn't Ready") as no:
            commands.cmd_merge(self.args())
        self.assertNotIsInstance(no.exception, overrides.Asked)
        self.assertNotIn("merge_ask", self.task)
        self.patch(settings, "merge_policy", lambda s, t: "auto")
        self.assertIsNone(merge_ask.guard(self.store, self.task, self.args(), "merge"))

    def test_one_set_to_merge_by_itself_but_stopped_waits_for_the_person(self):
        """the reviewer's finding: the tick keeps auto_merge while checks that never started hold it; an agent's Accept
        would merge past that"""
        from herdr_task.github import CHECKS_NEVER
        self.as_caller(WORKER)
        self.task.update(auto_merge="checks", attention=CHECKS_NEVER)
        with self.assertRaises(overrides.Asked):
            commands.cmd_accept(self.args())
        self.assertEqual(self.merged, [])

    def test_not_now_drops_the_request_and_merges_nothing(self):
        self.task["merge_ask"] = {"id": "abcdef123456", "by": "its worker", "how": "accept", "at": 1}
        said = []
        from herdr_task import output
        self.patch(output, "say", lambda args, v, text: said.append((v.get("applied"), text)))
        overrides.cmd_override(self.args(request="abcdef123456", yes=False, no=True))
        self.assertNotIn("merge_ask", self.task)
        self.assertEqual(self.merged, [])
        self.assertEqual(said[0][0], False)
        self.assertIn("stays in Ready", said[0][1])

    def test_a_yes_there_merges_nothing(self):
        """Merge on the card is the person's Accept; override --yes for it is refused"""
        self.task["merge_ask"] = {"id": "abcdef123456", "by": "its worker", "how": "accept", "at": 1}
        with self.assertRaisesRegex(Fail, "Accept"):
            merge_ask.answer(self.store, self.task, "abcdef123456", True)
        self.assertIsNone(merge_ask.answer(self.store, self.task, "000000000000", False))
        self.assertIn("merge_ask", self.task)

    def test_an_agent_s_merge_sent_on_says_so(self):
        """cli.main: merge from an agent's terminal that goes to another machine or a job carries --by-agent"""
        from herdr_task import cli
        sent = []
        self.patch(feedback_page, "in_agent_terminal", lambda env=None: True)
        self.patch(cli, "remote", lambda machine, argv: (sent.append(argv), 0)[1])
        self.patch(sys, "argv", ["herdr-task", "--on", "vmb", "merge", "SD-1"])
        try:
            cli.main()
        except SystemExit:
            pass
        self.assertTrue(sent and "--by-agent" in sent[0], sent)


class TheReceipt(unittest.TestCase):
    def test_who_asked_is_kept(self):
        t = {"merge_by": {"by": "person", "via": "app", "at": 5}, "merged_head": "a1b2c3d4e5f6", "head": "ffff"}
        merge_ask.record(t)
        self.assertEqual({k: t["receipt"][k] for k in ("by", "via", "commit")}, {"by": "person", "via": "app", "commit": "a1b2c3d4e5f6"})
        self.assertNotIn("merge_by", t)
        self.assertEqual(merge_ask.words(t["receipt"]), "Merged by you, in the app at a1b2c3d")

    def test_its_merge_setting_and_github(self):
        t = {"auto_merge": "auto", "head": "0123456789"}
        merge_ask.record(t)
        self.assertEqual((t["receipt"]["by"], t["receipt"]["via"], t["receipt"]["commit"]), ("setting", "setting", "0123456789"))
        t = {"pr": {"number": 7}}
        merge_ask.record(t)
        self.assertEqual((t["receipt"]["by"], t["receipt"]["via"]), ("github", "github"))
        self.assertNotIn("commit", t["receipt"])
        # review round 2: no pull request, so not GitHub's: merged by hand, outside Shepherdr
        t = {}
        merge_ask.record(t)
        self.assertEqual((t["receipt"]["by"], t["receipt"]["via"]), ("outside", "outside"))
        self.assertEqual(merge_ask.words(t["receipt"]), "Merged by hand, outside Shepherdr")

    def test_the_commit_that_landed(self):
        """review round 2: a squash merge on GitHub lands a commit of its own (mergeCommit), not the branch's tip
        (headRefOid, merged_head): the receipt names the one on its base. watch_main hears it on every merged path."""
        import inspect
        from herdr_task import github
        t = {"pr": {"number": 7, "repo": "o/r"}, "title": "x", "merged_head": "aaaaaaaaaa"}
        s = type("S", (), {"data": {}, "dirty": False, "ref": lambda self, t: "SD-1"})()
        github.watch_main(s, t, "bbbbbbbbbbbb")
        merge_ask.record(t)
        self.assertEqual(t["receipt"]["commit"], "bbbbbbbbbbbb")
        self.assertNotIn("merge_commit", t)
        t = {"merged_head": "aaaaaaaaaa"}
        merge_ask.landed(t, None)
        merge_ask.record(t)
        self.assertEqual(t["receipt"]["commit"], "aaaaaaaaaa", "none known: the commit merged")
        self.assertIn("merge_ask.landed(task, sha)", inspect.getsource(github.watch_main))

    def test_one_receipt_only(self):
        t = {"receipt": {"by": "person", "via": "terminal", "at": 1}, "merge_by": {"by": "agent", "via": "agent"}}
        merge_ask.record(t)
        self.assertEqual(t["receipt"]["by"], "person")

    def test_finish_writes_it_once_merged(self):
        """the seam: github.finish calls merge_ask.record for a merged task, and drops a request for one that isn't"""
        import inspect
        from herdr_task import github
        src = inspect.getsource(github.finish)
        self.assertIn("merge_ask.record(task)", src)
        self.assertIn('task.pop("merge_ask", None)', src)
        # the reviewer's finding: after note_merged, which knows the commit that landed
        self.assertLess(src.index("note_merged(s, task)"), src.index("merge_ask.record(task)"))

    def test_an_accept_that_found_it_merged_says_github(self):
        """the reviewer's finding: merged on GitHub while the Ready card was open; the Accept that found it didn't
        merge it"""
        t = {"merge_by": {"by": "person", "via": "app"}, "merged_head": "abcdef1234"}
        merge_ask.outside(t)
        merge_ask.record(t)
        self.assertEqual((t["receipt"]["by"], t["receipt"]["via"]), ("github", "github"))
        import inspect
        src = inspect.getsource(commands._merge_now)
        self.assertLess(src.index("merge_ask.outside(t)"), src.index('if v.get("state") != "MERGED":'))
        # review round 2: already in its base here (merged by hand), not on GitHub
        t = {"merge_by": {"by": "person", "via": "app"}, "pr": {"number": 7}}
        merge_ask.outside(t, github=False)
        merge_ask.record(t)
        self.assertEqual((t["receipt"]["by"], t["receipt"]["via"]), ("outside", "outside"))
        self.assertIn("merge_ask.outside(t, github=False)", inspect.getsource(commands.cmd_accept))


if __name__ == "__main__":
    unittest.main()
