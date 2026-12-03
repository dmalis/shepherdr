"""The fenced rollback's down steps (tools/sync/down.py; docs/specs/layers/5b-the-owner.md, "The wiring"): on a
populated throwaway store whose owner accepted writes, the down step is staged, counted by the older tag's own reader,
journalled and swapped under the fence; a crash between two swaps is finished before any writer starts. The real
shepherdr_task (this tree's) is the installed code; the older tag is a small package whose reader knows no archive,
as the install tags before the archive read."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)
import importlib  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from sync import down  # noqa: E402
from shepherdr_task import owner, scheduler, store, task_store  # noqa: E402
from harness import short_dir  # noqa: E402

OLD_STORE = '''import json


def read_list(p):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def is_task_list(d):
    return isinstance(d, dict) and isinstance(d.get("folder"), str) and isinstance(d.get("tasks"), list)
'''


def mod(name):
    return importlib.import_module("shepherdr_task." + name)


def done(n):
    return {"id": n, "title": f"Run {n}", "state": "done", "done_at": 1, "archived": 1, "merged": True, "prompt": "x" * 500}


def seed(root, name, tasks):
    folder = os.path.join(root, name)
    os.makedirs(folder)
    with store.Store(store.locate(folder)) as s:
        s.data["tasks"] = json.loads(json.dumps(tasks))
        s.data["next"] = max(t["id"] for t in tasks) + 1
    return folder


def old_package(at):
    """The older tag's code: its store reads a list file alone (no archive) -> its bin folder."""
    b = os.path.join(at, "mods", "tasks", "bin")
    os.makedirs(os.path.join(b, "shepherdr_task"))
    open(os.path.join(b, "shepherdr_task", "__init__.py"), "w").close()
    with open(os.path.join(b, "shepherdr_task", "store.py"), "w") as f:
        f.write(OLD_STORE)
    return b


class Scratch(unittest.TestCase):
    """A scratch store holding two lists whose archives hold most of their tasks, the owner serving it with its
    switch on, and a write it accepted."""

    def setUp(self):
        self.root = short_dir("dn")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.tasks_dir = os.path.join(self.root, "t")
        self.settings = os.path.join(self.root, "settings.json")
        with open(self.settings, "w") as f:
            json.dump({"everywhere": {"plugins_on": ["task-archive", "task-owner"]}}, f)
        for p in (mock.patch.object(store, "STORE", self.tasks_dir), mock.patch.object(store, "ARCHIVE_READY", True),
                  mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": self.settings,
                                               "SHEPHERDR_TASK_SYNC_TOP": self.root}),
                  mock.patch.object(owner, "SERVING", None), mock.patch.object(owner, "_woken", True),
                  mock.patch.object(down, "layout_at", lambda repo, sha: 1)):
            p.start()
            self.addCleanup(p.stop)
        self.shop = seed(self.root, "shop", [done(n) for n in range(1, 31)] + [{"id": 31, "title": "Open", "state": "todo"}])
        self.blog = seed(self.root, "blog", [done(1), done(2), {"id": 3, "title": "Draft", "state": "todo"}])
        for f in (self.shop, self.blog):
            with store.Store(store.locate(f)) as s:
                s.data["touched"] = 1      # a save: the archived Done tasks leave for the archive
        srv = owner.serve()
        self.addCleanup(srv.close)
        task_store.archive("SHOP-31")      # the owner accepts a write
        srv.close()
        self.old = old_package(os.path.join(self.root, "old"))
        self.stops = []

    def reader(self, folder):
        return down.read_with(self.old, "shepherdr_task", folder)

    def stop(self):
        self.stops.append(sorted(os.listdir(self.tasks_dir)))

    def lists(self):
        return {os.path.basename(p): store.read_list(p) for p in store.list_paths() if store.is_task_list(store.read_list(p))}

    def everything(self):
        """Every task the installed code reads, list and archive: {list name: sorted refs}."""
        return {n: sorted(t["id"] for t in d["tasks"] + store.set_aside_tasks(os.path.join(self.tasks_dir, n), d))
                for n, d in self.lists().items()}

    def run_down(self, **kw):
        return down.run(mod, None, "b" * 40, kw.pop("stop", self.stop), reader=kw.pop("reader", self.reader), **kw)


