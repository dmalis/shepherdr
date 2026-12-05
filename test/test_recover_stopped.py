"""Recover stopped tasks (dmalis/shepherdr#1118): a task stopped by an infrastructure error starts again on its own
once the cause is gone, through the Start gate's one start_again, at most agent_state.TRIES times with backoff, each
try listed on the task. Any other stop waits for the person. The health check is a fake here; so are herdr-core and
the agent's process (start_gate._start_again, what a start runs once the gate let it through)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from task_kit import Store, unmarked  # noqa: E402

import shepherdr_task.agent_state as A  # noqa: E402
import shepherdr_task.effective_settings as E  # noqa: E402
import shepherdr_task.start_gate as G  # noqa: E402
import shepherdr_task.store as store_mod  # noqa: E402

# The words the 12 stops of 2026-12-04 kept (stopped_why), as the tick read them from Claude Code's error status.
DNS = "API Error: Can't reach the API server — check your internet or DNS (EAI_AGAIN)"
MIN = 60 * 1000


class Recover(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.clock = 10_000_000_000
        self.healthy = True
        self.checked = []
        self.started = []     # (message, by) of each start that went through the gate
        self.killed = []
        self.terms = []       # the task's terminals, as hc get gives them
        self.setting = None
        self.s = Store([])
        self.s.loc = {"folder": self.folder, "kind": "repo", "name": "f"}

        def start(s, t, space, key, argv, message, parent, nudge, hold_first=False, by=None):
            self.started.append((message, by))
            return {"address": "t9"}, True

        def run(argv, **k):
            if argv[:2] == ["hc", "kill"]:
                self.killed.append(argv[2])
            return mock.Mock(returncode=0, stdout="", stderr="")
        patches = [
            (G, "_start_again", start), (G, "run", run), (G, "now", lambda: self.clock), (A, "now", lambda: self.clock),
            (G, "live_agents", lambda key: list(self.terms)), (G, "detail", lambda k: k), (G, "Store", lambda loc: self.s),
            (G, "locate", lambda folder: {"folder": folder}), (store_mod, "store_files", lambda *a: ["/lists/f.json"]),
            (store_mod, "read_list", lambda p: {"folder": self.folder, "tasks": self.s.data["tasks"]}),
            (E, "read", lambda *a, **k: E.Read({"everywhere": {"tasks": {"recover_stopped": self.setting}}}
                                               if self.setting is not None else {}, "ok")),
        ]
        for target, name, value in patches:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def health(self, kind):
        self.checked.append(kind)
        return (True, "") if self.healthy else (False, "api.anthropic.com can't be looked up here yet")

    def stopped(self, why=DNS, by="error", **more):
        t = {"id": len(self.s.data["tasks"]) + 1, "title": "Fix login", "state": "running", "space": "sp1",
             "agents": [{"agent": "claude", "session": "S1", "at": 1}], "stopped_by": by, "stopped_why": why,
             "stopped_at": self.clock, **more}
        self.s.data["tasks"].append(t)
        return t

    def tick(self, minutes=0):
        self.clock += int(minutes * MIN)
        report = {}
        G.recover_pass(report, check=self.health)
        return report["recovered"]

    # ---- which stops ---------------------------------------------------------------------------------------------

    def test_the_dns_stops_of_december_4_are_infrastructure(self):
        self.assertEqual(A.infra_cause("error", DNS), "name lookup")
        self.assertEqual(A.infra_cause("error", "Connection dropped: socket hang up"), "network")
        self.assertEqual(A.infra_cause("error", "Agent exited before it started: bwrap: Can't mount proc"), "sandbox")
        self.assertEqual(A.infra_cause("error", "Lost its link to the core: herdr-core restarted"), "core link")

    def test_stops_that_are_never_recovered(self):
        for by, why in (("you", "Stopped by you."), ("limit", "Out of allowance until 4pm"),
                        ("error", "Rate limited: too many requests"), ("error", "Signed out"),
                        ("error", "Provider refused it: invalid request"), ("error", "Its agent is no longer running."),
                        ("error", "You didn't trust its folder, so it didn't start."),
                        ("error", "Its agent reported an error."), ("error", "Provider server error"),
                        ("error", "Not started after its setup: the network is unreachable"),
                        ("error", "Please run /login: network error")):
            self.assertIsNone(A.infra_cause(by, why), why)

    # ---- the pass ------------------------------------------------------------------------------------------------

    def test_a_dns_stop_starts_again_once_the_cause_is_gone(self):
        t = self.stopped()
        self.assertEqual(self.tick(0.5), [], "it waits its backoff first")
        self.healthy = False
        self.assertEqual(self.tick(1), [], "and for the health check")
        self.assertEqual(self.started, [])
        self.assertIn("can't be looked up", "\n".join(A.recover_lines(t)), "what it waits for is on the task")
        self.healthy = True
        got = self.tick(1)
        self.assertEqual([(x["task"], x["cause"], x["try"], x["result"]) for x in got],
                         [("SHEP-1", "name lookup", 1, "resumed its session")])
        self.assertEqual(self.checked[-1], "claude", "checked where its agent runs: its own provider")
        message, by = self.started[0]
        self.assertIsNone(by, "never as the person: the launch gate's provider stop still holds it")
        self.assertIn("infrastructure error stopped it", unmarked(message))
        self.assertNotIn("stopped_by", t, "no longer Stopped")
        self.assertEqual(t["recoveries"][0]["why"], DNS)
        self.assertIn("try 1 of 3 after a name lookup stop: resumed its session", "\n".join(A.recover_lines(t)))
        self.assertEqual(t["progress"]["text"], "Recovered: try 1 of 3")

    def test_a_stuck_agent_ends_before_its_session_starts_again(self):
        self.stopped()
        self.terms = [{"address": "t5", "state": "live", "agent": "claude", "status": {"state": "error"},
                       "foreground": {"name": "claude"}, "labels": {"shepherdr.role": "worker"}},
                      {"address": "t6", "state": "live", "agent": "claude", "status": {"state": "working"},
                       "foreground": {"name": "claude"}, "labels": {"shepherdr.role": "reviewer"}}]
        with mock.patch.object(G, "agent_running", lambda k: True):
            self.tick(2)
        self.assertEqual(self.killed, ["t5"], "its worker, never its reviewer")
        self.assertEqual(len(self.started), 1)

    def test_other_stops_wait_for_the_person(self):
        for why in ("Its agent is no longer running.", "Out of allowance until 4pm", "Stopped by you."):
            self.stopped(why, by={"Out of allowance until 4pm": "limit", "Stopped by you.": "you"}.get(why, "error"))
        self.assertEqual(self.tick(60), [])
        self.assertEqual((self.started, self.checked), ([], []))

    def test_at_most_three_tries_with_backoff_then_it_waits_for_the_person(self):
        t = self.stopped()
        self.assertEqual(len(self.tick(1)), 1)
        for gap, n in ((5, 2), (15, 3)):
            t.update(stopped_by="error", stopped_why=DNS, stopped_at=self.clock + MIN)   # stopped again a minute later
            self.assertEqual(self.tick(gap), [], "its backoff isn't over")
            self.assertEqual([x["try"] for x in self.tick(1)], [n])
        t.update(stopped_by="error", stopped_why=DNS, stopped_at=self.clock + MIN)
        self.assertEqual(self.tick(60), [])
        self.assertEqual(self.tick(60), [])
        self.assertEqual(len(self.started), 3)
        self.assertEqual([r["result"] for r in t["recoveries"]].count("gave_up"), 1, "listed once")
        self.assertEqual(t["stopped_why"], DNS, "Stopped, for the person")
        # a stop long after its last try starts a new run of tries
        t.update(stopped_at=self.clock + 2 * 60 * MIN)
        self.assertEqual([x["try"] for x in self.tick(2 * 60 + 1)], [1])

    def test_switched_off_nothing_starts(self):
        self.setting = False
        t = self.stopped()
        self.assertEqual(self.tick(60), [])
        self.assertEqual(self.started, [])
        self.assertEqual(t["stopped_why"], DNS)
        self.setting = True
        self.assertEqual(len(self.tick(0)), 1)

    def test_a_refused_start_is_listed_and_counts(self):
        t = self.stopped()
        with mock.patch.object(G, "_start_again", mock.Mock(side_effect=G.Fail("no room on this machine"))):
            got = self.tick(1)
        self.assertEqual(got[0]["result"], "didn't start: no room on this machine")
        self.assertEqual(t["recover"]["tries"], 1)
        self.assertEqual(t["stopped_why"], DNS, "still Stopped, its next try after the backoff")

    def test_one_health_check_per_kind_of_agent_per_pass(self):
        self.stopped()
        self.stopped()
        self.assertEqual(len(self.tick(1)), 2)
        self.assertEqual(self.checked, ["claude"])


class Health(unittest.TestCase):
    """The same-environment health check: its provider's name looks up here, herdr-core answers, and where the machine
    requires the execution boundary, its proof (the canaries and a name lookup inside the wall) holds now."""

    def check(self, lookup=True, core=True, required=False, proof=True):
        import shepherdr_task.base as base
        import shepherdr_task.launch as launch
        asked = []

        def getaddrinfo(host, port):
            asked.append(host)
            if not lookup:
                raise OSError("[Errno -3] Temporary failure in name resolution")
            return [()]
        with mock.patch("socket.getaddrinfo", getaddrinfo), \
                mock.patch.object(base, "hc_json", lambda *a: {"terminals": []} if core else None), \
                mock.patch.object(launch, "wall_policy", lambda: ({"boundary": "required" if required else "off"}, "", required)), \
                mock.patch.object(launch, "boundary_runner", lambda pol: ["runner"]), \
                mock.patch.object(launch, "proof_verdict", lambda pol, runner: {"ok": proof, "kind": "bwrap", "user": "me", "checks": [
                    {"name": "names: github.com is found inside", "ok": proof, "said": ""}]}):
            return G.health("codex"), asked

    def test_each_part(self):
        self.assertEqual(self.check(), ((True, ""), ["api.openai.com"]))
        self.assertIn("can't be looked up", self.check(lookup=False)[0][1])
        self.assertEqual(self.check(core=False)[0], (False, "herdr-core doesn't answer yet"))
        self.assertEqual(self.check(required=True)[0], (True, ""))
        ok, said = self.check(required=True, proof=False)[0]
        self.assertFalse(ok)
        self.assertIn("names: github.com is found inside", said)


class Wiring(unittest.TestCase):
    def test_the_tick_and_the_scheduler_run_it_after_the_stopped_pass(self):
        import shepherdr_task.tick as tick
        keys = [k for k, _ in tick.PASSES]
        self.assertEqual(keys[keys.index("stopped_error") + 1], "recover_error")
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "automations.py")) as f:
            src = f.read()
        self.assertLess(src.index("stopped_pass(report)"), src.index("recover_pass(report)"))

    def test_the_setting_is_declared_on_by_default(self):
        from shepherdr_task.settings_schema_gen import DATA
        row = next(r for r in DATA["settings"] if r["key"] == A.SETTING)
        self.assertEqual((row["label"], row["type"], row["default"]), (A.LABEL, "bool", True))

    def test_the_assistant_template_names_the_switch(self):
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            text = f.read()
        line = next(x for x in text.splitlines() if "Never restart an agent on your own" in x)
        self.assertIn(A.LABEL, line)


if __name__ == "__main__":
    unittest.main()
