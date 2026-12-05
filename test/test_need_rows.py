"""Alerts as durable Needs rows (layer 7, docs/specs/layers/7-alerts-then-the-outbox.md, part 1): raise_need,
clear_need and open_needs, the same table over both adapters (the file on a scratch store, and test/memory_ports.py's
MemoryNeeds); what only the file can show (on disk when raise returns, two processes at once, a read that needs
nothing writable); and the real shepherdr-task's writers behind the `alert-rows` switch (test/harness.py)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import multiprocessing
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import durable, need_rows  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from memory_ports import MemoryNeeds  # noqa: E402


def alert(why, body="", **more):
    return {"source": "alert", "why": why, "body": body, **more}


class Table:
    """The interface's behaviour, the same for each adapter: setUp makes `self.storage`, empty."""

    def ids(self):
        return [r["id"] for r in need_rows.open_needs(self.storage)]

    def test_two_raises_are_two_rows(self):
        a = need_rows.raise_need(alert("Deploy is down", "Checks fail on main"), self.storage)
        b = need_rows.raise_need(alert("Sign-in needed", "GitHub asks for a code"), self.storage)
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(sorted(r["why"] for r in need_rows.open_needs(self.storage)), ["Deploy is down", "Sign-in needed"])

    def test_the_words_are_kept_whole(self):
        body = "Line one of why.\nLine two, " + "x" * 3000
        row = need_rows.raise_need(alert("  Deploy   is down ", body, task="SHOP-4", terminal="t7", role="worker"), self.storage)
        [got] = need_rows.open_needs(self.storage)
        self.assertEqual((got["why"], got["body"], got["task"], got["terminal"], got["role"]),
                         ("Deploy is down", body, "SHOP-4", "t7", "worker"))
        self.assertEqual((got["source"], got["count"]), ("alert", 1))
        self.assertEqual(got["id"], row["id"])
        self.assertTrue(got["since"] and got["at"])

    def test_the_same_key_raised_again_updates_its_row_and_counts(self):
        first = need_rows.raise_need({"source": "machine", "id": "memory", "why": "Memory at 92%", "body": "a"}, self.storage)
        again = need_rows.raise_need({"source": "machine", "id": "memory", "why": "Memory at 95%", "body": "b"}, self.storage)
        [row] = need_rows.open_needs(self.storage)
        self.assertEqual((row["id"], row["why"], row["body"], row["count"]), ("memory", "Memory at 95%", "b", 2))
        self.assertEqual(again["since"], first["since"], "since: when it was first raised")

    def test_clear_closes_a_row_once_and_keeps_it(self):
        a = need_rows.raise_need(alert("One"), self.storage)
        b = need_rows.raise_need(alert("Two"), self.storage)
        got = need_rows.clear_need(a["id"], "cleared", "fixed it", self.storage)
        self.assertEqual((got["outcome"]["how"], got["outcome"]["note"]), ("cleared", "fixed it"))
        self.assertEqual(self.ids(), [b["id"]])
        self.assertIsNone(need_rows.clear_need(a["id"], "cleared", storage=self.storage), "twice changes nothing")
        self.assertIsNone(need_rows.clear_need("n-never", "cleared", storage=self.storage))
        kept = [r for r in self.storage.load()["needs"] if r["id"] == a["id"]]
        self.assertEqual(len(kept), 1, "a closed row stays, with its outcome")
        # a key cleared and raised again is a new round: a new open row under the same key
        need_rows.raise_need({"source": "machine", "id": "memory", "why": "Memory at 92%"}, self.storage)
        need_rows.clear_need("memory", "moved-on", storage=self.storage)
        need_rows.raise_need({"source": "machine", "id": "memory", "why": "Memory at 93%"}, self.storage)
        self.assertEqual([r["why"] for r in need_rows.open_needs(self.storage) if r["id"] == "memory"], ["Memory at 93%"])

    def test_rows_leave_only_by_clear(self):
        """No clock, no terminal ending and no task's state closes a row (#642, #663): far later, it is still open."""
        row = need_rows.raise_need(alert("Stuck", "why", terminal="t9", task="SHOP-1"), self.storage)
        with mock.patch.object(need_rows, "now", lambda: row["at"] + 400 * 24 * 3600_000):
            need_rows.raise_need(alert("Another"), self.storage)
            self.assertIn(row["id"], self.ids())

    def test_a_new_alert_is_never_the_one_set_aside(self):
        """With every open row kept by its source's key, a new one-off passes the bound rather than being lost."""
        for i in range(need_rows.OPEN_MAX):
            need_rows.raise_need({"source": "machine", "id": f"m{i}", "why": f"Machine {i}"}, self.storage)
        new = need_rows.raise_need(alert("Deploy is down", "Checks fail"), self.storage)
        self.assertNotIn("outcome", new)
        self.assertIn(new["id"], self.ids())

    def test_refusals_change_nothing(self):
        for bad in ({"source": "rumour", "why": "x"}, {"source": "alert", "why": "  "}):
            with self.assertRaises(Fail):
                need_rows.raise_need(bad, self.storage)
        with self.assertRaises(Fail):
            need_rows.clear_need("x", "because", storage=self.storage)
        self.assertEqual(self.storage.load()["needs"], [])

    def test_a_save_that_fails_is_refused_and_keeps_nothing(self):
        need_rows.raise_need(alert("Kept"), self.storage)
        self.fail_saves()
        with self.assertRaises(durable.NotSaved):
            need_rows.raise_need(alert("Lost?"), self.storage)
        self.assertEqual([r["why"] for r in need_rows.open_needs(self.storage)], ["Kept"])

    def test_past_the_bound_the_oldest_one_off_is_set_aside_and_counted(self):
        keyed = need_rows.raise_need({"source": "machine", "id": "memory", "why": "Memory at 92%"}, self.storage)
        clock = iter(range(1000, 10_000))
        with mock.patch.object(need_rows, "now", lambda: next(clock)):
            first = need_rows.raise_need(alert("Oldest"), self.storage)
            for i in range(need_rows.OPEN_MAX - 1):   # with the keyed row: one past the bound
                need_rows.raise_need(alert(f"Alert {i}"), self.storage)
        open_ = self.ids()
        self.assertEqual(len(open_), need_rows.OPEN_MAX)
        self.assertNotIn(first["id"], open_, "the oldest one-off set aside")
        self.assertIn(keyed["id"], open_, "a row its source keeps by key never is")
        o = need_rows.overflow(self.storage)
        self.assertEqual(o["count"], 1)
        self.assertIn(str(need_rows.OPEN_MAX), o["why"])
        gone = next(r for r in self.storage.load()["needs"] if r["id"] == first["id"])
        self.assertEqual(gone["outcome"]["how"], "overflow")


    # a held command whose effect has visibly happened closes by itself (settle_held)
    def held(self, command, key="abc"):
        return need_rows.raise_need({"source": "prompt", "id": f"prompt:w1:{key}", "why": f"Run `{command}` yourself?",
                                     "body": "x", "terminal": "w1", "command": command, "session": "shepherdr"}, self.storage)

    def test_a_held_restart_raised_before_the_service_started_closes_as_answered(self):
        stop = self.held("systemctl --user stop shepherdr.service", "a")
        restart = self.held("systemctl --user restart shepherdr.service", "b")
        started = restart["since"] + 1
        closed = need_rows.settle_held(started=started, storage=self.storage)
        self.assertEqual(sorted(r["id"] for r in closed), sorted([stop["id"], restart["id"]]))
        self.assertEqual(self.ids(), [])
        for r in closed:
            self.assertEqual(r["outcome"]["how"], "answered")
            self.assertIn("Shepherdr's service started at", r["outcome"]["note"])

    def test_a_held_restart_raised_after_the_service_started_stays(self):
        row = self.held("systemctl --user restart shepherdr.service")
        self.assertEqual(need_rows.settle_held(started=row["since"] - 1, storage=self.storage), [])
        self.assertEqual(self.ids(), [row["id"]])

    def test_a_service_start_closes_no_other_held_command(self):
        rows = [self.held("git push --force origin main", "a"), self.held("systemctl --user restart other.service", "b"),
                self.held("shepherdr update", "c")]
        self.assertEqual(need_rows.settle_held(started=rows[-1]["since"] + 1, storage=self.storage), [])
        self.assertEqual(sorted(self.ids()), sorted(r["id"] for r in rows))

    def test_a_held_update_closes_once_an_install_is_written_after_it(self):
        row = self.held("shepherdr update")
        self.assertEqual(need_rows.settle_held(installed={"at": row["since"] - 1, "version": "3.2.31"}, storage=self.storage), [])
        [closed] = need_rows.settle_held(installed={"at": row["since"] + 1, "version": "3.2.31"}, storage=self.storage)
        self.assertEqual((closed["id"], closed["outcome"]["how"]), (row["id"], "answered"))
        self.assertIn("Shepherdr 3.2.31 was installed at", closed["outcome"]["note"])

    def test_an_alert_of_an_agent_is_never_closed_by_a_start(self):
        a = need_rows.raise_need(alert("systemctl --user restart shepherdr.service", command="systemctl --user restart shepherdr.service"), self.storage)
        self.assertEqual(need_rows.settle_held(started=a["since"] + 1, storage=self.storage), [])


