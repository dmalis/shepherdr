"""`fork/bin/release-check`: the "Read upstream releases" schedule's check (the upstream-releases skill). It runs as a
subprocess against a real git checkout whose `upstream` remote names upstream's GitHub URL and reaches a scratch repo
through an `insteadOf` rule. Nothing reaches GitHub. Made-up versions only."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)

import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402

CHECK = os.path.join(ROOT, "fork", "bin", "release-check")
UPSTREAM_URL = "https://github.com/eliasstravik/shepherdr"


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


class ReleaseCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.upstream = os.path.join(self.tmp, "upstream")
        self.space = os.path.join(self.tmp, "space")
        self.private = os.path.join(self.space, ".private")
        for repo in (self.upstream, self.space):
            os.makedirs(repo)
            git(repo, "init", "-q", "-b", "main")
            git(repo, "config", "user.email", "test@example.invalid")
            git(repo, "config", "user.name", "Test")
        git(self.upstream, "commit", "-q", "--allow-empty", "-m", "first")
        git(self.space, "remote", "add", "upstream", UPSTREAM_URL)
        git(self.space, "config", f"url.{self.upstream}.insteadOf", UPSTREAM_URL)
        os.makedirs(self.private)

    def tag(self, *names):
        for name in names:
            git(self.upstream, "commit", "-q", "--allow-empty", "-m", name)
            git(self.upstream, "tag", "-a", name, "-m", name)

    def record(self, read):
        self.record_raw(json.dumps({"read": read}))

    def record_raw(self, text):
        with open(os.path.join(self.private, "upstream-releases.json"), "w") as f:
            f.write(text)

    def run_check(self):
        r = subprocess.run([sys.executable, CHECK, "--dir", self.private, "--repo", self.space],
                           capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def test_releases_after_the_one_read_start_a_run_oldest_first(self):
        self.tag("v3.2.30", "v3.2.31", "v3.2.32", "v3.10.0", "v3.3.0-rc1")
        self.record("v3.2.31")
        self.assertEqual(self.run_check(), (0, "new upstream release v3.2.32\nnew upstream release v3.10.0", ""))

    def test_an_issue_whose_handoff_failed_starts_a_run_with_no_new_release(self):
        self.tag("v3.2.31")
        self.record_raw(json.dumps({"read": "v3.2.31", "unsent": ["https://github.com/dmalis/shepherdr/issues/9001"]}))
        self.assertEqual(self.run_check(), (
            0, "filed issue not handed to the Assistant yet: https://github.com/dmalis/shepherdr/issues/9001", ""))

    def test_unsent_that_isnt_a_list_of_links_is_a_failed_check(self):
        self.tag("v3.2.31")
        for unsent in ("x", [1], [""]):
            self.record_raw(json.dumps({"read": "v3.2.31", "unsent": unsent}))
            code, _, err = self.run_check()
            self.assertEqual(code, 255, unsent)
            self.assertIn("unsent isn't a list of issue links", err)

    def test_the_first_runs_checkpoint_is_a_record_the_check_takes(self):
        """The skill's first write, before any unsent link: with nothing newer the check says nothing to do (1),
        never a failed check (255) as a record with only `unsent` is."""
        self.tag("v3.2.31")
        self.record_raw(json.dumps({"unsent": ["https://github.com/dmalis/shepherdr/issues/9001"]}))
        self.assertEqual(self.run_check()[0], 255, "a record without the checkpoint is refused")
        with open(os.path.join(ROOT, "fork", "sync", "last-sync.json")) as f:
            tag = json.load(f)["tag"]
        self.record_raw(json.dumps({"read": tag, "unsent": []}))
        self.assertEqual(self.run_check(), (1, f"no upstream release after {tag}", ""))

    def test_nothing_newer_starts_no_run(self):
        self.tag("v3.2.30", "v3.2.31")
        self.record("v3.2.31")
        self.assertEqual(self.run_check(), (1, "no upstream release after v3.2.31", ""))

    def test_no_record_yet_starts_the_first_run(self):
        self.tag("v3.2.31")
        code, out, _ = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("no release recorded as read yet", out)

    def test_a_record_that_cant_be_read_is_a_failed_check(self):
        self.tag("v3.2.31")
        for text in ("{not json", "[]"):
            self.record_raw(text)
            code, out, err = self.run_check()
            self.assertEqual((code, out), (255, ""), text)
            self.assertIn("upstream-releases.json can't be read", err)

    def test_a_record_that_cant_be_opened_is_a_failed_check_the_scheduler_says(self):
        """Through the scheduler's own check (schedule_gate.run_check): a failed check is said, never "nothing"."""
        sys.path.insert(0, os.path.join(ROOT, "mods", "tasks", "bin"))
        import shepherdr_task.schedule_gate as gate
        self.tag("v3.2.32")
        os.makedirs(os.path.join(self.private, "upstream-releases.json"))     # a folder where the record should be
        job = {"id": 1, "why": ["every 4 hours"], "folder": self.space,
               "command": f"{sys.executable} {CHECK} --dir {self.private} --repo {self.space}"}
        kind, why = gate.run_check(job)
        self.assertEqual(kind, "failed")
        self.assertIn("upstream-releases.json can't be read", why)

    def test_a_record_that_names_no_release_is_a_failed_check_never_nothing_to_do(self):
        """A failed check (255) is said by the scheduler; 1 would skip every new release silently."""
        self.tag("v3.2.32")
        for read in (32, None, "3.2.31", "latest"):
            self.record(read)
            code, out, err = self.run_check()
            self.assertEqual((code, out), (255, ""), read)
            self.assertIn("names no release", err)

    def test_an_upstream_remote_that_isnt_upstream_is_a_failed_check(self):
        self.tag("v3.2.32")
        self.record("v3.2.31")
        git(self.space, "remote", "set-url", "upstream", "https://github.com/someone/else")
        code, _, err = self.run_check()
        self.assertEqual(code, 255)
        self.assertIn("the upstream remote isn't eliasstravik/shepherdr", err)

    def test_unreachable_upstream_is_a_failed_check(self):
        self.record("v3.2.31")
        shutil.rmtree(self.upstream)
        code, _, err = self.run_check()
        self.assertEqual(code, 255)
        self.assertIn("upstream's tags can't be read", err)


if __name__ == "__main__":
    unittest.main()
