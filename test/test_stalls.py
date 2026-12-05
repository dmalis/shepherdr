"""The quiet stall view's one record in shepherdr-task (dmalis/shepherdr#488): news_pass keeps the stalls stall_of() already
found in `.stall-view/stalls.json`, atomically, bounded, and a failure there never stops the news. Plus the held words' parity:
the app's (service/stalls.ts heldWords) are the sync's own (tools/sync/gate.py held_words)."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import task_kit  # noqa: E402
import test_task_needs  # noqa: E402
import test_task_review_ledger  # noqa: E402
import test_task_schedules  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, task_kit.BIN)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from shepherdr_task import stalls  # noqa: E402


class Keep(unittest.TestCase):
    """keep() alone, on a throwaway file."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        self.unpatched = stalls.STALLS
        for name, value in (("STALLS", self.path), ("WAITS", os.path.join(self.tmp, ".stall-view", "waits.json")),
                            ("now", lambda: self.clock)):
            p = mock.patch.object(stalls, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.clock = 1_000_000

    def saved(self):
        with open(self.path) as f:
            return json.load(f)

    def test_keeps_what_news_found_with_its_words_and_since(self):
        self.assertTrue(stalls.keep({"shop#22": ("quiet:900000", "went quiet: nothing for 25 min")}, {"shop"}, set()))
        self.assertEqual(self.saved(), {"version": 1, "at": 1_000_000, "stalls": {
            "shop#22": {"mark": "quiet:900000", "words": "went quiet: nothing for 25 min", "since": 900000}}})
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["stalls.json"], "no temp file left behind")

    def test_a_task_no_longer_stalled_goes_another_lists_and_unknown_ones_stay(self):
        stalls.keep({"shop#1": ("quiet:1", "a"), "shop#2": ("late:2", "b"), "blog#3": ("quiet:3", "c")}, {"shop", "blog"}, set())
        # a pass over shop only: shop#1 is fine now, shop#2 couldn't be asked about, blog wasn't read
        stalls.keep({}, {"shop"}, {"shop#2"})
        self.assertEqual(sorted(self.saved()["stalls"]), ["blog#3", "shop#2"])

    def test_unchanged_it_isnt_written_again_until_it_would_look_stale(self):
        found = {"shop#22": ("quiet:5", "went quiet")}
        self.assertTrue(stalls.keep(found, {"shop"}, set()))
        self.clock += stalls.FRESH_MS - 1
        self.assertFalse(stalls.keep(found, {"shop"}, set()))
        self.clock += 2
        self.assertTrue(stalls.keep(found, {"shop"}, set()))
        self.assertEqual(self.saved()["at"], self.clock)

    def test_bounded(self):
        found = {f"shop#{i}": (f"quiet:{i}", "x" * 1000) for i in range(stalls.MAX + 50)}
        stalls.keep(found, {"shop"}, set())
        kept = self.saved()["stalls"]
        self.assertEqual(len(kept), stalls.MAX)
        self.assertEqual({len(v["words"]) for v in kept.values()}, {stalls.WORDS})
        # the newest stalls stay
        self.assertIn(f"shop#{stalls.MAX + 49}", kept)
        self.assertLess(os.path.getsize(self.path), 128 * 1024, "under service/stalls.ts STALLS_MAX")

    def test_a_torn_file_is_read_as_none_and_replaced_whole(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            f.write('{"version": 1, "stalls": {"x#1": {"wo')
        self.assertEqual(stalls.load(), ({}, 0))
        stalls.keep({"shop#1": ("quiet:1", "a")}, {"shop"}, set())
        self.assertEqual(list(self.saved()["stalls"]), ["shop#1"])

    def test_switched_off_it_writes_nothing(self):
        settings = os.path.join(self.tmp, "settings.json")
        with open(settings, "w") as f:
            json.dump({"everywhere": {"plugins_off": ["stalls"]}}, f)
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": settings}):
            self.assertFalse(stalls.keep({"shop#1": ("quiet:1", "a")}, {"shop"}, set()))
        self.assertFalse(os.path.exists(self.path))

    def test_an_old_file_is_read_only_up_to_its_bound(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            f.write(json.dumps({"version": 1, "at": 1, "stalls": {"a#1": {"words": "x" * (stalls.BYTES + 10)}}}))
        with mock.patch("builtins.open", wraps=open) as opened:
            self.assertEqual(stalls.load(), ({}, 0))
        self.assertEqual(opened.call_args.args[1], "rb")

    def test_never_a_task_lists_file(self):
        """A task list is the store's <slug>.json, and a slug never holds a / (store.py slug_of): even the list of a
        folder named .stalls or .stall-view stays apart from this file."""
        from shepherdr_task.store import slug_of
        for folder in ("/x/.stalls", "/x/.stall-view", "/.stall-view/stalls"):
            self.assertNotIn("/", slug_of(folder))
        self.assertEqual(os.path.relpath(self.unpatched, stalls.STORE), os.path.join(".stall-view", "stalls.json"))

    def test_its_key_never_reads_as_a_task_list(self):
        """A task list is a JSON object with a string folder and a list tasks (core/tasklists.js): this has neither."""
        stalls.keep({"shop#1": ("quiet:1", "a")}, {"shop"}, set())
        d = self.saved()
        self.assertNotIn("folder", d)
        self.assertNotIn("tasks", d)


class InNews(unittest.TestCase):
    """news_pass keeps the stalls it found; a failure there never stops the news. A throwaway news file; hc never runs."""
    setUp = test_task_needs.AcceptCommandNews.setUp

    def keep_here(self):
        path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        for name, value in (("STALLS", path), ("WAITS", os.path.join(self.tmp, ".stall-view", "waits.json"))):
            p = mock.patch.object(stalls, name, value)
            p.start()
            self.addCleanup(p.stop)
        return path

    def run_pass(self, stall=("quiet:5", "went quiet: nothing for 25 min")):
        self.task.update(state="running", merged=False)
        v = {"status": "working", "needs": None, "why": None}
        with mock.patch.object(self.news, "live_agents", return_value=[]), mock.patch.object(self.news, "task_agents", return_value=([], [])), \
                mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), \
                mock.patch.object(self.news, "stall_of", lambda *a: stall):
            report = {}
            self.news.news_pass(report)
            return report

    def test_a_stalled_task_is_kept(self):
        path = self.keep_here()
        self.run_pass()
        with open(path) as f:
            kept = json.load(f)["stalls"]
        [(key, entry)] = kept.items()
        self.assertTrue(key.endswith("#4"), key)
        self.assertEqual(entry["words"], "went quiet: nothing for 25 min")
        self.run_pass(stall=None)
        with open(path) as f:
            self.assertEqual(json.load(f)["stalls"], {})

    def test_a_failure_keeping_them_never_stops_the_news(self):
        self.keep_here()
        self.run_pass()
        sent_before = list(self.sent)
        with open(self.news.NEWS) as f:
            news_before = json.load(f)
        with mock.patch.object(stalls, "keep", side_effect=OSError("read-only store")):
            report = self.run_pass()
        self.assertEqual(report.get("stalls_error"), "read-only store")
        with open(self.news.NEWS) as f:
            self.assertEqual(json.load(f)["seen"], news_before["seen"], "the news file is saved as ever")
        self.assertEqual(self.sent, sent_before)


    def history_here(self):
        from shepherdr_task import stall_history
        for name in ("OPEN", "HISTORY"):
            p = mock.patch.object(stall_history, name, os.path.join(self.tmp, ".stall-view", f"{name.lower()}.json"))
            p.start()
            self.addCleanup(p.stop)
        return stall_history

    def test_its_episodes_are_kept_too(self):
        """dmalis/shepherdr#536: the same pass keeps the stall as one episode, and how it ended."""
        self.keep_here()
        h = self.history_here()
        self.run_pass()
        self.run_pass()
        [(key, ep)] = h.load_open().items()
        self.assertTrue(key.endswith("#4"), key)
        self.assertEqual((ep["kind"], ep["title"]), ("quiet", "Test databases"))
        self.run_pass(stall=None)
        self.assertEqual([(e["key"], e["end"]) for e in h.load_history()], [(key, "worked")])
        self.assertEqual(h.load_open(), {})

    def test_a_failure_keeping_the_history_never_stops_the_news_or_the_view(self):
        path = self.keep_here()
        h = self.history_here()
        self.run_pass()
        with mock.patch.object(h, "record", side_effect=OSError("read-only store")):
            report = self.run_pass(stall=None)
        self.assertEqual(report.get("stall_history_error"), "read-only store")
        self.assertNotIn("stalls_error", report)
        with open(path) as f:
            self.assertEqual(json.load(f)["stalls"], {}, "the view was saved")

    def test_a_pass_that_sends_news_still_keeps_them(self):
        """Its `read` (the lists this pass read) was once overwritten by the Assistant's read turn after a send: the
        view and the history got None and failed that pass."""
        path = self.keep_here()
        h = self.history_here()
        self.run_pass(stall=("quiet:5", "went quiet"))    # a first look: kept, not told
        report = self.run_pass(stall=("quiet:6", "went quiet: nothing for 21 min"))  # a newer stall: told
        self.assertTrue(any('event="stalled"' in text for _, text in self.sent), self.sent)
        self.assertNotIn("stalls_error", report)
        self.assertNotIn("stall_history_error", report)
        with open(path) as f:
            self.assertEqual(len(json.load(f)["stalls"]), 1)
        self.assertEqual(len(h.load_open()), 1)

    def test_kept_only_after_the_news_and_its_outbox_are_saved(self):
        self.keep_here()
        saw = []

        def keep(*a):
            with open(self.news.NEWS) as f:
                saw.append(json.load(f)["seen"])
        self.run_pass()
        with mock.patch.object(stalls, "keep", side_effect=keep):
            self.task["title"] = "Test databases, renamed"
            self.run_pass(stall=None)
        with open(self.news.NEWS) as f:
            self.assertEqual(saw, [json.load(f)["seen"]], "the news file was already this pass's when keep ran")


MIN = 60_000


class History(unittest.TestCase):
    """The stall history (dmalis/shepherdr#536): one episode per stall, from what news_pass already found, on throwaway
    files."""

    def setUp(self):
        from shepherdr_task import stall_history as h
        self.h = h
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = 10_000 * MIN
        for name, value in (("OPEN", os.path.join(self.tmp, ".stall-view", "open.json")),
                            ("HISTORY", os.path.join(self.tmp, ".stall-view", "history.json")),
                            ("now", lambda: self.clock)):
            p = mock.patch.object(h, name, value)
            p.start()
            self.addCleanup(p.stop)

    def tick(self, found=None, looked=None, read=("shop",), unknown=(), step=15_000):
        """One news pass after `step` ms: found {key: mark}; looked {key: (end, answered at)}, every found key looked at
        as working unless named."""
        self.clock += step
        found = {k: (m, "went quiet") for k, m in (found or {}).items()}
        seen = {k: ("worked", None, f"Task {k}") for k in found}
        seen.update({k: (*v, f"Task {k}") for k, v in (looked or {}).items()})
        return self.h.record(found, set(read), set(unknown), seen)

    def history(self):
        return self.h.load_history()

    def test_an_episode_opens_stays_one_entry_across_ticks_and_closes(self):
        first = self.clock + 15_000
        for _ in range(10):  # 2.5 minutes stalled: past LAST_MS, so last seen moves on
            self.tick({"shop#1": "quiet:5"})
        self.assertEqual(self.history(), [], "nothing ended yet")
        [(key, ep)] = self.h.load_open().items()
        self.assertEqual((key, ep["kind"], ep["first"], ep["title"]), ("shop#1", "quiet", first, "Task shop#1"))
        self.assertGreaterEqual(ep["last"], self.clock - self.h.LAST_MS)
        last = ep["last"]
        self.tick({}, {"shop#1": ("worked", None)})
        self.assertEqual(self.history(), [{"key": "shop#1", "title": "Task shop#1", "kind": "quiet", "mark": "quiet:5",
                                           "first": first, "last": last, "ended": self.clock, "end": "worked"}])
        self.assertEqual(self.h.load_open(), {})
        self.tick({}, {"shop#1": ("worked", None)})
        self.assertEqual(len(self.history()), 1, "an ended one is never added again")
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp, ".stall-view"))), ["history.json", "open.json"],
                         "no temp file left behind")

    def test_a_newer_mark_of_the_same_kind_is_the_same_episode(self):
        self.tick({"shop#1": "quiet:5"})
        self.tick({"shop#1": "quiet:7"})
        self.assertEqual(self.h.load_open()["shop#1"]["mark"], "quiet:7")
        self.assertEqual(self.history(), [])

    def test_another_kind_ends_it_and_opens_the_next(self):
        self.tick({"shop#1": "late:5"})
        self.tick({"shop#1": "quiet:6"})
        self.assertEqual([(e["kind"], e["end"]) for e in self.history()], [("late", "quiet")])
        self.assertEqual(self.h.load_open()["shop#1"]["kind"], "quiet")
        self.tick({"shop#1": "late:9"})  # active again, still past its time
        self.assertEqual([(e["kind"], e["end"]) for e in self.history()], [("late", "quiet"), ("quiet", "worked")])

    def test_how_it_ended(self):
        cases = {"answered": ("worked", "answered while stalled"), "worked": ("worked", "answered before it"),
                 "archived": ("archived", "answered while stalled"), "ready": ("ready", None), "waiting": ("waiting", None),
                 "done": ("done", None)}
        for want, (end, answer) in cases.items():
            with self.subTest(want):
                self.tick({"shop#1": "quiet:5"})
                first = self.clock
                at = {"answered while stalled": first + 1, "answered before it": first - 1}.get(answer)
                self.tick({}, {"shop#1": (end, at)})
                self.assertEqual(self.history()[-1]["end"], want)

    def test_a_task_gone_from_its_list_ended_archived(self):
        self.tick({"shop#1": "quiet:5"})
        self.tick({}, {})
        self.assertEqual(self.history()[-1]["end"], "archived")

    def test_unread_lists_and_unknown_tasks_stay_open_as_they_were(self):
        self.tick({"shop#1": "quiet:5", "blog#2": "quiet:6"}, read=("shop", "blog"))
        before = self.h.load_open()
        self.tick({}, {}, read=("shop",), unknown=("shop#1",))  # blog not read; shop#1 couldn't be asked about
        self.assertEqual(self.history(), [])
        self.assertEqual(self.h.load_open(), before)

    def test_a_hole_in_the_record_with_the_same_mark_after_it_is_the_same_stall(self):
        self.tick({"shop#1": "quiet:5"})
        first = self.clock
        self.tick({"shop#1": "quiet:5"}, step=self.h.GAP_MS + 1)  # the scheduler was down: nothing happened meanwhile
        self.assertEqual(self.history(), [])
        self.assertEqual(self.h.load_open()["shop#1"]["first"], first)

    def test_a_hole_in_the_record_with_a_change_in_it_ends_it_unseen(self):
        for after in ({"shop#1": "quiet:7"}, {}):  # worked in the hole and quiet again; or no longer stalled
            with self.subTest(after=after):
                self.tick({"shop#1": "quiet:5"})
                last = self.clock
                self.tick(after, {"shop#1": ("worked", None)}, step=self.h.GAP_MS + 1)
                e = self.history()[-1]
                self.assertEqual((e["end"], e["ended"]), ("unseen", last))
                self.assertEqual(self.h.load_open().get("shop#1", {}).get("first"), self.clock if after else None)
                self.tick({}, {"shop#1": ("worked", None)})

    def test_archived_while_stalled_ends_it_whatever_its_mark_says(self):
        """An idle worker with background work can be archived (shepherdr-task archive) and still read quiet."""
        self.tick({"shop#1": "quiet:5"})
        self.tick({"shop#1": "quiet:5"}, {"shop#1": ("archived", None)})
        self.assertEqual([e["end"] for e in self.history()], ["archived"])
        self.tick({"shop#1": "quiet:5"}, {"shop#1": ("archived", None)})
        self.assertEqual(self.h.load_open(), {}, "never opened again")
        self.assertEqual(len(self.history()), 1)

    def test_a_full_history_of_long_titles_in_another_script_stays_readable(self):
        """A title in another script is several bytes a character: the file is kept under what load() reads, so the
        next write never replaces a history it couldn't read."""
        title = "长" * self.h.TITLE
        old = [{"key": f"shop#{i}", "title": title, "kind": "quiet", "mark": f"quiet:{10 ** 12}", "first": self.clock - i,
                "last": self.clock - i, "ended": self.clock - i, "end": "worked"} for i in range(self.h.HISTORY_MAX, 0, -1)]
        self.assertGreater(len(json.dumps({"version": 1, "episodes": old})), self.h.BYTES, "over what load() reads")
        with mock.patch.object(self.h, "load_history", return_value=old):
            self.tick({"blog#2": "quiet:5"}, read=("blog",))
            self.tick({}, {"blog#2": ("worked", None)}, read=("blog",))
        self.assertLessEqual(os.path.getsize(self.h.HISTORY), self.h.WRITE_BYTES)
        kept = self.history()
        self.assertGreater(len(kept), 1000, "only the oldest went")
        self.assertEqual(kept[-1]["key"], "blog#2", "the newest stays")
        self.tick({"blog#3": "quiet:5"}, read=("blog",))
        self.tick({}, {"blog#3": ("worked", None)}, read=("blog",))
        self.assertGreater(len(self.history()), 1000, "read back whole, and added to")
        self.assertEqual(self.history()[-1]["key"], "blog#3")

    def test_bounded(self):
        with mock.patch.object(self.h, "HISTORY_MAX", 5), mock.patch.object(self.h, "OPEN_MAX", 3):
            for i in range(8):
                self.tick({f"shop#{i}": "quiet:1"})
                self.tick({}, {f"shop#{i}": ("worked", None)})
            self.assertEqual([e["key"] for e in self.history()], [f"shop#{i}" for i in range(3, 8)], "the newest stay")
            self.tick({f"shop#{i}": "quiet:1" for i in range(10)})
            self.assertEqual(len(self.h.load_open()), 3)
        # by age: one ended over KEEP_MS ago goes at the next write
        self.clock += self.h.KEEP_MS
        self.tick({"shop#9": "quiet:1"}, {}, step=0)  # the open ones gone from the list end now, the old ones go
        self.assertTrue(all(self.clock - e["ended"] <= self.h.KEEP_MS for e in self.history()))
        self.assertNotIn("shop#3", [e["key"] for e in self.history()])
        # titles are cut, and a full history stays under the read bound
        big = [{"key": f"shop#{i}", "title": "x" * self.h.TITLE, "kind": "quiet", "mark": f"quiet:{10 ** 12}",
                "first": 10 ** 12, "last": 10 ** 12, "ended": 10 ** 12, "end": "answered"} for i in range(self.h.HISTORY_MAX)]
        self.assertLess(len(json.dumps({"version": 1, "episodes": big})), self.h.BYTES)
        self.assertEqual(self.h.seen({"title": "t" * 500}, {"status": "working"})[2], "t" * self.h.TITLE)

    def test_written_only_when_it_changed(self):
        self.tick({"shop#1": "quiet:5"})
        with mock.patch.object(self.h, "_write") as write:
            self.tick({"shop#1": "quiet:5"})  # within LAST_MS: nothing new
        write.assert_not_called()

    def test_a_crash_between_the_two_files_counts_it_once(self):
        self.tick({"shop#1": "quiet:5"})
        real = self.h._write
        with mock.patch.object(self.h, "_write", side_effect=lambda p, d: real(p, d) if p == self.h.HISTORY else 1 / 0):
            with self.assertRaises(ZeroDivisionError):
                self.tick({}, {"shop#1": ("worked", None)})
        self.assertEqual(len(self.history()), 1)
        self.assertIn("shop#1", self.h.load_open(), "open.json wasn't written")
        self.tick({}, {"shop#1": ("worked", None)})
        self.assertEqual(len(self.history()), 1)
        self.assertEqual(self.h.load_open(), {})

    def test_a_torn_file_is_read_as_none(self):
        os.makedirs(os.path.dirname(self.h.HISTORY))
        for path in (self.h.HISTORY, self.h.OPEN):
            with open(path, "w") as f:
                f.write('{"version": 1, "episodes": [{"ke')
        self.assertEqual((self.h.load_history(), self.h.load_open()), ([], {}))
        self.tick({"shop#1": "quiet:5"})
        self.tick({}, {"shop#1": ("worked", None)})
        self.assertEqual(len(self.history()), 1)

    def test_switched_off_it_records_nothing(self):
        settings = os.path.join(self.tmp, "settings.json")
        with open(settings, "w") as f:
            json.dump({"everywhere": {"plugins_off": ["stalls"]}}, f)
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": settings}):
            self.assertIsNone(self.tick({"shop#1": "quiet:5"}))
        self.assertFalse(os.path.exists(os.path.dirname(self.h.OPEN)))

    def test_seen_reads_only_what_the_pass_has(self):
        seen = self.h.seen
        self.assertEqual(seen({"title": "A"}, {"status": "working"}), ("worked", None, "A"))
        self.assertEqual(seen({"archived": True}, {"status": "done"})[0], "archived")
        self.assertEqual([seen({}, {"status": s})[0] for s in ("needs", "ready", "merging", "done")],
                         ["waiting", "ready", "ready", "done"])
        self.assertEqual(seen({"wait": {"id": "w", "answer": {"at": 7}}}, {"status": "working"})[1], 7)
        self.assertEqual(seen({"ask": {"id": "a", "outcome": {"how": "settled", "at": 9}}}, {"status": "working"})[1], 9)
        self.assertEqual(seen({"ask": {"id": "a", "outcome": {"how": "replaced", "at": 9}}}, {"status": "working"})[1], None)
        self.assertEqual(seen({"ask": {"outcome": "odd"}, "wait": "odd"}, {"status": "working"})[1], None)


