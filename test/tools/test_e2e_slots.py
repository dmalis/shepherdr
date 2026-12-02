"""The e2e runner's fixed clone folders (test/e2e/slots.py, dmalis/shepherdr#881): a slot's clone is reset to the
starting commit between runs, a run takes a free slot under a lock, and a run stops before any agent starts when
Claude Code's own record doesn't trust the slot's folders. Real throwaway git repos and lock files; the trust record is
a fake config file passed by path, never the real one."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "test"))
import home_guard  # noqa: E402,F401  (first: a throwaway HOME)

import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from unittest import mock  # noqa: E402
import unittest  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "test", "e2e"))
import run  # noqa: E402
import scratch_repo  # noqa: E402
import setups  # noqa: E402
import slots  # noqa: E402


def git(cwd, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", *args], cwd=cwd,
                       capture_output=True, text=True)
    assert r.returncode == 0, f"git {' '.join(args)}: {r.stderr}"
    return r.stdout.strip()


def read(path):
    with open(path) as f:
        return f.read()


def write(folder, name, text="x\n"):
    with open(os.path.join(folder, name), "w") as f:
        f.write(text)


class Remote:
    """A bare 'GitHub' with main at one commit, in a folder of its own."""

    def __init__(self, root):
        self.url = os.path.join(root, "remote.git")
        work = os.path.join(root, "seed")
        os.makedirs(work)
        git(work, "init", "-q", "-b", "main")
        write(work, "app.py", "one\n")
        write(work, ".gitignore", "*.log\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "start")
        git(root, "clone", "-q", "--bare", work, self.url)
        self.work = work

    def start(self):
        return git(self.url, "rev-parse", "main")

    def force_new_start(self):
        """What the scratch repo's reset does each run: main becomes a different commit, by force."""
        git(self.work, "commit", "-q", "--amend", "-m", "start again", "--date", "2030-01-01T00:00:00")
        git(self.work, "push", "-q", "--force", self.url, "main")