class HeldEffect(unittest.TestCase):
    """What a held command does that Shepherdr can see happen."""

    def test_its_service_its_install_or_nothing(self):
        cases = {"systemctl --user restart shepherdr.service": "service", "systemctl --user stop shepherdr": "service",
                 "systemctl --user start shepherdr.service": "service",
                 "launchctl kickstart -k gui/501/dev.shepherdr.service": "service",
                 "shepherdr update": "install", "~/.local/bin/shepherdr install --source x": "install",
                 "./install.sh --root /x": "install",
                 "systemctl --user status shepherdr.service": None, "systemctl --user restart herdr-core.service": None,
                 "shepherdr version": None, "rm -rf build": None, "echo 'unclosed": None}
        self.assertEqual({c: need_rows.held_effect(c) for c in cases}, cases)

    def test_another_channels_unit_is_its_own(self):
        self.assertEqual(need_rows.held_effect("systemctl --user restart shepherdr-insiders.service", "shepherdr-insiders.service"), "service")
        self.assertIsNone(need_rows.held_effect("systemctl --user restart shepherdr.service", "shepherdr-insiders.service"))


class Memory(Table, unittest.TestCase):
    def setUp(self):
        self.storage = MemoryNeeds()

    def fail_saves(self):
        self.storage.fail_save = True


