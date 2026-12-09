"""The proven rollback a promote reads (tools/sync/proof.py; docs/specs/channels.md, "Phase 2"): the tag's exact commit
installed into a scratch root by its own install.sh, its own shepherdr-task writing task lists with archived Done tasks,
the fenced down steps to Stable's layout, and Stable's own reader counting every task. A tag whose down step loses
records fails the proof. Real code throughout: this tree's commit, with the archive's switch opened in a scratch
commit (as the switch's own change will), and an older install tag of this repo as Stable."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME, the agent's own terminal dropped)
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "tools"))
from sync import down, proof  # noqa: E402

STORE_PY = "mods/tasks/bin/shepherdr_task/store.py"
OLDER = "ours-3.2.31-4"        # an install tag whose store reads layout 1 (no archive)


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


@unittest.skipUnless(subprocess.run(["git", "-C", ROOT, "rev-parse", "--verify", "--quiet", f"refs/tags/{OLDER}"],
                                    capture_output=True).returncode == 0, f"needs the install tag {OLDER}")
class DownProof(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="proof-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "clone", "--quiet", "--shared", ROOT, self.repo], check=True)
        git(self.repo, "config", "user.email", "proof@example.invalid")
        git(self.repo, "config", "user.name", "Proof")
        git(self.repo, "fetch", "--quiet", ROOT, f"+refs/tags/{OLDER}:refs/tags/{OLDER}")
        self.base = git(self.repo, "rev-parse", f"{OLDER}^{{commit}}")
        self.assertEqual(down.layout_at(self.repo, self.base), 1)

    def tag(self, replace=()):
        """This tree's commit (the archive's switch is open in it since #1140) with any other change to its store, committed."""
        path = os.path.join(self.repo, STORE_PY)
        with open(path) as f:
            text = f.read()
        self.assertIn("ARCHIVE_READY = True", text)
        for a, b in replace:
            self.assertEqual(text.count(a), 1, a)
            text = text.replace(a, b)
        with open(path, "w") as f:
            f.write(text)
        git(self.repo, "commit", "--quiet", "--allow-empty", "-am", "this tree, with the archive's switch open")
        return git(self.repo, "rev-parse", "HEAD")

    def test_the_down_steps_keep_every_task_the_tag_wrote_for_stables_reader(self):
        out = proof.down_proof(self.repo, self.tag(), self.base, scratch=os.path.join(self.tmp, "s"))
        self.assertEqual(out, {"lists": 2, "tasks": 34, "steps": 1})

    def test_a_down_step_that_loses_records_fails_the_proof(self):
        sha = self.tag(replace=(("DOWN = {2: fold_archive}", "DOWN = {2: lambda path: None}"),))
        with self.assertRaises(proof.Failed) as e:
            proof.down_proof(self.repo, sha, self.base, scratch=os.path.join(self.tmp, "s"))
        self.assertIn("reader", e.exception.why)

    def test_a_tag_that_doesnt_install_fails_the_proof(self):
        with open(os.path.join(self.repo, "install.sh"), "w") as f:
            f.write("#!/bin/sh\necho broken >&2\nexit 3\n")
        git(self.repo, "commit", "--quiet", "-am", "a broken installer")
        with self.assertRaises(proof.Failed) as e:
            proof.down_proof(self.repo, git(self.repo, "rev-parse", "HEAD"), self.base)
        self.assertEqual(e.exception.step, "install")


if __name__ == "__main__":
    unittest.main()