class Clone(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.remote = Remote(self.tmp.name)
        self.folder = os.path.join(self.tmp.name, "slot-1", "e2e-careful")

    def dirty(self):
        """Everything a run leaves behind: files, ignored files, branches, worktrees, a commit on main, a stash."""
        write(self.folder, "app.py", "edited\n")
        write(self.folder, "new.txt")
        write(self.folder, "debug.log")
        os.makedirs(os.path.join(self.folder, "node_modules", "pkg"))
        write(os.path.join(self.folder, "node_modules", "pkg"), "index.js")
        git(self.folder, "branch", "task/old-work")
        wt = os.path.join(self.tmp.name, "slot-1", "worktrees", "e2e-careful", "task-1")
        git(self.folder, "worktree", "add", "-q", "-b", "task/in-a-worktree", wt)
        write(wt, "worker.txt")
        git(self.folder, "commit", "-q", "--allow-empty", "-m", "a commit a run made on main")
        return wt

    def test_a_missing_clone_is_cloned_at_the_start(self):
        sha = slots.ready_clone(self.folder, self.remote.url)
        self.assertEqual(git(self.folder, "rev-parse", "HEAD"), self.remote.start())
        self.assertEqual(sha, self.remote.start())

    def test_the_reset_removes_files_branches_and_worktrees_a_run_left(self):
        slots.ready_clone(self.folder, self.remote.url)
        wt = self.dirty()
        slots.ready_clone(self.folder, self.remote.url)
        self.assertEqual(git(self.folder, "rev-parse", "HEAD"), self.remote.start())
        self.assertEqual(git(self.folder, "status", "--porcelain", "--ignored"), "")
        self.assertEqual(sorted(os.listdir(self.folder)), [".git", ".gitignore", "app.py"])
        self.assertEqual(read(os.path.join(self.folder, "app.py")), "one\n")
        self.assertEqual(git(self.folder, "for-each-ref", "refs/heads", "--format=%(refname:short)"), "main")
        self.assertEqual(git(self.folder, "branch", "--show-current"), "main")
        self.assertFalse(os.path.exists(wt))
        self.assertEqual(git(self.folder, "worktree", "list", "--porcelain").count("worktree "), 1)

    def test_the_reset_works_from_another_branch_and_a_detached_head(self):
        slots.ready_clone(self.folder, self.remote.url)
        git(self.folder, "checkout", "-q", "-b", "task/x")
        write(self.folder, "app.py", "on a branch\n")
        git(self.folder, "commit", "-q", "-am", "work")
        git(self.folder, "checkout", "-q", "--detach")
        slots.ready_clone(self.folder, self.remote.url)
        self.assertEqual(git(self.folder, "branch", "--show-current"), "main")
        self.assertEqual(git(self.folder, "rev-parse", "HEAD"), self.remote.start())

    def test_a_nested_repository_a_run_left_goes_too(self):
        slots.ready_clone(self.folder, self.remote.url)
        nested = os.path.join(self.folder, "vendor")
        os.makedirs(nested)
        git(nested, "init", "-q")
        slots.ready_clone(self.folder, self.remote.url)
        self.assertFalse(os.path.exists(nested))

    def test_the_starting_commit_is_the_remote_mains_as_it_is_now(self):
        slots.ready_clone(self.folder, self.remote.url)
        before = self.remote.start()
        self.remote.force_new_start()
        self.assertNotEqual(self.remote.start(), before)
        sha = slots.ready_clone(self.folder, self.remote.url)
        self.assertEqual(sha, self.remote.start())
        self.assertEqual(git(self.folder, "rev-parse", "HEAD"), self.remote.start())

    def test_the_folder_stays_the_same_one(self):
        slots.ready_clone(self.folder, self.remote.url)
        marker = os.stat(os.path.join(self.folder, ".git")).st_ino
        slots.ready_clone(self.folder, self.remote.url)
        self.assertEqual(os.stat(os.path.join(self.folder, ".git")).st_ino, marker)

    def test_a_folder_that_is_not_the_scratch_clone_is_refused_not_wiped(self):
        os.makedirs(self.folder)
        write(self.folder, "mine.txt", "someone's work\n")
        with self.assertRaises(slots.SlotError) as e:
            slots.ready_clone(self.folder, self.remote.url)
        self.assertIn(self.folder, str(e.exception))
        self.assertTrue(os.path.exists(os.path.join(self.folder, "mine.txt")))

    def test_a_clone_of_another_repository_is_refused_not_wiped(self):
        other = Remote(os.path.join(self.tmp.name, "other"))   # a second remote
        slots.ready_clone(self.folder, other.url)
        write(self.folder, "mine.txt")
        with self.assertRaises(slots.SlotError):
            slots.ready_clone(self.folder, self.remote.url)
        self.assertTrue(os.path.exists(os.path.join(self.folder, "mine.txt")))

    def test_a_worktree_somebody_made_elsewhere_is_refused_and_nothing_is_removed(self):
        slots.ready_clone(self.folder, self.remote.url)
        theirs = os.path.join(self.tmp.name, "my-own-worktree")
        git(self.folder, "worktree", "add", "-q", "-b", "my-branch", theirs)
        write(theirs, "work.txt", "a developer's work\n")
        write(self.folder, "left.txt")
        with self.assertRaises(slots.SlotError) as e:
            slots.ready_clone(self.folder, self.remote.url)
        self.assertIn(theirs, str(e.exception))
        self.assertEqual(read(os.path.join(theirs, "work.txt")), "a developer's work\n")
        self.assertTrue(os.path.exists(os.path.join(self.folder, "left.txt")), "nothing was reset")
        self.assertIn("my-branch", git(self.folder, "branch", "--list"))

    def test_a_stale_worktree_record_is_cleared_and_a_folder_that_replaced_it_is_kept(self):
        slots.ready_clone(self.folder, self.remote.url)
        wt = os.path.join(self.tmp.name, "slot-1", "worktrees", "e2e-careful", "task-1")
        git(self.folder, "worktree", "add", "-q", "-b", "task/x", wt)
        shutil.rmtree(wt)
        os.makedirs(wt)   # somebody's folder, made where the checkout was
        write(wt, "theirs.txt", "not a checkout\n")
        slots.ready_clone(self.folder, self.remote.url)
        self.assertEqual(git(self.folder, "worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertEqual(read(os.path.join(wt, "theirs.txt")), "not a checkout\n")

    def test_a_worktrees_folder_that_links_out_of_the_slot_is_refused_and_nothing_in_it_is_removed(self):
        slots.ready_clone(self.folder, self.remote.url)
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.tmp.name, "slot-1", "worktrees"))
        theirs = os.path.join(outside, "e2e-careful", "mine")
        git(self.folder, "worktree", "add", "-q", "-b", "my-branch", theirs)
        write(theirs, "work.txt", "a developer's work\n")
        with self.assertRaises(slots.SlotError):
            slots.ready_clone(self.folder, self.remote.url)
        self.assertEqual(read(os.path.join(theirs, "work.txt")), "a developer's work\n")
        with self.assertRaises(slots.SlotError):
            slots.tidy_worktrees(os.path.join(self.tmp.name, "slot-1"), set())
        self.assertEqual(read(os.path.join(theirs, "work.txt")), "a developer's work\n")

    def test_an_unrelated_folder_or_link_in_the_worktrees_folder_stops_the_run_and_stays(self):
        root = os.path.join(self.tmp.name, "slot-1")
        slots.ready_clone(self.folder, self.remote.url)
        os.makedirs(os.path.join(root, "worktrees", "someone"))
        write(os.path.join(root, "worktrees", "someone"), "theirs.txt", "not made by the runner\n")
        os.symlink(self.tmp.name, os.path.join(root, "worktrees", "a-link"))
        found = slots.strays(root)
        self.assertEqual(sorted(os.path.basename(p) for p in found), ["a-link", "theirs.txt"])
        with self.assertRaises(slots.SlotError) as e:
            slots.tidy_worktrees(root, set())
        self.assertIn("theirs.txt", str(e.exception))
        self.assertEqual(read(os.path.join(root, "worktrees", "someone", "theirs.txt")), "not made by the runner\n")
        self.assertTrue(os.path.islink(os.path.join(root, "worktrees", "a-link")))
        self.assertTrue(os.path.isdir(self.tmp.name))

    def test_a_registered_worktree_is_not_a_stray(self):
        root = os.path.join(self.tmp.name, "slot-1")
        slots.ready_clone(self.folder, self.remote.url)
        wt = os.path.join(root, "worktrees", "e2e-careful", "task-1")
        git(self.folder, "worktree", "add", "-q", "-b", "task/x", wt)
        write(wt, "work.txt")
        self.assertEqual(slots.strays(root), [])

    def test_a_slot_that_is_a_link_is_refused_by_the_reset(self):
        real = os.path.join(self.tmp.name, "real-slot")
        slots.ready_clone(os.path.join(real, "e2e-careful"), self.remote.url)
        write(os.path.join(real, "e2e-careful"), "left.txt")
        os.symlink(real, os.path.join(self.tmp.name, "slot-1"))
        with self.assertRaises(slots.SlotError):
            slots.reset_clone(self.folder, self.remote.url)
        self.assertTrue(os.path.exists(os.path.join(real, "e2e-careful", "left.txt")))

    def test_tidying_removes_empty_folders_the_run_made_and_never_one_it_found(self):
        root = os.path.join(self.tmp.name, "slot-1")
        theirs = os.path.join(root, "worktrees", "a-developers-empty-folder")
        os.makedirs(theirs)
        before = slots.folders_in(root)
        os.makedirs(os.path.join(root, "worktrees", "e2e-careful", "empty"))
        os.makedirs(os.path.join(root, "worktrees", "e2e-mvp"))
        slots.tidy_worktrees(root, before)
        self.assertFalse(os.path.exists(os.path.join(root, "worktrees", "e2e-careful")), "made by the run, empty: gone")
        self.assertFalse(os.path.exists(os.path.join(root, "worktrees", "e2e-mvp")))
        self.assertTrue(os.path.isdir(theirs), "an empty folder that was there before the run is not the runner's to remove")
        self.assertTrue(os.path.isdir(os.path.join(root, "worktrees")), "nor is the worktrees folder it found")
        os.makedirs(os.path.join(root, "worktrees", "e2e-mvp"))
        write(os.path.join(root, "worktrees", "e2e-mvp"), "keep.txt")
        with self.assertRaises(slots.SlotError):
            slots.tidy_worktrees(root, before)
        self.assertTrue(os.path.exists(os.path.join(root, "worktrees", "e2e-mvp", "keep.txt")))

    def test_a_worktrees_folder_the_run_made_goes_with_its_empty_folders(self):
        root = os.path.join(self.tmp.name, "slot-1")
        before = slots.folders_in(root)   # none: there is no worktrees folder yet
        os.makedirs(os.path.join(root, "worktrees", "e2e-careful"))
        slots.tidy_worktrees(root, before)
        self.assertFalse(os.path.exists(os.path.join(root, "worktrees")))

    # the destructive step checks what it resets, whoever calls it, and goes back to the commit it was given
    def test_a_reset_of_a_folder_that_is_not_the_scratch_clone_touches_nothing(self):
        other = Remote(os.path.join(self.tmp.name, "other"))
        slots.ready_clone(self.folder, other.url)
        write(self.folder, "mine.txt")
        with self.assertRaises(slots.SlotError):
            slots.reset_clone(self.folder, self.remote.url)
        self.assertTrue(os.path.exists(os.path.join(self.folder, "mine.txt")))
        plain = os.path.join(self.tmp.name, "plain")
        os.makedirs(plain)
        write(plain, "mine.txt")
        with self.assertRaises(slots.SlotError):
            slots.reset_clone(plain, self.remote.url)
        self.assertTrue(os.path.exists(os.path.join(plain, "mine.txt")))

    def test_a_reset_goes_back_to_the_commit_given_not_to_the_remote_main_that_moved_on(self):
        start = slots.ready_clone(self.folder, self.remote.url)
        write(self.remote.work, "landed.py")   # a task landed on the remote main during the run
        git(self.remote.work, "add", "-A")
        git(self.remote.work, "commit", "-q", "-m", "a task landed")
        git(self.remote.work, "push", "-q", self.remote.url, "main")
        self.assertNotEqual(self.remote.start(), start)
        slots.reset_clone(self.folder, self.remote.url, start)
        self.assertEqual(git(self.folder, "rev-parse", "HEAD"), start)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "landed.py")))


