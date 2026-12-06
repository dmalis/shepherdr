"""Agent state: a worker's state (working, back at work, stalled), its terminal, the machines it runs on and the rounds that watch it."""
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
from task_kit import Store, WAIT_HC, home_round, home_world, unmarked


class AutomationMachine(unittest.TestCase):
    """auto list/show --json say whose an automation is: none here, the machine through --on (SHEP-43)."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.cli as cli
        self.cli, self.answer = cli, ""
        p = mock.patch.object(cli, "remote_run", lambda m, argv: subprocess.CompletedProcess(argv, 0, self.answer, ""))
        p.start()
        self.addCleanup(p.stop)

    def remote(self, argv, answer):
        from unittest import mock
        import io
        self.answer = json.dumps(answer)
        with mock.patch.object(sys, "stdout", io.StringIO()) as out:
            self.cli.remote("vm-b", argv)
        return json.loads(out.getvalue())

    def test_a_list_from_another_machine_names_it(self):
        got = self.remote(["auto", "list", "--json", "--all"], [{"ref": "X-A1", "folder": "/w", "machine": None}])
        self.assertEqual(got[0]["machine"], "vm-b")

    def test_one_from_another_machine_names_it(self):
        got = self.remote(["auto", "show", "--json", "X-A1"], {"ref": "X-A1", "folder": "/w", "machine": None})
        self.assertEqual(got["machine"], "vm-b")

    def test_a_feed_is_left_as_it_is(self):
        got = self.remote(["auto", "feed", "--json"], {"folder": "/w", "prefix": "X", "tasks": []})
        self.assertNotIn("machine", got)

    def test_here_it_names_none(self):
        import shepherdr_task.automations as au
        s = type("S", (), {"loc": {"folder": "/w"}, "prefix": "X", "data": {}})()
        with __import__("unittest").mock.patch.object(au, "settings_for", lambda s, sp: {"automations": {}}):
            v = au.auto_view(s, {"id": 1, "title": "t"})
        self.assertIsNone(v["machine"])


class SchedulerRound(unittest.TestCase):
    """The scheduler's round (automations.one_pass) and the window's or service's tick share one lock,
    both every 15 s. SHEP-34: a round that found the tick holding it skipped, and in step with the
    tick it skipped every time, so nothing after the tick ever ran."""

    def test_a_round_waits_for_the_tick_and_runs(self):
        import fcntl
        import threading
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.automations as au
        import shepherdr_task.home as home
        store = tempfile.mkdtemp()
        ran = []
        patches = [mock.patch.object(au, "STORE", store), mock.patch.object(au, "SEEN", os.path.join(store, ".seen.json")),
                   mock.patch.object(au, "store_files", lambda *a: []), mock.patch.object(home, "home_pass", ran.append)]
        patches += [mock.patch.object(au, n, lambda *a, **k: None) for n in (
            "stopped_pass", "archive_pass", "news_pass", "ended_pass", "cli_check_pass", "machines_pass")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        # a tick holds the lock as the round starts, and lets go a moment later
        tick = open(os.path.join(store, ".tick.lock"), "a")
        fcntl.flock(tick, fcntl.LOCK_EX)
        threading.Timer(0.5, lambda: (fcntl.flock(tick, fcntl.LOCK_UN), tick.close())).start()
        au.one_pass({})
        self.assertEqual(len(ran), 1, "the round gave way to the tick and skipped its passes")
        self.assertTrue(os.path.exists(os.path.join(store, ".seen.json")))
        # a lock held past the wait: this round skips, the scheduler tries again in 15 s
        with open(os.path.join(store, ".tick.lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with mock.patch.object(au, "LOCK_WAIT_S", 0.3):
                au.one_pass({})
        self.assertEqual(len(ran), 1)


class TickAsPasses(unittest.TestCase):
    """Layer 3b: the tick is a list of passes (tick.PASSES) and the scheduler's round a list of steps after its folders
    (automations.ROUND_AFTER). The order is what each pass relies on; one that raises never stops the rest."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.automations as au
        import shepherdr_task.tick as tick
        self.au, self.tick = au, tick
        self.store = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.store, True)
        self.said = []
        for p in (mock.patch.object(tick, "STORE", self.store), mock.patch.object(tick, "say", lambda args, report, words: self.said.append(report)),
                  mock.patch.object(au, "STORE", self.store), mock.patch.object(au, "SEEN", os.path.join(self.store, ".seen.json")),
                  mock.patch.object(au, "store_files", lambda *a: [])):
            p.start()
            self.addCleanup(p.stop)

    def test_the_tick_runs_these_passes_in_this_order(self):
        self.assertEqual([k for k, _ in self.tick.PASSES], [
            "record_error", "stopped_error", "recover_error", "carry_on_error", "reviewers_error", "archive_error", None, "daily_note_error", "switch_offer_error",
            "news_error", "reconcile_error", "receipts_error", "replies_error", "ended_error", "logs_error", "browser_error", "leftovers_error",
            "kept_error"])

    def test_a_pass_that_raises_is_said_under_its_key_and_the_rest_run(self):
        from types import SimpleNamespace
        from unittest import mock
        ran = []

        def fine(name):
            return lambda report, folder: ran.append(name)

        def broken(report, folder):
            raise RuntimeError("it broke")
        passes = (("a_error", fine("a")), ("b_error", broken), (None, fine("folders")), ("c_error", fine("c")))
        with mock.patch.object(self.tick, "PASSES", passes):
            self.tick.cmd_tick(SimpleNamespace(folder=None, machine=None, hold=None))
        self.assertEqual(ran, ["a", "folders", "c"])
        self.assertEqual(self.said[-1]["b_error"], "it broke")
        self.assertNotIn("a_error", self.said[-1])

    def test_the_folders_turn_is_the_ticks_own_and_its_error_stops_it(self):
        from types import SimpleNamespace
        from unittest import mock

        def folders(report, folder):
            raise RuntimeError("folders")
        with mock.patch.object(self.tick, "PASSES", ((None, folders), ("later_error", lambda r, f: self.fail("ran after")))):
            with self.assertRaises(RuntimeError):
                self.tick.cmd_tick(SimpleNamespace(folder=None, machine=None, hold=None))

    def test_the_round_after_its_folders_runs_these_steps_in_this_order(self):
        self.assertEqual([k for k, _ in self.au.ROUND_AFTER], [
            "archive", "news", "ending done agents", "task temp folders", "lost logs", "cli check", "machines", "home",
            "kept writes"])

    def test_a_step_that_raises_is_said_under_its_label_and_the_rest_run(self):
        import contextlib
        import io
        from unittest import mock
        ran = []

        def broken(report):
            raise RuntimeError("it broke")
        steps = (("first", broken), ("second", ran.append))
        out = io.StringIO()
        from shepherdr_task import logs
        logs.setup("scheduler", echo=True)   # as the scheduler sets it: its terminal says each line
        self.addCleanup(logs.setup, "shepherdr-task")
        with mock.patch.object(self.au, "ROUND_AFTER", steps), contextlib.redirect_stdout(out):
            self.au.one_pass({})
        self.assertEqual(len(ran), 1)
        said = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertIn(("first failed", "RuntimeError: it broke"), [(x["msg"], x["cause"]) for x in said])


