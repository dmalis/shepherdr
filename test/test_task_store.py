"""The task store's interface (layer 5, docs/specs/layers/5-the-task-store.md): tasks, find, change and archive, the
same table over both adapters (the JSON files on a scratch store, and test/memory_ports.py's MemoryLists), and what
only the files can show: a read that needs nothing writable, two writers that can't interleave, the one lock and the
one write (durable.Lock, durable.write)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import multiprocessing
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import durable, store, task_store  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from memory_ports import MemoryLists  # noqa: E402

SHOP = [{"id": 1, "title": "Fix login", "state": "running"},
        {"id": 2, "title": "Old work", "state": "done", "archived": 5, "archived_by": "you"},
        {"id": 3, "title": "Next", "state": "todo"}]
BLOG = [{"id": 1, "title": "Write post", "state": "ready"}]


class Table:
    """The interface's behaviour, the same for each adapter: setUp makes `self.storage` holding the two lists above,
    SHOP (prefix SHOP, folder self.shop) and BLOG (prefix BLOG, folder self.blog)."""

    def test_tasks_lists_each_lists_tasks_but_those_set_aside(self):
        self.assertEqual(sorted(t["ref"] for t in task_store.tasks(storage=self.storage)), ["BLOG-1", "SHOP-1", "SHOP-3"])
        self.assertEqual([t["title"] for t in task_store.tasks(self.shop, storage=self.storage)], ["Fix login", "Next"])
        self.assertEqual([t["ref"] for t in task_store.tasks(self.shop, storage=self.storage, archived=True)],
                         ["SHOP-1", "SHOP-2", "SHOP-3"])
        self.assertEqual({t["folder"] for t in task_store.tasks(self.blog, storage=self.storage)}, {self.blog})

    def test_find_finds_a_task_set_aside_too(self):
        self.assertEqual(task_store.find("SHOP-2", self.storage)["title"], "Old work")
        self.assertEqual(task_store.find("blog-1", self.storage)["state"], "ready")
        self.assertIsNone(task_store.find("SHOP-9", self.storage))
        self.assertIsNone(task_store.find("NONE-1", self.storage))
        with self.assertRaises(Fail):
            task_store.find("2", self.storage)   # a key names its list

    def test_change_saves_and_returns_the_task_as_saved(self):
        got = task_store.change("SHOP-3", lambda t: t.update(state="queued"), self.storage)
        self.assertEqual((got["ref"], got["state"]), ("SHOP-3", "queued"))
        self.assertEqual(task_store.find("SHOP-3", self.storage)["state"], "queued")
        got["state"] = "done"   # a copy: changing it changes nothing
        self.assertEqual(task_store.find("SHOP-3", self.storage)["state"], "queued")
        self.assertEqual(task_store.find("SHOP-1", self.storage)["state"], "running", "the other tasks as they were")

    def test_a_change_that_fails_saves_nothing(self):
        def half(t):
            t["state"] = "done"
            raise ValueError("stopped halfway")
        with self.assertRaises(ValueError):
            task_store.change("SHOP-1", half, self.storage)
        self.assertEqual(task_store.find("SHOP-1", self.storage)["state"], "running")
        with self.assertRaises(Fail):
            task_store.change("SHOP-9", lambda t: t.update(state="done"), self.storage)

    def test_a_refusal_the_store_would_save_on_keeps_nothing_of_the_change(self):
        class Refused(Fail):
            save_store = True   # as launch_gate.Refused: the store saves what the command changed on purpose

        def refuse(t):
            t["title"] = "overwritten"
            raise Refused("no")
        with self.assertRaises(Refused):
            task_store.change("SHOP-1", refuse, self.storage)
        self.assertEqual(task_store.find("SHOP-1", self.storage)["title"], "Fix login")

    def test_a_busy_list_refuses_the_change_and_keeps_the_list(self):
        with self.held("SHOP"):
            with self.assertRaises(store.Busy) as e:
                task_store.change("SHOP-1", lambda t: t.update(state="done"), self.storage, wait=0.3)
        self.assertIn("Not saved: busy", str(e.exception))
        self.assertEqual(task_store.find("SHOP-1", self.storage)["state"], "running")
        task_store.change("SHOP-1", lambda t: t.update(state="done"), self.storage)   # free again: it goes through
        self.assertEqual(task_store.find("SHOP-1", self.storage)["state"], "done")

    def test_a_save_that_fails_is_refused_with_words_and_the_list_kept(self):
        with self.failing_save():
            with self.assertRaises(durable.NotSaved) as e:
                task_store.change("BLOG-1", lambda t: t.update(state="done"), self.storage)
        self.assertTrue(str(e.exception).startswith("Not saved"))
        self.assertEqual(task_store.find("BLOG-1", self.storage)["state"], "ready")

    def test_archive_sets_a_task_aside_and_find_still_finds_it(self):
        got = task_store.archive("SHOP-3", self.storage)
        self.assertEqual(got["archived_by"], "you")
        self.assertNotIn("SHOP-3", [t["ref"] for t in task_store.tasks(storage=self.storage)])
        self.assertEqual(task_store.find("SHOP-3", self.storage)["title"], "Next")
        first = got["archived"]
        self.assertEqual(task_store.archive("SHOP-3", self.storage)["archived"], first, "archived once, its time kept")


class InMemory(Table, unittest.TestCase):
    def setUp(self):
        self.shop, self.blog = "/w/shop", "/w/blog"
        self.storage = MemoryLists([{"folder": self.shop, "prefix": "SHOP", "tasks": SHOP},
                                    {"folder": self.blog, "prefix": "BLOG", "tasks": BLOG}])

    def held(self, prefix):
        test = self

        class Held:
            def __enter__(self):
                test.storage.busy.add(prefix)

            def __exit__(self, *_):
                test.storage.busy.discard(prefix)
        return Held()

    def failing_save(self):
        return mock.patch.object(self.storage, "fail_save", True)


def seed(root, name, tasks):
    """A plain folder `name` under root with a task list holding `tasks` (its prefix the folder's own) -> its folder."""
    folder = os.path.join(root, name)
    os.makedirs(folder)
    with store.Store(store.locate(folder)) as s:
        s.data["tasks"] = json.loads(json.dumps(tasks))
        s.data["next"] = max(t["id"] for t in tasks) + 1
    return folder


class Files(Table, unittest.TestCase):
    """The real adapter on a scratch store: what a change saves is on disk, through store.Store."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.tasks_dir = os.path.join(self.root, "tasks")
        p = mock.patch.object(store, "STORE", self.tasks_dir)
        p.start()
        self.addCleanup(p.stop)
        self.shop, self.blog = seed(self.root, "shop", SHOP), seed(self.root, "blog", BLOG)
        self.storage = task_store.JsonFiles()
        self.addCleanup(lambda: os.chmod(self.tasks_dir, 0o755))

    def path(self, prefix):
        return next(p for p in store.store_files() if store.read_list(p).get("prefix") == prefix)

    def held(self, prefix):
        return durable.Lock(store.lock_path(self.path(prefix)))   # another writer's own open of the lock

    def failing_save(self):
        def step(name, path):
            if name == "replace":
                raise OSError(5, "Input/output error")
        return mock.patch.object(durable, "step", step)

    def test_a_change_is_on_disk_with_its_confirmed_revision(self):
        before = store.read_list(self.path("SHOP"))
        task_store.change("SHOP-1", lambda t: t.update(state="ready"), self.storage)
        after = store.read_list(self.path("SHOP"))
        self.assertEqual([t["state"] for t in after["tasks"]], ["ready", "done", "todo"])
        self.assertEqual(after["revision"], before["revision"] + 1)

    def test_a_key_two_lists_hold_is_refused_and_both_kept(self):
        """Two lists given one key at once (each picked it under its own lock): neither is changed through it."""
        p = self.path("BLOG")
        d = store.read_list(p)
        d["prefix"], d["tasks"][0]["title"] = "SHOP", "Blog's own"
        store.write_list(p, d)
        with self.assertRaises(Fail) as e:
            task_store.change("SHOP-1", lambda t: t.update(title="overwritten"), self.storage)
        self.assertIn("2 task lists", str(e.exception))
        with self.assertRaises(Fail):
            task_store.find("SHOP-1", self.storage)
        titles = sorted(t["title"] for t in task_store.tasks(storage=self.storage) if t["ref"] == "SHOP-1")
        self.assertEqual(titles, ["Blog's own", "Fix login"])

    def test_reads_take_no_lock_and_need_nothing_writable(self):
        """AGENTS.md's read-only sandbox check: a store folder nobody may write to, its lock files gone."""
        if os.geteuid() == 0:
            self.skipTest("root writes anywhere")
        for n in os.listdir(self.tasks_dir):
            if n.endswith(".lock"):
                os.remove(os.path.join(self.tasks_dir, n))
        os.chmod(self.tasks_dir, stat.S_IRUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
        with self.held_elsewhere():
            self.assertEqual(len(task_store.tasks(storage=self.storage)), 3)
            self.assertEqual(task_store.find("SHOP-2", self.storage)["title"], "Old work")
        self.assertFalse([n for n in os.listdir(self.tasks_dir) if n.endswith(".lock")], "no lock file made by a read")
        with self.assertRaises(Fail) as e:
            task_store.change("SHOP-1", lambda t: t.update(state="done"), self.storage)
        self.assertIn("read-only", str(e.exception))

    def held_elsewhere(self):
        """Nothing is held: a read that took a lock would make one, which the folder refuses."""
        return mock.patch.object(durable.Lock, "take", side_effect=AssertionError("a read took a lock"))

    def test_two_writers_never_interleave(self):
        """Two processes each add 1 to a task's count 15 times, through change(): every one is kept."""
        task_store.change("SHOP-1", lambda t: t.update(n=0), self.storage)
        ctx = multiprocessing.get_context("fork")
        ps = [ctx.Process(target=_bump, args=(self.tasks_dir, "SHOP-1", 15)) for _ in range(2)]
        for p in ps:
            p.start()
        for p in ps:
            p.join(60)
            self.assertEqual(p.exitcode, 0)
        self.assertEqual(task_store.find("SHOP-1", self.storage)["n"], 30)


def _bump(tasks_dir, ref, times):
    with mock.patch.object(store, "STORE", tasks_dir), open(os.devnull, "w") as null, mock.patch("sys.stdout", null):
        for _ in range(times):
            def add(t):
                n = t["n"]
                time.sleep(0.002)   # a read and a write apart: an unlocked pair would lose some
                t["n"] = n + 1
            task_store.change(ref, add, task_store.JsonFiles())


def read(p):
    with open(p) as f:
        return json.load(f)


class OneLockOneWrite(unittest.TestCase):
    """durable.Lock and durable.write: what every file shepherdr-task keeps is locked and replaced with."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.lock = os.path.join(self.dir, "sub", ".x.lock")

    def test_a_held_lock_refuses_a_second_at_once_or_after_its_wait(self):
        with durable.Lock(self.lock) as a:
            self.assertTrue(a.held)
            with durable.Lock(self.lock, wait=0) as b:
                self.assertFalse(b.held)
            t0 = time.time()
            with durable.Lock(self.lock, wait=0.5) as c:
                self.assertFalse(c.held)
            self.assertGreaterEqual(time.time() - t0, 0.45)
        with durable.Lock(self.lock, wait=0) as d:
            self.assertTrue(d.held, "free once the first let go")

    def test_release_and_take_again(self):
        a = durable.Lock(self.lock)
        a.release()
        with durable.Lock(self.lock, wait=0) as b:
            self.assertTrue(b.held)
            self.assertFalse(a.take(0))
        self.assertTrue(a.take())
        a.close()

    def test_a_write_is_whole_or_not_at_all(self):
        p = os.path.join(self.dir, "r.json")
        durable.write_json(p, {"a": 1}, indent=1)
        self.assertEqual(read(p), {"a": 1})
        with mock.patch("os.replace", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                durable.write(p, "half")
        self.assertEqual(read(p), {"a": 1}, "the old file as it was")
        self.assertEqual(os.listdir(self.dir), ["r.json"], "no temp file left behind")

    def test_private_and_kept_modes(self):
        p = os.path.join(self.dir, "secret.json")
        durable.write(p, "{}", private=True, sync=True)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        os.chmod(p, 0o640)
        durable.write(p, "[]", keep_mode=True)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o640)


if __name__ == "__main__":
    unittest.main()