class Lock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_a_slot_is_a_numbered_folder_under_the_test_folders_e2e(self):
        s = slots.take_slot(self.tmp.name, lambda *_: None)
        self.addCleanup(s.release)
        self.assertEqual(s.n, 1)
        self.assertEqual(s.root, os.path.join(self.tmp.name, "e2e", "slot-1"))
        self.assertTrue(os.path.isdir(s.root))
        self.assertEqual(s.clone("careful"), os.path.join(self.tmp.name, "e2e", "slot-1", "e2e-careful"))
        self.assertEqual(s.worktrees, os.path.join(s.root, "worktrees"))

    def test_a_slot_folder_that_is_a_link_is_refused_and_the_lock_let_go(self):
        base = os.path.join(self.tmp.name, "e2e")
        real = os.path.join(self.tmp.name, "elsewhere")
        os.makedirs(base)
        os.makedirs(real)
        os.symlink(real, os.path.join(base, "slot-1"))
        lock = os.path.join(self.tmp.name, "locks", "owner-repo.lock")
        with self.assertRaises(slots.SlotError) as e:
            slots.take_slot(self.tmp.name, lambda *_: None, scratch_lock=lock)
        self.assertIn("link", str(e.exception))
        self.assertEqual(os.listdir(real), [], "nothing was made in the folder it linked to")
        os.remove(os.path.join(base, "slot-1"))
        slots.take_slot(self.tmp.name, lambda *_: None, poll_s=0.01, scratch_lock=lock).release()   # both locks were let go

    def test_a_second_run_waits_for_the_slot_and_says_so_then_takes_it(self):
        first = slots.take_slot(self.tmp.name, lambda *_: None)
        said, got = [], []

        def second():
            got.append(slots.take_slot(self.tmp.name, lambda *a: said.append(" ".join(map(str, a))), poll_s=0.01))

        t = threading.Thread(target=second)
        t.start()
        deadline = time.time() + 5
        while not said and time.time() < deadline:
            time.sleep(0.01)
        self.assertTrue(said, "a run with no free slot says it waits")
        self.assertIn("wait", said[0].lower())
        self.assertIn("slot", said[0].lower())
        time.sleep(0.2)
        self.assertEqual(got, [], "the second run holds no slot while the first has it")
        first.release()
        t.join(5)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].n, 1)
        got[0].release()

    def test_it_says_it_waits_once_not_on_every_poll(self):
        first = slots.take_slot(self.tmp.name, lambda *_: None)
        said = []
        t = threading.Thread(target=lambda: slots.take_slot(self.tmp.name, lambda *a: said.append(a), poll_s=0.01).release())
        t.start()
        time.sleep(0.3)
        first.release()
        t.join(5)
        self.assertEqual(len(said), 1)

    def test_a_released_slot_can_be_taken_again(self):
        slots.take_slot(self.tmp.name, lambda *_: None).release()
        s = slots.take_slot(self.tmp.name, lambda *_: None, poll_s=0.01)
        self.assertEqual(s.n, 1)
        s.release()

    def test_the_lock_dies_with_its_process(self):
        """A run killed in the middle (SIGKILL) holds no slot: the lock is the kernel's, not a file that stays."""
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import slots; "
                "slots.take_slot(sys.argv[2], lambda *a: None); print('held', flush=True); import time; time.sleep(60)")
        p = subprocess.Popen([sys.executable, "-I", "-c", code, os.path.join(ROOT, "test", "e2e"), self.tmp.name],
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), "held")
        said = []
        t = threading.Thread(target=lambda: said.append(slots.take_slot(self.tmp.name, lambda *a: None, poll_s=0.02)))
        t.start()
        time.sleep(0.2)
        self.assertEqual(said, [])
        p.kill()
        p.wait()
        t.join(5)
        self.assertEqual(len(said), 1)
        said[0].release()


