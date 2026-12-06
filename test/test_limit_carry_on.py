"""A plan limit's stop carries on by itself (dmalis/shepherdr#1148, docs/specs/limit-carry-on.md): one recognition for the
usage-limit menu and the error line, one switch (tasks.limit_carry_on), one start (the Start gate's start_again, released
as "carry on"), and the person's chat yes on resume and switch. Herdr-core, the agent's process and the
screens are fakes here: the real ones are never reached."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import datetime
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from task_kit import Store, unmarked  # noqa: E402

import shepherdr_task.effective_settings as E  # noqa: E402
import shepherdr_task.launch_gate as LG  # noqa: E402
import shepherdr_task.news as news  # noqa: E402
import shepherdr_task.provider_stop as PS  # noqa: E402
import shepherdr_task.start_gate as G  # noqa: E402
import shepherdr_task.store as store_mod  # noqa: E402
import shepherdr_task.tick as tick  # noqa: E402

MIN = 60 * 1000
MENU = """● Adding the save button to the phone layout…

  You've hit your session limit · resets 4pm (Europe/Ljubljana)

  What do you want to do?

  ❯ 1. Stop and wait for limit to reset
    2. Wait here, then continue automatically at 4pm
    3. Upgrade your plan

  Enter to confirm · Esc to cancel"""
WHY = "Out of allowance until 4pm"


def ms(*when):
    return int(datetime.datetime(*when).timestamp() * 1000)


class Recognition(unittest.TestCase):
    """One recognition of a plan-limit stop: the menu on the screen reads as the error line in the log does."""

    def test_the_menu_is_the_same_stop_as_the_error_line(self):
        menu = {"id": "usage-limit", "cli": "Claude Code", "what": "its usage-limit menu", "reset": "4pm (Europe/Ljubljana)"}
        self.assertEqual(PS.menu_stop(menu), ("limit", "Out of allowance until 4pm (Europe/Ljubljana)"))
        self.assertEqual(PS.menu_stop({**menu, "reset": None}), ("limit", "Out of allowance"))
        self.assertIsNone(PS.menu_stop({"id": "rate-limit", "cli": "Codex", "what": "its rate-limit menu"}),
                          "Codex's model switch is no stop")
        self.assertIsNone(PS.menu_stop(None))
        self.assertTrue(PS.restricted(*PS.menu_stop(menu)), "a provider's stop: the launch gate holds it as the error line's")

    def test_a_blocked_worker_at_the_menu_is_stopped_by_the_limit_not_asking(self):
        t = {"id": 1, "state": "running", "agents": [{"agent": "claude", "at": 1}]}
        worker = {"address": "t5", "state": "live", "status": {"app": "claude-code", "msg": "dialog open", "state": "blocked"},
                  "labels": {"shepherdr.role": "worker", "shepherdr.agent": "claude"}}
        with mock.patch.object(tick, "agent_running", lambda k: True), mock.patch.object(tick, "held_ask", lambda a: None), \
                mock.patch.object(tick, "agent_log", lambda t, a=None: None), mock.patch.object(tick, "refresh_sessions", lambda *a: None), \
                mock.patch.object(news, "screen_raw", lambda address, there=None: MENU), mock.patch.object(news, "screen_text", lambda raw: raw):
            got = tick.stopped_now(Store([t]), t, [worker])
        self.assertEqual(got, ("limit", "Out of allowance until 4pm (Europe/Ljubljana)"))

    def idle_worker(self):
        t = {"id": 1, "state": "running", "agents": [{"agent": "claude", "at": 1}]}
        worker = {"address": "t5", "state": "live", "status": {"app": "claude-code", "state": "idle"},
                  "labels": {"shepherdr.role": "worker", "shepherdr.agent": "claude"}}
        return t, worker

    def stopped_now(self, t, worker, screen):
        reads = []

        def raw(address, there=None):
            reads.append(address)
            return screen
        with mock.patch.object(tick, "agent_running", lambda k: True), mock.patch.object(tick, "held_ask", lambda a: None), \
                mock.patch.object(tick, "agent_log", lambda t, a=None: None), mock.patch.object(tick, "refresh_sessions", lambda *a: None), \
                mock.patch.object(news, "screen_raw", raw), mock.patch.object(news, "screen_text", lambda r: r):
            return tick.stopped_now(Store([t]), t, [worker]), reads

    def test_the_menu_on_an_idle_terminal_is_found_too_but_looked_for_only_now_and_then(self):
        import shepherdr_task.base as base
        import tempfile
        with mock.patch.object(base, "STORE", tempfile.mkdtemp(dir=os.environ["HOME"])):
            t, worker = self.idle_worker()
            got, reads = self.stopped_now(t, worker, MENU)
            self.assertEqual(got, ("limit", "Out of allowance until 4pm (Europe/Ljubljana)"))
            self.assertEqual(reads, ["t5"])
            got, reads = self.stopped_now(t, worker, MENU)
            self.assertEqual((got, reads), (None, []), "its screen was looked at a moment ago: not again at every tick")

    def test_a_blocked_worker_on_another_question_is_still_asking(self):
        t = {"id": 1, "state": "running", "agents": [{"agent": "claude", "at": 1}]}
        worker = {"address": "t5", "state": "live", "status": {"app": "claude-code", "state": "blocked"},
                  "labels": {"shepherdr.role": "worker", "shepherdr.agent": "claude"}}
        with mock.patch.object(tick, "agent_running", lambda k: True), mock.patch.object(tick, "held_ask", lambda a: None), \
                mock.patch.object(tick, "agent_log", lambda t, a=None: None), mock.patch.object(tick, "refresh_sessions", lambda *a: None), \
                mock.patch.object(news, "screen_raw", lambda address, there=None: "Which branch should I use?\n❯"), \
                mock.patch.object(news, "screen_text", lambda raw: raw):
            self.assertIsNone(tick.stopped_now(Store([t]), t, [worker]))


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = os.path.join(os.environ["HOME"], "f")
        os.makedirs(self.folder, exist_ok=True)
        self.clock = ms(2026, 12, 6, 14, 0)   # a Sunday afternoon: its limit resets at 4pm
        import tempfile
        import shepherdr_task.base as base
        self.store_dir = tempfile.mkdtemp(dir=os.environ["HOME"])
        p = mock.patch.object(base, "STORE", self.store_dir)   # the screen look's throttle file
        p.start()
        self.addCleanup(p.stop)
        self.depth = 0   # how many times the task list is open right now
        self.started = []     # (message, by) of each start that went through
        self.killed = []
        self.terms = []
        self.setting = None
        base_test = self

        class Counted(Store):
            def __enter__(self):
                base_test.depth += 1
                return self

            def __exit__(self, *a):
                base_test.depth -= 1
                return False
        self.s = Counted([])
        self.s.loc = {"folder": self.folder, "kind": "repo", "name": "f"}

        def start(s, t, space, key, argv, message, parent, nudge, hold_first=False, by=None):
            self.started.append((message, by))
            return {"address": "t9"}, True

        self.spawned = []   # every process a run asked for other than hc kill

        def run(argv, **k):
            if argv[:2] == ["hc", "kill"]:
                self.killed.append(argv[2])
            else:
                self.spawned.append(argv)
            return mock.Mock(returncode=0, stdout="", stderr="")
        for target, name, value in [
                (G, "_start_again", start), (G, "run", run), (G, "now", lambda: self.clock), (LG, "now", lambda: self.clock),
                (G, "live_agents", lambda key: list(self.terms)), (G, "detail", lambda k: k), (G, "Store", lambda loc: self.s),
                (G, "locate", lambda folder: {"folder": folder}), (store_mod, "store_files", lambda *a: ["/lists/f.json"]),
                (store_mod, "read_list", lambda p: {"folder": self.folder, "tasks": self.s.data["tasks"]}),
                (G, "agent_running", lambda k: True), (G, "stop_note", lambda *a, **k: None),
                (E, "read", lambda *a, **k: E.Read({"everywhere": {"tasks": {"limit_carry_on": self.setting}}}
                                                   if self.setting is not None else {}, "ok"))]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def stopped(self, why=WHY, by="limit", **more):
        t = {"id": len(self.s.data["tasks"]) + 1, "title": "Fix login", "state": "running", "space": "sp1",
             "agents": [{"agent": "claude", "session": "S1", "at": 1}], "stopped_by": by, "stopped_why": why,
             "stopped_at": self.clock, **more}
        self.s.data["tasks"].append(t)
        return t


class CarryOn(Base):
    def tick(self, minutes=0):
        self.clock += int(minutes * MIN)
        report = {}
        G.carry_on_pass(report)
        return report["carried_on"]

    def test_it_carries_on_once_the_reset_time_has_passed(self):
        t = self.stopped()
        self.assertEqual(self.tick(119), [], "16:00 is the reset: not at 15:59")
        self.assertEqual(self.started, [])
        got = self.tick(2)   # 16:01
        self.assertEqual([(x["task"], x["how"]) for x in got], [("SHEP-1", "reset")])
        message, by = self.started[0]
        self.assertEqual(by, "carry on", "Shepherdr's own release, never the person's")
        self.assertIn("plan's limit", unmarked(message))
        self.assertIn("Carry on where you left off", unmarked(message))
        self.assertNotIn("stopped_by", t, "no longer Stopped")

    def test_the_row_and_show_say_it_carried_on_by_itself(self):
        t = self.stopped()
        self.tick(121)
        self.assertEqual(t["progress"]["text"], "Carried on after its plan limit")
        self.assertEqual([(x["how"], x["why"]) for x in t["carried_on"]], [("reset", WHY)])
        self.assertEqual(PS.carried_lines(t), ["carried on by itself: 2026-12-06 16:01, after its plan limit (Out of allowance until 4pm), "
                                                "its reset time had passed"])

    def test_no_process_is_ever_spawned_to_find_out_whether_the_allowance_is_back(self):
        self.assertFalse(hasattr(G, "probe"), "the allowance probe was turned down: it is an account risk")
        self.stopped("Out of allowance until Dec 10")   # a reset days away
        self.stopped("Out of allowance")                # no time named at all
        self.assertEqual(self.tick(60 * 24), [], "only the reset time its stop states decides: it waits for the person")
        self.assertEqual(self.started, [])
        self.assertEqual(self.spawned, [], "nothing but hc kill of an ended agent's shell was ever run")

    def test_switched_off_nothing_starts(self):
        self.setting = False
        t = self.stopped()
        self.assertEqual(self.tick(600), [])
        self.assertEqual(self.started, [])
        self.assertEqual(t["stopped_by"], "limit", "it waits for the person, as before")
        self.setting = True
        self.assertEqual(len(self.tick(0)), 1)

    def test_only_a_plan_limit_carries_on(self):
        for by, why in (("you", "Stopped by you."), ("error", "Signed out"), ("error", "Rate limited: too many requests"),
                        ("error", "Provider refused it: invalid request"), ("error", "Its agent is no longer running.")):
            self.stopped(why, by=by)
        self.assertEqual(self.tick(600), [])
        self.assertEqual(self.started, [])

    def test_it_never_carries_on_a_task_that_is_not_working(self):
        self.stopped(state="ready")
        self.stopped(state="done")
        self.assertEqual(self.tick(600), [])

    def test_the_agent_sitting_in_its_menu_is_ended_not_answered(self):
        self.stopped("Out of allowance until 4pm (Europe/Ljubljana)")
        self.terms = [{"address": "t5", "labels": {"shepherdr.role": "worker"}},
                      {"address": "t6", "labels": {"shepherdr.role": "reviewer"}}]
        self.tick(121)
        self.assertEqual(self.killed, ["t5"], "its worker, never its reviewer: and no key was pressed")

    def test_a_schedules_own_stop_for_its_run_lifts_with_it(self):
        a = {"id": "a1", "title": "Nightly", "paused": True,
             "provider_stop": {"at": self.clock, "by": "limit", "why": WHY, "agent": "claude", "id": "SHEP-1@x"}}
        self.s.data["automations"] = [a]
        self.stopped(automation="a1")
        self.tick(121)
        self.assertNotIn("provider_stop", a)
        self.assertFalse(a["paused"], "it runs again, as after its own Resume")

    def test_a_newer_stop_of_another_kind_is_not_released_and_its_worker_is_not_ended(self):
        t = self.stopped()
        self.terms = [{"address": "t5", "labels": {"shepherdr.role": "worker"}}]
        with mock.patch.object(LG, "last_cut", lambda s, t: (("error", "Signed out"), None)):
            self.assertEqual(self.tick(121), [])
            self.assertEqual((self.killed, self.started), ([], []), "nothing ended, nothing started")
            with self.assertRaises(LG.Refused) as no:
                LG.check_task(self.s, t, "carry on")
            self.assertIn("Signed out", str(no.exception))
            self.assertIn("Signed out", LG.recheck(self.s, t, "carry on"), "and again right before its process starts")
        self.assertEqual(t["stopped_by"], "limit", "the newer state is left as it is")

    def test_a_newer_stop_that_comes_while_its_old_agent_ends_is_not_released_either(self):
        t = self.stopped()
        self.terms = [{"address": "t5", "labels": {"shepherdr.role": "worker"}}]
        newer = []

        def end(s, task, address):
            self.killed.append(address)
            newer.append(True)   # its log now ends on a sign-out
        cut = lambda s, task: (("error", "Signed out"), None) if newer else (None, None)
        with mock.patch.object(G, "end_agent", end), mock.patch.object(LG, "last_cut", cut):
            self.assertEqual(self.tick(121), [])
        self.assertEqual(self.started, [], "its replacement never started past the newer stop")
        self.assertEqual(t["stopped_by"], "limit")

    def test_a_worker_that_resumed_on_its_own_is_not_ended(self):
        t = self.stopped()
        self.terms = [{"address": "t5", "labels": {"shepherdr.role": "worker"}, "state": "live",
                       "status": {"app": "claude-code", "state": "working"}}]
        self.assertEqual(self.tick(121), [])
        self.assertEqual((self.killed, self.started), ([], []), "it is at work again: left be")
        self.assertEqual(t["stopped_by"], "limit")

    def test_a_task_that_stopped_for_another_reason_is_left_alone(self):
        t = self.stopped()
        t.update(stopped_by="error", stopped_why="Signed out")
        self.assertEqual(self.tick(121), [])
        self.assertEqual((self.started, self.killed), ([], []))
        self.assertEqual(t["stopped_by"], "error")

    def test_a_start_that_fails_keeps_a_menu_only_stop_with_why(self):
        t = self.stopped()
        calls = []

        def start(s, t, space, key, argv, message, parent, nudge, hold_first=False, by=None):
            for k in ("stopped_by", "stopped_why", "stopped_at"):
                t.pop(k, None)   # as start_again does before it launches
            calls.append(by)
            if len(calls) == 1:
                raise G.Fail("the runner failed")
            return {"address": "t9"}, True
        with mock.patch.object(G, "_start_again", start):
            self.assertEqual(self.tick(121), [])
            self.assertEqual((t["stopped_by"], t["stopped_why"]), ("limit", WHY), "still stopped by the limit")
            self.assertEqual(t["limit"]["failed"], "the runner failed", "and says why it didn't start")
            self.assertEqual(len(self.tick(1)), 1, "tried again at the next pass")
        self.assertNotIn("stopped_by", t)

    def test_the_same_reset_never_carries_on_twice(self):
        t = self.stopped()
        self.assertEqual(len(self.tick(121)), 1)   # 16:01: carried on at the 4pm reset
        t.update(stopped_by="limit", stopped_why=WHY, stopped_at=self.clock + 2 * MIN)   # its words again, stopped again
        self.assertEqual(self.tick(5), [], "the reset it acted on is spent")
        self.assertEqual(self.tick(600), [], "and nothing else decides: it waits for the person")
        self.assertEqual(len(self.started), 1)
        t.update(stopped_why="Out of allowance until Dec 10", stopped_at=self.clock)   # a later reset is a new one
        self.assertEqual(self.tick(0), [], "not yet")
        self.assertEqual(len(self.tick(60 * 24 * 5)), 1, "once that one has passed")

    def test_a_settings_file_that_cant_be_read_is_no_yes(self):
        t = self.stopped()
        for state in ("lost", "unreadable"):
            with mock.patch.object(E, "read", lambda *a, **k: E.Read({}, state)):
                self.assertEqual(self.tick(600), [], state)
        self.assertEqual(self.started, [])
        self.assertEqual(t["stopped_by"], "limit")
        self.assertEqual(len(self.tick(0)), 1, "it reads again: the default is on")

    def test_the_launch_gate_lets_only_its_own_release_past_a_limit(self):
        t = self.stopped()
        with mock.patch.object(LG, "last_cut", lambda s, t: (None, None)):
            with self.assertRaises(LG.Refused) as no:
                LG.check_task(self.s, t)
            self.assertIn("Stopped by Claude Code's plan limit", str(no.exception))
            LG.check_task(self.s, t, "carry on")
        self.assertEqual(t["launch_by"]["by"], "carry on")


class Release(Base):
    """The person's chat yes on resume and switch (chat_yes.py), as accept's and override's."""

    def setUp(self):
        super().setUp()
        from memory_ports import MemoryConversations
        from shepherdr_task import caller, outbox
        self.conv = MemoryConversations()
        self.who = "assistant:sp1"
        for p in (mock.patch.object(outbox, "DbFile", lambda folder=None: self.conv),
                  mock.patch.object(caller, "caller", lambda *a, **k: self.who),
                  mock.patch.object(LG, "last_cut", lambda s, t: (None, None))):
            p.start()
            self.addCleanup(p.stop)

    def wrote(self, cid, words, to="assistant:sp1", at=None):
        from shepherdr_task import outbox, page_send
        with mock.patch.object(outbox, "now", lambda: at if at is not None else self.clock + 1000):
            page_send.record(cid, to, words, storage=self.conv)
        return f"chat:{cid}"

    def args(self, **k):
        return mock.Mock(**{"by_agent": True, "chat_yes": None, "space": None, "agent": None, "argv": None, "parent": None,
                            "note": None, "keep": False, "when_idle": False, "id": "SHEP-1", **k})

    def test_the_persons_chat_yes_releases_it_with_their_words(self):
        t = self.stopped()
        mid = self.wrote("c1", "Yes, restart them all")
        by = LG.release_by(self.s, t, "resume", self.args(chat_yes=mid))
        self.assertEqual(by, "resume")
        self.assertEqual((by.chat["id"], by.chat["words"]), ("chat:c1", "Yes, restart them all"))

    def test_without_a_yes_an_agents_call_is_refused_as_before(self):
        t = self.stopped()
        self.assertIsNone(LG.release_by(self.s, t, "resume", self.args()))

    def test_no_id_lists_the_persons_messages_since_it_stopped(self):
        t = self.stopped()
        self.wrote("old", "an older yes", at=1)
        self.wrote("c1", "Yes, restart them all")
        with self.assertRaises(LG.Fail) as no:
            LG.release_by(self.s, t, "resume", self.args(chat_yes=""))
        self.assertIn("Pass --chat-yes <its id>", str(no.exception))
        self.assertIn('chat:c1 "Yes, restart them all"', str(no.exception))
        self.assertNotIn("an older yes", str(no.exception))

    def test_only_the_persons_own_message_since_it_stopped_in_its_assistants_chat(self):
        t = self.stopped()
        for mid, why in ((self.wrote("old", "Yes", at=1), "came before it stopped"),
                         (self.wrote("c2", "Yes", to="assistant:other"), "isn't the developer's own message"),
                         ("chat:none", "isn't the developer's own message")):
            with self.assertRaises(LG.Fail) as no:
                LG.release_by(self.s, t, "resume", self.args(chat_yes=mid))
            self.assertIn(why, str(no.exception))
        self.who = "worker:SHEP-1"
        with self.assertRaises(LG.Fail) as no:
            LG.release_by(self.s, t, "resume", self.args(chat_yes=self.wrote("c3", "Yes")))
        self.assertIn("Only its project's Assistant", str(no.exception))

    def resume(self, **k):
        G.open_store = lambda args: self.s
        started = []
        with mock.patch.object(G, "start_again", lambda *a, **kw: started.append(kw) or ({"address": "t9"}, True)), \
                mock.patch.object(G, "say", lambda *a, **kw: None), mock.patch.object(G, "view", lambda s, t: {}), \
                mock.patch.object(G, "just_started", lambda t: None), mock.patch.object(G, "back_to_work", lambda *a, **kw: None):
            G.cmd_resume(self.args(**k))
        return started

    def tearDown(self):
        G.open_store = __import__("shepherdr_task.store", fromlist=["open_store"]).open_store

    def test_a_stopped_task_with_its_agent_still_there_does_not_demand_switch_and_the_yes_restarts_it(self):
        t = self.stopped(stopped_by="you", stopped_why="Stopped by you.", stopped_at=self.clock)
        t.update(stopped_by="limit", stopped_why=WHY)   # the person pressed Stop on a limit-stopped task
        self.terms = [{"address": "t5", "labels": {"shepherdr.role": "worker"}, "status": {"state": "blocked"}}]
        with self.assertRaises(LG.Refused) as no:
            self.resume()
        self.assertNotIn("Use switch", str(no.exception), "the way out is the person's yes, not another command")
        mid = self.wrote("c1", "Yes, restart them all")
        started = self.resume(chat_yes=mid)
        self.assertEqual(self.killed, ["t5"], "the stopped agent ends before its session starts again")
        self.assertEqual(started[0]["by"], "resume")
        self.assertEqual(started[0]["by"].chat["words"], "Yes, restart them all")

    def test_a_working_agent_still_says_to_use_switch(self):
        t = {"id": 1, "title": "x", "state": "running", "space": "sp1", "agents": [{"agent": "claude", "at": 1}]}
        self.s.data["tasks"].append(t)
        self.terms = [{"address": "t5", "labels": {"shepherdr.role": "worker"}, "status": {"state": "working"}}]
        with self.assertRaises(G.Fail) as no:
            self.resume()
        self.assertIn("Use switch to replace it", str(no.exception))
        self.assertEqual(self.killed, [])


class Wiring(unittest.TestCase):
    def test_the_tick_runs_it_after_the_recover_pass(self):
        keys = [k for k, _ in tick.PASSES]
        self.assertEqual(keys[keys.index("recover_error") + 1], "carry_on_error")
        with open(os.path.join(ROOT, "mods", "tasks", "bin", "shepherdr_task", "automations.py")) as f:
            src = f.read()
        self.assertLess(src.index("recover_pass(report)"), src.index("carry_on_pass(report)"))

    def test_the_setting_is_declared_on_by_default(self):
        from shepherdr_task.settings_schema_gen import DATA
        row = next(r for r in DATA["settings"] if r["key"] == PS.SETTING)
        self.assertEqual((row["label"], row["type"], row["default"], row["group"]),
                         ("After a plan limit: carry on by itself", "bool", True, "working"))

    def test_the_assistant_template_names_the_switch(self):
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            text = f.read()
        line = next(x for x in text.splitlines() if "Never restart an agent on your own" in x)
        self.assertIn("After a plan limit: carry on by itself", line)
        self.assertIn("--chat-yes", line)


if __name__ == "__main__":
    unittest.main()