class Rollback(Scratch):

    def test_the_rollback_after_writes_takes_every_task_to_the_older_reader(self):
        self.assertTrue(all(d.get("archive") for d in self.lists().values()), "the store holds archives")
        before, census = self.everything(), down.live_census(store)
        self.assertEqual(task_store.find("SHOP-31")["archived"] is not None, True)
        out = self.run_down()
        self.assertEqual(out, {"lists": 2, "tasks": 34})
        self.assertEqual(len(self.stops), 1, "every writer stopped once, before anything was staged")
        for d in self.lists().values():
            self.assertNotIn("archive", d)
        self.assertEqual(self.reader(self.tasks_dir), census, "the older tag's reader reads every task")
        self.assertEqual(self.everything(), before)
        self.assertTrue(owner.fenced(), "the fence stays up until the tag has changed")
        self.assertTrue(down.journal(mod)[-1].get("done"))
        down.finish(mod)
        self.assertIsNone(owner.fenced())
        self.assertEqual(down.journal(mod), [])
        self.assertFalse(os.path.exists(owner.state_path(down.STAGED)))

    def test_a_layout_with_no_down_step_is_said_before_anything_is_fenced(self):
        with mock.patch.object(store, "DOWN", {}), self.assertRaisesRegex(down.Stopped, "has no down step"):
            self.run_down()
        self.assertIsNone(owner.fenced())
        self.assertEqual(self.stops, [])

    def test_with_nothing_to_fold_the_rollback_is_todays(self):
        for p in store.list_paths():
            store.fold_archive(p)
        with mock.patch.object(store, "ARCHIVE_READY", False):
            self.assertIsNone(self.run_down())
        self.assertIsNone(owner.fenced())
        self.assertEqual(self.stops, [])

    def test_a_tag_that_reads_this_layout_needs_no_down_step(self):
        with mock.patch.object(down, "layout_at", lambda repo, sha: store.LAYOUT):
            self.assertIsNone(self.run_down())
        self.assertEqual(self.stops, [])

    def test_a_writer_that_wont_stop_stops_the_rollback_with_nothing_moved(self):
        before = self.lists()

        def stuck():
            raise down.Stopped("the owner (pid 4242) didn't stop")
        with self.assertRaises(down.Stopped) as e:
            self.run_down(stop=stuck)
        self.assertFalse(e.exception.moved)
        self.assertEqual(self.lists(), before)
        self.assertIsNone(owner.fenced(), "nothing moved: the fence is lifted again")

    def test_a_reader_that_counts_otherwise_stops_before_any_swap(self):
        before = self.lists()
        with self.assertRaisesRegex(down.Stopped, "doesn't read") as e:
            self.run_down(reader=lambda folder: {})
        self.assertFalse(e.exception.moved)
        self.assertEqual(self.lists(), before)
        self.assertIsNone(owner.fenced())

    def test_a_schedule_saved_while_its_list_is_staged_is_never_lost(self):
        """The review's blocker: a save landing between the list's copy and its checksum was swapped over. The list is
        staged under its lock from the bytes it checksums, so the save waits, lands after, and stops the swap."""
        import threading
        real, saver = store.archive_file, []

        def save_schedule():
            with mock.patch.object(owner, "fenced", lambda: None):
                with store.Store(store.locate(self.shop)) as s:
                    s.data["automations"] = [{"id": "a1", "title": "confirmed schedule"}]

        def staging(path, d):
            if not saver and os.path.dirname(path) == self.tasks_dir and "shop" in os.path.basename(path):
                saver.append(threading.Thread(target=save_schedule))
                saver[0].start()
                saver[0].join(0.5)      # it waits on the list's lock (the fix), or lands now (the bug)
            return real(path, d)
        with mock.patch.object(store, "archive_file", staging), self.assertRaisesRegex(down.Stopped, "changed after"):
            self.run_down()
        saver[0].join(5)
        shop = next(d for n, d in self.lists().items() if "shop" in n)
        self.assertEqual(shop.get("automations"), [{"id": "a1", "title": "confirmed schedule"}])

    def test_a_list_written_after_staging_is_never_swapped_over(self):
        def write_meanwhile(folder):
            got = self.reader(folder)
            if folder != self.tasks_dir:
                with mock.patch.object(owner, "fenced", lambda: None):
                    with store.Store(store.locate(self.shop)) as s:
                        s.data["tasks"].append({"id": 99, "title": "Late", "state": "todo"})
            return got
        with self.assertRaisesRegex(down.Stopped, "changed after it was staged"):
            self.run_down(reader=write_meanwhile)
        self.assertIn(99, self.everything()[next(n for n in self.lists() if "shop" in n)], "the late write is kept")
        self.assertTrue(owner.fenced(), "the person looks: the fence stays")


