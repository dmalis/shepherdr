"""The task store's interface (layer 5, docs/specs/layers/5-the-task-store.md): tasks, find, change and archive, the
same table over both adapters (the JSON files on a scratch store, and test/memory_ports.py's MemoryLists), and what
only the files can show: a read that needs nothing writable, two writers that can't interleave, the one lock and the
one write (durable.Lock, durable.write)."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import contextlib
import copy
import io
import json
import multiprocessing
import os
import shutil
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import durable, settings, store, task_store  # noqa: E402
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


    def test_a_task_in_the_archive_file_is_listed_found_and_changed_back_in_its_list(self):
        """A record set aside out of the live list (the archive part) reads as before, and a change to it puts it back:
        the live list wins."""
        self.set_aside("SHOP", {"id": 7, "title": "Long done", "state": "done", "archived": 1, "merged": True})
        self.assertNotIn("SHOP-7", [t["ref"] for t in task_store.tasks(storage=self.storage)])
        self.assertIn("SHOP-7", [t["ref"] for t in task_store.tasks(self.shop, storage=self.storage, archived=True)])
        self.assertEqual(task_store.find("SHOP-7", self.storage)["title"], "Long done")
        got = task_store.change("SHOP-7", lambda t: t.update(title="Renamed"), self.storage)
        self.assertEqual(got["title"], "Renamed")
        self.assertEqual(task_store.find("SHOP-7", self.storage)["title"], "Renamed")
        self.assertEqual([t["ref"] for t in task_store.tasks(self.shop, storage=self.storage, archived=True)].count("SHOP-7"), 1)

    def test_a_list_from_before_prefixes_reads_by_its_folders_own_key(self):
        self.drop_prefix("BLOG")
        refs = [t["ref"] for t in task_store.tasks(self.blog, storage=self.storage)]
        self.assertEqual(refs, [store.auto_prefix(os.path.basename(self.blog)) + "-1"])


class InMemory(Table, unittest.TestCase):
    def setUp(self):
        self.shop, self.blog = "/w/shop", "/w/blog"
        self.storage = MemoryLists([{"folder": self.shop, "prefix": "SHOP", "tasks": SHOP},
                                    {"folder": self.blog, "prefix": "BLOG", "tasks": BLOG}])

    def set_aside(self, prefix, record):
        self.storage.out.setdefault(prefix, {})[record["id"]] = copy.deepcopy(record)

    def drop_prefix(self, prefix):
        self.storage.data[prefix].pop("prefix")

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
        archive_off_unless_asked(self, self.root)
        self.shop, self.blog = seed(self.root, "shop", SHOP), seed(self.root, "blog", BLOG)
        self.storage = task_store.JsonFiles()
        self.addCleanup(lambda: os.chmod(self.tasks_dir, 0o755))

    def path(self, prefix):
        return next(p for p in store.store_files() if store.read_list(p).get("prefix") == prefix)

    def set_aside(self, prefix, record):
        with archive_on(self.root):
            folder = self.shop if prefix == "SHOP" else self.blog
            with store.Store(store.locate(folder)) as s:
                s.data["tasks"].append(dict(record, archived=1))
                s.data["next"] = max(s.data["next"], record["id"] + 1)
        self.assertNotIn(record["id"], [t["id"] for t in store.read_list(self.path(prefix))["tasks"]], "set aside")

    def drop_prefix(self, prefix):
        p = self.path(prefix)
        d = store.read_list(p)
        d.pop("prefix")
        store.write_list(p, d)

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


@contextlib.contextmanager
def archive_on(root, on=True, ready=True):
    """The layer's switch (Settings › Plugins › Task archive: on unless everywhere.plugins_off names it), on or off, for
    what runs inside; ready: its precondition met (store.ARCHIVE_READY: the rollback runs the down step)."""
    path = os.path.join(root, "settings-on.json" if on else "settings-off.json")
    with open(path, "w") as f:
        json.dump({"everywhere": {"plugins_off": [] if on else ["task-archive"]}}, f)
    with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": path}), mock.patch.object(store, "ARCHIVE_READY", ready):
        yield


def archive_off_unless_asked(test, root):
    """Every test here starts with the Task archive switched off, so a save sets nothing aside unless the test says so
    (archive_on): the switch is on by default (#1140), and a seeded list holds Done tasks archived long ago."""
    path = os.path.join(root, "settings-default.json")
    with open(path, "w") as f:
        json.dump({"everywhere": {"plugins_off": ["task-archive"]}}, f)
    p = mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": path})
    p.start()
    test.addCleanup(p.stop)


def done(n, at=1, **more):
    """A done task, archived at `at` (ms; 1: long ago), with a long brief as real runs have."""
    return {"id": n, "title": f"Run {n}", "state": "done", "done_at": at, "archived": at, "merged": True,
            "prompt": "x" * 2000, **more}


class Scratch(unittest.TestCase):
    """A scratch store (store.STORE patched) and folders under one root."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.tasks_dir = os.path.join(self.root, "tasks")
        p = mock.patch.object(store, "STORE", self.tasks_dir)
        p.start()
        self.addCleanup(p.stop)
        archive_off_unless_asked(self, self.root)

    def path(self, folder):
        return next(p for p in store.store_files() if store.read_list(p)["folder"] == os.path.realpath(folder))

    def live_ids(self, folder):
        return [t["id"] for t in store.read_list(self.path(folder))["tasks"]]

    def save(self, folder, fn=None):
        with store.Store(store.locate(folder)) as s:
            if fn:
                fn(s)
        return s


class Archive(Scratch):
    """Archived Done tasks leave the live list for its archive file (JSON Lines, beside it) behind the layer's switch,
    and every reader still finds each (#821, redone narrowly; #826's review's failure cases)."""

    def test_with_the_switch_off_set_aside_tasks_stay_in_the_live_list(self):
        """The old behaviour, pinned: off (the default), an archived Done task keeps its whole record in the list."""
        shop = seed(self.root, "shop", [done(n) for n in range(1, 6)])
        with archive_on(self.root, on=False):
            self.save(shop, lambda s: s.data["tasks"][0].update(title="touched"))
        self.assertEqual(self.live_ids(shop), [1, 2, 3, 4, 5])
        self.assertFalse([n for n in os.listdir(self.tasks_dir) if n.endswith(".jsonl")], "no archive file")

    def test_the_switch_does_nothing_before_the_rollback_runs_the_down_step(self):
        """Its precondition (the Assistant, 2026-12-03): switched on in the settings file, nothing moves while the
        install step's rollback can't run fold_archive (store.ARCHIVE_READY, held False before #1140)."""
        shop = seed(self.root, "shop", [done(1), done(2)])
        with archive_on(self.root, ready=False):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [1, 2])

    def test_a_write_whose_sync_failed_is_written_again_before_the_task_leaves(self):
        """The bytes reached the file but weren't confirmed: the task stays, and the next save writes it again past the
        committed end, never counting on the unconfirmed copy."""
        shop = seed(self.root, "shop", [done(1), done(2)])
        real = durable._write_all

        def written_then_failed(fd, data):
            real(fd, data)
            raise OSError(5, "Input/output error")
        with archive_on(self.root):
            with mock.patch.object(durable, "_write_all", written_then_failed):
                self.save(shop, lambda s: s.data.update(touched=1))
            self.assertEqual(self.live_ids(shop), [1, 2])
            self.save(shop, lambda s: s.data.update(touched=2))
        self.assertEqual(self.live_ids(shop), [])
        d = store.read_list(self.path(shop))
        with open(os.path.join(self.tasks_dir, d["archive"]), "rb") as f:
            body = f.read()
        self.assertEqual(len(body), d["archive_len"], "the unconfirmed copy cut, then written once")
        self.assertEqual([json.loads(x)["task"]["id"] for x in body.splitlines()], [1, 2])
        self.assertEqual(task_store.find("SHOP-2")["title"], "Run 2")

    def test_a_refused_save_of_a_task_set_aside_keeps_its_last_saved_record(self):
        shop = seed(self.root, "shop", [done(1)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))

            def step(name, path):
                if name == "replace":
                    raise OSError(5, "Input/output error")
            with mock.patch.object(durable, "step", step), self.assertRaises(durable.NotSaved):
                self.save(shop, lambda s: s.find("SHOP-1").update(title="Refused"))
        self.assertEqual(task_store.find("SHOP-1")["title"], "Run 1")
        with store.Store(store.locate(shop), write=False) as s:
            self.assertEqual(s.find("Run 1")["id"], 1)

    def test_an_exact_title_set_aside_wins_over_part_of_a_live_one(self):
        shop = seed(self.root, "shop", [done(1, title="Review notes"), {"id": 2, "title": "Review notes later", "state": "todo"}])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [2])
        with store.Store(store.locate(shop), write=False) as s:
            self.assertEqual(s.find("Review notes")["id"], 1)
            self.assertEqual(s.find("notes later")["id"], 2)

    def test_a_task_with_news_still_to_tell_stays_in_the_list(self):
        """The news pass reads what it still owes (a run's told words, a closed ask's notices) off the task in its list."""
        shop = seed(self.root, "shop", [done(1, quiet="told", told="Nothing to change today"),
                                        done(2, ask_closed=[{"id": "a1", "how": "moved-on"}]), done(3)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [1, 2])

    def test_a_task_held_across_a_release_keeps_what_is_changed_after(self):
        shop = seed(self.root, "shop", [done(1)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
            with store.Store(store.locate(shop)) as s:
                t = s.find("SHOP-1")
                t["title"] = "Before the release"
                with s.released():
                    pass
                t["title"] = "After the release"
        self.assertEqual(task_store.find("SHOP-1")["title"], "After the release")

    def test_hundreds_of_done_tasks_end_small_and_every_reader_finds_each(self):
        from shepherdr_task import feedback_tie, queues
        shop = seed(self.root, "shop", [done(n) for n in range(1, 301)] +
                    [{"id": n, "title": f"Open {n}", "state": "todo"} for n in range(301, 321)])
        before = os.path.getsize(self.path(shop))
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        after = os.path.getsize(self.path(shop))
        self.assertLess(after, before / 20, f"the live list ends small: {before} -> {after} bytes")
        self.assertEqual(self.live_ids(shop), list(range(301, 321)))
        for n in (1, 150, 300):
            self.assertEqual(task_store.find(f"SHOP-{n}")["title"], f"Run {n}")
            with store.Store(store.locate(shop), write=False) as s:
                self.assertEqual(s.find(f"SHOP-{n}")["title"], f"Run {n}")
            self.assertEqual(queues.ext_state({"prefix": "SHOP", "id": n}), "done")
        with store.Store(store.locate(shop), write=False) as s:
            self.assertEqual(sorted(t["id"] for t in s.archived_tasks()), list(range(1, 301)))
            self.assertEqual(s.archived_count(), 300)
        self.assertEqual(len(task_store.tasks(shop, archived=True)), 320)
        self.assertEqual(len(task_store.tasks(shop)), 20)
        here = feedback_tie.tasks_here()
        self.assertTrue(all(here[f"SHOP-{n}"]["archived"] for n in range(1, 301)))
        self.assertEqual(here["SHOP-7"]["state"], "done")

    def test_a_task_something_still_waits_on_stays_in_the_list(self):
        """A queued task after a Done one still reads it in its list (queues.blockers: not there would mean removed)."""
        shop = seed(self.root, "shop", [done(1, merged=False), done(2), {"id": 3, "title": "Then", "state": "queued", "after": [1]}])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [1, 3])

    def test_a_task_archived_lately_stays_until_its_news_is_told(self):
        """The news pass reads an archived task in its list (a closed ask, an untold notice) for a while after."""
        recent = time.time() * 1000
        shop = seed(self.root, "shop", [done(1, at=recent), done(2)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [1])

    def test_a_failed_archive_write_keeps_the_task_in_the_list(self):
        shop = seed(self.root, "shop", [done(1), done(2)])

        def step(name, path):
            if name == "append":
                raise OSError(28, "No space left on device")
        with archive_on(self.root), mock.patch.object(durable, "step", step):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [1, 2], "nothing left the list")
        self.assertEqual(len(task_store.tasks(shop, archived=True)), 2)

    def test_a_zero_byte_write_is_never_taken_for_a_save(self):
        shop = seed(self.root, "shop", [done(1)])
        with archive_on(self.root), mock.patch.object(durable, "_write_all", lambda fd, data: None):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [1])
        self.assertEqual(task_store.find("SHOP-1")["title"], "Run 1")

    def test_a_list_save_that_fails_after_the_archive_write_loses_nothing(self):
        shop = seed(self.root, "shop", [done(1), {"id": 2, "title": "Open", "state": "todo"}])

        def step(name, path):
            if name == "replace":
                raise OSError(5, "Input/output error")
        with archive_on(self.root), mock.patch.object(durable, "step", step):
            with self.assertRaises(durable.NotSaved):
                self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [1, 2], "the list as it was")
        self.assertEqual([t["ref"] for t in task_store.tasks(shop, archived=True)], ["SHOP-1", "SHOP-2"], "once each")
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=2))
        self.assertEqual(self.live_ids(shop), [2])
        self.assertEqual(task_store.find("SHOP-1")["title"], "Run 1")

    def test_a_torn_last_line_is_left_out_and_the_next_write_starts_clean(self):
        shop = seed(self.root, "shop", [done(1), done(2, archived=None)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
            arch = os.path.join(self.tasks_dir, store.read_list(self.path(shop))["archive"])
            with open(arch, "a") as f:
                f.write('{"id": 9, "task": {"id": 9, "tit')   # a crash mid-line
            self.save(shop, lambda s: s.find("SHOP-2").update(archived=1))
        with store.Store(store.locate(shop), write=False) as s:
            self.assertEqual(sorted(t["id"] for t in s.archived_tasks()), [1, 2])
        self.assertEqual(task_store.find("SHOP-2")["title"], "Run 2")

    def test_a_change_to_a_task_set_aside_is_kept_and_unarchive_brings_it_back(self):
        from shepherdr_task.archive import unarchive
        shop = seed(self.root, "shop", [done(1), done(2)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
            self.assertEqual(self.live_ids(shop), [])
            self.save(shop, lambda s: s.find("SHOP-1").update(title="Renamed"))
            self.assertEqual(task_store.find("SHOP-1")["title"], "Renamed")
            self.assertEqual(self.live_ids(shop), [], "still set aside, its change kept")
            self.save(shop, lambda s: unarchive(s, s.find("SHOP-2")))
        self.assertEqual(self.live_ids(shop), [2])
        self.assertEqual([t["ref"] for t in task_store.tasks(shop)], ["SHOP-2"])
        self.assertEqual([t["ref"] for t in task_store.tasks(shop, archived=True)].count("SHOP-2"), 1)

    def test_the_down_step_folds_the_archive_back_for_the_previous_reader(self):
        shop = seed(self.root, "shop", [done(n) for n in range(1, 51)] + [{"id": 51, "title": "Open", "state": "todo"}])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [51])
        self.assertEqual(store.fold_archive(self.path(shop)), 50)
        d = read(self.path(shop))   # what the previous install tag reads: the list file alone
        self.assertEqual(sorted(t["id"] for t in d["tasks"]), list(range(1, 52)))
        self.assertNotIn("archive", d)
        self.assertFalse([n for n in os.listdir(self.tasks_dir) if n.endswith(".jsonl")], "its archive file gone")
        self.assertEqual(store.fold_archive(self.path(shop)), 0, "again: nothing left to fold")

    def test_a_down_step_cut_short_loses_nothing(self):
        shop = seed(self.root, "shop", [done(1), done(2)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))

        def step(name, path):
            if name == "replace":
                raise OSError(5, "Input/output error")
        with mock.patch.object(durable, "step", step), self.assertRaises(durable.NotSaved):
            store.fold_archive(self.path(shop))
        self.assertEqual(sorted(t["ref"] for t in task_store.tasks(shop, archived=True)), ["SHOP-1", "SHOP-2"])
        self.assertEqual(store.fold_archive(self.path(shop)), 2)

    def test_a_moved_folder_keeps_its_archive(self):
        shop = seed(self.root, "shop", [done(1)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        moved = os.path.join(self.root, "shop-renamed")
        os.rename(shop, moved)
        self.save(moved)
        self.assertEqual(task_store.find("SHOP-1")["folder"], moved)
        self.assertEqual(task_store.find("SHOP-1")["title"], "Run 1")


class Keys(Scratch):
    """A task's key (its list's prefix and number) is the store's: two lists never get one key, and a renamed or moved
    folder keeps its list, its key and its ids (rename-safe keys; ids kept on a re-add, from layer 2)."""

    def test_two_new_lists_opened_at_once_never_get_one_key(self):
        """#933's follow-up: each held only its own list's lock while it picked one (AO-1 twice)."""
        a, b = os.path.join(self.root, "alphaone"), os.path.join(self.root, "alphatwo")
        os.makedirs(a)
        os.makedirs(b)
        with store.Store(store.locate(a)) as sa:
            first = sa.ref(sa.new("A's task"))
            with store.Store(store.locate(b)) as sb:
                second = sb.ref(sb.new("B's task"))
        self.assertNotEqual(first.split("-")[0], second.split("-")[0])
        self.assertEqual(sorted(t["ref"] for t in task_store.tasks()), sorted([first, second]))
        with store.Store(store.locate(a)) as sa:
            self.assertEqual(sa.ref(sa.new("again")).split("-")[0], first.split("-")[0], "its own key kept")

    def test_a_renamed_plain_folder_keeps_its_tasks_and_keys(self):
        shop = seed(self.root, "shop", SHOP)
        renamed = os.path.join(self.root, "store-front")
        os.rename(shop, renamed)
        with store.Store(store.locate(renamed)) as s:
            self.assertEqual([s.ref(t) for t in s.data["tasks"]], ["SHOP-1", "SHOP-2", "SHOP-3"])
            added = s.ref(s.new("After the rename"))
        self.assertEqual(added, "SHOP-4")
        self.assertEqual([t["ref"] for t in task_store.tasks(renamed, archived=True)], ["SHOP-1", "SHOP-2", "SHOP-3", "SHOP-4"])
        self.assertEqual(len(store.store_files()), 1, "one list, moved: never a second, empty one")

    def test_a_fresh_folder_at_a_renamed_ones_old_path_never_takes_its_list(self):
        """The review's blocker: the renamed folder keeps SHOP-1 even though its old path exists again; the fresh folder
        there starts empty, and its saves leave the list's stored id alone. Both orders of opening."""
        for fresh_first in (True, False):
            with self.subTest(fresh_first=fresh_first):
                root = tempfile.mkdtemp()
                with mock.patch.object(store, "STORE", os.path.join(root, "tasks")):
                    shop = seed(root, "shop", SHOP)
                    stored = store.read_list(store.store_files()[0])["folder_id"]
                    renamed = os.path.join(root, "store-front")
                    os.rename(shop, renamed)
                    os.makedirs(shop)
                    opens = [shop, renamed] if fresh_first else [renamed, shop]
                    for folder in opens:
                        with store.Store(store.locate(folder)) as s:
                            if folder == shop:
                                self.assertEqual(s.data["tasks"], [], "the fresh folder starts empty")
                                s.new("The fresh folder's own")
                            else:
                                self.assertEqual([s.ref(t) for t in s.data["tasks"]], ["SHOP-1", "SHOP-2", "SHOP-3"])
                    self.assertEqual([t["title"] for t in task_store.tasks(renamed, archived=True)],
                                     ["Fix login", "Old work", "Next"])
                    self.assertEqual([t["title"] for t in task_store.tasks(shop, archived=True)], ["The fresh folder's own"])
                    self.assertNotEqual(task_store.find("SHOP-1")["folder"], shop)
                    kept = [d for d in map(store.read_list, store.store_files()) if d["folder"] == renamed]
                    self.assertEqual([d["folder_id"] for d in kept], [stored], "its stored id left alone")

    def test_a_folder_moved_away_and_back_keeps_its_ids(self):
        shop = seed(self.root, "shop", SHOP)
        away = os.path.join(self.root, "elsewhere", "shop")
        os.makedirs(os.path.dirname(away))
        os.rename(shop, away)
        self.save(away)
        os.rename(away, shop)
        self.save(shop)
        self.assertEqual([t["ref"] for t in task_store.tasks(shop, archived=True)], ["SHOP-1", "SHOP-2", "SHOP-3"])
        self.assertEqual(len(store.store_files()), 1)

    def test_a_new_folder_where_one_was_deleted_never_takes_its_list(self):
        shop = seed(self.root, "shop", SHOP)
        shutil.rmtree(shop)
        fresh = os.path.join(self.root, "fresh")
        os.makedirs(fresh)   # may take the deleted folder's inode
        with store.Store(store.locate(fresh)) as s:
            self.assertEqual(s.data["tasks"], [])
            s.new("Its own")
        self.assertEqual(len(store.store_files()), 2)


class ArchiveOpens(Scratch):
    """Layer 5's archive, opened (#1140): what the review of part 2 left, and the way back. Each failed before its fix."""

    def archived_and_set_aside(self, tasks):
        shop = seed(self.root, "shop", tasks)
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        return shop

    def test_a_new_list_never_takes_an_older_lists_key(self):
        """A list from before stored prefixes keys by its folder's own name (SHOP): a new folder's list never gets it."""
        old = seed(self.root, "shop", SHOP)
        path = self.path(old)
        d = read(path)
        d.pop("prefix")
        with open(path, "w") as f:
            json.dump(d, f)
        os.unlink(os.path.join(self.tasks_dir, ".task-keys"))
        fresh = os.path.join(self.root, "shopping")   # its own key would be SHOP too
        os.makedirs(fresh)
        with store.Store(store.locate(fresh)) as s:
            got = s.ref(s.new("A new list's task"))
        self.assertEqual(got, "SHOP2-1", "never the older list's SHOP")
        self.assertEqual(task_store.find("SHOP-3")["folder"], old, "the older list keeps its key")
        with store.Store(store.locate(old), write=False) as s:
            self.assertEqual(s.ref(s.data["tasks"][0]), "SHOP-1")

    def test_a_removed_task_set_aside_is_gone_for_every_reader(self):
        """rm takes a task out of the list; a task set aside has its record in the archive too, which must not bring it
        back (found, listed, counted)."""
        shop = self.archived_and_set_aside([done(1), done(2)])
        with archive_on(self.root):
            with store.Store(store.locate(shop)) as s:
                s.data["tasks"].remove(s.find("SHOP-1"))   # as cmd_rm does
                s.dirty = True
        self.assertIsNone(task_store.find("SHOP-1"))
        self.assertEqual([t["ref"] for t in task_store.tasks(shop, archived=True)], ["SHOP-2"])
        with store.Store(store.locate(shop), write=False) as s:
            self.assertEqual([t["id"] for t in s.archived_tasks()], [2])
            with self.assertRaises(Fail):
                s.find("SHOP-1")
            with self.assertRaises(Fail):
                s.find("Run 1")
        self.assertEqual(store.fold_archive(self.path(shop)), 1, "the down step brings back only what is left")
        self.assertEqual(sorted(t["id"] for t in read(self.path(shop))["tasks"]), [2])

    def test_a_removed_task_never_shows_the_old_record_it_had_in_the_archive(self):
        """Set aside, then unarchived (its live record wins), then removed: the archive's old line is no one's now."""
        from shepherdr_task.archive import unarchive
        shop = self.archived_and_set_aside([done(1), done(2)])
        with archive_on(self.root):
            self.save(shop, lambda s: unarchive(s, s.find("SHOP-1")))
            self.assertEqual(self.live_ids(shop), [1])
            self.save(shop, lambda s: s.data["tasks"].remove(s.find("SHOP-1")))
        self.assertIsNone(task_store.find("SHOP-1"))
        self.assertEqual([t["ref"] for t in task_store.tasks(archived=True)], ["SHOP-2"])

    def test_a_removal_leaves_an_archive_the_previous_reader_reads_the_same(self):
        """Rolling back to the version before this one (layout 2, whose reader knows only {"task": …} lines) must not bring
        a removed task back: the removal is in the archive's own lines, not in a line only this version reads."""
        shop = self.archived_and_set_aside([done(1), done(2), done(3)])
        with archive_on(self.root):
            self.save(shop, lambda s: s.data["tasks"].remove(s.find("SHOP-2")))
        d = store.read_list(self.path(shop))
        with open(os.path.join(self.tasks_dir, d["archive"]), "rb") as f:
            body = f.read()
        self.assertEqual(len(body), d["archive_len"])
        lines = [json.loads(x) for x in body.splitlines()]
        self.assertEqual(sorted(r["task"]["id"] for r in lines), [1, 3], "only {'task': …} lines, none for the removed")
        self.assertEqual([n for n in os.listdir(self.tasks_dir) if n.endswith(".jsonl")], [d["archive"]], "no stray archive")

    def test_a_removal_whose_archive_write_fails_is_refused_never_lost(self):
        shop = self.archived_and_set_aside([done(1), done(2)])

        real = durable.write

        def write(path, text, **kw):
            if path.endswith(".jsonl"):
                raise OSError(28, "No space left on device")
            return real(path, text, **kw)
        with archive_on(self.root), mock.patch.object(durable, "write", write), self.assertRaises(durable.NotSaved):
            self.save(shop, lambda s: s.data["tasks"].remove(s.find("SHOP-1")))
        self.assertEqual(task_store.find("SHOP-1")["title"], "Run 1", "the list on disk is as it was: still there")
        self.save(shop, lambda s: s.data["tasks"].remove(s.find("SHOP-1")))
        self.assertIsNone(task_store.find("SHOP-1"), "removed once the archive can be written")

    def test_a_channels_archive_stays_closed_until_its_rollback_folds_it(self):
        """The Insiders channel's rollback runs no down step yet (tools/sync/install.py): its store keeps every task live."""
        shop = seed(self.root, "shop", [done(1), done(2)])
        from shepherdr_task import layout
        with archive_on(self.root), mock.patch.object(layout, "is_root", lambda env=None: True):
            self.save(shop, lambda s: s.data.update(touched=1))
        self.assertEqual(self.live_ids(shop), [1, 2])

    def test_a_removal_is_kept_with_the_switch_off_too(self):
        shop = self.archived_and_set_aside([done(1), done(2)])
        with archive_on(self.root, on=False):
            self.save(shop, lambda s: s.data["tasks"].remove(s.find("SHOP-2")))
        self.assertIsNone(task_store.find("SHOP-2"))
        self.assertEqual([t["ref"] for t in task_store.tasks(archived=True)], ["SHOP-1"])

    def test_a_scoped_read_finds_a_renamed_folders_tasks_before_its_first_write(self):
        shop = self.archived_and_set_aside([done(1), {"id": 2, "title": "Open", "state": "todo"}])
        renamed = os.path.join(self.root, "store-front")
        os.rename(shop, renamed)   # nothing has written the list since: it still names the old folder
        self.assertEqual([t["ref"] for t in task_store.tasks(renamed)], ["SHOP-2"])
        self.assertEqual([t["ref"] for t in task_store.tasks(renamed, archived=True)], ["SHOP-2", "SHOP-1"])

    def test_a_scoped_read_of_a_fresh_folder_at_a_renamed_ones_old_path_stays_its_own(self):
        shop = seed(self.root, "shop", SHOP)
        renamed = os.path.join(self.root, "store-front")
        os.rename(shop, renamed)
        os.makedirs(shop)
        with store.Store(store.locate(shop)) as s:
            s.new("The fresh folder's own")
        self.assertEqual([t["title"] for t in task_store.tasks(shop)], ["The fresh folder's own"])
        self.assertEqual([t["title"] for t in task_store.tasks(renamed)], ["Fix login", "Next"])

    def test_a_new_repo_at_a_renamed_repos_old_path_never_reads_its_tasks(self):
        """Before either writes: the renamed repo's list still names the old folder and the repo's id. The new repo there
        (its own history, no id) is another's, as the Store itself refuses it (other_repo_words)."""
        import subprocess
        shop = os.path.join(self.root, "shop")
        os.makedirs(shop)
        subprocess.run(["git", "init", "-q", shop], check=True)
        with store.Store(store.locate(shop)) as s:
            s.new("The repo's own")
        pid = store.project_id(shop)
        self.assertTrue(pid)
        renamed = os.path.join(self.root, "store-front")
        os.rename(shop, renamed)
        os.makedirs(shop)
        subprocess.run(["git", "init", "-q", shop], check=True)
        self.assertEqual([t["title"] for t in task_store.tasks(renamed)], ["The repo's own"])
        self.assertEqual(task_store.tasks(shop), [])

    def test_a_list_past_its_bound_shrinks_and_every_task_comes_back_through_the_down_step(self):
        """The upgrade and its way back: a list past LIST_BOUND, its Done tasks a day old set aside on the next save,
        and the rollback's down step puts every record back, none lost or doubled."""
        day = 24 * 3600 * 1000
        t0 = int(time.time() * 1000)
        big = [done(n, at=t0 - 3 * day, prompt="y" * 20000) for n in range(1, 241)]
        lately = [done(n, at=t0 - 3600 * 1000, prompt="y" * 20000) for n in range(241, 246)]
        open_ = [{"id": n, "title": f"Open {n}", "state": "todo"} for n in range(246, 251)]
        shop = seed(self.root, "shop", big + lately + open_)
        before = os.path.getsize(self.path(shop))
        self.assertGreater(before, store.LIST_BOUND, "past its bound")
        with archive_on(self.root):
            self.save(shop, lambda s: s.data.update(touched=1))
        after = os.path.getsize(self.path(shop))
        self.assertLess(after, store.LIST_BOUND, f"shrunk on its next save: {before} -> {after}")
        self.assertEqual(self.live_ids(shop), list(range(241, 251)), "a day-old Done task left, the recent ones stayed")
        self.assertEqual(len(task_store.tasks(shop, archived=True)), 250, "every reader counts every task")
        self.assertEqual(store.fold_archive(self.path(shop)), 240)
        d = read(self.path(shop))
        self.assertEqual(sorted(t["id"] for t in d["tasks"]), list(range(1, 251)), "every record, once")
        self.assertEqual(max(len(t["prompt"]) for t in d["tasks"] if "prompt" in t), 20000, "whole records")
        self.assertNotIn("archive", d)

    def test_the_switch_is_on_by_default_and_a_plugins_off_entry_turns_it_off(self):
        for off, kept in ((False, []), (True, [1, 2])):
            with self.subTest(off=off):
                root = tempfile.mkdtemp()
                with mock.patch.object(store, "STORE", os.path.join(root, "tasks")):
                    shop = seed(root, "shop", [done(1), done(2)])
                    path = os.path.join(root, "settings.json")
                    with open(path, "w") as f:
                        json.dump({"everywhere": {"plugins_off": ["task-archive"]} if off else {}}, f)
                    with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": path}):
                        self.save(shop, lambda s: s.data.update(touched=1))
                    self.assertEqual([t["id"] for t in store.read_list(self.path(shop))["tasks"]], kept)

    def test_the_archive_is_open(self):
        self.assertTrue(store.ARCHIVE_READY)


class States(unittest.TestCase):
    """A task's state as the store's enum (from layer 2): its values are the words on disk, so a saved list reads the
    same, and the store's own files compare through it."""

    def test_the_states_are_the_words_on_disk(self):
        self.assertEqual({s.value for s in store.TaskState},
                         {"todo", "scheduled", "queued", "running", "ready", "done", "failed"})
        self.assertEqual(json.dumps({"state": store.TaskState.DONE}), '{"state": "done"}')
        self.assertTrue({"state": "done"}["state"] == store.TaskState.DONE)


class SizeBound(Scratch):
    """#820's 8 MiB case and the size bound: a 200-task, 8 MiB list still reads fast, and a list past the bound says
    so where the developer sees it."""

    def test_a_200_task_8_mib_list_reads_fast(self):
        big = [dict(done(n, archived=None), prompt="y" * (42 * 1024)) for n in range(1, 201)]
        shop = seed(self.root, "shop", big)
        self.assertGreater(os.path.getsize(self.path(shop)), 8 * 1024 * 1024)
        t0 = time.perf_counter()
        self.assertEqual(len(task_store.tasks(shop)), 200)
        self.assertIsNotNone(task_store.find("SHOP-200"))
        self.assertLess(time.perf_counter() - t0, 2.0)

    def test_a_list_past_its_bound_says_so(self):
        shop = seed(self.root, "shop", [{"id": 1, "title": "Small", "state": "todo"}])
        err = io.StringIO()
        with mock.patch.object(store, "LIST_BOUND", 1000), mock.patch("sys.stderr", err):
            self.save(shop, lambda s: s.data["tasks"][0].update(prompt="z" * 2000))
        self.assertIn("past its", err.getvalue())
        self.assertIn("shop", err.getvalue())
        self.assertEqual(task_store.find("SHOP-1")["prompt"], "z" * 2000, "saved all the same: never refused")

    # Auto-archive Done tasks: the warning says what fills the list and what happens to it, and names only settings
    # the person can change: Archive after (through their Assistant), and Task archive (Settings › Plugins) when it is off.
    DEC_6_NOON = int(time.mktime((2026, 12, 6, 12, 0, 0, 0, 0, -1)) * 1000)

    def warning(self, chosen, archive_ready=True, more=()):
        tasks = [done(1, archived=self.DEC_6_NOON - 86400000), done(2, archived=self.DEC_6_NOON - 86400000),
                 done(3, at=self.DEC_6_NOON - 3600000, archived=None),
                 done(4, at=self.DEC_6_NOON, archived=None),
                 {"id": 5, "title": "Open", "state": "todo"}, *more]
        shop = seed(self.root, "shop", tasks)
        path = os.path.join(self.root, "settings.json")
        with open(path, "w") as f:
            json.dump(chosen, f)
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"SHEPHERDR_TASK_SETTINGS": path}), mock.patch.object(settings, "SETTINGS", path), \
                mock.patch.object(store, "ARCHIVE_READY", archive_ready), \
                mock.patch.object(store, "now", lambda: self.DEC_6_NOON + 60000), \
                mock.patch.object(store, "LIST_BOUND", 1000), mock.patch("sys.stderr", err):
            self.save(shop, lambda s: s.data["tasks"][4].update(prompt="z" * 2000))
        return err.getvalue()

    def test_past_its_bound_it_says_what_fills_it_and_when_done_tasks_are_archived(self):
        said = self.warning({})
        self.assertNotIn("stay in it", said, "the two archived a day ago were set aside by this save")
        self.assertIn("2 Done tasks are archived 3 days after they're done, the first on 9 Dec", said)
        self.assertIn("(Archive after (days), tasks.archive_after: your Assistant changes it)", said)
        self.assertIn("archived tasks leave the list a day after they're archived", said)

    def test_with_task_archive_switched_off_it_says_archived_tasks_stay_and_where_to_switch_it_on(self):
        said = self.warning({"everywhere": {"plugins_off": ["task-archive"]}})
        self.assertIn("Its 2 archived tasks stay in it while Task archive is off (Settings › Plugins)", said)
        self.assertNotIn("leave the list", said)

    def test_the_repos_archive_after_is_the_one_it_names(self):
        said = self.warning({"everywhere": {"tasks": {"archive_after": 1}}})
        self.assertIn("2 Done tasks are archived 1 day after they're done, the first on 7 Dec", said)

    def test_done_tasks_the_pass_keeps_are_counted_apart_never_given_a_day(self):
        said = self.warning({}, more=[
            done(6, at=self.DEC_6_NOON - 5 * 86400000, archived=None, unarchived=self.DEC_6_NOON, unarchived_by="you"),
            done(7, at=self.DEC_6_NOON - 5 * 86400000, archived=None),
            {"id": 8, "title": "Waits", "state": "queued", "after": [7]},
            done(9, at=self.DEC_6_NOON - 5 * 86400000, archived=None, after_merge={"n": 2})])
        self.assertIn("2 Done tasks are archived 3 days after they're done, the first on 9 Dec", said)
        self.assertIn("3 more Done tasks stay: unarchived by you, waited on by an open task, or a follow-up still offered",
                      said)
        self.assertNotIn("due now", said)

    def test_with_archive_after_off_it_says_done_tasks_stay(self):
        said = self.warning({"everywhere": {"tasks": {"archive_after": 0}}})
        self.assertIn("2 Done tasks are never archived: Archive after is off", said)

    def test_with_the_archive_open_archived_tasks_leave_a_day_after(self):
        said = self.warning({}, archive_ready=True)
        self.assertNotIn("stay in it", said, "the two archived a day ago were set aside by this save")
        self.assertIn("2 Done tasks are archived 3 days after they're done", said)
        self.assertIn("archived tasks leave the list a day after they're archived", said)

    def test_before_the_rollback_can_fold_the_archive_back_it_says_they_stay(self):
        said = self.warning({}, archive_ready=False)
        self.assertIn("Its 2 archived tasks stay in it while Task archive is off (Settings › Plugins)", said)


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
