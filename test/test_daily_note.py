"""The daily note (dmalis/shepherdr#730, slice 4; daily_note.py): once a day per repo, one message to its Assistant
about the day before, built from the tasks' landing records, follow-ups and holds; nothing on an empty day; never twice.

A real throwaway git repo and task list on disk; the Assistant is a fake (tell is patched), so nothing reaches hc."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import daily_note, settings, switch_offer  # noqa: E402


def ms(dt):
    return int(time.mktime(dt.timetuple()) * 1000)


TODAY = datetime.now().replace(hour=9, minute=30, second=0, microsecond=0)
YESTERDAY = TODAY - timedelta(days=1)
AT = ms(TODAY)                                      # the pass: 09:30 today
Y_NOON = ms(YESTERDAY.replace(hour=12, minute=0))   # something that happened yesterday
Y_LATE = ms(YESTERDAY.replace(hour=23, minute=50))
TWO_DAYS = ms(YESTERDAY - timedelta(days=1))


class DailyNote(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "demo-repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.store = os.path.join(self.tmp, "store")
        os.makedirs(self.store)
        self.list = os.path.join(self.store, "demo.json")
        self.settings = os.path.join(self.tmp, "settings.json")
        self.sent = []
        self.live = "t1"     # the repo's live Assistant (None: none yet)
        self.marks = {}      # held_marks' answer for each mark: held unless set
        self.fail = False

        def send(addr, event, text, mark):
            if self.fail:
                raise OSError("no room")
            self.assertEqual(event, "daily-note")
            self.sent.append((addr, text, mark))
        for p in (mock.patch.object(daily_note, "STATE", os.path.join(self.store, ".daily-note.json")),
                  mock.patch.object(settings, "SETTINGS", self.settings),
                  mock.patch("shepherdr_task.store.store_files", lambda folder=None: [self.list]),
                  mock.patch.object(daily_note, "assistant_for", lambda folder: self.live),
                  mock.patch.object(switch_offer, "send", send),
                  mock.patch("shepherdr_task.held_marks.state", lambda ms: {m: self.marks.get(m, "held") for m in ms})):
            p.start()
            self.addCleanup(p.stop)

    def tasks(self, *tasks):
        with open(self.list, "w") as f:
            json.dump({"folder": os.path.realpath(self.repo), "prefix": "DEM", "next": 9, "tasks": list(tasks)}, f)

    def run_pass(self, at=AT):
        report = {}
        daily_note.daily_pass(report, at=at)
        return report

    def busy_day(self):
        self.tasks(
            {"id": 1, "title": "Fix the login", "state": "done", "merged": True, "done_at": Y_NOON, "pr": {"number": 41},
             "landings": [{"head": "a" * 40, "base": "main", "review": "passed", "deferred": [], "by": "shepherdr",
                           "at": Y_NOON - 60000}]},
            {"id": 2, "title": "Faster search", "state": "done", "merged": True, "done_at": Y_LATE, "pr": {"number": 42},
             "landings": [{"head": "b" * 40, "base": "main", "review": "merged_anyway", "by": "person", "at": Y_LATE,
                           "deferred": [{"finding": "the empty state's wording", "issue": 77, "state": "filed"}]}]},
            {"id": 3, "title": "Billing export", "state": "ready", "pr": {"number": 43},
             "on_hold": {"why": "it touches billing, which you asked to see first", "at": Y_NOON, "head": "c" * 40}},
            {"id": 4, "title": "Older work", "state": "done", "merged": True, "done_at": TWO_DAYS,
             "landings": [{"head": "d" * 40, "review": "passed", "by": "shepherdr", "at": TWO_DAYS}]},
        )

    def test_a_day_with_merges_a_deferral_and_a_hold(self):
        self.busy_day()
        report = self.run_pass()
        self.assertEqual(len(self.sent), 1)
        addr, text, _ = self.sent[0]
        self.assertEqual(addr, "t1")
        self.assertTrue(text.startswith("What landed in demo-repo on "), text)
        self.assertIn("2 merges, 1 task on hold.", text)
        self.assertIn("- Merged: Fix the login (#41): review passed; merged by Shepherdr", text)
        self.assertIn("- Merged: Faster search (#42): review merged anyway: review wasn't fully green; merged by the person",
                      text)
        self.assertIn("  Deferred: the empty state's wording (#77)", text)
        self.assertIn("- On hold: Billing export (#43): it touches billing, which you asked to see first", text)
        self.assertNotIn("Older work", text)         # the day before yesterday isn't in it
        self.assertNotIn("DEM-", text)               # a task's key is never shown to the person
        self.assertLess(text.index("Fix the login"), text.index("Faster search"))   # in the order they merged
        self.assertEqual(report.get("daily_note"), ["demo-repo"])

    def test_a_merge_that_waited_on_a_red_main_and_a_revert_have_their_lines(self):
        self.tasks({"id": 1, "title": "Fix the login", "state": "done", "merged": True, "done_at": Y_NOON,
                    "landings": [{"review": "passed", "by": "shepherdr", "at": Y_NOON, "red_wait_ms": 75 * 60000,
                                  "reverted": "by #50, its checks broke main"}]})
        self.run_pass()
        text = self.sent[0][1]
        self.assertIn("waited 1 h 15 min on a red main", text)
        self.assertIn("  Reverted: by #50, its checks broke main", text)

    def test_an_empty_day_sends_nothing(self):
        self.tasks({"id": 4, "title": "Older work", "state": "done", "merged": True, "done_at": TWO_DAYS},
                   {"id": 5, "title": "Still going", "state": "running"})
        self.run_pass()
        self.assertEqual(self.sent, [])
        self.run_pass(AT + 3600000)
        self.assertEqual(self.sent, [])

    def test_a_restart_never_sends_twice(self):
        self.busy_day()
        self.run_pass()
        self.run_pass(AT + 60000)                                    # the next tick: still held for the Assistant
        repo, day = os.path.realpath(self.repo), YESTERDAY.date().isoformat()
        mark = self.sent[0][2]
        self.assertEqual(mark, f"daily-note:{repo}:{day}")
        with open(daily_note.STATE) as f:
            self.assertEqual(json.load(f), {repo: {"day": day, "mark": mark, "tries": 1}})
        self.marks[mark] = "sent"                                    # it reached the Assistant
        self.run_pass(AT + 3 * 3600000)                              # after a restart, later that day
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(daily_note.read_state(), {repo: {"day": day, "done": True}})
        self.marks.clear()                                           # three days on, held_marks forgot it: still done
        self.run_pass(AT + 4 * 3600000)
        self.run_pass(AT + 86400000)                                 # the next day: that day's note (nothing to say)
        self.assertEqual(len(self.sent), 1)

    def test_an_older_state_file_counts_its_day_as_sent(self):
        self.busy_day()
        daily_note.write_state({os.path.realpath(self.repo): YESTERDAY.date().isoformat()})
        self.run_pass()
        self.assertEqual(self.sent, [])

    def test_a_lost_note_goes_again_once_to_the_assistant_there_now(self):
        self.busy_day()
        self.run_pass()
        mark = self.sent[0][2]
        self.marks[mark] = "lost"     # its terminal went before it took the note (or the hold ran out)
        self.live = None              # no Assistant on the repo for a while: it waits
        self.run_pass(AT + 60000)
        self.assertEqual(len(self.sent), 1)
        self.live = "t9"              # the repo's new Assistant
        self.run_pass(AT + 120000)
        self.assertEqual([(a, m) for a, _, m in self.sent], [("t1", mark), ("t9", mark)])
        self.marks[mark] = "held"     # held for t9 now
        self.run_pass(AT + 180000)
        self.marks[mark] = "sent"     # and taken
        self.run_pass(AT + 240000)
        self.run_pass(AT + 300000)
        self.assertEqual(len(self.sent), 2)

    def test_a_note_lost_every_time_stops_after_its_tries(self):
        self.busy_day()
        for i in range(6):
            self.marks = {daily_note.mark_of(os.path.realpath(self.repo), YESTERDAY.date().isoformat()): "lost"}
            self.run_pass(AT + i * 60000)
        self.assertEqual(len(self.sent), switch_offer.TRIES)

    def test_an_assistant_not_live_gets_it_at_a_later_pass(self):
        self.busy_day()
        self.live = None
        self.run_pass()
        self.assertEqual(self.sent, [])
        self.assertEqual(daily_note.read_state(), {})   # nothing kept: it is still to send
        self.live = "t1"
        self.run_pass(AT + 600000)
        self.assertEqual(len(self.sent), 1)

    def test_a_failed_send_is_put_back(self):
        self.busy_day()
        self.fail = True
        self.run_pass()
        self.assertEqual(daily_note.read_state(), {})
        self.fail = False
        self.run_pass(AT + 60000)
        self.assertEqual(len(self.sent), 1)

    def test_nothing_before_the_send_hour(self):
        self.busy_day()
        self.run_pass(ms(TODAY.replace(hour=daily_note.SEND_HOUR - 1)))
        self.assertEqual(self.sent, [])

    def test_the_setting_off_sends_nothing(self):
        self.busy_day()
        with open(self.settings, "w") as f:
            json.dump({"everywhere": {"tasks": {"daily_note": False}}}, f)
        self.run_pass()
        self.assertEqual(self.sent, [])
        self.assertTrue(settings.DEFAULTS["tasks"]["daily_note"])   # on by default


class WhoHearsIt(unittest.TestCase):
    """The note goes only to an Assistant on its own repo (a space on a subfolder counts), never another project's."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "demo-repo")
        self.other = os.path.join(self.tmp, "other-repo")
        for r in (self.repo, self.other):
            os.makedirs(r)
            subprocess.run(["git", "init", "-q", r], check=True)
        os.makedirs(os.path.join(self.repo, "web"))
        self.spaces = [{"id": "other", "folder": self.other}]
        self.agents = {"t7": {"state": "live", "labels": {"shepherdr.space": "other", "shepherdr.role": "coordinator"}}}
        for p in (mock.patch("shepherdr_task.launch.core_spaces", lambda: self.spaces),
                  mock.patch("shepherdr_task.launch.coordinators", lambda: list(self.agents)),
                  mock.patch.object(switch_offer, "hc_json", lambda _verb, addr: self.agents.get(addr)),
                  mock.patch.object(settings, "SETTINGS", os.path.join(self.tmp, "settings.json"))):
            p.start()
            self.addCleanup(p.stop)

    def test_another_projects_assistant_never_gets_it(self):
        self.assertIsNone(daily_note.assistant_for(os.path.realpath(self.repo)))

    def test_a_space_on_a_subfolder_of_the_repo_gets_it(self):
        self.spaces.append({"id": "web", "folder": os.path.join(self.repo, "web")})
        self.agents["t2"] = {"state": "live", "labels": {"shepherdr.space": "web", "shepherdr.role": "coordinator"}}
        self.assertEqual(daily_note.assistant_for(os.path.realpath(self.repo)), "t2")
        self.agents["t2"]["state"] = "gone"
        self.assertIsNone(daily_note.assistant_for(os.path.realpath(self.repo)))


