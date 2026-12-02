"""tools/sync/names.py: the pipeline across upstream's 3.2.27 rename. Before the update only the older install's task
CLI, package and variables are there; after it, the new ones. Each lookup takes the new name when it is there and the
older one only when it is the only one."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)
import shutil  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

from sync import names  # noqa: E402

OLD_TASK = names.OLD + "-task"
OLD_PKG = names.OLD + "_task"


class Names(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def cli(self, name):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(p, 0o755)
        return p

    def test_the_task_cli_on_path(self):
        with mock.patch.dict(os.environ, {"PATH": self.d}, clear=True):
            self.assertEqual(names.task(), "shepherdr-task", "neither there: the new name")
            self.cli(OLD_TASK)
            self.assertEqual(names.task(), OLD_TASK, "only the older install's")
            self.cli("shepherdr-task")
            self.assertEqual(names.task(), "shepherdr-task", "both: the new one")

    def test_a_terminal_the_older_install_started(self):
        """Its variables say the old names only: it keeps the old name (the older tool, or upstream's stand-in that
        passes them on as SHEPHERDR_*) while there is one, so the new CLI still knows its task and guard."""
        old_env = {"PATH": self.d, names.OLD.upper() + "_GUARD_SESSION": "shepherdr"}
        self.cli("shepherdr-task")
        with mock.patch.dict(os.environ, old_env, clear=True):
            self.assertTrue(names.started_before())
            self.assertEqual(names.task(), "shepherdr-task", "no old name left: the new one")
            self.cli(OLD_TASK)
            self.assertEqual(names.task(), OLD_TASK, "both there: the old name, which carries its variables")
        with mock.patch.dict(os.environ, dict(old_env, SHEPHERDR_GUARD_SESSION="shepherdr"), clear=True):
            self.assertFalse(names.started_before())
            self.assertEqual(names.task(), "shepherdr-task", "a terminal the new install started: the new one")
        with mock.patch.dict(os.environ, {"PATH": self.d}, clear=True):
            self.assertEqual(names.task(), "shepherdr-task", "not in a task's terminal: the new one")

    def test_variables(self):
        self.assertIsNone(names.env("BROWSER_TASK", {}))
        self.assertEqual(names.env("BROWSER_TASK", {names.OLD.upper() + "_BROWSER_TASK": "a#1"}), "a#1")
        self.assertEqual(names.env("BROWSER_TASK", {names.OLD.upper() + "_BROWSER_TASK": "a#1",
                                                    "SHEPHERDR_BROWSER_TASK": "b#2"}), "b#2")
        self.assertEqual(set(names.task_prefixes()), {"SHEPHERDR_TASK_", names.OLD.upper() + "_TASK_"})

    def test_an_installed_copy(self):
        self.assertEqual(names.task_entry(self.d), os.path.join(self.d, "shepherdr-task"))
        self.assertEqual(names.package(self.d), "shepherdr_task")
        self.cli(OLD_TASK)
        os.mkdir(os.path.join(self.d, OLD_PKG))
        self.assertEqual(names.task_entry(self.d), os.path.join(self.d, OLD_TASK))
        self.assertEqual(names.package(self.d), OLD_PKG)
        self.cli("shepherdr-task")
        os.mkdir(os.path.join(self.d, "shepherdr_task"))
        self.assertEqual(names.task_entry(self.d), os.path.join(self.d, "shepherdr-task"))
        self.assertEqual(names.package(self.d), "shepherdr_task")


if __name__ == "__main__":
    unittest.main()
