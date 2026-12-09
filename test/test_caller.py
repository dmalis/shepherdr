"""caller() (layer 5b part 3, docs/specs/layers/5b-the-owner.md, "caller()"): who is calling, from evidence the caller
can't forge, never an argument. A process table (pid, name, environment, from the caller up) and herdr-core's
terminal records stand in for the kernel's and herdr-core's; nothing here reads the real ones."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import caller  # noqa: E402

SHELL = [(40, "zsh", {"LANG": "C"}), (30, "sshd", {}), (1, "systemd", {})]
WORKER = {"pid": 21, "labels": {"shepherdr.task": "shop#4", "shepherdr.agent": "claude", "shepherdr.task.space": "sp1"}}
REVIEWER = {"pid": 22, "labels": {"shepherdr.task": "shop#4", "shepherdr.role": "reviewer", "shepherdr.agent": "codex"}}
ASSISTANT = {"pid": 23, "labels": {"shepherdr.role": "coordinator", "shepherdr.coordinator.space": "sp1",
                                   "shepherdr.agent": "claude"}}
HELPER = {"pid": 24, "labels": {"shepherdr.task": "shop#4", "shepherdr.role": "helper"}}
OWN_SHELL = {"pid": 25, "labels": {"shepherdr.shell": "1"}}     # a shell the app's drawer opened (service/shells.ts)
TERMINALS = {"t1": WORKER, "t2": REVIEWER, "t3": ASSISTANT, "t4": HELPER, "t5": OWN_SHELL}


def in_terminal(tid, said=None):
    """A process table for a command run in terminal tid's shell (its root pid TERMINALS gives), under herdr-core.
    said: the HC_TERMINAL_ID the command itself sets (whatever it passes)."""
    root = TERMINALS[tid]["pid"]
    own = {"HC_TERMINAL_ID": said} if said else {"HC_TERMINAL_ID": tid}
    return [(50, "python3", own), (root + 100, "zsh", {"HC_TERMINAL_ID": tid}), (root, "zsh", {"HC_TERMINAL_ID": tid}),
            (7, "herdr-core", None), (1, "systemd", {})]


def who(procs):
    return caller.caller(procs=procs, terminal=TERMINALS.get)


class Caller(unittest.TestCase):
    """A task's agents are named by their task's key (SHOP-4), as the contract and its conversation name them (layer
    10d part 4): its terminal's label carries its list's own key (shop#4), read through that list's prefix."""

    def setUp(self):
        import json
        import tempfile
        from unittest import mock
        from shepherdr_task import base
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        with open(os.path.join(d, "shop.json"), "w") as f:
            json.dump({"prefix": "SHOP", "folder": "/w/shop", "tasks": [{"id": 4}]}, f)
        p = mock.patch.object(base, "STORE", d)
        p.start()
        self.addCleanup(p.stop)

    def test_the_developers_own_shell_outside_herdr_core_is_the_developer(self):
        self.assertEqual(who(SHELL), "developer")

    def test_a_process_in_a_workers_terminal_is_that_worker(self):
        self.assertEqual(who(in_terminal("t1")), "worker:SHOP-4")

    def test_a_reviewer_and_an_assistant_are_named_by_their_terminals(self):
        self.assertEqual(who(in_terminal("t2")), "reviewer:SHOP-4")
        self.assertEqual(who(in_terminal("t3")), "assistant:sp1")

    def test_a_worker_is_that_worker_whatever_terminal_it_names(self):
        """A process that sets HC_TERMINAL_ID to another terminal (an Assistant's) is still its own terminal's: a
        terminal counts only when its root process is one of the caller's ancestors."""
        self.assertEqual(who(in_terminal("t1", said="t3")), "worker:SHOP-4")

    def test_a_terminal_named_but_not_above_it_is_unplaced(self):
        forged = [(50, "python3", {"HC_TERMINAL_ID": "t3"})] + SHELL
        self.assertEqual(who(forged), "unplaced")

    def test_a_terminal_with_no_agent_is_unplaced_even_the_apps_shell(self):
        """No terminal's labels prove the developer opened it (hc label sets any, hc run --no-parent leaves no
        parent): a shell in herdr-core with no agent is unplaced (the Assistant's call, 2026-12-03)."""
        self.assertEqual(who(in_terminal("t5")), "unplaced")
        self.assertEqual(who(in_terminal("t4")), "unplaced", "a helper is no role that may act for the developer")

    def test_under_herdr_core_with_no_terminal_said_is_unplaced(self):
        """env -i, or a command another machine sent over herdr-core's link (hc exec): never the developer."""
        bare = [(50, "python3", {}), (7, "herdr-core", None), (1, "systemd", {})]
        self.assertEqual(who(bare), "unplaced")

    def test_under_an_agents_cli_is_unplaced(self):
        self.assertEqual(who([(50, "python3", {}), (45, "claude", {})] + SHELL), "unplaced")

    def test_a_list_with_no_prefix_yet_is_named_by_its_folder(self):
        import json
        from shepherdr_task import base
        with open(os.path.join(base.STORE, "blog.json"), "w") as f:
            json.dump({"folder": "/w/my-blog", "tasks": [{"id": 2}]}, f)
        self.assertEqual(caller.role_of({"shepherdr.task": "blog#2"}), "worker:MB-2")

    def test_a_task_whose_list_cant_be_read_is_unplaced(self):
        """Never the list's own key, which the contract reads as a slot (worker:<task>#<slot>)."""
        self.assertEqual(caller.role_of({"shepherdr.task": "gone#7"}), "unplaced")

    def test_ancestry_that_cant_be_read_is_unplaced(self):
        self.assertEqual(who(None), "unplaced")

    def test_a_terminal_herdr_core_doesnt_know_is_unplaced(self):
        self.assertEqual(caller.caller(procs=in_terminal("t1"), terminal=lambda tid: None), "unplaced")

    def test_an_agent_at_pid_1_is_read_and_never_the_developer(self):
        """A sandbox's agent can be pid 1 (Codex is in its own): the walk reads pid 1 too, so a clean-environment
        child of it is unplaced (review of 5b part 3)."""
        import tempfile
        from test_channel_install import fake_proc
        with tempfile.TemporaryDirectory() as d:
            fake_proc(d, [(50, "python3", {}), (1, "codex", {})])
            self.assertEqual([p for p, _, _ in caller.chain(proc=d)], [50, 1])
            self.assertEqual(caller.caller(procs=caller.chain(proc=d), terminal=lambda tid: None), "unplaced")

    def test_a_chain_in_another_pid_namespace_cant_be_walked(self):
        """In a sandbox's or container's own pid namespace its top hides what started it, an agent perhaps: the
        chain can't be walked, so the caller is unplaced, whatever the visible processes are."""
        import tempfile
        from test_channel_install import fake_proc
        with tempfile.TemporaryDirectory() as d:
            fake_proc(d, [(50, "python3", {}), (1, "bash", {})], ns="pid:[4026532999]")
            self.assertIsNone(caller.chain(proc=d))
            self.assertEqual(caller.caller(procs=caller.chain(proc=d), terminal=lambda tid: None), "unplaced")

    def test_this_process_is_read_from_the_kernel(self):
        """No table given: the caller's own chain from /proc (Linux), whatever it says."""
        if not os.path.isdir("/proc"):
            self.skipTest("no /proc here")
        got = caller.caller(terminal=lambda tid: None)
        self.assertIn(got.split(":")[0], ("developer", "unplaced"))



class ServedBy(unittest.TestCase):
    """caller.served_by: the writer's chain holds the running service and no agent below it (the yes from a card)."""
    SERVICE = [(50, "python3", {}), (40, "bun", {}), (7, "herdr-core", None), (1, "systemd", {})]   # started under herdr-core

    def test_a_chain_through_the_service_passes_whatever_started_the_service(self):
        self.assertIsNone(caller.served_by(40, {}, self.SERVICE, live=False))

    def test_an_agent_below_the_service_or_no_service_in_the_chain_is_refused(self):
        below = [(50, "python3", {}), (45, "codex", {})] + self.SERVICE[1:]
        self.assertIn("codex", caller.served_by(40, {}, below, live=False))
        self.assertIn("service", caller.served_by(41, {}, self.SERVICE, live=False))
        self.assertIn("service", caller.served_by(None, {}, self.SERVICE, live=False))

    def test_an_agent_variable_or_an_unreadable_chain_fails_closed(self):
        self.assertIn("HC_TERMINAL_ID", caller.served_by(40, {"HC_TERMINAL_ID": "t1"}, self.SERVICE, live=False))
        orig = caller.chain
        caller.chain = lambda *a, **k: None
        try:
            self.assertIn("can't be told", caller.served_by(40, {}, None, live=True))
        finally:
            caller.chain = orig


if __name__ == "__main__":
    unittest.main()
