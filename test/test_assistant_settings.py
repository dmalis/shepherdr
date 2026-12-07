"""What a space's Assistant is told of its settings (assistant_settings.py): one notice per real change
(dmalis/shepherdr#1172: the same Repo settings notice came twice, its "also" items only in another order)."""
import home_guard  # noqa: F401  (first: a throwaway HOME)

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))

from shepherdr_task import assistant_settings  # noqa: E402


class RepoLines(unittest.TestCase):
    def test_the_settings_files_key_order_is_no_change(self):
        """A save that only wrote a repo's keys in another order says the same line, so its hash (what the Assistant
        was last told) is the same and no notice goes."""
        one = {"repos": {"/srv/shop": {"tasks": {"merge": "checks", "limit_carry_on": True, "notes": "x", "deploy": "ask"}}}}
        two = {"repos": {"/srv/shop": {"tasks": {"deploy": "ask", "notes": "x", "merge": "checks", "limit_carry_on": True}}}}
        a, b = assistant_settings.repo_lines(one), assistant_settings.repo_lines(two)
        self.assertEqual(a, b)
        self.assertIn("also deploy, limit carry on, notes", a[0])


if __name__ == "__main__":
    unittest.main()