class Files(Table, unittest.TestCase):
    """The real adapter on a scratch store."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.storage = need_rows.NeedsFile(self.dir)

    def fail_saves(self):
        p = mock.patch.object(durable, "write_json", side_effect=OSError(28, "No space left on device"))
        p.start()
        self.addCleanup(p.stop)

    def test_a_row_is_on_disk_when_raise_returns(self):
        row = need_rows.raise_need(alert("Deploy is down", "Checks fail"), self.storage)
        with open(os.path.join(self.dir, ".need-rows.json")) as f:
            d = json.load(f)
        self.assertEqual([(r["id"], r["why"], r["body"]) for r in d["needs"]], [(row["id"], "Deploy is down", "Checks fail")])
        self.assertFalse(need_rows.FILE.endswith(".json") and not need_rows.FILE.startswith("."), "never a folder's list name")

    def test_two_processes_raising_at_once_both_survive(self):
        go = multiprocessing.get_context("fork")
        start = go.Event()
        ps = [go.Process(target=_raise_many, args=(self.dir, n, start)) for n in ("a", "b")]
        for p in ps:
            p.start()
        start.set()
        for p in ps:
            p.join(60)
            self.assertEqual(p.exitcode, 0)
        whys = sorted(r["why"] for r in need_rows.open_needs(self.storage))
        self.assertEqual(whys, sorted(f"{n} {i}" for n in ("a", "b") for i in range(20)))

    def test_a_file_that_cant_be_read_is_never_written_over(self):
        first = need_rows.raise_need(alert("Saved first"), self.storage)
        real = open

        def eio(path, *a, **k):
            if str(path).endswith(need_rows.FILE) and not a and not k.get("mode"):
                raise OSError(5, "Input/output error")
            return real(path, *a, **k)
        with mock.patch("builtins.open", eio):
            with self.assertRaises(durable.NotSaved):
                need_rows.raise_need(alert("Second"), self.storage)
        self.assertEqual([r["id"] for r in need_rows.open_needs(self.storage)], [first["id"]])
        with open(os.path.join(self.dir, need_rows.FILE), "w") as f:
            f.write("{not json")
        with self.assertRaises(durable.NotSaved):
            need_rows.raise_need(alert("Third"), self.storage)
        with open(os.path.join(self.dir, need_rows.FILE)) as f:
            self.assertEqual(f.read(), "{not json", "left as it was for a person to look at")

    def test_a_folder_that_cant_be_synced_is_not_confirmed(self):
        with mock.patch.object(durable, "confirm_dir", side_effect=OSError(5, "Input/output error")):
            with self.assertRaises(durable.NotConfirmed):
                need_rows.raise_need(alert("Written, not confirmed"), self.storage)

    def test_reads_need_nothing_writable(self):
        need_rows.raise_need(alert("Readable"), self.storage)
        os.chmod(self.dir, stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(os.chmod, self.dir, stat.S_IRWXU)
        self.assertEqual([r["why"] for r in need_rows.open_needs(self.storage)], ["Readable"])

    def test_a_missing_or_broken_file_reads_as_none(self):
        self.assertEqual(need_rows.open_needs(self.storage), [])
        with open(os.path.join(self.dir, ".need-rows.json"), "w") as f:
            f.write('{"folder": "/x", "tasks": []}')
        self.assertEqual(need_rows.open_needs(self.storage), [])


def _raise_many(folder, name, start):
    start.wait(10)
    for i in range(20):
        need_rows.raise_need(alert(f"{name} {i}"), need_rows.NeedsFile(folder))


class Switch(unittest.TestCase):
    """`alert-rows` is an opt-in plugin: off until it is in Everywhere's plugins_on, and off again in plugins_off."""

    def on(self, everywhere):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"everywhere": everywhere}, f)
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": f.name}):
            return need_rows.on()

    def test_off_until_switched_on(self):
        self.assertFalse(self.on({}))
        self.assertFalse(self.on({"plugins_on": ["files"]}))
        self.assertTrue(self.on({"plugins_on": ["alert-rows"]}))
        self.assertFalse(self.on({"plugins_on": ["alert-rows"], "plugins_off": ["alert-rows"]}))


