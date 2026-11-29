"""The quiet stall view's one record in herdr-task (dmalis/shepherdr#488): news_pass keeps the stalls stall_of() already
found in `.stall-view/stalls.json`, atomically, bounded, and a failure there never stops the news. Plus the held words' parity:
the app's (service/stalls.ts heldWords) are the sync's own (fork/sync/gate.py held_words)."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import test_herdr_task as th

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, th.BIN)
sys.path.insert(0, os.path.join(ROOT, "fork"))

from herdr_task import stalls  # noqa: E402


class Keep(unittest.TestCase):
    """keep() alone, on a throwaway file."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        self.unpatched = stalls.STALLS
        for name, value in (("STALLS", self.path), ("now", lambda: self.clock)):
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
        with mock.patch.dict(os.environ, {"HERDR_TASK_SETTINGS": settings}):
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
        from herdr_task.store import slug_of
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
    setUp = th.AcceptCommandNews.setUp

    def keep_here(self):
        path = os.path.join(self.tmp, ".stall-view", "stalls.json")
        p = mock.patch.object(stalls, "STALLS", path)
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
        from herdr_task import stall_history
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
        from herdr_task import stall_history as h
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
        """An idle worker with background work can be archived (herdr-task archive) and still read quiet."""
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
        with mock.patch.dict(os.environ, {"HERDR_TASK_SETTINGS": settings}):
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
    """`herdr-task stalls`: read only, its summary from a fixture."""

    NOW = 100 * 24 * 60 * MIN

    def setUp(self):
        from herdr_task import stall_history as h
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
        from herdr_task import cli
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["herdr-task", "stalls", *argv]), contextlib.redirect_stdout(out), \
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
        with mock.patch.dict(os.environ, {"HERDR_TASK_SETTINGS": settings}):
            self.assertEqual(json.loads(self.run_cli("--json")[1]), {"off": True})
            self.assertIn("The stall view is off", self.run_cli()[1])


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


if __name__ == "__main__":
    unittest.main()
