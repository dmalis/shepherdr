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
        with mock.patch.object(self.news, "live_agents", return_value=[]), \
                mock.patch.object(self.news, "view", lambda s, t, live=None: dict(v)), \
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