class RedWait(unittest.TestCase):
    """How long a task waited on its red base branch reaches its landing record (landing.red_wait, systemic.end_hold)."""

    def test_ended_holds_and_the_one_now_add_up(self):
        from shepherdr_task import landing, systemic
        t = {"id": 1, "base_hold": {"since": AT - 30 * 60000}}
        with mock.patch.object(landing, "now", lambda: AT):
            self.assertEqual(landing.red_wait(t), 30 * 60000)
            self.assertEqual(systemic.end_hold(t), {"since": AT - 30 * 60000})
            self.assertNotIn("base_hold", t)
            t["base_hold"] = {"since": AT - 10 * 60000}        # red again later
            self.assertEqual(landing.red_wait(t), 40 * 60000)
        self.assertEqual(systemic.end_hold({"id": 2}), {})   # no hold: nothing to add

    def test_when_main_breaks_hold_counts_and_an_overlap_counts_once(self):
        from shepherdr_task import landing, main_breaks, systemic
        s = mock.Mock(dirty=False)
        clock = [AT]
        with mock.patch.object(landing, "now", lambda: clock[0]), mock.patch.object(main_breaks, "now", lambda: clock[0]):
            t = {"id": 1, "base_wait": {"line": "Waits"}, landing.WAIT_FROM: AT - 20 * 60000}
            t["base_hold"] = {"since": AT - 50 * 60000}              # systemic's began first, both on now
            self.assertEqual(landing.red_wait(t), 50 * 60000)      # the overlap counts once
            main_breaks._drop(s, t, "base_wait")                     # When main breaks' ends: all inside the older one
            self.assertNotIn(landing.WAIT_FROM, t)
            self.assertEqual(landing.red_wait(t), 50 * 60000)
            clock[0] = AT + 10 * 60000
            systemic.end_hold(t)
            self.assertEqual(landing.red_wait(t), 60 * 60000)
            # When main breaks' alone, from its start to its end
            u = {"id": 2, "base_wait": {"line": "Waits"}, landing.WAIT_FROM: AT - 15 * 60000}
            main_breaks._drop(s, u, "base_wait")
            self.assertEqual(u["red_wait_ms"], 25 * 60000)
            self.assertTrue(s.dirty)

    def test_the_landing_record_keeps_it(self):
        from shepherdr_task import landing
        s = mock.Mock()
        t = {"id": 1, "red_wait_ms": 75 * 60000}
        with mock.patch.object(landing, "new", lambda t: True), \
                mock.patch.object(landing, "review_kind", lambda *a: "passed"), \
                mock.patch.object(landing, "deferred", lambda t: []):
            self.assertEqual(landing.record(s, t, "a" * 40)["red_wait_ms"], 75 * 60000)
            self.assertNotIn("red_wait_ms", landing.record(s, {"id": 2}, "b" * 40))   # never waited: no line