class Command(unittest.TestCase):
    """`shepherdr-task stalls`: read only, its summary from a fixture."""

    NOW = 100 * 24 * 60 * MIN

    def setUp(self):
        from shepherdr_task import stall_history as h
        self.h = h
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        folder = os.path.join(self.tmp, ".stall-view")
        os.makedirs(folder)
        for name, value in (("OPEN", os.path.join(folder, "open.json")), ("HISTORY", os.path.join(folder, "history.json")),
                            ("now", lambda: self.NOW)):
            p = mock.patch.object(h, name, value)
            p.start()
            self.addCleanup(p.stop)
        ago = lambda m: self.NOW - m * MIN
        ep = lambda key, kind, first, ended, end: {"key": key, "title": f"Task {key}", "kind": kind, "mark": f"{kind}:1",
                                                   "first": ago(first), "last": ago(ended), "ended": ago(ended), "end": end}
        self.fixture = [
            ep("shop#1", "quiet", 9 * 24 * 60, 9 * 24 * 60 - 30, "worked"),  # ended 9 days ago: not this week
            ep("shop#2", "quiet", 600, 590, "worked"),      # 10 min
            ep("shop#3", "quiet", 500, 470, "answered"),    # 30 min
            ep("shop#4", "late", 400, 340, "ready"),        # 60 min
            ep("blog#5", "quiet", 300, 180, "archived"),    # 120 min
            ep("blog#6", "late", 200, 195, "worked"),       # 5 min
            ep("blog#7", "quiet", 900, 100, "unseen"),      # 800 min, but how it ended isn't known
        ]
        with open(h.HISTORY, "w") as f:
            json.dump({"version": 1, "episodes": self.fixture}, f)
        with open(h.OPEN, "w") as f:
            json.dump({"version": 1, "open": {"shop#8": {"kind": "quiet", "mark": "quiet:1", "first": ago(240),
                                                         "last": ago(0), "title": "Task shop#8"}}}, f)

    def run_cli(self, *argv):
        import contextlib
        import io
        from shepherdr_task import cli
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["shepherdr-task", "stalls", *argv]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = cli.main()
        return code, out.getvalue()

    def test_its_summary(self):
        code, out = self.run_cli("--json")
        self.assertEqual(code, 0, out)
        s = json.loads(out)
        self.assertEqual(s["episodes"], 7)
        self.assertEqual(s["by_kind"], {"quiet": 5, "late": 2})
        self.assertEqual(s["by_end"], {"worked": 2, "answered": 1, "ready": 1, "archived": 1, "unseen": 1, "open": 1})
        # resolved: 10, 30, 60, 120, 5 min (unseen and open aren't)
        self.assertEqual((s["resolved"], s["median_ms"], s["longest_ms"]), (5, 30 * MIN, 120 * MIN))
        self.assertEqual([(e["key"], e["ms"] // MIN, e["end"]) for e in s["longest"]],
                         [("blog#7", 800, "unseen"), ("shop#8", 240, "open"), ("blog#5", 120, "archived"),
                          ("shop#4", 60, "ready"), ("shop#3", 30, "answered")])

    def test_since(self):
        s = json.loads(self.run_cli("--since", "10d", "--json")[1])
        self.assertEqual(s["episodes"], 8)
        s = json.loads(self.run_cli("--since", "4h", "--json")[1])
        self.assertEqual(sorted(e["key"] for e in s["longest"]), ["blog#5", "blog#6", "blog#7", "shop#8"])
        code, out = self.run_cli("--since", "a week")
        self.assertNotEqual(code, 0)
        self.assertIn("7d, 24h, 90m or 2w", out)

    def test_in_words(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0, out)
        self.assertIn("Stalls in the last 7d: 7 (5 quiet, 2 late)", out)
        self.assertIn("Time to resolve: median 30 min, longest 2 h (5 resolved)", out)
        self.assertIn("13 h 20 min  quiet  unseen        Task blog#7 (blog#7)", out)
        self.assertIn("still open", out)

    def test_read_only(self):
        before = {p: os.path.getmtime(p) for p in (self.h.HISTORY, self.h.OPEN)}
        with mock.patch.object(self.h, "_write", side_effect=AssertionError("wrote")):
            self.run_cli()
            self.run_cli("--json")
        self.assertEqual(before, {p: os.path.getmtime(p) for p in before})

    def test_an_open_one_no_pass_sees_any_more_stops_at_its_last_sighting(self):
        """Its list unread for days (its folder gone): it never grows as open, and leaves the window like an ended one."""
        ago = lambda m: self.NOW - m * MIN
        with open(self.h.OPEN, "w") as f:
            json.dump({"version": 1, "open": {"gone#1": {"kind": "quiet", "mark": "quiet:1", "first": ago(8 * 24 * 60 + 50),
                                                         "last": ago(8 * 24 * 60), "title": "Gone"}}}, f)
        s = json.loads(self.run_cli("--json")[1])
        self.assertNotIn("gone#1", [e["key"] for e in s["longest"]])
        s = json.loads(self.run_cli("--since", "9d", "--json")[1])
        [e] = [e for e in s["longest"] if e["key"] == "gone#1"]
        self.assertEqual((e["end"], e["ms"]), ("unseen", 50 * MIN))

    def test_nothing_yet(self):
        os.unlink(self.h.HISTORY)
        os.unlink(self.h.OPEN)
        self.assertIn("No stalls in the last 7d.", self.run_cli()[1])

    def test_switched_off(self):
        settings = os.path.join(self.tmp, "settings.json")
        with open(settings, "w") as f:
            json.dump({"everywhere": {"plugins_off": ["stalls"]}}, f)
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": settings}):
            self.assertEqual(json.loads(self.run_cli("--json")[1]), {"off": True})
            self.assertIn("The stall view is off", self.run_cli()[1])


def read_json(path):
    with open(path) as f:
        return json.load(f)


class Overdue(unittest.TestCase):
    """The overdue waits (dmalis/shepherdr#597, shepherdr_task/overdue.py): one row per wait, by its source and instance,
    since its own start time, with its recorded cause or none; read only from what Herdr already recorded."""

    def setUp(self):
        from shepherdr_task import overdue, news, reviewers, automations
        self.o = overdue
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.held = os.path.join(self.tmp, "held.json")
        self.rstate = os.path.join(self.tmp, "reviewers.json")
        # schedules switched off in one space's settings (starts_runs reads its space's: once a pass per space)
        self.asked_runs = []
        for target, name, value in ((news, "HELD", self.held), (reviewers, "STATE", self.rstate),
                                    (automations, "starts_runs", lambda s, a: self.asked_runs.append(a.get("space")) or a.get("space") != "off")):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(overdue._saw.clear)
        self.s = task_kit.Store([])

    def rows(self, t, v=None):
        return self.o.of_task(self.s, t, v or {})

    def test_a_stopped_task_is_one_row_since_its_stop_with_its_cause(self):
        t = {"id": 4, "title": "Fix login", "state": "running", "space": "sp1", "stopped_by": "limit", "stopped_at": 5000,
             "stopped_why": "Out of allowance: its plan's limit",
             "wait": {"id": "w1", "kind": "stopped", "first": 5100, "why": "x"}}
        self.assertEqual(self.rows(t), [{"id": "stopped:f#4:5000", "kind": "stopped", "since": 5000, "what": "Fix login",
                                         "cause": "Out of allowance: its plan's limit", "task": "f#4", "space": "sp1", "list": "f"}])
        # the person's own Stop, and No on its folder trust, are confirmed stops too: it waits for them to carry it on
        from shepherdr_task.agents import BY_YOU, NOT_TRUSTED
        for why in (BY_YOU, NOT_TRUSTED):
            [r] = self.rows({**t, "stopped_by": "you", "stopped_why": why, "wait": None})
            self.assertEqual((r["kind"], r["since"], r["cause"]), ("stopped", 5000, why))
        self.assertEqual(self.rows({**t, "state": "ready"})[0]["kind"], "waiting")
        # an old record with no stop time: no start time, so keep() takes when it first saw it
        self.assertIsNone(self.rows({**t, "stopped_at": None})[0]["since"])

    def test_an_open_wait_since_it_began_with_its_words_and_a_stock_one_without_a_cause(self):
        t = {"id": 5, "title": "Add search", "state": "running", "wait": {"id": "ab12", "kind": "attention", "first": 7000, "why": "Checks failed"}}
        [r] = self.rows(t)
        self.assertEqual((r["id"], r["kind"], r["since"], r["cause"]), ("wait:ab12", "waiting", 7000, "Checks failed"))
        t["wait"].update(kind="reply", why="Waits for a reply")
        self.assertIsNone(self.rows(t)[0]["cause"])
        t["wait"]["outcome"] = {"how": "moved-on", "at": 8000}
        self.assertEqual(self.rows(t), [])
        self.assertEqual(self.rows({**t, "archived": True, "wait": {"id": "x", "kind": "reply", "first": 1}}), [])

    def test_an_answered_or_settled_wait_is_no_row_and_a_newer_unanswered_one_is_its_own(self):
        from shepherdr_task.wait_record import settle_answered
        t = {"id": 7, "title": "Group the tasks", "state": "running",
             "wait": {"id": "w1", "gen": 1, "kind": "reply", "first": 7000, "why": "Which order?"}}
        self.assertEqual([r["id"] for r in self.rows(t)], ["wait:w1"])
        # its Assistant answers it (shepherdr-task answer): the record stays open until its agent is seen past it
        settle_answered(t["wait"], at=9000)
        self.assertIsNone(t["wait"].get("outcome"))
        self.assertEqual(self.rows(t), [])
        # settled with no answer (alert --settled) is quiet too
        t2 = {**t, "wait": {"id": "w2", "gen": 1, "kind": "reply", "first": 7000, "up": {"at": 8000, "what": "x", "lead": "w2", "settled": 8000}}}
        self.assertEqual(self.rows(t2), [])
        # a hand-up still standing on it is the person's card: its row stays
        t3 = {**t, "wait": {"id": "w3", "gen": 1, "kind": "reply", "first": 7000, "up": {"at": 8000, "what": "Pick one", "lead": "w3"}}}
        settle_answered(t3["wait"], at=9000)
        self.assertEqual([r["id"] for r in self.rows(t3)], ["wait:w3"])
        # a newer question, unanswered, is a wait of its own
        t["wait"] = {"id": "w4", "gen": 2, "kind": "reply", "first": 10000, "why": "And the colours?"}
        self.assertEqual([(r["id"], r["since"]) for r in self.rows(t)], [("wait:w4", 10000)])

    def test_a_task_waiting_on_another_projects_task_names_it(self):
        t = {"id": 6, "title": "Ship it", "state": "queued", "after_ext": [
            {"ref": "API-3", "machine": "vm", "title": "Add the API route", "state": "running", "since": 900},
            {"ref": "API-4", "folder": "/x", "state": "done"}]}
        [r] = self.rows(t)
        self.assertEqual((r["kind"], r["since"], r["cause"]), ("after", 900, 'after “Add the API route” on vm'))
        self.assertEqual(self.rows({**t, "state": "running"}), [])
        # each dependency its own wait, from its own time, named: a newer one listed first never hides the older one
        t["after_ext"].insert(0, {"ref": "API-9", "machine": "vm", "title": "New", "state": "todo", "since": 5000})
        self.assertEqual([(r["id"], r["since"], r["cause"]) for r in self.rows(t)], [
            ("after:f#6:vm:API-9", 5000, "after “New” on vm"),
            ("after:f#6:vm:API-3", 900, "after “Add the API route” on vm")])
        for x in t["after_ext"]:
            x["state"] = "done"
        self.assertEqual(self.rows(t), [])

    def test_a_due_run_its_gate_holds_and_none_paused_off_or_checked(self):
        runs = [{"task": "SHEP-9"}]
        self.s.data.update(tasks=[{"id": 9, "state": "running"}], automations=[
            {"id": 1, "title": "Checks", "checking": {"since": 100, "whys": [["time", None]]}},
            {"id": 2, "title": "Merges", "retry": {"at": 9e12, "whys": [], "first": 200}, "check_failing": {"since": 50, "message": "exit 2\nmore"}},
            {"id": 3, "title": "One at a time", "fold": True, "folded": {"since": 300, "whys": []}, "runs": runs},
            {"id": 9, "title": "Kept before", "retry": {"at": 9e12, "whys": []}, "check_failing": {"since": 50}},
            {"id": 4, "title": "Paused", "paused": True, "checking": {"since": 1}},
            {"id": 5, "title": "Off", "space": "off", "checking": {"since": 1}},
            {"id": 8, "title": "Off too", "space": "off", "retry": {"at": 1, "whys": []}, "check_failing": {"since": 1}},
            {"id": 6, "title": "Gap", "gap": 30, "spaced": {"since": 1, "whys": [["time", None]]}},
            {"id": 7, "title": "Found nothing", "check": "true", "runs": [{"nothing": "check", "at": 1}]}])
        rows = self.o.of_schedules(self.s)
        self.assertEqual([(r["id"], r["what"], r["since"], r["cause"], r.get("task")) for r in rows], [
            ("schedule:f:1:100", "Checks", 100, "its check is still running", None),
            ("schedule:f:2:200", "Merges", 200, "its check failed: exit 2", None),
            ("schedule:f:3:300", "One at a time", 300, "its last run is still open", "f#9"),
            # kept before its first wait was recorded: no start on record (merge shows when it was first seen)
            ("schedule:f:9:", "Kept before", None, "its check failed", None),
            # reasons its --gap after the last run holds: a due run waiting, its cause the gap
            ("schedule:f:6:1", "Gap", 1, "it waits out its gap after the last run (30 minutes)", None)])
        # its space's settings read once this pass, only for schedules a gate holds
        self.assertEqual(self.asked_runs, [None, "off"])

    def write_held(self, held):
        with open(self.held, "w") as f:
            json.dump(held, f)

    def test_held_messages_are_one_row_each_even_with_the_same_words_and_no_words_in_them(self):
        tasks = {"f#4": ("Fix login", "running", "sp1", False), "f#5": ("Old", "done", "sp1", False)}
        peer = '<shepherdr-assistant from="vm/t3" machine="vm" space="shop" can-reply="yes">Please look at the build</shepherdr-assistant>'
        self.write_held({"t1": [{"text": "same", "how": "news", "at": 50}, {"text": "same", "how": "news", "at": 50},
                                {"text": peer, "how": "news", "at": 60}],
                         "t2": [{"text": "a private note", "how": "send", "at": 70, "task": "f#4"}],
                         "t3": [{"text": "gone", "how": "send", "at": 80, "task": "f#5"}, {"text": "x", "at": 90, "task": "f#77"}]})
        self.o.saw("t1", {"labels": {"shepherdr.coordinator.space": "sp1"}}, "typing")
        rows = self.o.of_held(tasks)
        self.assertEqual([(r["kind"], r["what"], r["cause"], r.get("space")) for r in rows], [
            ("held", "A message for an Assistant", "the person is writing to it", "sp1"),
            ("held", "A message for an Assistant", "the person is writing to it", "sp1"),
            # a request's subject: the first line of its words (task "Handoff rows say what")
            ("ask", "Please look at the build", "the person is writing to it", "sp1"),
            ("held", "A message for Fix login", "its agent stopped: kept for its next agent", "sp1")])
        ids = [r["id"] for r in rows]
        self.assertEqual(len(set(ids)), 4)
        self.assertTrue(all(i.startswith(f"held:{a}:{at}:") for i, (a, at) in zip(ids, (("t1", 50), ("t1", 50), ("t1", 60), ("t2", 70)))))
        text = json.dumps(rows)
        for words in ("same", "a private note", "shepherdr-assistant"):
            self.assertNotIn(words, text)
        # nothing saw what holds them (an older pass, or none): no cause
        self.o._saw.clear()
        self.assertIsNone(self.o.of_held(tasks)[0]["cause"])

    def test_a_request_is_one_row_by_its_id_with_its_subject_who_asked_and_its_kept_cause(self):
        """Task "Handoff rows say what": a request names a safe subject (the first line of its words, no markup, at
        most SUBJECT characters), the space and task that asked; two copies of one request are one row; what held_pass
        kept on it is its cause in any process, also after a restart."""
        from shepherdr_task import machines
        tasks = {"g#7": ("Fix the uninstall call flood", "running", "sp9", False)}
        attrs = lambda text: {"from": "t1b", "machine": "vm", "space": "globerush", "can-reply": "yes", "task": "g#7",
                              "id": machines.request_id_of("t1b", "shepherdr-dev", text)}
        one = "\n\n## <b>Uninstall</b> calls flood the log &amp; more\nsecond line, never shown"
        two = "x" * 200
        m1, m2 = machines._peer_message(attrs(one), one), machines._peer_message(attrs(two), two)
        self.write_held({"t1": [{"text": m1, "how": "news", "at": 60, "id": "a", "held_why": "busy"},
                                {"text": m2, "how": "news", "at": 61, "id": "b"}],
                         "t2": [{"text": m1, "how": "news", "at": 62, "id": "c"}]})
        rows = self.o.of_held(tasks)
        self.assertEqual([(r["id"], r["what"], r["cause"], r["from"], r.get("by")) for r in rows], [
            (f"ask:{machines.request_id_of('t1b', 'shepherdr-dev', one)}", "Uninstall calls flood the log & more",
             "its agent is busy", "globerush", "Fix the uninstall call flood"),
            (f"ask:{machines.request_id_of('t1b', 'shepherdr-dev', two)}", "x" * 79 + "\u2026", None, "globerush",
             "Fix the uninstall call flood")])
        self.assertNotIn("second line", json.dumps(rows))
        # what this pass saw wins over what an earlier one kept
        self.o.saw("t1", {}, "typing")
        self.assertEqual(self.o.of_held(tasks)[0]["cause"], "the person is writing to it")

    def test_the_stall_rules_settings_says_are_news_own(self):
        """Settings › Plugins › Stalls (service/next.ts) says a working task shows after 20 minutes with nothing
        happening, or once past its estimate by as much again, at least 20 minutes: news.py's rules."""
        import inspect
        from shepherdr_task import news
        self.assertEqual(news.QUIET_MS, 20 * 60000)
        self.assertIn("gone > eta + max(eta, 20)", inspect.getsource(news.stall_of))

    def test_a_held_message_keeps_its_key_when_another_of_the_same_time_clears(self):
        # news.hold's id: two the same, held at the same moment, each keep their own
        same = {"text": "same", "how": "news", "at": 50}
        self.write_held({"t1": [{**same, "id": "a1"}, {**same, "id": "b2"}]})
        self.assertEqual([r["id"] for r in self.o.of_held({})], ["held:t1:a1:0", "held:t1:b2:0"])
        self.write_held({"t1": [{**same, "id": "b2"}]})
        self.assertEqual([r["id"] for r in self.o.of_held({})], ["held:t1:b2:0"])
        # one held before ids: its time and words' digest
        self.write_held({"t1": [{"text": "first", "how": "news", "at": 50}, {"text": "second", "how": "news", "at": 50}]})
        second = self.o.of_held({})[1]["id"]
        self.write_held({"t1": [{"text": "second", "how": "news", "at": 50}]})
        self.assertEqual([r["id"] for r in self.o.of_held({})], [second])

    def test_an_agent_back_at_its_shell_says_so_and_never_a_restart(self):
        self.write_held({"t1": [{"text": "hi", "how": "news", "at": 50}]})
        self.o.saw("t1", {"labels": {"shepherdr.coordinator.space": "sp1"}}, "shell")
        self.assertEqual(self.o.of_held({})[0]["cause"], "its agent exited: nothing is typed into its shell")
        self.assertFalse(any("restart" in w or "starting" in w for w in self.o.HELD_WHY.values()))

    def test_switched_off_it_reads_nothing(self):
        settings = os.path.join(self.tmp, "settings.json")
        with open(settings, "w") as f:
            json.dump({"everywhere": {"plugins_off": ["stalls"]}}, f)
        self.write_held({"t1": [{"text": "hi", "how": "news", "at": 50}]})
        self.s.data.update(automations=[{"id": 1, "checking": {"since": 1}}])
        read = []
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": settings}), \
                mock.patch.object(self.o, "of_task", lambda *a: read.append("task") or []), \
                mock.patch.object(self.o, "of_held", lambda *a: read.append("held") or []), \
                mock.patch.object(self.o, "of_reviewers", lambda *a: read.append("reviewers") or []):
            f = self.o.Found(full=True)
            f.seen(self.s, {"id": 1})
            f.task(self.s, {"id": 1, "state": "running", "stopped_by": "error"}, {})
            f.schedules(self.s)
            f.machine()
        self.assertEqual((read, f.rows, f.tasks, self.asked_runs), ([], {}, {}, []))

    def test_a_reviewer_on_its_start_screen_with_its_reason_and_none_for_a_screen_nobody_places(self):
        with open(self.rstate, "w") as f:
            json.dump({"t5": {"asked": "startup", "asked_at": 400, "task": "f#4", "asked_why": "Codex needs you to sign in",
                              "screen": "Sign in with ChatGPT secret words", "since": 999},
                       "t6": {"asked": "screen", "name": "x-review", "screen": "? Trust hooks"},
                       "t7": {"asked": "startup", "told": "frozen"}, "t8": {"since": 1, "screen": "Working"}}, f)
        rows = self.o.of_reviewers({"f#4": ("Fix login", "running", "sp1", False)})
        self.assertEqual([(r["id"], r["since"], r["what"], r["cause"]) for r in rows], [
            ("reviewer:t5:400", 400, "The reviewer of Fix login", "Codex needs you to sign in"),
            ("reviewer:t6:", None, "Reviewer x-review", None)])
        self.assertNotIn("secret", json.dumps(rows))
        self.assertNotIn("Trust hooks", json.dumps(rows))

    def test_a_row_with_no_start_time_counts_from_when_it_was_first_seen_and_keeps_it(self):
        f = self.o.Found(full=True)
        f.add([self.o.row("stopped:f#4:", "stopped", None, "Fix login", None, "f#4", None, "f")])
        first = self.o.merge({}, f, {"f"}, set(), 1000)
        self.assertEqual((first["stopped:f#4:"]["since"], first["stopped:f#4:"]["observed"]), (1000, True))
        self.assertEqual(self.o.merge(first, f, {"f"}, set(), 5000)["stopped:f#4:"]["since"], 1000)

    def test_a_pass_over_one_folder_keeps_the_rest_and_a_full_one_drops_what_cleared(self):
        old = {"a": {"id": "a", "list": "f", "since": 1}, "b": {"id": "b", "list": "g", "since": 2},
               "c": {"id": "c", "since": 3}, "d": {"id": "d", "kind": "stopped", "list": "f", "task": "f#2", "since": 4},
               "e": {"id": "e", "kind": "held", "list": "f", "task": "f#2", "since": 5},
               "r": {"id": "r", "kind": "reviewer", "list": "f", "task": "f#2", "since": 6}}
        self.assertEqual(sorted(self.o.merge(old, self.o.Found(full=False), {"f"}, {"f#2"}, 9)), ["b", "c", "d"])
        self.assertEqual(sorted(self.o.merge(old, self.o.Found(full=True), {"f", "g"}, set(), 9)), [])
        # a full pass that no longer reads a list (its project removed) keeps none of its waits, however often it runs;
        # a task herdr-core couldn't be asked about keeps its own waits, never a message its queue let go or a
        # reviewer its watch saw clear (their own files say: their rows are found again this pass, or are gone)
        self.assertEqual(sorted(self.o.merge(old, self.o.Found(full=True), {"f"}, {"f#2"}, 9)), ["d"])

    def test_the_whole_file_stays_under_its_bound_at_most_stalls_and_waits(self):
        path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        f = self.o.Found(full=True)
        # two spaces, every wait of the second newer than any of the first's
        f.add([self.o.row(f"held:t{i}:{i}:0" + "x" * 300, "held", i + 1 + 1000 * (i % 2), "w" * 900, "\u00e9" * 900,
                          f"slug-{i}#{i}", "s" * 150 + str(i % 2) + "s" * 150, "l" * 50) for i in range(120)])
        with mock.patch.object(stalls, "STALLS", path), mock.patch.object(stalls, "now", lambda: 10 ** 6), \
                mock.patch.object(stalls, "WAITS", os.path.join(self.tmp, ".stall-view", "waits.json")):
            stalls.keep({f"shop#{i}": (f"quiet:{i}", "x" * 1000) for i in range(stalls.MAX)}, {"shop"}, set(), f)
            got = stalls.load(waits=True)
        # every stall, and as many waits as fit: each space keeps its oldest (the most overdue), the same number, and
        # counts the newest it gave way on its last row
        self.assertEqual(len(got[0]), stalls.MAX)
        self.assertTrue(0 < len(got[2]) < 120)
        by = {}
        for w in got[2].values():
            by.setdefault(w["space"][150], []).append(w)
        self.assertEqual(sorted(by), ["0", "1"])
        self.assertEqual(len(by["0"]), len(by["1"]))
        for sp, ws in by.items():
            self.assertEqual([w["since"] for w in ws], [i + 1 + 1000 * int(sp) for i in range(0 + int(sp), 2 * len(ws), 2)])
            self.assertEqual([w.get("more") for w in ws], [None] * (len(ws) - 1) + [60 - len(ws)])
        self.assertLessEqual(os.path.getsize(path), stalls.BYTES)
        self.assertTrue(all(len(w["space"]) <= self.o.WORDS and len(w["id"]) <= 160 for w in got[2].values()))

    def test_one_busy_space_never_hides_another(self):
        rows = {f"w{i}": {"id": f"w{i}", "since": i, "space": "busy"} for i in range(1, 50)}
        rows["shop"] = {"id": "shop", "since": 999, "space": "shop"}
        out = self.o.bounded(rows, 20)
        self.assertEqual(len(out), 21)
        self.assertIn("shop", out)
        self.assertEqual((out["w20"]["more"], out["shop"].get("more")), (29, None))
        # bounded again (a smaller file) adds what it gives way to the count
        again = self.o.bounded(out, 10)
        self.assertEqual((again["w10"]["more"], len(again)), (39, 11))

    def overdue_cmd(self, at, space=None, json_out=False, off=False):
        import argparse
        import contextlib
        import io
        out = io.StringIO()
        with mock.patch.object(self.o, "now", lambda: at), mock.patch("shepherdr_task.base.plugin_off", lambda p: off), \
                contextlib.redirect_stdout(out):
            self.o.cmd_overdue(argparse.Namespace(space=space, json=json_out))
        return out.getvalue()

    def test_past_the_apps_bound_every_overdue_wait_is_in_herdr_task_overdue(self):
        """51 overdue held messages in one space: the app's file keeps the oldest 50 and counts 1, and `shepherdr-task
        overdue`, the command its overflow line names, lists all 51, the 51st too; a wait not due yet is in neither."""
        path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        waits = os.path.join(self.tmp, ".stall-view", "waits.json")
        at = 10 ** 12
        f = self.o.Found(full=True)
        f.add([self.o.row(f"held:t{i}:1:0", "held", at - (60 - i) * 60000, f"Message {i}", None, None, "shop", "f")
               for i in range(51)])
        f.add([self.o.row("after:f#3::vm:API-1", "after", at - 10 * 60000, "Not due", None, "f#3", "shop", "f")])
        with mock.patch.object(stalls, "STALLS", path), mock.patch.object(stalls, "WAITS", waits), \
                mock.patch.object(stalls, "now", lambda: at):
            stalls.keep({}, {"f"}, set(), f)
            kept = stalls.load(waits=True)[2]
            held = sorted((v for v in kept.values() if v["kind"] == "held"), key=lambda v: v["since"])
            self.assertEqual((len(held), held[-1].get("more"), held[-1]["what"]), (50, 1, "Message 49"))
            text = self.overdue_cmd(at + 60000)
            listed = json.loads(self.overdue_cmd(at + 60000, json_out=True))["waits"]
        self.assertEqual([w["what"] for w in listed], [f"Message {i}" for i in range(51)])
        self.assertIn("Message 50", text)
        self.assertIn("51 overdue waits, oldest first:", text)
        self.assertIn("cause unknown", text)
        self.assertNotIn("Not due", text)

    def test_the_count_past_the_bound_is_only_of_waits_already_overdue(self):
        """50 held messages 6 minutes old and one 1 minute old: the page counts none past its 50 (the command lists 50);
        once the newest is 5 minutes old too, the next pass counts it, and the command lists it."""
        path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        waits = os.path.join(self.tmp, ".stall-view", "waits.json")
        at = 10 ** 12
        f = self.o.Found(full=True)
        f.add([self.o.row(f"held:t{i}:1:0", "held", at - 6 * 60000 - i, f"Message {i}", None, None, "shop", "f") for i in range(50)])
        f.add([self.o.row("held:t99:1:0", "held", at - 60000, "The newest", None, None, "shop", "f")])
        clock = [at]
        with mock.patch.object(stalls, "STALLS", path), mock.patch.object(stalls, "WAITS", waits), \
                mock.patch.object(stalls, "now", lambda: clock[0]):
            stalls.keep({}, {"f"}, set(), f)
            counted = sum(v.get("more") or 0 for v in stalls.load(waits=True)[2].values())
            self.assertEqual((counted, len(json.loads(self.overdue_cmd(at, json_out=True))["waits"])), (0, 50))
            clock[0] = at + 4 * 60000
            self.assertTrue(stalls.keep({}, {"f"}, set(), f), "a wait crossing its limit past the bound is a change")
            counted = sum(v.get("more") or 0 for v in stalls.load(waits=True)[2].values())
            listed = json.loads(self.overdue_cmd(clock[0], json_out=True))["waits"]
        self.assertEqual((counted, len(listed), listed[-1]["what"]), (1, 51, "The newest"))

    def test_a_failed_full_list_never_holds_up_the_apps(self):
        """waits.json can't be written (a full disk, a quota): stalls.json is still saved, with its stalls and its
        bounded waits, the old full list stays as it was, and the pass says what failed."""
        path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        waits = os.path.join(self.tmp, ".stall-view", "waits.json")
        stalls.write(waits, json.dumps({"version": 1, "at": 5, "waits": {"old": {"id": "old", "kind": "held", "since": 1}}}))
        f = self.o.Found(full=True)
        f.add([self.o.row("held:t1:1:0", "held", 10 ** 12 - 600000, "A message", None, None, "shop", "f")])
        real = stalls.write

        def full_disk(p, text):
            if p == waits:
                raise OSError(122, "Disk quota exceeded")
            real(p, text)

        with mock.patch.object(stalls, "STALLS", path), mock.patch.object(stalls, "WAITS", waits), \
                mock.patch.object(stalls, "now", lambda: 10 ** 12), mock.patch.object(stalls, "write", full_disk):
            self.assertTrue(stalls.keep({"shop#3": ("quiet:1", "went quiet")}, {"f"}, set(), f))
            got = stalls.load(waits=True)
            self.assertEqual((list(got[0]), got[1], list(got[2])), (["shop#3"], 10 ** 12, ["held:t1:1:0"]))
            self.assertEqual(stalls.load_all(), ({"old": {"id": "old", "kind": "held", "since": 1}}, 5))
        self.assertIn("Disk quota exceeded", f.error)

    def test_herdr_task_overdue_says_when_it_is_off_stale_or_empty(self):
        waits = os.path.join(self.tmp, ".stall-view", "waits.json")
        with mock.patch.object(stalls, "WAITS", waits):
            self.assertIn("is off", self.overdue_cmd(1, off=True))
            self.assertIn("Nothing kept yet", self.overdue_cmd(1))
            stalls.write(waits, json.dumps({"version": 1, "at": 1000, "waits": {}}))
            self.assertEqual(self.overdue_cmd(2000).strip(), "No overdue waits.")
            self.assertIn("Not saved lately", self.overdue_cmd(1000 + 3 * stalls.FRESH_MS + 1))

    def test_the_commands_limits_are_the_apps(self):
        """overdue.LIMITS (shepherdr-task overdue) is service/stalls.ts LIMITS, in minutes."""
        import re
        with open(os.path.join(ROOT, "service", "stalls.ts")) as fh:
            ts = fh.read()
        block = ts[ts.index("export const LIMITS"):]
        block = block[:block.index("};")]
        theirs = {}
        for kind, n, ms in re.findall(r"(\w+): (\d+)(?: \* ([\d_]+))?", block):
            theirs[kind] = int(n) * int(ms.replace("_", "")) // 60_000 if ms else int(n)
        # quiet and late are a Working task's stalls (stalls.json's own), not waits this keeps
        self.assertEqual({k: v for k, v in theirs.items() if k not in ("quiet", "late")}, self.o.LIMITS)

    def test_waits_not_due_yet_never_crowd_out_another_kinds(self):
        """The service applies each kind's limit after: older waits of a kind with a longer one (another project's task,
        20 minutes) never take the place of a held message past its 5 minutes, in the same space."""
        rows = {f"a{i}": {"id": f"a{i}", "kind": "after", "since": i, "space": "shop"} for i in range(1, 80)}
        rows["held"] = {"id": "held", "kind": "held", "since": 500, "space": "shop"}
        out = self.o.bounded(rows, self.o.PER)
        self.assertIn("held", out)
        self.assertEqual((len(out), out[f"a{self.o.PER}"]["more"], self.o.PER), (self.o.PER + 1, 79 - self.o.PER, 50))

    def test_a_file_from_before_the_waits_reads_and_none_kept_writes_no_key(self):
        path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as fh:
            json.dump({"version": 1, "at": 5, "stalls": {}}, fh)
        with mock.patch.object(stalls, "STALLS", path), mock.patch.object(stalls, "WAITS", os.path.join(self.tmp, ".stall-view", "waits.json")):
            self.assertEqual(stalls.load(waits=True), ({}, 5, {}))
            stalls.keep({}, {"shop"}, set(), self.o.Found(full=True))
            with open(path) as fh:
                self.assertNotIn("waits", json.load(fh))

    def test_a_reviewers_watch_keeps_since_when_for_which_task_and_why_never_its_screen(self):
        w = test_task_review_ledger.ReviewerThatNeverAnswers("tick")
        w.setUp()
        self.addCleanup(w.doCleanups)
        w.reviewer("t5")
        w.screens["t5"] = task_kit.CODEX_TRUST_SCREEN
        w.tick(5)
        at = w.clock[0]
        w.tick(60)
        with open(w.rv.STATE) as f:
            seen = json.load(f)["t5"]
        self.assertEqual((seen["asked"], seen["asked_at"], seen["task"]), ("startup", at, "dev-shop#1"))
        self.assertTrue(seen["asked_why"])

    def test_a_dependency_keeps_its_since_when_set_again(self):
        from shepherdr_task import queues
        s = task_kit.Store([{"id": 1, "title": "A"}])
        t = s.data["tasks"][0]
        clock = [1000]
        with mock.patch.object(queues, "ext_state", lambda x: "todo"), mock.patch.object(queues, "now", lambda: clock[0]):
            queues.set_after(s, t, [], [{"ref": "API-3", "machine": "vm"}])
            clock[0] = 9000
            queues.set_after(s, t, [], [{"ref": "API-3", "machine": "vm"}, {"ref": "API-4", "machine": "vm"}])
        self.assertEqual([x["since"] for x in t["after_ext"]], [1000, 9000])


class OverdueInNews(unittest.TestCase):
    """news_pass keeps the waits it read beside the stalls; a failure there never stops the news."""
    setUp = test_task_needs.AcceptCommandNews.setUp
    keep_here = InNews.keep_here

    def run_pass(self, **task):
        self.task.update(state="running", merged=False, **task)
        v = {"status": "needs", "needs": "stopped", "why": "Agent stopped"}
        with mock.patch.object(self.news, "live_agents", return_value=[]), mock.patch.object(self.news, "task_agents", return_value=([], [])), \
                mock.patch.object(self.news, "view", lambda s, t, live=None, helpers=(): dict(v)), \
                mock.patch.object(self.news.wait_record, "track", lambda *a, **k: (False, None)):
            report = {}
            self.news.news_pass(report)
            return report

    def saved(self, path):
        with open(path) as f:
            return json.load(f)

    def test_a_stopped_task_is_kept_as_a_wait_and_goes_once_it_runs_again(self):
        path = self.keep_here()
        self.run_pass(stopped_by="error", stopped_at=4242, stopped_why="Its agent exited")
        [(rid, w)] = self.saved(path)["waits"].items()
        self.assertEqual((w["kind"], w["since"], w["cause"], w["what"]), ("stopped", 4242, "Its agent exited", "Test databases"))
        self.task.pop("stopped_by")
        self.run_pass()
        self.assertNotIn("waits", self.saved(path))

    def test_a_failure_reading_a_wait_never_stops_the_news_or_the_stalls(self):
        path = self.keep_here()
        from shepherdr_task import overdue
        with mock.patch.object(overdue, "of_task", side_effect=ValueError("bad record")):
            report = self.run_pass(stopped_by="error", stopped_at=1)
        self.assertEqual(report.get("waits_error"), "bad record")
        self.assertNotIn("stalls_error", report)
        self.assertIn("stalls", self.saved(path))

    def test_what_holds_a_held_message_is_seen_by_the_held_pass(self):
        from shepherdr_task import overdue
        with open(self.news.HELD, "w") as f:
            json.dump({"asst-1": [{"text": "hello", "how": "news", "at": 1}]}, f)
        with mock.patch.object(self.news, "front", lambda k: "agent"), mock.patch.object(self.news, "typing", lambda a, k=None: True), \
                mock.patch.object(overdue, "_saw", {}) as saw:
            self.news.held_pass({})
            self.assertEqual(saw["asst-1"]["why"], "typing")

    def test_a_held_message_whose_agent_is_back_at_its_shell_keeps_its_space_and_cause(self):
        from shepherdr_task import overdue, revive
        with open(self.news.HELD, "w") as f:
            json.dump({"asst-1": [{"text": "hello", "how": "news", "at": self.news.now()}]}, f)
        k = {"address": "asst-1", "labels": {"shepherdr.coordinator.space": "sp1"}}
        # what it saw: its shell in front, for an Assistant too (its restart may wait on its cooldown, or fail; one
        # that works takes the messages with it, so no row)
        for assistant, why, restarts in ((True, "shell", 1), (False, "shell", 0)):
            started = []
            with mock.patch.object(self.news, "front", lambda k: "shell"), mock.patch.object(self.news, "hc_json", lambda *a: k), \
                    mock.patch.object(self.news, "is_assistant", lambda k, a=assistant: a), \
                    mock.patch.object(revive, "restart_assistant", lambda *a: started.append(a)), \
                    mock.patch.object(overdue, "_saw", {}) as saw, mock.patch.object(overdue, "_off", [False]):
                self.news.held_pass({})
                self.assertEqual((saw["asst-1"]["why"], saw["asst-1"]["space"], len(started)), (why, "sp1", restarts))
        self.assertEqual(overdue.HELD_WHY["shell"], "its agent exited: nothing is typed into its shell")
        # switched off, it keeps nothing
        with mock.patch.object(overdue, "_saw", {}) as saw, mock.patch.object(overdue, "_off", [True]):
            overdue.saw("asst-1", k, "typing")
            self.assertEqual(saw, {})
        # a delivery pass on its own (no news pass read the switch yet): it reads it once, and keeps nothing while off
        asked = []
        with mock.patch.object(overdue, "_saw", {}) as saw, mock.patch.object(overdue, "_off", [None]), \
                mock.patch("shepherdr_task.base.plugin_off", lambda p: asked.append(p) or True):
            overdue.saw("asst-1", k, "typing")
            overdue.saw("asst-2", k, "typing")
            self.assertEqual((saw, asked), ({}, ["stalls"]))

    def test_one_request_is_held_once_and_leaves_once_delivered(self):
        """Task "Handoff rows say what": a request is one message by its request id. Held again for the same agent it is
        the one already waiting; held for another (its space's Assistant started again) only there; delivered (a
        resend that went, or held_pass) no copy stays."""
        from shepherdr_task import machines
        text = "Please look at the build"
        msg = machines._peer_message({"from": "t1b", "space": "globerush", "id": machines.request_id_of("t1b", "sd", text)}, text)
        held = lambda: read_json(self.news.HELD)
        self.assertEqual(self.news.request_id(msg), machines.request_id_of("t1b", "sd", text))
        self.assertIsNone(self.news.request_id("plain words"))
        self.news.hold("asst-1", msg, "news")
        self.news.hold("asst-1", msg, "news")
        self.news.hold("asst-1", "another message", "news")
        self.assertEqual([x["text"] for x in held()["asst-1"]], [msg, "another message"])
        self.news.hold("asst-2", msg, "news")
        self.assertEqual(({a: [x["text"] for x in v] for a, v in held().items()}), {"asst-1": ["another message"], "asst-2": [msg]})
        # a resend that went straight in
        with mock.patch.object(self.news, "hc_json", lambda *a: {"state": "live"}), mock.patch.object(self.news, "front", lambda k: "agent"), \
                mock.patch.object(self.news, "typing", lambda a, k=None: None), mock.patch.object(self.news, "codex_busy", lambda k: False), \
                mock.patch.object(self.news, "waits_for_news", lambda k: False), mock.patch.object(self.news, "news_send", lambda *a, **kw: True), \
                mock.patch("shepherdr_task.answer_first.answer_held", lambda a: False), mock.patch("shepherdr_task.send_gate.held", lambda k: None):
            self.assertEqual(self.news.send_or_hold("asst-3", msg, "news"), "sent")
        self.assertEqual(list(held()), ["asst-1"])

    def test_a_held_pass_keeps_what_held_a_message_on_it(self):
        """What held_pass saw holding a message is kept on it, for the overdue list in another process."""
        with open(self.news.HELD, "w") as f:
            json.dump({"asst-1": [{"text": "hello", "how": "news", "at": self.news.now()}]}, f)
        with mock.patch.object(self.news, "front", lambda k: "agent"), mock.patch.object(self.news, "hc_json", lambda *a: {"state": "live"}), \
                mock.patch.object(self.news, "typing", lambda a, k=None: "input"):
            self.news.held_pass({})
        self.assertEqual(read_json(self.news.HELD)["asst-1"][0]["held_why"], "typing")

    def test_a_held_message_has_its_own_id(self):
        self.news.hold("asst-1", "same")
        self.news.hold("asst-1", "same")
        with open(self.news.HELD) as f:
            ids = [x["id"] for x in json.load(f)["asst-1"]]
        self.assertEqual((len(set(ids)), [len(i) for i in ids]), (2, [12, 12]))


class HeldWords(unittest.TestCase):
    def test_the_apps_words_are_the_syncs_own(self):
        from sync import gate
        with open(os.path.join(ROOT, "test", "stalls-held-words.json")) as f:
            cases = json.load(f)
        for c in cases:
            with self.subTest(c["words"]):
                words = gate.held_words(c["rec"])
                words = words[len("Held: "):] if words.startswith("Held: ") else words
                self.assertEqual(words.rstrip("."), c["words"])


class OverdueSchedule(unittest.TestCase):
    """dmalis/shepherdr#597: a blocked schedule run's age through the real gate and check (schedule_gate.gate and
    settle, real `sh -c` checks, a fake clock: test_task_schedules.ScheduleCheck's): as old as its reasons, through retries, and a new
    run's wait never takes an older outage's age."""
    setUp, round, due, schedule = test_task_schedules.ScheduleCheck.setUp, test_task_schedules.ScheduleCheck.round, test_task_schedules.ScheduleCheck.due, test_task_schedules.ScheduleCheck.schedule
    run_cmd, tick_at, task, auto = test_task_schedules.ScheduleCheck.run_cmd, test_task_schedules.ScheduleCheck.tick_at, test_task_schedules.ScheduleCheck.task, test_task_schedules.ScheduleCheck.auto
    add = test_task_schedules.ScheduleCheck.add

    def overdue(self):
        from shepherdr_task import overdue
        with self.store_mod.Store(self.store_mod.locate(self.folder), write=False) as s, \
                mock.patch.object(self.au, "starts_runs", lambda s, a: True):
            return [(r["since"], r["cause"]) for r in overdue.of_schedules(s)]

    def test_a_runs_wait_starts_with_its_reasons_and_ends_with_its_run(self):
        # the gate's own clock is the round's too (ScheduleCheck fakes the scheduler's)
        p = mock.patch.object(self.gate, "now", lambda: self.clock)
        p.start()
        self.addCleanup(p.stop)
        _, monday = self.due("no-such-check-command-597")
        self.round(monday)
        self.assertEqual((len(self.started), self.overdue()), (1, []), "the first failure starts the run anyway")
        self.assertTrue(self.schedule()["check_failing"]["since"])
        tuesday = self.schedule()["next_run"] + 1000
        self.round(tuesday)  # the same outage, a day on: this run's reasons wait for the check's retry
        a = self.schedule()
        self.assertEqual((len(self.started), a["retry"]["first"]), (1, tuesday))
        self.assertEqual([s for s, _ in self.overdue()], [tuesday], "as old as its own reasons, not the outage")
        self.round(a["retry"]["at"] + 1000)  # checked again, still failing: the same wait
        self.assertEqual([s for s, _ in self.overdue()], [tuesday])
        self.auto("edit", id="1", check="echo go")
        self.round(self.schedule()["retry"]["at"] + 1000)
        self.assertEqual((len(self.started), self.overdue()), (2, []), "its run started: no wait")
        a = self.schedule()
        self.assertNotIn("first", str(a.get("checking")) + str(a.get("retry")))

    def test_reasons_folded_behind_an_open_run_keep_their_age_through_its_check(self):
        """One run at a time (--fold) and a check: reasons that waited 40 minutes behind an open run are as old when the
        run closes and their check starts; the next reasons, after a run took these, are a wait of their own."""
        from shepherdr_task import overdue
        self.auto("add", title="Install", prompt="Install it.", when="every 30 minutes", fold=True, check="echo go")
        jobs = []
        for p in (mock.patch.object(self.gate, "now", lambda: self.clock), mock.patch.object(self.gate, "job", lambda s, a, r: jobs.append(a["id"]))):
            p.start()
            self.addCleanup(p.stop)

        def gate(at, open_run, whys):
            self.clock = at
            with self.store_mod.Store(self.store_mod.locate(self.folder)) as s, \
                    mock.patch.object(self.gate, "run_open", lambda s, a: open_run), \
                    mock.patch.object(self.au, "starts_runs", lambda s, a: True):
                a = s.data["automations"][0]
                self.gate.gate(s, a, whys, {"fired": []})
                return [(r["id"].replace(s.slug, "app"), r["since"]) for r in overdue.of_schedules(s)]

        t = 10 ** 12
        self.assertEqual(gate(t, True, [("every 30 minutes", None)]), [("schedule:app:1:%d" % t, t)])
        self.assertEqual(gate(t + 30 * 60000, True, [("every 30 minutes", None)]), [("schedule:app:1:%d" % t, t)])
        # the run closes 40 minutes in: its check starts, the same wait, as old
        self.assertEqual(gate(t + 40 * 60000, False, []), [("schedule:app:1:%d" % t, t)])
        self.assertEqual((jobs, self.schedule()["checking"]["first"]), ([1], t))
        # a run took them (its check found work); the next reasons are a new wait from their own time
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0].pop("checking")
            s.dirty = True
        later = t + 50 * 60000
        self.assertEqual(gate(later, True, [("every 30 minutes", None)]), [("schedule:app:1:%d" % later, later)])

    def test_reasons_folded_then_spaced_by_a_gap_keep_their_age_through_its_check(self):
        """--fold, --gap 90 and a check: reasons folded at minute 30 stay one wait, as old, when the run closes at
        minute 60 and the gap holds them (listed, its gap the cause), and when the gap ends and their check starts at
        minute 90."""
        from shepherdr_task import overdue
        self.auto("add", title="Install", prompt="Install it.", when="every 30 minutes", fold=True, gap="90", check="echo go")
        jobs = []
        for p in (mock.patch.object(self.gate, "now", lambda: self.clock), mock.patch.object(self.au, "now", lambda: self.clock),
                  mock.patch.object(self.gate, "job", lambda s, a, r: jobs.append(a["id"]))):
            p.start()
            self.addCleanup(p.stop)
        t = 10 ** 12
        with self.store_mod.Store(self.store_mod.locate(self.folder)) as s:
            s.data["automations"][0]["last_run"] = t  # the open run started at minute 0: its gap ends at minute 90
            s.dirty = True

        def gate(minute, open_run, whys):
            self.clock = t + minute * 60000
            with self.store_mod.Store(self.store_mod.locate(self.folder)) as s, \
                    mock.patch.object(self.gate, "run_open", lambda s, a: open_run), \
                    mock.patch.object(self.au, "starts_runs", lambda s, a: True):
                a = s.data["automations"][0]
                self.gate.gate(s, a, whys, {"fired": []})
                return [(r["id"].replace(s.slug, "app"), r["since"], r["cause"]) for r in overdue.of_schedules(s)]

        at = t + 30 * 60000
        wait = "schedule:app:1:%d" % at
        self.assertEqual(gate(30, True, [("every 30 minutes", None)]), [(wait, at, "its last run is still open")])
        # the run closes at minute 60: the gap holds them, the same wait, as old
        gap = "it waits out its gap after the last run (90 minutes)"
        self.assertEqual(gate(60, False, []), [(wait, at, gap)])
        self.assertEqual(gate(75, False, [("every 30 minutes", None)]), [(wait, at, gap)])
        self.assertEqual(jobs, [])
        # the gap ends at minute 90: their check starts, still the same wait
        self.assertEqual(gate(90, False, []), [(wait, at, "its check is still running")])
        self.assertEqual((jobs, self.schedule()["checking"]["first"]), ([1], at))


if __name__ == "__main__":
    unittest.main()