class MemoryGuardRepeat(unittest.TestCase):
    """#1047: memory hovering at 85-86% toasted every tick: each dip to 85% removed the guard file and with it
    the time of the last alert. Now one alert per 30 min while it stays near the limit."""

    def test_one_alert_while_memory_hovers(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.tick as tick
        import shepherdr_task.machine as machine
        store = tempfile.mkdtemp()
        mem, clock, labels = [86], [10_000_000], []
        ok = type("R", (), {"returncode": 0})()
        for obj, name, value in ((tick, "GUARD_FILE", os.path.join(store, ".memory-guard.json")),
                                 (machine, "sample", lambda: {"memory": mem[0]}), (tick, "now", lambda: clock[0]),
                                 (tick, "end_done_pass", lambda r, pressed=False: []),
                                 (tick, "hc_json", lambda *a: {"state": "live"} if a[0] == "get" else {"terminals": []}),
                                 (tick, "run", lambda argv: (labels.append(argv), ok)[1]), (tick, "machine_name", lambda: "vm")):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        for reading in [86, 85, 86, 85, 86, 86, 85, 86]:  # one tick every 15 s for two minutes
            mem[0] = reading
            tick.memory_guard({})
            clock[0] += 15_000
        self.assertEqual(len(labels), 1, "alerted again after a dip to the limit")
        clock[0] += tick.GUARD_ALERT_EVERY_MS
        mem[0] = 86
        tick.memory_guard({})
        self.assertEqual(len(labels), 2, "half an hour on, still high: told again")
        # well under: forgotten, so a new climb is told at once
        mem[0] = 60
        tick.memory_guard({})
        self.assertFalse(os.path.exists(tick.GUARD_FILE))
        clock[0] += 15_000
        mem[0] = 90
        tick.memory_guard({})
        self.assertEqual(len(labels), 3)

    def test_its_alert_label_goes_once_memory_is_back_under(self):
        """SHEP-246: the guard's shepherdr.alert stayed on the scheduler for days after memory dropped (a phone's glance
        listed "Memory at 90%" at 7%): back under, the label goes; an agent's own alert there stays."""
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.tick as tick
        import shepherdr_task.machine as machine
        store = tempfile.mkdtemp()
        mem, labels = [60], []
        held = [json.dumps({"id": "a1", "at": 1, "title": "Memory at 90%", "body": "x", "about": True, "task": "vm"})]
        ok = type("R", (), {"returncode": 0})()
        for obj, name, value in ((tick, "GUARD_FILE", os.path.join(store, ".memory-guard.json")),
                                 (machine, "sample", lambda: {"memory": mem[0]}), (tick, "now", lambda: 10_000_000),
                                 (tick, "end_done_pass", lambda r, pressed=False: []),
                                 (tick, "hc_json", lambda *a: {"state": "live", "labels": {"shepherdr.alert": held[0]}} if a[0] == "get" else {"terminals": []}),
                                 (tick, "run", lambda argv: (labels.append(argv), ok)[1]), (tick, "machine_name", lambda: "vm"),
                                 (tick, "_guard_label_checked", False)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        # a label left by an older version, no guard file: cleared once at the scheduler's start
        tick.memory_guard({})
        self.assertEqual(labels, [["hc", "label", tick.SCHEDULER, "shepherdr.alert="]])
        tick.memory_guard({})
        self.assertEqual(len(labels), 1, "checked once, not every tick")
        # high, alerted, then back under: cleared
        mem[0] = 92
        tick.memory_guard({})
        self.assertEqual(len(labels), 2)
        mem[0] = 50
        tick.memory_guard({})
        self.assertEqual(labels[-1], ["hc", "label", tick.SCHEDULER, "shepherdr.alert="])
        # an agent's own alert on that terminal is not the guard's: left alone
        held[0] = json.dumps({"id": "b2", "at": 1, "title": "Look now", "body": "y"})
        with open(tick.GUARD_FILE, "w") as f:
            json.dump({"alerted": 1}, f)
        n = len(labels)
        tick.memory_guard({})
        self.assertEqual(len(labels), n)


class HomeLead(unittest.TestCase):
    """#1029: with windows on two machines, the hub (the one the others link to) keeps the overview;
    each window still tells its own home Assistant its own health. home_pass with a fake world."""

    CFG = {"machines": {"mini": {"home": True}, "laptop": {"home": True}}}

    def setUp(self):
        sys.path.insert(0, BIN)
        import shepherdr_task.home as home
        import shepherdr_task.machines as machines
        self.home, self.machines = home, machines
        self.store = tempfile.mkdtemp()

    def round(self, world, here, **kw):
        return home_round(self.home, self.machines, world, here, self.store, cfg=self.CFG, **kw)

    def overview(self, sent):
        return [(to, l) for to, l in sent if l.startswith("<shepherdr-overview")]

    def lead(self, name):
        with open(os.path.join(self.store, f".home-{name}.json")) as f:
            return json.load(f)["lead"]

    def test_the_hub_leads_and_each_window_tells_its_own_health(self):
        world = home_world()
        mini, laptop = self.round(world, "mini"), self.round(world, "laptop")
        # The mini (more machines link to it) leads: both machines' news and the laptop's health, once.
        ov = self.overview(mini)
        self.assertEqual({to for to, _ in ov}, {"t1"})
        self.assertEqual(sorted(l.split(">", 1)[1].split("<")[0] for _, l in ov),
                         ["Machine laptop: Disk crossed its alert limit (Disk 97%)", "laptop · ~/shop: SHOP-2 needs you", "~/shop: SHOP-1 needs you"])
        self.assertEqual(self.overview(laptop), [], "the laptop sent the overview too")
        # Health: each window tells its own home Assistant, never the other's.
        health = lambda sent: [to for to, l in sent if l.startswith("<shepherdr-health")]
        self.assertEqual(health(mini), ["t1"])
        self.assertEqual(health(laptop), ["t2"])
        self.assertEqual((self.lead("mini"), self.lead("laptop")), (None, "mini"))

    def test_shep_310_a_broken_link_reaches_home_health_once_with_what_to_do(self):
        world = home_world()
        world["mini"]["stale_links"] = [{"name": "vm-demo", "answers": "e5a9"}]
        line = lambda sent: [(to, l) for to, l in sent if 'event="link-stale"' in l]
        [(to, l)] = line(self.round(world, "mini", at=1))
        self.assertEqual(to, "t1", "this machine's own home Assistant")
        self.assertIn("The link to vm-demo is broken: a different herdr-core answers there now", l)
        self.assertIn("Run `shepherdr-task carry-over` here", l)
        self.assertEqual(line(self.round(world, "mini", at=1 + 61000)), [], "told once")
        world["mini"]["stale_links"] = [{"name": "vm-demo", "answers": "f00d"}]
        self.assertEqual(len(line(self.round(world, "mini", at=1 + 122000))), 1, "yet another core there is news again")
        # the stale_links fact itself: from herdr-core's own words on the link (hc machine ls)
        from unittest import mock
        ms = [{"name": "vm-demo", "id": "4f97", "state": "unreachable", "why": 'a different core answers there ("e5a9")', "target": "vm-demo.example.test", "session": "shepherdr"},
              {"name": "vm-off", "id": "1234", "state": "unreachable", "why": "ssh: connect timed out"}]
        with mock.patch.object(self.machines, "connected_machines", lambda: ms):
            self.assertEqual([(x["name"], x["id"], x["answers"]) for x in self.machines.stale_links()], [("vm-demo", "4f97", "e5a9")])
            with mock.patch.object(self.home, "read_settings", lambda: {}), mock.patch.object(self.home, "_core_file", lambda n: None), \
                    mock.patch.object(self.home, "main_here", lambda: True):
                rep = self.home.local_report(news_only=True)
        self.assertEqual(rep["stale_links"], [{"name": "vm-demo", "answers": "e5a9"}])

    def test_a_news_line_with_more_attributes_keeps_its_task_and_event(self):
        """A feedback report's news line carries key= too: the overview still reads its task and event, never
        the tag's attributes as words."""
        world = home_world()
        world["mini"]["news"] = [{"space": "sp-shop", "folder": "~/shop", "lines": [
            '<shepherdr-news task="SHOP-1" event="feedback" key="fb-1">"Fix login" feedback: the button is small</shepherdr-news>']}]
        [l] = [l for _, l in self.overview(self.round(world, "mini")) if "SHOP-1" in l]
        self.assertIn('task="SHOP-1"', l)
        self.assertIn('event="feedback"', l)
        self.assertNotIn("key=", l.split(">", 1)[1])

    def test_a_hub_that_doesnt_link_back_gets_none_of_the_others_news(self):
        """#1188: the mini can't reach the laptop, so its home Assistant never gets the laptop's news
        (it could only sum up items it can't check); the laptop's own home Assistant keeps them."""
        world = home_world(mini_links_laptop=False)
        mini, laptop = self.round(world, "mini"), self.round(world, "laptop")
        self.assertEqual([l.split(">", 1)[1].split("<")[0] for _, l in self.overview(mini)], ["~/shop: SHOP-1 needs you"])
        self.assertEqual(self.lead("laptop"), "mini")
        self.assertNotIn("mini/t1", {to for to, _ in laptop}, "the laptop sent its news to a home Assistant that can't reach it")
        self.assertEqual([(to, l.split(">", 1)[1].split("<")[0]) for to, l in self.overview(laptop)], [("t2", "~/shop: SHOP-2 needs you")])

    def test_stale_overview_lines_are_dropped(self):
        """#1188: overview lines queued for another machine's home Assistant (an older version's way),
        or waiting over OVERVIEW_KEEP_MS (30 min), are never sent."""
        world, t = home_world(mini_links_laptop=False), 10 ** 12
        path = os.path.join(self.store, ".home-laptop.json")
        old = lambda to, text, at: {"to": to, "line": f'<shepherdr-overview machine="laptop">{text}</shepherdr-overview>', "at": at}
        with open(path, "w") as f:
            json.dump({"at": 0, "outbox": [old("home:mini", "queued for the mini", t - 1000),
                                           old("home:local", "long ago", t - 31 * 60000),
                                           old("home:local", "a minute ago", t - 60000)]}, f)
        world["laptop"]["news"] = []
        sent = self.round(world, "laptop", at=t)
        self.assertEqual([(to, l.split(">", 1)[1].split("<")[0]) for to, l in self.overview(sent)], [("t2", "a minute ago")])
        with open(path) as f:
            self.assertEqual(json.load(f)["outbox"], [])

    def test_a_lone_window_leads(self):
        world = {"mini": dict(home_world()["mini"], links=[], linked_by=0)}
        sent = self.round(world, "mini")
        self.assertEqual([l.split(">", 1)[1].split("<")[0] for _, l in self.overview(sent)], ["~/shop: SHOP-1 needs you"])
        self.assertEqual({to for to, _ in sent}, {"t1"})

    def test_only_what_needs_the_person_from_a_space_with_its_own_assistant(self):
        """GitHub #1126: a space's own live Assistant got its news and acts on it; the overview keeps only what needs
        the person (needs-you, failed), not every ready, done or working-again line."""
        world = {"mini": dict(home_world()["mini"], links=[], linked_by=0)}
        line = lambda task, ev, words: f'<shepherdr-news task="{task}" event="{ev}">{words}</shepherdr-news>'
        world["mini"]["news"] = [{"to": "t9", "space": "sp-shop", "folder": "~/shop", "lines": [
            line("SHOP-1", "ready", "SHOP-1 is ready"), line("SHOP-2", "done", "SHOP-2 is done"),
            line("SHOP-3", "working-again", "SHOP-3 is working again"), line("SHOP-4", "stalled", "SHOP-4 looks stuck"),
            line("SHOP-5", "needs-you", "SHOP-5 needs you"), line("SHOP-6", "failed", "SHOP-6 stopped"),
            # dmalis/shepherdr#114: a wait its Assistant handles, as a needs-you line was before
            line("SHOP-7", "waiting", "SHOP-7 is waiting")]}]
        sent = self.round(world, "mini")
        self.assertEqual([l.split(">", 1)[1].split("<")[0] for _, l in self.overview(sent)],
                         ["~/shop: SHOP-5 needs you", "~/shop: SHOP-6 stopped", "~/shop: SHOP-7 is waiting"])

    def test_two_way_ties_agree(self):
        """Both link to each other and as many machines link to each: the lower core id leads, seen from either."""
        world = home_world()
        world["mini"]["linked_by"] = world["laptop"]["linked_by"] = 1
        self.round(world, "mini"), self.round(world, "laptop")
        self.assertEqual((self.lead("mini"), self.lead("laptop")), ("laptop", None))

    def test_a_lead_gone_quiet_is_taken_over_later(self):
        world, t = home_world(), 10 ** 12
        self.round(world, "laptop", at=t)
        # one missed answer: the laptop still gives way (nothing doubled), and waits to tell the mini
        sent = self.round(world, "laptop", at=t + 60000, down=("mini",))
        self.assertEqual(self.overview(sent), [])
        # gone longer than LEAD_KEEP_MS: the laptop keeps the overview itself
        sent = self.round(world, "laptop", at=t + self.home.LEAD_KEEP_MS + 120000, down=("mini",))
        self.assertTrue(self.overview(sent))
        self.assertEqual({to for to, _ in self.overview(sent)}, {"t2"})

    def test_link_facts_counts_who_links_here(self):
        from unittest import mock
        core = tempfile.mkdtemp()
        for name, d in (("core.json", {"id": "c-mini", "name": "mini"}),
                        ("peers.json", {"c-laptop": {"name": "laptop", "calls_me": "mini"}, "c-vm": {"name": "vm", "calls_me": "mini"}})):
            with open(os.path.join(core, name), "w") as f:
                json.dump(d, f)
        with mock.patch.object(self.machines, "_core_dir", lambda: core), \
                mock.patch.object(self.machines, "connected_machines", lambda: [{"name": "laptop", "id": "c-laptop", "state": "connected"},
                                                                               {"name": "old", "id": "c-old", "state": "disconnected"}]), \
                mock.patch.object(self.home, "main_here", lambda: True), mock.patch.object(self.home, "read_settings", lambda: {}):
            f = self.home.link_facts()
        self.assertEqual(f, {"core": "c-mini", "core_name": "mini", "overview": True, "links": ["c-laptop"], "linked_by": 2})


class BackToWork(unittest.TestCase):
    """A Ready task that goes back to work is Working again (busy_again(), back_to_work()), and
    Accept retries a merge that failed once. In memory: hc, git and gh are never run."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.agents as agents
        from cmdspace import commands
        import shepherdr_task.news as news
        import shepherdr_task.tick as tick
        self.agents, self.commands, self.news, self.tick, self.mock = agents, commands, news, tick, mock
        with open(os.path.join(ROOT, "core", "back-to-work.cases.json")) as f:
            self.cases = json.load(f)

        def never(*a, **k):
            raise AssertionError("ran a program")
        self.live = []  # the task's agents now (hc records)
        self.store = Store([])
        for mod, name, value in ((commands, "run", never), (commands, "git", never), (commands, "gh", never),
                                 (commands, "open_store", lambda args, write=True, wait=None: self.store),
                                 (commands, "view", lambda s, t, live=None, helpers=(): dict(t)), (commands, "say", lambda *a: None),
                                 (commands, "live_agents", lambda key: self.live), (commands, "detail", lambda k: k),
                                 (commands, "refresh_sessions", lambda *a: None),
                                 (tick, "live_agents", lambda key: self.live), (tick, "detail", lambda k: k)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def agent(self, a):
        """A case's agent as hc gives it."""
        return {"address": a["address"], "status": {"state": a["status"]}, "turn": a["turn"], "labels": {"shepherdr.role": a["role"]}}

    def ready(self, **more):
        t = {"id": 7, "title": "Web client", "state": "ready", "ready_at": 1, "ready_turns": {"t1": 5}, "agents": [], **more}
        t.setdefault("set", {}).setdefault("proof", "off")  # SD-576: not about Proof (on, none yet: it holds)
        self.store.data["tasks"] = [t]
        return t

    def args(self, **kw):
        import argparse
        return argparse.Namespace(id="SHEP-7", json=True, folder=None, **kw)

    def test_the_rule_is_cores(self):
        """The cases core/tasks.test.js checks busyAgain() on."""
        with self.mock.patch.object(self.agents, "now", lambda: self.cases["now"]):
            for c in self.cases["cases"]:
                self.assertEqual(self.agents.busy_again(c["task"], [self.agent(a) for a in c["live"]]), c["expect"], c["name"])

    def test_its_status_is_working_again(self):
        t = self.ready()
        self.assertEqual(self.agents.task_status(t, [self.agent({"address": "t1", "status": "working", "turn": 5, "role": "worker"})]),
                         ("working", None, "Working again"))
        # still finishing the turn it said ready in: not Working again, but not Ready yet either (SHEP-148)
        self.assertEqual(self.agents.task_status(t, [self.agent({"address": "t1", "status": "working", "turn": 4, "role": "worker"})]),
                         ("working", None, None))
        self.assertEqual(self.agents.task_status(t, [self.agent({"address": "t1", "status": "idle", "turn": 5, "role": "worker"})])[0], "ready")

    def test_a_turn_nobody_asked_for_keeps_it_ready(self):
        """#1082: a Ready task's Claude compacted (or showed a toast, or a background job's notice woke it): no message
        from anyone, so it stays Ready (no working-again, no second ready news); a message sent to it is new work."""
        log = os.path.join(tempfile.mkdtemp(), "s.jsonl")
        stamp = lambda ms: datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        user = lambda ms, content, **more: json.dumps({"type": "user", "isSidechain": False, "timestamp": stamp(ms),
                                                         "message": {"role": "user", "content": content}, **more}) + "\n"
        ready_at = 1_800_000_000_000
        with open(log, "w") as f:
            f.write(user(ready_at - 600_000, "Build the login page"))
            f.write(user(ready_at + 60_000, "This session is being continued from a previous conversation...", isCompactSummary=True))
            f.write(user(ready_at + 90_000, "<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>\n</task-notification>"))
        t = self.ready(ready_at=ready_at, agents=[{"address": "t1", "log": log}])
        working = [self.agent({"address": "t1", "status": "working", "turn": 5, "role": "worker"})]
        self.assertFalse(self.agents.busy_again(t, working))
        self.assertEqual(self.agents.task_status(t, working), ("ready", None, None))
        # the tick leaves it Ready while that turn runs, and once it ends with nothing changed
        report = {}
        self.live = working
        with self.mock.patch.object(self.tick, "mid_turn_agents", lambda live, look=None: live):
            self.tick.back_pass(self.store, t, report)
        self.assertEqual((t["state"], report), ("ready", {}))
        # someone writes to it: Working again
        with open(log, "a") as f:
            f.write(user(ready_at + 120_000, "Also add a logout button"))
        self.assertTrue(self.agents.busy_again(t, working))
        self.assertEqual(self.agents.task_status(t, working), ("working", None, "Working again"))

    def test_a_problem_its_agent_is_on_reads_working(self):
        """SHEP-8: the cases core/tasks.test.js checks place() on (core/on-it.cases.json)."""
        with open(os.path.join(ROOT, "core", "on-it.cases.json")) as f:
            on = json.load(f)
        with self.mock.patch.object(self.agents, "now", lambda: on["now"]):
            for c in on["cases"]:
                why = self.agents.REASONS["question"] if c["expect"]["why"] == "QUESTION" else c["expect"]["why"]
                got = self.agents.task_status(dict(c["task"], id=7), [self.agent(a) for a in c["live"]])
                self.assertEqual(got, (c["expect"]["status"], c["expect"]["needs"], why), c["name"])

    def test_failing_checks_need_you_only_once_its_agent_stops_on_them(self):
        """SHEP-8 end to end: the tick finds the check failing on a Ready task; its agent at work on it
        (back at work, then waiting on CI with its own status) reads Working; idle with the check still
        failing once its line is stale, Needs you; the fix pushed and the check gone, the problem too."""
        t = self.ready(space="sp1", mode="worktree", worktree="/w", branch="b", pr={"number": 3, "repo": "o/r", "checked": 0})
        red = {"state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": "a",
               "statusCheckRollup": [{"name": "check", "conclusion": "FAILURE"}]}
        views = [red]
        clock = [10_000_000]
        for mod, name, value in ((self.tick, "pr_view", lambda t: views[0]), (self.tick, "pr_news", lambda *a: None),
                                 (self.tick, "now", lambda: clock[0]), (self.agents, "now", lambda: clock[0]),
                                 (self.commands, "now", lambda: clock[0])):
            p = self.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        status = lambda: self.agents.task_status(t, self.live)
        worker = lambda st, turn: [self.agent({"address": "t1", "status": st, "turn": turn, "role": "worker"})]
        # its agent is already at work when the failure is found: Working, not Needs you
        self.live = worker("working", 5)
        self.tick.facts(self.store, t, {"attention": []})
        self.assertEqual(t["attention"], "Checks failing: check.")
        self.assertEqual(status(), ("working", None, "Working again"))
        # the tick takes it back to work; it says what it does and waits on CI in the background
        self.tick.back_pass(self.store, t, {})
        self.assertEqual(t["state"], "running")
        clock[0] += 60_000
        self.commands.cmd_status(self.args(text="Re-running CI", done=95, left=None))
        self.live = worker("idle", 6)
        self.assertEqual(status(), ("working", None, None))
        # 40 minutes on, idle, the check still failing: nobody is on it
        clock[0] += 40 * 60_000
        t["pr"]["checked"] = 0
        self.tick.facts(self.store, t, {"attention": []})
        self.assertEqual(status(), ("needs", "attention", "Checks failing: check."))
        # its fix pushed, the failure gone: so is the problem
        views[0] = dict(red, statusCheckRollup=[{"name": "check", "status": "IN_PROGRESS"}])
        t["pr"]["checked"] = 0
        self.tick.facts(self.store, t, {"attention": []})
        self.assertNotIn("attention", t)

    def test_ready_again_when_its_own_turn_changed_nothing(self):
        """SHEP-133: a background job's notice (or a question in its chat) wakes a Ready task's agent;
        it answers and goes quiet with nothing new. Ready again, not Needs you."""
        wt = tempfile.mkdtemp()
        said = {"text": "Proof published", "at": 1, "set": 1}
        t = self.ready(mode="worktree", worktree=wt, branch="b", head="abc", progress=dict(said))
        repo = {"head": "abc", "dirty": ""}
        p = self.mock.patch.object(self.tick, "git", lambda cwd, *a: (True, repo["head"] if a[0] == "rev-parse" else repo["dirty"], ""))
        p.start()
        self.addCleanup(p.stop)
        worker = lambda st, turn: [dict(self.agent({"address": "t1", "status": st, "turn": turn, "role": "worker"}), agent="claude")]
        # woken: Working again (its Assistant hears it), Herdr's line
        self.live = worker("working", 5)
        self.tick.tick_store(self.store, {"started": []})
        self.assertEqual((t["state"], t["back"]["auto"], t["progress"]["by"]), ("running", True, "shepherdr"))
        # still at work: stays so
        self.tick.tick_store(self.store, {"started": []})
        self.assertEqual(t["state"], "running")
        # its turn over, nothing new: Ready again, its own line back, the next turn new work again
        self.live = worker("idle", 6)
        report = {"started": []}
        self.tick.tick_store(self.store, report)
        self.assertEqual((t["state"], t["ready_turns"], t["progress"], report["ready_again"]), ("ready", {"t1": 6}, said, ["SHEP-7"]))
        self.assertNotIn("back", t)
        self.assertEqual(self.agents.task_status(t, self.live)[0], "ready")
        # woken again, and this time it commits, or leaves changes, or asks: stays Working (Needs you after the grace)
        for change in ({"head": "def"}, {"dirty": " M a.py"}):
            t.update(state="ready", ready_turns={"t1": 6})
            repo.update({"head": "abc", "dirty": "", **change})
            self.live = worker("working", 6)
            self.tick.tick_store(self.store, {"started": []})
            self.live = worker("idle", 7)
            self.tick.tick_store(self.store, {"started": []})
            self.assertEqual(t["state"], "running", change)

    def test_a_fix_asked_for_is_never_undone(self):
        """shepherdr-task fix or resume took it back: Working until its agent says ready, idle or not."""
        t = self.ready(mode="worktree", worktree=tempfile.mkdtemp(), branch="b", head="abc")
        p = self.mock.patch.object(self.tick, "git", lambda cwd, *a: (True, "abc" if a[0] == "rev-parse" else "", ""))
        p.start()
        self.addCleanup(p.stop)
        self.commands.back_to_work(self.store, t, "the person asked for a fix")
        self.assertNotIn("auto", t["back"])
        self.live = [dict(self.agent({"address": "t1", "status": "idle", "turn": 6, "role": "worker"}), agent="claude")]
        self.tick.tick_store(self.store, {"started": []})
        self.assertEqual(t["state"], "running")

    def test_ready_keeps_each_agents_next_turn(self):
        turns = self.agents.ready_turns([{"address": "t1", "status": {"state": "working"}, "turn": 4},
                                         {"address": "t2", "status": "idle", "turn": 2}])
        self.assertEqual(turns, {"t1": 5, "t2": 2})

    def test_fix_takes_it_back_to_work(self):
        t = self.ready(mode="worktree", worktree="/w", branch="b", merge_requested=5)
        self.store.loc["folder"] = "/main"
        with self.mock.patch.object(self.commands, "tell", lambda s, t, msg, args: ("t1", False)):
            self.commands.cmd_fix(self.args(reason="Checks failing: test."))
        self.assertEqual(t["state"], "running")
        self.assertEqual(t["back"]["why"], "asked to fix: Checks failing: test.")
        self.assertEqual(t["progress"]["text"], "Fixing: Checks failing: test.")
        self.assertNotIn("ready_turns", t)
        self.assertNotIn("merge_requested", t)

    def test_a_fix_withdrawn_stops_waking_it(self):
        """#1086: a fix request that no longer applies (fixed through another task; its worker told to stand down)
        is withdrawn: Ready again, no fix pending, and the tick doesn't raise the same problem at the same commit."""
        t = self.ready(mode="worktree", worktree="/w", branch="b", space="sp1",
                       pr={"number": 3, "repo": "o/r", "checked": 0, "news": {"text": "x", "at": 1, "since": 1}},
                       attention="Checks failing: check.", attention_head="a", attention_at=1)
        self.store.loc["folder"] = "/main"
        with self.mock.patch.object(self.commands, "tell", lambda s, t, msg, args: ("t1", False)):
            self.commands.cmd_fix(self.args(reason=None))
        self.assertEqual(t["state"], "running")
        self.live = [self.agent({"address": "t1", "status": "idle", "turn": 7, "role": "worker"})]
        self.commands.cmd_fix(self.args(reason=None, withdraw=True))
        self.assertEqual((t["state"], t["ready_turns"]), ("ready", {"t1": 7}))
        for k in ("back", "attention", "fix_requested", "handed_at", "progress"):
            self.assertNotIn(k, t)
        self.assertNotIn("news", t["pr"])
        self.assertEqual(self.agents.task_status(t, self.live)[0], "ready")
        # GitHub still says the same at the same commit: not raised again
        red = {"state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": "a", "statusCheckRollup": [{"name": "check", "conclusion": "FAILURE"}]}
        with self.mock.patch.object(self.tick, "pr_view", lambda t: red), self.mock.patch.object(self.tick, "pr_news", lambda *a: None):
            self.tick.facts(self.store, t, {"attention": []})
            self.assertNotIn("attention", t)
            # a new commit that fails again is a new problem
            red["headRefOid"] = "b"
            t["pr"]["checked"] = 0
            self.tick.facts(self.store, t, {"attention": []})
        self.assertEqual(t["attention"], "Checks failing: check.")
        self.assertNotIn("fix_withdrawn", t)

    def test_resume_takes_it_back_to_work(self):
        t = self.ready(space="sp1")
        with self.mock.patch.object(self.commands, "start_again", lambda *a, **k: ({"address": "t2"}, True)):
            self.commands.cmd_resume(self.args(space=None, agent=None, argv=None, parent=None))
        self.assertEqual((t["state"], t["back"]["why"], t["progress"]["text"]), ("running", "resumed", "Working again"))

    def test_resume_nudges_the_resumed_agent(self):
        """SHEP-189: a resumed session comes back with no message; resume sends it a carry-on, so it
        doesn't sit idle until someone writes to it."""
        self.ready(space="sp1")
        got = {}

        def fake(s, t, space, *a, **k):
            got.update(k)
            return {"address": "t2"}, True
        with self.mock.patch.object(self.commands, "start_again", fake):
            self.commands.cmd_resume(self.args(space=None, agent=None, argv=None, parent=None))
        self.assertEqual(unmarked(got.get("message")), self.commands.RESUME_NUDGE)
        self.assertIn("Carry on where you left off", got["message"])

    def test_accept_refuses_a_task_back_at_work(self):
        t = self.ready()
        self.live = [self.agent({"address": "t1", "status": "working", "turn": 5, "role": "worker"})]
        with self.assertRaises(self.commands.Fail) as no:
            self.commands.cmd_accept(self.args())
        self.assertIn("is working again", str(no.exception))
        self.assertEqual(t["state"], "running")
        self.assertNotIn("accepted_at", t)

    def test_the_tick_takes_it_back_and_the_news_says_so(self):
        t = self.ready(space="sp1")
        report = {}
        self.tick.back_pass(self.store, t, report)
        self.assertEqual(t["state"], "ready")  # nothing at work
        self.live = [self.agent({"address": "t1", "status": "working", "turn": 5, "role": "worker"})]
        self.tick.back_pass(self.store, t, report)
        self.assertEqual((t["state"], report["working_again"]), ("running", ["SHEP-7"]))
        self.assertEqual(self.news.news_line(self.store, t, {}, "working-again"),
                         '<shepherdr-news task="SHEP-7" event="working-again">"Web client" is working again: its agent is at work again</shepherdr-news>')

    def test_a_dead_agents_shell_is_no_agent(self):
        """#1022: a Codex worker that died mid-turn left its plain shell, hc still saying "working" (as real hc does
        after kill -9): the task stayed Working, a Ready one went back to work. Its leftover is no agent now, a fish
        running its agent (#780) still is, and resume retires the leftover terminal."""
        dead = {"address": "t1", "status": {"app": "codex", "state": "working"}, "turn": 9, "labels": {"shepherdr.role": "worker"},
                "agent": "bash", "foreground": {"name": "bash", "argv": ["/bin/bash", "-i"]}}
        fish = dict(dead, agent="fish", foreground={"name": "fish", "argv": ["fish", "-ic", "claude go; exec fish -i"]})
        live = dict(dead, agent="codex", foreground={"name": "codex", "argv": ["codex"]})
        self.assertEqual([k["agent"] for k in self.agents.mid_turn_agents([dead, fish, live])], ["fish", "codex"])
        # hc ls alone (no foreground): only a shell in front makes it look closer
        bare = {k: v for k, v in dead.items() if k != "foreground"}
        with self.mock.patch.object(self.agents, "detail", lambda k: dead if k["agent"] == "bash" else k):
            self.assertEqual(self.agents.mid_turn_agents([bare, {**bare, "agent": "codex"}]), [{**bare, "agent": "codex"}])
        t = self.ready(space="sp1")
        self.live = [dead]
        report = {}
        self.tick.back_pass(self.store, t, report)
        self.assertEqual(t["state"], "ready")
        self.assertNotIn("working_again", report)
        self.assertFalse(self.tick.at_work(self.store, t))
        # resume: the new agent starts, the old terminal goes
        killed = []
        self.live = [dict(dead, status=None)]
        with self.mock.patch.object(self.commands, "start_again", lambda *a, **k: ({"address": "t2"}, True)), \
                self.mock.patch.object(self.commands, "agent_running", lambda k: False), \
                self.mock.patch.object(self.commands, "stop_note", lambda *a, **k: None), \
                self.mock.patch.object(self.commands, "run", lambda args, **k: killed.append(args)):
            self.commands.cmd_resume(self.args(space=None, agent=None, argv=None, parent=None))
        self.assertEqual(killed, [["hc", "kill", "t1"]])

    def test_a_background_jobs_later_change_is_working_again(self):
        """#1108: a Ready worker's turn ended with its own background job still running and nothing changed yet: the
        turn stays unrecorded, so when the job changes the branch later the task is working again."""
        wt = tempfile.mkdtemp()
        t = self.ready(space="sp1", mode="worktree", worktree=wt, branch="b", head="a")
        heads, jobs = ["a"], [True]
        for name, value in (("git", lambda cwd, *a: (True, heads[0] if a[0] == "rev-parse" else "", "")),
                            ("own_work", lambda task, live, ready=False: jobs[0]),
                            ("last_question", lambda task, address=None: None)):
            p = self.mock.patch.object(self.tick, name, value)
            p.start()
            self.addCleanup(p.stop)
        report = {}
        self.live = [self.agent({"address": "t1", "status": "idle", "turn": 6, "role": "worker"})]
        self.tick.back_pass(self.store, t, report)
        self.assertEqual((t["state"], t["ready_turns"]), ("ready", {"t1": 5}))
        heads[0], jobs[0] = "c", False   # the job committed, then ended
        self.tick.back_pass(self.store, t, report)
        self.assertEqual((t["state"], report["working_again"]), ("running", ["SHEP-7"]))
        # a job that ends with nothing changed: its turn is recorded then
        t2 = self.ready(space="sp1", mode="worktree", worktree=wt, branch="b", head="c")
        self.tick.back_pass(self.store, t2, {})
        self.assertEqual((t2["state"], t2["ready_turns"]), ("ready", {"t1": 6}))

    def test_a_question_asked_between_two_ticks_is_heard(self):
        """#1000: GitHub news woke a Ready worker, it asked "pick one" in its own terminal and went quiet before
        any tick saw it working: the task stayed Ready and nobody heard. Its finished turn is seen now."""
        t = self.ready(space="sp1")  # said ready in turn 5 (ready_turns: the first new one)
        asked = {}
        p = self.mock.patch.object(self.tick, "last_question", lambda task, address=None: asked.get(address))
        p.start()
        self.addCleanup(p.stop)
        report = {}
        self.live = [self.agent({"address": "t1", "status": "idle", "turn": 5, "role": "worker"})]
        self.tick.back_pass(self.store, t, report)
        self.assertEqual(t["state"], "ready")  # its ready turn ended: nothing new
        # a whole turn since, nothing asked nor changed (a background job's notice): Ready, its turns moved on
        self.live = [self.agent({"address": "t1", "status": "idle", "turn": 6, "role": "worker"})]
        self.tick.back_pass(self.store, t, report)
        self.assertEqual((t["state"], t["ready_turns"]), ("ready", {"t1": 6}))
        self.assertNotIn("working_again", report)
        # the next one asks: back to work (Needs you once it stays quiet), and its Assistant hears
        asked["t1"] = "Which fix: A or B?"
        self.live = [self.agent({"address": "t1", "status": "idle", "turn": 7, "role": "worker"})]
        self.tick.back_pass(self.store, t, report)
        self.assertEqual((t["state"], report["working_again"]), ("running", ["SHEP-7"]))
        self.assertEqual(self.news.news_line(self.store, t, {}, "working-again"),
                         '<shepherdr-news task="SHEP-7" event="working-again">"Web client" is working again: its agent asked something</shepherdr-news>')
        # and the words: GitHub's news and the brief tell a woken Ready worker to ask with its question tool
        from shepherdr_task import ghnews, templates
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            worker = f.read()
        for words in (templates.WORKER_MD, worker):
            self.assertIn(templates.ASK_RULE, words)
            self.assertNotIn(templates.ASK_OLD, words)
        self.assertIn(templates.WORKER_MD_BEFORE_ASK, templates.OLD_WORKERS)  # an unedited old one gets today's
        with open(ghnews.__file__) as f:
            self.assertIn("ask the person with your CLI's question tool", f.read())

    def test_targeted_tests_before_ready(self):
        """A task runs the tests for what it touched; the full suite belongs to main and the release."""
        from shepherdr_task import ghnews, templates
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            worker = f.read()
        for words in (templates.WORKER_MD, worker):
            self.assertIn(templates.TESTS_RULE, words)
            self.assertNotIn(templates.TESTS_OLD, words)
            self.assertIn(templates.LIVE_RULE, words)
        self.assertIn(templates.WORKER_MD_BEFORE_TESTS, templates.OLD_WORKERS)  # an unedited old one gets today's
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            assistant = f.read()
        self.assertIn("never the whole suite; the full suite belongs to main", assistant)
        self.assertIn("add one small fix-forward task at once", assistant)
        with open(ghnews.__file__) as f:
            self.assertIn("add one small fix-forward task at once", f.read())

    def test_suggested_replies_hard_limit(self):
        """SHEP-463: every agent is told a suggested reply is at most 30 characters (what a phone's bubble holds, the
        web app's SUGGEST_CHARS), short but complete; an unedited old worker default gets today's."""
        from shepherdr_task import templates
        texts = {}
        for name in ("worker.md", "assistant.md"):
            with open(os.path.join(ROOT, "templates", name)) as f:
                texts[name] = f.read()
        for words in (templates.WORKER_MD, *texts.values()):
            self.assertIn(templates.LIMIT_RULE, words)
            self.assertNotIn("under about 40 characters", words)
            self.assertIn('never a bare "1"', words)
        self.assertIn("at most 30 characters", templates.LIMIT_RULE)
        self.assertIn(templates.WORKER_MD_BEFORE_LIMIT, templates.OLD_WORKERS)
        with open(os.path.join(ROOT, "web", "shared", "suggest.ts")) as f:
            self.assertIn("export const SUGGEST_CHARS = 30\n", f.read())

    def test_later_rounds_review_only_the_new_change(self):
        """#1116: a later review round reviews only what changed since the last reviewed commit, its reviewer splits
        must-fix from follow-up, and only must-fix findings cost a round; unedited old templates get today's."""
        from unittest import mock
        from shepherdr_task import templates
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            worker = f.read()
        with open(os.path.join(ROOT, "templates", "reviewer.md")) as f:
            reviewer = f.read()
        for words in (templates.WORKER_MD, worker):  # #1557 reworded the round limit after these
            self.assertIn(templates.DELTA_RULE.replace(templates.ROUNDS_DELTA_OLD, templates.ROUNDS_DELTA_RULE), words)
            self.assertIn(templates.MUST_RULE.replace(templates.ROUNDS_MUST_OLD, templates.ROUNDS_MUST_RULE), words)
            self.assertNotIn("the diff against the base branch and", words)
        for words in (templates.REVIEWER_MD, reviewer):
            self.assertIn(templates.REVIEWER_DELTA_RULE.replace(templates.REVIEWER_FIXCHECK_OLD, templates.REVIEWER_FIXCHECK_RULE), words)
            self.assertIn(templates.REVIEWER_MUST_RULE, words)
            self.assertNotIn(templates.REVIEWER_DELTA_OLD, words)
        self.assertIn(templates.WORKER_MD_BEFORE_DELTA, templates.OLD_WORKERS)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(templates, "TEMPLATES", d):
            with open(os.path.join(d, "reviewer.md"), "w") as f:
                f.write(templates.TEMPLATE_HEADS["reviewer"] + templates.REVIEWER_MD_BEFORE_DELTA)
            self.assertEqual(templates.instructions("reviewer"), templates.REVIEWER_MD.strip())

    # A merge that failed once (t75: "GraphQL: Something went wrong") never blocks the next Accept, and a pull
    # request merged meanwhile (by hand) makes the task done.
    def merging(self, views, merges):
        """Accept with GitHub giving these pull request views and merge results in turn."""
        views, merges = list(views), list(merges)
        done = []
        patches = [(self.commands, "pr_view", lambda t: views.pop(0)),
                   (self.commands, "merge_method", lambda repo: "--squash"),
                   (self.commands, "gh", lambda *a, **k: merges.pop(0)),
                   (self.commands, "watch_main", lambda *a: None), (self.commands, "update_main", lambda *a: None),
                   (self.commands, "drop_branch", lambda s, t: None),
                   (self.commands, "finish", lambda s, t, even_if_busy=False: (t.update(state="done"), done.append(t["id"])))]
        for mod, name, value in patches:
            p = self.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        return done

    def pr_task(self, **more):
        return self.ready(mode="worktree", worktree="/w", branch="b", pr={"number": 593, "repo": "o/r", "checked": 5}, **more)

    def test_only_the_persons_accept_passes_their_holds_at_githubs_merge(self):
        """SD-576, the Assistant's targeted fix: Accept merged its pull request as the person's own Accept whoever ran
        it. An agent's Accept (here, or sent to another machine: --by-agent) now meets every hold, read at the merge."""
        from shepherdr_task import landing, vision_hold
        got = []
        self.merging([], [])
        for mod, name, value in ((self.commands, "merge_now", lambda s, t, accept=False: got.append(accept)),
                                 (landing, "refused", lambda s, t, args, chat=False: None),
                                 (vision_hold, "refused", lambda s, t, args: None)):
            p = self.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        for person in (True, False):
            self.pr_task(head="a" * 40)
            with self.mock.patch.object(vision_hold, "by_person", lambda args=None, _p=person: _p and not args.by_agent):
                self.commands.cmd_accept(self.args(by_agent=False))
        self.pr_task(head="a" * 40)
        with self.mock.patch.object(vision_hold, "by_person", lambda args=None: not args.by_agent):
            self.commands.cmd_accept(self.args(by_agent=True))
        self.assertEqual(got, [True, False, False], "the person's Accept; an agent's here; an agent's sent elsewhere")

    def test_accept_tries_a_failed_merge_again(self):
        t = self.pr_task()
        fine = {"state": "OPEN", "mergeable": "MERGEABLE", "statusCheckRollup": [], "headRefOid": "abc"}
        self.merging([fine, fine, fine, {"state": "MERGED", "mergeCommit": {"oid": "f00"}}],
                     [(False, "", "GraphQL: Something went wrong"), (True, "", "")])
        with self.assertRaises(SystemExit):
            self.commands.cmd_accept(self.args())
        # 3.2: a failed merge is its agent's to fix; here none could be told, so it needs the person, saying why
        self.assertEqual(t["state"], "ready")
        self.assertTrue(t["attention"].startswith("GitHub didn't merge it: GraphQL: Something went wrong (and its agent couldn't be told"), t["attention"])
        self.assertEqual(t["merge_failed"], "GitHub didn't merge it: GraphQL: Something went wrong")
        self.assertEqual(t["pr"]["checked"], 0)  # the next tick reads it at once
        self.commands.cmd_accept(self.args())
        self.assertEqual((t["state"], t.get("merged")), ("done", True))

    def test_a_merge_right_away_that_fails_is_its_agents_to_fix(self):
        """Merge: right away. The agent saying ready hears at once that the merge failed, and the task stays Working."""
        t = self.pr_task()
        t.update(state="running", worktree=tempfile.mkdtemp())
        t.setdefault("set", {})["proof"] = "off"  # dmalis/shepherdr#215: no proof would hold its merge for the person
        t["pr"]["url"] = "https://github.example/o/r/pull/593"
        with self.mock.patch.object(self.commands, "github", lambda s: "o/r"), \
                self.mock.patch.object(self.commands, "pr_open", lambda s, task, repo, summary: task["pr"]), \
                self.mock.patch.object(self.commands, "merge_policy", lambda s, task: "auto"), \
                self.mock.patch.object(self.commands, "merge_now", lambda s, task, accept=False: "It conflicts with main."):
            msg = self.commands.finalize(self.store, t)
        self.assertIn("is ready, but: merging it failed: It conflicts with main.", msg)
        self.assertEqual((t["state"], t["merge_failed"]), ("running", "It conflicts with main."))
        # checks still running is no failure: it waits, Ready
        t.pop("merge_failed")
        with self.mock.patch.object(self.commands, "github", lambda s: "o/r"), \
                self.mock.patch.object(self.commands, "pr_open", lambda s, task, repo, summary: task["pr"]), \
                self.mock.patch.object(self.commands, "merge_policy", lambda s, task: "auto"), \
                self.mock.patch.object(self.commands, "merge_now", lambda s, task, accept=False: self.commands.CHECKS_RUNNING):
            msg = self.commands.finalize(self.store, t)
        self.assertIn("Merging it waits: Checks are still running.", msg)
        self.assertEqual((t["state"], t.get("merge_failed")), ("ready", None))
        self.assertFalse(self.commands.merge_waits("GitHub didn't merge it: nope"))
        self.assertTrue(self.commands.merge_waits("Couldn't reach pull request #5 on GitHub."))

    def test_a_failed_merge_goes_back_to_its_agent(self):
        """3.2 (step 37): a merge that fails is fixed by the agent itself: Working again, merge_failed says why in one
        line, its agent is told and asked to hand it in again; the next ready clears it."""
        t = self.pr_task()
        conflict = {"state": "OPEN", "mergeable": "CONFLICTING", "statusCheckRollup": [], "headRefOid": "abc"}
        self.merging([conflict], [])
        told = []
        with self.mock.patch.object(self.commands, "tell", lambda s, task, msg, args: (told.append(msg), ("t9", False))[1]), \
                self.assertRaises(SystemExit):
            self.commands.cmd_accept(self.args())
        self.assertEqual(t["state"], "running")
        self.assertTrue(t["merge_failed"].startswith("It conflicts"), t["merge_failed"])
        self.assertNotIn("attention", t)
        self.assertNotIn("accepted_at", t)
        self.assertIn("couldn't be merged: It conflicts", told[0])
        self.assertIn("shepherdr-task ready", told[0])
        self.assertEqual(t["progress"]["text"][:7], "Fixing:")

    def test_accept_finds_it_merged_by_hand(self):
        t = self.pr_task()
        t["attention"] = "GitHub didn't merge it: GraphQL: Something went wrong"
        self.merging([{"state": "MERGED", "mergeCommit": {"oid": "f00"}}], [])
        self.commands.cmd_accept(self.args())
        self.assertEqual((t["state"], t.get("merged")), ("done", True))
        self.assertNotIn("attention", t)

    def test_a_merge_that_errs_but_went_through_is_done(self):
        t = self.pr_task()
        fine = {"state": "OPEN", "mergeable": "MERGEABLE", "statusCheckRollup": [], "headRefOid": "abc"}
        self.merging([fine, {"state": "MERGED", "mergeCommit": {"oid": "f00"}}], [(False, "", "GraphQL: Something went wrong")])
        self.commands.cmd_accept(self.args())
        self.assertEqual((t["state"], t.get("merged")), ("done", True))

    # GitHub's merge queue (#742, #801, #802, #1045): the pull request joins the queue and the task stays
    # Merging until GitHub merged it, then its branch there goes. gh is never asked to delete the branch:
    # when it doesn't know about the queue it deletes it right after queueing, which closes the pull request.
    FINE = {"state": "OPEN", "mergeable": "MERGEABLE", "statusCheckRollup": [{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}],
            "headRefOid": "abc"}

    def gh_merges(self, views, merges):
        """merging(), with each gh call kept."""
        calls, merges = [], list(merges)
        done = self.merging(views, [])
        p = self.mock.patch.object(self.commands, "gh", lambda *a, **k: (calls.append(a), merges.pop(0))[1])
        p.start()
        self.addCleanup(p.stop)
        dropped = []
        p = self.mock.patch.object(self.commands, "drop_branch", lambda s, t: dropped.append(t["id"]))
        p.start()
        self.addCleanup(p.stop)
        return calls, done, dropped

    def test_accept_uses_the_repositorys_allowed_merge_method(self):
        from contextlib import ExitStack
        from shepherdr_task import github
        options = ("allow_squash_merge", "allow_merge_commit", "allow_rebase_merge")
        for i, flag in enumerate(("--squash", "--merge", "--rebase")):
            with self.subTest(flag=flag), ExitStack() as stack:
                settings = {k: j >= i for j, k in enumerate(options)}
                policy = stack.enter_context(self.mock.patch.object(github, "gh", return_value=(True, json.dumps(settings), "")))
                stack.enter_context(self.mock.patch.object(self.commands, "pr_view", side_effect=[
                    self.FINE, {"state": "MERGED", "mergeCommit": {"oid": "f00"}}]))
                merge = stack.enter_context(self.mock.patch.object(self.commands, "gh", return_value=(True, "", "")))
                for name in ("finish", "drop_branch", "watch_main", "update_main"):
                    stack.enter_context(self.mock.patch.object(self.commands, name))
                t = self.pr_task()
                self.assertIsNone(self.commands.merge_now(self.store, t, accept=True))
                # dmalis/shepherdr#201: GraphQL asked first; it says nothing here, so REST's settings decide
                self.assertEqual(policy.call_args_list[0].args[:2], ("api", "graphql"))
                self.assertEqual(policy.call_args_list[-1], self.mock.call("api", "repos/o/r"))
                self.assertIn(flag, merge.call_args.args)
                self.assertIn("abc", merge.call_args.args)

    def test_a_merge_queue_queues_it_and_it_is_not_done(self):
        t = self.pr_task()
        # gh that doesn't know the base has a queue (#1045): its merge call only queues it
        calls, done, dropped = self.gh_merges([self.FINE, self.FINE], [(True, "", "")])
        self.commands.cmd_accept(self.args())
        self.assertEqual(len(calls), 1)
        self.assertNotIn("--delete-branch", calls[0])
        self.assertEqual(calls[0][calls[0].index("--match-head-commit") + 1], "abc")
        self.assertEqual((t["state"], bool(t.get("merged")), done, dropped), ("ready", False, [], []))
        self.assertTrue(t["merge_queued"])
        self.assertNotIn("attention", t)
        self.assertEqual(self.agents.task_status(t, []), ("working", None, "In GitHub's merge queue"))

    def test_merge_again_while_queued_asks_github_nothing_more(self):
        t = self.pr_task()
        t["merge_queued"] = 1
        calls, done, _ = self.gh_merges([self.FINE], [])
        self.commands.cmd_merge(self.args())
        self.assertEqual((calls, done, t["state"]), ([], [], "ready"))

    def test_a_repo_without_a_queue_merges_then_drops_its_branch(self):
        t = self.pr_task()
        calls, done, dropped = self.gh_merges([self.FINE, {"state": "MERGED", "mergeCommit": {"oid": "f00"}}], [(True, "", "")])
        self.commands.cmd_accept(self.args())
        self.assertEqual(len(calls), 1)
        self.assertNotIn("--delete-branch", calls[0])
        self.assertEqual((t["state"], t.get("merged"), dropped), ("done", True, [7]))

    def queue_tick(self, v, entry=None, clock=10_000_000):
        """One tick pass over the task with GitHub saying v (and entry for its queue)."""
        got = {"done": [], "dropped": [], "asked": 0}

        def ask(t):
            got["asked"] += 1
            return entry
        for name, value in (("pr_view", lambda t: v), ("pr_news", lambda *a: None), ("now", lambda: clock),
                            ("queue_entry", ask), ("watch_main", lambda *a: None), ("update_main", lambda *a: None),
                            ("drop_branch", lambda s, t: got["dropped"].append(t["id"])),
                            ("finish", lambda s, t, even_if_busy=False: (t.update(state="done"), got["done"].append(t["id"])))):
            p = self.mock.patch.object(self.tick, name, value)
            p.start()
            self.addCleanup(p.stop)
        t = self.store.data["tasks"][0]
        t["pr"]["checked"] = 0
        report = {"attention": [], "done": []}
        self.tick.facts(self.store, t, report)
        return got, report

    def test_a_queued_pull_request_is_done_once_github_merged_it(self):
        t = self.pr_task()
        t["merge_queued"] = 10_000_000 - 1000
        got, _ = self.queue_tick(self.FINE, clock=10_000_000)
        self.assertEqual((t["state"], got["asked"]), ("ready", 0))  # just queued: not asked yet
        got, _ = self.queue_tick(self.FINE, {"in": True, "auto": False, "reason": None}, clock=20_000_000)
        self.assertEqual((t["state"], t.get("merge_queued"), got["asked"]), ("ready", 10_000_000 - 1000, 1))
        got, report = self.queue_tick({"state": "MERGED", "mergeCommit": {"oid": "f00"}})
        self.assertEqual((t["state"], t.get("merged"), got["dropped"], report["done"]), ("done", True, [7], [7]))

    def test_the_queue_removing_it_needs_you(self):
        t = self.pr_task()
        t["merge_queued"] = 1
        _, report = self.queue_tick(self.FINE, {"in": False, "auto": False, "reason": "The merge commit's checks failed"})
        self.assertNotIn("merge_queued", t)
        self.assertEqual(t["attention"], "GitHub's merge queue removed it: The merge commit's checks failed.")
        self.assertEqual(report["attention"], [7])
        # the next pass leaves that alone (nothing GitHub says about the pull request itself is wrong)
        self.queue_tick(self.FINE, clock=20_000_000)
        self.assertEqual(t["attention"], "GitHub's merge queue removed it: The merge commit's checks failed.")

    # #743: a base that requires an approving review: no merge tried, no Needs you; it merges once approved.
    def test_merge_after_checks_waits_calmly_for_an_approval(self):
        t = self.pr_task()
        t["auto_merge"] = "checks"
        waiting = dict(self.FINE, reviewDecision="REVIEW_REQUIRED")
        self.queue_tick(waiting)
        self.assertFalse(t.get("_pr_fresh"))
        self.assertNotIn("attention", t)
        self.assertEqual(self.agents.task_status(t, []), ("working", None, "Merges once it's approved"))
        calls, done, _ = self.gh_merges([waiting], [])
        self.assertEqual(self.commands.merge_now(self.store, t), self.commands.WAITS_APPROVAL)
        self.assertEqual((calls, done), ([], []))
        self.assertNotIn("attention", t)
        # approved: fresh again, and it merges as before
        self.queue_tick(dict(self.FINE, reviewDecision="APPROVED"))
        self.assertTrue(t.get("_pr_fresh"))
        self.assertNotIn("needs_approval", t["pr"])

    # #1044, #1018: "merge after checks" never merges a pull request whose checks haven't started yet.
    def early_tick(self, v, clock, expect):
        """One tick pass at clock (ms) with its repo's workflows saying expect (expected_checks())."""
        import shepherdr_task.github as github
        merged = []
        for mod, name, value in ((github, "now", lambda: clock), (self.tick, "expected_checks", lambda s, t, sha: expect),
                                 (self.tick, "merge_now", lambda s, t: merged.append(t["id"]) or None)):
            p = self.mock.patch.object(mod, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.queue_tick(v, clock=clock)
        t = self.store.data["tasks"][0]
        fresh = t.get("_pr_fresh")
        if t["state"] == "ready" and t.get("auto_merge") and t.get("pr") and not t.get("attention") and fresh:
            merged.append(t["id"])
        return fresh, merged

    NONE_YET = {"state": "OPEN", "mergeable": "MERGEABLE", "statusCheckRollup": [], "headRefOid": "abc", "mergeStateStatus": "CLEAN"}

    def test_no_checks_yet_with_a_workflow_never_merges(self):
        t = self.pr_task(auto_merge="checks", ready_at=1_000_000)
        # 40 s after ready, no check shown yet: before, "none for 30 s" read as "none set up" and it merged
        fresh, merged = self.early_tick(self.NONE_YET, 1_040_000, "yes")
        self.assertEqual((fresh, merged, t["pr"].get("wait")), (False, [], "Checks running"))
        self.assertEqual(self.agents.task_status(t, [])[0], "working")
        # its checks start and pass: it merges then
        ran = dict(self.NONE_YET, statusCheckRollup=[{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}])
        fresh, merged = self.early_tick(ran, 1_100_000, "yes")
        self.assertEqual((fresh, merged), (True, [7]))

    def test_a_repo_without_workflows_still_merges_after_a_moment(self):
        t = self.pr_task(auto_merge="checks", ready_at=1_000_000)
        self.assertEqual(self.early_tick(self.NONE_YET, 1_010_000, None), (False, []))
        self.assertEqual(self.early_tick(self.NONE_YET, 1_040_000, None), (True, [7]))
        self.assertNotIn("wait", t["pr"])

    def test_a_filtered_workflow_waits_longer_then_merges(self):
        self.pr_task(auto_merge="checks", ready_at=1_000_000)
        self.assertEqual(self.early_tick(self.NONE_YET, 1_000_000 + 4 * 60000, "maybe"), (False, []))
        self.assertEqual(self.early_tick(self.NONE_YET, 1_000_000 + 6 * 60000, "maybe"), (True, [7]))

    def test_a_required_check_github_blocks_on_waits_too(self):
        self.pr_task(auto_merge="checks", ready_at=1_000_000)
        self.assertEqual(self.early_tick(dict(self.NONE_YET, mergeStateStatus="BLOCKED"), 1_000_000 + 5 * 60000, None), (False, []))

    def test_checks_that_never_start_need_you_and_never_merge(self):
        t = self.pr_task(auto_merge="checks", ready_at=1_000_000)
        fresh, merged = self.early_tick(self.NONE_YET, 1_000_000 + 25 * 60000, "yes")
        self.assertEqual((fresh, merged, t.get("attention")), (False, [], self.tick.CHECKS_NEVER))
        # they start at last: the note goes
        ran = dict(self.NONE_YET, statusCheckRollup=[{"name": "test", "status": "IN_PROGRESS", "conclusion": ""}])
        self.early_tick(ran, 1_000_000 + 26 * 60000, "yes")
        self.assertNotIn("attention", t)

    def test_a_new_commit_after_ready_waits_for_its_own_checks(self):
        t = self.pr_task(auto_merge="checks", ready_at=1_000_000)
        old = dict(self.NONE_YET, statusCheckRollup=[{"name": "test", "status": "IN_PROGRESS", "conclusion": ""}])
        self.early_tick(old, 1_010_000, "yes")
        self.assertEqual(t["pr"]["head_sha"], "abc")
        # #1018: a push 10 minutes after ready; GitHub shows no checks for the new head yet
        fresh, merged = self.early_tick(dict(self.NONE_YET, headRefOid="def"), 1_600_000, "yes")
        self.assertEqual((fresh, merged, t["pr"]["head_at"]), (False, [], 1_600_000))

    def test_a_workflow_run_not_finished_is_checks_running(self):
        import shepherdr_task.github as github
        done = {"state": "OPEN", "statusCheckRollup": [{"name": "quick", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        self.assertFalse(github.pr_pending(done))
        # a job that waits on another's needs isn't a check yet, but its run isn't finished
        self.assertTrue(github.pr_pending(dict(done, runs_pending=True)))

    def test_its_checks_in_one_word_for_its_row(self):
        # SHEP-348: the mark on a task row's repo line: running, failed, passed, or none
        import shepherdr_task.github as github
        row = lambda st, c="": {"name": "test", "status": st, "conclusion": c}
        self.assertEqual(github.checks_state({"statusCheckRollup": [row("COMPLETED", "SUCCESS"), row("COMPLETED", "FAILURE")]}), "failed")
        self.assertEqual(github.checks_state({"statusCheckRollup": [row("COMPLETED", "SUCCESS"), row("IN_PROGRESS")]}), "running")
        self.assertEqual(github.checks_state({"statusCheckRollup": [row("COMPLETED", "SUCCESS"), row("COMPLETED", "SKIPPED")]}), "passed")
        self.assertEqual(github.checks_state({"statusCheckRollup": [row("COMPLETED", "SUCCESS")], "runs_pending": True}), "running")
        self.assertEqual(github.checks_state({"statusCheckRollup": []}, missing=True), "running")
        self.assertIsNone(github.checks_state({"statusCheckRollup": []}))

    def test_a_tick_keeps_its_checks_word_on_its_pull_request(self):
        t = self.pr_task(ready_at=1_000_000)
        running = dict(self.NONE_YET, statusCheckRollup=[{"name": "test", "status": "IN_PROGRESS", "conclusion": ""}])
        self.early_tick(running, 1_010_000, "yes")
        self.assertEqual(t["pr"]["checks"], "running")
        passed = dict(self.NONE_YET, statusCheckRollup=[{"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}])
        self.early_tick(passed, 1_200_000, "yes")
        self.assertEqual(t["pr"]["checks"], "passed")

    def test_accept_before_checks_start_merges_once_they_pass(self):
        import shepherdr_task.github as github
        t = self.pr_task(ready_at=1_000_000)
        calls, done, _ = self.gh_merges([self.NONE_YET], [])
        for mod, name, value in ((github, "now", lambda: 1_040_000), (self.commands, "expected_checks", lambda s, t, sha: "yes")):
            p = self.mock.patch.object(mod, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.commands.cmd_accept(self.args())
        self.assertEqual((calls, done, t["state"], t.get("auto_merge")), ([], [], "ready", "checks"))

    def test_accept_waiting_for_an_approval_merges_once_approved(self):
        t = self.pr_task()
        t["auto_merge"] = None
        calls, done, _ = self.gh_merges([dict(self.FINE, reviewDecision="REVIEW_REQUIRED")], [])
        self.commands.cmd_accept(self.args())
        self.assertEqual((t["state"], t["auto_merge"], calls, done), ("ready", "checks", [], []))

    def test_a_branch_behind_under_an_up_to_date_rule_is_no_problem_for_anyone(self):
        """#1062: the Merge gate brings it up to date itself (test_land_up_to_date): never its agent's, nor the
        person's; an older task's attention from before is cleared."""
        import shepherdr_task.github as github
        self.assertIsNone(github.pr_problem(dict(self.FINE, mergeStateStatus="BEHIND")))
        t = self.pr_task()
        t["attention"] = github.BEHIND
        self.queue_tick(dict(self.FINE, mergeStateStatus="BEHIND"))
        self.assertNotIn("attention", t)

    # #781: a run that a newer run of the same check superseded (cancel-in-progress) never counts.
    def test_a_superseded_cancelled_run_is_not_failing(self):
        import shepherdr_task.github as github
        rollup = [{"__typename": "CheckRun", "name": "check", "workflowName": "Check", "status": "COMPLETED",
                   "conclusion": "CANCELLED", "startedAt": "2026-11-09T10:00:00Z"},
                  {"__typename": "CheckRun", "name": "check", "workflowName": "Check", "status": "COMPLETED",
                   "conclusion": "SUCCESS", "startedAt": "2026-11-09T10:00:05Z"},
                  {"__typename": "StatusContext", "context": "ci/other", "state": "SUCCESS", "startedAt": "2026-11-09T10:00:00Z"}]
        out = json.dumps(dict(self.FINE, statusCheckRollup=rollup))
        with self.mock.patch.object(github, "gh", lambda *a, **k: (True, out, "")):
            v = github.pr_view(self.pr_task())
        self.assertEqual([c.get("conclusion") or c.get("state") for c in v["statusCheckRollup"]], ["SUCCESS", "SUCCESS"])
        self.assertIsNone(github.pr_problem(v))
        # a cancelled run with no newer one still fails
        lone = [dict(rollup[0], name="lint")] + rollup[1:]
        self.assertEqual(github.pr_problem({"statusCheckRollup": github.latest_checks(lone)}), "Checks failing: lint.")

    # #802, #844: a merge GitHub reports never closes a task under its live agent, nor one reopened after it.
    def test_a_working_task_whose_pull_request_merged_stays_open_while_its_agent_is_there(self):
        t = self.pr_task()
        t["state"] = "running"
        t.pop("ready_at", None)  # it never said ready: the merge was a fix on the way (#844)
        self.live = [{"address": "t1", "status": {"state": "idle"}, "agent": "claude"}]
        merged = {"state": "MERGED", "mergeCommit": {"oid": "f00"}}
        self.queue_tick(merged)
        self.assertEqual((t["state"], t.get("merged")), ("running", None))
        self.live = []
        self.queue_tick(merged, clock=20_000_000)
        self.assertEqual((t["state"], t.get("merged")), ("done", True))

    def test_reopened_after_a_merge_it_stays_open_and_takes_status(self):
        t = self.pr_task()
        t.update(state="done", merged=True, started=1)
        self.commands.cmd_state(self.args(), "reopen")
        self.assertEqual((t["state"], t.get("kept_open")), ("running", True))
        self.live = [{"address": "t1", "status": {"state": "working"}, "agent": "claude"}]
        self.queue_tick({"state": "MERGED", "mergeCommit": {"oid": "f00"}})
        self.assertEqual(t["state"], "running")
        self.commands.cmd_status(self.args(text="Releasing", done=50, left="10m"))
        self.assertEqual(t["progress"]["text"], "Releasing")
        # dmalis/shepherdr (Needs you only when it's yours): its ready can't open a second pull request (#48), so once
        # its agent rests it is done again, merged, never Working with its rounds reset
        self.live = [{"address": "t1", "status": {"state": "idle"}, "agent": "claude"}]
        self.queue_tick({"state": "MERGED", "mergeCommit": {"oid": "f00"}}, clock=20_000_000)
        self.assertEqual((t["state"], t.get("merged")), ("done", True))

    # A pull request its agent opened itself (SHEP-13: "a pull request for branch ... already exists"):
    # ready and Accept adopt it, never fail on it.
    def github_has(self, prs):
        """GitHub with these open pull requests for the branch; opening another fails as gh does."""
        import shepherdr_task.github as github
        calls = []

        def fake(*a, **k):
            calls.append(a[:2])
            if a[:2] == ("pr", "list"):
                return True, json.dumps(prs), ""
            if a[:2] == ("pr", "create"):
                return False, "", "a pull request for branch \"b\" into branch \"main\" already exists"
            return True, "", ""
        for mod, name, value in ((github, "gh", fake), (github, "git", lambda *a: (True, "abc", ""))):
            p = self.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        return github, calls

    def test_ready_adopts_the_open_pull_request(self):
        github, calls = self.github_has([{"number": 599, "url": "https://github.com/o/r/pull/599", "isCrossRepository": False, "baseRefName": "main", "headRefOid": "abc"}])
        t = self.ready(mode="worktree", worktree="/w", branch="b")
        self.assertEqual(github.pr_open(self.store, t, "o/r", "Done.")["number"], 599)
        self.assertEqual(t["pr"], {"number": 599, "url": "https://github.com/o/r/pull/599", "repo": "o/r"})
        self.assertNotIn(("pr", "create"), calls)
        self.assertIn(("pr", "comment"), calls)  # the summary still reaches it

    def test_ready_again_edits_one_comment_never_a_second(self):
        """#1058: each ready posted the summary again; now one comment, edited when the summary changes."""
        import shepherdr_task.github as github
        calls = []

        def fake(*a, **k):
            calls.append(a)
            if a[:2] == ("pr", "view"):
                return True, "OPEN", ""
            if a[:2] == ("pr", "comment"):
                return True, "https://github.com/o/r/pull/599#issuecomment-4242", ""
            return True, "", ""
        with self.mock.patch.object(github, "gh", fake), self.mock.patch.object(github, "git", lambda *a: (True, "abc", "")):
            t = self.ready(mode="worktree", worktree="/w", branch="b", pr={"number": 599, "url": "u", "repo": "o/r"})
            for summary in ("Done.", "Done.", "Done.", "Done, and the findings fixed."):
                github.pr_open(self.store, t, "o/r", summary)
        posts = [c for c in calls if c[:2] == ("pr", "comment")]
        edits = [c for c in calls if c[:1] == ("api",)]
        self.assertEqual(len(posts), 1, "a second comment for the same pull request")
        self.assertEqual(len(edits), 1)
        self.assertIn("repos/o/r/issues/comments/4242", edits[0])
        self.assertIn("body=Done, and the findings fixed.", edits[0])
        self.assertEqual(t["pr_note"], {"number": 599, "id": 4242, "said": "Done, and the findings fixed."})

    def test_a_new_pull_request_says_it_in_its_body_only(self):
        import shepherdr_task.github as github
        calls = []

        def fake(*a, **k):
            calls.append(a)
            if a[:2] == ("pr", "list"):
                return True, "[]", ""
            if a[:2] == ("pr", "create"):
                return True, "https://github.com/o/r/pull/600", ""
            return True, "", ""
        with self.mock.patch.object(github, "gh", fake), self.mock.patch.object(github, "git", lambda *a: (True, "abc", "")):
            t = self.ready(mode="worktree", worktree="/w", branch="b")
            github.pr_open(self.store, t, "o/r", "Done.")
            calls.append(("pr", "view"))  # (now it's open)
            with self.mock.patch.object(github, "gh", lambda *a, **k: (calls.append(a), (True, "OPEN", ""))[1]):
                github.pr_open(self.store, t, "o/r", "Done.")
        self.assertNotIn(("pr", "comment"), [c[:2] for c in calls])

    def test_ready_never_adopts_a_forks_or_another_ones(self):
        mine = {"number": 599, "url": "https://github.com/o/r/pull/599", "isCrossRepository": False, "baseRefName": "main", "headRefOid": "abc"}
        for other in ({"isCrossRepository": True}, {"baseRefName": "dev"}, {"headRefOid": "f00"}):
            github, calls = self.github_has([{**mine, **other}])
            t = self.ready(mode="worktree", worktree="/w", branch="b")
            with self.assertRaises(self.commands.Fail):
                github.pr_open(self.store, t, "o/r")
            self.assertNotIn("pr", t, other)

    def test_ready_never_opens_a_second_one_after_a_merged_one(self):
        # SHEP-59: the branch's pull request merged (squash), then more commits: no second one.
        import shepherdr_task.github as github
        calls = []

        def fake(*a, **k):
            calls.append(a[:2])
            if a[:2] == ("pr", "list"):
                state = a[a.index("--state") + 1]
                return True, json.dumps([] if state == "open" else [{"number": 704, "url": "u", "isCrossRepository": False,
                                                                     "baseRefName": "main", "headRefOid": "old"}]), ""
            return True, "", ""
        with self.mock.patch.object(github, "gh", fake), self.mock.patch.object(github, "git", lambda *a: (True, "abc", "")):
            t = self.ready(mode="worktree", worktree="/w", branch="b")
            with self.assertRaises(self.commands.Fail) as e:
                github.pr_open(self.store, t, "o/r")
        self.assertIn("#704", str(e.exception))
        self.assertNotIn(("pr", "create"), calls)

    def test_a_failed_push_says_what_its_hook_said(self):
        """#963: a pre-push hook's own words (what failed, where its log is) went to stdout, and ready showed only
        git's "failed to push some refs". A real repo and remote, gh faked."""
        import shepherdr_task.github as github
        d = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "--bare", os.path.join(d, "remote.git")], check=True)
        wt = os.path.join(d, "wt")
        subprocess.run(["git", "init", "-q", "-b", "main", wt], check=True)
        for c in (["remote", "add", "origin", os.path.join(d, "remote.git")],
                  ["-c", "user.email=a@example.com", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x"],
                  ["checkout", "-q", "-b", "b"]):
            subprocess.run(["git", "-C", wt, *c], check=True)
        hook = os.path.join(wt, ".git", "hooks", "pre-push")
        with open(hook, "w") as f:
            f.write('#!/bin/sh\necho "typecheck: 3 errors in src/app.ts"\necho "full log: /tmp/typecheck.log" >&2\nexit 1\n')
        os.chmod(hook, 0o755)
        t = self.ready(mode="worktree", worktree=wt, branch="b")
        with self.mock.patch.object(github, "gh", lambda *a, **k: (False, "", "")), \
                self.mock.patch.dict(self.store.loc, {"folder": wt}):
            with self.assertRaises(self.commands.Fail) as e:
                github.pr_open(self.store, t, "o/r")
        said = str(e.exception)
        self.assertIn("typecheck: 3 errors in src/app.ts", said)
        self.assertIn("full log: /tmp/typecheck.log", said)
        self.assertIn("failed to push some refs", said)
        self.assertEqual(github.push_error("\n".join(map(str, range(30))), ""), "\n".join(map(str, range(15, 30))))

    def test_ready_opens_one_when_there_is_none(self):
        github, calls = self.github_has([])
        t = self.ready(mode="worktree", worktree="/w", branch="b")
        with self.assertRaises(self.commands.Fail):
            github.pr_open(self.store, t, "o/r")
        self.assertIn(("pr", "create"), calls)

    def test_accept_adopts_the_open_pull_request(self):
        self.github_has([{"number": 599, "url": "https://github.com/o/r/pull/599", "isCrossRepository": False, "baseRefName": "main", "headRefOid": "abc"}])
        t = self.ready(mode="worktree", worktree="/w", branch="b",
                       attention="Couldn't open a pull request: a pull request for branch \"b\" already exists")
        self.merging([{"state": "MERGED", "mergeCommit": {"oid": "f00"}}], [])
        with self.mock.patch.object(self.commands, "github", lambda s: "o/r"):
            self.commands.cmd_accept(self.args())
        self.assertEqual((t["state"], t["pr"]["number"]), ("done", 599))
        self.assertNotIn("attention", t)

    def test_the_tick_clears_a_failed_merge(self):
        t = self.pr_task()
        t["attention"], t["pr"]["checked"] = "GitHub didn't merge it: GraphQL: Something went wrong", 0
        fine = {"state": "OPEN", "mergeable": "MERGEABLE", "statusCheckRollup": [], "headRefOid": "abc"}
        with self.mock.patch.object(self.tick, "pr_view", lambda t: fine), self.mock.patch.object(self.tick, "pr_news", lambda *a: None):
            self.tick.facts(self.store, t, {"attention": [], "done": []})
        self.assertNotIn("attention", t)  # Ready, its Accept back


class OwnBackgroundWork(unittest.TestCase):
    """SHEP-53: an agent quiet with its own work still running (a background shell, a Monitor,
    Codex's background terminal), or whose fresh status line says it waits on CI or a review, is
    Working, not Needs you; asking the person, or quiet with nothing running, Needs you. Real logs
    in a temp folder; hc is never run."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.agents as agents
        self.agents, self.mock = agents, mock
        self.clock = 1_800_000_000_000
        p = mock.patch.object(agents, "now", lambda: self.clock)
        p.start()
        self.addCleanup(p.stop)
        self.hc = {}  # what hc ls --label shepherdr.task=<key> and hc get answer: {"ls": [...], "get": {address: record}}
        h = mock.patch.object(agents, "hc_json", lambda *a: ({"terminals": self.hc.get("ls", [])} if a[0] == "ls"
                                                               else self.hc.get("get", {}).get(a[1])))
        h.start()
        self.addCleanup(h.stop)
        self.dir = tempfile.mkdtemp()
        self.log = os.path.join(self.dir, "s.jsonl")
        self.lines = []
        self.task = {"id": 7, "title": "Fix", "state": "running", "started": self.clock - 3600_000,
                     "agents": [{"address": "t1", "at": self.clock - 3600_000, "log": self.log}]}
        self.idle = [{"address": "t1", "status": {"state": "idle"}, "labels": {"shepherdr.role": "worker"}}]
        self.stamp(-600_000, {"type": "user", "message": {"role": "user", "content": "Fix the bug"}})

    def stamp(self, ago, d):
        import datetime
        at = datetime.datetime.fromtimestamp((self.clock + ago) / 1000, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        self.lines.append(json.dumps(dict(d, timestamp=at)))
        with open(self.log, "w") as f:
            f.write("\n".join(self.lines) + "\n")
        self.agents._bg_cache.clear()

    def say(self, ago, text):
        self.stamp(ago, {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})

    def background(self, ago, job="b1"):
        self.stamp(ago, {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "gh run watch", "run_in_background": True}}]}})
        self.stamp(ago, {"type": "user", "toolUseResult": {"stdout": "", "backgroundTaskId": job}, "message": {"role": "user", "content": [
            {"tool_use_id": "toolu_1", "type": "tool_result", "content": f"Command running in background with ID: {job}. Output is being written to: /tmp/x"}]}})

    def finished(self, ago, job="b1"):
        self.stamp(ago, {"type": "queue-operation", "operation": "enqueue", "content":
                         f"<task-notification>\n<task-id>{job}</task-id>\n<status>completed</status>\n</task-notification>"})

    def status(self, live=None):
        return self.agents.task_status(self.task, self.idle if live is None else live)

    def test_idle_with_a_background_shell_is_working(self):
        self.background(-300_000)
        self.say(-200_000, "Review is running in the background; I'll pick it up when it ends.")
        self.assertEqual(self.status(), ("working", None, None))
        # a Monitor counts the same
        self.lines[:] = self.lines[:1]
        self.stamp(-300_000, {"type": "user", "toolUseResult": {"taskId": "m1", "timeoutMs": 900000, "persistent": False},
                              "message": {"role": "user", "content": [{"tool_use_id": "toolu_2", "type": "tool_result",
                                                                       "content": "Monitor started (task m1, expires in 15m)"}]}})
        self.assertEqual(self.status(), ("working", None, None))

    def test_monitor_turn_keeps_background_work_and_the_status_line(self):
        from shepherdr_task.output import view

        self.background(-300_000)
        self.say(-40_000, "The evaluation is running.")
        self.task["progress"] = {"text": "Running the evaluation", "set": self.clock - 35_000}
        self.stamp(-30_000, {"type": "user", "origin": {"kind": "task-notification"},
                             "message": {"content": "<task-notification>Monitor event</task-notification>"}})
        self.say(-29_400, "<hc no-reply/>")
        live = [dict(self.idle[0], agent="claude", status={"state": "working"})]
        store = Store([])
        with self.mock.patch("shepherdr_task.output.live_helpers", return_value=[]):
            self.assertTrue(view(store, self.task, live)["own_work"])
        self.assertEqual(self.agents.own_line(self.task, "t1"), "Running the evaluation")
        self.assertEqual(self.agents.last_words(self.task, "t1"), "The evaluation is running.")
        self.assertEqual(self.status(), ("working", None, None))
        self.stamp(-1_000, {"type": "user", "message": {"content": [
            {"type": "text", "text": "<task-notification><task-id>b1</task-id><status>completed</status></task-notification>"},
        ]}})
        self.assertFalse(self.agents.background_jobs(self.log)[0])
        self.assertEqual(self.agents.own_line(self.task, "t1"), "Running the evaluation")
        with self.mock.patch("shepherdr_task.output.live_helpers", return_value=[]):
            self.assertFalse(view(store, self.task, live)["own_work"])

    def test_a_plain_question_needs_you_once_nothing_runs(self):
        """SHEP-148: a plain question with its own work still running is no ask yet (asking for real
        is its question tool or a permission: blocked); once nothing runs, it is."""
        self.background(-300_000)
        self.say(-200_000, "Tests run in the background. Should I also update the docs?")
        self.assertEqual(self.status(), ("working", None, None))
        # asking with its question tool or a permission: blocked, Needs you at once
        self.assertEqual(self.status([dict(self.idle[0], status={"state": "blocked"})])[:2], ("needs", "asks"))
        # its shell ended: the question is the person's now
        self.finished(-100_000)
        self.assertEqual(self.status()[:2], ("needs", "reply"))

    def test_idle_with_nothing_running_needs_you(self):
        self.say(-200_000, "Done with the first part.")
        self.assertEqual(self.status()[:2], ("needs", "reply"))
        # its background job ended and it went quiet again: Needs you as before
        self.background(-300_000)
        self.finished(-100_000)
        self.assertEqual(self.status()[:2], ("needs", "reply"))
        # a job started hours ago and never told ended no longer counts
        self.lines[:] = self.lines[:1]
        self.background(-4 * 3600_000)
        self.assertEqual(self.status()[:2], ("needs", "reply"))

    def monitor(self, ago, job="m1", timeout=900000, persistent=False):
        self.stamp(ago, {"type": "user", "toolUseResult": {"taskId": job, "timeoutMs": timeout, "persistent": persistent},
                         "message": {"role": "user", "content": [{"tool_use_id": "toolu_2", "type": "tool_result",
                                                                  "content": f"Monitor started (task {job}, expires in 15m)"}]}})

    def test_an_expired_monitor_no_longer_runs(self):
        """#1270: a Monitor's expiry notice has no <status>, and one may expire unannounced; either way
        it no longer counts once its own timeout has passed (as Claude Code 2.1.323 logs it)."""
        self.say(-1_200_000, "Watching CI.")
        self.monitor(-1_300_000)
        self.stamp(-200_000, {"type": "queue-operation", "operation": "enqueue", "content":
                              "<task-notification>\n<task-id>m1</task-id>\n<summary>Monitor event: \"CI\"</summary>\n"
                              "<event>[Monitor expired after 15m with no events delivered. Re-arm it if you still need the watch.]</event>\n"
                              "</task-notification>"})
        self.assertEqual(self.agents.background_jobs(self.log)[0], {})
        self.assertEqual(self.status()[:2], ("needs", "reply"))
        # no notice at all: gone once its timeout has passed, running until then
        self.lines[:] = self.lines[:2]
        self.monitor(-1_000_000)
        self.assertEqual(self.agents.background_jobs(self.log)[0], {})
        self.lines[:] = self.lines[:2]
        self.monitor(-600_000)
        self.assertEqual(list(self.agents.background_jobs(self.log)[0]), ["m1"])
        # a persistent one has no timeout of its own
        self.lines[:] = self.lines[:2]
        self.monitor(-1_000_000, persistent=True)
        self.assertEqual(list(self.agents.background_jobs(self.log)[0]), ["m1"])
        # another Monitor's event (not its expiry) ends nothing
        self.lines[:] = self.lines[:2]
        self.monitor(-600_000)
        self.stamp(-100_000, {"type": "queue-operation", "operation": "enqueue", "content":
                              "<task-notification>\n<task-id>m1</task-id>\n<summary>Monitor event</summary>\n"
                              "<event>build 3 passed</event>\n</task-notification>"})
        self.assertEqual(list(self.agents.background_jobs(self.log)[0]), ["m1"])

    def test_its_status_line_says_it_waits_on_ci_or_review(self):
        self.say(-200_000, "Pushed.")
        for text, want in (("Waiting on review round 1", "working"), ("Rebased, waiting on GitHub check", "working"),
                           ("Codex reviewing the change", "working"), ("Waiting for your go on the merge", "needs"),
                           ("Fixed the menu", "needs")):
            self.task["progress"] = {"text": text, "set": self.clock - 120_000, "at": self.clock - 120_000}
            self.assertEqual(self.status()[0], want, text)
        # stale (over 30 minutes), set before its turn began, or said by Herdr: no longer counts
        self.task["progress"] = {"text": "Waiting on the GitHub check", "set": self.clock - 40 * 60_000}
        self.assertEqual(self.status()[0], "needs")
        self.task["progress"] = {"text": "Waiting on the GitHub check", "set": self.clock - 700_000}
        self.assertEqual(self.status()[0], "needs")
        self.task["progress"] = {"text": "Waiting on the GitHub check", "set": self.clock - 120_000, "by": "herdr"}
        self.assertEqual(self.status()[0], "needs")
        # a background job of its ended after it said so: it's back, then quiet
        self.task["progress"] = {"text": "Waiting on the GitHub check", "set": self.clock - 120_000}
        self.background(-110_000)
        self.finished(-60_000)
        self.assertEqual(self.status()[0], "needs")

    def test_its_last_words_need_the_person_whatever_its_status_line_says(self):
        """Feedback d171be5298: a worker whose command its own permissions blocked ended its turn with "Needed from you:
        allow … or run it yourself" (no question mark), its status line still fresh ("waiting on the follow-up task to
        run", --left 15m), and its card read Working for 15 minutes. Its last words name a need of the person's: Needs
        you, with those words; a plain report beside the same line is still its own work."""
        self.task["progress"] = {"text": "Waiting on the follow-up task to run", "set": self.clock - 120_000,
                                 "at": self.clock - 120_000, "left": 15 * 60_000}
        self.say(-60_000, "Pushed the branch and added the follow-up task.\n\n**Needed from you:** allow "
                          "`shepherdr-task start SD-9` or run it yourself; auto mode blocked it.")
        self.assertEqual(self.status()[:2], ("needs", "reply"))
        # its card's words are its last ones, never the status line that said it waits on its own work
        import shepherdr_task.output as output

        class S:
            write, loc, prefix = False, {"folder": "/f"}, "X"
            key = ref = lambda self, t: "X-7"
        with self.mock.patch.object(output, "waiting_for", lambda s, t: []), \
                self.mock.patch.object(output, "waiting_ext", lambda t: []):
            v = output.view(S(), self.task, [dict(k, foreground={"name": "claude"}) for k in self.idle])
        self.assertEqual((v["status"], v["needs"], v["own_work"]), ("needs", "reply", False))
        self.assertTrue(v["why"].startswith("Needed from you"), v["why"])
        for words in ("I need you to approve the start of the follow-up task.",
                      "Please allow the start command, then I'll go on.",
                      "Blocked: my permissions refused the start. You can run it yourself."):
            self.lines[:] = self.lines[:1]
            self.say(-60_000, words)
            self.assertEqual(self.status()[:2], ("needs", "reply"), words)
        self.lines[:] = self.lines[:1]
        self.say(-60_000, "Pushed the branch; the follow-up task is starting.")
        self.assertEqual(self.status()[0], "working")

    def test_its_status_line_says_so_in_another_language(self):
        """#1259: a status line in Chinese (or another language) that waits on GitHub's checks is Working too;
        one that waits on the person still Needs you."""
        self.say(-200_000, "Pushed.")
        for text, want in (("等待 GitHub 檢查完成", "working"), ("CI 檢查執行中，等待結果", "working"), ("CIの完了待ち", "working"),
                           ("CI 검사 대기 중", "working"), ("Esperando a CI", "working"), ("Warte auf die Checks", "working"),
                           ("Жду проверки CI", "working"), ("等待本人批准合併", "needs"), ("レビューの承認待ち", "needs"),
                           ("Esperando tu aprobación", "needs"), ("修好了選單", "needs"), ("等待結果", "needs")):
            self.task["progress"] = {"text": text, "set": self.clock - 120_000, "at": self.clock - 120_000}
            self.assertEqual(self.status()[0], want, text)

    def test_codex_background_terminal(self):
        self.stamp(-300_000, {"type": "response_item", "payload": {"type": "function_call", "call_id": "c1", "name": "exec_command",
                                                                   "arguments": json.dumps({"cmd": "gh run watch", "yield_time_ms": 1000})}})
        self.stamp(-300_000, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1",
                                                                   "output": "Process running with session ID 42"}})
        self.assertEqual(self.status(), ("working", None, None))
        self.stamp(-100_000, {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c2", "output": [
            {"type": "input_text", "text": json.dumps({"chunk_id": "a", "session_id": 42, "exit_code": 0, "output": ""})}]}})
        self.assertEqual(self.status()[:2], ("needs", "reply"))

    def test_the_tasks_panel_gets_it(self):
        """view() marks it (own_work), which news_pass keeps on the task for core/tasks.js place()."""
        import shepherdr_task.output as output
        self.background(-300_000)

        class S:
            write, loc, prefix = False, {"folder": "/f"}, "X"
            key = ref = lambda self, t: "X-7"
        with self.mock.patch.object(output, "waiting_for", lambda s, t: []), self.mock.patch.object(output, "waiting_ext", lambda t: []):
            v = output.view(S(), self.task, [dict(k, foreground={"name": "claude"}) for k in self.idle])
        self.assertEqual((v["status"], v["own_work"]), ("working", True))


class CodexCodeMode(unittest.TestCase):
    """SHEP-207: Codex 0.163+ code mode runs its commands from a script (one exec call with
    tools.exec_command and tools.write_stdin inside Promise.allSettled). A poll's result drops its
    session id once the command exited, so each result is matched to the session its call polled,
    and a Codex job counts only while its agent's process tree runs something besides the code-mode
    host. The items are a real run's (fixtures/codex-code-mode); the process tree is faked (ps)."""

    setUp = OwnBackgroundWork.setUp
    stamp, status = OwnBackgroundWork.stamp, OwnBackgroundWork.status

    def setUp_ps(self, ps=""):
        """The `ps` output codex_working() reads (the rest of the test's processes: none). Each line "pid ppid
        [+seconds] args", as ps writes it with its start time (lstart): the agent (ppid 1) at 10:00:00, the
        others a minute later unless +seconds says when."""
        from types import SimpleNamespace
        if not hasattr(self, "ps"):
            p = self.mock.patch.object(self.agents, "run", lambda args, **kw: SimpleNamespace(stdout=self.ps), create=True)
            p.start()
            self.addCleanup(p.stop)
        rows = []
        for line in ps.splitlines():
            pid, ppid, rest = line.split(None, 2)
            m = re.match(r"\+(\d+) (.*)", rest)
            after, args = (int(m.group(1)), m.group(2)) if m else (0 if ppid == "1" else 60, rest)
            rows.append(f"{pid} {ppid} Sun Nov 15 10:{after // 60:02d}:{after % 60:02d} 2026 {args}")
        self.ps = "\n".join(rows) + "\n"
        self.ps_rows = ps

    def replay(self, n=None):
        with open(os.path.join(ROOT, "test", "fixtures", "codex-code-mode", "rollout-items.jsonl")) as f:
            items = [json.loads(line) for line in f if line.strip()]
        for i, item in enumerate(items[:n]):
            self.stamp(-300_000 + i * 1000, item)

    def codex(self, ps_pid=100):
        return [{"address": "t1", "status": {"state": "idle"}, "labels": {"shepherdr.role": "worker"},
                 "foreground": {"pid": ps_pid, "name": "codex"}}]

    def test_each_poll_ends_its_own_session(self):
        self.setUp_ps()
        self.replay(2)  # both commands started: their results carry their session ids
        self.assertEqual(sorted(self.agents.background_jobs(self.log)[0]), ["codex:50495", "codex:69674"])
        self.replay(4)  # the script polls both in one call: "Script running with cell ID 2"
        self.assertEqual(sorted(self.agents.background_jobs(self.log)[0]), ["codex:50495", "codex:69674"])
        self.replay()  # wait on cell 2: alpha's result has no session id (exited), beta still runs
        jobs, ended = self.agents.background_jobs(self.log)
        self.assertEqual(list(jobs), ["codex:50495"])
        self.assertGreater(ended, 0)

    def test_a_result_without_its_id_ends_the_session_its_place_polled(self):
        self.setUp_ps()
        self.stamp(-300_000, {"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": "p1", "name": "exec",
                              "input": "await Promise.allSettled([tools.write_stdin({session_id:7, chars:''}), tools.write_stdin({session_id:8, chars:''})])"}})
        self.stamp(-299_000, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "p1", "output": [
            {"type": "input_text", "text": "[{\"status\":\"fulfilled\",\"value\":{\"exit_code\":0,\"output\":\"\"}},"
                                         "{\"status\":\"fulfilled\",\"value\":{\"session_id\":8,\"output\":\"\"}}]"}]}})
        self.assertEqual(list(self.agents.background_jobs(self.log)[0]), ["codex:8"])

    def test_a_code_mode_job_with_no_process_is_over(self):
        """The bug: the log still counts beta, but its agent is idle and no command runs under it."""
        self.setUp_ps("100 1 codex --no-daemon\n101 100 /usr/local/lib/codex/codex-code-mode-host\n")
        self.replay(4)
        live = self.codex()
        self.assertEqual(self.status(live)[:2], ("needs", "reply"))
        self.assertFalse(self.agents.own_work(self.task, live, ready=True))

    def test_a_running_command_under_the_agent_is_still_work(self):
        self.setUp_ps("100 1 codex --no-daemon\n101 100 /usr/local/lib/codex/codex-code-mode-host\n"
                      "102 101 /bin/bash -lc sleep 60\n")
        self.replay(4)
        live = self.codex()
        self.assertEqual(self.status(live)[:2], ("working", None))
        self.assertTrue(self.agents.own_work(self.task, live, ready=True))

    def test_an_agent_without_a_pid_keeps_the_log_s_word(self):
        self.setUp_ps()
        self.replay(4)
        self.assertEqual(self.status()[:2], ("working", None))

    def test_the_old_write_stdin_format_still_ends(self):
        self.setUp_ps()
        self.stamp(-300_000, {"type": "response_item", "payload": {"type": "function_call", "call_id": "c1", "name": "exec_command",
                              "arguments": json.dumps({"cmd": "gh run watch"})}})
        self.stamp(-300_000, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1",
                              "output": "Process running with session ID 42"}})
        self.stamp(-200_000, {"type": "response_item", "payload": {"type": "function_call", "call_id": "c2", "name": "write_stdin",
                              "arguments": json.dumps({"session_id": 42, "chars": ""})}})
        self.stamp(-100_000, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c2",
                              "output": "Process exited with code 0\nOutput:\nok"}})
        self.assertEqual(self.agents.background_jobs(self.log)[0], {})

    def test_real_grouped_polls_clear_finished_jobs(self):
        """SHEP-218: trimmed real log, including a variable loop and mixed exec/poll results."""
        fixture = os.path.join(ROOT, "test", "fixtures", "codex-code-mode", "grouped-polls.jsonl")
        with open(fixture) as f:
            for i, line in enumerate(f):
                self.stamp(-300_000 + i * 1000, json.loads(line))
        self.assertEqual(self.agents.background_jobs(self.log)[0], {})
        self.task["state"] = "ready"
        self.setUp_ps("100 1 codex\n101 100 codex-code-mode-host\n")
        self.assertEqual(self.status(self.codex())[0], "ready")

    def test_a_one_call_batch_loop_ends_both_sessions(self):
        """#1108: `for (const sid of [7, 8]) { results.push(await tools.write_stdin(...)); }`, a body with no block of
        its own, is written out per session like the try-block form: both exited polls end their sessions."""
        call = ('const results = []; for (const sid of [7, 8]) { results.push(await tools.write_stdin({session_id: sid, '
                'chars: "}"})); } text(JSON.stringify(results));')
        slots = self.agents._codex_polled(call)
        self.assertEqual(slots, ["7", "8"])
        running = {"codex:7": 1, "codex:8": 1}
        self.agents._codex_output([{"text": json.dumps([{"exit_code": 0, "output": ""}, {"exit_code": 0, "output": ""}])}],
                                  slots, {}, running, 2)
        self.assertEqual(running, {})

    def test_mixed_commands_do_not_end_the_wrong_poll(self):
        running = {"codex:7": 1, "codex:8": 1}
        call = "text(await tools.exec_command({cmd:'true'})); text(await tools.write_stdin({session_id:7}));"
        slots = self.agents._codex_polled(call)
        self.assertEqual(slots, [None, "7"])
        self.agents._codex_output([
            {"text": json.dumps({"exit_code": 0, "output": ""})},
            {"text": json.dumps({"session_id": 7, "exit_code": None, "output": ""})}
        ], slots, {}, running, 2)
        self.assertEqual(sorted(running), ["codex:7", "codex:8"])

    def test_stdout_examples_and_ambiguous_polls_are_not_completion(self):
        running = {"codex:7": 1}
        self.agents._codex_output([{"text": json.dumps({"exit_code": 0, "output":
            'Process running with session ID 99; {"session_id":7,"exit_code":0}'})}],
            [None], {}, running, 2)
        self.assertEqual(running, {"codex:7": 1})
        # Arbitrary expressions are not evaluated or guessed.
        slots = self.agents._codex_polled("text(await tools.write_stdin({session_id:load('id')}));")
        self.agents._codex_output([{"text": '{"exit_code":0}'}], slots, {}, running, 2)
        self.assertEqual(running, {"codex:7": 1})

    def test_partial_and_rejected_batch_keeps_running_jobs(self):
        running = {"codex:7": 1, "codex:8": 1}
        self.agents._codex_output([{"text": '[{"status":"rejected","reason":"timeout"},'
            '{"status":"fulfilled","value":{"exit_code":0}}]'}], ["7", "8"], {}, running, 2)
        self.assertEqual(running, {"codex:7": 1})
        self.agents._codex_output([{"text": '{"exit_code":0}'}], ["7", "8"], {}, running, 2)
        self.assertEqual(running, {"codex:7": 1})
        self.assertEqual(self.agents._codex_polled("tools.write_stdin({session_id:7+1})"), [None])

    def test_codex_working_reads_the_process_tree(self):
        codex = {"foreground": {"pid": 100}}
        self.setUp_ps("100 1 codex\n101 100 codex-code-mode-host\n")
        self.assertFalse(self.agents.codex_working(codex))
        self.setUp_ps("100 1 codex\n101 100 codex-code-mode-host\n102 101 sleep 9\n")
        self.assertTrue(self.agents.codex_working(codex))
        self.assertTrue(self.agents.codex_working({}))  # no pid: its log decides

    def test_the_ready_command_itself_is_no_job(self):
        """#1540: Codex runs shepherdr-task ready as a command of its own: that command (and the shell running it) was
        read as a job still running, so every session its log left open counted, "11 background jobs of yours still
        run" while nothing else ran. Only another process counts."""
        codex = {"foreground": {"pid": 100}}
        self.setUp_ps("100 1 codex --no-daemon\n102 100 +4 codex-code-mode-host\n"
                      "105 102 +90 /bin/zsh -lc shepherdr-task ready APP-1\n106 105 +90 python3 shepherdr-task ready APP-1\n"
                      "108 106 +91 ps -axo pid=,ppid=,lstart=,args=\n")
        with self.mock.patch.object(self.agents.os, "getpid", lambda: 106):
            self.assertFalse(self.agents.codex_working(codex))
            self.setUp_ps(self.ps_rows + "107 102 +95 /bin/bash -lc npm run dev\n")
            self.assertTrue(self.agents.codex_working(codex))

    def test_its_tool_servers_are_no_job(self):
        """#946/#1022: a Codex worker's MCP servers (its children since it started, as real Codex 0.163 starts
        them) kept finished jobs counting: the task stayed Working after ready. A command it started later still
        counts, and so does one under its code-mode host; a helper an MCP server starts later is the server's."""
        codex = {"foreground": {"pid": 100}}
        self.setUp_ps("100 1 codex --no-daemon\n101 100 +1 python3 tiny_mcp.py\n102 100 +4 codex-code-mode-host\n"
                      "103 101 +300 chrome --headless\n")
        self.assertFalse(self.agents.codex_working(codex))
        self.setUp_ps("100 1 codex --no-daemon\n101 100 +1 python3 tiny_mcp.py\n104 100 +83 sleep 400\n")
        self.assertTrue(self.agents.codex_working(codex))
        self.setUp_ps("100 1 codex --no-daemon\n101 100 +1 python3 tiny_mcp.py\n102 100 +4 codex-code-mode-host\n"
                      "105 102 +90 /bin/bash -lc sleep 60\n")
        self.assertTrue(self.agents.codex_working(codex))
        # its log still says a session is open, but only its tool servers run: over, the task Ready
        self.setUp_ps("100 1 codex --no-daemon\n101 100 +1 python3 tiny_mcp.py\n102 100 +4 codex-code-mode-host\n")
        self.replay(4)
        live = self.codex()
        self.assertFalse(self.agents.own_work(self.task, live, ready=True))


class NoFalseNeedsYou(unittest.TestCase):
    """SHEP-133: no Needs you for a few seconds that moves on by itself. A quiet agent or a problem
    Herdr found needs the person only after a grace (GRACE_MS); asking needs them at once; Herdr's
    own "Working again" is never the reason; a background job started before megabytes of
    screenshots still counts. Real logs in a temp folder; hc is never run."""

    setUp = OwnBackgroundWork.setUp
    stamp, say, background, finished, status = (OwnBackgroundWork.stamp, OwnBackgroundWork.say, OwnBackgroundWork.background,
                                                OwnBackgroundWork.finished, OwnBackgroundWork.status)

    def test_the_rule_is_cores(self):
        """The cases core/tasks.test.js checks place() on (core/grace.cases.json)."""
        with open(os.path.join(ROOT, "core", "grace.cases.json")) as f:
            g = json.load(f)
        self.assertEqual(self.agents.GRACE_MS, 20_000)
        agent = lambda a: {"address": a["address"], "status": {"state": a["status"]}, "turn": a["turn"],
                           "labels": {"shepherdr.role": a["role"]}, **({"status_ms": a["since"]} if "since" in a else {})}
        held = {}  # #995: the card's request shepherdr-task reads, as the scheduler keeps it on the task (held_ask)
        with self.mock.patch.object(self.agents, "now", lambda: g["now"]), \
                self.mock.patch.object(self.agents, "held_ask", lambda address: held.get(address)):
            for i, c in enumerate(g["cases"]):
                task = dict(c["task"], id=7)
                held.clear()
                if task.get("held_ask"):
                    held[task["held_ask"]] = {"tool_name": "AskUserQuestion", "tool_input": {}}
                if "log" in c:
                    # SHEP-148: an agent's real state, its session log written as Claude Code writes it
                    log = os.path.join(self.dir, f"case{i}.jsonl")
                    with open(log, "w") as f:
                        f.write("".join(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n" for d in c["log"]))
                    task["agents"] = [dict(a, log=log) for a in task["agents"]]
                live = [agent(a) for a in c["live"]]
                got = self.agents.task_status(task, live)
                self.assertEqual(got[:2], (c["expect"]["status"], c["expect"]["needs"]), c["name"])
                # core reads task.own_work: what shepherdr-task's scheduler keeps from that same log
                if "own_work" in c["task"]:
                    self.assertEqual(self.agents.own_work(task, live, ready=task["state"] == "ready"), c["task"]["own_work"], c["name"])

    def test_a_question_on_the_card_needs_you_while_it_reads_working(self):
        """#995: a worker sat on its AskUserQuestion card, the task Working (needs None) and then stalled. The card's
        request (ask-hook.sh's file) makes it Needs you, with the question as its reason; one a killed hook left
        behind, older than the hook's day (dmalis/shepherdr#670; it was 30 minutes), doesn't."""
        req = os.path.join(self.agents.HOME, ".config", "herdr-app", "data", "chat-asks", "req")
        os.makedirs(req, exist_ok=True)
        self.addCleanup(lambda: [os.remove(os.path.join(req, n)) for n in os.listdir(req)])
        p = os.path.join(req, f"t1.1799999000.{os.getpid()}.json")  # its hook: a live process
        with open(p, "w") as f:
            json.dump({"tool_name": "AskUserQuestion", "tool_input": {"questions": [{"question": "Scope or green?"}]}}, f)
        working = [dict(self.idle[0], status={"state": "working"})]
        os.utime(p, (self.clock / 1000 - 60, self.clock / 1000 - 60))
        self.assertEqual(self.status(working)[:2], ("needs", "asks"))
        self.assertTrue(self.agents.asking(working[0]))
        self.assertEqual(self.agents.ask_reason(self.task, "t1", self.agents.held_ask("t1")), "Scope or green?")
        # dmalis/shepherdr#670: still a question after the old 30 minutes, as its card still is
        os.utime(p, (self.clock / 1000 - 32 * 60, self.clock / 1000 - 32 * 60))
        self.assertEqual(self.status(working)[:2], ("needs", "asks"))
        os.utime(p, (self.clock / 1000 - 24 * 3600 - 120, self.clock / 1000 - 24 * 3600 - 120))
        self.assertEqual(self.status(working), ("working", None, None))

    def held(self, req, hook_pid=None, ago_s=60):
        d = os.path.join(self.agents.HOME, ".config", "herdr-app", "data", "chat-asks", "req")
        os.makedirs(d, exist_ok=True)
        self.addCleanup(lambda: [os.remove(os.path.join(d, n)) for n in os.listdir(d)])
        p = os.path.join(d, f"t1.1799999000.{hook_pid or os.getpid()}.json")
        with open(p, "w") as f:
            json.dump(req, f)
        os.utime(p, (self.clock / 1000 - ago_s, self.clock / 1000 - ago_s))
        return self.clock - ago_s * 1000

    def codex_log(self, rows):
        log = os.path.join(tempfile.mkdtemp(), "rollout.jsonl")
        with open(log, "w") as f:
            for at, typ, payload in rows:
                stamp = datetime.datetime.fromtimestamp(at / 1000, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
                f.write(json.dumps({"timestamp": stamp, "type": typ, "payload": payload}) + "\n")
        return log

    def test_a_cancelled_codex_approval_is_not_needs_you(self):
        """#1077 #1097 #1139 #1140 #1144: a Codex approval cancelled (its hook killed, or its call's cell ended and the
        agent went on) kept the task at Needs you, after ready too. Only a live hook its agent still waits on holds."""
        working = [dict(self.idle[0], status={"state": "working"})]
        ask = {"tool_name": "Bash", "tool_input": {"command": "python3 scripts/check.py"}, "turn_id": "u1"}
        # the hook was killed with its call: its request left behind holds nothing
        dead = subprocess.Popen(["true"])
        dead.wait()
        self.held(ask, hook_pid=dead.pid)
        self.assertIsNone(self.agents.held_ask("t1"))
        self.assertEqual(self.status(working), ("working", None, None))

    def test_a_codex_approval_its_agent_went_past_is_not_needs_you(self):
        working = [dict(self.idle[0], status={"state": "working"})]
        at = self.clock - 60_000
        asked = [(at - 1000, "response_item", {"type": "function_call", "name": "exec_command", "call_id": "c1"}),
                 (at + 4000, "response_item", {"type": "function_call", "name": "exec_command", "call_id": "c2"}),  # same batch, streamed late
                 (at + 5000, "event_msg", {"type": "token_count"})]
        log = self.codex_log(asked)
        self.held({"tool_name": "Bash", "tool_input": {"command": "x"}, "turn_id": "u1", "transcript_path": log})
        # still waiting: the rest of its own batch came in after it, nothing new since
        self.assertEqual(self.status(working)[:2], ("needs", "asks"))
        # its model answered again (the call's cell ended without it): it went on
        log = self.codex_log(asked + [(at + 9000, "response_item", {"type": "message", "role": "assistant", "content": []})])
        self.held({"tool_name": "Bash", "tool_input": {"command": "x"}, "turn_id": "u1", "transcript_path": log})
        self.assertEqual(self.status(working), ("working", None, None))
        # its turn was interrupted
        log = self.codex_log(asked[:1] + [(at + 9000, "event_msg", {"type": "turn_aborted", "turn_id": "u1"})])
        self.held({"tool_name": "Bash", "tool_input": {"command": "x"}, "turn_id": "u1", "transcript_path": log})
        self.assertIsNone(self.agents.held_ask("t1"))

    def test_an_ask_from_before_ready_never_holds_a_ready_task(self):
        """#1539: a Codex approval cancelled, its hook still waiting and its log never saying so; then its agent said
        ready: the task stayed Needs you (asks). An ask from before ready is stale (its agent went on to say ready);
        a new one after it still asks the person."""
        ask = {"tool_name": "Bash", "tool_input": {"command": "python3 scripts/check.py"}, "turn_id": "u1"}
        self.held(ask, ago_s=120)
        self.task.update(state="ready", ready_at=self.clock - 60_000)
        self.assertEqual(self.status()[0], "ready")
        self.held(ask, ago_s=30)  # asked after ready
        self.assertEqual(self.status()[:2], ("needs", "asks"))

    def test_a_claude_permission_its_agent_went_past_is_not_held(self):
        log = os.path.join(tempfile.mkdtemp(), "s.jsonl")
        use = {"type": "tool_use", "id": "u1", "name": "Bash", "input": {"command": "ls"}}
        row = lambda typ, mid, content: json.dumps({"type": typ, "isSidechain": False, "message": {"id": mid, "role": typ, "content": content}})
        with open(log, "w") as f:
            f.write(row("assistant", "m1", [use]) + "\n")
        ask = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "transcript_path": log}
        self.held(ask)
        self.assertEqual(self.agents.held_ask("t1"), ask)
        with open(log, "a") as f:
            f.write(row("user", None, [{"type": "tool_result", "tool_use_id": "u1", "is_error": True, "content": "interrupted"}]) + "\n")
        self.assertIsNone(self.agents.held_ask("t1"))
        # the same call tried again: asked anew, held
        with open(log, "a") as f:
            f.write(row("assistant", "m2", [dict(use, id="u2")]) + "\n")
        self.assertEqual(self.agents.held_ask("t1"), ask)

    def test_a_quiet_agent_needs_you_once_the_grace_is_over(self):
        self.say(-3_000, "Done with the first part.")
        quiet = lambda ago, st="idle": [dict(self.idle[0], status={"state": st}, status_ms=self.clock - ago)]
        self.assertEqual(self.status(quiet(3_000)), ("working", None, None))
        self.assertEqual(self.status(quiet(19_000)), ("working", None, None))
        self.assertEqual(self.status(quiet(21_000))[:2], ("needs", "reply"))
        # a question or a permission: at once
        self.assertEqual(self.status(quiet(1_000, "blocked"))[:2], ("needs", "asks"))

    def test_herdrs_own_words_are_never_its_reason(self):
        """SHEP-126 read "Needs you · Working again": a background job's notice woke it while Ready
        (back_to_work() set Herdr's line), it said it was still ready and went quiet."""
        self.say(-60_000, "That was an old file search finishing. Nothing changes: the task is still ready.")
        self.task["progress"] = {"text": "Working again", "at": self.clock - 70_000, "set": self.clock - 70_000, "by": "herdr"}
        self.assertIsNone(self.agents.own_line(self.task))
        self.assertEqual(self.agents.last_words(self.task), "Nothing changes: the task is still…")
        # its own line said this turn still is the reason
        self.task["progress"] = {"text": "Waiting for your go on the menu", "at": self.clock - 50_000, "set": self.clock - 50_000}
        self.assertEqual(self.agents.own_line(self.task), "Waiting for your go on the menu")

    def test_a_job_before_megabytes_of_screenshots_still_counts(self):
        """HOME-1 read Needs you while its Monitor ran: 4.5 MB of image results after the Monitor's
        start pushed it out of the 1 MB the log's end was read for."""
        self.background(-300_000)
        image = {"type": "image", "source": {"type": "base64", "data": "A" * 700_000}}
        for i in range(4):
            self.stamp(-200_000 + i, {"type": "user", "message": {"role": "user", "content": [
                {"tool_use_id": f"toolu_r{i}", "type": "tool_result", "content": [image]}]}})
        self.say(-100_000, "Four look clean. Waiting for the rest.")
        self.assertGreater(os.path.getsize(self.log), 2_500_000)
        self.assertEqual(self.status(), ("working", None, None))
        # it ends: quiet with nothing left, Needs you
        self.finished(-50_000)
        self.assertEqual(self.status()[:2], ("needs", "reply"))

    def test_a_long_command_in_the_foreground_is_work(self):
        """HOME-1 read Needs you twice mid-turn: a 50 s and a 110 s Bash running in the foreground,
        Claude Code read idle meanwhile. Its log has the call open: Working. A permission for it
        held, Needs you; done, or open past FG_MAX_MS, quiet as before."""
        held = {}
        p = self.mock.patch.object(self.agents, "held_ask", lambda address: held.get(address))
        p.start()
        self.addCleanup(p.stop)
        self.say(-60_000, "Passes. Finishing all 10, then the gallery.")
        # Claude Code's own compact lines, as its log writes them
        self.lines.append('{"parentUuid":"a","isSidechain":false,"message":{"role":"assistant","content":[{"type":"tool_use",'
                          '"id":"toolu_9","name":"Bash","input":{"command":"./finish.sh"}}]},"type":"assistant","timestamp":"%s"}'
                          % self.iso(-50_000))
        self.write()
        self.assertEqual(self.status(), ("working", None, None))
        self.assertEqual(self.agents.open_tool(self.log)[0], "Bash")
        held["t1"] = {"tool_name": "Bash", "tool_input": {"command": "./finish.sh"}}
        self.assertEqual(self.status()[:2], ("needs", "asks"))  # #995: a permission held on the card asks
        held.clear()
        # its result in: quiet, Needs you
        self.lines.append('{"parentUuid":"b","isSidechain":false,"type":"user","message":{"role":"user","content":[{"tool_use_id":'
                          '"toolu_9","type":"tool_result","content":"done"}]},"timestamp":"%s"}' % self.iso(-10_000))
        self.write()
        self.assertEqual(self.status()[:2], ("needs", "reply"))
        # a subagent's call (its side chain) or a question tool is no work of its own; one open 15 minutes, none
        for line in ('{"isSidechain":true,"message":{"content":[{"type":"tool_use","id":"toolu_a","name":"Bash"}]},"type":"assistant","timestamp":"%s"}' % self.iso(-5_000),
                     '{"isSidechain":false,"message":{"content":[{"type":"tool_use","id":"toolu_b","name":"AskUserQuestion"}]},"type":"assistant","timestamp":"%s"}' % self.iso(-5_000),
                     '{"isSidechain":false,"message":{"content":[{"type":"tool_use","id":"toolu_c","name":"Bash"}]},"type":"assistant","timestamp":"%s"}' % self.iso(-16 * 60_000)):
            self.lines.append(line)
            self.write()
            self.assertEqual(self.status()[:2], ("needs", "reply"), line)
            self.lines.pop()

    def iso(self, ago):
        import datetime
        return datetime.datetime.fromtimestamp((self.clock + ago) / 1000, datetime.timezone.utc).isoformat().replace("+00:00", "Z")

    def write(self):
        with open(self.log, "w") as f:
            f.write("\n".join(self.lines) + "\n")
        self.agents._bg_cache.clear()

    def test_the_log_is_read_as_it_grows(self):
        self.background(-300_000)
        self.assertEqual(list(self.agents.background_jobs(self.log)[0]), ["b1"])
        line = json.dumps({"type": "queue-operation", "operation": "enqueue", "timestamp": "2027-01-15T08:00:00Z",
                           "content": "<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>\n</task-notification>"})
        # half a line still being written: not read yet
        with open(self.log, "a") as f:
            f.write(line[:40])
        self.assertEqual(list(self.agents.background_jobs(self.log)[0]), ["b1"])
        with open(self.log, "a") as f:
            f.write(line[40:] + "\n")
        jobs, ended = self.agents.background_jobs(self.log)
        self.assertEqual((jobs, bool(ended)), ({}, True))
        # a new log in its place (same name): read afresh
        os.remove(self.log)
        with open(self.log, "w") as f:
            f.write("\n".join(self.lines) + "\n")
        self.assertEqual(list(self.agents.background_jobs(self.log)[0]), ["b1"])


class WorkersOwnHelpers(OwnBackgroundWork):
    """SHEP-54: a worker runs its review as an hc child (shepherdr.task, shepherdr.role=reviewer, its
    terminal the parent). Never one of the task's agents (no second worker, nothing it says counts as
    the task's status); while it works, its quiet worker is Working; the Tasks panel lists it."""

    def setUp(self):
        super().setUp()
        self.idle = [dict(self.idle[0], labels={"shepherdr.task": "x#7"})]
        # idle here (SHEP-53's cases, inherited, hold with it), working in each case below
        self.reviewer = {"address": "t2", "parent": "t1", "state": "live", "status": "idle", "agent": "codex",
                         "labels": {"shepherdr.task": "x#7", "shepherdr.role": "reviewer", "shepherdr.agent": "codex"}, "created_ms": 5}
        self.worker = {"address": "t1", "state": "live", "status": "idle", "labels": {"shepherdr.task": "x#7"}}
        self.hc = {"ls": [self.worker, self.reviewer], "get": {"t2": self.reviewer}}

    def test_never_one_of_the_tasks_agents(self):
        self.reviewer["status"] = "working"
        self.assertEqual([k["address"] for k in self.agents.live_agents("x#7")], ["t1"])
        self.assertEqual([k["address"] for k in self.agents.live_helpers("x#7")], ["t2"])
        # hc ls gives no labels: its parent, the task's own terminal, says so
        self.hc["ls"] = [self.worker, dict(self.reviewer, labels={})]
        self.assertEqual([k["address"] for k in self.agents.live_agents("x#7")], ["t1"])
        self.assertEqual([k["address"] for k in self.agents.live_helpers("x#7")], ["t2"])
        # another machine's: its parent named there
        self.hc["ls"] = [dict(self.worker, address="vm/t1"), dict(self.reviewer, address="vm/t2", labels={})]
        self.assertEqual([k["address"] for k in self.agents.live_helpers("x#7")], ["vm/t2"])
        # one with no parent (an old shepherdr-task reviewer) stays the task's
        self.hc["ls"] = [self.worker, dict(self.reviewer, parent=None)]
        self.assertEqual([k["address"] for k in self.agents.live_agents("x#7")], ["t1", "t2"])

    def test_its_quiet_worker_is_working_while_it_reviews(self):
        self.reviewer["status"] = "working"
        self.say(-200_000, "Codex reviews it now.")
        self.assertEqual(self.status(), ("working", None, None))
        # a plain question while its reviewer still works: no ask yet (SHEP-148), Working
        self.say(-100_000, "Should I also update the docs?")
        self.assertEqual(self.status(), ("working", None, None))
        # the review over: quiet again
        self.lines[:] = self.lines[:1]
        self.say(-100_000, "Done.")
        self.reviewer["status"] = "idle"
        self.assertEqual(self.status()[:2], ("needs", "reply"))
        # another worker's child doesn't count
        self.reviewer.update(status="working", parent="t9")
        self.assertEqual(self.status()[:2], ("needs", "reply"))

    def test_the_tasks_panel_lists_it(self):
        import shepherdr_task.output as output
        self.reviewer["status"] = "working"

        class S:
            write, loc, prefix = False, {"folder": "/f"}, "X"
            key = lambda self, t: "x#7"
            ref = lambda self, t: "X-7"
        with self.mock.patch.object(output, "waiting_for", lambda s, t: []), self.mock.patch.object(output, "waiting_ext", lambda t: []), \
                self.mock.patch.object(output, "detail", lambda k: self.hc["get"].get(k["address"], k)):
            v = output.view(S(), self.task, [dict(k, foreground={"name": "claude"}) for k in self.idle])
        self.assertEqual(v["status"], "working")
        self.assertEqual(v["subagents"], [{"address": "t2", "parent": "t1", "role": "reviewer", "agent": "codex", "name": None,
                                           "status": "working", "at": 5}])
        self.assertEqual([x["role"] for x in v["live"]], ["worker"])


class MachineHoldFollowsSettings(unittest.TestCase):
    """#768: limits a tick kept in machine-hold.json (--machine/--hold) never shadow Settings >
    Machines saved after them; a newer --hold wins again. Throwaway files; nothing is sampled."""

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.machine as machine
        import shepherdr_task.queues as queues
        import shepherdr_task.settings as settings
        self.queues, self.tmp = queues, tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.settings = os.path.join(self.tmp, "shepherdr.json")
        busy = {"memory": 40, "load": 0.1, "cores": 4, "cpu": 3, "disk": 96}
        for mod, name, value in ((settings, "SETTINGS", self.settings), (queues, "HOLD_FILE", os.path.join(self.tmp, "machine-hold.json")),
                                 (machine, "sample", lambda: busy), (queues, "_hold", {})):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def hold(self):
        self.queues._hold.clear()
        return self.queues.machine_hold()

    def save_settings(self, disk, at):
        with open(self.settings, "w") as f:
            json.dump({"machines": {"vm-demo": {"machine": {"start_disk": disk}}}}, f)
        os.utime(self.settings, (at, at))

    def test_settings_saved_after_the_hold_win(self):
        self.queues.set_hold("vm-demo", {"start_load": 1.0, "start_memory": 80, "start_disk": 90})
        os.utime(self.queues.HOLD_FILE, (1000, 1000))
        self.assertEqual(self.hold(), "vm-demo's disk is 96% full")
        self.save_settings(100, 2000)  # raised in Settings > Machines
        self.assertIsNone(self.hold())
        self.queues.set_hold("vm-demo", {"start_load": 1.0, "start_memory": 80, "start_disk": 90})  # a newer tick's
        self.assertEqual(self.hold(), "vm-demo's disk is 96% full")

    def test_no_settings_file_keeps_the_hold(self):
        self.queues.set_hold("vm-demo", {"start_disk": 90})
        self.assertEqual(self.hold(), "vm-demo's disk is 96% full")


class MacMemoryIsWhatMacOSCallsFree(unittest.TestCase):
    """SHEP-199 / GitHub #922: on a Mac the memory hold reads macOS's own free share
    (kern.memorystatus_level, the figure memory_pressure prints), not a sum of vm_stat pages that
    leaves out the cache macOS counts as free. Only sysctl and vm_stat are faked; the numbers are
    the report's: vm_stat's sum says 81% used, macOS says 39% free (61% used)."""

    TOTAL = 16 * 2 ** 30  # 16 GB, 16 KB pages: 1048576 pages
    VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                                 40000.
Pages active:                              300000.
Pages inactive:                            120000.
Pages speculative:                           9000.
Pages throttled:                                0.
Pages wired down:                          150000.
Pages purgeable:                            30000.
File-backed pages:                          90000.
Anonymous pages:                           250000.
Pages stored in compressor:                 80000.
Pages occupied by compressor:               40000.
"""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.machine as machine
        self.machine = machine
        self.sysctl_level = "39\n"
        fake = {"sysctl -n hw.memsize": "%d\n" % self.TOTAL, "vm_stat": self.VM_STAT}

        def run(argv, timeout=10):
            key = " ".join(argv)
            if key == "sysctl -n kern.memorystatus_level":
                return self.sysctl_level
            return fake.get(key, "")
        for name, value in (("MAC", True), ("_run", run)):
            p = mock.patch.object(machine, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_uses_the_free_share_macos_reports(self):
        total, used = self.machine._memory()
        self.assertEqual(total, self.TOTAL)
        self.assertEqual(round(used * 100 / total), 61)  # 100 - 39, not vm_stat's 81
        self.assertEqual(self.machine.sample()["memory"], 61)

    def test_without_the_sysctl_counts_vm_stat_pages(self):
        self.sysctl_level = ""
        total, used = self.machine._memory()
        # free + inactive + speculative + purgeable = 199000 of 1048576 pages: 81% used
        self.assertEqual(round(used * 100 / total), 81)


class NeverRevived(unittest.TestCase):
    """3.2 (step 38): an Assistant or a task's agent the core gave a plain shell (a crash, a power loss, a reboot) is
    never typed back into that shell; only an Assistant a restart of the machine cut off starts again, beside it (#1545,
    BackAfterReboot). Each tick still records a running agent's session on its terminal (the chat
    reads its log from there). A fake core in memory: hc and the agents' session files are never touched."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.revive as revive
        self.r, self.mock = revive, mock
        self.dir = tempfile.mkdtemp()
        self.log = os.path.join(self.dir, "S1.jsonl")
        open(self.log, "w").close()
        self.terms, self.sessions = {}, {}

        def hc(args, env=None):
            if args[:2] != ["hc", "label"]:
                raise AssertionError(f"ran {args}")  # never a send, a read or a kill
            k, v = args[3].split("=", 1)
            self.terms[args[2]].setdefault("labels", {})[k] = v
            return subprocess.CompletedProcess(args, 0, "", "")

        def hc_json(*args):
            if args == ("ls",):
                return {"terminals": [{"address": a, "state": t["state"]} for a, t in self.terms.items()]}
            if args[0] == "get":
                return json.loads(json.dumps(self.terms[args[1]])) if args[1] in self.terms else None
            raise AssertionError(f"hc {args}")
        for name, value in (("run", hc), ("hc_json", hc_json), ("session_of", lambda pid: self.sessions.get(pid, (None, None))),
                            ("CUT", os.path.join(self.dir, ".cut-off.json"))):
            p = mock.patch.object(revive, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"SHEPHERDR_TASK_BOOT_ID": "boot-1"})
        p.start()
        self.addCleanup(p.stop)

    def assistant(self, addr="t1", pid=100, agent_pid=101, status="done"):
        self.terms[addr] = {"address": addr, "state": "live", "pid": pid, "cwd": "/home/me", "template": "assistant",
                            "argv": ["claude", "--model", "opus", "You are the coordinator..."], "status": {"state": status},
                            "foreground": {"pid": agent_pid, "name": "claude", "argv": ["/opt/claude", "--model", "opus", "You are..."], "cwd": "/home/me/app"},
                            "labels": {"shepherdr.role": "coordinator", "shepherdr.chat": "p1"}}
        self.sessions[agent_pid] = ("S1", self.log)

    def crash(self, addr, pid=200):
        """What the core does with a kept terminal whose program was lost: a shell, labels kept."""
        t = self.terms[addr]
        t.update(pid=pid, argv=["/bin/bash"], template=None, status=None, foreground={"pid": pid, "name": "bash", "argv": ["/bin/bash"], "cwd": t["cwd"]})

    def tick(self):
        report = {}
        self.r.record_pass(report)
        return report

    def test_a_running_agents_session_is_recorded(self):
        self.assistant()
        self.assertEqual(self.tick().get("recorded"), ["t1"])
        rec = json.loads(self.terms["t1"]["labels"]["shepherdr.resume"])
        self.assertEqual((rec["session"], rec["log"], rec["argv"], rec["pid"], rec["shell"]), ("S1", self.log, ["claude", "--model", "opus"], 100, False))
        self.assertEqual(self.tick(), {})  # nothing new: not written again

    def test_a_crashed_agent_is_left_as_it_is(self):
        self.assistant(status="working")
        self.tick()
        self.crash("t1")
        self.assertEqual(self.tick(), {})  # nothing typed into its shell (the fake core refuses a send), nothing reported
        self.assertEqual(json.loads(self.terms["t1"]["labels"]["shepherdr.resume"])["session"], "S1")  # its session stays known, for Restart

    def test_other_terminals_are_left_alone(self):
        self.terms["t3"] = {"address": "t3", "state": "live", "pid": 5, "argv": ["/bin/bash"], "labels": {},
                            "foreground": {"pid": 5, "name": "bash", "argv": ["/bin/bash"]}}
        self.assertEqual(self.tick(), {})
        self.assertNotIn("shepherdr.resume", self.terms["t3"]["labels"])

    def test_nothing_restarts_an_agent_by_itself(self):
        """No pass of the tick or the scheduler types an agent back, retries a cut turn or hands a task to a backup."""
        import shepherdr_task.tick as tick
        import shepherdr_task.automations as au
        import shepherdr_task.takeover as takeover
        import shepherdr_task.provider as provider
        for mod, names in ((tick, ("revive_pass", "retry_pass", "retry_one", "takeover")), (au, ("retry_pass", "backup_pass")),
                           (takeover, ("takeover", "backup_for", "handover")), (self.r, ("revive_pass", "plan", "shell_line")),
                           (provider, ("NUDGE", "PROVIDER_WAITS"))):
            for name in names:
                self.assertFalse(hasattr(mod, name), f"{mod.__name__}.{name}")
        self.assertFalse(os.path.exists(os.path.join(BIN, "shepherdr_task", "autopilot.py")))


class BackAfterReboot(unittest.TestCase):
    """#1545: herdr-core brings an Assistant's terminal back after a reboot as a plain shell, labels kept. One that was
    running when the machine went down starts again on its own conversation (revive.restart_assistant, no message);
    one the person had stopped stays stopped; one that can't start is listed in one alert with Restart all. The
    machine's boot is SHEPHERDR_TASK_BOOT_ID; the restart itself is faked (NeverRevived's core allows only labels)."""

    # NeverRevived's fake core, reused (a subclass would run its tests again)
    assistant, crash, tick = NeverRevived.assistant, NeverRevived.crash, NeverRevived.tick

    def setUp(self):
        NeverRevived.setUp(self)
        import shepherdr_task.settings as settings
        import shepherdr_task.launch as launch
        self.restarted, self.next = [], "t9"

        self.ends = False  # the new agent ends at once (its conversation gone)

        def restart(k, message):
            self.restarted.append((k["address"], message))
            if self.next:
                del self.terms[k["address"]]  # the old terminal ends (hc kill, hc rm)
                self.terms[self.next] = {"address": self.next, "state": "finished" if self.ends else "live", "labels": {}}
            return self.next
        self.terms["shepherdr-automations"] = {"address": "shepherdr-automations", "state": "live", "labels": {},
                                           "foreground": {"pid": 9, "name": "python3", "argv": ["python3"]}}
        for obj, name, value in ((self.r, "restart_assistant", restart), (settings, "machine_name", lambda: "vm-a"),
                                 (launch, "core_spaces", lambda: [{"id": "sp1", "name": "shop", "folder": "/w/shop"}])):
            p = self.mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def boot(self, n):
        p = self.mock.patch.dict(os.environ, {"SHEPHERDR_TASK_BOOT_ID": n, "SHEPHERDR_TASK_BOOT_SETTLE": "0"})
        p.start()
        self.addCleanup(p.stop)

    def record(self, addr="t1"):
        return json.loads(self.terms[addr]["labels"]["shepherdr.resume"])

    def alert(self):
        v = self.terms["shepherdr-automations"]["labels"].get("shepherdr.alert")
        return json.loads(v) if v else None

    def test_an_assistant_running_at_shutdown_starts_again_on_its_conversation(self):
        self.assistant()
        self.tick()
        self.assertEqual(self.record()["boot"], "boot-1")
        self.crash("t1")
        self.boot("boot-2")
        self.assertEqual(self.tick()["back"], [{"was": "t1", "now": "t9"}])
        self.assertEqual(self.restarted, [("t1", None)], "resumed, no message typed")
        self.assertIsNone(self.alert())

    def test_gate_one_its_provider_stopped_before_the_reboot_waits_for_the_person(self):
        """dmalis/shepherdr#754: its own log ended on its plan's limit when the machine went down: never started again
        on its own (launch_gate), and the alert says why; the person's Restart all or a message starts it."""
        self.assistant()
        with open(self.log, "w") as f:
            for row in ({"type": "user", "message": {"role": "user", "content": "go on"}, "timestamp": "2026-11-22T10:00:00Z"},
                        {"type": "assistant", "isApiErrorMessage": True, "uuid": "u1", "timestamp": "2026-11-22T10:01:00Z",
                         "error": "", "apiErrorStatus": 0,
                         "message": {"content": [{"type": "text", "text": "You've hit your usage limit · resets 3pm"}]}}):
                f.write(json.dumps(row) + "\n")
        self.tick()
        self.crash("t1")
        self.boot("boot-2")
        report = self.tick()
        self.assertEqual(self.restarted, [], "an Assistant its provider stopped started again after the reboot")
        self.assertEqual([x["was"] for x in report.get("stop_held") or []], ["t1"])
        self.assertIn("plan limit", self.alert()["body"], "the alert doesn't say why it waits")
        self.assertIn("launch_refused", self.record())

    def test_one_the_person_stopped_stays_stopped(self):
        self.assistant()
        self.tick()
        self.crash("t1")  # their /exit or Ctrl+C: a shell in front, in this same boot
        self.assertEqual(self.tick(), {})
        self.assertTrue(self.record()["stopped"])
        self.boot("boot-2")
        self.assertEqual(self.tick(), {})
        self.assertEqual(self.restarted, [])

    def test_a_crash_in_this_boot_is_not_restarted(self):
        self.assistant()
        self.tick()
        self.crash("t1")
        self.tick()
        self.tick()
        self.assertEqual(self.restarted, [])

    def test_a_tasks_agent_is_left_to_its_task(self):
        self.assistant()
        self.terms["t1"]["labels"]["shepherdr.task"] = "SHOP-2"
        self.tick()
        self.crash("t1")
        self.boot("boot-2")
        self.assertEqual(self.tick(), {})
        self.assertEqual(self.restarted, [])

    def test_a_record_from_before_this_change_is_never_restarted(self):
        self.assistant()
        self.tick()
        rec = self.record()
        rec.pop("boot")
        self.terms["t1"]["labels"]["shepherdr.resume"] = json.dumps(rec)
        self.crash("t1")
        self.boot("boot-2")
        self.tick()
        self.assertEqual(self.restarted, [])

    def test_one_that_cannot_start_is_in_one_alert_until_it_runs_again(self):
        self.assistant("t1")
        self.assistant("t2", pid=110, agent_pid=111)
        self.terms["t1"]["labels"]["shepherdr.space"] = "sp1"
        self.tick()
        self.crash("t1")
        self.crash("t2", pid=210)
        self.boot("boot-2")
        self.next = None
        report = self.tick()
        self.assertEqual(report["not_back"], ["t1", "t2"])
        a = self.alert()
        self.assertEqual((a["title"], a["restart"], a["task"]), ("Not back after the restart", ["t1", "t2"], "vm-a"))
        self.assertIn("shop, me", a["body"])  # its space's name, else its folder's
        self.assertIn("Restart all", a["body"])
        # marked stopped: never tried again by itself, and the alert stays as it is
        self.assertTrue(self.record("t1")["stopped"])
        self.assertEqual(self.tick(), {})
        self.assertEqual(len(self.restarted), 2)
        # one started again (its Restart, Restart all, a message): the alert lists the other; then none: it goes
        del self.terms["t1"]
        self.tick()
        self.assertEqual(self.alert()["restart"], ["t2"])
        self.assertEqual(self.alert()["id"], a["id"], "the same alert, not a new one")
        del self.terms["t2"]
        self.tick()
        self.assertIsNone(self.alert())
        self.assertFalse(os.path.exists(self.r.CUT))

    def test_one_that_ends_at_once_is_in_the_alert(self):
        self.assistant()
        self.tick()
        self.crash("t1")
        self.boot("boot-2")
        self.ends = True
        report = self.tick()
        self.assertNotIn("back", report)
        self.assertEqual(report["not_back"], ["t9"])
        self.assertEqual(self.alert()["restart"], ["t9"])
        del self.terms["t9"]  # its chat's Restart: restart.sh ends and removes it
        self.tick()
        self.assertIsNone(self.alert())

    def test_the_alert_comes_back_on_a_new_scheduler_terminal(self):
        self.assistant()
        self.tick()
        self.crash("t1")
        self.boot("boot-2")
        self.next = None
        self.tick()
        self.terms["shepherdr-automations"]["labels"] = {}  # scheduler --ensure replaced its terminal
        self.tick()
        self.assertEqual(self.alert()["restart"], ["t1"])

    def test_this_machines_boot_is_known(self):
        os.environ.pop("SHEPHERDR_TASK_BOOT_ID")
        self.r._boot = None
        self.assertTrue(self.r.boot_id())


class AutomationFromAnotherMachine(unittest.TestCase):
    """SHEP-14: an automation on machine A hears task events in a folder on machine B (--from). Two
    linked machines, simulated: B is a real shepherdr-task process on its own task store (asked as
    `shepherdr-task --on vmb auto feed` would ask it, its hc a fake that knows no terminals); A runs the
    scheduler's real round on another store. Only starting agents and the other passes are mocked."""

    def setUp(self):
        import argparse
        import contextlib
        import io
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.automations as au
        import shepherdr_task.store as store
        import shepherdr_task.settings as settings
        import shepherdr_task.machines as machines
        import shepherdr_task.home as home
        self.au, self.argparse, self.io, self.redirect = au, argparse, io, contextlib.redirect_stdout
        self.tmp = tempfile.mkdtemp()
        self.a_store, self.b_store = os.path.join(self.tmp, "a-tasks"), os.path.join(self.tmp, "b-tasks")
        self.a_folder, self.b_folder = os.path.join(self.tmp, "a-app"), os.path.join(self.tmp, "shepherdr")
        for f in (self.a_folder, self.b_folder):
            os.makedirs(f)
            subprocess.run(["git", "init", "-q", f], check=True)
        os.makedirs(self.b_store)
        fakebin = os.path.join(self.tmp, "bin")
        os.makedirs(fakebin)
        with open(os.path.join(fakebin, "hc"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(fakebin, "hc"), 0o755)
        self.b_env = {**os.environ, "SHEPHERDR_TASK_STORE": self.b_store, "PATH": fakebin + os.pathsep + os.environ.get("PATH", ""),
                      "SHEPHERDR_TASK_SETTINGS": os.path.join(self.tmp, "b-settings.json")}
        self.b_tasks, self.b_up, self.started = [], True, []
        self.write_b()
        real_run = subprocess.run

        def run(argv, **kw):
            # A's `shepherdr-task --on vmb ...`: answered by B's own shepherdr-task, or not at all while B is down.
            if "--on" in argv and argv[argv.index("--on") + 1] == "vmb":
                if not self.b_up:
                    return subprocess.CompletedProcess(argv, 1, "", "hc: vmb: connection refused\n")
                rest = argv[argv.index("--on") + 2:]
                # on this run's throwaway HOME shepherdr-task refuses hc (base.not_real): B's hc is a fake, so let it
                b = ("import sys, runpy; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
                     "import shepherdr_task.base as base; base.not_real = lambda: None;"
                     "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')")
                return real_run([sys.executable, "-c", b, BIN, os.path.join(BIN, "shepherdr-task"), *rest], env=self.b_env, **kw)
            return real_run(argv, **kw)

        def begin(s, t, argv, space, parent=None, hold=None, **kw):
            t["state"], t["started"] = "running", 1
            self.started.append({"ref": s.ref(t), "prompt": t["prompt"]})

        patches = [mock.patch.object(store, "STORE", self.a_store), mock.patch.object(au, "STORE", self.a_store),
                   mock.patch.object(au, "SEEN", os.path.join(self.a_store, ".seen.json")),
                   mock.patch.object(settings, "SETTINGS", os.path.join(self.tmp, "a-settings.json")),
                   mock.patch.object(au.subprocess, "run", run), mock.patch.object(au, "guard", lambda a: None),
                   mock.patch.object(au, "begin", begin), mock.patch.object(au, "queue_reason", lambda s, t: None),
                   mock.patch.object(au, "worker_argv", lambda s, t, space: ["claude"]),
                   mock.patch.object(au, "ensure_scheduler", lambda quiet=False: {}),
                   mock.patch.object(au, "default_space", lambda: "sp1"),
                   mock.patch.object(au, "live_agents", lambda key: []),
                   mock.patch.object(machines, "connected_machines", lambda: [{"name": "vmb", "state": "connected"}]),
                   mock.patch.object(home, "home_pass", lambda r: None),
                   mock.patch.dict(os.environ, {"HC_TERMINAL_ID": ""})]
        patches += [mock.patch.object(au, n, lambda *a, **k: None) for n in (
            "tick_store", "stopped_pass", "archive_pass", "news_pass", "ended_pass",
            "cli_check_pass", "machines_pass")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def write_b(self):
        """B's task list as its own shepherdr-task keeps it."""
        from_b = {"version": 1, "folder": self.b_folder, "kind": "repo", "name": "shepherdr", "prefix": "SHEP",
                  "next": len(self.b_tasks) + 1, "tasks": self.b_tasks}
        slug = self.b_folder.strip("/").replace("/", "-")
        with open(os.path.join(self.b_store, slug + ".json"), "w") as f:
            json.dump(from_b, f)

    def b_task(self, title, state="todo", **kw):
        self.b_tasks.append({"id": len(self.b_tasks) + 1, "title": title, "prompt": "", "mode": "worktree", "state": state,
                             "created": 1, "agents": [], **kw})
        self.write_b()

    def b_merge(self, n):
        t = self.b_tasks[n - 1]
        t.update(state="done", merged=True, done_at=2)
        self.write_b()

    def auto(self, sub, **kw):
        args = self.argparse.Namespace(auto=sub, folder=self.a_folder, json=True, id=None, title=None, prompt=None,
                                       prompt_file=None, every=None, on=None, match=None, agent=None, space=None,
                                       parent=None, here=False, worktree=False, from_=None)
        for k, v in kw.items():
            setattr(args, k, v)
        out = self.io.StringIO()
        with self.redirect(out):
            self.au.cmd_auto(args)
        return json.loads(out.getvalue())

    def round(self):
        """One scheduler round on A; each round reads all it knows from disk (a restart loses nothing)."""
        report = {"started": [], "done": [], "attention": [], "fired": []}
        self.au.one_pass(report)
        return report["fired"]

    def test_a_merge_on_b_starts_one_run_on_a(self):
        self.b_task("Fix the scheduler")
        self.b_task("Write docs")
        a = self.auto("add", title="Update Shepherdr everywhere", prompt="Update every machine.", on="merged",
                      from_=f"vmb:{self.b_folder}")
        self.assertEqual(a["from"], f"vmb:{self.b_folder}")
        self.assertIn(f"When a task is merged in vmb:{self.b_folder}", a["trigger"])
        self.assertNotIn("warning", a)
        self.assertEqual(self.round(), [])  # nothing happened on B yet
        self.b_merge(1)
        fired = self.round()
        self.assertEqual([f["why"] for f in fired], ["merged: vmb:SHEP-1"])
        self.assertEqual(len(self.started), 1)
        brief = self.started[0]["prompt"]
        self.assertTrue(brief.startswith("Update every machine."))
        for words in ("SHEP-1", "Fix the scheduler", "vmb"):
            self.assertIn(words, brief)
        # Rounds again, and A's scheduler restarted (a round keeps nothing in memory): no second run.
        self.assertEqual(self.round() + self.round(), [])
        self.assertEqual(len(self.started), 1)
        # auto show and list say where it listens
        shown = self.auto("show", id="1")
        self.assertEqual(shown["from"], f"vmb:{self.b_folder}")
        self.assertEqual(shown["runs"][-1]["from"], f"vmb:{self.b_folder}")

    def round_at(self, at_ms):
        from unittest import mock
        with mock.patch.object(self.au, "now", lambda: at_ms):
            return self.round()

    def test_a_blip_is_no_needs_you(self):
        """SHEP-242: B not answering for a round or two (a busy line) flags nothing; auto show keeps why."""
        self.b_task("Fix one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        t0 = 1_800_000_000_000
        self.round_at(t0)
        self.b_up = False
        self.round_at(t0 + 15_000)
        self.round_at(t0 + 30_000)
        shown = self.auto("show", id="1")
        self.assertIsNone(shown["last_error"])  # no Needs you
        self.assertEqual(shown["from_error"]["misses"], 2)
        self.assertIn("connection refused", shown["from_error"]["message"])
        listed = self.auto("list", all=False)
        self.assertFalse(any(a.get("last_error") for a in listed))
        self.b_up = True
        self.round_at(t0 + 45_000)
        self.assertIsNone(self.auto("show", id="1")["from_error"])

    def test_a_long_outage_says_so_then_clears_on_recovery(self):
        """SHEP-242: B down every round for 15 minutes: Needs you, in plain words ("Can't reach vmb since ..."),
        not "Didn't start its task"; B back: the flag goes, and is saved."""
        import datetime
        self.b_task("Fix one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        t0 = 1_800_000_000_000
        self.round_at(t0)
        self.b_up = False
        down = t0 + 15_000
        for k in range(0, 14 * 60_000, 60_000):
            self.round_at(down + k)
        self.assertIsNone(self.auto("show", id="1")["last_error"])  # 14 minutes: still quiet
        self.round_at(down + 15 * 60_000)
        err = self.auto("show", id="1")["last_error"]
        since = f"{datetime.datetime.fromtimestamp(down / 1000):%H:%M}"
        self.assertEqual(err["kind"], "from")
        self.assertEqual(err["message"], f"Can't reach vmb since {since}")
        self.assertIn("connection refused", err["detail"])
        self.assertNotIn("start", err["message"])
        # B answers again: the flag is gone from the saved list, with nothing else to save that round
        self.b_up = True
        self.round_at(down + 16 * 60_000)
        shown = self.auto("show", id="1")
        self.assertIsNone(shown["last_error"])
        self.assertIsNone(shown["from_error"])

    def test_recovery_saves_a_cleared_error(self):
        """SHEP-242: a "from" error (as an older shepherdr-task kept it, no from_error) clears on B's next answer and is
        saved, though that round changes nothing else."""
        self.b_task("Fix one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        self.round()
        from shepherdr_task.store import locate, Store
        with Store(locate(self.a_folder)) as s:
            s.data["automations"][0]["last_error"] = {"at": 1, "message": "Couldn't ask vmb: down", "kind": "from"}
            s.dirty = True
        self.assertIsNotNone(self.auto("show", id="1")["last_error"])
        self.round()
        self.assertIsNone(self.auto("show", id="1")["last_error"])

    def test_missed_while_down_is_caught_up_once(self):
        self.b_task("Fix one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        self.round()
        # B can't be reached: its merges meanwhile wait, and nothing fires
        self.b_up = False
        self.b_merge(1)
        self.b_task("Fix two", state="done", merged=True)  # added and merged while unseen
        self.assertEqual(self.round(), [])
        self.assertIn("Couldn't ask vmb", self.auto("show", id="1")["from_error"]["message"])
        # B is back: each merge fires once, the error goes
        self.b_up = True
        self.assertEqual(sorted(f["why"] for f in self.round()), ["merged: vmb:SHEP-1", "merged: vmb:SHEP-2"])
        self.assertEqual(self.round(), [])
        self.assertIsNone(self.auto("show", id="1")["from_error"])
        self.assertIsNone(self.auto("show", id="1")["last_error"])
        # A was down (no rounds) while B merged another: once, on A's next round
        self.b_task("Fix three")
        self.round()
        self.b_merge(3)
        self.assertEqual([f["why"] for f in self.round()], ["merged: vmb:SHEP-3"])
        self.assertEqual(self.round(), [])
        self.assertEqual(len(self.started), 3)

    def test_match_still_narrows(self):
        self.b_task("Fix the scheduler")
        self.b_task("Write docs")
        self.auto("add", title="Update", prompt="Go.", on="merged", match="fix", from_=f"vmb:{self.b_folder}")
        self.b_merge(2)
        self.assertEqual(self.round(), [])
        self.b_merge(1)
        self.assertEqual([f["why"] for f in self.round()], ["merged: vmb:SHEP-1"])

    def test_other_events_too(self):
        self.auto("add", title="Look", prompt="Look.", on="added,ready", from_=f"vmb:{self.b_folder}")
        self.b_task("New thing")
        self.assertEqual([f["why"] for f in self.round()], ["added: vmb:SHEP-1"])
        self.b_tasks[0]["state"] = "ready"
        self.write_b()
        self.assertEqual([f["why"] for f in self.round()], ["ready: vmb:SHEP-1"])

    def b_cmd(self, *argv):
        """B's own shepherdr-task, as the person or an agent there runs it."""
        b = ("import sys, runpy; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]);"
             "import shepherdr_task.base as base; base.not_real = lambda: None;"
             "sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        r = subprocess.run([sys.executable, "-c", b, BIN, os.path.join(BIN, "shepherdr-task"), *argv, "--folder", self.b_folder],
                           env=self.b_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.b_store, self.b_folder.strip("/").replace("/", "-") + ".json")) as f:
            self.b_tasks = json.load(f)["tasks"]

    def test_merged_then_reopened_between_rounds_fires_once(self):
        """SHEP-423, the missed 3.2.6: its release task was accepted (merged), then reopened for its agent to tag it
        and done again, all between two of A's rounds. Done again it read "not merged", so no round ever saw a merge."""
        self.b_task("Release Shepherdr 3.2.6", state="ready")
        self.auto("add", title="Update Shepherdr everywhere", prompt="Go.", on="merged", match="Release Shepherdr",
                  from_=f"vmb:{self.b_folder}")
        self.assertEqual(self.round(), [])
        self.b_merge(1)
        self.b_cmd("reopen", "SHEP-1")
        self.b_cmd("done", "SHEP-1")
        self.assertTrue(self.b_tasks[0]["merged"])  # done again, still merged
        self.assertEqual([f["why"] for f in self.round()], ["merged: vmb:SHEP-1"])
        # reopened and done again once more (seen this time): never a second run
        self.b_cmd("reopen", "SHEP-1")
        self.assertEqual(self.round(), [])
        self.b_cmd("done", "SHEP-1")
        self.assertEqual(self.round() + self.round(), [])
        self.assertEqual(len(self.started), 1)

    def test_merged_then_reopened_seen_while_reopened(self):
        """A round that only sees it reopened (Working again after its merge) fires then, and once."""
        self.b_task("Release one", state="ready")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        self.round()
        self.b_merge(1)
        self.b_cmd("reopen", "SHEP-1")
        self.assertEqual([f["why"] for f in self.round()], ["merged: vmb:SHEP-1"])
        self.b_cmd("done", "SHEP-1")
        self.assertEqual(self.round(), [])

    def test_an_older_record_never_fires_a_seen_merge_again(self):
        """A record kept before SHEP-423 (no "merged" in it) that saw a task done: done again merged is no news."""
        self.b_task("Fix one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        self.b_merge(1)
        self.assertEqual(len(self.round()), 1)
        from shepherdr_task.store import locate, Store
        with Store(locate(self.a_folder)) as s:
            for rec in s.data["automations"][0]["from_seen"].values():
                if isinstance(rec, dict):
                    rec.pop("merged", None)
            s.dirty = True
        self.b_cmd("reopen", "SHEP-1")
        self.assertEqual(self.round(), [])
        self.b_cmd("done", "SHEP-1")
        self.assertEqual(self.round(), [])

    def test_a_merge_during_an_edit_runs_once(self):
        self.b_task("Release one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        self.round()
        self.b_merge(1)
        # edited before A's next round: its prompt, and --from given again as it was
        self.auto("edit", id="1", prompt="Update all.", from_=f"vmb:{self.b_folder}")
        self.assertEqual([f["why"] for f in self.round()], ["merged: vmb:SHEP-1"])
        self.assertEqual(self.round(), [])
        self.assertEqual(len(self.started), 1)
        self.assertTrue(self.started[0]["prompt"].startswith("Update all."))

    def test_a_merge_during_a_scheduler_restart_runs_once(self):
        """A's scheduler down (no rounds) while B merges: its first round back runs it, once."""
        self.b_task("Release one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        self.round()
        self.b_merge(1)
        self.b_task("Release two", state="done", merged=True)  # added and merged while it was down
        self.assertEqual(sorted(f["why"] for f in self.round()), ["merged: vmb:SHEP-1", "merged: vmb:SHEP-2"])
        self.assertEqual(self.round() + self.round(), [])
        self.assertEqual(len(self.started), 2)

    def test_a_merge_while_no_agent_could_start_runs_once(self):
        from unittest import mock
        import shepherdr_task.base as base
        self.b_task("Release one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        self.round()
        self.b_merge(1)

        def broken(*a, **k):
            raise RuntimeError("hc: the session is down")
        # a start that breaks outright: nothing of the round is saved, so the merge is still news next round
        with mock.patch.object(self.au, "begin", broken):
            self.round()
        self.assertEqual(self.auto("show", id="1")["runs"], [])
        self.assertEqual([f["why"] for f in self.round()], ["merged: vmb:SHEP-1"])
        self.assertEqual(self.round(), [])
        self.assertEqual(len(self.started), 1)
        # a start refused (its agent can't start): one run, on record with why, never fired again
        self.b_task("Release two")
        self.round()
        self.b_merge(2)

        def refused(s, t, space):
            raise base.Fail("claude is signed out")
        with mock.patch.object(self.au, "worker_argv", refused):
            self.assertEqual([f["why"] for f in self.round()], ["merged: vmb:SHEP-2"])
        self.assertEqual(self.round() + self.round(), [])
        runs = self.auto("show", id="1")["runs"]
        self.assertEqual(len(runs), 2)
        self.assertIn("signed out", runs[-1]["error"])

    def test_show_says_when_it_last_heard(self):
        """auto show: when it last heard the machine it listens to, and that it can't hear it."""
        import datetime
        self.b_task("Fix one")
        self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        t0 = 1_800_000_000_000
        from unittest import mock
        with mock.patch.object(self.au, "now", lambda: t0):
            shown = self.auto("show", id="1")
            self.assertIsNone(shown["heard"])
            self.assertIn("hasn't heard from vmb yet", shown["heard_words"])
            self.round()
            shown = self.auto("show", id="1")
            self.assertEqual(shown["heard"], t0)
            self.assertTrue(shown["hearing"])
            at = f"{datetime.datetime.fromtimestamp(t0 / 1000):%H:%M}"
            self.assertEqual(shown["heard_words"], f"last heard from vmb {at}")
            self.assertIn(f"; last heard from vmb {at}", self.au.auto_line(shown))
        # the scheduler stopped asking: it says so
        with mock.patch.object(self.au, "now", lambda: t0 + 10 * 60_000):
            shown = self.auto("show", id="1")
            self.assertFalse(shown["hearing"])
            self.assertIn(f"can't hear vmb: last heard {at}", shown["heard_words"])
        # B can't be reached
        self.b_up = False
        down = t0 + 15_000
        self.round_at(down)
        with mock.patch.object(self.au, "now", lambda: down):
            shown = self.auto("show", id="1")
        self.assertFalse(shown["hearing"])
        self.assertEqual(shown["heard"], t0)
        self.assertEqual(shown["heard_words"], f"can't hear vmb since {datetime.datetime.fromtimestamp(down / 1000):%H:%M}")

    def test_unknown_or_unreachable_machine(self):
        with self.assertRaises(self.au.Fail) as e:
            self.auto("add", title="Update", prompt="Go.", on="merged", from_="vm-nope:/home/x/app")
        self.assertIn("No machine vm-nope", str(e.exception))
        with self.assertRaises(self.au.Fail):
            self.auto("add", title="Update", prompt="Go.", from_=f"vmb:{self.b_folder}")  # no --on
        self.b_up = False
        a = self.auto("add", title="Update", prompt="Go.", on="merged", from_=f"vmb:{self.b_folder}")
        self.assertIn("couldn't ask vmb", a["warning"])
        # its first answer is its first look: from then on every merge is news
        self.b_task("Fix")
        self.b_up = True
        self.assertEqual(self.round(), [])
        self.b_merge(1)
        self.assertEqual(len(self.round()), 1)


class LostLogs(unittest.TestCase):
    """SHEP-26: a task agent that ended before any pass saw its session (a short automation run) gets
    its log found afterwards, so its chat reads back once its terminal is gone. A throwaway HOME
    with Claude Code and Codex logs; nothing is run."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.sessions as sessions
        import shepherdr_task.tick as tick
        self.sessions, self.tick = sessions, tick
        self.home = tempfile.mkdtemp()
        p = mock.patch.object(sessions, "HOME", self.home)
        p.start()
        self.addCleanup(p.stop)
        self.folder = "/Users/me"
        self.at = 1793873842495  # the agent's launch (ms)

    def stamp(self, ms):
        import datetime
        return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).isoformat().replace("+00:00", "Z")

    def claude_log(self, sid, at, first, folder=None):
        d = self.sessions.project_dir(folder or self.folder)
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, sid + ".jsonl")
        with open(f, "w") as fh:
            fh.write(json.dumps({"type": "mode", "mode": "normal", "sessionId": sid}) + "\n")
            fh.write(json.dumps({"type": "user", "timestamp": self.stamp(at), "sessionId": sid, "message": {"role": "user", "content": first}}) + "\n")
            fh.write(json.dumps({"type": "assistant", "timestamp": self.stamp(at + 2000), "message": {"role": "assistant", "content": [{"type": "text", "text": "Done."}]}}) + "\n")
        return f

    def store(self, task):
        class S:
            dirty = False
            loc = {"folder": self.folder}
            def ref(self, t): return "ELIA-5"
        return S()

    def test_an_ended_agent_without_a_session_gets_the_log_that_names_its_task(self):
        # the Home Assistant's own session in the same folder (started earlier), another task's run after, and its own
        self.claude_log("assistant", self.at - 3600000, "You are the coordinator of one space in Herdr")
        self.claude_log("other", self.at + 5000, "Your task, ELIA-50:\nSomething else")
        mine = self.claude_log("mine", self.at + 1500, [{"type": "text", "text": "You work on one Herdr task.\n\nYour task, ELIA-5:\nSay hi"}])
        t = {"id": 5, "state": "done", "done_at": self.at + 14268, "ended_at": self.at + 81555,
             "agents": [{"address": "t1h", "agent": "claude", "argv": ["claude"], "at": self.at, "parent": "t13", "ended": self.at + 81555}]}
        self.assertTrue(self.tick.lost_log(t, t["agents"][0]))
        s = self.store(t)
        self.sessions.find_lost_logs(s, t)
        self.assertEqual(t["agents"][0]["log"], mine)
        self.assertTrue(s.dirty)
        # looked for once: never again
        self.assertFalse(self.tick.lost_log(t, t["agents"][0]))

    def test_by_its_session_when_it_has_one(self):
        mine = self.claude_log("S9", self.at, "anything", folder="/elsewhere")
        t = {"id": 5, "state": "done", "agents": [{"address": "t1", "agent": "claude", "session": "S9", "at": self.at, "ended": self.at + 1}]}
        self.sessions.find_lost_logs(self.store(t), t)
        self.assertEqual(t["agents"][0]["log"], mine)

    def codex_log(self, n, after, cwd, first):
        import datetime
        day = datetime.date.fromtimestamp(self.at / 1000)
        d = os.path.join(self.home, ".codex", "sessions", f"{day:%Y}", f"{day:%m}", f"{day:%d}")
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, f"rollout-2026-11-05T10-00-0{n}-0199aaaa-bbbb-cccc-dddd-eeeeeeeeeee{n}.jsonl")
        with open(f, "w") as fh:
            fh.write(json.dumps({"timestamp": self.stamp(self.at + after), "type": "session_meta", "payload": {"id": "x", "timestamp": self.stamp(self.at + after), "cwd": cwd}}) + "\n")
            fh.write(json.dumps({"timestamp": self.stamp(self.at + after + 100), "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>…</environment_context>"}]}}) + "\n")
            fh.write(json.dumps({"timestamp": self.stamp(self.at + after + 100), "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": first}]}}) + "\n")
        return f

    def test_a_codex_rollout(self):
        f = self.codex_log(0, 800, self.folder, "Your task, ELIA-5:\nSay hi")
        t = {"id": 5, "state": "done", "agents": [{"address": "t1", "agent": "codex", "at": self.at, "ended": self.at + 60000}]}
        self.sessions.find_lost_logs(self.store(t), t)
        self.assertEqual(t["agents"][0]["log"], f)

    def test_a_codex_rollout_from_another_tasks_worktree_is_not_its_log(self):
        # #1433: another task's reviewer, started first in its own worktree, whose prompt names this task: every
        # day's Codex rollouts share one folder, so only the folder it recorded tells them apart
        self.codex_log(1, 300, "/Users/me/worktrees/elia-4", "Review ELIA-4 (it follows ELIA-5's change)")
        mine = self.codex_log(2, 800, "/Users/me/worktrees/elia-5", "Your task, ELIA-5:\nSay hi")
        t = {"id": 5, "state": "done", "worktree": "/Users/me/worktrees/elia-5",
             "agents": [{"address": "t1", "agent": "codex", "at": self.at, "ended": self.at + 60000}]}
        self.sessions.find_lost_logs(self.store(t), t)
        self.assertEqual(t["agents"][0]["log"], mine)
        # and none rather than the other folder's when its own was never written
        os.remove(mine)
        t["agents"][0].pop("log"), t["agents"][0].pop("log_looked")
        self.sessions.find_lost_logs(self.store(t), t)
        self.assertNotIn("log", t["agents"][0])

    def test_no_log_left_is_looked_for_once_and_stays_none(self):
        self.claude_log("before", self.at - 7200000, "Your task, ELIA-5:\nan older run")  # started long before this agent
        t = {"id": 5, "state": "done", "agents": [{"address": "t1", "agent": "claude", "at": self.at, "ended": self.at + 60000}]}
        self.sessions.find_lost_logs(self.store(t), t)
        self.assertNotIn("log", t["agents"][0])
        self.assertTrue(t["agents"][0]["log_looked"])
        self.assertFalse(self.tick.lost_log(t, t["agents"][0]))

    def test_a_running_agent_is_left_to_the_session_pass(self):
        t = {"id": 5, "state": "running", "agents": [{"address": "t1", "agent": "claude", "at": self.at}]}
        self.assertFalse(self.tick.lost_log(t, t["agents"][0]))


class AgentReactions(unittest.TestCase):
    """SHEP-48: Reactions for every agent: a task worker, an automation's run and a plain agent tab are
    told by their space at the start (no settings block), and a running one its hook taught gets one
    <shepherdr-setting name="reactions"> line when it changes, telling it to carry on. A throwaway settings
    file and state; hc is faked (its terminals are dicts), nothing is sent."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.settings as settings
        import shepherdr_task.reactions as reactions
        import shepherdr_task.assistant_settings as aset
        import shepherdr_task.news as news
        self.settings, self.reactions, self.aset = settings, reactions, aset
        self.dir = tempfile.mkdtemp()
        self.file = os.path.join(self.dir, "shepherdr.json")
        self.terminals, self.sent = {}, []

        def hc_json(*args):
            if args[0] == "ls":  # hc ls --label shepherdr.reactions=<v>
                k, v = args[2].split("=", 1)
                return {"terminals": [{"address": a, "state": t["state"]} for a, t in self.terminals.items()
                                      if (t.get("labels") or {}).get(k) == v]}
            return self.terminals.get(args[1]) if args[0] == "get" else None

        def run(args, **_):
            if args[:2] == ["hc", "label"]:
                k, v = args[3].split("=", 1)
                t = self.terminals[args[2]]
                t["labels"] = {**(t.get("labels") or {}), k: v}
            return subprocess.CompletedProcess(args, 0, "", "")

        for target, name, value in [
            (settings, "SETTINGS", self.file), (reactions, "SETTINGS", self.file),
            (reactions, "STATE", os.path.join(self.dir, ".reactions.json")),
            (reactions, "hc_json", hc_json), (aset, "hc_json", hc_json), (reactions, "run", run), (aset, "run", run),
            (news, "news_send", lambda addr, text: self.sent.append((addr, text)) or True),
        ]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def write(self, d):
        with open(self.file, "w") as f:
            json.dump(d, f)
        self.saves = getattr(self, "saves", 0) + 1
        os.utime(self.file, (1700000000 + self.saves, 1700000000 + self.saves))

    def worker(self, addr="t9", space="sp1", turn=3, **labels):
        """A task's agent (a worker, or an automation's run): its task's space on its terminal."""
        self.terminals[addr] = {"state": "live", "turn": turn, "cwd": "/wt/task-1", "labels": {"shepherdr.task": "dev#1", "shepherdr.task.space": space, **labels}}

    def test_every_agent_type_is_told_by_its_space(self):
        """A task worker and an automation's run (their task's space), a plain agent tab (the space whose folder
        holds its folder, else Everywhere's): the Assistant's Reactions words, on and off, without its block."""
        self.worker("t9", "sp2")
        self.worker("t10", "sp1", **{"shepherdr.task": "dev#auto-3"})
        self.terminals["t11"] = {"state": "live", "cwd": "/repos/shop/web", "labels": {}}
        self.terminals["t12"] = {"state": "live", "cwd": "/elsewhere"}
        self.write({"spaces": {"sp2": {"agents": {"reactions": False}}, "sp4": {"folder": "/repos/shop", "agents": {"reactions": False}}}})
        notes = {a: self.aset.session_note(a) for a in ("t9", "t10", "t11", "t12")}
        from shepherdr_task.feedback import AGENT_NOTE
        fb = "\n" + AGENT_NOTE  # Feedback offers (SHEP-78), on by default
        from shepherdr_task.reply_note import FORM, HANDIN
        own = "\n" + HANDIN + " " + FORM  # dmalis/shepherdr#42: a task's own agents only, suggested replies on by default
        self.assertEqual(notes, {"t9": self.reactions.OFF + fb + own, "t10": self.reactions.GUIDE + fb + own, "t11": self.reactions.OFF + fb, "t12": self.reactions.GUIDE + fb})
        self.assertEqual([self.terminals[a]["labels"]["shepherdr.reactions"] for a in ("t9", "t10", "t11", "t12")], ["off", "on", "off", "on"])
        self.write({"everywhere": {"agents": {"reactions": False}}})
        for a in ("t9", "t10", "t11", "t12"):
            self.assertIn("never react", self.aset.session_note(a))
        for words in ("👀", "👍", "✅", "😂", "🙏", "<hc react=", "never more than one", "never instead of an answer", "<hc no-reply/>", "In to=, leave out double quotes",
                      "most specific, delightful or funny emoji", "not a generic 👍 or 👀 by default", "🚀", "🔥", "🐛", "🧹", "🫡", "🤌", "🍿",
                      "Keep it tasteful", "most messages get none"):
            self.assertIn(words, self.reactions.GUIDE)
        # the turned-on notice carries the same guidance
        self.assertIn("most specific, delightful or funny emoji", self.reactions.TURNED_ON)

    def test_running_agents_of_every_type_are_told_once(self):
        """Workers, automation runs and agent tabs their hook taught are told once when it changes for their
        space, and told to carry on; one never taught (started before) and Assistants (the settings pass
        tells them) are left alone."""
        self.worker("t9", "sp1", **{"shepherdr.reactions": "on"})
        self.worker("t10", "sp2", **{"shepherdr.reactions": "on", "shepherdr.task": "dev#auto-3"})
        self.terminals["t11"] = {"state": "live", "turn": 2, "cwd": "/repos/shop", "labels": {"shepherdr.reactions": "on"}}
        self.worker("t12", "sp1")  # started before: no label
        self.terminals["t5"] = {"state": "live", "turn": 3, "labels": {"shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.reactions": "on"}}
        self.write({"spaces": {"sp1": {"agents": {"reactions": False}}, "sp4": {"folder": "/repos/shop", "agents": {"reactions": False}}}})
        report = {}
        self.reactions.reactions_pass(report, {})
        self.assertEqual(sorted(a for a, _ in self.sent), ["t11", "t9"])
        for _, w in self.sent:
            self.assertRegex(w, r'^<shepherdr-setting name="reactions" value="off" scope="space">Reactions are now off[^<]*'
                                r'<hc react> lines\)\. Nothing to answer: carry on with what you were doing; if nothing, reply only <hc no-reply/>\.</shepherdr-setting>$')
        self.assertEqual(self.terminals["t9"]["labels"]["shepherdr.reactions"], "off")
        self.assertEqual(self.terminals["t10"]["labels"]["shepherdr.reactions"], "on")
        self.assertNotIn("shepherdr.reactions", self.terminals["t12"]["labels"])
        self.assertEqual(self.terminals["t5"]["labels"]["shepherdr.reactions"], "on")
        self.reactions.reactions_pass({}, {})  # the file didn't change: nothing again
        self.write({"spaces": {"sp1": {"agents": {"reactions": False}}, "sp4": {"folder": "/repos/shop", "agents": {"reactions": False}}}, "tasks": {}})
        self.reactions.reactions_pass({}, {})
        self.assertEqual(len(self.sent), 2)
        self.write({})  # back on: each told again, with the how
        self.reactions.reactions_pass({}, {})
        self.assertEqual(sorted(a for a, _ in self.sent[2:]), ["t11", "t9"])
        self.assertIn('scope="everywhere">Reactions are now on', self.sent[2][1])
        self.assertIn("👀", self.sent[2][1])


class NoStarPrompt(unittest.TestCase):
    """SHEP-225 (#981): the one-time "Enjoying Shepherdr?" GitHub star card (SHEP-79) is gone: no command, no module,
    no words in the Assistant's instructions; a settings file still holding its star_prompt reads as before."""

    def test_gone(self):
        self.assertFalse(os.path.exists(os.path.join(BIN, "shepherdr_task", "star.py")))
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "star", "check"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("invalid choice", r.stderr)
        with open(os.path.join(ROOT, "templates", "assistant.md")) as f:
            words = f.read()
        self.assertNotRegex(words, r"shepherdr-task star\b|Enjoying Shepherdr|GitHub star")

    def test_an_old_settings_file_still_loads(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.settings as settings
        path = os.path.join(tempfile.mkdtemp(), "settings.json")
        with open(path, "w") as f:
            json.dump({"version": 1, "everywhere": {"star_prompt": {"asked": 1, "answer": "no"}, "tasks": {"merge": "checks"}}}, f)
        with mock.patch.object(settings, "SETTINGS", path):
            d = settings.read_settings()
        self.assertEqual(d["everywhere"]["tasks"]["merge"], "checks")


class ReachProbeSpaces(unittest.TestCase):
    """SHEP-185, 3.2: a machine's reach map lists its spaces from herdr-core's shared document in Shepherdr's own session
    there (never a window's list: a herdr-app on PATH is not asked); the probe runs for real with a fake hc on PATH."""

    def probe(self, live=None, saved=None, other=None):
        sys.path.insert(0, BIN)
        from shepherdr_task.machines import PROBE
        root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        bin_ = os.path.join(root, "bin")
        os.makedirs(bin_)
        for session, spaces in (("shepherdr", saved or []), ("default", other or [])):
            state = os.path.join(root, "state", "herdr-core", session)
            os.makedirs(state)
            with open(os.path.join(state, "docs.json"), "w") as f:
                json.dump({"herdr-app": {"value": {"spaces": spaces}, "version": 3}}, f)
        hc = ('#!/bin/sh\ncase "$1 $2" in\n'
              '"server status") echo \'{"core":{"id":"c-b","name":"vm-b"}}\' ;;\n'
              '"machine ls") echo \'{"machines":[]}\' ;;\n'
              '"ls --json") echo \'{"terminals":[]}\' ;;\n'
              '*) echo "{}" ;;\nesac\n')
        for name, body in (("hc", hc), ("herdr-app", None if live is None else '#!/bin/sh\necho \'%s\'\n' % json.dumps({"spaces": live}))):
            if body is None:
                continue
            with open(os.path.join(bin_, name), "w") as f:
                f.write(body)
            os.chmod(os.path.join(bin_, name), 0o755)
        env = {**{k: v for k, v in os.environ.items() if k != "HC_SESSION"}, "PATH": bin_, "XDG_STATE_HOME": os.path.join(root, "state")}
        out = subprocess.run([sys.executable, "-c", "import sys; S = sys.stdin.read(); exec(S)", json.dumps({"depth": 0, "seen": [], "timeout": 20})],
                             input=PROBE, capture_output=True, text=True, env=env, timeout=120)
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_the_sessions_document_is_read(self):
        got = self.probe(saved=[{"id": "sp2", "name": "shop", "folder": "/base/shop"}, {"id": "vm/sp9", "name": "far", "machine": "vm"}],
                         other=[{"id": "sp7", "name": "the Herdr app's", "folder": "/base/x"}])
        self.assertEqual([(s["id"], s["name"]) for s in got["spaces"]], [("sp2", "shop")])  # its own, never the default session's
        self.assertEqual(got["home"], os.path.expanduser("~"))

    def test_a_window_is_never_asked(self):
        got = self.probe(live=[{"id": "sp1", "name": "", "folder": os.path.expanduser('~')}], saved=[{"id": "sp3", "name": "lab", "folder": "/base/x"}])
        self.assertEqual([s["id"] for s in got["spaces"]], ["sp3"])


class StopLog(unittest.TestCase):
    """SHEP-189: each agent that goes leaves a line (when, which task, why, what Herdr knew), in the one log (layer
    4b), and logging never raises into the work it records."""

    def test_a_stop_is_a_line_with_the_task_and_why(self):
        import shepherdr_task.base as base
        from unittest import mock
        d = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_STORE": d}):
            base.stop_note("end-done", task="SHEP-1", terminal="t4", status="idle")
        with open(os.path.join(d, ".logs", "tasks.jsonl")) as f:
            line, = [json.loads(x) for x in f]
        self.assertEqual((line["task"], line["cause"], line["terminal"], line["status"]), ("SHEP-1", "end-done", "t4", "idle"))
        self.assertIn("at", line)

    def test_a_log_that_cannot_be_written_does_not_raise(self):
        import shepherdr_task.base as base
        from unittest import mock
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_STORE": "/proc/forbidden"}):
            base.stop_note("gone", task="SHEP-1")  # must not raise


class DiskHoldSaysWhatFillsIt(unittest.TestCase):
    """SHEP-275: a hold for a full disk names its biggest folders, found by du in the background and
    kept a while (queues.disk_top); never du in the hold itself. Throwaway files."""

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.machine as machine
        import shepherdr_task.queues as queues
        import shepherdr_task.task_tmp as task_tmp
        import shepherdr_task.settings as settings
        self.queues, self.machine, self.mock = queues, machine, mock
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.spawned = []
        full = {"memory": 40, "load": 0.1, "cores": 4, "cpu": 3, "disk": 96,
                "disks": [{"path": "home", "pct": 96, "free_gb": 4}, {"path": "/tmp", "pct": 20, "free_gb": 80}]}
        for mod, name, value in ((settings, "SETTINGS", os.path.join(self.tmp, "shepherdr.json")),
                                 (queues, "HOLD_FILE", os.path.join(self.tmp, "machine-hold.json")),
                                 (queues, "DISK_TOP", os.path.join(self.tmp, "disk-top.json")), (queues, "HOME", "/home/demo"),
                                 (machine, "sample", lambda: full), (queues, "_hold", {}), (task_tmp, "pressed", lambda: [])):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.queues.set_hold("vm-demo", {"start_disk": 90})

    def hold(self):
        self.queues._hold.clear()
        self.queues._hold.update(machine="vm-demo", limits={"start_disk": 90})
        return self.queues.machine_hold()

    def test_first_a_look_in_the_background_then_what_it_found(self):
        p = self.mock.patch.object(self.queues.subprocess, "Popen", lambda argv, **k: self.spawned.append(argv[2:]))
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(self.hold(), "vm-demo's disk is 96% full")
        self.assertEqual(self.spawned, [["_disk-top", "/home/demo"]])
        self.assertEqual(self.hold(), "vm-demo's disk is 96% full")   # still looking: not started again
        self.assertEqual(len(self.spawned), 1)
        top = [["/home/demo/dev", 120 * 2 ** 30, "/home/demo/dev/app"], ["/home/demo/.cache", 3 * 2 ** 29, None]]
        with self.mock.patch.object(self.machine, "biggest", lambda path: top), self.mock.patch.object(self.machine, "HOME", "/home/demo"):
            self.queues.cmd_disk_top(type("A", (), {"path": "/home/demo"})())
        self.assertEqual(self.hold(), "vm-demo's disk is 96% full (biggest: ~/dev 120 GB (mostly ~/dev/app), ~/.cache 1.5 GB)")
        self.assertEqual(len(self.spawned), 1)

    def test_a_disk_out_of_file_slots_sweeps_task_temp_folders_then_looks_again(self):
        """dmalis/shepherdr#216: a start held on a full disk (its space or its file slots, here /var/tmp's, where task
        temp folders are) has the safe sweep run once (task_tmp.pressed(): rate-limited), then a new sample decides."""
        import shepherdr_task.task_tmp as task_tmp
        slots = {"memory": 40, "load": 0.1, "cores": 4, "cpu": 3, "disk": 100,
                 "disks": [{"path": "home", "pct": 20, "by": "space"}, {"path": "/var/tmp", "pct": 100, "by": "files", "fullest": True}]}
        after = {**slots, "disk": 60, "disks": [{"path": "home", "pct": 20}, {"path": "/var/tmp", "pct": 60, "by": "files"}]}
        samples, swept = [slots, after], []
        sweep = lambda: swept.append(1) or ["abc123"]
        with self.mock.patch.object(self.machine, "sample", lambda: samples.pop(0)), self.mock.patch.object(task_tmp, "pressed", sweep):
            self.assertIsNone(self.hold())
        self.assertEqual(swept, [1])
        # nothing to sweep (or swept a moment ago): it holds, and says which disk's file slots
        with self.mock.patch.object(self.machine, "sample", lambda: slots), self.mock.patch.object(task_tmp, "pressed", lambda: []):
            self.assertEqual(self.hold(), "vm-demo's disk is 100% full (/var/tmp's file slots)")

    def test_biggest_reads_du(self):
        root = os.path.join(self.tmp, "home")
        for d, mb in (("dev/app", 3), ("dev/b", 1), ("cache", 1)):
            os.makedirs(os.path.join(root, d))
            with open(os.path.join(root, d, "f"), "wb") as f:
                f.write(os.urandom(mb * 2 ** 20))
        top = self.machine.biggest(root)
        self.assertEqual([(os.path.relpath(p, root), os.path.relpath(k, root) if k else None) for p, n, k in top],
                         [("dev", "dev/app"), ("cache", None)])
        self.assertGreaterEqual(top[0][1], 4 * 2 ** 20)


class HeldWhileOnAQuestion(unittest.TestCase):
    """#1213: a Mark up note held for an agent on a question card (shepherdr-task _hold) waits while it stays blocked, then
    goes once, the notes in order. A throwaway held file; hc is never run."""

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.news as news
        self.news = news
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = {"state": "live", "status": {"app": "claude", "state": "blocked"}, "labels": {}}
        self.sent = []
        for name, value in (("HELD", os.path.join(self.tmp, "held.json")), ("hc_json", lambda *a: self.state),
                            ("typing", lambda *a, **k: None),
                            ("plain_send", lambda to, text: self.sent.append((to, text)) or True)):
            p = mock.patch.object(news, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_held_until_answered_then_sent_once_in_order(self):
        self.news.hold("t7", "first note")
        self.news.hold("t7", "second note")
        self.news.held_pass({})
        self.assertEqual(self.sent, [], "never typed into its question")
        self.state["status"]["state"] = "idle"
        report = {}
        self.news.held_pass(report)
        self.assertEqual(self.sent, [("t7", "first note\n\nsecond note")])
        self.assertEqual(report["held"], [{"to": "t7", "messages": 2}])
        self.news.held_pass({})
        self.assertEqual(len(self.sent), 1)

    def test_the_cli_keeps_it(self):
        held = os.path.join(self.tmp, "store")
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "_hold", "t7"], input="a note",
                           env={**os.environ, "SHEPHERDR_TASK_STORE": held}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(held, ".held.json")) as f:
            self.assertEqual([x["text"] for x in json.load(f)["t7"]], ["a note"])


class HeldForTheTrueReason(unittest.TestCase):
    """#12: a message to an Assistant with a question open (and nothing typed) was held as "the person is writing to
    it": the dialog's highlighted option (❯ 1. …) was read as its input line. It still waits, as hc send would answer
    the dialog, but says why, and goes once the question is answered or declined. hc is never run."""
    RULE = "─" * 40 + "\n"
    QUESTION = (RULE + " ☐ Colour\n\nWhich colour do you prefer?\n\n❯ 1. Red\n     Red\n  2. Green\n     Green\n"
                "  3. Type something.\n" + RULE + "  4. Chat about this\n\nEnter to select · ↑/↓ to navigate · Esc to cancel\n")
    EMPTY = RULE + "❯ \x1b[2mTry \"refactor <filepath>\"\x1b[22m\n" + RULE

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.machines as machines
        import shepherdr_task.news as news
        self.news, self.machines, self.mock = news, machines, mock
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.k = {"state": "live", "status": {"app": "claude-code", "state": "idle"}, "labels": {}, "foreground": {"name": "claude"}}
        self.screen = self.EMPTY
        for obj, name, value in ((news, "screen_raw", lambda address, there=None: self.screen), (news, "HELD", os.path.join(self.tmp, "held.json")),
                                 (news, "hc_json", lambda *a: self.k), (machines, "hc_json", lambda *a: self.k)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_a_question_with_an_empty_line_is_not_input(self):
        self.k["status"]["state"] = "blocked"
        self.screen = self.QUESTION
        self.assertEqual(self.news.typing("t3", self.k), "asking")
        self.assertEqual(self.news.typing("t3", {**self.k, "status": "blocked"}), "asking")

    def test_numbered_words_typed_in_the_input_line_are_still_input(self):
        self.screen = self.RULE + "❯ 1. fix the failing test\n" + self.RULE
        self.assertEqual(self.news.typing("t3", self.k), "input")
        with self.mock.patch.object(self.news, "suggested", lambda k: ["1. fix the failing test"]):
            self.assertIsNone(self.news.typing("t3", self.k), "one of its own suggested replies is no one typing (#1207)")

    def test_an_empty_input_line_holds_nothing_and_typed_words_still_do(self):
        self.assertIsNone(self.news.typing("t3", self.k), "the CLI's dim placeholder is no one's words")
        self.screen = self.RULE + "❯ hello there\n" + self.RULE
        self.assertEqual(self.news.typing("t3", self.k), "input")
        self.k["labels"]["shepherdr.typing"] = "1"  # long gone: nothing sets it since 3.2, so an emptied chat box holds nothing
        self.screen = self.EMPTY
        self.assertIsNone(self.news.typing("t3", self.k))

    def test_tell_assistant_says_it_is_asking_and_why_otherwise(self):
        self.k["status"]["state"] = "blocked"
        self.assertEqual(self.machines._held_why("t3"), "it's asking the person something; it goes once they've answered or declined it")
        self.k["status"]["state"] = "working"
        self.assertEqual(self.machines._held_why("t3"), "it's in the middle of a turn; it goes once that ends")
        self.screen = self.RULE + "❯ hello there\n" + self.RULE
        self.assertEqual(self.machines._held_why("t3"), "the person is writing to it; it goes once they've sent or cleared that")
        import argparse
        import io
        from contextlib import redirect_stdout
        ok = subprocess.CompletedProcess([], 0, "{}", "")
        r = {"to": "t3", "space": "shop", "can_reply": True, "held": True, "why": self.machines.HELD_WHY["asking"]}
        out = io.StringIO()
        with self.mock.patch.object(self.machines.subprocess, "run", return_value=ok), \
                self.mock.patch.object(self.machines, "tell", return_value=r), redirect_stdout(out):
            self.machines.cmd_tell(argparse.Namespace(target="t3", text="hi", json=False))
        self.assertEqual(out.getvalue().strip(), "Not delivered yet, held for t3 (shop): it's asking the person something; it goes once "
                                                 "they've answered or declined it.")

    def test_on_another_machine_it_says_it_is_asking(self):
        with self.mock.patch.object(self.machines, "typing", lambda *a, **k: "asking"), \
                self.mock.patch.object(self.machines, "guard", lambda a: None), \
                self.mock.patch.object(self.machines.time, "sleep", lambda s: None):
            with self.assertRaises(self.machines.Fail) as e:
                self.machines._deliver(["vm-b"], ["herdr-core"], "t3", "hello")
        self.assertIn("asking the person something", str(e.exception))
        self.assertNotIn("writing", str(e.exception))

    def test_held_while_it_asks_then_sent_once_answered(self):
        sent = []
        self.k["status"]["state"] = "blocked"
        self.screen = self.QUESTION
        with self.mock.patch.object(self.news, "news_send", lambda to, text, check=True: sent.append((to, text)) or True):
            self.assertEqual(self.news.send_or_hold("t3", "from another Assistant", "news"), "held")
            self.news.held_pass({})
            self.assertEqual(sent, [], "never typed into its question")
            self.k["status"]["state"] = "idle"
            self.screen = self.EMPTY
            self.news.held_pass({})
        self.assertEqual(sent, [("t3", "from another Assistant")])


class SyncRunOpensNoPullRequest(unittest.TestCase):
    """dmalis/shepherdr#738: a run of a schedule that may update Shepherdr (the fork's sync) never opens a pull request of
    its own beside its sync's: ready --summary is refused before anything is pushed or opened, naming the sync's pull
    request; any other task's ready is as before. In memory: hc, git and gh are never run."""
    setUp = BackToWork.setUp

    def args(self, **kw):
        import argparse
        return argparse.Namespace(id="SHEP-7", json=True, folder=None, summary="Synced.", details=None, pr=None,
                                  pr_body=None, pr_body_file=None, nothing=False, told=None, **kw)

    def run_ready(self, schedule, state=None):
        from shepherdr_task import sync_run
        t = {"id": 7, "title": "Upstream sync", "state": "running", "agents": [], "automation": 3, "mode": "worktree",
             "worktree": "/w", "branch": "task/upstream-sync-9"}
        self.store.data.update(tasks=[t], automations=[{"id": 3, "title": "Upstream sync", **schedule}])
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        path = os.path.join(d, "state.json")
        if state is not None:
            with open(path, "w") as f:
                json.dump(state, f)
        opened = []
        with self.mock.patch.object(self.commands, "own_core_check", lambda: None), \
                self.mock.patch.object(sync_run, "state_path", lambda: path), \
                self.mock.patch.object(self.commands, "pr_open", lambda *a, **k: opened.append(a)), \
                self.mock.patch.object(self.commands, "finalize", lambda *a, **k: opened.append(a)):
            with self.assertRaises(self.commands.Fail) as e:
                self.commands.cmd_ready(self.args())
        return str(e.exception), opened, t

    def mine(self, **kw):
        """The pipeline's run record naming this task (SHEP-7, in this store's folder)."""
        return {"key": "SHEP-7", "folder": self.store.loc["folder"], **kw}

    def test_a_sync_run_is_refused_and_named_its_syncs_pull_request(self):
        said, opened, t = self.run_ready({"may_update": True},
                                         {"phase": "tried", "run": self.mine(), "sync": {"pr": 741}})
        self.assertEqual(opened, [])
        self.assertIn("#741", said)
        self.assertIn("tools/pipeline finish", said)
        self.assertIn("--nothing", said)
        self.assertEqual(t["state"], "running")  # nothing of it changed

    def test_before_the_pull_request_is_recorded_it_names_the_sync_branch(self):
        # #738 review: the sync PR is open while its checks run, but its number is recorded only once the gates pass
        said, opened, _ = self.run_ready({}, {"phase": "tried", "run": self.mine(),
                                              "sync": {"branch": "sync/v3.2.40", "pr": None}})
        self.assertEqual(opened, [])
        self.assertIn("`sync/v3.2.40`", said)

    def test_a_run_holding_only_the_lease_is_refused(self):
        # preflight took the lease; the run record is still an earlier run's
        said, opened, _ = self.run_ready({}, {"phase": "selected", "run": {"key": "SHEP-2", "folder": "/x"},
                                              "lease": {"run": "SHEP-7", "folder": self.store.loc["folder"]}})
        self.assertEqual(opened, [])
        self.assertIn("A sync's own pull request", said)

    def test_a_schedule_that_may_update_is_not_by_that_a_sync_run(self):
        # #738 review: the permission isn't the identity; nothing in the pipeline's state names this task
        from shepherdr_task import sync_run
        t = {"id": 7, "title": "Upstream sync", "automation": 3}
        self.store.data.update(tasks=[t], automations=[{"id": 3, "title": "Upstream sync", "may_update": True}])
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        path = os.path.join(d, "state.json")
        with self.mock.patch.object(sync_run, "state_path", lambda: path):
            for state in (None, "not a state", {"run": {"key": "SHEP-2", "folder": self.store.loc["folder"]}},
                          {"run": {"key": "SHEP-7", "folder": "/another/space"}}):
                if state is not None:
                    with open(path, "w") as f:
                        json.dump(state, f)
                self.assertIsNone(sync_run.refusal(self.store, t), state)

    def test_another_task_is_not_a_sync(self):
        from shepherdr_task import sync_run
        self.store.data.update(tasks=[{"id": 7, "title": "Upstream sync"}, {"id": 8, "title": "By hand"}])
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        path = os.path.join(d, "state.json")
        with open(path, "w") as f:
            json.dump({"run": self.mine()}, f)
        with self.mock.patch.object(sync_run, "state_path", lambda: path):
            self.assertIsNone(sync_run.refusal(self.store, {"id": 8, "title": "By hand"}))


class MergedWhileWaiting(unittest.TestCase):
    """#1124: a task that said ready closes once its pull request merged, whatever its agent waits on; #1106: a closed
    pull request lets Accept close the task without merging."""
    setUp, queue_tick, pr_task, ready, merging = (BackToWork.setUp, BackToWork.queue_tick, BackToWork.pr_task,
                                                  BackToWork.ready, BackToWork.merging)

    def args(self, **kw):
        import argparse
        return argparse.Namespace(id="SHEP-7", json=True, folder=None, **kw)

    MERGED = {"state": "MERGED", "mergeCommit": {"oid": "f00"}}

    def test_merged_after_ready_closes_under_an_idle_or_asking_agent(self):
        for status in ("idle", "blocked"):
            t = self.pr_task(state="running")
            self.live = [{"address": "t1", "status": {"state": status}, "agent": "claude"}]
            got, _ = self.queue_tick(self.MERGED)
            self.assertEqual((t["state"], t.get("merged")), ("done", True), status)

    def test_merged_after_ready_waits_for_an_agent_still_working(self):
        t = self.pr_task(state="running")
        self.live = [{"address": "t1", "status": {"state": "working"}, "agent": "claude"}]
        self.queue_tick(self.MERGED)
        self.assertEqual(t["state"], "running")

    def test_a_reopened_task_stays_open(self):
        t = self.pr_task(state="running", kept_open=True)
        self.live = [{"address": "t1", "status": {"state": "working"}, "agent": "claude"}]
        self.queue_tick(self.MERGED)
        self.assertEqual(t["state"], "running")
        # dmalis/shepherdr (Needs you only when it's yours): only while its agent works (NeedsOnlyYours)
        self.live = [{"address": "t1", "status": {"state": "idle"}, "agent": "claude"}]
        self.queue_tick(self.MERGED)
        self.assertEqual(t["state"], "done")

    def test_a_closed_pull_request_shows_accept_without_merging_and_accept_closes_the_task(self):
        t = self.pr_task()
        _, report = self.queue_tick({"state": "CLOSED", "statusCheckRollup": []})
        self.assertTrue(t["pr"]["closed"])
        self.assertIn("Accept closes the task without merging", t["attention"])
        done = self.merging([{"state": "CLOSED", "statusCheckRollup": []}], [])
        self.commands.cmd_accept(self.args())
        self.assertEqual((t["state"], t.get("closed_unmerged"), t.get("merged")), ("done", True, None))
        self.assertEqual(done, [7])

    def test_only_accept_closes_it_unmerged(self):
        t = self.pr_task()
        self.merging([{"state": "CLOSED", "statusCheckRollup": []}], [])
        self.assertIn("was closed", self.commands.merge_now(self.store, t))
        self.assertEqual(t["state"], "ready")


class NeverTypedIntoAShell(unittest.TestCase):
    """SHEP-324: herdr-core lost the agents' programs and kept their terminals as plain shells; messages meant for the
    agents (another Assistant's, news, a task's) were typed into those shells as commands. Now nothing is typed into a
    terminal whose agent isn't in front: an Assistant starts again with the message, a task's agent's message is kept
    for the agent that restarts the task, and the sender is told. A fake hc (no real one runs), a throwaway held file."""

    WORKER_KEY = "dev-shop#7"

    def setUp(self):
        import shutil
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.agents as agents
        import shepherdr_task.news as news
        import shepherdr_task.revive as revive
        import shepherdr_task.machines as machines
        from cmdspace import commands
        self.agents, self.news, self.revive, self.machines, self.commands = agents, news, revive, machines, commands
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.terms = {}
        self.calls = []
        self.next_address = "t9"

        def hc_json(*args):
            return json.loads(json.dumps(self.terms.get(args[1]))) if args[:1] == ("get",) and args[1] in self.terms else None

        def run(args, **kw):
            self.calls.append(list(args))
            out = ""
            if args[:2] == ["hc", "run"]:
                out = json.dumps({"address": self.next_address}) if self.next_address else ""
            if args[:2] == ["hc", "get"]:
                out = json.dumps(self.terms.get(args[2]))
            return types.SimpleNamespace(returncode=0 if (args[:2] != ["hc", "run"] or self.next_address) else 1, stdout=out, stderr="")

        for mod, name, value in ((news, "HELD", os.path.join(self.tmp, "held.json")), (news, "hc_json", hc_json),
                                 (news, "run", run), (news, "guard", lambda a: None), (news.time, "sleep", lambda s: None),
                                 (news, "typing", lambda *a, **k: None),
                                 (news.subprocess, "run", lambda args, **kw: run(args)),
                                 (revive, "hc_json", hc_json), (revive, "run", run),
                                 (revive, "RESTARTS", os.path.join(self.tmp, "restarts.json")),
                                 (revive, "STORE", self.tmp)):
            p = mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def term(self, address, fg, labels=None, **more):
        self.terms[address] = {"address": address, "state": "live", "cwd": "/w", "labels": dict(labels or {}),
                               "foreground": fg, "status": None, **more}
        return self.terms[address]

    SHELL = {"name": "bash", "argv": ["/bin/bash"], "pid": 11}
    CLAUDE = {"name": "claude", "argv": ["claude", "--model", "opus"], "pid": 12}
    RECORD = json.dumps({"kind": "claude", "session": "s-1", "argv": ["claude", "--model", "opus"], "cwd": "/w/shop"})

    def typed(self):
        return [c for c in self.calls if c[:2] == ["hc", "send"]]

    def held(self):
        try:
            with open(self.news.HELD) as f:
                return json.load(f)
        except OSError:
            return {}

    # ---- what is in front ------------------------------------------------------------------------------------------
    def test_front(self):
        f = self.agents.front
        live = lambda fg, **k: {"state": "live", "foreground": fg, **k}
        self.assertEqual(f(live(self.SHELL)), "shell")
        self.assertEqual(f(live({"name": "zsh", "argv": ["-zsh"]})), "shell")
        self.assertEqual(f(live({"name": "bash", "argv": ["/bin/bash", "-ic", '"$@"; exec "$0" -i', "/bin/bash", "claude"]})), "agent")
        self.assertEqual(f(live({"name": "fish", "argv": ["fish", "-ic", "claude; exec fish -i"]})), "agent")
        self.assertEqual(f(live(self.CLAUDE, labels={"shepherdr.agent": "claude"})), "agent")
        self.assertEqual(f(live({"name": "node", "argv": ["node", "codex"]}, labels={"shepherdr.agent": "codex"})), "agent")
        self.assertEqual(f(live({"name": "2.1.330"}, labels={"shepherdr.agent": "claude"})), "agent")
        self.assertEqual(f(live({"name": "vim", "argv": ["vim"]}, labels={"shepherdr.agent": "claude"})), "other")
        # #1410: Nix's makeWrapper runs the real program as .<name>-wrapped
        self.assertEqual(f(live({"name": ".claude-wrapped"}, labels={"shepherdr.agent": "claude"})), "agent")
        self.assertEqual(f(live({"name": "/nix/store/x/bin/.codex-wrapped"}, labels={"shepherdr.agent": "codex"})), "agent")
        self.assertEqual(f(live({"name": ".vim-wrapped"}, labels={"shepherdr.agent": "claude"})), "other")
        self.assertEqual(f(live({"name": ".zsh-wrapped", "argv": ["zsh"]})), "shell")
        self.assertEqual(f({"state": "finished"}), "gone")
        self.assertEqual(f(None), "gone")
        self.assertEqual(f({"state": "live", "agent": "bash"}), "shell")
        self.assertEqual(f({"state": "live"}), "agent", "not told: as before")

    # ---- a task's agent ----------------------------------------------------------------------------------------------
    def test_a_task_agents_message_is_kept_never_typed_then_goes_with_its_restart(self):
        self.term("t5", self.SHELL, {"shepherdr.task": self.WORKER_KEY, "shepherdr.agent": "claude"})
        self.assertTrue(self.news.plain_send("t5", "rm -rf build; your merge failed"))
        self.assertTrue(self.news.news_send("t5", "<shepherdr-news>checks failed</shepherdr-news>"))
        self.assertEqual(self.typed(), [], "nothing typed into the shell")
        self.assertEqual([(x["task"], x["text"]) for x in self.held()["t5"]],
                         [(self.WORKER_KEY, "rm -rf build; your merge failed"), (self.WORKER_KEY, "<shepherdr-news>checks failed</shepherdr-news>")])
        # the scheduler's pass keeps it (never types it), even once the old terminal is gone
        self.news.held_pass({})
        del self.terms["t5"]
        self.news.held_pass({})
        self.assertEqual(self.typed(), [])
        self.assertEqual(len(self.held()["t5"]), 2)
        # the task restarts: its new agent's first message carries them, and they're gone from the held file
        text = self.news.take_kept(self.WORKER_KEY)
        self.assertTrue(unmarked(text.split("\n")[0]) == self.news.KEPT_INTRO)
        self.assertIn("your merge failed", text)
        self.assertIn("checks failed", text)
        self.assertEqual(self.held(), {})
        self.assertIsNone(self.news.take_kept(self.WORKER_KEY))

    def test_a_live_agent_still_gets_its_message(self):
        self.term("t5", self.CLAUDE, {"shepherdr.task": self.WORKER_KEY, "shepherdr.agent": "claude"})
        self.assertTrue(self.news.plain_send("t5", "carry on"))
        self.assertEqual(self.typed(), [["hc", "send", "t5", "carry on"]])
        self.assertEqual(self.news.send_or_hold("t5", "and this", "news"), "sent")
        self.assertEqual(self.typed()[-1], ["hc", "send", "t5", "and this"])
        self.assertEqual(self.held(), {})

    def test_send_or_hold_says_no_agent_and_types_nothing(self):
        self.term("t5", self.SHELL, {"shepherdr.task": self.WORKER_KEY})
        self.assertEqual(self.news.send_or_hold("t5", "hello"), self.news.NO_AGENT)
        self.assertEqual(self.typed(), [])
        self.assertEqual(self.held(), {}, "the caller decides")

    def test_the_persons_reply_types_nothing_into_a_shell(self):
        self.term("t5", self.SHELL, {"shepherdr.task": self.WORKER_KEY, "shepherdr.agent": "claude"})
        self.assertEqual(self.news.person_send("t5", "hello"), self.news.NO_AGENT)
        self.assertEqual(self.typed(), [])
        self.assertEqual(self.held(), {}, "the caller restarts its agent with it")

    def test_another_program_in_front_holds_it_until_the_agent_is_back(self):
        self.term("t5", {"name": "vim", "argv": ["vim"]}, {"shepherdr.agent": "claude"})
        self.assertEqual(self.news.send_or_hold("t5", "hello"), "held")
        self.news.held_pass({})
        self.assertEqual(self.typed(), [])
        self.terms["t5"]["foreground"] = self.CLAUDE
        self.terms["t5"]["status"] = {"state": "idle"}
        self.news.held_pass({})
        self.assertEqual(self.typed(), [["hc", "send", "t5", "hello"]])

    def test_a_reply_to_a_task_whose_agent_just_exited_restarts_it_with_the_reply(self):
        from unittest import mock
        started = []
        t = {"id": 7, "state": "running"}
        with mock.patch.object(self.commands, "workers", lambda s, t: [{"address": "t5"}]), \
                mock.patch.object(self.news, "send_or_hold", lambda a, m, how="send": self.news.NO_AGENT), \
                mock.patch.object(self.commands, "start_again", lambda s, t, space, *a, message=None, **k: (started.append(message), ({"address": "t9"}, True))[1]):
            got = self.commands.tell(types.SimpleNamespace(dirty=False), t, "the reply", types.SimpleNamespace(space="sp1"))
        self.assertEqual(got, ("t9", True))
        self.assertEqual(started, ["the reply"])
        self.assertEqual(self.typed(), [])

    def test_a_restart_carries_what_was_kept(self):
        from unittest import mock
        self.news.hold("t5", "news for it", "news", task=self.WORKER_KEY)
        seen = []
        s = types.SimpleNamespace(dirty=False, key=lambda t: self.WORKER_KEY)
        with mock.patch.object(self.commands, "live_agents", lambda key: []), \
                mock.patch.object(self.commands, "_start_again", lambda s, t, space, key, argv, message, parent, nudge, by=None: (seen.append(message), ({"address": "t9"}, True))[1]):
            self.commands.start_again(s, {"id": 7, "state": "running"}, "sp1", nudge="Carry on.")
        self.assertEqual(len(seen), 1)
        self.assertEqual([unmarked(x) for x in seen[0].split("\n\n")[:2]], ["Carry on.", self.news.KEPT_INTRO], "Herdr's own, marked")
        self.assertIn("news for it", seen[0])
        self.assertEqual(self.held(), {})
        # a start that fails keeps them for the next one
        self.news.hold("t5", "again", "send", task=self.WORKER_KEY)
        with mock.patch.object(self.commands, "live_agents", lambda key: []), \
                mock.patch.object(self.commands, "_start_again", mock.Mock(side_effect=self.commands.Fail("no"))):
            with self.assertRaises(self.commands.Fail):
                self.commands.start_again(s, {"id": 7, "state": "running"}, "sp1")
        self.assertIn("again", self.news.take_kept(self.WORKER_KEY))

    # ---- an Assistant ------------------------------------------------------------------------------------------------
    def assistant(self, address="t3", record=True):
        labels = {"shepherdr.role": "coordinator", "shepherdr.space": "sp1", "shepherdr.coordinator.space": "sp1", "shepherdr.agent": "claude"}
        if record:
            labels["shepherdr.resume"] = self.RECORD
        return self.term(address, self.SHELL, labels)

    def test_an_assistant_starts_again_on_its_conversation_with_the_message(self):
        self.assistant()
        self.assertTrue(self.news.news_send("t3", "<shepherdr-news>SHOP-7 is ready</shepherdr-news>"))
        self.assertEqual(self.typed(), [])
        runs = [c for c in self.calls if c[:2] == ["hc", "run"]]
        self.assertEqual(len(runs), 1)
        r = runs[0]
        self.assertEqual(r[r.index("--cwd") + 1], "/w/shop")
        self.assertIn("--keep", r, "no tab: kept in the background, as restart.sh")
        for label in ("shepherdr.role=coordinator", "shepherdr.space=sp1", "shepherdr.coordinator.space=sp1", "shepherdr.agent=claude"):
            self.assertIn(label, r)
        self.assertEqual(r[-5:], ["--model", "opus", "--resume", "s-1", "<shepherdr-news>SHOP-7 is ready</shepherdr-news>"])
        # dmalis/shepherdr#670: the resume carries its question hook's day (launch.assistant_ask_wait)
        from shepherdr_task import launch
        self.assertEqual(r[-8:-6], ["claude", "--settings"])
        hooks = json.loads(r[-6])["hooks"]
        self.assertEqual(hooks["PermissionRequest"], [{"hooks": [
            {"type": "command", "command": launch.ASK_WAIT_COMMAND, "timeout": 86400}]}])
        # dmalis/shepherdr#1143: and its prompt hook, for the news that waited
        self.assertIn(" _held-news ", hooks["UserPromptSubmit"][0]["hooks"][0]["command"])
        self.assertEqual(sorted(hooks), ["PermissionRequest", "UserPromptSubmit"])
        self.assertIn(["hc", "kill", "t3"], self.calls)
        self.assertIn(["hc", "rm", "t3"], self.calls)

    def test_an_assistant_without_a_record_starts_fresh_with_the_message_as_its_task(self):
        self.assistant(record=False)
        self.assertEqual(self.revive.restart_assistant(self.terms["t3"], "hello"), "t9")
        r = [c for c in self.calls if c[:2] == ["hc", "run"]][0]
        self.assertEqual(r[-2:], ["assistant", "hello"])

    def test_a_failed_restart_is_kept_and_not_tried_in_a_loop(self):
        self.assistant()
        self.next_address = None
        self.assertTrue(self.news.news_send("t3", "news"))
        self.assertEqual([x["text"] for x in self.held()["t3"]], ["news"])
        self.assertNotIn(["hc", "kill", "t3"], self.calls)
        self.news.held_pass({})
        self.assertEqual(len([c for c in self.calls if c[:2] == ["hc", "run"]]), 1, "tried again only after a while")
        self.assertEqual(self.typed(), [])

    def test_a_restart_is_never_started_twice(self):
        self.assistant()
        self.assertEqual(self.revive.restart_assistant(self.terms["t3"], "a"), "t9")
        self.assertIsNone(self.revive.restart_assistant(self.terms["t3"], "b"))
        self.assertEqual(len([c for c in self.calls if c[:2] == ["hc", "run"]]), 1)

    def test_a_held_message_for_an_assistant_that_exited_starts_it_again(self):
        self.term("t3", self.CLAUDE, {"shepherdr.role": "coordinator", "shepherdr.resume": self.RECORD})
        self.news.hold("t3", "first")
        self.news.hold("t3", "second")
        self.terms["t3"]["foreground"] = self.SHELL
        report = {}
        self.news.held_pass(report)
        self.assertEqual(self.typed(), [])
        self.assertEqual(report["restarted"], [{"from": "t3", "to": "t9", "messages": 2}])
        r = [c for c in self.calls if c[:2] == ["hc", "run"]][0]
        self.assertEqual(r[-1], "first\n\nsecond")
        self.assertEqual(self.held(), {})

    # ---- tell-assistant -----------------------------------------------------------------------------------------------
    def tell(self, row):
        from unittest import mock
        graph = {"core": {"name": "vm", "id": "c1"}, "assistants": []}
        with mock.patch.object(self.machines, "directory", lambda refresh=False: ({"graph": graph}, [row])), \
                mock.patch.object(self.machines, "nodes", lambda g: []), \
                mock.patch.object(self.machines, "hc_json", lambda *a: self.news.hc_json(*a)):
            return self.machines.tell("sp1", "Can you check SHOP-7?", sender="t1")

    def test_tell_assistant_to_one_that_exited_restarts_it_and_says_so(self):
        self.assistant()
        r = self.tell({"target": "t3", "route": "", "address": "t3", "space": "sp1", "space_name": "shop"})
        self.assertEqual(r["restarted"], "t9")
        self.assertEqual(self.typed(), [])
        self.assertIn("Can you check SHOP-7?", [c for c in self.calls if c[:2] == ["hc", "run"]][0][-1])

    def test_tell_assistant_says_plainly_when_it_couldnt(self):
        self.assistant()
        self.next_address = None
        with self.assertRaises(self.machines.Fail) as e:
            self.tell({"target": "t3", "route": "", "address": "t3", "space": "sp1", "space_name": "shop"})
        self.assertIn("plain shell", str(e.exception))
        self.assertIn("nothing was typed", str(e.exception))
        self.assertEqual(self.typed(), [])

    def test_tell_assistant_task_can_receive_the_reply_at_its_from_address(self):
        from unittest import mock
        assistant = {"target": "t3", "route": None, "address": "t3", "space": "sp1", "space_name": "shop"}
        same_name = {"target": "t9", "route": None, "address": "t9", "space": "sp3", "space_name": "t5"}
        graph = {"core": {"name": "vm", "id": "c1"}, "assistants": [assistant, same_name],
                 "spaces": [{"id": "sp2", "name": "ops"}]}
        self.term("t3", self.CLAUDE, {"shepherdr.role": "coordinator", "shepherdr.space": "sp1"})["status"] = "idle"
        worker = self.term("t5", self.CLAUDE, {"shepherdr.task": self.WORKER_KEY, "shepherdr.task.space": "sp2"})
        worker["status"] = "idle"
        with mock.patch.object(self.machines, "directory", return_value=({"graph": graph}, [assistant, same_name])), \
                mock.patch.object(self.machines, "hc_json", self.news.hc_json):
            sent = self.machines.tell("sp1", "Can you check this?", sender="t5")
            self.assertTrue(sent["can_reply"])
            self.assertIn('space="ops" can-reply="yes" task="dev-shop#7"', self.typed()[-1][-1])
            worker["status"] = "blocked"
            reply = self.machines.tell(sent["from"], "Yes, checked", sender="t3")
            self.assertTrue(reply["held"])
            self.assertEqual([c[2] for c in self.typed()], ["t3"])
            worker["status"] = "idle"
            self.news.held_pass({})
            self.assertEqual(self.typed()[-1][2], "t5")
            self.assertIn("Yes, checked", self.typed()[-1][-1])

    def test_tell_assistant_does_not_advertise_an_unregistered_sender(self):
        self.term("t3", self.CLAUDE, {"shepherdr.role": "coordinator"})
        result = self.tell({"target": "t3", "route": "", "address": "t3", "space": "sp1", "space_name": "shop"})
        self.assertFalse(result["can_reply"])
        self.assertIn('can-reply="no"', self.typed()[-1][-1])

    def test_tell_assistant_on_another_machine_types_nothing_into_its_shell(self):
        from unittest import mock
        self.assistant()
        with mock.patch.object(self.machines.subprocess, "run", lambda argv, **kw: self.news.run(argv[argv.index("--") + 1:])), \
                mock.patch.object(self.machines, "guard", lambda a: None), \
                mock.patch.object(self.machines, "typing", lambda *a, **k: None):
            with self.assertRaises(self.machines.Fail) as e:
                self.machines._deliver(["vm-b"], ["herdr-core"], "t3", "hello")
        self.assertIn("plain shell", str(e.exception))
        self.assertEqual(self.typed(), [])


class BackgroundWorkIsNoTurn(unittest.TestCase):
    """A Claude Code whose turn ended but whose background shell still runs says "working · 1 shell still running":
    shepherdr-task reads it at rest (base.at_rest), so its task isn't Working by that alone (own_work decides) and idle
    or done detection sees it quiet."""

    def setUp(self):
        sys.path.insert(0, BIN)
        import shepherdr_task.base as base
        self.base = base

    def test_at_rest(self):
        at_rest = self.base.at_rest
        for m in ("1 shell still running", "2 shells still running", "1 shell and 1 agent still running"):
            self.assertEqual(at_rest({"app": "claude-code", "state": "working", "msg": m}), {"app": "claude-code", "state": "done", "bg": m})
        for m in ("Running hc ls", "Waiting for 1 background agent to finish", None):
            self.assertEqual(at_rest({"state": "working", "msg": m})["state"], "working")
        self.assertEqual(at_rest({"state": "blocked", "msg": "1 shell still running"})["state"], "blocked")
        self.assertEqual(at_rest("working"), "working")

    def test_hc_json(self):
        from unittest import mock
        records = {"t1": {"address": "t1", "state": "live", "status": {"app": "claude-code", "state": "working", "msg": "1 shell still running"}},
                   "t2": {"address": "t2", "state": "live", "status": {"app": "claude-code", "state": "working", "msg": "Running npm test"}}}
        ls = {"terminals": [{"address": "t1", "agent": "claude-code", "state": "live", "status": "working"},
                            {"address": "t2", "agent": "claude-code", "state": "live", "status": "working"},
                            {"address": "t3", "agent": "codex", "state": "live", "status": "working"}]}
        asked = []

        def raw(*args):
            asked.append(args)
            return json.loads(json.dumps(ls)) if args[0] == "ls" else json.loads(json.dumps(records.get(args[1])))
        with mock.patch.object(self.base, "_hc_raw", raw):
            self.assertEqual([k["status"] for k in self.base.hc_json("ls")["terminals"]], ["done", "working", "working"])
            self.assertEqual(self.base.hc_json("get", "t1")["status"], {"app": "claude-code", "state": "done", "bg": "1 shell still running"})
            self.assertEqual(self.base.hc_json("get", "t2")["status"]["state"], "working")
        # only the working Claude Codes are read in full, never the Codex one
        self.assertNotIn(("get", "t3"), asked)


class WorkersNeverStallWait(unittest.TestCase):
    """dmalis/shepherdr#215: shepherdr-task wait-for waits again while hc wait ends on a reviewer's startup idle (idle,
    turn 0, still live), and returns hc's answer once a turn really ended, it exited, or the time ran out. A fake hc."""

    def setUp(self):
        sys.path.insert(0, BIN)
        from unittest import mock
        from shepherdr_task import helper_wait
        self.hw = helper_wait
        self.calls, self.answers, self.t = [], [], [0.0]
        self.terminal = {"state": "live", "turn": 0}

        def hc(*args):
            self.calls.append(args)
            if args[0] == "get":
                return {"address": "t9", "name": "shepherdr-assistant", "state": "live"} if args[1] == "t9" else dict(self.terminal)
            return self.answers.pop(0)
        # never-stalls 4a: its visible screen once a wait ends (helper_wait.read_screen); None, unknown
        self.screen, self.reads = None, []
        for name, value in (("hc", hc), ("read_screen", lambda t, timeout=None: (self.reads.append(t), self.screen)[1])):
            p = mock.patch.object(helper_wait, name, value)
            p.start()
            self.addCleanup(p.stop)

    def wait(self, timeout=600):
        def sleep(s):
            self.t[0] += s
        return self.hw.wait_for("sd-1-review", timeout, clock=lambda: self.t[0], sleep=sleep)

    def idle0(self):
        return {"ended": True, "status": "idle", "turn": 0, "terminal": "t2", "exit_code": None, "signal": None, "reason": "status"}

    def test_waits_through_its_startup_idle(self):
        # the repro: the first wait ends in a second at idle, turn 0; the next one at its first turn's end
        self.answers = [self.idle0(), {"ended": True, "status": "done", "turn": 1, "terminal": "t2", "exit_code": None}]
        out = self.wait()
        self.assertEqual((out["status"], out["turn"], out["startup"]), ("done", 1, 1))
        self.assertEqual([c[0] for c in self.calls], ["wait", "get", "wait"])
        self.assertEqual(self.calls[2][:4], ("wait", "sd-1-review", "--timeout", "598"))  # what is left of its time

    def test_a_turn_that_ended_an_exit_or_a_finished_terminal_returns_at_once(self):
        for res, terminal in (({"status": "idle", "turn": 3, "terminal": "t2"}, {"state": "live", "turn": 3}),
                              ({"status": "idle", "turn": 0, "terminal": "t2", "exit_code": 1}, {"state": "finished", "turn": 0}),
                              ({"status": "idle", "turn": 0, "terminal": "t2"}, {"state": "finished", "turn": 0})):
            # a block on a prompt waits on since #562 (WaitForSaysWhy); one on its own menu still returns at once
            self.calls, self.answers, self.terminal = [], [dict(res)], terminal
            out = self.wait()
            self.assertEqual(out["startup"], 0, res)
            self.assertEqual(len([c for c in self.calls if c[0] == "wait"]), 1, res)

    def message(self, status="working", sender="t9"):
        # hc wait's answer when someone types into the waiting worker (hc schema, terminal.wait: "A message to the
        # caller also ends it: ended false, reason message, from = sender"), as a throwaway core gave it
        return {"children": [], "ended": False, "exit_code": None, "from": sender, "reason": "message", "signal": None,
                "status": status, "terminal": "t2", "turn": 0}

    def test_a_message_to_the_worker_ends_the_wait_at_once_never_as_done(self):
        # dmalis/shepherdr#1144: one wait blocks for minutes, so the person's words, an answer or news must end it at
        # once. #257, #421, #278: its return once read as done, so it has a why of its own, exit 3: wait again
        self.answers = [self.message()]
        out = self.wait(540)
        self.assertEqual((out["why"], self.hw.WHY[out["why"]], self.t[0]), ("message", 3, 0))
        self.assertEqual(len([c for c in self.calls if c[0] == "wait"]), 1)
        self.assertEqual(out["messages"], [{"from": "t9", "name": "shepherdr-assistant"}])
        said = self.hw.line("sd-1-review", out, 540, 1)
        self.assertTrue(said.startswith("wait-for: message: a message for you ended the wait after 1 s: sd-1-review "
                                        "is still working. Nothing ended: read your message, then wait for it again."), said)
        self.assertIn("`hc read t9 --lines 60` shows what it sent", said)  # #833: never "your next input"
        self.assertIn("sd-1-review is still working", out["note"])
        self.assertNotIn("whole wait", out["note"])
        # while it is still at its startup idle, it says starting
        self.calls, self.answers = [], [self.message(status="idle")]
        out = self.wait(540)
        self.assertEqual(out["why"], "message")
        self.assertIn("sd-1-review is still starting", self.hw.line("sd-1-review", out, 540, 1))
        # a message on an idle status is still never done (dmalis/shepherdr#1144 review): waiting again confirms the end
        self.calls, self.answers, self.terminal = [], [{**self.message(status="idle"), "turn": 1}], {"state": "live", "turn": 1}
        out = self.wait(540)
        self.assertEqual((out["why"], self.hw.WHY[out["why"]]), ("message", 3))
        self.assertIn("only waiting again says", self.hw.line("sd-1-review", out, 540, 1))
        # no message, no note
        self.calls, self.answers = [], [{"ended": True, "status": "idle", "turn": 1, "terminal": "t2", "exit_code": None}]
        self.assertNotIn("messages", self.wait())

    def test_a_message_during_its_pause_ends_the_wait_too(self):
        # at its startup idle hc's wait on it answers at once, so the pause between is a wait on the caller itself
        def hc(*args):
            self.calls.append(args)
            if args[0] == "get":
                return {"address": args[1], "state": "live", "turn": 0}
            if args[1] == "t26":
                return {"ended": False, "reason": "message", "from": None, "status": "working", "terminal": "t26"}
            return self.idle0()
        with unittest.mock.patch.object(self.hw, "hc", hc), \
                unittest.mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t26"}):
            out = self.wait(540)
        self.assertEqual((out["why"], out["messages"], self.t[0]), ("message", [{"from": None}], 0))
        self.assertIn(("wait", "t26", "--timeout", "2"), self.calls)

    def test_a_message_that_came_in_is_shown_or_said_where_to_read_it(self):
        """#833, layer 9 (Feedback 57: b6d0009aef, 04a23bf77c, ee4c73911b): wait-for said a message 'arrives as your
        next input; read it first', and none ever came. Its words, when the store has them, are in its last line with
        their sender; a message only hc saw is said as that: wait-for can't see its words, and where to read them."""
        stored = [{"from": "assistant:sp1", "kind": "answer", "body": "Keep the old name, and say so in the PR.",
                   "payload": {"words": "Keep the old name, and say so in the PR."}, "at": 5}]
        with unittest.mock.patch.object(self.hw, "arrived", lambda name, since: list(stored)):
            self.answers = [self.message()]
            out = self.wait()
        said = self.hw.line("sd-1-review", out, 600, 30)
        self.assertIn("From assistant:sp1: “Keep the old name, and say so in the PR.”", said)
        self.assertNotIn("next input", said + out["note"])
        # review round 1: a stored row never hides a message hc named (they aren't paired), and one the store still
        # holds for the worker (not typed in yet) says so, never "arrived"
        pending = [{**stored[0], "state": "held", "body": "Hold the merge.", "payload": {"words": "Hold the merge."}}]
        with unittest.mock.patch.object(self.hw, "arrived", lambda name, since: list(pending)):
            self.calls, self.answers = [], [self.message(sender="t7")]
            out = self.wait()
        said = self.hw.line("sd-1-review", out, 600, 30)
        self.assertIn("From assistant:sp1, not typed into your terminal yet (held): “Hold the merge.”", said)
        self.assertIn("`hc read t7 --lines 60`", said)
        # only hc saw it (a plain hc send): no promise it arrives, its sender's screen named to read it
        with unittest.mock.patch.object(self.hw, "arrived", lambda name, since: []):
            self.calls, self.answers = [], [self.message()]
            out = self.wait()
        said = self.hw.line("sd-1-review", out, 600, 30)
        for text in (said, out["note"]):
            self.assertNotIn("next input", text)
            self.assertNotIn("read it first", text)
            self.assertIn("wait-for can't see its words", text)
            self.assertIn("`hc read t9 --lines 60`", text)
        # a person's own message (from null) has no screen to read: it says so
        with unittest.mock.patch.object(self.hw, "arrived", lambda name, since: []):
            self.calls, self.answers = [], [self.message(sender=None)]
            out = self.wait()
        said = self.hw.line("sd-1-review", out, 600, 30)
        self.assertIn("from the person", said)
        self.assertNotIn("hc read None", said)

    def test_one_call_blocks_up_to_its_limit(self):
        # dmalis/shepherdr#1144: nothing happens, so it is back only when its 9 minutes are up, in one hc wait
        def hc(*args):
            self.calls.append(args)
            if args[0] != "wait":
                return {"address": "t2", "state": "live", "turn": 0}
            self.t[0] += int(args[3])
            return {"ended": False, "reason": "timeout", "status": "working", "turn": 0, "terminal": "t2"}
        with unittest.mock.patch.object(self.hw, "hc", hc):
            out = self.wait(540)
        self.assertEqual((out["why"], self.t[0]), ("timeout", 540))
        self.assertEqual([c for c in self.calls if c[0] == "wait"], [("wait", "sd-1-review", "--timeout", "540")])
        self.assertIn("still working after the whole wait", out["note"])

    def test_still_at_startup_when_the_time_runs_out(self):
        self.answers = [self.idle0() for _ in range(20)]
        out = self.wait(timeout=10)
        self.assertTrue(out["still_startup"])
        self.assertEqual(out["startup"], 5)  # every 2 s for its 10 s, never past them

    def test_only_its_own_helpers_and_it_runs_without_asking(self):
        import argparse
        from shepherdr_task import launch, settings
        from shepherdr_task.base import Fail
        with self.assertRaises(Fail):
            self.hw.cmd_wait_for(argparse.Namespace(name="shepherdr-assistant", timeout=5))
        self.terminal = {"state": "live", "turn": 0, "parent": "t8"}  # another agent's reviewer
        with unittest.mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t26"}), self.assertRaises(Fail) as e:
            self.hw.cmd_wait_for(argparse.Namespace(name="other-9-review", timeout=5))
        self.assertIn("isn't yours", str(e.exception))
        self.assertIn("wait-for", launch.OWN)
        # #584: its words from wait_words (rendered: test_prompts.ReviewerLine)
        self.assertIn("wait_line('<its name>'", __import__("pathlib").Path(settings.__file__).read_text())

    def test_may_wait_is_wait_fors_own_check(self):
        # #584, review round 1: the guard names wait-for only when the caller may run it (`_may-wait`: refusal(),
        # the check wait-for itself makes)
        import argparse
        from shepherdr_task import cli
        from shepherdr_task.base import Fail
        argv = ["shepherdr-task", "_may-wait", "sd-1-review"]
        with unittest.mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t26"}):
            for terminal, code in (({"state": "live", "turn": 0, "parent": "t26"}, 0),   # its own child
                                   ({"state": "live", "turn": 0, "parent": "t8"}, 1)):   # another agent's reviewer
                self.terminal = terminal
                with self.subTest(terminal=terminal), unittest.mock.patch.object(sys, "argv", argv):
                    self.assertEqual(cli.main(), code)
                    self.assertEqual(self.hw.refusal("sd-1-review") is None, code == 0)
                    if code:   # wait-for itself refuses it the same
                        with self.assertRaises(Fail):
                            self.hw.cmd_wait_for(argparse.Namespace(name="sd-1-review", timeout=5))

    def test_any_helper_its_own_task_started_whatever_its_name_or_parent(self):
        """feedback 551e2f25ac, dmalis/shepherdr#544: wait-for refused <key>-design (not a -review/-helper name) and a
        reviewer that outlived the worker this one replaced (its parent the old worker). Both are its task's, by their
        labels; another task's reviewer, or a terminal that is no helper, is still refused."""
        import argparse
        from shepherdr_task.base import Fail
        terms = {"t26": {"address": "t26", "state": "live", "labels": {"shepherdr.task": "f#1", "shepherdr.role": "worker"}},
                 "sd-1-design": {"address": "t30", "state": "live", "parent": "t26",
                                 "labels": {"shepherdr.task": "f#1", "shepherdr.role": "helper"}},
                 "sd-1-review": {"address": "t31", "state": "live", "parent": "t20",   # its old worker, ended
                                 "labels": {"shepherdr.task": "f#1", "shepherdr.role": "reviewer"}},
                 "sd-2-review": {"address": "t32", "state": "live", "parent": "t21",
                                 "labels": {"shepherdr.task": "f#2", "shepherdr.role": "reviewer"}},
                 "sd-1-shell": {"address": "t33", "state": "live", "parent": "t20", "labels": {"shepherdr.task": "f#1"}},
                 # review round 1: a plain shell its own child, and a parentless reviewer of another task
                 "my-shell": {"address": "t34", "state": "live", "parent": "t26", "labels": {}},
                 "sd-3-review": {"address": "t35", "state": "live", "labels": {"shepherdr.task": "f#3", "shepherdr.role": "reviewer"}},
                 "sd-1-helper": {"address": "t36", "state": "live", "parent": "t26", "labels": {}}}   # its own, as before
        waited = []
        with unittest.mock.patch.object(self.hw, "hc", lambda *a: dict(terms[a[1]]) if a[0] == "get" and a[1] in terms else None), \
                unittest.mock.patch.object(self.hw, "wait_for", lambda name, timeout: waited.append(name) or {"why": "done"}), \
                unittest.mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t26"}):
            for name in ("sd-1-design", "sd-1-review", "sd-1-helper"):
                self.hw.cmd_wait_for(argparse.Namespace(name=name, timeout=5))
            for name, why in (("sd-2-review", "another task's"), ("sd-1-shell", "no reviewer or helper"),
                              ("my-shell", "no reviewer or helper"), ("sd-3-review", "another task's")):
                with self.assertRaises(Fail) as e:
                    self.hw.cmd_wait_for(argparse.Namespace(name=name, timeout=5))
                self.assertIn(why, str(e.exception), name)
            # final check: a shell with no terminal of its own has no task, so no task's reviewer is its
            with unittest.mock.patch.dict(os.environ, {"HC_TERMINAL_ID": ""}):
                for name in ("sd-2-review", "sd-1-review"):
                    with self.assertRaises(Fail) as e:
                        self.hw.cmd_wait_for(argparse.Namespace(name=name, timeout=5))
                    self.assertIn("from that task's own terminal", str(e.exception))
        self.assertEqual(waited, ["sd-1-design", "sd-1-review", "sd-1-helper"])

    def test_hc_says_what_it_relies_on(self):
        """The seam: hc wait's own help says a terminal started with no launch task ends on idle (what wait-for works
        around); a hc whose help no longer says so may have fixed it in herdr-core."""
        import shutil
        if not shutil.which("hc"):
            self.skipTest("no hc here")
        r = subprocess.run(["hc", "wait", "--help"], capture_output=True, text=True, env={**os.environ, "HC_SESSION": "wns-none"})
        self.assertIn("idle still counts as stopped", " ".join(r.stdout.split()))


class WaitForSaysWhy(unittest.TestCase):
    """dmalis/shepherdr#562: wait-for never returns in silence, nor before its reviewer's turn ends or the time is up.
    The report: a worker ran it in the background, read its output file while it still waited, found it empty and took
    that for an early return. Now it says it waits as it starts, and whenever it returns, one line saying why with an
    exit code for each (helper_wait.WHY), even when it is ended from outside. A fake hc."""

    setUp, wait, idle0 = WorkersNeverStallWait.setUp, WorkersNeverStallWait.wait, WorkersNeverStallWait.idle0

    def done(self, **more):
        return {"ended": True, "status": "idle", "turn": 1, "terminal": "t2", "exit_code": None, "reason": "status", **more}

    def test_each_reason_and_its_code(self):
        menu = "\n".join(next(s["text"] for s in json.load(open(os.path.join(ROOT, "test", "agent-menu-screens.json")))["screens"]
                              if s["menu"] == "rate-limit"))
        cases = (
            ([self.done()], None, 600, "done", 0),
            ([self.done(status="done")], None, 600, "done", 0),
            ([self.done()], menu, 600, "done", 0),  # its turn ended on its menu: its findings may be there
            ([{**self.done(), "status": "blocked", "turn": 0} for _ in range(20)], None, 10, "blocked", 6),  # a prompt
            ([{**self.done(), "status": "error"}], None, 600, "stopped", 5),
            ([{**self.done(), "status": "blocked", "turn": 0} for _ in range(20)], menu, 10, "blocked", 6),  # its menu
            ([{**self.done(), "reason": "exit", "exit_code": 1, "status": None}], None, 600, "gone", 4),
            ([{**self.done(), "reason": "exit", "signal": 9, "status": None}], None, 600, "gone", 4),
            ([self.idle0() for _ in range(20)], None, 10, "timeout", 3),
        )
        for answers, screen, timeout, why, code in cases:
            with self.subTest(answers[0], screen=bool(screen)):
                self.calls, self.answers, self.screen = [], [dict(a) for a in answers], screen
                out = self.wait(timeout)
                self.assertEqual((out["why"], self.hw.WHY[out["why"]]), (why, code))
                said = self.hw.line("sd-1-review", out, timeout, 9)
                self.assertTrue(said.startswith(f"wait-for: {why}: "), said)
                self.assertNotIn("\n", said)

    def test_a_prompt_mid_turn_waits_on_until_its_turn_ends(self):
        # review round 1: blocked on a prompt (no menu of its own) returned "stopped" at 0 s of 600; once the person
        # answers, its turn goes on, so the wait does too, and its end is the answer
        blocked = {**self.done(), "status": "blocked", "turn": 0}
        self.answers = [dict(blocked), dict(blocked), self.done()]
        out = self.wait()
        self.assertEqual((len([c for c in self.calls if c[0] == "wait"]), out["turn"], out.get("why")), (3, 1, "done"))
        # still blocked when the time is up: "blocked" (exit 6), never "stopped", with what its screen shows
        prompt = "Run the tests?\n\n> 1. Yes\n  2. No\n\n\n"
        self.calls, self.reads, self.screen = [], [], prompt
        self.answers = [dict(blocked) for _ in range(20)]
        out = self.wait(10)
        self.assertGreaterEqual(self.t[0], 10)
        self.assertEqual((out.get("why"), self.hw.WHY[out["why"]], out.get("screen")),
                         ("blocked", 6, "Run the tests?\n\n> 1. Yes\n  2. No"))
        self.assertEqual(len(self.reads), 1)
        said = self.hw.line("sd-1-review", out, 10, 10)
        self.assertTrue(said.startswith("wait-for: blocked: sd-1-review waits mid-turn on a prompt, the person's to "
                                        "answer: tell them"), said)
        self.assertIn("ending “2. No”", said)
        self.assertNotIn("stopped", said)

    def test_a_message_never_hides_a_block(self):
        # round 2: a prompt mid-turn, then hc's wait ending on a message to the worker with it still blocked: it said
        # "still working" (exit 3) and dropped the prompt; now the message and the block both come back (exit 6)
        message = WorkersNeverStallWait.message
        blocked = {**self.done(), "status": "blocked", "turn": 0}
        self.screen = "Allow this command?\n> 1. Yes\n  2. No\n"
        self.answers = [dict(blocked), message(self, status="blocked")]
        out = self.wait(10)
        self.assertEqual((out.get("why"), self.hw.WHY[out["why"]], out.get("screen")),
                         ("blocked", 6, "Allow this command?\n> 1. Yes\n  2. No"))
        self.assertTrue(out["messages"])
        said = self.hw.line("sd-1-review", out, 10, 10)
        self.assertIn("waits mid-turn on a prompt", said)
        self.assertIn("for you came in while you waited", said)

    def test_its_screen_read_keeps_to_one_deadline(self):
        # final check: one read in the loop and one more for the answer, 10 s each, made a 1 s wait 20 s long; now
        # one read, its time cut to what is left of READ_S past the wait's end
        timeouts = []
        blocked = {**self.done(), "status": "blocked", "turn": 0}

        def read(target, timeout=None):
            timeouts.append(timeout)
            self.t[0] += timeout
        with unittest.mock.patch.object(self.hw, "read_screen", read):
            self.answers = [dict(blocked) for _ in range(20)]
            self.wait(1)
            self.assertEqual(len(timeouts), 1)
            self.assertLessEqual(self.t[0], 1 + self.hw.READ_S + self.hw.PAUSE_S)
            # a turn that ends early reads with READ_S, never the whole time left
            timeouts[:] = []
            self.t, self.answers = [0.0], [self.done()]
            self.wait(600)
            self.assertEqual(timeouts, [self.hw.READ_S])

    def test_every_wait_line_fits_a_cli_command_limit(self):
        # #562: the brief's 600 s wait outran the command's time limit, was moved to the background and its empty output
        # read as an early return. Every wait-for line Shepherdr writes says one --timeout that, with its one screen
        # read, ends inside the 10 minutes a command may take, and says to give the command that limit (#1144)
        import glob
        import re
        from shepherdr_task import settings, catch_up, templates
        from shepherdr_task.wait_words import wait_line
        self.assertEqual(self.hw.WAIT_S, 540)
        self.assertLess(self.hw.WAIT_S + self.hw.READ_S, 600)
        said = set()
        texts = [open(p).read() for p in glob.glob(os.path.join(BIN, "shepherdr_task", "*.py"))
                 if not p.endswith("templates.py")]   # its old words, kept to find them in people's templates
        for text in texts + [open(os.path.join(ROOT, "templates", "worker.md")).read(), templates.WORKER_MD]:
            text = re.sub(r'"\s*\n\s*f?"', "", text)   # a line split across two string parts
            said |= set(re.findall(r"wait-for [^`]*?--timeout (\d+)", text))
        self.assertEqual(said, {str(self.hw.WAIT_S)})
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "wait-for", "--help"], capture_output=True, text=True)
        self.assertIn(f"default {self.hw.WAIT_S}", r.stdout.replace("\n", " "))
        self.assertIn("in the foreground, and again on each exit 3 until it says done", r.stdout.replace("\n", " "))
        # #584: the Settings line takes its words from wait_words (rendered: test_prompts.ReviewerLine)
        self.assertIn("wait for it with {wait_line('<its name>'", open(settings.__file__).read())
        self.assertRegex(catch_up.review_words("shepherdr-task", "main", 1, True),
                         r"`[^`]*wait-for <its name> --timeout 540` in the foreground, again on each exit 3 until it says done "
                         r"\(give that command a 10-minute time limit: Bash `timeout` 600000\)")
        self.assertIn(f"Wait for it with {wait_line('<its name>')}. ", templates.WORKER_MD)   # #584: wait_words.wait_line

    def test_an_exit_at_its_startup_is_gone_never_done(self):
        # review round 1: an idle at turn 0 and then hc get saying it finished (exit code 7) passed for a turn that
        # ended (exit 0); the newer state is the answer
        self.answers, self.terminal = [self.idle0()], {"state": "finished", "turn": 0, "exit_code": 7}
        out = self.wait()
        self.assertEqual((out.get("why"), self.hw.WHY[out["why"]], out.get("exit_code")), ("gone", 4, 7))
        self.assertIn("has ended (exit code 7)", self.hw.line("sd-1-review", out, 600, 1))

    def test_a_failed_get_at_its_startup_idle_waits_on(self):
        # an idle at turn 0 whose terminal hc couldn't show passed for a turn that ended: wait-for returned at once
        def hc(*args):
            self.calls.append(args)
            return None if args[0] == "get" else self.answers.pop(0)
        self.answers = [self.idle0(), self.done()]
        with unittest.mock.patch.object(self.hw, "hc", hc):
            out = self.wait()
        self.assertEqual((out["turn"], out["startup"], out.get("why")), (1, 1, "done"))

    def test_a_check_in_before_the_time_is_up_waits_on(self):
        # hc's own wait ending first (reason timeout, not ended) is a check-in, never wait-for's end
        check_in = {"ended": False, "reason": "timeout", "status": "working", "turn": 0, "terminal": "t2"}
        self.answers = [dict(check_in), dict(check_in), self.done()]
        out = self.wait()
        self.assertEqual((len([c for c in self.calls if c[0] == "wait"]), out.get("why")), (3, "done"))
        # hc honouring each wait's time: its check-in at the end is wait-for's timeout, after the whole time
        def hc(*args):
            self.calls.append(args)
            if args[0] == "wait":
                self.t[0] += int(args[3])
            return dict(check_in)
        self.t, self.calls = [0.0], []
        with unittest.mock.patch.object(self.hw, "hc", hc):
            out = self.wait(10)
        self.assertEqual((out["why"], out["still_working"], self.t[0]), ("timeout", True, 10))

    def test_never_back_before_the_time_is_up(self):
        # a startup idle answers at once: its pause never ends the wait early (it once returned up to its 2 s pause
        # before the time was up)
        for timeout in (3, 5, 9):
            self.t, self.calls, self.answers = [0.0], [], [self.idle0() for _ in range(20)]
            out = self.wait(timeout)
            self.assertGreaterEqual(self.t[0], timeout, timeout)
            self.assertEqual(out.get("why"), "timeout")
        # its time left goes to hc rounded up: 0.5 s left is a 1 s wait, never 0
        self.t, self.calls = [0.0], []
        self.answers = [{"ended": False, "reason": "timeout", "status": "working", "turn": 0, "terminal": "t2"}, self.done()]
        clock = iter([0.0, 0.0, 9.5, 9.5, 9.5, 9.5])  # its end, the first wait's time left, then 0.5 s left
        self.hw.wait_for("sd-1-review", 10, clock=lambda: next(clock), sleep=lambda s: None)
        self.assertEqual([c[3] for c in self.calls if c[0] == "wait"], ["10", "1"])

    def test_says_what_its_codes_mean(self):
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), "wait-for", "--help"], capture_output=True, text=True)
        for code, why in self.hw.WHY.items():
            self.assertRegex(r.stdout, rf"\n  {why}\s+{code}:")
        for code in ("129", "130", "143"):
            self.assertIn(f"  {code}", r.stdout)

    # ---- the real CLI, a fake hc ---------------------------------------------------------------

    def cli(self, answer, slow_get=False, timeout=600):
        import shutil
        tmp = self.cli_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "hc"), "w") as f:
            f.write(WAIT_HC)
        os.chmod(os.path.join(tmp, "hc"), 0o755)
        if slow_get:
            open(os.path.join(tmp, "get.slow"), "w").close()
        with open(os.path.join(tmp, "wait.json"), "w") as f:
            json.dump(answer, f)
        env = {"HOME": os.environ["HOME"], "PATH": f"{tmp}:/usr/bin:/bin", "HC_SESSION": "wfsw-t", "SHEPHERDR_SESSION": "wfsw-t",
               "SHEPHERDR_TASK_STORE": os.path.join(tmp, "store"), "SHEPHERDR_NO_MIGRATE": "1", "TMPDIR": tmp,
               # on this run's throwaway HOME, hc on the throwaway session (this fake) goes through (as Urgent's)
               "SHEPHERDR_TASK_THROWAWAY": "1", "XDG_RUNTIME_DIR": tmp}
        limit = ["--timeout", str(timeout)] if timeout else []
        return subprocess.Popen([sys.executable, os.path.join(BIN, "shepherdr-task"), "wait-for", "sd-1-review", *limit],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_every_return_says_why(self):
        for answer, why, code in ((self.done(), "done", 0),
                                  ({**self.done(), "reason": "exit", "exit_code": 2, "status": None}, "gone", 4),
                                  ({**self.done(), "status": "error"}, "stopped", 5)):
            with self.subTest(why):
                p = self.cli(answer)
                out, err = p.communicate(timeout=60)
                self.assertEqual(p.returncode, code, err)
                self.assertEqual(json.loads(out)["why"], why)
                lines = err.strip().split("\n")
                self.assertEqual(len(lines), 2, err)
                self.assertTrue(lines[0].startswith("wait-for: waiting until sd-1-review's turn ends, at most 600 s."), err)
                self.assertTrue(lines[1].startswith(f"wait-for: {why}: "), err)

    def test_a_wake_ends_the_command_well_before_its_limit(self):
        # dmalis/shepherdr#1144: hc's wait says a message came 1 s in; the command is back then, not at its 60 s
        p = self.cli({"after": 1, "ended": False, "reason": "message", "from": None, "status": "working", "turn": 0,
                      "terminal": "t2"}, timeout=60)
        start = time.monotonic()
        out, err = p.communicate(timeout=60)
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual((p.returncode, json.loads(out)["why"]), (3, "message"), err)

    def test_with_no_wake_the_command_blocks_up_to_its_limit(self):
        p = self.cli({"sleep": "asked"}, timeout=3)
        start = time.monotonic()
        out, err = p.communicate(timeout=60)
        self.assertGreaterEqual(time.monotonic() - start, 3)
        self.assertEqual((p.returncode, json.loads(out)["why"]), (3, "timeout"), err)

    def test_its_default_limit_is_9_minutes(self):
        p = self.cli({"sleep": 60}, timeout=None)
        first = p.stderr.readline()
        self.assertIn("at most 540 s.", first)
        p.terminate()
        p.communicate(timeout=30)

    def test_ended_from_outside_says_so(self):
        """The report's own shape: a caller that reads its output while it waits sees that it waits, and one that ends
        it (its time limit, Ctrl-C, a hangup) gets a line saying so and 128 + the signal, never silence."""
        import signal
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(sig.name):
                p = self.cli({"sleep": 60})
                first = p.stderr.readline()   # what a background run's output shows while it waits
                self.assertTrue(first.startswith("wait-for: waiting until sd-1-review's turn ends"), first)
                self.assertIn("This is not its answer", first)
                self.assertIsNone(p.poll())
                p.send_signal(sig)
                out, err = p.communicate(timeout=30)
                self.assertEqual(p.returncode, 128 + sig, err)
                self.assertEqual(out, "")
                self.assertIn(f"wait-for: ended from outside ({sig.name})", err)
                self.assertIn("before sd-1-review's turn ended: it may still be working, so wait for it again", err)

    def test_a_stop_during_its_lookup_says_so(self):
        # review round 1: SIGTERM while its first `hc get` (the ownership check) still ran: it died with no output
        import signal
        p = self.cli({"sleep": 60}, slow_get=True)
        log = os.path.join(self.cli_dir, "calls.log")
        for _ in range(300):   # until the fake hc's get has started
            if os.path.exists(log) and '"get"' in open(log).read():
                break
            time.sleep(0.05)
        time.sleep(0.2)
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 128 + signal.SIGTERM, err)
        self.assertEqual(out, "")
        self.assertIn("wait-for: ended from outside (SIGTERM)", err)


class WaitSaysWhatItsFirstTurnDoes(unittest.TestCase):
    """Layer 6 (#830): wait-for said "turn 0, still working" for 3 to 6 minutes about a Codex reviewer that was plainly
    running commands, so its worker read its screen by hand each time. Before a reviewer's first turn ends it now says
    what its agent word says: working since a time, on its start screen, or stopped before the turn. A fake hc."""

    setUp, wait, idle0 = WorkersNeverStallWait.setUp, WorkersNeverStallWait.wait, WorkersNeverStallWait.idle0

    AT = int(datetime.datetime(2026, 1, 5, 14, 2).timestamp() * 1000)   # "14:02", this machine's time, long ago
    LOOK = "`hc read sd-1-review`"

    def check_in(self, status="working", **more):
        return {"ended": False, "reason": "timeout", "status": status, "turn": 0, "terminal": "t2", **more}

    def reviewer(self, agent="codex", **more):
        self.terminal = {"state": "live", "turn": 0, "status": None, "created_ms": self.AT,
                         "labels": {"shepherdr.agent": agent}, **more}

    def after_the_whole_wait(self, answer, screen=None):
        self.calls, self.reads, self.t, self.screen = [], [], [0.0], screen
        self.answers = [dict(answer) for _ in range(20)]
        hc = self.hw.hc

        def timed(*args):   # hc's own check-in comes only once the wait's time has passed
            if args[0] == "wait" and answer.get("reason") == "timeout":
                self.t[0] += int(args[3])
            return hc(*args)
        with unittest.mock.patch.object(self.hw, "hc", timed):
            out = self.wait(10)
        return out, self.hw.line("sd-1-review", out, 10, 10)

    def test_working_in_its_first_turn(self):
        self.reviewer(status={"state": "working"}, status_ms=self.AT, created_ms=self.AT - 5000)
        for answer in (self.check_in(), self.idle0()):   # its last answer a check-in, or its startup idle again
            with self.subTest(answer.get("status")):
                out, said = self.after_the_whole_wait(answer, "• Ran git diff\n› ")
                self.assertEqual((out["why"], self.hw.WHY[out["why"]]), ("timeout", 3))
                self.assertEqual(said, "wait-for: timeout: the 10 s ran out and sd-1-review is working since 14:02 "
                                       "(first turn). Nothing ended: wait for it again.")
                self.assertEqual(out["note"], "sd-1-review is working since 14:02 (first turn): wait for it again.")
                self.assertEqual(len(self.reads), 1)

    def test_on_its_start_screen(self):
        codex_trust = "Do you trust the contents of this directory?\n› 1. Yes, continue\n  2. No, quit"
        self.reviewer()   # Codex's trust screen: herdr-core hears nothing of it
        out, said = self.after_the_whole_wait(self.idle0(), codex_trust)
        self.assertEqual((out["why"], self.hw.WHY[out["why"]]), ("timeout", 3))
        self.assertIn("sd-1-review is on its start screen since 14:02: Asks to trust this folder.", said)
        for words in (said, out["note"]):
            self.assertIn("Your reviewer is waiting on a startup screen; answer it in its terminal", words)
            self.assertIn("never press keys in it", words)
        # Claude Code's, reported by herdr-core as a prompt: the same words, still the person's (exit 6)
        self.reviewer("claude", status={"state": "blocked", "kind": "permission", "msg": "trust this folder"},
                      status_ms=self.AT)
        out, said = self.after_the_whole_wait(self.check_in("blocked"))
        self.assertEqual((out["why"], self.hw.WHY[out["why"]]), ("blocked", 6))
        self.assertIn("wait-for: blocked: sd-1-review is on its start screen since 14:02: Asks to trust this folder.", said)
        self.assertNotIn("mid-turn", said)
        self.assertIn("never press keys in it", said)
        # a screen nobody here knows, no status ever: still its start screen, with the screen's own question
        self.reviewer("claude")
        out, said = self.after_the_whole_wait(self.idle0(), "Allow external CLAUDE.md imports?\n 1. Yes\n 2. No")
        self.assertIn("is on its start screen since 14:02: its screen asks \"Allow external CLAUDE.md imports?\".", said)
        out, said = self.after_the_whole_wait(self.idle0(), None)
        self.assertIn("is on its start screen since 14:02: it reports no status.", said)

    def test_stopped_before_its_first_turn(self):
        self.reviewer(status={"state": "idle"}, status_ms=self.AT)
        out, said = self.after_the_whole_wait(self.idle0(), "› ")
        self.assertIn("sd-1-review has stopped before its first turn since 14:02: idle, with no turn yet. " + self.LOOK, said)
        self.assertNotIn("working", said)

    def test_one_only_just_started_is_starting(self):
        # a short wait right after its start is no reason to look at its screen
        self.reviewer(created_ms=int(time.time() * 1000))
        out, said = self.after_the_whole_wait(self.idle0(), "")
        self.assertIn("sd-1-review is starting since", said)
        self.assertIn("wait for it again", said)
        self.assertNotIn("hc read", said)

    def test_a_prompt_in_its_first_turn_and_a_later_turn_read_as_before(self):
        self.reviewer(status={"state": "blocked", "kind": "permission"}, status_ms=self.AT)
        out, said = self.after_the_whole_wait(self.check_in("blocked"), "Run the tests?\n> 1. Yes\n  2. No")
        self.assertIn("sd-1-review waits mid-turn on a prompt", said)
        self.reviewer(status={"state": "working"}, status_ms=self.AT, turn=2)
        out, said = self.after_the_whole_wait({**self.check_in(), "turn": 2})
        self.assertIn("sd-1-review is still working since 14:02 (turn 2).", said)
        self.assertNotIn("first turn", said)

    def test_a_later_turn_says_since_when_and_its_last_step(self):
        """Feedback a3272533e0: four wait-for rounds on a reviewer said only "still working", so its worker couldn't tell
        a slow reviewer from a stuck one. A later turn's timeout says since when it works and its screen's last step."""
        self.reviewer(status={"state": "working"}, status_ms=self.AT, turn=1)
        screen = ("• Ran git diff main...HEAD\n  └ 120 lines\n\n• Ran python3 -m unittest test_task_agent_state\n"
                  "  └ Ran 281 tests in 18s\n\n• Working (4m 12s • esc to interrupt)\n\n› Ask Codex to do anything\n")
        out, said = self.after_the_whole_wait({**self.check_in(), "turn": 1}, screen)
        self.assertEqual(said, "wait-for: timeout: the 10 s ran out and sd-1-review is still working since 14:02 (turn 1), "
                               "its last step \u201cRan python3 -m unittest test_task_agent_state\u201d. Nothing ended: "
                               "wait for it again.")
        self.assertEqual(out["activity"], {"since": self.AT, "step": "Ran python3 -m unittest test_task_agent_state"})
        self.assertIn("sd-1-review is still working since 14:02 (turn 1)", out["note"])
        # Claude Code's steps, and a screen with none: since when alone
        out, said = self.after_the_whole_wait({**self.check_in(), "turn": 1}, "⏺ Bash(npm test)\n  ⎿  Running…\n\n> ")
        self.assertIn("its last step \u201cBash(npm test)\u201d", said)
        out, said = self.after_the_whole_wait({**self.check_in(), "turn": 1}, "")
        self.assertIn("sd-1-review is still working since 14:02 (turn 1). Nothing ended", said)


class AgentOnItsMenu(unittest.TestCase):
    """dmalis/shepherdr never-stalls 4a: a reviewer or helper on its own menu (Codex's rate-limit model switch) is the
    person's to answer. Read only off its screen (test/agent-menu-screens.json, the service's twin reads the same);
    wait-for tells the worker so in a typed note, never to end it; the reviewer check never calls it frozen; and news
    waits while it is open, as hc send's Enter would answer it. Nothing here presses a key. A fake hc."""

    setUp, wait, idle0 = WorkersNeverStallWait.setUp, WorkersNeverStallWait.wait, WorkersNeverStallWait.idle0

    def screens(self):
        with open(os.path.join(ROOT, "test", "agent-menu-screens.json")) as f:
            return json.load(f)["screens"]

    def menu_text(self):
        return "\n".join(self.screens()[0]["text"])

    def no_menu_text(self):
        """findings that quote the menu: no menu"""
        return "\n".join(next(s["text"] for s in self.screens() if s["menu"] is None))

    def test_the_shared_screens(self):
        from shepherdr_task.agent_menu import menu_of
        for s in self.screens():
            self.assertEqual((menu_of("\n".join(s["text"])) or {}).get("id"), s["menu"], s["why"])
            if s.get("reset"):  # layer 6c: when its limit resets, its heading wrapped or not
                self.assertEqual(menu_of("\n".join(s["text"]))["reset"], s["reset"], s["why"])
        self.assertIsNone(menu_of(None))
        self.assertEqual(menu_of(self.menu_text()), {"id": "rate-limit", "cli": "Codex", "what": "its rate-limit menu"})

    def test_its_turn_ended_on_the_menu(self):
        done = {"ended": True, "status": "idle", "turn": 1, "terminal": "t2", "exit_code": None, "reason": "status"}
        self.answers, self.screen = [dict(done)], self.menu_text()
        out = self.wait()
        self.assertEqual(out["menu"], "rate-limit")
        self.assertEqual(self.reads, ["t2"], "the terminal the wait answered for, once")
        note = out["note"]
        self.assertTrue(note.startswith("Herdr: sd-1-review waits on Codex's own rate-limit menu."), note)
        for words in ("the person's to answer", "don't press keys in it", "don't send it messages", "don't end it with `hc kill`",
                      "overrides your brief", "hc read sd-1-review --lines 400", "it is no review round: don't record it"):
            self.assertIn(words, note)
        # only waits, gets and the one read: no key, send or kill
        self.assertEqual({c[0] for c in self.calls}, {"wait"})

    def test_it_stopped_mid_turn_on_the_menu(self):
        # #562 final check: the menu goes on once the person answers it (Needs you shows it), so the wait goes on
        # too and reads the turn that then ends; one screen read, as it returns
        blocked = {"ended": True, "status": "blocked", "turn": 0, "terminal": "t2", "exit_code": None}
        done = {"ended": True, "status": "idle", "turn": 1, "terminal": "t2", "exit_code": None, "reason": "status"}
        self.answers, self.screen = [dict(blocked), dict(done)], self.menu_text()
        out = self.wait()
        self.assertEqual((out["turn"], out.get("why"), len(self.reads)), (1, "done", 1))
        # still on it when the time is up: the menu note, and a timeout (wait again)
        self.calls, self.reads, self.screen = [], [], self.menu_text()
        self.answers = [dict(blocked) for _ in range(20)]
        out = self.wait(timeout=10)
        self.assertEqual((out["menu"], out.get("why"), len(self.reads)), ("rate-limit", "blocked", 1))
        self.assertIn("It stopped before its findings", out["note"])
        self.assertIn("wait-for sd-1-review --timeout 540", out["note"])
        # a message came while it waits on it: the menu note, never "still working, wait again" alone (#1144)
        self.calls, self.reads = [], []
        self.answers = [{"ended": False, "reason": "message", "status": "working", "turn": 0, "terminal": "t2", "from": "t9"}]
        out = self.wait(timeout=10)
        self.assertEqual((out["why"], out["woken"]), ("blocked", True))
        self.assertNotIn("still working after the whole wait", out["note"])
        self.assertIn("It stopped before its findings", out["note"])

    def test_no_menu_no_note_and_an_exit_reads_nothing(self):
        done = {"ended": True, "status": "idle", "turn": 1, "terminal": "t2", "exit_code": None, "reason": "status"}
        for screen in (None, "", self.no_menu_text()):
            self.calls, self.reads, self.answers, self.screen = [], [], [dict(done)], screen
            out = self.wait()
            self.assertNotIn("menu", out)
            self.assertNotIn("note", out)
        self.calls, self.reads, self.screen = [], [], self.menu_text()
        self.answers, self.terminal = [{**done, "exit_code": 0}], {"state": "finished", "turn": 1}
        self.assertNotIn("menu", self.wait())
        self.assertEqual(self.reads, [])

    def test_a_read_that_fails_or_hangs_is_no_menu(self):
        from unittest import mock
        self.addCleanup(mock.patch.stopall)
        mock.patch.stopall()
        hw = self.hw
        for r in (subprocess.TimeoutExpired("hc", 10), OSError("gone"), hw.Fail("refused")):
            with mock.patch.object(hw, "run", side_effect=r):
                self.assertIsNone(hw.read_screen("t2"))
        with mock.patch.object(hw, "run", return_value=types.SimpleNamespace(returncode=0, stdout='{"text": "hi"}')) as run:
            self.assertEqual(hw.read_screen("t2"), "hi")
        self.assertEqual(run.call_args.args[0], ["hc", "read", "t2", "--lines", "0", "--json"])
        self.assertEqual(run.call_args.kwargs["timeout"], hw.READ_S)
        with mock.patch.object(hw, "run", return_value=types.SimpleNamespace(returncode=1, stdout="")):
            self.assertIsNone(hw.read_screen("t2"))

    def test_on_menu_for_the_guard_and_artifact_notes(self):
        """review round 1: `shepherdr-task _on-menu <t>` (the guard's hc send/keys, shepherdr-artifact's note): exit 0 and the
        menu's id while it is open there, else 1 (words about it), and 3 for a read that fails (#495's sync review:
        restart.sh's late handoff types only on a screen read clear; the guard and notes stop only on 0)."""
        import io
        from unittest import mock
        from shepherdr_task import cli
        self.addCleanup(mock.patch.stopall)
        mock.patch.stopall()
        for screen, code, said in ((self.menu_text(), 0, "rate-limit\n"), (self.no_menu_text(), 1, ""), (None, 3, "")):
            with mock.patch.object(self.hw, "read_screen", return_value=screen) as read, \
                    mock.patch.object(sys, "argv", ["shepherdr-task", "_on-menu", "t5"]), mock.patch("sys.stdout", new=io.StringIO()) as out:
                self.assertEqual(cli.main(), code)
            self.assertEqual(out.getvalue(), said)
            # layer 6c: with the history above its screen (a short pane's heading scrolls off its visible rows)
            read.assert_called_once_with("t5", history=40)

    def test_a_restart_handoff_held_on_the_menu_waits_for_the_person(self):
        """#495's sync review: restart.sh's late handoff to an agent on its own menu is held with `_hold <t> --long`:
        kept past the 6 hours other held messages get, while the menu waits on the person, and sent once, after it is
        answered."""
        import io
        import shutil
        from unittest import mock
        from shepherdr_task import cli, news
        self.addCleanup(mock.patch.stopall)
        mock.patch.stopall()
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        clock = [1_000_000]
        sent, menu = [], [True]
        k = {"state": "live", "address": "t9", "labels": {}, "foreground": {"name": "codex"}, "status": {"app": "codex"}}
        with mock.patch.object(news, "STORE", d), mock.patch.object(news, "HELD", os.path.join(d, "held.json")), \
                mock.patch.object(news, "now", lambda: clock[0]), mock.patch.object(news, "hc_json", lambda *a: k), \
                mock.patch.object(news, "typing", lambda *a: "asking" if menu[0] else None), \
                mock.patch.object(news, "codex_busy", lambda k: False), mock.patch.object(news, "asking", lambda k: False), \
                mock.patch.object(news, "plain_send", lambda a, t: sent.append((a, t)) or True):
            for argv, text in ((["_hold", "t9", "--long"], "You are taking over this tab"), (["_hold", "t9"], "a note")):
                with mock.patch.object(sys, "argv", ["shepherdr-task", *argv]), mock.patch("sys.stdin", new=io.StringIO(text)):
                    self.assertEqual(cli.main(), 0)
            clock[0] += news.NEWS_KEEP_MS + 60_000
            news.held_pass({})
            self.assertEqual(sent, [], "nothing typed while the menu is open")
            with open(news.HELD) as f:
                self.assertEqual([x["text"] for x in json.load(f)["t9"]], ["You are taking over this tab"],
                                 "the plain note is gone after 6 hours; the handoff stays")
            menu[0] = False
            news.held_pass({})
            news.held_pass({})
            self.assertEqual(sent, [("t9", "You are taking over this tab")])

    def test_the_reviewer_check_never_calls_it_frozen(self):
        from shepherdr_task import reviewers
        k = {"state": "live", "status": {"app": "codex", "state": "blocked"}, "turn": 0, "created_ms": 1}
        seen, text = {}, self.menu_text()
        for at in range(0, reviewers.FROZEN_MS * 3, 60_000):
            self.assertIsNone(reviewers.verdict(k, seen, at, text), at)
        # the same still screen without the menu is frozen, as before
        seen, plain = {}, self.no_menu_text()
        self.assertEqual([reviewers.verdict(k, seen, at, plain) for at in (0, reviewers.FROZEN_MS)][-1][0], "frozen")

    def test_news_waits_while_it_is_open(self):
        from unittest import mock
        from shepherdr_task import news
        k = {"state": "live", "status": {"app": "codex", "state": "idle"}, "labels": {}, "foreground": {"name": "codex"}}
        raw = "\x1b[2J" + "".join(f"\x1b[{i + 1};1H{line}" for i, line in enumerate(self.screens()[0]["text"]))
        with mock.patch.object(news, "screen_raw", lambda address, there=None: raw):
            self.assertEqual(news.typing("t2", k), "asking")
        prompt = "\x1b[2J\x1b[1;1H• Keeping the current model.\x1b[3;1H› \x1b[2mWrite tests\x1b[22m"
        with mock.patch.object(news, "screen_raw", lambda address, there=None: prompt):
            self.assertNotEqual(news.typing("t2", k), "asking")


    def test_a_short_pane_still_shows_the_auto_mode_screen_to_a_send(self):
        """Layer 6c, review round 1: a pane 8 or 5 rows tall whose Auto mode heading and first choice scrolled off: the
        read that decides a send (`_on-menu`, the guard's) takes the history above the screen, so it is still the menu."""
        import subprocess
        from unittest import mock
        from shepherdr_task import helper_wait
        self.addCleanup(mock.patch.stopall)
        mock.patch.stopall()   # the real read, over a fake hc
        whole = next(s["text"] for s in self.screens() if "20 columns, No selected" in s["why"])
        for rows in (8, 5):
            def run(argv, **k):
                history = int(argv[argv.index("--lines") + 1])
                return subprocess.CompletedProcess(argv, 0, json.dumps({"text": "\n".join(whole[-(rows + history):])}), "")
            with mock.patch.object(helper_wait, "run", run):
                self.assertEqual((helper_wait.menu_shown("t2") or {}).get("id"), "auto-mode", rows)
                self.assertIsNone(helper_wait.menu_of(helper_wait.read_screen("t2")), "its visible rows alone don't show it")

    def test_claude_codes_auto_mode_screen_is_its_own_menu(self):
        """dmalis/shepherdr#925: a new space's Assistant (or a worker) stops on Claude Code's Auto mode opt-in: the person's
        to answer in its terminal, so what's sent waits and nothing is typed (the shared screens, the service's twin)."""
        from unittest import mock
        from shepherdr_task import news
        from shepherdr_task.agent_menu import menu_of
        auto = [s for s in self.screens() if s["menu"] == "auto-mode"]
        self.assertGreater(len(auto), 3)
        for s in auto:
            self.assertEqual(menu_of("\n".join(s["text"])), {"id": "auto-mode", "cli": "Claude Code", "what": "its Auto mode screen"}, s["why"])
        k = {"state": "live", "status": {"app": "claude", "state": "idle"}, "labels": {}, "foreground": {"name": "claude"}}
        raw = "\x1b[2J" + "".join(f"\x1b[{i + 1};1H{line}" for i, line in enumerate(auto[0]["text"]))
        with mock.patch.object(news, "screen_raw", lambda address, there=None: raw):
            self.assertEqual(news.typing("t2", k), "asking")
        prompt = "\x1b[2J\x1b[1;1H● Auto mode is now your default.\x1b[3;1H❯ \x1b[2mWrite tests\x1b[22m"
        with mock.patch.object(news, "screen_raw", lambda address, there=None: prompt):
            self.assertNotEqual(news.typing("t2", k), "asking")


class NeedsOnlyYours(unittest.TestCase):
    """dmalis/shepherdr: Needs you only when it's yours (docs/specs/needs-only-yours.md). What the task or Shepherdr can
    settle itself never waits for the person: a run cut off at its time limit runs again, a pushed fix is told to say
    ready again, a read-only run is judged by its own commits, a merged task ends, a pull request with no checks merges
    on its own, and workers edit files without a prompt only the person can answer. BackToWork's in-memory store and
    helpers (never its tests)."""

    setUp = BackToWork.setUp
    ready, args, pr_task, merging, gh_merges, queue_tick = (BackToWork.ready, BackToWork.args, BackToWork.pr_task,
                                                            BackToWork.merging, BackToWork.gh_merges, BackToWork.queue_tick)
    early_tick, NONE_YET = BackToWork.early_tick, BackToWork.NONE_YET

    CUT = {"__typename": "CheckRun", "name": "check", "workflowName": "Check", "status": "COMPLETED",
           "conclusion": "CANCELLED", "startedAt": "1970-01-01T01:35:00Z", "completedAt": "1970-01-01T02:00:00Z",
           "detailsUrl": "https://github.com/o/r/actions/runs/77/job/1"}

    def cut_view(self, *rows):
        return {"state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": "abc", "mergeStateStatus": "BLOCKED",
                "statusCheckRollup": list(rows) or [self.CUT]}

    LIMIT = (True, '["The job running on runner r1 has exceeded the maximum execution time of 30 minutes."]', "")
    ANNOTATIONS = ("api", "repos/o/r/check-runs/1/annotations")

    def github_gh(self, answers=None):
        """github.gh (what cutoff.read() reruns with), each rerun kept in calls, each annotations read in self.asked.
        Job 1's annotations say it hit its time limit unless answers say otherwise."""
        import shepherdr_task.cutoff as cutoff
        import shepherdr_task.github as github
        calls, self.asked = [], []
        said = {self.ANNOTATIONS: self.LIMIT, **(answers or {})}

        def gh(*a, **k):
            (calls if a[0] == "run" else self.asked).append(a)
            got = said.get(a[:2], (True, "", ""))
            return got(a) if callable(got) else got
        p = self.mock.patch.object(github, "gh", gh)
        p.start()
        self.addCleanup(p.stop)
        return calls, cutoff

    def at(self, cutoff, clock):
        p = self.mock.patch.object(cutoff, "now", lambda: clock)
        p.start()
        self.addCleanup(p.stop)

    # 7e8f14546f: a queued newer run of a check is its newest, never the older one GitHub cut off
    def test_a_queued_rerun_is_the_newest_run_of_its_check(self):
        import shepherdr_task.github as github
        queued = dict(self.CUT, status="QUEUED", conclusion="", startedAt="0001-01-01T00:00:00Z", completedAt="")
        for rows in ([self.CUT, queued], [queued, self.CUT]):
            kept = github.latest_checks(rows)
            self.assertEqual([c["status"] for c in kept], ["QUEUED"])
            self.assertIsNone(github.pr_problem({"statusCheckRollup": kept}))
            self.assertTrue(github.pr_pending({"statusCheckRollup": kept}))
        # review: an older job still queued never hides a newer one's result (Actions jobs go by job id)
        older = dict(queued, detailsUrl="https://github.com/o/r/actions/runs/70/job/1")
        newer = dict(self.CUT, conclusion="FAILURE", detailsUrl="https://github.com/o/r/actions/runs/78/job/5")
        for rows in ([older, newer], [newer, older]):
            self.assertEqual(github.pr_problem({"statusCheckRollup": github.latest_checks(rows)}), "Checks failing: check.")
        rerun = dict(queued, detailsUrl="https://github.com/o/r/actions/runs/78/job/9")
        for rows in ([rerun, newer], [newer, rerun]):
            self.assertEqual([c["status"] for c in github.latest_checks(rows)], ["QUEUED"])

    # 7e8f14546f: cut off at its time limit, it runs again by itself once, and nobody is needed; cut off again, it is
    # its agent's to fix, named as cut off
    def test_a_run_cut_off_at_its_time_limit_runs_again_once_then_goes_to_its_agent(self):
        import shepherdr_task.github as github
        t = self.pr_task()
        calls, cutoff = self.github_gh()
        self.at(cutoff, 10_000_000)
        _, report = self.queue_tick(self.cut_view())
        self.assertEqual(calls, [("run", "rerun", "77", "--repo", "o/r")])
        self.assertNotIn("attention", t)
        self.assertEqual((t["pr"]["checks"], t["pr"]["wait"]), ("running", github.CHECKS_RUNNING))
        self.assertEqual(report["rerun"], [{"task": "SHEP-7", "run": "77"}])
        # GitHub still shows the old attempt a moment later: still running, never run a second time
        self.at(cutoff, 10_060_000)
        self.queue_tick(self.cut_view(), clock=10_060_000)
        self.assertEqual((len(calls), t.get("attention"), t["pr"]["checks"]), (1, None, "running"))
        # its new attempt runs, then is cut off again: its agent's (pr_news hands it on), said as cut off
        self.at(cutoff, 10_900_000)
        running = dict(self.CUT, status="IN_PROGRESS", conclusion="", startedAt="1970-01-01T02:47:00Z", completedAt="")
        self.queue_tick(self.cut_view(running), clock=10_900_000)
        self.assertEqual((len(calls), t.get("attention")), (1, None))
        again = dict(self.CUT, startedAt="1970-01-01T02:47:00Z", completedAt="1970-01-01T03:01:00Z")
        self.at(cutoff, 11_000_000)
        self.queue_tick(self.cut_view(again), clock=11_000_000)
        self.assertEqual(len(calls), 1)
        self.assertEqual(t["attention"], "Checks failing: check (cut off at its time limit).")
        # a new commit is a new head: cut off there, it runs again once more
        self.at(cutoff, 12_000_000)
        self.queue_tick(dict(self.cut_view(dict(self.CUT, completedAt="1970-01-01T03:10:00Z")), headRefOid="def"),
                        clock=12_000_000)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("attention", t)

    def test_a_cut_off_run_github_wont_rerun_goes_to_its_agent_and_its_news_says_so(self):
        import shepherdr_task.ghnews as ghnews
        t = self.pr_task()
        calls, cutoff = self.github_gh({("run", "rerun"): (False, "", "HTTP 403: Resource not accessible")})
        # refused: tried again later (a blip), a few times, then it stands
        for n, clock in enumerate((10_000_000, 10_060_000, 10_400_000, 10_800_000, 11_200_000)):
            self.at(cutoff, clock)
            v = cutoff.read(self.store, t, self.cut_view(), rerun=True)
            self.assertEqual(len(calls), (1, 1, 2, 3, 3)[n])
            self.assertEqual(self.tick.pr_problem(v), None if n < 3 else "Checks failing: check (cut off at its time limit).")
        self.assertEqual(len(self.asked), 1)  # its annotations read once
        # pr_news leaves a plain CANCELLED out (a superseded run); this one reaches its agent, with GitHub's reason
        failed = [c for c in v["statusCheckRollup"] if (c.get("conclusion") or "").upper() in ghnews.BAD - {"CANCELLED"}]
        self.assertEqual([c["name"] for c in failed], ["check"])
        self.assertEqual(cutoff.said(failed[0]), "was cut off at its time limit, and GitHub refused to run it again "
                                                 "(HTTP 403: Resource not accessible)")

    def test_github_request_limit_spends_no_try(self):
        import shepherdr_task.ghbudget as ghbudget
        t = self.pr_task()
        calls, cutoff = self.github_gh({("run", "rerun"): (False, "", ghbudget.held_err(20_000_000))})
        for clock in (10_000_000, 10_400_000, 10_800_000, 11_200_000, 11_600_000):
            self.at(cutoff, clock)
            v = cutoff.read(self.store, t, self.cut_view(), rerun=True)
        self.assertEqual(len(calls), 5)
        self.assertIsNone(self.tick.pr_problem(v))  # still to run again

    # review: only a time limit counts; a run someone cancelled stays as it was
    def test_a_run_someone_cancelled_is_never_run_again(self):
        t = self.pr_task()
        for said in ((True, '["The run was canceled by @someone."]', ""), (False, "", "HTTP 403")):
            calls, cutoff = self.github_gh({self.ANNOTATIONS: said})
            v = cutoff.read(self.store, t, self.cut_view(), rerun=True)
            self.assertEqual(calls, [])
            self.assertEqual(self.tick.pr_problem(v), "Checks failing: check.")

    # review: GitHub reruns a run only once all of it ended: a sibling job still running holds the rerun
    def test_a_cut_off_job_waits_for_its_run_to_end_before_running_again(self):
        t = self.pr_task()
        calls, cutoff = self.github_gh()
        sibling = dict(self.CUT, name="e2e", status="IN_PROGRESS", conclusion="", completedAt="",
                       detailsUrl="https://github.com/o/r/actions/runs/77/job/2")
        self.at(cutoff, 10_000_000)
        v = cutoff.read(self.store, t, self.cut_view(self.CUT, sibling), rerun=True)
        self.assertEqual(calls, [])
        self.assertIsNone(self.tick.pr_problem(v))
        self.assertTrue(self.tick.pr_pending(v))
        done = dict(sibling, status="COMPLETED", conclusion="SUCCESS", completedAt="1970-01-01T02:10:00Z")
        cutoff.read(self.store, t, self.cut_view(self.CUT, done), rerun=True)
        self.assertEqual(calls, [("run", "rerun", "77", "--repo", "o/r")])

    def test_a_merge_by_hand_never_calls_a_cut_off_run_a_failure(self):
        t = self.pr_task(auto_merge="checks")
        calls, cutoff = self.github_gh()
        self.at(cutoff, 10_000_000)
        merges, done, _ = self.gh_merges([self.cut_view()], [])
        with self.mock.patch.object(self.commands, "required_checks", lambda t: None, create=True), \
                self.mock.patch("shepherdr_task.github.required_checks", lambda t: None):
            said = self.commands.merge_now(self.store, t)
        self.assertEqual((said, merges, done, calls), (self.commands.CHECKS_RUNNING, [], [], []))
        self.assertNotIn("attention", t)

    # cccce5aec5: back at work from Ready, its fix pushed and its agent resting: told once to say ready again
    def git_worktree(self):
        d = tempfile.mkdtemp()
        g = lambda *a: subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                                      check=True, capture_output=True, text=True).stdout.strip()
        g("init", "-q")
        g("commit", "-q", "--allow-empty", "-m", "ready")
        said = g("rev-parse", "HEAD")
        g("commit", "-q", "--allow-empty", "-m", "fix the checks")
        return d, said, g("rev-parse", "HEAD")

    def test_a_pushed_fix_is_told_to_say_ready_again_once(self):
        import shepherdr_task.ready_again as ready_again
        wt, said, fix = self.git_worktree()
        t = self.pr_task()
        t["worktree"] = wt
        t.update(state="running", head=said, back={"at": 1, "why": "its agent is at work again", "auto": True})
        t["pr"]["url"] = "https://github.com/o/r/pull/593"
        self.live = [{"address": "t1", "status": {"state": "idle"}, "agent": "claude", "foreground": {"name": "claude"}}]
        sent = []
        for mod, name, value in ((ready_again, "news_send", lambda to, text: sent.append((to, text)) or True),
                                 (ready_again, "last_question", lambda t, a=None: None)):
            p = self.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        v = {"state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": fix, "mergeStateStatus": "CLEAN",
             "statusCheckRollup": [{"name": "check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        report = {}
        self.assertTrue(ready_again.nudge(self.store, t, v, report))
        self.assertEqual(sent[0][0], "t1")
        self.assertIn(f"your new commit {fix[:9]} is on it", sent[0][1])
        self.assertIn("run your ready command again", sent[0][1])
        self.assertTrue(sent[0][1].startswith('<shepherdr-github task="SHEP-7" pr="593">'))
        self.assertEqual(t["pr"]["again_told"], fix)
        # once per commit
        self.assertFalse(ready_again.nudge(self.store, t, v, {}))
        self.assertEqual(len(sent), 1)
        # not while GitHub shows another commit, nor at the commit it said ready on, nor when it asked something
        t["pr"].pop("again_told")
        self.assertFalse(ready_again.nudge(self.store, t, dict(v, headRefOid=said), {}))
        with self.mock.patch.object(ready_again, "last_question", lambda t, a=None: "Should I also fix the lint?"):
            self.assertFalse(ready_again.nudge(self.store, t, v, {}))
        # nor a task its person (not its own turn) took back to work
        t["back"] = {"at": 1, "why": "the person asked"}
        self.assertFalse(ready_again.nudge(self.store, t, v, {}))
        self.assertEqual(len(sent), 1)
        # review: its new commit failed a check before Herdr looked: told with the failure (pr_news passes a Working
        # task's news on to nobody), once
        t["back"] = {"at": 1, "why": "its agent is at work again", "auto": True}
        failing = dict(v, statusCheckRollup=[{"name": "lint", "status": "COMPLETED", "conclusion": "FAILURE",
                                              "detailsUrl": "https://example.com/lint"}])
        self.assertTrue(ready_again.nudge(self.store, t, failing, {}, "Checks failing: lint."))
        self.assertIn("failed: https://example.com/lint", sent[1][1])
        self.assertIn("push, then run your ready command again", sent[1][1])
        self.assertFalse(ready_again.nudge(self.store, t, failing, {}, "Checks failing: lint."))
        # a problem that isn't a failed check (a conflict) isn't told here
        t["pr"].pop("again_told")
        self.assertFalse(ready_again.nudge(self.store, t, v, {}, "It conflicts with the base branch."))
        self.assertEqual(len(sent), 2)

    # Stalls 2d (docs/specs/typed-asks.md, item 4): a green pull request never waits on an inferred reply wait unheard
    def test_a_green_pull_request_tells_its_quiet_worker_once(self):
        import shepherdr_task.ready_again as ready_again
        wt, said, fix = self.git_worktree()
        t = self.pr_task()
        t["worktree"] = wt
        t.update(state="running", head=said, wait={"id": "a" * 16, "gen": 1, "kind": "reply", "why": "Waits for your reply",
                                                   "mark": "reply:t1:3", "first": 1, "deadline": 2})
        t["pr"]["url"] = "https://github.com/o/r/pull/593"
        self.live = [{"address": "t1", "status": {"state": "idle"}, "agent": "claude", "foreground": {"name": "claude"}}]
        sent = []
        for mod, name, value in ((ready_again, "news_send", lambda to, text: sent.append((to, text)) or True),
                                 (ready_again, "last_question", lambda t, a=None: None)):
            p = self.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        v = {"state": "OPEN", "mergeable": "MERGEABLE", "headRefOid": fix, "mergeStateStatus": "CLEAN",
             "statusCheckRollup": [{"name": "check", "status": "COMPLETED", "conclusion": "SUCCESS"}]}
        # not while its checks run or failed, nor with a problem, nor at the commit it said ready on
        self.assertFalse(ready_again.green_nudge(self.store, t, v, {}, "running"))
        self.assertFalse(ready_again.green_nudge(self.store, t, v, {}, "failed"))
        self.assertFalse(ready_again.green_nudge(self.store, t, v, {}, "passed", "It conflicts with the base branch."))
        self.assertFalse(ready_again.green_nudge(self.store, t, dict(v, headRefOid=said), {}, "passed"))
        # nor when it asked in plain words (its Assistant answers that), nor with a typed ask of its own
        with self.mock.patch.object(ready_again, "last_question", lambda t, a=None: "Should I also fix the lint?"):
            self.assertFalse(ready_again.green_nudge(self.store, t, v, {}, "passed"))
        t["ask"] = {"id": "a" * 16, "q": "Rename it?", "at": 1}
        self.assertFalse(ready_again.green_nudge(self.store, t, v, {}, "passed"))
        t.pop("ask")
        self.assertEqual(sent, [])
        report = {}
        self.assertTrue(ready_again.green_nudge(self.store, t, v, report, "passed"))
        self.assertEqual(sent[0][0], "t1")
        self.assertTrue(sent[0][1].startswith('<shepherdr-github task="SHEP-7" pr="593">'))
        self.assertIn(f"every check passed at your commit {fix[:9]}", sent[0][1])
        self.assertIn("ask it with your shepherdr-task ask command", sent[0][1])
        self.assertEqual((t["pr"]["green_told"], report["github"][0]["green"]), (fix, fix[:9]))
        # once per commit: never merged on a guess, the next wait at the same commit is the person's at its deadline
        self.assertFalse(ready_again.green_nudge(self.store, t, v, {}, "passed"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(t["state"], "running")
        # a pull request its worker opened itself before ready (pr_seen): read while it rests, told once there too
        seen = {"number": 594, "url": "https://github.com/o/r/pull/594", "repo": "o/r"}
        t.pop("pr")
        t["pr_seen"] = seen
        views = []
        with self.mock.patch("shepherdr_task.github.pr_view", lambda task: views.append(task["pr"]["number"]) or v):
            report = {}
            self.assertTrue(ready_again.green_seen(self.store, t, report))
            self.assertEqual((views, seen["green_told"], sent[-1][1][:47]), ([594], fix, '<shepherdr-github task="SHEP-7" pr="594">GitHub'))
            self.assertFalse(ready_again.green_seen(self.store, t, {}), "read at most once a minute")
            seen["checked"] = 0
            self.assertFalse(ready_again.green_seen(self.store, t, {}), "once per commit")
            seen["checked"], t["own_work"] = 0, True
            self.assertFalse(ready_again.green_seen(self.store, t, {}))
            self.assertEqual((views, len(sent)), ([594, 594], 2), "no read while its own background work runs")

    # 594bb1f0ac, 03bf0dbdb4, ddb89fa3f7, d3a815a64c: a read-only run in the folder is judged by its own commits
    def test_a_read_only_run_in_the_folder_is_unchanged_when_only_other_merges_moved_it(self):
        def g(d, *a):
            return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                                  check=True, capture_output=True, text=True).stdout.strip()
        root = tempfile.mkdtemp()
        origin, folder, other = (os.path.join(root, n) for n in ("origin.git", "folder", "other"))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
        for d in (folder, other):
            subprocess.run(["git", "clone", "-q", origin, d], check=True, capture_output=True)
        g(folder, "commit", "-q", "--allow-empty", "-m", "start")
        g(folder, "push", "-q", "-u", "origin", "HEAD:main")
        t = {"id": 3, "title": "Watch", "state": "running", "mode": "here", "folder_start": g(folder, "rev-parse", "HEAD"),
             "folder_branch": g(folder, "rev-parse", "--abbrev-ref", "HEAD")}
        store = Store([t])
        store.loc["folder"] = folder
        import shepherdr_task.base as base
        with self.mock.patch.object(self.commands, "git", base.git), \
                self.mock.patch.object(self.commands, "work_tree", lambda s, t: (folder, None)):
            self.assertTrue(self.commands.unchanged_folder(store, t))
            # another task merged meanwhile: the folder fast-forwards to it
            g(other, "pull", "-q", "origin", "main")
            g(other, "commit", "-q", "--allow-empty", "-m", "another task's merge")
            g(other, "push", "-q", "origin", "HEAD:main")
            g(folder, "pull", "-q", "--ff-only", "origin", "main")
            self.assertNotEqual(g(folder, "rev-parse", "HEAD"), t["folder_start"])
            self.assertTrue(self.commands.unchanged_folder(store, t))
            # a file changed, or a commit of its own: it changed things
            with open(os.path.join(folder, "notes.md"), "w") as f:
                f.write("x\n")
            g(folder, "add", "notes.md")
            self.assertFalse(self.commands.unchanged_folder(store, t))
            g(folder, "commit", "-q", "-m", "its own")
            self.assertFalse(self.commands.unchanged_folder(store, t))
            # review: its own commit pushed to another branch is still its change
            g(folder, "push", "-q", "origin", "HEAD:elsewhere")
            g(folder, "fetch", "-q", "origin")
            self.assertFalse(self.commands.unchanged_folder(store, t))
            # back on what main has: unchanged again; then moved back from where it started, or onto another branch: changed
            g(folder, "reset", "-q", "--hard", "@{upstream}")
            self.assertTrue(self.commands.unchanged_folder(store, t))
            t["folder_start"] = g(folder, "rev-parse", "HEAD")
            g(folder, "reset", "-q", "--hard", "HEAD~1")
            self.assertFalse(self.commands.unchanged_folder(store, t))
            g(folder, "reset", "-q", "--hard", t["folder_start"])
            g(folder, "checkout", "-q", "-b", "other", "--track", "origin/elsewhere")  # forward, all on its upstream
            self.assertFalse(self.commands.unchanged_folder(store, t))

    # d1dc02c84e: a merged task reopened is done again once its agent rests (BackToWork pins the rest)
    def test_a_reopened_merged_task_is_done_once_its_agent_rests(self):
        t = self.pr_task()
        t.update(state="done", merged=True, started=1, reviews=[{"round": 1, "result": "pass"}])
        self.commands.cmd_state(self.args(), "reopen")
        self.live = [{"address": "t1", "status": {"state": "idle"}, "agent": "claude"}]
        # review: a draft not committed in its worktree (untracked too) keeps it open: closing would remove the folder
        wt = tempfile.mkdtemp()
        subprocess.run(["git", "-C", wt, "init", "-q"], check=True)
        with open(os.path.join(wt, "draft.md"), "w") as f:
            f.write("x\n")
        t["worktree"] = wt
        merged = {"state": "MERGED", "mergeCommit": {"oid": "f00"}, "headRefOid": "abc"}
        self.queue_tick(merged)
        self.assertEqual((t["state"], t.get("merged")), ("running", None))
        os.remove(os.path.join(wt, "draft.md"))
        _, report = self.queue_tick(merged)
        self.assertEqual((t["state"], t.get("merged"), report["done"]), ("done", True, [7]))

    # a6cd92d2d7, d67983f73d: no checks at all, GitHub saying it can merge: Merge on its own merges; #1062: so does
    # Merge when checks pass (no checks at all, none on their way, counts as passed)
    def test_no_checks_at_all_merges_on_its_own_and_when_checks_pass(self):
        import shepherdr_task.github as github
        t = self.pr_task(auto_merge="auto", ready_at=1_000_000)
        for mod in (self.tick, github):
            p = self.mock.patch.object(mod, "runs_pending", lambda repo, sha: False, create=True)
            p.start()
            self.addCleanup(p.stop)
        none = dict(self.NONE_YET, runs_none=True)  # Actions said no run is on its way (pr_view)
        fresh, merged = self.early_tick(none, 1_040_000, "yes")
        self.assertEqual((fresh, merged), (True, [7]))
        self.assertNotIn("attention", t)
        # a required check GitHub doesn't list yet still holds it
        fresh, merged = self.early_tick(dict(none, mergeStateStatus="BLOCKED"), 1_050_000, "yes")
        self.assertEqual((fresh, merged), (False, []))
        # When checks pass: none at all and none on their way counts as passed (#1062)
        t.update(auto_merge="checks", state="ready")
        fresh, merged = self.early_tick(none, 1_060_000, "yes")
        self.assertEqual((fresh, merged), (True, [7]))
        with self.mock.patch.object(github, "now", lambda: 1_040_000):
            self.assertIsNone(github.checks_missing(none, 1_000_000, "yes", now_=True))
            # an Actions run on its way at its head is still waited for
            self.assertEqual(github.checks_missing(dict(none, runs_none=None, runs_pending=True), 1_000_000, "yes", now_=True), "waiting")
            # Actions couldn't be read (no runs_none): never taken as none on the way
            self.assertEqual(github.checks_missing(self.NONE_YET, 1_000_000, "yes", now_=True), "waiting")
            # GitHub's first moment after a push: not yet
        with self.mock.patch.object(github, "now", lambda: 1_010_000):
            self.assertEqual(github.checks_missing(none, 1_000_000, "yes", now_=True), "waiting")

    def test_actions_unreadable_is_never_none_on_the_way(self):
        import shepherdr_task.github as github
        with self.mock.patch.object(github, "gh", lambda *a, **k: (False, "", "HTTP 403: Resource not accessible by integration")):
            self.assertIsNone(github.runs_pending("o/r", "abc"))
        with self.mock.patch.object(github, "gh", lambda *a, **k: (True, '["completed"]', "")):
            self.assertIs(github.runs_pending("o/r", "abc"), False)

    # e3d307e8ea: the worker's own words keep it off a prompt only the person can answer
    def test_workers_change_files_without_code_inside_a_shell_command(self):
        with open(os.path.join(ROOT, "templates", "worker.md")) as f:
            text = f.read()
        self.assertIn("Change files with your CLI's own edit tools, or a script file you write and then run by its path. "
                      "Never put code inside a shell command", text)


class MergeReplay(unittest.TestCase):
    """dmalis/shepherdr "A0: replay, prove fixed": the merge reports replayed on BackToWork's in-memory store (hc, git
    and gh never run)."""

    setUp = BackToWork.setUp
    ready, args, pr_task, merging, NONE_YET = BackToWork.ready, BackToWork.args, BackToWork.pr_task, BackToWork.merging, BackToWork.NONE_YET
    early_tick, queue_tick = BackToWork.early_tick, BackToWork.queue_tick

    def merge_by_hand(self, policy, clock, views, merges, accept=False):
        """shepherdr-task merge (or Accept) with Merge set to policy, at clock (ms), its repo's workflow running on pull
        requests; GitHub answering views and merges in turn. What it said, and the tasks it finished."""
        import shepherdr_task.github as github
        done = self.merging(views, merges)
        for mod, name, value in ((github, "now", lambda: clock), (self.commands, "merge_policy", lambda s, t: policy),
                                 (self.commands, "expected_checks", lambda s, t, sha: "yes")):
            p = self.mock.patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        try:
            (self.commands.cmd_accept if accept else self.commands.cmd_merge)(self.args())
            return None, done
        except SystemExit:
            return "refused", done

    # a6cd92d2d7 (#357): the Assistant's `shepherdr-task merge` on a pull request with no checks at all ("[skip ci]", CI
    # optional), GitHub saying CLEAN, said "Checks are still running" for 11 minutes, whatever Merge was set to
    def test_a_merge_by_hand_with_no_checks_coming_merges_at_once(self):
        none = dict(self.NONE_YET, runs_none=True)  # Actions said no run is on its way at its head
        merged = {"state": "MERGED", "mergeCommit": {"oid": "f00"}, "headRefOid": "abc"}
        for policy in ("ask", "checks"):
            for accept in (False, True):
                with self.subTest(policy=policy, accept=accept):
                    t = self.pr_task(ready_at=1_000_000)
                    said, done = self.merge_by_hand(policy, 1_000_000 + 5 * 60000, [none, merged], [(True, "", "")], accept)
                    self.assertEqual((said, done, t["state"], t.get("merged")), (None, [7], "done", True))
        # Actions still has a run on its way, or couldn't be read: it waits for it, as before
        for v in (dict(self.NONE_YET, runs_pending=True), self.NONE_YET):
            with self.subTest(v=v):
                t = self.pr_task(ready_at=1_000_000)
                said, done = self.merge_by_hand("ask", 1_000_000 + 5 * 60000, [v], [])
                self.assertEqual((said, done, t["state"]), ("refused", [], "ready"))
        # GitHub's first moment after the push: not yet
        t = self.pr_task(ready_at=1_000_000)
        said, done = self.merge_by_hand("ask", 1_010_000, [none], [])
        self.assertEqual((said, done), ("refused", []))
        # review: Accept in that first moment merges by itself once it passed, never after the 20 minutes a merge
        # nobody asked for waits under When all checks pass (test_no_checks_at_all_merges_on_its_own_...)
        t = self.pr_task(ready_at=1_000_000)
        said, done = self.merge_by_hand("checks", 1_010_000, [none], [], accept=True)
        self.assertEqual((said, done, t.get("auto_merge"), bool(t.get("merge_asked"))), (None, [], "checks", True))
        fresh, merged = self.early_tick(none, 1_060_000, "yes")
        self.assertEqual((fresh, merged), (True, [7]))

    # cec4c6a7c7 (#305): ready's merge read the repo's merge methods from REST and GitHub refused it for the limit
    # ("Couldn't read merge methods ... API rate limit exceeded (HTTP 403)"); the task went back to its agent to "fix"
    # it. The merge method goes through Herdr's own gh (ghbudget), GraphQL first: refused for the limit, it waits
    def test_merge_methods_refused_for_the_limit_wait_and_never_go_back_to_the_agent(self):
        import shepherdr_task.github as github
        import shepherdr_task.ghbatch as ghbatch
        limit = "HTTP 403: API rate limit exceeded for user ID 1. (https://docs.github.com/rest/overview/rate-limits)"
        asked = []

        def gh(*a, **k):
            asked.append(a[:2])
            return (False, "", "GraphQL: Something went wrong") if a[:2] == ("api", "graphql") else (False, "", limit)
        ghbatch._METHODS.clear()
        fine = dict(BackToWork.FINE, mergeStateStatus="CLEAN")
        t = self.pr_task()
        self.merging([fine], [])
        told = []
        with self.mock.patch.object(github, "run", lambda argv, **k: self.fail("gh ran outside github.gh")), \
                self.mock.patch.object(github, "gh", gh), \
                self.mock.patch.object(self.commands, "merge_method", github.merge_method), \
                self.mock.patch.object(self.commands, "tell", lambda *a: told.append(a) or ("t9", False)), \
                self.mock.patch.object(github.ghbudget, "refused", lambda args, err: None):
            err = self.commands.merge_now(self.store, t)
        self.assertEqual(asked, [("api", "graphql"), ("api", "repos/o/r")])
        self.assertTrue(err.startswith("GitHub's request limit: merging"), err)
        self.assertTrue(self.commands.merge_waits(err))
        self.assertEqual((t["state"], t.get("merge_failed"), t.get("attention"), told), ("ready", None, None, []))


class OlderOnAnotherMachine(unittest.TestCase):
    """dmalis/shepherdr#331: `shepherdr-task --on vm feedback --list --all` exited 2 with argparse's bare usage line: vm runs
    its own Shepherdr install, whose shepherdr-task was older, without --all. Now it says so. In process: what vm answers
    is faked (remote_run), its mark in a throwaway store."""

    def setUp(self):
        from unittest import mock
        sys.path.insert(0, BIN)
        import shepherdr_task.cli as cli
        import shepherdr_task.remote_old as remote_old
        self.cli, self.mock = cli, mock
        self.store = tempfile.mkdtemp()
        import shutil
        self.addCleanup(shutil.rmtree, self.store, True)
        os.makedirs(os.path.join(self.store, ".remote"))
        p = mock.patch.object(remote_old, "STORE", self.store, create=True)
        p.start()
        self.addCleanup(p.stop)

    def mark(self, what):
        with open(os.path.join(self.store, ".remote", "vm"), "w") as f:
            f.write(what)

    def argparse_says(self, *argv):
        """What this shepherdr-task's own argparse says for argv (exit 2), as an older one there would."""
        r = subprocess.run([sys.executable, os.path.join(BIN, "shepherdr-task"), *argv], capture_output=True, text=True,
                           env={**os.environ, "SHEPHERDR_TASK_STORE": self.store})
        self.assertEqual(r.returncode, 2, r.stderr)
        return r.stderr

    def on_vm(self, answer, *argv):
        import io
        from contextlib import redirect_stderr
        err = io.StringIO()
        with self.mock.patch.object(self.cli, "remote_run", lambda machine, a: answer), \
                self.mock.patch.object(sys, "argv", ["shepherdr-task", "--on", "vm", *argv]), redirect_stderr(err):
            code = self.cli.main()
        return code, err.getvalue()

    def test_a_command_its_own_older_install_doesnt_know_says_so(self):
        self.mark("source")
        # an older shepherdr-task's refusal, in argparse's own words (this one's for a flag neither knows, renamed)
        said = self.argparse_says("feedback", "--list", "--nope").replace("--nope", "--all")
        code, err = self.on_vm(subprocess.CompletedProcess([], 2, "", said), "feedback", "--list", "--all")
        self.assertEqual(code, 2)  # still argparse's usage error
        self.assertIn("vm's shepherdr-task doesn't know --all, which this machine's has", err)
        self.assertIn("Update Shepherdr on vm", err)
        self.assertNotIn("usage:", err)
        # a command it doesn't know at all, said by argparse as an invalid choice
        said = self.argparse_says("nope-cmd").replace("'nope-cmd'", "'feedback'")
        code, err = self.on_vm(subprocess.CompletedProcess([], 2, "", said), "feedback", "--list")
        self.assertIn("doesn't know feedback", err)

    def test_a_typo_or_a_machine_running_this_herdr_task_keeps_argparses_words(self):
        said = self.argparse_says("feedback", "--list", "--nope")
        self.mark("source")
        code, err = self.on_vm(subprocess.CompletedProcess([], 2, "", said), "feedback", "--list", "--nope")
        self.assertEqual((code, err), (2, said))  # this one doesn't know it either: a typo
        # review: a flag this one has only on another command (archive --all, not show) is no sign of an older one
        said = self.argparse_says("show", "1", "--all")
        code, err = self.on_vm(subprocess.CompletedProcess([], 2, "", said), "show", "1", "--all")
        self.assertEqual((code, err), (2, said))
        self.mark("0123abcd")  # this machine's own shepherdr-task copied there: its refusal is this one's too
        said = self.argparse_says("feedback", "--list", "--nope").replace("--nope", "--all")
        code, err = self.on_vm(subprocess.CompletedProcess([], 2, "", said), "feedback", "--list", "--all")
        self.assertEqual((code, err), (2, said))


class OlderHerdrTaskReadsNewLists(unittest.TestCase):
    """dmalis/shepherdr#599: a list with a revision and operation id is read and written by shepherdr-task from before
    (the pinned main, 3831ef97, when this checkout has it), which keeps both; this one counts on from them."""
    BEFORE = "3831ef97"

    def test_an_older_herdr_task_reads_and_writes_a_new_list(self):
        import harness
        import shutil
        if subprocess.run(["git", "-C", ROOT, "cat-file", "-e", f"{self.BEFORE}^{{commit}}"], capture_output=True).returncode:
            self.skipTest(f"{self.BEFORE} isn't in this checkout")
        old = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, old, True)
        archive = subprocess.run(["git", "-C", ROOT, "archive", self.BEFORE, "mods", "lib", "templates"],
                                 capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", old], input=archive, check=True)
        with harness.Throwaway(name="old") as th:
            repo = th.repo("oldnew")

            def ht(tree, *args):
                p = subprocess.run([sys.executable, os.path.join(ROOT, "test", "flow", "ht.py"), tree, *args], cwd=repo,
                                   env=th.env(), capture_output=True, text=True, timeout=120)
                self.assertEqual(p.returncode, 0, p.stderr)
                return p.stdout
            def the_list():
                [n] = [n for n in os.listdir(th.store) if n.endswith(".json") and not n.startswith(".")]
                with open(os.path.join(th.store, n)) as f:
                    return json.load(f)
            ht(ROOT, "add", "New list", "--here")
            d = the_list()
            rev, op = d["revision"], d["operation_id"]
            self.assertEqual(rev, 1)
            self.assertIn("New list", ht(old, "show", "1"))
            ht(old, "edit", "1", "--title", "Older title")
            d = the_list()
            self.assertEqual((d["tasks"][0]["title"], d["revision"], d["operation_id"]), ("Older title", rev, op))
            ht(ROOT, "edit", "1", "--title", "Newer title")
            d = the_list()
            self.assertEqual((d["tasks"][0]["title"], d["revision"]), ("Newer title", rev + 1))
            self.assertNotEqual(d["operation_id"], op)


class MachineAlert(unittest.TestCase):
    """dmalis/shepherdr#783: `shepherdr-task alert` from no agent's terminal (a systemd or cron timer) raises this
    machine's own alert in the bell instead of refusing: each title its own, on the scheduler's terminal (its label
    shepherdr.machine-alerts, beside the memory guard's shepherdr.alert); the same title again updates it, --settled
    clears it, and --task, --wait and --ask still need a terminal. The real shepherdr-task on a throwaway Shepherdr with
    the fake hc (test/harness.py)."""

    def setUp(self):
        import harness
        self.th = harness.Throwaway(name="malert")
        self.addCleanup(self.th.close)
        with open(self.th.settings) as f:
            s = json.load(f)
        s["here"] = "Build box"   # this machine's name, as Settings shows it (settings.machine_name)
        with open(self.th.settings, "w") as f:
            json.dump(s, f)
        self.th.terminal("shepherdr-automations", name="shepherdr-automations", argv=["shepherdr-task", "scheduler"])

    def timer(self, *args):
        """shepherdr-task as a timer runs it: no HC_TERMINAL_ID."""
        return self.th.ht("alert", *args)

    def labels(self):
        return self.th.terminals()["shepherdr-automations"].get("labels") or {}

    def shown(self):
        """The machine alerts the scheduler's terminal shows, by title."""
        v = self.labels().get("shepherdr.machine-alerts")
        return {a["title"]: a for a in json.loads(v)} if v else {}

    def test_no_terminal_raises_one_machine_alert(self):
        r = self.timer("Disk almost full", "--body", "91% used on /", "--json")
        self.assertEqual(r["code"], 0, r["err"] + r["out"])
        a = self.shown()["Disk almost full"]
        self.assertEqual((a["body"], a["task"], a["ops"], a["about"]), ("91% used on /", "Build box", True, True))
        self.assertEqual(json.loads(r["out"])["id"], a["id"])
        self.assertNotIn("HC_TERMINAL_ID", r["err"])
        labels = [c for c in self.th.calls() if c[:1] == ["label"]]
        self.assertEqual([x[1] for x in labels], ["shepherdr-automations"], "one alert, on the scheduler's terminal")
        self.assertNotIn("shepherdr.alert", self.labels(), "the scheduler's own alert slot is left alone")

    def test_the_same_title_updates_it_and_each_title_is_its_own(self):
        self.assertEqual(self.timer("Disk almost full", "--body", "91% used on /")["code"], 0)
        first = self.shown()["Disk almost full"]
        # another timer in between: another alert, beside it
        self.assertEqual(self.timer("Updates waiting", "--body", "3 packages")["code"], 0)
        r = self.timer("Disk almost full", "--body", "95% used on /", "--json")
        self.assertEqual(r["code"], 0, r["err"])
        self.assertTrue(json.loads(r["out"])["updated"])
        shown = self.shown()
        self.assertEqual(sorted(shown), ["Disk almost full", "Updates waiting"])
        self.assertEqual((shown["Disk almost full"]["id"], shown["Disk almost full"]["body"]), (first["id"], "95% used on /"),
                         "a second disk alert, not the same one")
        self.assertNotEqual(shown["Updates waiting"]["id"], first["id"])
        # the same words again: nothing new
        r = self.timer("Disk almost full", "--body", "95% used on /", "--json")
        self.assertEqual((r["code"], json.loads(r["out"])["same"]), (0, True), r["err"])

    def test_settled_clears_its_own_and_leaves_the_others(self):
        guard = {"id": "g1", "at": 1, "title": "Memory at 92%", "body": "…", "about": True, "task": "Build box"}
        self.th.hc("label", "shepherdr-automations", "shepherdr.alert=" + json.dumps(guard))
        for t in ("Disk almost full", "Updates waiting"):
            self.assertEqual(self.timer(t, "--body", "now")["code"], 0)
        r = self.timer("Disk almost full", "--settled", "--json")
        self.assertEqual((r["code"], json.loads(r["out"])["settled"]), (0, True), r["err"])
        self.assertEqual(sorted(self.shown()), ["Updates waiting"])
        self.assertEqual(json.loads(self.labels()["shepherdr.alert"]), guard, "the memory guard's alert stays")
        r = self.timer("Disk almost full", "--settled", "--json")
        self.assertEqual((r["code"], json.loads(r["out"])["settled"]), (0, False), r["err"])
        self.assertEqual(self.timer("Updates waiting", "--settled")["code"], 0)
        self.assertNotIn("shepherdr.machine-alerts", self.labels(), "the last one cleared: no label")

    def test_task_wait_and_ask_still_need_a_terminal(self):
        r = self.timer("Approve?", "--task", "APP-1")
        self.assertNotEqual(r["code"], 0)
        self.assertIn("Run it from an agent's own terminal (there's no HC_TERMINAL_ID here).", r["err"])
        r = self.timer("Approve?", "--wait", "w1")
        self.assertNotEqual(r["code"], 0)
        self.assertIn("Name the task it's about", r["err"])
        r = self.timer("Ship it?", "--ask")
        self.assertNotEqual(r["code"], 0)
        self.assertIn("Only a space's Assistant asks the person this way", r["err"])
        self.assertEqual(self.shown(), {}, "a refused alert set nothing")

    def test_a_machine_with_nothing_at_work_starts_its_scheduler(self):
        """A linked machine with no tasks and no app runs no scheduler: a timer's alert starts one."""
        self.th.hc("kill", "shepherdr-automations")
        r = self.timer("Disk almost full", "--body", "91% used on /")
        self.assertEqual(r["code"], 0, r["err"])
        runs = [c for c in self.th.calls() if c[:1] == ["run"] and "shepherdr-automations" in c]
        self.assertEqual(len(runs), 1, self.th.calls())
        self.assertEqual(runs[0][-1], "scheduler")
        with open(os.path.join(self.th.store, ".machine-alerts.json")) as f:
            self.assertEqual([a["title"] for a in json.load(f)], ["Disk almost full"])

    def test_a_new_scheduler_shows_them_again(self):
        self.assertEqual(self.timer("Disk almost full", "--body", "91% used on /")["code"], 0)
        self.th.hc("label", "shepherdr-automations", "shepherdr.machine-alerts=")   # a new terminal: no labels
        self.assertEqual(self.shown(), {})
        r = self.th.ht("scheduler", "--once")
        self.assertEqual(r["code"], 0, r["err"])
        self.assertEqual(sorted(self.shown()), ["Disk almost full"])

    def test_the_scheduler_records_when_its_process_began(self):
        """Its .scheduler.json names the start of its own process (what a reused pid's process doesn't have, scheduler.py
        `process_start`), beside its pid and code hash: the install health checks read it."""
        r = self.th.ht("scheduler", "--once")
        self.assertEqual(r["code"], 0, r["err"])
        with open(os.path.join(self.th.store, ".scheduler.json")) as f:
            rec = json.load(f)
        if os.path.exists("/proc/self/stat"):
            self.assertIsInstance(rec.get("started"), float, rec)
            self.assertLess(abs(rec["started"] - time.time()), 600)
        self.assertTrue(rec.get("pid") and rec.get("hash"), rec)

    def test_never_from_another_user(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mods", "tasks", "bin"))
        from unittest import mock
        from shepherdr_task import machine_alert
        from shepherdr_task.base import Fail
        with mock.patch.object(machine_alert.os, "geteuid", lambda: 0):
            with self.assertRaises(Fail) as e:
                machine_alert.own_user()
        self.assertIn("runuser -u <user> --", str(e.exception))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(machine_alert, "STORE", d), \
                mock.patch.object(machine_alert.os, "geteuid", lambda: os.getuid() + 1):
            with self.assertRaises(Fail) as e:
                machine_alert.own_user()
        self.assertIn("belongs to another user", str(e.exception))
