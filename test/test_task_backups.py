"""The task store's daily backups and their restore (layer 5b part 2, docs/specs/layers/5b-the-owner.md, "Backups"):
a backup holds every list and its archive, a restore puts them back as they were, keeps the store as it was just
before as a backup of its own, and refuses a damaged backup without changing anything. Over a scratch store."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shepherdr_task import backups, caller, durable, owner, store, task_store  # noqa: E402
from shepherdr_task.base import Fail  # noqa: E402
from test_task_owner import Scratch  # noqa: E402

DAY = 24 * 3600


class Backups(Scratch):

    def titles(self):
        return {t["ref"]: t["title"] for t in task_store.tasks(storage=task_store.JsonFiles(), archived=True)}

    def retitle(self, ref, title):
        task_store.change(ref, lambda t: t.update(title=title), storage=task_store.JsonFiles())

    def test_a_restore_puts_every_list_back_as_it_was(self):
        before = self.titles()
        name = backups.take()
        self.retitle("SHOP-1", "Changed after the backup")
        self.retitle("BLOG-1", "Also changed")
        got = backups.restore(name)
        self.assertEqual(sorted(got["restored"]), sorted(os.path.basename(p) for p in store.store_files()))
        self.assertEqual(self.titles(), before)

    def test_a_restore_keeps_the_store_as_it_was_just_before(self):
        name = backups.take()
        self.retitle("SHOP-1", "Only after")
        got = backups.restore(name)
        self.assertEqual(self.titles()["SHOP-1"], "Fix login")
        backups.restore(got["kept"])     # undone
        self.assertEqual(self.titles()["SHOP-1"], "Only after")

    def test_a_restored_list_saves_on_with_a_newer_revision(self):
        name = backups.take()
        self.retitle("SHOP-1", "One")
        self.retitle("SHOP-1", "Two")
        path = store.store_files(self.shop)[0]
        rev = store.read_list(path)["revision"]
        backups.restore(name)
        self.assertGreater(store.read_list(path)["revision"], rev)
        self.retitle("SHOP-3", "After the restore")
        self.assertEqual(self.titles()["SHOP-3"], "After the restore")

    def test_a_damaged_backup_restores_nothing(self):
        name = backups.take()
        self.retitle("SHOP-1", "Kept")
        one = next(f for f in os.listdir(os.path.join(backups.where(), name)) if f.endswith(".json") and f != "manifest.json")
        with open(os.path.join(backups.where(), name, one), "a") as f:
            f.write(" ")
        with self.assertRaises(Fail) as e:
            backups.restore(name)
        self.assertIn("damaged", str(e.exception))
        self.assertEqual(self.titles()["SHOP-1"], "Kept")

    def test_an_unknown_backup_is_refused_with_the_ones_kept(self):
        name = backups.take()
        with self.assertRaises(Fail) as e:
            backups.restore("20990101-000000-daily")
        self.assertIn(name, str(e.exception))

    def test_a_backup_cut_short_is_never_listed_or_restored(self):
        with mock.patch.object(backups.durable, "move", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                backups.take()
        self.assertEqual(backups.listing(), [])

    def test_the_backups_live_outside_the_store(self):
        backups.take()
        self.assertFalse(os.path.realpath(backups.where()).startswith(os.path.realpath(self.tasks_dir) + os.sep))

    def test_a_list_with_its_archive_comes_back_whole(self):
        """Layer 5's archive: a list's set-aside tasks are in its archive file, backed up and restored with it."""
        old = [{"id": 1, "title": "Long done", "state": "done", "archived": 1, "archived_by": "you"}]
        with mock.patch.object(store, "ARCHIVE_READY", True), mock.patch.object(store, "archive_on", lambda: True), \
                mock.patch.object(store, "SET_ASIDE_AFTER", 0):
            folder = os.path.join(self.root, "arch")
            os.makedirs(folder)
            with store.Store(store.locate(folder)) as s:
                s.data["tasks"] = json.loads(json.dumps(old)) + [{"id": 2, "title": "Live", "state": "todo"}]
                s.data["next"] = 3
                s.dirty = True
        path = store.store_files(folder)[0]
        self.assertTrue(store.archive_file(path, store.read_list(path)), "the done task was set aside")
        name = backups.take()
        self.retitle("ARCH-1", "Brought back and changed")
        backups.restore(name)
        self.assertEqual(self.titles()["ARCH-1"], "Long done")

    def test_daily_takes_one_a_day_and_keeps_the_newest(self):
        t = [1_800_000_000.0]
        clock = lambda: t[0]   # noqa: E731
        self.assertIsNotNone(backups.daily(clock))
        t[0] += 60
        self.assertIsNone(backups.daily(clock), "not a day yet")
        for _ in range(backups.KEEP + 2):
            t[0] += DAY
            self.assertIsNotNone(backups.daily(clock))
        self.assertEqual(len(backups.listing()), backups.KEEP)

    def test_the_owners_round_backs_up_only_with_its_switch_on(self):
        self.assertIsNone(owner.keep(None))
        self.assertEqual(backups.listing(), [])
        self.switch(True)
        said = []
        srv = owner.keep(None, say=said.append)
        self.addCleanup(lambda: srv and srv.close())
        self.assertEqual(len(backups.listing()), 1)
        self.assertTrue(any("backed up" in line for line in said))

    def test_through_the_owner_a_restore_is_its_write(self):
        name = backups.take()
        self.retitle("SHOP-1", "Changed")
        self.switch(True)
        srv = self.serve()
        with mock.patch.object(caller, "chain", lambda pid=None, proc=None: [(pid, "bash", {})]):
            task_store.restore(name)
        self.assertEqual(self.titles()["SHOP-1"], "Fix login")
        self.assertEqual(srv.served, 1)

    def test_through_the_owner_a_restore_with_it_down_is_refused(self):
        name = backups.take()
        self.retitle("SHOP-1", "Changed")
        self.switch(True)
        with mock.patch.object(owner, "wake"), self.assertRaises(owner.WriteDown):
            task_store.restore(name)
        self.assertEqual(self.titles()["SHOP-1"], "Changed")


    # ---- the review round's blockers (each would lose saved work) ----

    def test_nothing_is_saved_between_the_before_restore_backup_and_the_restore(self):
        name = backups.take()
        real = backups.take
        tried = []

        def before(why="daily", clock=None):
            with self.assertRaises(store.Busy):   # a writer now waits: what it saves can't fall between the two
                task_store.change("SHOP-1", lambda t: t.update(title="Saved meanwhile"),
                                  storage=task_store.JsonFiles(), wait=0)
            tried.append(why)
            return real(why)
        with mock.patch.object(backups, "take", before):
            backups.restore(name)
        self.assertEqual(tried, ["before-restore"])

    def archived_list(self):
        old = [{"id": 1, "title": "Long done", "state": "done", "archived": 1, "archived_by": "you"}]
        with mock.patch.object(store, "ARCHIVE_READY", True), mock.patch.object(store, "archive_on", lambda: True), \
                mock.patch.object(store, "SET_ASIDE_AFTER", 0):
            folder = os.path.join(self.root, "arch")
            os.makedirs(folder)
            with store.Store(store.locate(folder)) as s:
                s.data["tasks"] = json.loads(json.dumps(old)) + [{"id": 2, "title": "Live", "state": "todo"}]
                s.data["next"] = 3
                s.dirty = True
        return store.store_files(folder)[0]

    def test_a_restore_cut_short_at_the_archive_leaves_every_task_readable(self):
        path = self.archived_list()
        name = backups.take()
        was = store.read_list(path)["archive"]
        real, cut = store.durable.write, []

        def write(path, *a, **kw):   # the disk fills just as the restored archive is written
            if os.path.dirname(path) == self.tasks_dir:
                cut.append(path)
                raise OSError(28, "No space left on device")
            return real(path, *a, **kw)
        with mock.patch.object(store.durable, "write", write):
            with self.assertRaises(OSError):
                backups.restore(name)
        self.assertEqual(len(cut), 1, "cut at the archive, after the before-restore backup")
        self.assertEqual(store.read_list(path)["archive"], was)
        self.assertEqual(task_store.find("ARCH-1", storage=task_store.JsonFiles())["title"], "Long done")

    def test_a_restored_archive_has_a_name_of_its_own_and_the_old_one_stays(self):
        path = self.archived_list()
        name = backups.take()
        old = store.archive_file(path, store.read_list(path))
        backups.restore(name)
        self.assertNotEqual(store.archive_file(path, store.read_list(path)), old)
        self.assertTrue(os.path.exists(old), "a reader of the list before still finds its archive")
        self.assertEqual(task_store.find("ARCH-1", storage=task_store.JsonFiles())["title"], "Long done")

    def test_a_list_that_cant_be_read_fails_the_backup_and_keeps_the_ones_before(self):
        good = backups.take()
        path = store.store_files(self.shop)[0]
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        with self.assertRaises(Fail):
            backups.take()
        self.assertEqual([b["name"] for b in backups.listing()], [good])

    def test_a_path_that_holds_another_folders_list_now_is_never_written_over(self):
        name = backups.take()
        path = store.store_files(self.shop)[0]
        d = store.read_list(path)
        d.update(folder=os.path.join(self.root, "a-new-shop"), folder_id="x:someone-else", prefix="SHOP2")
        with open(path, "w") as f:
            json.dump(d, f)
        with self.assertRaises(Fail) as e:
            backups.restore(name)
        self.assertIn("another folder's", str(e.exception))
        self.assertEqual(store.read_list(path)["prefix"], "SHOP2")
        self.assertEqual(len(backups.listing()), 1, "refused before anything, the before-restore backup too")

    def test_a_list_that_moved_since_is_refused_not_copied_back(self):
        name = backups.take()
        path = store.store_files(self.shop)[0]
        os.rename(path, os.path.join(self.tasks_dir, "shop-renamed.json"))
        with self.assertRaises(Fail) as e:
            backups.restore(name)
        self.assertIn("shop-renamed.json", str(e.exception))
        self.assertFalse(os.path.exists(path))

    def test_a_task_number_is_never_given_twice(self):
        name = backups.take()
        self.change(self.shop, lambda d: (d["tasks"].append({"id": 4, "title": "After", "state": "todo"}),
                                          d.update(next=5)))
        backups.restore(name)
        self.assertGreaterEqual(store.read_list(store.store_files(self.shop)[0])["next"], 5)

    def test_a_restore_from_an_agents_terminal_is_refused(self):
        name = backups.take()
        self.retitle("SHOP-1", "Kept")
        agent = [(10, "bash", {}), (9, "claude", {})]
        with mock.patch.object(caller, "chain", lambda pid=None, proc=None: agent):
            self.assertIn("person's own", backups.person_only(pid=10))
            self.switch(True)
            self.serve()
            with self.assertRaises(owner.Refused):
                task_store.restore(name)
        self.assertEqual(self.titles()["SHOP-1"], "Kept")
        with mock.patch.object(caller, "chain", lambda pid=None, proc=None: [(10, "zsh", {}), (1, "systemd", {})]):
            self.assertIsNone(backups.person_only(pid=10))
        with mock.patch.object(caller, "chain", lambda pid=None, proc=None: None):
            self.assertIn("can't be told", backups.person_only(pid=10))


if __name__ == "__main__":
    unittest.main()