class Crash(Scratch):
    """A crash mid-rollback: the fence holds (no writer starts), and the next run finishes what the journal names."""

    def assert_fenced_and_no_start(self):
        calls = []
        with mock.patch.object(scheduler, "hc_json", lambda *a: None), \
                mock.patch.object(scheduler, "run", lambda c, **kw: calls.append(c)), \
                mock.patch("shepherdr_task.home.main_here", lambda: True):
            out = scheduler.ensure_scheduler(quiet=True)
        self.assertEqual((out["started"], calls), (False, []))
        self.assertIn("rollback", out["note"])

    def crash_at(self, n):
        """The swap's rename dies at its n-th call (1: the first list's swap)."""
        real, seen = os.replace, []

        def replace(a, b):
            seen.append(a)
            if len(seen) == n:
                raise KeyboardInterrupt("the machine went down")
            return real(a, b)
        return mock.patch.object(down, "_move", replace)

    def test_a_crash_between_two_swaps_is_finished_before_any_writer_starts(self):
        census, before = down.live_census(store), self.everything()
        with self.crash_at(2), self.assertRaises(KeyboardInterrupt):
            self.run_down()
        lines = down.journal(mod)
        self.assertEqual([x.get("swapped") for x in lines if "swapped" in x], [sorted(census)[0]])
        self.assert_fenced_and_no_start()
        self.assertEqual(self.everything(), before, "half-swapped, the installed code still reads every task")
        self.assertEqual(self.run_down(), {"lists": 2, "tasks": 34})
        self.assertEqual(self.reader(self.tasks_dir), census)
        down.finish(mod)
        self.assertIsNone(owner.fenced())

    def test_a_crash_after_a_rename_before_its_journal_line_is_only_marked(self):
        census = down.live_census(store)
        real = down._log

        def dies(m, rec):
            if rec.get("swapped"):
                raise KeyboardInterrupt("down after the rename")
            return real(m, rec)
        with mock.patch.object(down, "_log", dies), self.assertRaises(KeyboardInterrupt):
            self.run_down()
        self.assertEqual(self.run_down(), {"lists": 2, "tasks": 34})
        self.assertEqual(self.reader(self.tasks_dir), census)

    def test_a_crash_before_any_swap_is_staged_again(self):
        census = down.live_census(store)
        with self.crash_at(1), self.assertRaises(KeyboardInterrupt):
            self.run_down()
        self.assertFalse([x for x in down.journal(mod) if "swapped" in x])
        self.assert_fenced_and_no_start()
        self.assertEqual(self.run_down(), {"lists": 2, "tasks": 34})
        self.assertEqual(self.reader(self.tasks_dir), census)


class FromGit(unittest.TestCase):
    """A tag's layout and its own reader come from the install folder's git."""

    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="dn-git-")
        self.addCleanup(shutil.rmtree, self.repo, True)
        env = {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T",
               "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_NOSYSTEM": "1"}
        self.git = lambda *a: subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True, text=True,
                                             env={**os.environ, **env}).stdout.strip()
        self.git("init", "-q")
        old_package(self.repo)
        self.commit("old")

    def commit(self, words):
        self.git("add", "-A")
        self.git("commit", "-qm", words)
        return self.git("rev-parse", "HEAD")

    def test_a_tags_layout(self):
        old = self.git("rev-parse", "HEAD")
        path = os.path.join(self.repo, "mods", "tasks", "bin", "shepherdr_task", "store.py")
        with open(path, "a") as f:
            f.write("\n\ndef read_archive(path, d):\n    return {}\n")
        archive = self.commit("the archive")
        with open(path, "a") as f:
            f.write("\nLAYOUT = 3   # a later one\n")
        later = self.commit("a later layout")
        self.assertEqual([down.layout_at(self.repo, s) for s in (old, archive, later)], [1, 2, 3])
        self.assertEqual(down.layout_at(ROOT, "HEAD"), store.LAYOUT)

    def test_the_tags_own_reader_from_git(self):
        folder = tempfile.mkdtemp(prefix="dn-store-")
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "shop.json"), "w") as f:
            json.dump({"folder": "/x/shop", "tasks": [{"id": 2}, {"id": 1}], "archive": ".archive-0123456789ab.jsonl"}, f)
        with open(os.path.join(folder, ".news.json"), "w") as f:
            json.dump([], f)
        tmp = tempfile.mkdtemp(prefix="dn-bin-")
        self.addCleanup(shutil.rmtree, tmp, True)
        b, pkg = down.target_bin(self.repo, "HEAD", tmp)
        self.assertEqual(down.read_with(b, pkg, folder), {"shop.json": down.census([{"id": 1}, {"id": 2}])})


if __name__ == "__main__":
    unittest.main()