class Writers(unittest.TestCase):
    """The real shepherdr-task's alert on a throwaway Shepherdr (test/harness.py): with the switch on, each alert is a
    row on this machine and no label; off, the label as before. A switch moves the writer, never adds one."""

    def setUp(self):
        import harness
        self.th = harness.Throwaway(name="nrows")
        self.addCleanup(self.th.close)
        self.th.terminal("shepherdr-automations", name="shepherdr-automations", argv=["shepherdr-task", "scheduler"])
        self.th.terminal("w1", name="worker", labels={"shepherdr.role": "worker"})
        self.storage = need_rows.NeedsFile(self.th.store)

    def switch(self, on):
        with open(self.th.settings) as f:
            s = json.load(f)
        s.setdefault("everywhere", {})["plugins_on"] = ["alert-rows"] if on else []
        with open(self.th.settings, "w") as f:
            json.dump(s, f)

    def labels(self, address):
        return self.th.terminals()[address].get("labels") or {}

    def test_on_an_agents_alert_is_a_row_and_no_label(self):
        self.switch(True)
        r = self.th.ht("alert", "Deploy is down", "--body", "Checks fail on main", "--json", terminal="w1")
        self.assertEqual(r["code"], 0, r["err"] + r["out"])
        [row] = need_rows.open_needs(self.storage)
        self.assertEqual((row["source"], row["why"], row["body"], row["terminal"], row["role"]),
                         ("alert", "Deploy is down", "Checks fail on main", "w1", "worker"))
        self.assertEqual(json.loads(r["out"])["id"], row["id"])
        self.assertNotIn("shepherdr.alert", self.labels("w1"))

    def test_on_two_alerts_from_one_agent_are_two_rows(self):
        self.switch(True)
        for t in ("First", "Second"):
            self.assertEqual(self.th.ht("alert", t, "--body", "now", terminal="w1")["code"], 0)
        self.assertEqual(sorted(r["why"] for r in need_rows.open_needs(self.storage)), ["First", "Second"])

    def test_on_an_alert_from_no_terminal_is_a_row(self):
        self.switch(True)
        r = self.th.ht("alert", "Disk almost full", "--body", "91% used on /", "--json")
        self.assertEqual(r["code"], 0, r["err"] + r["out"])
        [row] = need_rows.open_needs(self.storage)
        self.assertEqual((row["source"], row["why"], row["body"], row.get("ops")), ("machine", "Disk almost full", "91% used on /", True))
        self.assertNotIn("shepherdr.machine-alerts", self.labels("shepherdr-automations"))
        # the same title again: that row, its new words
        self.assertEqual(self.th.ht("alert", "Disk almost full", "--body", "95% used on /")["code"], 0)
        [again] = need_rows.open_needs(self.storage)
        self.assertEqual((again["id"], again["body"], again["count"]), (row["id"], "95% used on /", 2))
        # --settled clears it
        r = self.th.ht("alert", "Disk almost full", "--settled", "--json")
        self.assertEqual((r["code"], json.loads(r["out"])["settled"]), (0, True), r["err"])
        self.assertEqual(need_rows.open_needs(self.storage), [])

    def test_clear_closes_an_agents_row(self):
        self.switch(True)
        r = self.th.ht("alert", "Deploy is down", "--body", "x", "--json", terminal="w1")
        rid = json.loads(r["out"])["id"]
        r = self.th.ht("alert", "--clear", rid, "--json", terminal="w1")
        self.assertEqual((r["code"], json.loads(r["out"])["cleared"]), (0, True), r["err"] + r["out"])
        self.assertEqual(need_rows.open_needs(self.storage), [])
        r = self.th.ht("alert", "--clear", rid, "--json", terminal="w1")
        self.assertEqual((r["code"], json.loads(r["out"])["cleared"]), (0, False), r["err"])

    def test_a_held_commands_need_is_cleared_only_by_the_developer(self):
        """Layer 11b: a prompt row (a command the guard held for the developer) is theirs alone to settle (may_settle):
        an agent's clear is refused with who may, whatever the switch; the developer's Leave it clears it."""
        row = need_rows.raise_need({"source": "prompt", "id": "prompt:w1:abc", "why": "Run `hc server restart` yourself?",
                                    "body": "x", "terminal": "w1", "command": "hc server restart"}, self.storage)
        r = self.th.ht("alert", "--clear", row["id"], "--json", terminal="w1")
        self.assertNotEqual(r["code"], 0, r["out"])
        self.assertIn("Only the developer may settle this", r["err"] + r["out"])
        self.assertEqual([x["id"] for x in need_rows.open_needs(self.storage)], [row["id"]])
        r = self.th.ht("alert", "--clear", row["id"], "--json")
        self.assertEqual((r["code"], json.loads(r["out"])["cleared"]), (0, True), r["err"] + r["out"])
        self.assertEqual(need_rows.open_needs(self.storage), [])

    def test_an_agents_clear_of_a_held_command_is_refused_before_it_goes_elsewhere(self):
        """Review round 1: there no terminal can be read, so it would count as the developer's: refused here."""
        row = need_rows.raise_need({"source": "prompt", "id": "prompt:w1:abc", "why": "Run `hc server restart` yourself?",
                                    "body": "x", "terminal": "w1", "command": "hc server restart"}, self.storage)
        for lead in (["--on", "vmb"], ["--detach"]):
            r = self.th.ht(*lead, "alert", "--clear", "vmb/" + row["id"], "--json", terminal="w1")
            self.assertNotEqual(r["code"], 0, r["out"])
            self.assertIn("Only the developer may settle this", r["err"] + r["out"])
            self.assertIn("Nothing was sent", r["err"] + r["out"])
        self.assertEqual([x["id"] for x in need_rows.open_needs(self.storage)], [row["id"]])

    def test_i_ran_it_closes_a_held_command_as_answered_and_an_agent_still_cant(self):
        """Its card's I ran it (alert --clear --ran from the developer's side) closes it as answered; an agent's is
        refused like any clear of a held command."""
        row = need_rows.raise_need({"source": "prompt", "id": "prompt:w1:abc", "why": "Run `rm -rf build` yourself?",
                                    "body": "x", "terminal": "w1", "command": "rm -rf build"}, self.storage)
        r = self.th.ht("alert", "--clear", row["id"], "--ran", "--json", terminal="w1")
        self.assertNotEqual(r["code"], 0, r["out"])
        self.assertIn("Only the developer may settle this", r["err"] + r["out"])
        self.assertEqual([x["id"] for x in need_rows.open_needs(self.storage)], [row["id"]])
        r = self.th.ht("alert", "--clear", row["id"], "--ran", "--json")
        self.assertEqual((r["code"], json.loads(r["out"])["cleared"]), (0, True), r["err"] + r["out"])
        self.assertEqual(need_rows.open_needs(self.storage), [])
        [closed] = [x for x in self.storage.load()["needs"] if x["id"] == row["id"]]
        self.assertEqual(closed["outcome"]["how"], "answered")
        self.assertEqual(closed["outcome"]["note"], "You ran it yourself.")

    def test_the_services_start_closes_a_held_restart_and_an_agent_cant_ask_it(self):
        """`_held-done --started`, as the service runs it when it starts: a held restart raised before closes; from an
        agent's terminal it is refused and closes nothing."""
        before = need_rows.raise_need({"source": "prompt", "id": "prompt:w1:a", "why": "Run `systemctl --user restart "
                                       "shepherdr.service` yourself?", "body": "x", "terminal": "w1",
                                       "command": "systemctl --user restart shepherdr.service"}, self.storage)
        started = before["since"] + 1
        r = self.th.ht("_held-done", "--started", str(started), terminal="w1")
        self.assertNotEqual(r["code"], 0, r["out"])
        self.assertEqual([x["id"] for x in need_rows.open_needs(self.storage)], [before["id"]])
        after = need_rows.raise_need({"source": "prompt", "id": "prompt:w1:b", "why": "Run `systemctl --user stop "
                                      "shepherdr.service` yourself?", "body": "x", "terminal": "w1",
                                      "command": "systemctl --user stop shepherdr.service"}, self.storage)
        self.assertGreater(after["since"], started, "raised after the start (the agent's try took far longer than 1 ms)")
        r = self.th.ht("_held-done", "--started", str(started))
        self.assertEqual((r["code"], json.loads(r["out"])["ids"]), (0, [before["id"]]), r["err"])
        self.assertEqual([x["id"] for x in need_rows.open_needs(self.storage)], [after["id"]], "raised after the start: stays")

    def test_off_the_label_as_before_and_no_row(self):
        self.switch(False)
        r = self.th.ht("alert", "Deploy is down", "--body", "Checks fail", terminal="w1")
        self.assertEqual(r["code"], 0, r["err"])
        self.assertEqual(json.loads(self.labels("w1")["shepherdr.alert"])["title"], "Deploy is down")
        self.assertFalse(os.path.exists(os.path.join(self.th.store, ".need-rows.json")))

    def test_switched_off_a_machine_alert_said_again_shows_its_new_words(self):
        self.switch(True)
        self.assertEqual(self.th.ht("alert", "Disk almost full", "--body", "91% used on /")["code"], 0)
        self.switch(False)
        self.assertEqual(self.th.ht("alert", "Disk almost full", "--body", "99% used, writes failing")["code"], 0)
        self.assertEqual(need_rows.open_needs(self.storage), [], "its row gave way to the label")
        [shown] = json.loads(self.labels("shepherdr-automations")["shepherdr.machine-alerts"])
        self.assertEqual(shown["body"], "99% used, writes failing")

    def test_switched_off_after_rows_the_rows_stay_and_still_clear(self):
        self.switch(True)
        self.assertEqual(self.th.ht("alert", "Disk almost full", "--body", "91%")["code"], 0)
        rid = json.loads(self.th.ht("alert", "Deploy is down", "--body", "x", "--json", terminal="w1")["out"])["id"]
        self.switch(False)
        self.assertEqual(sorted(r["why"] for r in need_rows.open_needs(self.storage)), ["Deploy is down", "Disk almost full"])
        self.assertEqual(self.th.ht("alert", "Disk almost full", "--settled")["code"], 0)
        self.assertEqual(self.th.ht("alert", "--clear", rid, terminal="w1")["code"], 0)
        self.assertEqual(need_rows.open_needs(self.storage), [])


