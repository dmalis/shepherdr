"""dmalis/shepherdr#736: a Full access Codex never gets --dangerously-bypass-hook-trust (Codex's docs keep it for
automation that vets hook sources, and Shepherdr vets nothing), so "Hooks need review" stays for the person in every
mode. Full access keeps its documented -c projects trust."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
from shepherdr_task import flags, launch, settings  # noqa: E402

BYPASS = "--dangerously-bypass-hook-trust"


class HookTrustStaysThePersons(unittest.TestCase):
    def setUp(self):
        self.repo = os.path.realpath(tempfile.mkdtemp(prefix="hook-trust-"))
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "x"], check=True)

    def argv(self, perm):
        return launch.own_argv(settings.argv_for({"agent": "codex", "perm": perm}), self.repo)

    def test_full_access_never_bypasses_hook_trust(self):
        full = self.argv("full")
        self.assertNotIn(BYPASS, full)
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", full)

    def test_full_access_keeps_its_documented_folder_trust(self):
        self.assertTrue([a for a in self.argv("full") if a.startswith("projects=") and "trusted" in a])

    def test_no_mode_bypasses_hook_trust(self):
        for perm in ("full", "auto", "approve", "read-only"):
            self.assertNotIn(BYPASS, self.argv(perm), perm)

    def test_the_person_cant_add_it_either(self):
        self.assertIn(BYPASS, flags.CODEX_REFUSED)   # upstream's: extra args never carry it


if __name__ == "__main__":
    unittest.main()
