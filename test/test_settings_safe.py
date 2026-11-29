"""The settings file's safe write from herdr-task (herdr_task/settings_safe.py; dmalis/shepherdr, "Settings wipe: find,
prevent"): never emptied, read strictly for a change, the last five kept as .1 to .5, and a throwaway herdr-task is
refused the real file. The service's twin: service/settings-wipe.test.ts."""
import home_guard  # noqa: F401  (first: a throwaway HOME, the agent's own terminal dropped)

import json
import os
import pwd
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from herdr_task import base, settings, settings_safe as S, triage  # noqa: E402

FULL = {"version": 1,
        "everywhere": {"tasks": {"review_rounds": 1, "merge": "auto"}, "agents": {"feedback_repo": "fork/shop"}},
        "spaces": {"sp1": {"tasks": {"setup": "bun install"}}},
        "repos": {"/srv/shop": {"triage": {"on": True}}}}


class SafeWrite(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "settings.json")
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        for k in ("SHEPHERDR_DATA", "HERDR_TASK_STORE", "HERDR_TASK_THROWAWAY", "SHEPHERDR_SESSION"):
            os.environ.pop(k, None)

    def tearDown(self):
        self.env.stop()

    def put(self, d):
        with open(self.path, "w") as f:
            json.dump(d, f)

    def got(self, path=None):
        with open(path or self.path) as f:
            return json.load(f)

    def test_emptied(self):
        self.assertTrue(S.emptied(FULL, {"version": 1}))
        self.assertTrue(S.emptied(FULL, {"version": 1, "machines": {}, "spaces": {}}))
        self.assertTrue(S.emptied(FULL, {**FULL, "everywhere": {}}))
        self.assertFalse(S.emptied(FULL, {**FULL, "everywhere": {"tasks": {"merge": "ask"}}}))
        self.assertFalse(S.emptied({}, {"version": 1}))
        # the one last setting back to its default: a change, not a wipe
        self.assertFalse(S.emptied({"everywhere": {"tasks": {"merge": "ask"}}}, {"everywhere": {}}))

    def test_an_emptied_file_is_refused_and_the_last_five_kept(self):
        self.put(FULL)
        with self.assertRaises(S.SettingsEmptied):
            S.write(self.path, {})
        self.assertEqual(self.got(), FULL)
        for i in range(1, 8):
            S.write(self.path, {**FULL, "everywhere": {**FULL["everywhere"], "n": i}})
        self.assertEqual(self.got()["everywhere"]["n"], 7)
        for i in range(1, S.BACKUPS + 1):
            self.assertEqual(self.got(f"{self.path}.{i}")["everywhere"].get("n", 0), 7 - i)
        self.assertFalse(os.path.exists(f"{self.path}.{S.BACKUPS + 1}"))
        S.write(self.path, {}, reset=True)   # the person's own reset
        self.assertEqual(self.got(), {"version": 1})

    def test_a_change_reads_strictly(self):
        self.assertEqual(S.read_strict(self.path), {})   # none yet: a new file
        with open(self.path, "w") as f:
            f.write('{"version": 1, "everywhere": {"tasks"')   # half-written, hand-broken
        with self.assertRaises(S.SettingsEmptied):
            S.read_strict(self.path)
        # gone while its backup is there: never started again from nothing
        os.remove(self.path)
        with open(f"{self.path}.1", "w") as f:
            json.dump(FULL, f)
        with self.assertRaises(S.SettingsEmptied):
            S.read_strict(self.path)

    def test_triage_never_writes_over_a_file_it_cant_read(self):
        """The old write_key read an unreadable file as {} and wrote {"version": 1} (19 bytes) over every setting."""
        broken = '{"version": 1, "everywhere": {"tasks": {"merge": "auto"'
        with open(self.path, "w") as f:
            f.write(broken)
        with mock.patch.object(settings, "SETTINGS", self.path):
            with self.assertRaises(base.Fail):
                triage.write_key("/srv/shop", "on", None)
            with open(self.path) as f:
                self.assertEqual(f.read(), broken)
            # a readable file: the change goes in, the rest kept, the file before kept as .1
            self.put(FULL)
            triage.write_key("/srv/shop", "on", False)
            self.assertEqual(self.got()["repos"]["/srv/shop"]["triage"]["on"], False)
            self.assertEqual(self.got()["everywhere"], FULL["everywhere"])
            self.assertEqual(self.got(f"{self.path}.1"), FULL)

    def test_a_throwaway_herdr_task_is_refused_the_real_file(self):
        # the real file stands in as this temp one, so a broken guard can never write the person's
        with mock.patch.object(S, "real_files", lambda: {os.path.realpath(self.path)}):
            for k, v in (("HERDR_TASK_STORE", self.dir), ("HERDR_TASK_THROWAWAY", "1"), ("SHEPHERDR_SESSION", "th1"),
                         ("SHEPHERDR_DATA", self.dir)):
                with mock.patch.dict(os.environ, {k: v}):
                    with self.assertRaises(S.SettingsEmptied):
                        S.write(self.path, dict(FULL))
            self.assertFalse(os.path.exists(self.path))
            S.write(self.path, dict(FULL))   # the person's own herdr-task
            self.assertEqual(self.got()["everywhere"], FULL["everywhere"])

    def test_the_real_files_are_the_accounts_own(self):
        real = pwd.getpwuid(os.getuid()).pw_dir
        files = S.real_files()
        self.assertIn(os.path.realpath(os.path.join(real, ".config", "shepherdr", "settings.json")), files)
        self.assertIn(os.path.realpath(os.path.join(real, ".herdr", "shepherdr.json")), files)


if __name__ == "__main__":
    unittest.main()