class SchedulerWriters(unittest.TestCase):
    """The three that wrote the scheduler's one `shepherdr.alert` label (Feedback 4b5aa9627a: each overwrote the others):
    with the switch on, each raises its own row, and none writes a label; all three stand at once."""

    def setUp(self):
        from shepherdr_task import machine, revive, tick, triage
        self.tick, self.revive, self.triage = tick, revive, triage
        self.dir = tempfile.mkdtemp()
        self.labels, self.mem = [], [60]
        ok = type("R", (), {"returncode": 0})()
        for obj, name, value in ((need_rows, "STORE", self.dir), (need_rows, "on", lambda: True),
                                 (tick, "GUARD_FILE", os.path.join(self.dir, ".memory-guard.json")),
                                 (machine, "sample", lambda: {"memory": self.mem[0]}),
                                 (tick, "end_done_pass", lambda r, pressed=False: []),
                                 (tick, "hc_json", lambda *a: {"state": "live"} if a[0] == "get" else {"terminals": []}),
                                 (tick, "run", lambda argv: (self.labels.append(argv), ok)[1]),
                                 (tick, "machine_name", lambda: "vm"), (tick, "_guard_label_checked", True),
                                 (triage, "hc_json", lambda *a: {"state": "live"}),
                                 (triage, "run", lambda argv: (self.labels.append(argv), ok)[1])):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def rows(self):
        return {r["id"]: r for r in need_rows.open_needs()}

    def test_the_memory_guard_raises_its_row_and_clears_it_once_memory_is_back(self):
        self.mem[0] = 95
        self.tick.memory_guard({})
        row = self.rows()[self.tick.MEMORY_NEED]
        self.assertEqual((row["why"], row["source"], row.get("memory")), ("Memory at 95%", "machine", True))
        self.mem[0] = 50
        self.tick.memory_guard({})
        self.assertNotIn(self.tick.MEMORY_NEED, self.rows())
        self.assertFalse([c for c in self.labels if any(str(x).startswith("shepherdr.alert=") and len(str(x)) > 16 for x in c)])

    def test_triage_the_restart_notice_and_the_memory_guard_all_stand_at_once(self):
        self.mem[0] = 95
        self.tick.memory_guard({})
        self.assertTrue(self.triage.alert("Triage held an issue", "It may risk a ban"))
        cut = {"id": "cut1", "at": 5, "left": ["a1", "a2"]}
        stopped = {"state": "live", "labels": {}}
        with mock.patch.object(self.revive, "read_cut", lambda: dict(cut)), \
                mock.patch.object(self.revive, "write_cut", lambda d: None), \
                mock.patch.object(self.revive, "hc_json", lambda *a: stopped), \
                mock.patch.object(self.revive, "front", lambda k: "shell"), \
                mock.patch("shepherdr_task.launch.core_spaces", lambda: []), \
                mock.patch("shepherdr_task.settings.machine_name", lambda: "vm"):
            self.revive.cut_alert_pass({})
            rows = self.rows()
            self.assertEqual(sorted(r["why"] for r in rows.values()),
                             sorted(["Memory at 95%", "Triage held an issue", self.revive.CUT_TITLE]))
            self.assertEqual(rows["cut1"]["restart"], ["a1", "a2"])
            # both restarted: the notice's row is cleared, the others stand
            with mock.patch.object(self.revive, "front", lambda k: "claude"):
                self.revive.cut_alert_pass({})
        self.assertEqual(sorted(r["why"] for r in self.rows().values()), ["Memory at 95%", "Triage held an issue"])
        self.assertEqual(self.labels, [], "no label written beside a row")


if __name__ == "__main__":
    unittest.main()