class ScratchLock(unittest.TestCase):
    """Two runs on different test folders still share the one GitHub scratch repo: its lock is held as well."""

    def test_a_run_in_another_test_folder_waits_for_the_scratch_repository(self):
        a, b = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        self.addCleanup(b.cleanup)
        lock = os.path.join(a.name, "locks", "owner-repo.lock")
        first = slots.take_slot(a.name, lambda *_: None, scratch_lock=lock)
        said, got = [], []
        t = threading.Thread(target=lambda: got.append(slots.take_slot(b.name, lambda *x: said.append(x), poll_s=0.01, scratch_lock=lock)))
        t.start()
        time.sleep(0.3)
        self.assertEqual(got, [], "another test folder is no way round the one scratch repository")
        self.assertEqual(len(said), 1)
        self.assertIn("scratch", said[0][0])
        first.release()
        t.join(5)
        self.assertEqual(len(got), 1)
        got[0].release()

    def test_two_retries_wait_while_an_old_run_holds_the_locks_and_only_one_goes_after(self):
        """The locks are the kernel's, held for the whole run: while the old run lives, two retries from two other test
        folders both wait and neither proceeds; once it dies one of them takes the slot, the other still waits."""
        a, b, c = (tempfile.TemporaryDirectory() for _ in range(3))
        for d in (a, b, c):
            self.addCleanup(d.cleanup)
        lock = os.path.join(a.name, "locks", "owner-repo.lock")
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import slots; "
                "slots.take_slot(sys.argv[2], lambda *a: None, scratch_lock=sys.argv[3]); print('held', flush=True); "
                "import time; time.sleep(60)")
        old = subprocess.Popen([sys.executable, "-I", "-c", code, os.path.join(ROOT, "test", "e2e"), a.name, lock],
                               stdout=subprocess.PIPE, text=True)
        self.addCleanup(old.stdout.close)
        self.addCleanup(old.kill)
        self.assertEqual(old.stdout.readline().strip(), "held")
        got = []
        threads = [threading.Thread(daemon=True, target=lambda d=d: got.append(slots.take_slot(
            d.name, lambda *_: None, poll_s=0.02, scratch_lock=lock))) for d in (b, c)]
        for th in threads:
            th.start()
        time.sleep(0.3)
        self.assertEqual(got, [], "neither retry proceeds while the old run holds the locks")
        old.kill()
        old.wait()
        deadline = time.time() + 5
        while not got and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(0.3)
        self.assertEqual(len(got), 1, "one retry goes, the other waits for it")
        got[0].release()
        for th in threads:
            th.join(5)
        self.assertEqual(len(got), 2)
        got[1].release()

    def test_a_retry_from_another_test_folder_stops_while_the_old_runs_agents_still_run(self):
        """The old run was killed hard: its locks are gone, its agents run on in its slot, under another test folder. The
        retry reads the old run's record, finds them, and stops before it resets anything."""
        a, b = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        self.addCleanup(b.cleanup)
        lock = os.path.join(a.name, "locks", "owner-repo.lock")
        config = os.path.join(a.name, "claude.json")
        old = slots.take_slot(a.name, lambda *_: None, scratch_lock=lock)
        slots.record_run(old)
        old.release()   # the kernel let go of it
        agent_dir = os.path.join(a.name, "e2e", "slot-1", "e2e-careful")
        os.makedirs(agent_dir)
        agent = subprocess.Popen(["sleep", "60"], cwd=agent_dir)
        self.addCleanup(agent.wait)
        self.addCleanup(agent.kill)
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(b.name, ["careful"], lambda *_: None, config, scratch_lock=lock)
        self.assertIn(str(agent.pid), str(e.exception))
        self.assertIn(a.name, str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(b.name, "e2e", "slot-1", "e2e-careful")), "nothing of the retry was made")
        s = slots.take_slot(b.name, lambda *_: None, poll_s=0.01, scratch_lock=lock)   # its locks were let go
        s.release()
        agent.kill()
        agent.wait()
        with open(config, "w") as f:
            json.dump({"projects": {os.path.join(b.name, "e2e", "slot-1", "e2e-careful"): {"hasTrustDialogAccepted": True}}}, f)
        s = slots.prepare(b.name, ["careful"], lambda *_: None, config, scratch_lock=lock)   # nothing runs now: it goes on
        s.release()
        with open(lock + ".run") as f:
            self.assertEqual(json.load(f)["slot"], os.path.join(b.name, "e2e", "slot-1"), "the record is the new run's now")

    def test_a_trust_stop_writes_no_record_so_a_later_shell_in_its_slot_blocks_nobody(self):
        a, b = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        self.addCleanup(b.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        config = os.path.join(a.name, "claude.json")
        with self.assertRaises(slots.TrustStop) as e:   # nothing is trusted: the run stops before it starts anything
            slots.prepare(a.name, ["main-breaks"], lambda *_: None, config, scratch_lock=lock)
        e.exception.slot.release()
        d = os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks")
        os.makedirs(d)
        p = subprocess.Popen(["sleep", "60"], cwd=d)   # the developer's shell, after the stop
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with self.assertRaises(slots.TrustStop) as t:   # the retry gets as far as its own trust check
            slots.prepare(b.name, ["mvp"], lambda *_: None, config, scratch_lock=lock)
        t.exception.slot.release()

    def test_after_a_run_that_ended_normally_a_shell_in_its_slot_blocks_nobody(self):
        """A run completes (its record is retired), a later run stops at its trust check, and the developer's shell sits
        in a clone of the first slot: a retry from another test folder goes on."""
        a, b = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        self.addCleanup(b.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        config = os.path.join(a.name, "claude.json")
        done = slots.take_slot(a.name, lambda *_: None, scratch_lock=lock)
        slots.record_run(done)
        slots.retire_run(done)
        done.release()
        self.assertIsNone(slots.previous_run(lock))
        with self.assertRaises(slots.TrustStop) as e:
            slots.prepare(a.name, ["main-breaks"], lambda *_: None, config, scratch_lock=lock)
        e.exception.slot.release()
        d = os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks")
        os.makedirs(d)
        p = subprocess.Popen(["sleep", "60"], cwd=d)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with open(config, "w") as f:   # the developer trusts the mvp clone of the retry's own test folder
            json.dump({"projects": {os.path.join(b.name, "e2e", "slot-1", "e2e-mvp"): {"hasTrustDialogAccepted": True}}}, f)
        retry = slots.prepare(b.name, ["mvp"], lambda *_: None, config, scratch_lock=lock)   # the trusted mvp retry goes on
        retry.release()

    def test_a_trust_stop_or_a_refusal_leaves_a_killed_runs_record_for_the_retry(self):
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        old = slots.take_slot(a.name, lambda *_: None, scratch_lock=lock)
        slots.record_run(old)
        old.release()   # killed: never retired
        with self.assertRaises(slots.TrustStop) as e:
            slots.prepare(a.name, ["mvp"], lambda *_: None, os.path.join(a.name, "claude.json"), scratch_lock=lock)
        e.exception.slot.release()
        self.assertEqual(slots.previous_run(lock), os.path.join(os.path.realpath(a.name), "e2e", "slot-1"))

    def test_the_record_is_an_absolute_path_whatever_the_test_folder_was_called(self):
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(a.name)
        s = slots.take_slot("rel-test-folder", lambda *_: None, scratch_lock=lock)
        slots.record_run(s)
        s.release()
        self.assertTrue(os.path.isabs(slots.previous_run(lock)))
        self.assertEqual(slots.previous_run(lock), os.path.join(os.path.realpath(a.name), "rel-test-folder", "e2e", "slot-1"))

    def test_a_slot_folder_in_another_test_folder_with_a_shell_in_a_clone_the_retry_leaves_alone_still_counts(self):
        """The retry cannot know which setups the old run picked, so any process in the old slot stops it."""
        a, b = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        self.addCleanup(b.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        config = os.path.join(a.name, "claude.json")
        old = slots.take_slot(a.name, lambda *_: None, scratch_lock=lock)
        slots.record_run(old)
        old.release()
        d = os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks")
        os.makedirs(d)
        p = subprocess.Popen(["sleep", "60"], cwd=d)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with self.assertRaises(slots.SlotError):
            slots.prepare(b.name, ["mvp"], lambda *_: None, config, scratch_lock=lock)

    def test_a_run_in_the_same_test_folder_is_judged_by_what_it_touches_only(self):
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        config = os.path.join(a.name, "claude.json")
        old = slots.take_slot(a.name, lambda *_: None, scratch_lock=lock)
        slots.record_run(old)
        slots.record_throwaway(old, "0123456789abcdef")
        old.release()
        d = os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks")
        os.makedirs(d)
        p = subprocess.Popen(["sleep", "60"], cwd=d)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with open(config, "w") as f:
            json.dump({"projects": {os.path.join(a.name, "e2e", "slot-1", "e2e-mvp"): {"hasTrustDialogAccepted": True}}}, f)
        slots.prepare(a.name, ["mvp"], lambda *_: None, config, scratch_lock=lock).release()

    def _killed_run(self, a, token="0123456789abcdef"):
        """A run killed hard: its locks are gone, its record (slot, and the throwaway's token) stays."""
        lock = os.path.join(a.name, "owner-repo.lock")
        old = slots.take_slot(a.name, lambda *_: None, scratch_lock=lock)
        slots.record_run(old)
        if token:
            slots.record_throwaway(old, token)
        old.release()
        return lock

    def _marked(self, cwd, token):
        """A process the throwaway marked (test/throwaway.py), as its service, core or an agent is."""
        os.makedirs(cwd, exist_ok=True)
        p = subprocess.Popen(["sleep", "60"], cwd=cwd, env={**os.environ, "SHEPHERDR_THROWAWAY": token})
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def _trusting(self, a, name="mvp"):
        config = os.path.join(a.name, "claude.json")
        with open(config, "w") as f:
            json.dump({"projects": {os.path.join(a.name, "e2e", "slot-1", f"e2e-{name}"): {"hasTrustDialogAccepted": True}}}, f)
        return config

    def test_a_survivor_of_the_recorded_run_in_a_clone_this_retry_does_not_pick_stops_it(self):
        """The earlier run was killed hard; its Assistant still runs in its own clone. A retry in the same slot with another
        setup must not reset the scratch repository under it: the run stops, naming the pid and the folder."""
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = self._killed_run(a)
        d = os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks")
        agent = self._marked(d, "0123456789abcdef")
        config = self._trusting(a)
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(a.name, ["mvp"], lambda *_: None, config, scratch_lock=lock)
        self.assertIn(str(agent.pid), str(e.exception))
        self.assertIn(d, str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(a.name, "e2e", "slot-1", "e2e-mvp")), "nothing of the retry was made")
        slots.take_slot(a.name, lambda *_: None, poll_s=0.01, scratch_lock=lock).release()   # the retry let go of its locks
        agent.kill()
        agent.wait()
        slots.prepare(a.name, ["mvp"], lambda *_: None, config, scratch_lock=lock).release()   # gone: the retry goes on

    def test_a_survivor_of_the_recorded_run_stops_the_retry_wherever_it_sits(self):
        """The throwaway's service runs from the Shepherdr checkout, not from a slot, and can start the run's Accept."""
        a, elsewhere = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        self.addCleanup(elsewhere.cleanup)
        lock = self._killed_run(a)
        service = self._marked(elsewhere.name, "0123456789abcdef")
        config = self._trusting(a)
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(a.name, ["mvp"], lambda *_: None, config, scratch_lock=lock)
        self.assertIn(str(service.pid), str(e.exception))
        self.assertIn(os.path.realpath(elsewhere.name), str(e.exception))
        self.assertTrue(service.poll() is None, "the runner never signals what it finds")

    def test_a_survivor_stops_a_retry_from_another_test_folder_too(self):
        a, b = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        self.addCleanup(b.cleanup)
        lock = self._killed_run(a)
        agent = self._marked(os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks", "web"), "0123456789abcdef")
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(b.name, ["mvp"], lambda *_: None, os.path.join(b.name, "claude.json"), scratch_lock=lock)
        self.assertIn(str(agent.pid), str(e.exception))

    def test_a_marked_process_of_another_throwaway_is_not_the_recorded_runs(self):
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = self._killed_run(a)
        self._marked(os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks"), "fedcba9876543210")   # a test's own throwaway
        config = self._trusting(a)
        slots.prepare(a.name, ["mvp"], lambda *_: None, config, scratch_lock=lock).release()

    def test_a_record_without_a_throwaway_id_cannot_tell_a_survivor_so_anything_in_its_slot_stops_the_retry(self):
        """A record from before the id was kept (or a run killed before it was written): nothing tells a survivor from a
        developer's shell, so the retry takes the cautious rule and stops for anything in that slot."""
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = self._killed_run(a, token=None)
        d = os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks")
        os.makedirs(d)
        agent = subprocess.Popen(["sleep", "60"], cwd=d)
        self.addCleanup(agent.wait)
        self.addCleanup(agent.kill)
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(a.name, ["mvp"], lambda *_: None, self._trusting(a), scratch_lock=lock)
        self.assertIn(str(agent.pid), str(e.exception))

    def test_a_record_without_a_throwaway_id_still_finds_the_survivors_by_the_runners_pid_wherever_they_sit(self):
        """The old record holds the runner's pid; the throwaway's session is named after it (ts<pid><4 hex>)."""
        a, elsewhere = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        self.addCleanup(elsewhere.cleanup)
        lock = self._killed_run(a, token=None)
        pid = json.load(open(lock + ".run"))["pid"]
        service = subprocess.Popen(["sleep", "60"], cwd=elsewhere.name, env={**os.environ, "SHEPHERDR_SESSION": f"ts{pid}ab12"})
        self.addCleanup(service.wait)
        self.addCleanup(service.kill)
        other = subprocess.Popen(["sleep", "60"], cwd=elsewhere.name, env={**os.environ, "SHEPHERDR_SESSION": f"ts{pid}1ab12"})
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(a.name, ["mvp"], lambda *_: None, self._trusting(a), scratch_lock=lock)
        self.assertIn(str(service.pid), str(e.exception))
        self.assertNotIn(str(other.pid), str(e.exception), "a session of another runner's pid is not this one's")

    def test_a_record_that_names_no_run_refuses_the_retry_and_says_so(self):
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        with open(lock + ".run", "w") as f:
            f.write("{not json")
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(a.name, ["mvp"], lambda *_: None, self._trusting(a), scratch_lock=lock)
        self.assertIn(lock + ".run", str(e.exception))
        self.assertIn("can't be found", str(e.exception))
        os.remove(lock + ".run")   # no record at all is no earlier run: it goes on
        slots.prepare(a.name, ["mvp"], lambda *_: None, self._trusting(a), scratch_lock=lock).release()

    def test_a_developers_shell_in_a_clone_this_retry_does_not_pick_is_named_and_does_not_stop_it(self):
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = self._killed_run(a)
        d = os.path.join(a.name, "e2e", "slot-1", "e2e-main-breaks")
        os.makedirs(d)
        env = {k: v for k, v in os.environ.items() if k != "SHEPHERDR_THROWAWAY"}
        shell = subprocess.Popen(["sleep", "60"], cwd=d, env=env)
        self.addCleanup(shell.wait)
        self.addCleanup(shell.kill)
        said = []
        slots.prepare(a.name, ["mvp"], lambda *x: said.append(" ".join(map(str, x))), self._trusting(a), scratch_lock=lock).release()
        self.assertEqual(len(said), 1, said)
        self.assertIn("left alone", said[0])
        self.assertIn(str(shell.pid), said[0])

    def test_the_throwaways_token_is_added_to_the_record_without_changing_the_slot(self):
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = self._killed_run(a)
        self.assertEqual(slots.previous_run(lock), os.path.join(os.path.realpath(a.name), "e2e", "slot-1"))
        with open(lock + ".run") as f:
            self.assertEqual(json.load(f)["token"], "0123456789abcdef")

    def test_a_run_records_its_throwaways_token(self):
        """The runner hands the throwaway's id to the record as soon as it has one, before anything starts."""
        import throwaway
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        s = slots.take_slot(a.name, lambda *_: None, scratch_lock=lock)
        self.addCleanup(s.release)
        slots.record_run(s)
        with mock.patch.object(throwaway, "Service", return_value=mock.Mock(token="aaaabbbbccccdddd")), \
                mock.patch.object(run, "tested_source", return_value={}):
            run.Run([], os.path.join(a.name, "out"), s, repo=mock.Mock())
        with open(lock + ".run") as f:
            self.assertEqual(json.load(f)["token"], "aaaabbbbccccdddd")

    def test_releasing_a_slot_lets_both_locks_go(self):
        a = tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup)
        lock = os.path.join(a.name, "owner-repo.lock")
        slots.take_slot(a.name, lambda *_: None, scratch_lock=lock).release()
        s = slots.take_slot(a.name, lambda *_: None, poll_s=0.01, scratch_lock=lock)
        s.release()


class Trust(unittest.TestCase):
    """Claude Code's own record of a trusted folder (~/.claude.json: projects[<folder>].hasTrustDialogAccepted), read
    only, from a fake file passed by path."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = os.path.join(self.tmp.name, "claude.json")
        self.a, self.b = os.path.join(self.tmp.name, "slot-1", "e2e-careful"), os.path.join(self.tmp.name, "slot-1", "e2e-mvp")

    def record(self, projects):
        with open(self.config, "w") as f:
            json.dump({"theme": "dark", "projects": projects}, f)

    def test_trusted_folders_pass(self):
        self.record({self.a: {"hasTrustDialogAccepted": True}, self.b: {"hasTrustDialogAccepted": True}})
        self.assertEqual(slots.untrusted([self.a, self.b], self.config), [])

    def test_the_folders_missing_from_the_record_are_named(self):
        self.record({self.a: {"hasTrustDialogAccepted": True}})
        self.assertEqual(slots.untrusted([self.a, self.b], self.config), [self.b])

    def test_a_folder_the_dialog_was_declined_for_is_not_trusted(self):
        self.record({self.a: {"hasTrustDialogAccepted": False}, self.b: {}})
        self.assertEqual(slots.untrusted([self.a, self.b], self.config), [self.a, self.b])

    def test_a_trusted_parent_does_not_cover_a_repository_below_it(self):
        """Claude Code asks for each repository's own trust (its changelog), so the test folder's trust is not enough."""
        parent = os.path.dirname(os.path.dirname(self.a))
        self.record({parent: {"hasTrustDialogAccepted": True}})
        self.assertEqual(slots.untrusted([self.a], self.config), [self.a])

    def test_a_missing_or_broken_record_trusts_nothing(self):
        self.assertEqual(slots.untrusted([self.a, self.b], self.config), [self.a, self.b])
        with open(self.config, "w") as f:
            f.write("{not json")
        self.assertEqual(slots.untrusted([self.a, self.b], self.config), [self.a, self.b])
        self.record("not an object")
        self.assertEqual(slots.untrusted([self.a], self.config), [self.a])

    def test_a_link_to_the_folder_is_matched_by_its_real_path(self):
        real = os.path.join(self.tmp.name, "real")
        os.makedirs(real)
        link = os.path.join(self.tmp.name, "link")
        os.symlink(real, link)
        self.record({os.path.realpath(real): {"hasTrustDialogAccepted": True}})
        self.assertEqual(slots.untrusted([link], self.config), [])

    def test_the_check_only_reads_the_record(self):
        self.record({self.a: {"hasTrustDialogAccepted": True}})
        before = (read(self.config), os.stat(self.config).st_mtime_ns)
        slots.untrusted([self.a, self.b], self.config)
        self.assertEqual((read(self.config), os.stat(self.config).st_mtime_ns), before)
        os.remove(self.config)
        slots.untrusted([self.a], self.config)
        self.assertFalse(os.path.exists(self.config), "a missing record is never made")

    def test_the_stop_names_every_folder_to_trust_and_how(self):
        text = slots.trust_stop([self.a, self.b])
        self.assertTrue(text.startswith("trust these folders first:"))
        for folder in (self.a, self.b):
            self.assertIn(folder, text)
        self.assertIn("claude", text)
        self.assertIn("Yes, I trust this folder", text)

    def test_the_record_is_the_one_in_the_home_the_agents_get(self):
        """The throwaway starts its agents with HOME and no CLAUDE_CONFIG_DIR (test/throwaway.py), so a caller's own
        CLAUDE_CONFIG_DIR is no other profile to read."""
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/elsewhere"}):
            self.assertEqual(slots.claude_record("/h"), "/h/.claude.json")


class Prepare(unittest.TestCase):
    """What a run does before any agent starts: take a slot, check its folders' trust, stop with the list when short."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = os.path.join(self.tmp.name, "claude.json")

    def test_it_stops_naming_the_folders_and_keeps_the_slot_for_its_catcher(self):
        with open(self.config, "w") as f:
            json.dump({"projects": {}}, f)
        with self.assertRaises(slots.TrustStop) as e:
            slots.prepare(self.tmp.name, ["careful", "mvp"], lambda *_: None, self.config)
        text = str(e.exception)
        self.assertTrue(text.startswith("trust these folders first:"))
        for name in ("careful", "mvp"):
            self.assertIn(os.path.join(self.tmp.name, "e2e", "slot-1", f"e2e-{name}"), text)
        self.assertNotIn("e2e-ask-first", text, "only the setups picked")
        self.assertEqual(e.exception.folders[0], os.path.join(self.tmp.name, "e2e", "slot-1", "e2e-careful"))
        said = []
        t = threading.Thread(target=lambda: said.append(slots.take_slot(self.tmp.name, lambda *_: None, poll_s=0.01)))
        t.start()
        time.sleep(0.2)
        self.assertEqual(said, [], "the trust stop's folders are made under the lock")
        e.exception.slot.release()
        t.join(5)
        self.assertEqual(len(said), 1)
        said[0].release()

    def test_it_stops_when_something_still_runs_in_the_slot_and_lets_the_slot_go(self):
        """A run killed hard leaves its throwaway's agents running while the kernel drops the lock: the next run must not
        reset the folders under them."""
        root = os.path.join(self.tmp.name, "e2e", "slot-1")
        os.makedirs(os.path.join(root, "e2e-careful"))
        p = subprocess.Popen(["sleep", "60"], cwd=os.path.join(root, "e2e-careful"))
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(self.tmp.name, ["careful"], lambda *_: None, self.config)
        self.assertIn(str(p.pid), str(e.exception))
        self.assertIn("still runs", str(e.exception))
        slots.take_slot(self.tmp.name, lambda *_: None, poll_s=0.01).release()   # the lock was let go
        p.kill()
        p.wait()
        with self.assertRaises(slots.TrustStop) as t:   # nothing runs now: on to the trust check
            slots.prepare(self.tmp.name, ["careful"], lambda *_: None, self.config)
        t.exception.slot.release()

    def _sleeper(self, folder):
        os.makedirs(folder, exist_ok=True)
        p = subprocess.Popen(["sleep", "60"], cwd=folder)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def _trust_all(self, names):
        with open(self.config, "w") as f:
            json.dump({"projects": {os.path.join(self.tmp.name, "e2e", "slot-1", f"e2e-{n}"): {"hasTrustDialogAccepted": True}
                                    for n in names}}, f)

    def test_a_process_in_a_setup_this_run_does_not_pick_does_not_stop_it(self):
        """A shell left in another setup's clone is not in anything this run resets or uses: it is named, not a stop."""
        root = os.path.join(self.tmp.name, "e2e", "slot-1")
        other = os.path.join(root, "e2e-main-breaks")
        p = self._sleeper(other)
        self._trust_all(["mvp"])
        said = []
        s = slots.prepare(self.tmp.name, ["mvp"], lambda *a: said.append(" ".join(map(str, a))), self.config)
        self.addCleanup(s.release)
        self.assertEqual(s.n, 1)
        self.assertEqual(len(said), 1, said)
        self.assertIn("left alone", said[0])
        self.assertIn(other, said[0])
        self.assertIn("is in use", said[0])
        self.assertIn(str(p.pid), said[0])

    def test_a_process_in_a_picked_setups_clone_stops_the_run(self):
        root = os.path.join(self.tmp.name, "e2e", "slot-1")
        p = self._sleeper(os.path.join(root, "e2e-mvp", "web"))   # anywhere inside the clone
        self._trust_all(["mvp"])
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(self.tmp.name, ["mvp"], lambda *_: None, self.config)
        self.assertIn(str(p.pid), str(e.exception))
        self.assertIn("still runs", str(e.exception))
        slots.take_slot(self.tmp.name, lambda *_: None, poll_s=0.01).release()   # the lock was let go

    def test_a_process_started_in_the_slot_folder_itself_stops_the_run(self):
        """The run's own `shepherdr-task tick` starts in the slot folder and can outlive a killed run."""
        root = os.path.join(self.tmp.name, "e2e", "slot-1")
        p = self._sleeper(root)
        self._trust_all(["mvp"])
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(self.tmp.name, ["mvp"], lambda *_: None, self.config)
        self.assertIn(str(p.pid), str(e.exception))

    def test_two_processes_in_one_unpicked_clone_are_one_line(self):
        other = os.path.join(self.tmp.name, "e2e", "slot-1", "e2e-main-breaks")
        a, b = self._sleeper(other), self._sleeper(os.path.join(other, "web"))
        self._trust_all(["mvp"])
        said = []
        s = slots.prepare(self.tmp.name, ["mvp"], lambda *x: said.append(" ".join(map(str, x))), self.config)
        self.addCleanup(s.release)
        self.assertEqual(len(said), 1, said)
        self.assertIn(str(a.pid), said[0])
        self.assertIn(str(b.pid), said[0])

    def test_a_process_in_the_slots_worktrees_folder_stops_the_run(self):
        root = os.path.join(self.tmp.name, "e2e", "slot-1")
        p = self._sleeper(os.path.join(root, "worktrees", "task-1"))
        self._trust_all(["mvp"])
        with self.assertRaises(slots.SlotError) as e:
            slots.prepare(self.tmp.name, ["mvp"], lambda *_: None, self.config)
        self.assertIn(str(p.pid), str(e.exception))

    def test_a_clone_whose_name_starts_like_a_picked_one_is_not_the_picked_one(self):
        root = os.path.join(self.tmp.name, "e2e", "slot-1")
        self._sleeper(os.path.join(root, "e2e-mvp-extra"))
        self._trust_all(["mvp"])
        said = []
        s = slots.prepare(self.tmp.name, ["mvp"], lambda *a: said.append(" ".join(map(str, a))), self.config)
        self.addCleanup(s.release)
        self.assertEqual(len(said), 1, said)

    def test_it_hands_back_the_slot_when_everything_is_trusted(self):
        folders = [os.path.join(self.tmp.name, "e2e", "slot-1", f"e2e-{n}") for n in ("careful", "mvp")]
        with open(self.config, "w") as f:
            json.dump({"projects": {p: {"hasTrustDialogAccepted": True} for p in folders}}, f)
        s = slots.prepare(self.tmp.name, ["careful", "mvp"], lambda *_: None, self.config)
        self.addCleanup(s.release)
        self.assertEqual(s.n, 1)

    def test_it_waits_for_the_slot_before_it_reads_the_record(self):
        first = slots.take_slot(self.tmp.name, lambda *_: None)
        said, got = [], []
        t = threading.Thread(target=lambda: got.append(slots.prepare(self.tmp.name, ["careful"], lambda *a: said.append(a), self.config,
                                                                    poll_s=0.01)))
        t.start()
        time.sleep(0.2)
        self.assertEqual(got, [])
        with open(self.config, "w") as f:
            json.dump({"projects": {os.path.join(self.tmp.name, "e2e", "slot-1", "e2e-careful"): {"hasTrustDialogAccepted": True}}}, f)
        first.release()
        t.join(5)
        self.assertEqual(len(got), 1)
        got[0].release()
        self.assertEqual(len(said), 1)


class FakeGh(unittest.TestCase):
    """The scratch repo's provisioning against a fake `gh` that logs every call."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = os.path.join(self.tmp.name, "calls.log")
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)

    def gh(self, view):
        """A gh that answers `repo view` with `view` (a shell snippet) and logs every call."""
        path = os.path.join(self.bin, "gh")
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {self.log}\ncase "$1 $2" in\n"repo view") {view};;\n*) exit 0;;\nesac\n')
        os.chmod(path, 0o755)
        patch = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"]})
        patch.start()
        self.addCleanup(patch.stop)

    def calls(self):
        return read(self.log).splitlines() if os.path.exists(self.log) else []

    def test_an_existing_repo_is_never_touched(self):
        self.gh('echo \'{"visibility":"PRIVATE"}\'')
        repo = scratch_repo.Scratch("me/shepherdr-e2e-scratch")
        with mock.patch.object(scratch_repo.Scratch, "reset_main") as reset:
            self.assertFalse(repo.create_if_missing())
        reset.assert_not_called()
        self.assertEqual([c for c in self.calls() if not c.startswith("repo view")], [])

    def test_a_lookup_that_fails_is_not_taken_for_a_missing_repo(self):
        self.gh('echo "HTTP 502: bad gateway" >&2; exit 1')
        with mock.patch.object(scratch_repo.Scratch, "reset_main") as reset:
            with self.assertRaises(scratch_repo.RepoError):
                scratch_repo.Scratch("me/shepherdr-e2e-scratch").create_if_missing()
        reset.assert_not_called()
        self.assertEqual([c for c in self.calls() if not c.startswith("repo view")], [])

    def test_only_githubs_own_missing_answer_makes_a_repo(self):
        self.gh('echo "HTTP 502: upstream route not found" >&2; exit 1')
        with mock.patch.object(scratch_repo.Scratch, "reset_main"):
            with self.assertRaises(scratch_repo.RepoError):
                scratch_repo.Scratch("me/shepherdr-e2e-scratch").create_if_missing()
        self.assertEqual([c for c in self.calls() if not c.startswith("repo view")], [])

    def test_a_repo_that_is_not_there_is_made_private(self):
        self.gh('echo "GraphQL: Could not resolve to a Repository with the name me/x" >&2; exit 1')
        with mock.patch.object(scratch_repo.Scratch, "reset_main") as reset:
            self.assertTrue(scratch_repo.Scratch("me/shepherdr-e2e-scratch").create_if_missing())
        reset.assert_called_once()
        self.assertTrue(any(c.startswith("repo create me/shepherdr-e2e-scratch --private") for c in self.calls()))

    def test_a_trust_stop_with_every_clone_there_touches_no_github(self):
        folder = os.path.join(self.tmp.name, "slot-1", "e2e-careful")
        os.makedirs(os.path.join(folder, ".git"))
        repo = mock.Mock()
        run.make_clones([folder], repo)
        self.assertEqual(repo.mock_calls, [])

    def test_a_trust_stop_clones_what_is_missing_without_resetting_the_repo(self):
        remote = Remote(self.tmp.name)
        folder = os.path.join(self.tmp.name, "slot-1", "e2e-careful")
        repo = mock.Mock(url=remote.url)
        run.make_clones([folder], repo)
        self.assertEqual([c[0] for c in repo.mock_calls], ["create_if_missing"])
        self.assertEqual(git(folder, "rev-parse", "HEAD"), remote.start())


class RunCleanup(unittest.TestCase):
    """What a run does to the folders at its end (run.Run.cleanup), on real throwaway repos."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.remote = Remote(self.tmp.name)
        self.slot = slots.take_slot(self.tmp.name, lambda *_: None)
        self.addCleanup(self.slot.release)
        r = run.Run.__new__(run.Run)
        r.keep, r.slot, r.clones = False, self.slot, {}
        r.worktrees_before = slots.folders_in(self.slot.root)
        r.repo = type("Repo", (), {"url": self.remote.url})()
        self.r = r

    def test_it_never_resets_a_folder_the_setup_refused(self):
        folder = self.slot.clone("careful")
        os.makedirs(folder)
        write(folder, "mine.txt", "someone's work\n")
        with self.assertRaises(slots.SlotError):
            slots.ready_clone(folder, self.remote.url)   # what run_setup does first; it never registers the folder
        self.r.cleanup()
        self.assertEqual(read(os.path.join(folder, "mine.txt")), "someone's work\n")

    def test_a_setup_that_refuses_its_folder_leaves_it_out_of_the_cleanup(self):
        """run_setup, then cleanup, on a folder that is another repository's clone: the setup stops, cleanup resets nothing."""
        other = Remote(os.path.join(self.tmp.name, "other"))
        folder = self.slot.clone("careful")
        slots.ready_clone(folder, other.url)
        write(folder, "mine.txt")
        with self.assertRaises(slots.SlotError):
            self.r.run_setup(setups.BY_NAME["careful"])
        self.assertEqual(self.r.clones, {})
        self.r.cleanup()
        self.assertTrue(os.path.exists(os.path.join(folder, "mine.txt")))

    def test_even_a_registered_clone_of_another_repository_is_left_alone(self):
        other = Remote(os.path.join(self.tmp.name, "other"))
        folder = self.slot.clone("careful")
        slots.ready_clone(folder, other.url)
        write(folder, "mine.txt")
        self.r.clones[folder] = other.start()
        self.r.cleanup()
        self.assertTrue(os.path.exists(os.path.join(folder, "mine.txt")))

    def test_it_leaves_the_accounts_shepherdr_worktrees_alone_whatever_a_project_is_called(self):
        """The throwaway's worktrees are in the slot. A live project of the same name has worktrees under the account's
        folder: those are never the runner's to remove."""
        live = os.path.join(os.path.expanduser("~"), ".local", "share", "shepherdr", "worktrees", "e2e-careful", "task-1")
        os.makedirs(live)
        write(live, "work.txt", "a live task's work\n")
        folder = self.slot.clone("careful")
        self.r.clones[folder] = slots.ready_clone(folder, self.remote.url)
        os.makedirs(os.path.join(self.slot.worktrees, "e2e-careful"))
        self.r.cleanup()
        self.assertEqual(read(os.path.join(live, "work.txt")), "a live task's work\n")
        self.assertFalse(os.path.exists(self.slot.worktrees), "the slot's own worktrees folder is emptied")

    def test_it_puts_each_clone_back_at_its_starting_commit_and_keeps_the_folder(self):
        folder = self.slot.clone("careful")
        start = slots.ready_clone(folder, self.remote.url)
        self.r.clones[folder] = start
        write(self.remote.work, "landed.py")
        git(self.remote.work, "add", "-A")
        git(self.remote.work, "commit", "-q", "-m", "a task landed")
        git(self.remote.work, "push", "-q", self.remote.url, "main")
        write(folder, "left.txt")
        self.r.cleanup()
        self.assertEqual(git(folder, "rev-parse", "HEAD"), start)
        self.assertEqual(sorted(os.listdir(folder)), [".git", ".gitignore", "app.py"])

    def test_a_kept_run_leaves_everything_as_it_was(self):
        folder = self.slot.clone("careful")
        self.r.clones[folder] = slots.ready_clone(folder, self.remote.url)
        write(folder, "left.txt")
        self.r.keep = True
        self.r.cleanup()
        self.assertTrue(os.path.exists(os.path.join(folder, "left.txt")))


if __name__ == "__main__":
    unittest.main()
