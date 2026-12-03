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
from shepherdr_task import backups, owner, store, task_store  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