class SwitchOffer(unittest.TestCase):
    """Each repo's Assistant offers its switches once (switch_offer.py), and is told it never changes one itself."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "demo-repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.plain = os.path.join(self.tmp, "notes")
        os.makedirs(self.plain)
        self.folders = {"demo": self.repo, "notes": self.plain}
        self.agents = {"t1": {"state": "live", "turn": 3, "labels": {"shepherdr.space": "demo", "shepherdr.role": "coordinator"}},
                       "t2": {"state": "live", "turn": 1, "labels": {"shepherdr.space": "notes", "shepherdr.role": "coordinator"}}}
        self.held, self.fail, self.marks = [], False, {}

        def hold(addr, text, how="send", mark=None, **_):
            if self.fail:
                raise OSError("no room")
            self.held.append((addr, text, how))
            self.mark = mark
        for p in (mock.patch.object(switch_offer, "STATE", os.path.join(self.tmp, ".switch-offer.json")),
                  mock.patch("shepherdr_task.held_marks.state", lambda ms: {m: self.marks.get(m, "held") for m in ms}),
                  mock.patch.object(settings, "SETTINGS", os.path.join(self.tmp, "settings.json")),
                  mock.patch.object(switch_offer, "hc_json", lambda _verb, addr: self.agents.get(addr)),
                  mock.patch("shepherdr_task.launch.coordinators", lambda: list(self.agents)),
                  mock.patch("shepherdr_task.assistant_settings.space_folder", lambda space, d=None: self.folders.get(space)),
                  mock.patch("shepherdr_task.news.hold", hold)):
            p.start()
            self.addCleanup(p.stop)

    def offer(self):
        report = {}
        switch_offer.offer_pass(report)
        return report

    def test_offered_once_by_group_and_never_changed_by_the_assistant(self):
        report = self.offer()
        self.assertEqual(report.get("switch_offer"), ["demo-repo"])   # the plain folder has no switches to offer
        self.assertEqual(len(self.held), 1)
        addr, text, how = self.held[0]
        self.assertEqual((addr, how), ("t1", "news"))
        self.assertIn('event="switch-offer"', text)
        self.assertIn("Confirm", text)
        self.assertIn("Never change a switch yourself", text)
        self.assertIn("recommend, for each switch you would change, the value and one plain reason", text)
        for group in ("- Starting: Task agent", "- Working: ", "- Review: Review", "- Landing: Merge", "- Telling you: Daily note: on",
                      "When main breaks: hold merges", "Changes to the vision file: like any other change"):   # #603: its default
            self.assertIn(group, text)
        self.assertNotIn("Final check", text)
        self.offer()   # the next tick, and after a restart: never again
        self.assertEqual(len(self.held), 1)

    def test_a_new_repo_is_offered_once_its_assistant_has_had_a_turn(self):
        self.offer()
        other = os.path.join(self.tmp, "second")
        subprocess.run(["git", "init", "-q", other], check=True)
        self.folders["second"] = other
        self.agents["t3"] = {"state": "live", "turn": 0, "labels": {"shepherdr.space": "second", "shepherdr.role": "coordinator"}}
        self.offer()
        self.assertEqual(len(self.held), 1)   # just started: not yet
        self.agents["t3"]["turn"] = 1
        self.offer()
        self.assertEqual([h[0] for h in self.held], ["t1", "t3"])

    def test_a_lost_offer_goes_once_to_the_repos_assistant_there_now(self):
        self.offer()
        self.marks[self.mark] = "lost"                      # t1's terminal went before it took it
        del self.agents["t1"]
        self.agents["t4"] = {"state": "live", "turn": 2, "labels": {"shepherdr.space": "demo", "shepherdr.role": "coordinator"}}
        self.offer()
        self.assertEqual([h[0] for h in self.held], ["t1", "t4"])
        self.marks[self.mark] = "sent"
        self.offer()
        self.offer()
        self.assertEqual(len(self.held), 2)
        self.assertTrue(switch_offer.read_state()[os.path.realpath(self.repo)]["done"])

    def test_an_older_state_file_counts_as_offered(self):
        switch_offer.write_state({os.path.realpath(self.repo): 1700000000000})
        self.offer()
        self.assertEqual(self.held, [])

    def test_a_failed_send_is_offered_again(self):
        self.fail = True
        self.offer()
        self.assertEqual(switch_offer.read_state(), {})
        self.fail = False
        self.offer()
        self.assertEqual(len(self.held), 1)

    def test_the_assistants_settings_note_has_the_new_switches(self):
        from shepherdr_task import assistant_settings
        rs = {r["key"]: r for r in assistant_settings.rows("demo", {}, self.repo)}
        self.assertEqual(rs["daily_note"]["value"], "on")
        self.assertIn("never change one yourself", rs["switch_offer"]["text"])
        self.assertIn("Ask me first for", rs["ask_first"]["label"])
        self.assertNotIn("vision_changes", rs)   # the vision's own part of the note says it (vision.assistant_part)
        self.assertEqual(rs["not_green"]["text"].split(" (")[0], "Shepherdr decides")
        off = {r["key"]: r for r in assistant_settings.rows("demo", {"everywhere": {"tasks": {"daily_note": False}}}, self.repo)}
        self.assertEqual(off["daily_note"]["value"], "off")
        self.assertEqual(off["daily_note"]["by"], "everywhere")


if __name__ == "__main__":
    unittest.main()
